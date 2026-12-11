"""Service for enriching events with international news perspectives.

Orchestrates fetching of international articles based on LLM-detected countries,
stores them linked to events, and tracks enrichment status.

Story 14.54 D (2026-12-08): every country is searched with one short query in its own language
and script plus Google's date operators (all English keywords in one query found nothing for the
Crimean bridge in Ukraine or Russia; "Кримський міст атака" found 100), the results are filtered
on what the feed says before a link is decoded, and news that at least two Dutch outlets bring
also gets the world press (``backend/app/data/world_press.yaml``).

2026-12-09: one LLM call per item judges every candidate headline before anything is added (the
search also finds the earlier and later steps of a longer story), and an article whose Google time
is only a day gets the time of its own page or is not added.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse, urlsplit

import httpx
import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import get_logger
from backend.app.db.models import Article, Event, EventArticle, LLMInsight
from backend.app.db.session import get_sessionmaker
from backend.app.feeds.google_news import (
    GoogleNewsArticle,
    GoogleNewsEntry,
    GoogleNewsReader,
    GoogleNewsReaderError,
)
from backend.app.llm.client import BaseLLMClient
from backend.app.llm.schemas import (
    WORLD_QUERY_LANGUAGES,
    clean_world_queries,
    short_search_query,
)
from backend.app.services.country_detector import (
    Country,
    CountryMapper,
    get_country_from_url,
    get_country_mapper,
)
from backend.app.services.event_stories import StoryNews, other_story_news
from backend.app.services.foreign_text import digest_soon, page_language, page_text, readable
from backend.app.services.source_suggestions import is_public_host

logger = get_logger(__name__)


# Western/transatlantic sources to filter out when US/GB are not involved in event
# These are major US media and international wire services that don't provide
# unique local perspectives for non-Western events
WESTERN_SOURCES = {
    # US media
    "cnn.com",
    "nytimes.com",
    "washingtonpost.com",
    "foxnews.com",
    "nypost.com",
    "nbcnews.com",
    "cbsnews.com",
    "abcnews.go.com",
    "pbs.org",
    "npr.org",
    "usatoday.com",
    "wsj.com",
    "politico.com",
    "huffpost.com",
    "bloomberg.com",
    "axios.com",
    "vox.com",
    "thehill.com",
    "newsweek.com",
    "time.com",
    "forbes.com",
    # UK / Transatlantic
    "bbc.com",
    "bbc.co.uk",
    "reuters.com",
    "apnews.com",
    "theguardian.com",
    "telegraph.co.uk",
    "independent.co.uk",
    "dailymail.co.uk",
    "news.sky.com",
    "sky.com",
    "ft.com",
    # Wire services
    "afp.com",
}


# Dutch stopwords for keyword extraction
DUTCH_STOPWORDS = {
    "de",
    "het",
    "een",
    "van",
    "in",
    "op",
    "en",
    "is",
    "dat",
    "met",
    "voor",
    "zijn",
    "aan",
    "te",
    "wordt",
    "ook",
    "bij",
    "naar",
    "die",
    "niet",
    "over",
    "om",
    "als",
    "dan",
    "maar",
    "nog",
    "wel",
    "meer",
    "hebben",
    "worden",
    "kunnen",
    "zal",
    "zou",
    "moet",
    "mag",
    "heeft",
}


def _extract_domain(url: str) -> str | None:
    """Extract the registrable domain from a URL.

    Examples:
        https://www.cnn.com/article → cnn.com
        https://news.bbc.co.uk/story → bbc.co.uk
        https://edition.cnn.com/news → cnn.com
    """
    try:
        parsed = urlparse(url)
        hostname = parsed.netloc.lower()
        if not hostname:
            return None

        # Remove www. prefix
        if hostname.startswith("www."):
            hostname = hostname[4:]

        parts = hostname.split(".")
        if len(parts) < 2:
            return None

        # Handle compound TLDs like .co.uk
        if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net", "gov", "ac"):
            # e.g., bbc.co.uk → bbc.co.uk
            return ".".join(parts[-3:])

        # Simple TLD: e.g., cnn.com → cnn.com
        return ".".join(parts[-2:])

    except Exception:
        return None


def is_western_source(url: str) -> bool:
    """Check if a URL is from a known Western/transatlantic source."""
    domain = _extract_domain(url)
    if not domain:
        return False
    return domain in WESTERN_SOURCES


# Social and video platforms are no outlets (Story 14.54 D): Google News lists their posts and
# clips among the news. A subdomain counts (m.facebook.com)
PLATFORM_DOMAINS: tuple[str, ...] = (
    "facebook.com",
    "youtube.com",
    "t.me",
    "telegram.org",
    "x.com",
    "twitter.com",
    "instagram.com",
    "tiktok.com",
    "reddit.com",
    "vk.com",
    "ok.ru",
)


def _host(url: str | None) -> str | None:
    """The host of a URL, lower-cased, without ``www.`` and port."""

    if not url:
        return None
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return None
    if host.startswith("www."):
        host = host[4:]
    return host or None


def _on_domain(host: str | None, domain: str) -> bool:
    return bool(host) and (host == domain or host.endswith(f".{domain}"))


def is_platform(url: str | None) -> bool:
    """Whether the address is on a social or video platform."""

    host = _host(url)
    return any(_on_domain(host, domain) for domain in PLATFORM_DOMAINS)


# The headline must share words with the query (Story 14.54 D): Google News also returns old and
# loosely related coverage of the same names. Words compare on their first four letters, so an
# inflected form counts ("Крымского моста" shares two with "Крымский мост атака"), but a vowel
# that changes inside the stem does not (Ukrainian "мосту" is not "міст": "Кримського мосту"
# shares only "крим" with "Кримський міст атака", one of the two it needs)
STEM_LENGTH = 4
_DATE_OPERATOR = re.compile(r"\b(?:after|before):\S*", re.IGNORECASE)
# Scripts without spaces between words (Thai, Lao, Myanmar, Khmer, Japanese, Chinese, Korean): a
# query word of two or more characters there counts when the headline holds it anywhere
_DENSE = "฀-໿က-႟ក-៿぀-ヿ㐀-䶿一-鿿가-힯"
_WORD = re.compile(rf"[{_DENSE}]+|(?:(?![{_DENSE}])[^\W\d_])+")
_DENSE_START = re.compile(rf"[{_DENSE}]")


def _query_words(query: str) -> list[tuple[str, bool]]:
    """(stem, dense) for every word of the query that counts; date operators are no words."""

    words: list[tuple[str, bool]] = []
    for word in _WORD.findall(_DATE_OPERATOR.sub(" ", query).lower()):
        if _DENSE_START.match(word):
            item = (word, True) if len(word) >= 2 else None
        else:
            item = (word[:STEM_LENGTH], False) if len(word) >= STEM_LENGTH else None
        if item is not None and item not in words:
            words.append(item)
    return words


def needed_hits(query: str) -> int:
    """A query of three or more counting words needs two in the headline, a shorter one needs one
    (0 = the query has no word to compare, nothing passes)."""

    count = len(_query_words(query))
    return 0 if count == 0 else 2 if count >= 3 else 1


def headline_hits(headline: str, query: str) -> int:
    """How many of the query's counting words the headline shares."""

    text = headline.lower()
    stems = {word[:STEM_LENGTH] for word in _WORD.findall(text) if len(word) >= STEM_LENGTH}
    return sum(
        1 for word, dense in _query_words(query) if (word in text if dense else word in stems)
    )


def headline_matches(headline: str, query: str) -> bool:
    """Whether the headline shares enough words with the query (``needed_hits``)."""

    needed = needed_hits(query)
    return needed > 0 and headline_hits(headline, query) >= needed


def dated_query(query: str, first_seen: datetime | None) -> str:
    """The query with Google's date operators: from the day before the news to three days after
    (dates in UTC). Without them Google gives the most relevant coverage of all time."""

    first_seen = _as_aware(first_seen)
    if first_seen is None:
        return query
    day = first_seen.astimezone(timezone.utc).date()
    after = day - timedelta(days=1)
    before = day + timedelta(days=3)
    return f"{query} after:{after:%Y-%m-%d} before:{before:%Y-%m-%d}"


def clean_country_queries(value: object) -> dict[str, str]:
    """ISO code → query, as kept in ``prompt_metadata["search_queries"]``."""

    if not isinstance(value, dict):
        return {}
    kept: dict[str, str] = {}
    for key, query in value.items():
        iso = str(key).strip().upper()
        text = short_search_query(query)
        if len(iso) == 2 and text:
            kept[iso] = text
    return kept


async def newest_search_queries(
    session: AsyncSession, event_id: int
) -> tuple[dict[str, str], dict[str, str]]:
    """The country and world-press queries of the item's newest analysis (``prompt_metadata``
    keys ``search_queries`` and ``world_queries``); empty when it has none."""

    metadata = await _newest_prompt_metadata(session, event_id)
    return (
        clean_country_queries(metadata.get("search_queries")),
        clean_world_queries(metadata.get("world_queries")),
    )


async def _newest_prompt_metadata(session: AsyncSession, event_id: int) -> dict[str, Any]:
    """The prompt_metadata of the item's newest insight row (one row per provider)."""

    stmt = (
        select(LLMInsight.prompt_metadata)
        .where(LLMInsight.event_id == event_id)
        .order_by(LLMInsight.generated_at.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    row = result.scalar_one_or_none()
    return row if isinstance(row, dict) else {}


# The world press (Story 14.54 D): the editions searched, each with the world_queries key it reads
WORLD_PRESS_FILE = Path(__file__).resolve().parents[1] / "data" / "world_press.yaml"
WORLD_PRESS_EDITIONS: tuple[tuple[str, str], ...] = (
    ("US", "en"),
    ("GB", "en"),
    ("DE", "de"),
    ("FR", "fr"),
)


@dataclass(frozen=True)
class WorldPressOutlet:
    """An outlet of world_press.yaml."""

    domain: str
    name: str
    country: str
    language: str

    def matches(self, url: str | None) -> bool:
        """Whether the address is on the outlet's domain (a subdomain counts)."""

        return _on_domain(_host(url), self.domain)


@lru_cache(maxsize=4)
def load_world_press(path: Path = WORLD_PRESS_FILE) -> tuple[WorldPressOutlet, ...]:
    """Every outlet of the list (cached; a change needs a restart)."""

    if not path.exists():
        return ()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    outlets: list[WorldPressOutlet] = []
    for entry in raw.get("outlets") or []:
        entry = entry or {}
        outlet = WorldPressOutlet(
            domain=str(entry.get("domain") or "").strip().lower(),
            name=str(entry.get("name") or "").strip(),
            country=str(entry.get("country") or "").strip().upper(),
            language=str(entry.get("language") or "").strip().lower(),
        )
        if (
            not outlet.domain
            or not outlet.name
            or len(outlet.country) != 2
            or outlet.language not in WORLD_QUERY_LANGUAGES
        ):
            raise ValueError(f"world_press.yaml: incomplete outlet {entry!r}")
        outlets.append(outlet)
    return tuple(outlets)


def world_press_outlet(
    url: str | None, outlets: Iterable[WorldPressOutlet] | None = None
) -> WorldPressOutlet | None:
    """The outlet of the list the address belongs to, if any."""

    for outlet in load_world_press() if outlets is None else outlets:
        if outlet.matches(url):
            return outlet
    return None


def _as_aware(value: datetime | None) -> datetime | None:
    """A timezone-aware datetime (naive values are taken as UTC)."""

    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def within_event_window(
    candidates: list,
    reference: datetime | None,
    *,
    days: int,
    published: Callable[[Any], datetime | None] | None = None,
) -> list:
    """The candidates published at most ``days`` from the event (unknown dates are kept).

    ``published`` reads a candidate's date; by default its ``google_article.published_at``.
    """

    reference = _as_aware(reference)
    if reference is None:
        return list(candidates)
    read = published or (lambda c: c.google_article.published_at)
    window = timedelta(days=days)
    return [
        c
        for c in candidates
        if (when := _as_aware(read(c))) is None or abs(when - reference) <= window
    ]


@dataclass
class PlannedArticle:
    """An article the enrichment added, or in a dry run would add."""

    title: str
    outlet: str
    domain: str | None
    country: str | None  # the outlet's country (address TLD, or world_press.yaml)
    search_country: str  # the Google News edition it was found in
    published_at: datetime | None
    query: str
    world_press: bool = False
    url: str | None = None  # the Google link in a dry run that does not decode
    # Where published_at comes from: "google" (Google gave the hour), "page" (the article's own
    # page) or "unchecked" (a dry run that does not decode: Google gave only the day)
    time_source: str = "google"
    check_reason: str | None = None  # what the LLM said the headline reports (None: no check)


@dataclass
class RejectedArticle:
    """A candidate that is not added: judged other news (the LLM's reason), or kept but without
    a time (why)."""

    title: str
    outlet: str
    search_country: str
    published_at: datetime | None
    reason: str
    world_press: bool = False


@dataclass
class EnrichmentResult:
    """Result of an international enrichment operation."""

    event_id: int
    countries_detected: list[str]  # ISO codes from LLM
    countries_fetched: list[str]  # ISO codes we actually fetched
    countries_excluded: list[str]  # ISO codes excluded (NL, already have, etc.)
    articles_found: int  # Total articles found from Google News
    articles_added: int  # Articles successfully added to database (world press included)
    articles_duplicate: int  # Duplicates skipped
    errors: list[str] = field(default_factory=list)
    world_press_added: int = 0
    world_press_skipped: str | None = None  # why the world press was not searched
    queries: dict[str, str] = field(default_factory=dict)  # per ISO code and "world:<edition>"
    additions: list[PlannedArticle] = field(default_factory=list)
    checked: int = 0  # headlines the LLM judged (0: no check)
    rejected: list[RejectedArticle] = field(default_factory=list)
    page_times: int = 0  # kept articles whose time came from their own page
    no_time: int = 0  # kept articles left out: neither Google nor the page gave an hour
    untimed: list[RejectedArticle] = field(default_factory=list)  # those articles, with why
    no_text: int = 0  # kept articles left out: their page gave too few words (Story 14.57)
    unreadable: list[RejectedArticle] = field(default_factory=list)  # those articles, with why


@dataclass
class InternationalArticleCandidate:
    """An article candidate before relevance filtering and deduplication."""

    google_article: GoogleNewsArticle
    country: Country
    keyword_matches: int = 0
    query: str = ""
    domain: str | None = None  # the outlet's domain from the feed
    world_press: WorldPressOutlet | None = None
    time_source: str = "google"  # see PlannedArticle
    check_reason: str | None = None
    # The page's text (Story 14.57): stored as the article's content; None in a dry run that does
    # not decode
    text: str | None = None
    language: str | None = None


def _outlet_keys(domain: str | None, name: str | None) -> set[str]:
    """What makes two articles the same outlet: its domain or its name."""

    keys: set[str] = set()
    if domain:
        keys.add(f"d:{domain.lower()}")
    name = (name or "").strip().lower()
    if name and name != "unknown":
        keys.add(f"n:{name}")
    return keys


@dataclass
class SearchHit:
    """A search result that passed the cheap filters, before its link is decoded."""

    entry: GoogleNewsEntry
    country: Country  # the edition searched
    query: str
    domain: str | None  # registrable domain of the outlet's home page (RSS source element)
    hits: int  # query words the headline shares
    world_press: WorldPressOutlet | None = None
    # The language of the query that found it (world press). DW and France 24 write in English
    # too: in the US edition they gave English articles (12088, 2026-12-09), so the outlet's own
    # language is only the fallback
    language: str | None = None
    check_reason: str | None = None  # what the LLM said it reports

    @property
    def outlet_keys(self) -> set[str]:
        keys = _outlet_keys(self.domain, self.entry.source_name)
        if self.world_press is not None:
            keys |= _outlet_keys(self.world_press.domain, self.world_press.name)
        return keys


@dataclass
class ItemSources:
    """What the news item already has."""

    outlet_keys: set[str]
    dutch_outlets: int  # distinct Dutch outlets, talk shows left out
    has_world_press: bool


def screen_entries(
    entries: Sequence[GoogleNewsEntry],
    *,
    country: Country,
    query: str,
    reference: datetime | None,
    days: int,
    filter_western: bool = False,
    world_press: Sequence[WorldPressOutlet] | None = None,
) -> tuple[list[SearchHit], dict[str, int]]:
    """The entries that pass the cheap filters, in feed order, and what each filter dropped.

    In this order: the date window, no social or video platform, the headline shares words with
    the query, then per country no Western outlet (``filter_western``) or for the world press only
    the outlets of the list (``world_press``). Nothing here costs a request.
    """

    dropped = {"date": 0, "platform": 0, "headline": 0, "western": 0, "not_listed": 0}
    dated = within_event_window(
        list(entries), reference, days=days, published=lambda entry: entry.published_at
    )
    dropped["date"] = len(entries) - len(dated)
    needed = needed_hits(query)
    hits: list[SearchHit] = []
    for entry in dated:
        if is_platform(entry.source_url):
            dropped["platform"] += 1
            continue
        count = headline_hits(entry.title, query)
        if needed == 0 or count < needed:
            dropped["headline"] += 1
            continue
        outlet = None
        if world_press is not None:
            outlet = world_press_outlet(entry.source_url, world_press)
            if outlet is None:
                dropped["not_listed"] += 1
                continue
        elif filter_western and entry.source_url and is_western_source(entry.source_url):
            dropped["western"] += 1
            continue
        hits.append(
            SearchHit(
                entry=entry,
                country=country,
                query=query,
                domain=_extract_domain(entry.source_url or ""),
                hits=count,
                world_press=outlet,
            )
        )
    return hits, dropped


def nearest_first(hits: Iterable[SearchHit], reference: datetime | None) -> list[SearchHit]:
    """The hits of the item's first day first, then the next nearest days; within a day in
    Google's order (unknown dates last).

    Google ranks on relevance: for 12088 (the second attack on the Crimean bridge, 17 November) it
    put pieces on the third attack of 19 November first, which this story counts as other news
    (2026-12-09). With date operators Google gives only the day (08:00 GMT).
    """

    hits = list(hits)
    reference = _as_aware(reference)
    if reference is None:
        return hits
    day = reference.astimezone(timezone.utc).date()

    def distance(hit: SearchHit) -> int:
        published = _as_aware(hit.entry.published_at)
        if published is None:
            return 10_000
        return abs((published.astimezone(timezone.utc).date() - day).days)

    return sorted(hits, key=distance)


def one_per_outlet(hits: Iterable[SearchHit], seen: set[str], limit: int) -> list[SearchHit]:
    """The first hit of every outlet the item does not have yet, at most ``limit``; ``seen`` (the
    item's outlets) grows with what is kept."""

    kept: list[SearchHit] = []
    for hit in hits:
        if len(kept) >= limit:
            break
        keys = hit.outlet_keys
        if keys & seen:
            continue
        seen |= keys
        kept.append(hit)
    return kept


def pick_world_press(hits: Iterable[SearchHit], seen: set[str], limit: int) -> list[SearchHit]:
    """One article per outlet the item does not have yet, at most ``limit``: first one of every
    language (en, de, fr: the query's, else the outlet's), then a second of each, each in the
    order given."""

    per_language: dict[str, list[SearchHit]] = {language: [] for language in WORLD_QUERY_LANGUAGES}
    taken = set(seen)
    for hit in hits:
        keys = hit.outlet_keys
        if hit.world_press is None or keys & taken:
            continue
        taken |= keys
        per_language.setdefault(hit.language or hit.world_press.language, []).append(hit)
    picked: list[SearchHit] = []
    rank = 0
    while len(picked) < limit:
        round_ = [queue[rank] for queue in per_language.values() if rank < len(queue)]
        if not round_:
            break
        picked.extend(round_[: limit - len(picked)])
        rank += 1
    for hit in picked:
        seen |= hit.outlet_keys
    return picked


# The check (2026-12-09): one LLM call per news item judges the candidate headlines before
# anything is added, with the rules of the event assignment (ASSIGNMENT_RULES in
# event_service.py). The quotas are filled from what it judges the same news only. In a dry run
# of 12 items (16-19
# November) the single occurrences got 77 of 77 additions right, but 12517 (a Dutch company says its
# missiles hit the Crimean bridge) 0 of 8 and 12478 (Russia accuses the Netherlands) 4 of 13: the
# search also finds the attacks before and after, and no word rule tells them apart
CHECK_PER_COUNTRY = 10  # candidates per searched country
CHECK_WORLD_PER_LANGUAGE = 4  # world-press candidates per language
CHECK_MAX = 40  # candidates in one call
CHECK_DUTCH_ARTICLES = 6
CHECK_SNIPPET_CHARS = 200
CHECK_MAX_TOKENS = 2000
# The other news items of the item's story in the check: a letter each (the item itself is A) and
# their first Dutch headlines
STORY_LETTERS = "BCDEFG"
CHECK_STORY_HEADLINES = 3


@dataclass
class CheckVerdict:
    same: bool
    reason: str


@dataclass
class DutchArticle:
    """A Dutch article of the item, as the check shows it."""

    outlet: str
    title: str
    published_at: datetime | None
    text: str


def select_check_candidates(
    country_hits: Sequence[Sequence[SearchHit]],
    world_hits: Sequence[SearchHit],
    seen: set[str],
) -> list[SearchHit]:
    """The headlines the check judges: per searched country the first CHECK_PER_COUNTRY, per
    world-press language the first CHECK_WORLD_PER_LANGUAGE, one per outlet the item does not have
    yet (each list in the order given, nearest first); at most CHECK_MAX in all, taken in turn from
    every group so that no country or language is left out. ``seen`` is not changed."""

    taken = set(seen)
    groups: list[list[SearchHit]] = [
        one_per_outlet(hits, taken, CHECK_PER_COUNTRY) for hits in country_hits
    ]
    per_language: dict[str, list[SearchHit]] = {}
    for hit in world_hits:
        language = hit.language or (hit.world_press.language if hit.world_press else "")
        queue = per_language.setdefault(language, [])
        keys = hit.outlet_keys
        if len(queue) >= CHECK_WORLD_PER_LANGUAGE or keys & taken:
            continue
        taken |= keys
        queue.append(hit)
    groups.extend(per_language.values())

    sizes = [0] * len(groups)
    total = 0
    rank = 0
    while total < CHECK_MAX:
        grew = False
        for index, group in enumerate(groups):
            if rank < len(group) and total < CHECK_MAX:
                sizes[index] += 1
                total += 1
                grew = True
        if not grew:
            break
        rank += 1
    return [hit for group, size in zip(groups, sizes, strict=True) for hit in group[:size]]


def _utc(value: datetime) -> datetime:
    return (_as_aware(value) or value).astimezone(timezone.utc)


def build_check_prompt(
    *,
    title: str,
    first_dutch: datetime | None,
    dutch: Sequence[DutchArticle],
    hits: Sequence[SearchHit],
    story: Sequence[StoryNews] = (),
) -> str:
    """The question for the LLM: which of these headlines report the item's occurrence?

    ``story``: the other news items of the item's story, each with a letter, its day and its
    first Dutch headlines; the model names per headline the item it fits best and only the news
    item itself (A) is SAME. Measured 2026-12-09: with the rule alone, pieces about the company's
    claim came with the item about Russia's accusation a day later (3 of 8 right); with the
    other items' titles listed, 15 of 15, but in the whole story 6 of 45 additions still stood
    with the neighbouring item (the damage of the second attack with the first). With letters
    and headlines, on the same search results of seven items: 108 of 110 headlines judged the
    same rightly, against 110 of 121. One story: measure again on another."""

    dutch_lines = []
    for article in dutch[:CHECK_DUTCH_ARTICLES]:
        when = f"{_utc(article.published_at):%Y-%m-%d %H:%M}" if article.published_at else "?"
        snippet = " ".join((article.text or "").split())[:CHECK_SNIPPET_CHARS]
        dutch_lines.append(
            f"- {article.outlet}, {when}: '{article.title}'"
            + (f" ({snippet}...)" if snippet else "")
        )
    found_lines = []
    for number, hit in enumerate(hits, 1):
        published = hit.entry.published_at
        day = f"{_utc(published):%Y-%m-%d}" if published else "date unknown"
        outlet = hit.entry.source_name or hit.domain or "unknown outlet"
        found_lines.append(f"{number}. {day}, {outlet}: {hit.entry.title}")
    first = f"{_utc(first_dutch):%Y-%m-%d %H:%M} UTC" if first_dutch else "unknown"
    story = list(story)[: len(STORY_LETTERS)]
    story_block = ""
    story_rule = ""
    item_name = "THE NEWS ITEM"
    answer_format = (
        "ANSWER: one line per headline: its number, a few words on what the headline reports, then"
        " -> SAME or -> OTHER. For example:\n"
        "3. the attack on the bridge, the same night -> SAME\n"
        "7. the third attack on the bridge, two days later -> OTHER\n"
        "No other text."
    )
    if story:
        story_lines = []
        for letter, item in zip(STORY_LETTERS, story, strict=False):
            started = f"started {_utc(item.first_seen_at):%Y-%m-%d}: " if item.first_seen_at else ""
            story_lines.append(f"{letter}. {started}{item.title}")
            if item.headlines:
                story_lines.append(
                    "   Dutch headlines: " + "; ".join(f"'{line}'" for line in item.headlines)
                )
        story_block = (
            "\nOTHER NEWS ITEMS OF THE SAME STORY (each is other news with its own item):\n"
            + "\n".join(story_lines)
            + "\n"
        )
        story_rule = (
            "\n- what one of the other news items of the same story reports (B and further,"
            " listed above): OTHER, also when the headline names this item's occurrence in"
            " passing. Set every headline against all the items: when it fits one of them as"
            " well as A or better, it is OTHER"
        )
        item_name = "THE NEWS ITEM (A)"
        answer_format = (
            "ANSWER: one line per headline: its number, a few words on what the headline reports,"
            " the item it fits best (A, the letter of another item of the story, or none), then"
            " -> SAME or -> OTHER. SAME only with A. For example:\n"
            "3. the attack on the bridge, the same night, A -> SAME\n"
            "7. the damage after the next attack a day later, B -> OTHER\n"
            "9. the war in general, none -> OTHER\n"
            "No other text."
        )

    return f"""You check search results of foreign news sites for one Dutch news item. A news item is ONE occurrence, with everything the outlets publish about it in the day or two around it. Decide for every headline found abroad: does it report the occurrence of this item (SAME), or other news (OTHER)?

{item_name}:
Title: {title}
First Dutch article: {first}
Dutch articles, oldest first:
{chr(10).join(dutch_lines) or '(none)'}
{story_block}
HEADLINES FOUND ABROAD (number. day of publication, outlet: headline; in any language):
{chr(10).join(found_lines)}

DECISION RULES:

The item's occurrence is what the Dutch headlines report, not what their texts give as its cause or background.

SAME = the headline reports this item's occurrence, in any language and from any side: the same attack, arrest, accusation, claim, meeting, verdict, statement, decision, accident, study or announcement. Also a preview of it in the day or two before, a live blog that reports it, and an explainer, analysis or reactions to it in the day or two after.

OTHER = other news, also when it belongs to the same larger story:
- an earlier or later attack, step or development (the attack on a bridge ≠ the next attack on it two days later ≠ a company that says its missiles were used in it){story_rule}
- what led to this occurrence, which the Dutch articles name as its cause (the attack, the claim, the earlier decision): OTHER, also on the same day
- another party's own news: a statement, accusation or claim that is news of its own, not a reaction to this occurrence
- background or an overview that does not report this occurrence

When a headline does not say enough to tell, it is OTHER.

{answer_format}"""


_CHECK_LINE = re.compile(
    r"^[\s*#>\-•(\[]*(?:headline\s*)?(\d{1,3})(?!\d)\s*[.):\]]*\s*(.*)$", re.IGNORECASE
)
_CHECK_VERDICT = re.compile(r"\b(SAME|OTHER)\b")
_CHECK_ARROW_VERDICT = re.compile(r"(?:->|→|=>|:)\W*(same|other)\b", re.IGNORECASE)


def _fits_other_item(reason: str, letters: str) -> bool:
    """Whether the reason names another item of the story as the best fit ("…, B")."""

    if not letters:
        return False
    last = re.search(r"(?:^|[\s,;:(\[])(?:item\s+)?([A-Z])[\])]?$", reason.strip().rstrip("."))
    return bool(last and last.group(1) in letters)


def parse_check(answer: str, count: int, *, letters: str = "") -> dict[int, CheckVerdict] | None:
    """The verdict per headline number (1..count), None when no line can be read.

    A line starts with the headline's number; its last SAME or OTHER counts (the reason before it
    may say "same night" or "the other attack"), the text before it is the reason. Lines may come
    in any order; a later line for the same number wins; a headline without a line is OTHER.
    ``letters``: the letters of the other news items of the story; a SAME whose reason ends with
    one of them (the item the headline fits best) is OTHER."""

    verdicts: dict[int, CheckVerdict] = {}
    for line in answer.splitlines():
        match = _CHECK_LINE.match(line)
        if match is None:
            continue
        number = int(match.group(1))
        if not 1 <= number <= count:
            continue
        rest = match.group(2)
        found = list(_CHECK_VERDICT.finditer(rest))
        if found:
            verdict, cut = found[-1].group(1), found[-1].start()
        else:
            loose = list(_CHECK_ARROW_VERDICT.finditer(rest))
            if not loose:
                continue
            verdict, cut = loose[-1].group(1).upper(), loose[-1].start()
        reason = rest[:cut].strip(" \t-–—→=>:*")
        same = verdict == "SAME" and not _fits_other_item(reason, letters)
        verdicts[number] = CheckVerdict(same=same, reason=reason[:300])
    if not verdicts:
        return None
    for number in range(1, count + 1):
        verdicts.setdefault(number, CheckVerdict(same=False, reason="no answer for this headline"))
    return verdicts


# Real times (2026-12-09): with date operators Google gives every result only its day, at 08:00
# GMT. The website computes the first reporters and the delays from these times
# (frontend/lib/explore/chronology.ts, figure.ts), so a made-up hour is never stored: a kept
# article with such a time gets the time of its own page, or it is not added
GOOGLE_DAY_TIME = time(8, 0, 0)
PAGE_TIME_TIMEOUT = 10.0  # seconds per request step (connect, read)
PAGE_TIME_TOTAL_TIMEOUT = 20.0  # seconds for the whole page
PAGE_TIME_MAX_BYTES = 1_000_000
PAGE_TIME_MAX_REDIRECTS = 4
PAGE_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
_HAS_HOUR = re.compile(r"\d[T ]\d{2}:?\d{2}")


def has_known_hour(published: datetime | None, query: str) -> bool:
    """False for a result of a dated query whose time is Google's day placeholder (08:00:00 GMT)
    or missing; True otherwise."""

    if not _DATE_OPERATOR.search(query):
        return published is not None
    if published is None:
        return False
    return _utc(published).time() != GOOGLE_DAY_TIME


def page_time_window(first_seen: datetime | None) -> tuple[datetime, datetime] | None:
    """The span a page time must lie in: the dated query's days plus a day on each side."""

    first_seen = _as_aware(first_seen)
    if first_seen is None:
        return None
    day = first_seen.astimezone(timezone.utc).date()
    start = datetime.combine(day - timedelta(days=2), time(0, 0), tzinfo=timezone.utc)
    end = datetime.combine(day + timedelta(days=4), time(0, 0), tzinfo=timezone.utc)
    return start, end


def parse_page_time(value: str) -> datetime | None:
    """A moment with an hour and a time zone, in UTC; None for a date alone, a time without a zone
    (the outlet's local time: off by hours) or exactly midnight (often a date written as a time)."""

    text = (value or "").strip()
    if not text or not _HAS_HOUR.search(text):
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    if (parsed.hour, parsed.minute, parsed.second) == (0, 0, 0):
        return None
    return parsed.astimezone(timezone.utc)


# Where a page names its publication time, most trusted first
_META_PUBLISHED = ("article:published_time", "og:published_time", "og:article:published_time")
_META_DATE = ("date", "pubdate")


class _PageTimes(HTMLParser):
    """Collects the publication times a page names: (rank, value) in document order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[tuple[int, str]] = []
        self._json_ld: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name.lower(): (value or "").strip() for name, value in attrs}
        names = {values.get(key, "").lower() for key in ("property", "name", "itemprop")}
        if tag == "meta" and values.get("content"):
            if names & set(_META_PUBLISHED):
                self.found.append((0, values["content"]))
            elif "datepublished" in names:
                self.found.append((1, values["content"]))
            elif names & set(_META_DATE):
                self.found.append((2, values["content"]))
            return
        if values.get("itemprop", "").lower() == "datepublished":
            value = values.get("datetime") or values.get("content")
            if value:
                self.found.append((1, value))
                return
        if tag == "time" and values.get("datetime"):
            # <time pubdate> marks the article's own time; another one may be a related piece's
            self.found.append((1 if "pubdate" in values else 4, values["datetime"]))
        elif tag == "script" and "ld+json" in values.get("type", "").lower():
            self._json_ld = []

    def handle_data(self, data: str) -> None:
        if self._json_ld is not None:
            self._json_ld.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._json_ld is not None:
            for value in _json_ld_dates("".join(self._json_ld)):
                self.found.append((3, value))
            self._json_ld = None


def _json_ld_dates(block: str) -> list[str]:
    """Every datePublished in a JSON-LD block (also inside @graph and lists)."""

    try:
        data = json.loads(block)
    except ValueError:
        return []
    found: list[str] = []

    def walk(node: Any, depth: int) -> None:
        if depth > 8:
            return
        if isinstance(node, dict):
            value = node.get("datePublished")
            if isinstance(value, str):
                found.append(value)
            for child in node.values():
                if isinstance(child, (dict, list)):
                    walk(child, depth + 1)
        elif isinstance(node, list):
            for child in node:
                walk(child, depth + 1)

    walk(data, 0)
    return found


def page_published_time(html: str) -> datetime | None:
    """The publication time the page names, in UTC, with an hour and a zone: from the meta tags
    (article:published_time, og:published_time, itemprop datePublished, name date/pubdate), else
    JSON-LD datePublished, else the first time[datetime]; None when none carries an hour."""

    parser = _PageTimes()
    try:
        parser.feed(html or "")
        parser.close()
    except Exception as exc:  # noqa: BLE001 - a broken page has no time, it does not stop the run
        logger.debug("page_time_parse_failed", error=type(exc).__name__)
    for _, value in sorted(parser.found, key=lambda found: found[0]):
        parsed = parse_page_time(value)
        if parsed is not None:
            return parsed
    return None


async def fetch_page_html(url: str) -> str | None:
    """The start of the page at ``url`` (at most PAGE_TIME_MAX_BYTES) for its time and its text.

    Only http(s) on a public host, also after every redirect (``is_public_host``, as
    ``source_suggestions.fetch_public`` does: the address comes from a search result); None when
    it does not answer, is not public or is no HTML page."""

    async with httpx.AsyncClient(
        timeout=PAGE_TIME_TIMEOUT, follow_redirects=False, headers={"User-Agent": PAGE_USER_AGENT}
    ) as client:
        for _ in range(PAGE_TIME_MAX_REDIRECTS + 1):
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                return None
            if parts.port not in (None, 80, 443) or not await is_public_host(parts.hostname):
                return None
            try:
                async with client.stream("GET", url) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            return None
                        url = urljoin(url, location)
                        continue
                    kind = response.headers.get("content-type", "").lower()
                    if response.status_code != 200 or (kind and "html" not in kind):
                        return None
                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in response.aiter_bytes():
                        chunks.append(chunk)
                        size += len(chunk)
                        if size >= PAGE_TIME_MAX_BYTES:
                            break
                    encoding = response.encoding or "utf-8"
            except (httpx.HTTPError, OSError):
                return None
            body = b"".join(chunks)[:PAGE_TIME_MAX_BYTES]
            try:
                return body.decode(encoding, errors="replace")
            except LookupError:
                return body.decode("utf-8", errors="replace")
    return None


@dataclass
class _FillStats:
    duplicates: int = 0
    page_times: int = 0
    no_time: int = 0
    untimed: list[RejectedArticle] = field(default_factory=list)
    no_text: int = 0
    unreadable: list[RejectedArticle] = field(default_factory=list)


class InternationalEnrichmentService:
    """Enriches events with international news perspectives via Google News.

    Flow:
    1. Get detected countries from event (populated by LLM during insight generation)
    2. Filter out excluded countries (NL, countries we already have)
    3. Extract keywords from event for search
    4. Fetch articles from each country via Google News RSS
    5. Filter by relevance (keyword matching)
    6. Deduplicate and persist as international articles linked to event
    """

    # Rate limiting
    RATE_LIMIT_BETWEEN_COUNTRIES = 1.0  # seconds
    MAX_COUNTRIES_PER_EVENT = 5
    # Google News also returns old coverage of the same names; farther from the event = another story
    MAX_DAYS_FROM_EVENT = 7
    # Decoding a Google link is a request to Google per article (Story 14.54 D)
    DECODE_DELAY = 0.5  # seconds

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        country_mapper: CountryMapper | None = None,
        settings: Settings | None = None,
        reader_factory: Callable[[Country], GoogleNewsReader] | None = None,
        llm_client: BaseLLMClient | None = None,
        page_fetcher: Callable[[str], Awaitable[str | None]] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = session_factory or get_sessionmaker()
        self.country_mapper = country_mapper or get_country_mapper()
        # Each edition is searched in its own language (the countries without one: English)
        self.reader_factory = reader_factory or (
            lambda country: GoogleNewsReader(
                country,
                use_native_lang=True,
                rate_limit_delay=self.RATE_LIMIT_BETWEEN_COUNTRIES,
            )
        )
        self._llm_client = llm_client
        self.page_fetcher = page_fetcher or fetch_page_html
        self.log = logger.bind(component="InternationalEnrichmentService")

    @property
    def llm_client(self) -> BaseLLMClient:
        if self._llm_client is None:
            from backend.app.llm.providers import StepLLMClient

            # Its own step in "AI-gebruik"; the provider of the foreign feeds' verdict (else the
            # event assignment's), like every step from llm_config. No priority: the Dutch news
            # goes first
            self._llm_client = StepLLMClient(
                "provider_foreign_match",
                fallback_keys=("provider_event_assignment", "provider_factual"),
                settings=self.settings,
                step="foreign_check",
            )
        return self._llm_client

    async def enrich_event(
        self,
        event_id: int,
        *,
        max_articles_per_country: int | None = None,
        search_keywords: list[str] | None = None,
        country_queries: dict[str, str] | None = None,
        world_queries: dict[str, str] | None = None,
        countries: list[str] | None = None,
        dry_run: bool = False,
        decode_in_dry_run: bool = False,
        check: bool = True,
        correlation_id: str | None = None,
    ) -> EnrichmentResult:
        """Enrich an event with international perspectives.

        Args:
            event_id: ID of the event to enrich
            max_articles_per_country: Override default max articles per country
            search_keywords: Pre-extracted English keywords (from keyword extraction phase)
            country_queries: ISO code → query in that country's language (keyword step); None =
                the newest analysis's ``search_queries``
            world_queries: en/de/fr → query for the world press (keyword step); None = the newest
                analysis's ``world_queries``
            countries: ISO codes to search instead of the item's detected countries (measuring)
            dry_run: write nothing; the result lists what would be added
            decode_in_dry_run: also decode the kept links in a dry run (a request each) and read
                the pages for their time
            check: let the LLM judge the headlines (also in a dry run) when
                ``international_check_enabled`` is on; False adds what passes the word filters
            correlation_id: Optional correlation ID for logging

        Returns:
            EnrichmentResult with statistics about the enrichment
        """
        max_per_country = max_articles_per_country or self.settings.international_max_per_country
        log = self.log.bind(event_id=event_id, correlation_id=correlation_id, dry_run=dry_run)

        async with self.session_factory() as session:
            # Load event and check if it has detected countries
            event = await session.get(Event, event_id)
            if not event:
                log.warning("event_not_found")
                return EnrichmentResult(
                    event_id=event_id,
                    countries_detected=[],
                    countries_fetched=[],
                    countries_excluded=[],
                    articles_found=0,
                    articles_added=0,
                    articles_duplicate=0,
                    errors=["Event not found"],
                )

            if countries is not None:
                detected_countries = [c.strip().upper() for c in countries if c.strip()]
            else:
                detected_countries = event.detected_countries or []
            if not detected_countries and countries is None:
                # Try to get from LLMInsight if not cached on event
                detected_countries = await self._get_countries_from_insight(session, event_id)
                if detected_countries and not dry_run:
                    # Cache on event for future use
                    event.detected_countries = detected_countries
                    await session.flush()

            if not detected_countries:
                log.info("no_countries_detected")
                return EnrichmentResult(
                    event_id=event_id,
                    countries_detected=[],
                    countries_fetched=[],
                    countries_excluded=[],
                    articles_found=0,
                    articles_added=0,
                    articles_duplicate=0,
                )

            log.info(
                "enrichment_starting",
                detected_countries=detected_countries,
            )

            # Get existing source countries to avoid duplicates
            existing_countries = await self._get_existing_source_countries(session, event_id)

            # Filter countries: exclude NL/BE, already have, unsupported
            countries_to_fetch: list[Country] = []
            excluded: list[str] = []

            for iso_code in detected_countries[: self.MAX_COUNTRIES_PER_EVENT]:
                if self.country_mapper.is_excluded(iso_code):
                    excluded.append(iso_code)
                    continue
                if iso_code in existing_countries:
                    excluded.append(iso_code)
                    continue
                country = self.country_mapper.get_country_by_code(iso_code)
                if country:
                    countries_to_fetch.append(country)
                else:
                    log.debug("country_not_supported", iso_code=iso_code)
                    excluded.append(iso_code)

            # The world press needs an involved country abroad, not a new one: it also runs when
            # every involved country is among the sources already
            involved = [
                iso for iso in detected_countries if not self.country_mapper.is_excluded(iso)
            ]
            world_press_on = self.settings.international_world_press_enabled and bool(involved)

            if not countries_to_fetch and not world_press_on:
                log.info("no_new_countries_to_fetch", excluded=excluded)
                return EnrichmentResult(
                    event_id=event_id,
                    countries_detected=detected_countries,
                    countries_fetched=[],
                    countries_excluded=excluded,
                    articles_found=0,
                    articles_added=0,
                    articles_duplicate=0,
                )

            # The queries of the keyword step, else the ones kept with the newest analysis
            if country_queries is None or world_queries is None:
                saved_countries, saved_world = await newest_search_queries(session, event_id)
                if country_queries is None:
                    country_queries = saved_countries
                if world_queries is None:
                    world_queries = saved_world
            country_queries = clean_country_queries(country_queries)
            world_queries = clean_world_queries(world_queries)

            # A country without a query of its own gets the first two English keywords
            keywords: list[str] = []
            if any(c.iso_code not in country_queries for c in countries_to_fetch):
                keywords = search_keywords or await self._extract_keywords(session, event)

            sources = await self._get_item_sources(session, event_id)
            seen_outlets = set(sources.outlet_keys)
            decode = not dry_run or decode_in_dry_run
            queries: dict[str, str] = {}
            errors: list[str] = []
            fetched_countries: list[str] = []
            found = 0
            country_hits: list[list[SearchHit]] = []

            log.info(
                "fetching_international_articles",
                keywords=keywords,
                country_queries=country_queries,
                countries=[c.iso_code for c in countries_to_fetch],
            )

            # Filter out Western sources if US/GB are not involved in the event
            # This removes CNN, BBC, Reuters etc. for non-Western events
            filter_western = "US" not in detected_countries and "GB" not in detected_countries

            for country in countries_to_fetch:
                text = country_queries.get(country.iso_code) or " ".join(keywords[:2])
                if not text.strip():
                    log.warning("no_query_for_country", country=country.iso_code)
                    errors.append(f"{country.iso_code}: no search query")
                    continue
                if queries:
                    # Rate limiting between searches
                    await asyncio.sleep(self.RATE_LIMIT_BETWEEN_COUNTRIES)
                query = dated_query(text, event.first_seen_at)
                queries[country.iso_code] = query
                try:
                    reader = self.reader_factory(country)
                    entries = await reader.search_entries(query)
                except GoogleNewsReaderError as e:
                    log.warning(
                        "country_fetch_failed",
                        country=country.iso_code,
                        error=str(e),
                    )
                    errors.append(f"{country.iso_code}: {e}")
                    continue

                found += len(entries)
                hits, dropped = screen_entries(
                    entries,
                    country=country,
                    query=query,
                    reference=event.first_seen_at,
                    days=self.MAX_DAYS_FROM_EVENT,
                    filter_western=filter_western,
                )
                country_hits.append(nearest_first(hits, event.first_seen_at))
                fetched_countries.append(country.iso_code)
                log.info(
                    "country_search_complete",
                    country=country.iso_code,
                    query=query,
                    entries=len(entries),
                    passed=len(hits),
                    dropped=dropped,
                    filter_western_active=filter_western,
                )

            # The world press is extra: a failure is logged and never stops the countries
            world_skipped: str | None = None
            world_hits: list[SearchHit] = []
            if world_press_on:
                try:
                    world_hits, world_skipped, world_found = await self._world_press(
                        event, world_queries, sources, queries, log=log
                    )
                    found += world_found
                except Exception as exc:  # noqa: BLE001
                    log.warning("world_press_failed", error=str(exc), error_type=type(exc).__name__)
                    errors.append(f"world press: {exc}")
                    world_skipped = "failed"
            else:
                world_skipped = "disabled"

            # One LLM check judges the candidates; the quotas are filled from the same news only
            to_check = select_check_candidates(country_hits, world_hits, seen_outlets)
            checked = 0
            rejected: list[RejectedArticle] = []
            if to_check and check and self.settings.international_check_enabled:
                dutch = await self._dutch_articles(session, event_id)
                story = await other_story_news(session, event, headlines=CHECK_STORY_HEADLINES)
                # End the read transaction: the call can take a minute (nothing is pending in a
                # dry run; in a run only the cached detected_countries)
                await session.commit()
                verdicts = await self._check(event, dutch, to_check, story=story, log=log)
                if verdicts is None:
                    # Nothing is added and the item stays unmarked, so a later run asks again
                    errors.append("check_unavailable")
                    return EnrichmentResult(
                        event_id=event_id,
                        countries_detected=detected_countries,
                        countries_fetched=fetched_countries,
                        countries_excluded=excluded,
                        articles_found=found,
                        articles_added=0,
                        articles_duplicate=0,
                        errors=errors,
                        world_press_skipped=world_skipped,
                        queries=queries,
                    )
                checked = len(to_check)
                same: list[SearchHit] = []
                for number, hit in enumerate(to_check, 1):
                    verdict = verdicts[number]
                    if verdict.same:
                        hit.check_reason = verdict.reason
                        same.append(hit)
                    else:
                        rejected.append(self._rejected(hit, verdict.reason))
            else:
                same = list(to_check)

            # Per country the nearest first, per world-press language in turn; a link that does
            # not decode, is known already or has no hour makes room for the next of its group
            stats = _FillStats()
            window = page_time_window(event.first_seen_at)
            candidates: list[InternationalArticleCandidate] = []
            for country in countries_to_fetch:
                group = [
                    hit
                    for hit in same
                    if hit.world_press is None and hit.country.iso_code == country.iso_code
                ]
                candidates.extend(
                    await self._resolve(
                        group,
                        limit=max_per_country,
                        decode=decode,
                        window=window,
                        session=session,
                        stats=stats,
                        log=log,
                    )
                )
            world_same = [hit for hit in same if hit.world_press is not None]
            if world_same:
                candidates.extend(
                    await self._resolve(
                        pick_world_press(world_same, set(), len(world_same)),
                        limit=self.settings.international_world_press_max,
                        decode=decode,
                        window=window,
                        session=session,
                        stats=stats,
                        log=log,
                    )
                )

            # Deduplicate by URL and persist
            added = 0
            world_added = 0
            duplicates = stats.duplicates
            seen_urls: set[str] = set()
            additions: list[PlannedArticle] = []
            added_ids: list[int] = []

            for candidate in candidates:
                url = candidate.google_article.url
                if url in seen_urls:
                    duplicates += 1
                    continue
                seen_urls.add(url)

                # Check if URL already exists in database
                existing = await session.execute(select(Article.id).where(Article.url == url))
                if existing.scalar_one_or_none() is not None:
                    duplicates += 1
                    continue

                if not dry_run:
                    try:
                        # A savepoint: one article that cannot be stored (a link too long for
                        # its guid) only undoes itself, not the others
                        async with session.begin_nested():
                            article = self._create_article_from_candidate(candidate)
                            session.add(article)
                            await session.flush()
                            session.add(
                                EventArticle(
                                    event_id=event_id,
                                    article_id=article.id,
                                    similarity_score=None,  # Not for international articles
                                    scoring_breakdown={"source": "google_news_international"},
                                    linked_at=datetime.now(timezone.utc),
                                )
                            )
                            await session.flush()
                        added_ids.append(article.id)
                    except Exception as exc:  # noqa: BLE001
                        log.warning(
                            "international_article_not_stored",
                            url=url[:120],
                            error=str(exc)[:300],
                            error_type=type(exc).__name__,
                        )
                        errors.append(f"not stored: {url[:120]}")
                        continue
                    log.debug(
                        "international_article_added",
                        article_id=article.id,
                        country=candidate.country.iso_code,
                        source=candidate.google_article.source_name,
                        world_press=candidate.world_press is not None,
                    )

                added += 1
                if candidate.world_press is not None:
                    world_added += 1
                additions.append(self._planned(candidate))

            if not dry_run:
                # Update event enrichment timestamp
                event.international_enriched_at = datetime.now(timezone.utc)
                event.article_count = (event.article_count or 0) + added
                await session.commit()
                # The Dutch gist right away, also when the job Article Digest is paused
                digest_soon(added_ids)

            log.info(
                "enrichment_complete",
                countries_fetched=fetched_countries,
                articles_found=found,
                articles_added=added,
                world_press_added=world_added,
                world_press_skipped=world_skipped,
                articles_duplicate=duplicates,
                checked=checked,
                rejected=len(rejected),
                page_times=stats.page_times,
                no_time=stats.no_time,
                no_text=stats.no_text,
            )

            # NOTE: Insight regeneration is now handled by
            # InsightService._extract_keywords_and_enrich() which calls this method
            # synchronously BEFORE generating insights.

            return EnrichmentResult(
                event_id=event_id,
                countries_detected=detected_countries,
                countries_fetched=fetched_countries,
                countries_excluded=excluded,
                articles_found=found,
                articles_added=added,
                articles_duplicate=duplicates,
                errors=errors,
                world_press_added=world_added,
                world_press_skipped=world_skipped,
                queries=queries,
                additions=additions,
                checked=checked,
                rejected=rejected,
                page_times=stats.page_times,
                no_time=stats.no_time,
                untimed=stats.untimed,
                no_text=stats.no_text,
                unreadable=stats.unreadable,
            )

    async def _world_press(
        self,
        event: Event,
        world_queries: dict[str, str],
        sources: ItemSources,
        queries: dict[str, str],
        *,
        log: Any,
    ) -> tuple[list[SearchHit], str | None, int]:
        """The world-press results that pass the filters, nearest first: (hits, why it was
        skipped, results found).

        Only for news at least ``international_world_press_min_outlets`` Dutch outlets bring and
        without a world-press article yet; the US and British editions read ``world_queries["en"]``,
        the German ``["de"]``, the French ``["fr"]``.
        """

        limit = self.settings.international_world_press_max
        minimum = self.settings.international_world_press_min_outlets
        if limit <= 0:
            return [], "max is 0", 0
        if sources.has_world_press:
            return [], "has world press already", 0
        if sources.dutch_outlets < minimum:
            reason = f"{sources.dutch_outlets} Dutch outlet(s), needs {minimum}"
            log.info("world_press_skipped", reason=reason)
            return [], reason, 0
        if not world_queries:
            log.info("world_press_skipped", reason="no world queries")
            return [], "no world queries", 0

        outlets = load_world_press()
        hits: list[SearchHit] = []
        found = 0
        for iso, language in WORLD_PRESS_EDITIONS:
            text = world_queries.get(language)
            country = self.country_mapper.get_country_by_code(iso)
            if not text or country is None:
                continue
            if queries:
                await asyncio.sleep(self.RATE_LIMIT_BETWEEN_COUNTRIES)
            query = dated_query(text, event.first_seen_at)
            queries[f"world:{iso}"] = query
            try:
                entries = await self.reader_factory(country).search_entries(query)
            except GoogleNewsReaderError as exc:
                log.warning("world_press_fetch_failed", edition=iso, error=str(exc))
                continue
            found += len(entries)
            edition_hits, dropped = screen_entries(
                entries,
                country=country,
                query=query,
                reference=event.first_seen_at,
                days=self.MAX_DAYS_FROM_EVENT,
                world_press=outlets,
            )
            for hit in edition_hits:
                hit.language = language
            hits.extend(edition_hits)
            log.info(
                "world_press_search_complete",
                edition=iso,
                query=query,
                entries=len(entries),
                passed=len(edition_hits),
                dropped=dropped,
            )

        return nearest_first(hits, event.first_seen_at), None, found

    async def _resolve(
        self,
        hits: Sequence[SearchHit],
        *,
        limit: int,
        decode: bool,
        window: tuple[datetime, datetime] | None,
        session: AsyncSession,
        stats: _FillStats,
        log: Any,
    ) -> list[InternationalArticleCandidate]:
        """Up to ``limit`` of the hits as candidates, in the order given: their links decoded (one
        request each) and, when Google gave only the day, the time read from the article's own page
        (none in the window: left out, ``stats.no_time``); a link the database has is skipped. A dry
        run that does not decode keeps the Google link, Google's time and the country of the
        outlet's home page."""

        candidates: list[InternationalArticleCandidate] = []
        decoded = 0
        text: str | None = None
        language: str | None = None
        for hit in hits:
            if len(candidates) >= limit:
                break
            entry = hit.entry
            known_hour = has_known_hour(entry.published_at, hit.query)
            time_source = "google" if known_hour else "unchecked"
            if decode:
                if decoded and self.DECODE_DELAY:
                    await asyncio.sleep(self.DECODE_DELAY)
                decoded += 1
                try:
                    article = await self.reader_factory(hit.country).decode_entry(entry)
                except Exception as exc:  # noqa: BLE001 - one link, not the search
                    log.warning("google_news_decode_failed", title=entry.title[:80], error=str(exc))
                    continue
                known = select(Article.id).where(Article.url == article.url)
                if (await session.execute(known)).scalar_one_or_none() is not None:
                    stats.duplicates += 1
                    continue
                # One read of the page gives its time (when Google gave only the day) and its
                # text (Story 14.57: a page without readable text is no source, it is left out)
                html, unavailable = await self._page_html(article.url, log=log)
                if not known_hour:
                    when, why = self._page_time(html, unavailable, article.url, window, log=log)
                    if when is None:
                        stats.no_time += 1
                        stats.untimed.append(self._rejected(hit, why))
                        continue
                text = await page_text(html)
                if not readable(text, self.settings.foreign_min_words):
                    stats.no_text += 1
                    stats.unreadable.append(
                        self._rejected(hit, unavailable or "page gives too few words of text")
                    )
                    log.info("international_page_without_text", url=article.url[:120])
                    continue
                language = page_language(html)
                if not known_hour:
                    article.published_at = when
                    time_source = "page"
                    stats.page_times += 1
            else:
                article = GoogleNewsArticle(
                    url=entry.google_url,
                    title=entry.feed_title,
                    published_at=entry.published_at or datetime.now(timezone.utc),
                    source_name=entry.source_name,
                    source_country=get_country_from_url(entry.source_url or ""),
                    summary=entry.summary,
                    google_url=entry.google_url,
                )
            candidates.append(
                InternationalArticleCandidate(
                    google_article=article,
                    country=hit.country,
                    keyword_matches=hit.hits,
                    query=hit.query,
                    domain=hit.domain,
                    world_press=hit.world_press,
                    time_source=time_source,
                    check_reason=hit.check_reason,
                    text=text if decode else None,
                    language=language if decode else None,
                )
            )
        return candidates

    async def _page_html(self, url: str, *, log: Any) -> tuple[str | None, str]:
        """The article's page, and else why there is none."""

        try:
            html = await asyncio.wait_for(self.page_fetcher(url), PAGE_TIME_TOTAL_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - one page, not the run
            log.info("international_page_unavailable", url=url[:120], error=type(exc).__name__)
            return None, f"page did not answer ({type(exc).__name__})"
        if not html:
            log.info("international_page_unavailable", url=url[:120])
            return None, "page did not answer or is not public"
        return html, ""

    @staticmethod
    def _page_time(
        html: str | None,
        unavailable: str,
        url: str,
        window: tuple[datetime, datetime] | None,
        *,
        log: Any,
    ) -> tuple[datetime | None, str]:
        """The publication time the article's page names when it lies in ``window``, and else
        why there is none."""

        if not html:
            return None, unavailable or "page did not answer or is not public"
        when = page_published_time(html)
        if when is None:
            log.info("international_page_without_time", url=url[:120])
            return None, "page names no time with an hour and a zone"
        if window is not None and not window[0] <= when < window[1]:
            log.info("international_page_time_outside", url=url[:120], published=when.isoformat())
            return None, f"page time {when:%Y-%m-%d %H:%M} UTC lies outside the days searched"
        return when, ""

    async def _check(
        self,
        event: Event,
        dutch: Sequence[DutchArticle],
        hits: Sequence[SearchHit],
        *,
        story: Sequence[StoryNews] = (),
        log: Any,
    ) -> dict[int, CheckVerdict] | None:
        """The LLM's verdict per headline (from 1); None when it fails or cannot be read."""

        first = dutch[0].published_at if dutch and dutch[0].published_at else event.first_seen_at
        title = event.title or (dutch[0].title if dutch else "")
        prompt = build_check_prompt(
            title=title, first_dutch=first, dutch=dutch, hits=hits, story=story
        )
        try:
            response = await self.llm_client.generate_text(
                prompt=prompt, temperature=0.1, max_tokens=CHECK_MAX_TOKENS
            )
        except Exception as exc:  # noqa: BLE001 - no verdict, nothing is added
            log.warning("international_check_failed", error=str(exc)[:300] or type(exc).__name__)
            return None
        answer = (response.content or "").strip()
        verdicts = parse_check(answer, len(hits), letters=STORY_LETTERS[: len(story)])
        if verdicts is None:
            log.warning("international_check_unreadable", answer=answer[:300])
            return None
        log.info(
            "international_check",
            asked=len(hits),
            same=sum(1 for verdict in verdicts.values() if verdict.same),
        )
        return verdicts

    async def _dutch_articles(self, session: AsyncSession, event_id: int) -> list[DutchArticle]:
        """The item's Dutch articles, oldest first (talk show pieces left out)."""

        stmt = (
            select(
                Article.source_name,
                Article.title,
                Article.published_at,
                Article.fetched_at,
                Article.content,
                Article.is_international,
                Article.source_metadata,
            )
            .join(EventArticle, EventArticle.article_id == Article.id)
            .where(EventArticle.event_id == event_id)
        )
        articles: list[DutchArticle] = []
        for row in (await session.execute(stmt)).all():
            metadata = row.source_metadata if isinstance(row.source_metadata, dict) else {}
            if (
                row.is_international
                or metadata.get("talkshow")
                or metadata.get("media_type") == "persbericht"
            ):
                continue
            articles.append(
                DutchArticle(
                    outlet=row.source_name or "unknown",
                    title=row.title,
                    published_at=_as_aware(row.published_at or row.fetched_at),
                    text=(row.content or "")[: CHECK_SNIPPET_CHARS * 4],
                )
            )
        far = datetime.max.replace(tzinfo=timezone.utc)
        return sorted(articles, key=lambda article: article.published_at or far)

    @staticmethod
    def _rejected(hit: SearchHit, reason: str) -> RejectedArticle:
        return RejectedArticle(
            title=hit.entry.title,
            outlet=hit.entry.source_name or hit.domain or "unknown",
            search_country=hit.country.iso_code,
            published_at=hit.entry.published_at,
            reason=reason,
            world_press=hit.world_press is not None,
        )

    @staticmethod
    def _planned(candidate: InternationalArticleCandidate) -> PlannedArticle:
        ga = candidate.google_article
        outlet = candidate.world_press
        return PlannedArticle(
            title=ga.title,
            outlet=ga.source_name,
            domain=candidate.domain or _extract_domain(ga.url),
            country=outlet.country if outlet is not None else ga.source_country,
            search_country=candidate.country.iso_code,
            published_at=ga.published_at,
            query=candidate.query,
            world_press=outlet is not None,
            url=ga.url,
            time_source=candidate.time_source,
            check_reason=candidate.check_reason,
        )

    async def _get_item_sources(self, session: AsyncSession, event_id: int) -> ItemSources:
        """The outlets the item has (domains and names), how many Dutch outlets bring it (a talk
        show piece does not count) and whether it has a world-press article."""

        stmt = (
            select(
                Article.url,
                Article.source_name,
                Article.is_international,
                Article.source_metadata,
            )
            .join(EventArticle, EventArticle.article_id == Article.id)
            .where(EventArticle.event_id == event_id)
        )
        rows = (await session.execute(stmt)).all()
        keys: set[str] = set()
        dutch: set[str] = set()
        has_world_press = False
        for row in rows:
            metadata = row.source_metadata if isinstance(row.source_metadata, dict) else {}
            keys |= _outlet_keys(_extract_domain(row.url or ""), row.source_name)
            if metadata.get("world_press"):
                has_world_press = True
            if (
                not row.is_international
                and not metadata.get("talkshow")
                and metadata.get("media_type") != "persbericht"
                and row.source_name
            ):
                dutch.add(row.source_name.strip().lower())
        return ItemSources(
            outlet_keys=keys, dutch_outlets=len(dutch), has_world_press=has_world_press
        )

    async def _get_countries_from_insight(self, session: AsyncSession, event_id: int) -> list[str]:
        """Extract detected countries from LLM insight if not on event."""
        stmt = (
            select(LLMInsight.involved_countries)
            .where(LLMInsight.event_id == event_id)
            .where(LLMInsight.involved_countries.isnot(None))
            .order_by(LLMInsight.generated_at.desc())
            .limit(1)
        )
        result = await session.execute(stmt)
        row = result.scalar_one_or_none()

        if not row:
            return []

        # involved_countries is List[Dict] with iso_code keys
        return [c.get("iso_code") for c in row if c.get("iso_code")]

    async def _get_existing_source_countries(
        self, session: AsyncSession, event_id: int
    ) -> set[str]:
        """Get source countries of articles already linked to this event."""
        stmt = (
            select(Article.source_country)
            .join(EventArticle, EventArticle.article_id == Article.id)
            .where(EventArticle.event_id == event_id)
            .where(Article.source_country.isnot(None))
            .distinct()
        )
        result = await session.execute(stmt)
        return {row[0] for row in result.fetchall() if row[0]}

    async def _extract_keywords(self, session: AsyncSession, event: Event) -> list[str]:
        """Extract search keywords for international news search.

        Strategy:
        1. FIRST: Use LLM-generated English search keywords (best for international)
        2. FALLBACK: Named entities (PERSON, ORG, GPE) from centroid
        3. LAST RESORT: Title words (less effective for international search)
        """
        # Try to get LLM-generated keywords from insight
        keywords = await self._get_search_keywords_from_insight(session, event.id)
        if keywords:
            return keywords[:5]

        # Fallback: Extract from named entities (work across languages)
        keywords = []
        if event.centroid_entities:
            for entity in event.centroid_entities[:15]:
                text = entity.get("text", "")
                label = entity.get("label", "")
                if label in ("PERSON", "ORG", "GPE") and text and len(text) > 2:
                    keywords.append(text)
                    if len(keywords) >= 4:
                        break

        # Last resort: Title words (skip Dutch stopwords)
        if len(keywords) < 3 and event.title:
            title_words = [
                w.strip(".,!?:;\"'()[]")
                for w in event.title.split()
                if len(w) > 3 and w.lower() not in DUTCH_STOPWORDS
            ]
            for word in title_words[:3]:
                if word not in keywords:
                    keywords.append(word)
                    if len(keywords) >= 5:
                        break

        # Deduplicate
        seen = set()
        unique = []
        for kw in keywords:
            if kw.lower() not in seen:
                seen.add(kw.lower())
                unique.append(kw)
        return unique[:5]

    async def _get_search_keywords_from_insight(
        self, session: AsyncSession, event_id: int
    ) -> list[str]:
        """Get LLM-generated English search keywords from the newest insight (one row per provider:
        an old provider's row would hold the keywords of an older analysis)."""
        row = await _newest_prompt_metadata(session, event_id)
        keywords = row.get("search_keywords", [])
        if keywords and isinstance(keywords, list):
            return [k for k in keywords if isinstance(k, str)]
        return []

    def _count_keyword_matches(self, title: str, keywords: list[str]) -> int:
        """Count how many keywords appear in the article title."""
        title_lower = title.lower()
        return sum(1 for kw in keywords if kw.lower() in title_lower)

    def _create_article_from_candidate(self, candidate: InternationalArticleCandidate) -> Article:
        """Create an Article model from a GoogleNewsArticle."""
        ga = candidate.google_article
        source_metadata: dict[str, Any] = {
            "google_news_url": ga.google_url,
            "search_country": candidate.country.iso_code,  # Country we searched in
            "search_country_name": candidate.country.name,
        }
        if candidate.query:
            source_metadata["search_query"] = candidate.query
        if candidate.world_press is not None:
            source_metadata["world_press"] = True
        if candidate.language:
            source_metadata["language"] = candidate.language
        return Article(
            guid=f"gnews:{ga.url}",  # Synthetic GUID for Google News
            url=ga.url,
            title=ga.title,
            # Google's line (the headline with the outlet) is what the website shows; the page's
            # text is the article's content and stays local (Story 14.57, publish_service)
            summary=ga.summary,
            content=candidate.text or ga.summary or "",
            source_name=ga.source_name,
            source_metadata=source_metadata,
            published_at=ga.published_at,
            fetched_at=datetime.now(timezone.utc),
            is_international=True,
            # Use the validated source_country from GoogleNewsArticle
            # This is None if the URL's TLD doesn't match the search country;
            # a world-press outlet has its country in world_press.yaml (nytimes.com: US)
            source_country=(
                candidate.world_press.country
                if candidate.world_press is not None
                else ga.source_country
            ),
        )


# Singleton instance
_service: InternationalEnrichmentService | None = None


def get_international_enrichment_service() -> InternationalEnrichmentService:
    """Get the singleton InternationalEnrichmentService instance."""
    global _service
    if _service is None:
        _service = InternationalEnrichmentService()
    return _service


__all__ = [
    "EnrichmentResult",
    "InternationalEnrichmentService",
    "PlannedArticle",
    "WorldPressOutlet",
    "dated_query",
    "get_international_enrichment_service",
    "headline_matches",
    "load_world_press",
    "newest_search_queries",
]
