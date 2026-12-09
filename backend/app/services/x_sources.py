"""Vind meer op X (Story 14.50): search posts about one news item, as cheap and complete as it goes.

For one news item, on request (never for every item by itself):

1. Free search: Google lists posts on X (`x_web_search`, a browser, no key), Bluesky's own
   search gives its posts (`bluesky_search`) and Mastodon's hashtag timelines give theirs
   (`mastodon_search`).
2. Paid search, only with the switch "Betaald zoeken op X" in Beheer on (`llm_config`
   `x_search_paid`, read on every search, off by default) and only when the free search brought
   fewer than `GROK_WHEN_FEWER` posts that can go to the check: Grok's `x_search` (about $0.11 a
   news item), until `GROK_DAILY_USD` is spent that day.
3. The app reads every post itself from its address (`social_posts.read_post`): text, writer and
   time never come from the search. What falls outside the days of the news, forwards an article,
   is an outlet's own account, a retweet or already with the item, goes.
4. One LLM call per `BATCH` posts says what each adds to the summary (`llm/post_check.py`,
   step `post_check`, provider `llm_config.provider_post_check`, else the factual step's).
5. What adds something is stored with the item (`SocialPostService`, `found_by` google, bluesky,
   mastodon or grok; the website says "Gevonden met AI.") and placed in an angle (`place_posts`).

`dry_run` does all of it and stores nothing.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.ingestion.profiles import load_source_profiles
from backend.app.llm.post_check import (
    BATCH,
    PostToCheck,
    PostVerdicts,
    apply_post_check,
    post_check_prompt,
)
from backend.app.services.background_sources import public_body
from backend.app.services.social_posts import (
    PLATFORM_NAMES,
    POST_SOURCES,
    Post,
    PostError,
    SocialPostService,
    parse_post_url,
    read_post,
)
from backend.app.services.x_web_search import SearchBlockedError, status_links

logger = structlog.get_logger(__name__)

# The switch in Beheer for what costs money per search (llm_config, "true"/"false")
PAID_SEARCH_KEY = "x_search_paid"
# Grok is asked only when the free search leaves fewer posts than this for the check
GROK_WHEN_FEWER = 4
GROK_DAILY_USD = 1.0
GROK_MODEL = "grok-4.3"
GROK_URL = "https://api.x.ai/v1/responses"
GROK_TICKS_PER_USD = 1e10
GROK_MAX_POSTS = 8
WINDOW_BEFORE = timedelta(days=1)
WINDOW_AFTER = timedelta(days=4)
# At most this many posts go to the check, and this many are kept with a news item per search
MAX_CHECKED = 36
MAX_KEPT = 8
NAMES_FOR_SEARCH = 2
STATE_FILE = Path(__file__).resolve().parents[3] / "data" / "x_sources_state.json"

GROK_PROMPT = """Je zoekt op X naar posts over één nieuwsfeit. Je kiest niet: een ander beoordeelt alles wat je vindt.

Het nieuws: {title}
Eerste artikel: {first}
Waar het over gaat: {summary}

Doe twee zoekopdrachten op posts (x_keyword_search of x_semantic_search, elk hoogstens 10 posts), met
verschillende woorden. Zoek geen accounts op (geen x_user_search).

Geef daarna ALLE posts die je vond en die over dit nieuws gaan, ook meningen, ook als je ze zwak vindt.
Laat alleen weg: accounts van kranten, omroepen en nieuwssites, en posts over iets anders.
Per post één regel, precies zo, en geen andere tekst:
https://x.com/<account>/status/<id>"""

# Never a news site, whatever a feed or an article address says
PLATFORMS = frozenset(
    {
        "",
        "x.com",
        "twitter.com",
        "youtube.com",
        "youtu.be",
        "bsky.app",
        "google.com",
        "facebook.com",
    }
    | {"substack.com", "instagram.com", "linkedin.com", "t.co", "wikipedia.org"}
    # Copies of X (a source reads an X account through xcancel), other platforms, no news
    | {"xcancel.com", "nitter.net", "threads.net", "threads.com", "reddit.com", "tiktok.com"}
    | {"mastodon.social", "mastodon.nl", "medium.com", "spotify.com", "apple.com", "omny.fm"}
    | {"imdb.com", "tradingview.com", "biggo.com"}
)
# News and opinion sites that are no source of the app (owner 2026-12-08: "Joop mag erbij", "staan
# de anderen er ook bij"): a post that links to them forwards an article, and their own account is
# no find. The sources of the app and every outlet of the last 60 days count by themselves; these
# are the Dutch and Flemish ones the app does not read. Joop's articles are on bnnvara.nl/joop.
OTHER_NEWS_SITES = frozenset(
    # National: newspapers, opinion, radio, television, agencies, aggregators
    {"joop.nl", "bnnvara.nl", "tpo.nl", "fd.nl", "nd.nl", "rd.nl", "metronieuws.nl", "bnr.nl"}
    | {"hartvannederland.nl", "nltimes.nl", "dutchnews.nl", "nieuws.nl", "anp.nl", "msn.com"}
    | {"npo.nl", "nporadio1.nl", "avrotros.nl", "kro-ncrv.nl", "vpro.nl", "human.nl", "eo.nl"}
    | {"ntr.nl", "omroepmax.nl", "maxvandaag.nl", "powned.tv", "wnl.tv", "ongehoordnederland.tv"}
    | {"hpdetijd.nl", "investico.nl", "sargasso.nl", "blckbx.tv", "frontnieuws.com"}
    | {"tweakers.net", "businessinsider.nl", "quotenet.nl"}
    # Regional newspapers and broadcasters
    | {"dvhn.nl", "lc.nl", "frieschdagblad.nl", "limburger.nl", "pzc.nl", "bndestem.nl"}
    | {"tubantia.nl", "gelderlander.nl", "bd.nl", "ed.nl", "destentor.nl", "gooieneemlander.nl"}
    | {"noordhollandsdagblad.nl", "haarlemsdagblad.nl", "leidschdagblad.nl", "ijmuidercourant.nl"}
    | {"rtvnoord.nl", "omropfryslan.nl", "rtvdrenthe.nl", "rtvoost.nl", "omroepgelderland.nl"}
    | {"rtvutrecht.nl", "nhnieuws.nl", "at5.nl", "omroepwest.nl", "rijnmond.nl", "omroepzeeland.nl"}
    | {"omroepbrabant.nl", "l1.nl", "omroepflevoland.nl"}
    # Flanders
    | {"vrt.be", "hln.be", "standaard.be", "demorgen.be", "nieuwsblad.be", "gva.be", "hbvl.be"}
    | {"tijd.be", "knack.be", "apache.be", "dewereldmorgen.be", "bruzz.be"}
)
# Their accounts on X by name (a handle or name that is one of these, see is_outlet_account);
# names that are also a common word (Metro, Quote, Max) stay out
OTHER_OUTLET_NAMES = frozenset(
    {"Joop", "ThePostOnline", "Het Financieele Dagblad", "Nederlands Dagblad", "BNR Nieuwsradio"}
    | {"Reformatorisch Dagblad", "EenVandaag", "Nieuwsuur", "Hart van Nederland", "Zembla"}
    | {"Ongehoord Nederland", "PowNed", "Omroep West", "NH Nieuws", "Omroep Brabant"}
    | {"Omroep Gelderland", "RTV Utrecht", "RTV Noord", "RTV Oost", "RTV Drenthe", "Rijnmond"}
    | {"Dagblad van het Noorden", "Leeuwarder Courant", "De Limburger", "Tubantia"}
    | {"De Gelderlander", "Brabants Dagblad", "Eindhovens Dagblad", "De Stentor", "BN DeStem"}
    | {"Noordhollands Dagblad", "Haarlems Dagblad", "VRT NWS", "De Standaard", "De Morgen"}
    | {"Het Nieuwsblad", "Knack", "Tweakers", "NL Times", "DutchNews"}
)
# bbc.co.uk, abc.net.au: the site is three labels
_SECOND_LEVEL = frozenset({"co", "com", "net", "org", "gov", "ac", "edu", "or", "ne", "go"})
# Never a news site: a government, a university or the army (a foreign outlet list from Google
# News holds nasa.gov and gov.uk); Dutch public bodies by public_body
_OFFICIAL_LABELS = frozenset({"gov", "edu", "mil"})
_LETTERS = re.compile(r"[^a-z0-9]+")


class PostSearchError(Exception):
    """The news item cannot be searched (unknown, no analysis yet)."""


@dataclass(slots=True)
class NewsItem:
    """What the search and the check need of a news item."""

    id: int
    title: str
    first: datetime
    summary: str
    headlines: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    # Sites and names of news outlets: their accounts and their articles are no find
    news_sites: set[str] = field(default_factory=set)
    outlet_names: set[str] = field(default_factory=set)
    # Posts already with the item, by number
    stored: set[str] = field(default_factory=set)


def site(url: str) -> str:
    labels = (urlsplit(url).hostname or "").lower().split(".")
    keep = 3 if len(labels) > 2 and labels[-2] in _SECOND_LEVEL else 2
    return ".".join(labels[-keep:])


def news_sites_of(sites: Iterable[str]) -> set[str]:
    """The news sites among these: never a platform where anyone writes, never a government, a
    university or a public body (a post that links to one gives a source, it forwards no article).
    """

    return {
        name
        for name in sites
        if name not in PLATFORMS
        and not _OFFICIAL_LABELS & set(name.split("."))
        and not public_body(f"https://{name}/")
    }


def configured_sites() -> set[str]:
    """The sites of every source in source_profiles.yaml: a source that has not polled yet (NRC
    and the magazines while the news was paused) has no row in news_sources and no articles."""

    try:
        profiles = load_source_profiles()
    except Exception as exc:  # noqa: BLE001 - the other lists still count
        logger.warning("source_profiles_unreadable", error=str(exc)[:200])
        return set()
    return {site(str(profile.feed_url)) for profile in profiles.values() if profile.feed_url}


def _key(value: str) -> str:
    return _LETTERS.sub("", value.lower())


def is_outlet_account(handle: str, name: str, outlet_names: set[str]) -> bool:
    """An account of a newspaper, broadcaster or news site: its handle or name is an outlet's."""

    keys = {_key(outlet) for outlet in outlet_names}
    keys = {key for key in keys if len(key) >= 3}
    account = {_key(handle), _key(name)}
    return bool(account & keys) or any(
        _key(handle).startswith(key) and len(key) >= 5 for key in keys
    )


def drop_reason(post: Post, item: NewsItem) -> str | None:
    """Why a post that was read does not go to the check, or None."""

    first = item.first if item.first.tzinfo else item.first.replace(tzinfo=timezone.utc)
    if post.ref.post_id in item.stored:
        return "staat er al bij"
    if post.published_at is None:
        return "geen tijd"
    if not first - WINDOW_BEFORE <= post.published_at <= first + WINDOW_AFTER:
        return "buiten het venster"
    if post.text.startswith("RT @"):
        return "retweet"
    if is_outlet_account(post.ref.handle, post.name, item.outlet_names):
        return "account van een outlet"
    if any(site(link) in item.news_sites for link in post.links):
        return "stuurt een artikel door"
    return None


def to_check(post: Post) -> PostToCheck:
    quoted = post.quoted or {}
    return PostToCheck(
        platform=PLATFORM_NAMES.get(post.ref.platform, post.ref.platform),
        name=post.name,
        handle=post.ref.handle,
        text=post.text,
        at=post.published_at,
        bio=post.bio,
        reply=post.reply,
        clipped=post.clipped,
        quoted_name=quoted.get("name"),
        quoted_text=quoted.get("text"),
    )


# ---------------------------------------------------------------------- paid search (Grok)
def grok_spent_today(path: Path = STATE_FILE, today: date | None = None) -> float:
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        return 0.0
    day = (today or date.today()).isoformat()
    return float(state.get("grok_usd", 0.0)) if state.get("day") == day else 0.0


def note_grok_spent(usd: float, path: Path = STATE_FILE, today: date | None = None) -> float:
    total = grok_spent_today(path, today) + usd
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"day": (today or date.today()).isoformat(), "grok_usd": total}))
    return total


async def grok_search(
    item: NewsItem, key: str, client: httpx.AsyncClient
) -> tuple[list[str], float]:
    """Addresses of posts Grok's x_search found, and what the call cost in dollars."""

    body = {
        "model": GROK_MODEL,
        "input": [
            {
                "role": "user",
                "content": GROK_PROMPT.format(
                    title=item.title,
                    first=item.first.strftime("%Y-%m-%d %H:%M"),
                    summary=item.summary[:700],
                ),
            }
        ],
        "tools": [
            {
                "type": "x_search",
                "from_date": (item.first - WINDOW_BEFORE).strftime("%Y-%m-%d"),
                "to_date": (item.first + WINDOW_AFTER).strftime("%Y-%m-%d"),
            }
        ],
    }
    response = await client.post(
        GROK_URL, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=300
    )
    response.raise_for_status()
    data = response.json()
    answer = "".join(
        part.get("text", "")
        for entry in data.get("output", [])
        if entry.get("type") == "message"
        for part in entry.get("content", [])
    )
    usd = (data.get("usage") or {}).get("cost_in_usd_ticks", 0) / GROK_TICKS_PER_USD
    urls = [f"https://x.com/{handle}/status/{post_id}" for handle, post_id in status_links(answer)]
    return urls[:GROK_MAX_POSTS], usd


# ---------------------------------------------------------------------- the finder
SearchX = Callable[..., Awaitable[Sequence[Any]]]
ReadPost = Callable[[str, httpx.AsyncClient | None], Awaitable[Post]]


class PostFinder:
    """Searches, reads, checks and stores the posts of one news item."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        *,
        llm_client: Any | None = None,
        search_google: SearchX | None = None,
        search_bluesky: SearchX | None = None,
        search_mastodon: SearchX | None = None,
        reader: ReadPost = read_post,
        posts: SocialPostService | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._llm_client = llm_client
        self._search_google = search_google
        self._search_bluesky = search_bluesky
        self._search_mastodon = search_mastodon
        self._reader = reader
        self._posts = posts

    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        if self._session_factory is None:
            from backend.app.db.session import get_sessionmaker

            self._session_factory = get_sessionmaker()
        return self._session_factory

    @property
    def llm_client(self) -> Any:
        if self._llm_client is None:
            from backend.app.llm.providers import StepLLMClient

            self._llm_client = StepLLMClient(
                "provider_post_check", fallback_keys=("provider_factual",), step="post_check"
            )
        return self._llm_client

    @property
    def posts(self) -> SocialPostService:
        if self._posts is None:
            self._posts = SocialPostService(self._sessions())
        return self._posts

    async def paid_search_on(self) -> bool:
        """The switch in Beheer; off when it cannot be read."""

        from backend.app.services.llm_config_service import get_llm_config_service

        try:
            return await get_llm_config_service().get_bool(PAID_SEARCH_KEY, False, use_cache=False)
        except Exception as exc:  # noqa: BLE001 - no database: nothing that costs money
            logger.debug("paid_search_flag_unavailable", error=str(exc))
            return False

    async def load(self, event_id: int) -> NewsItem:
        async with self._sessions()() as session:
            row = (
                await session.execute(
                    text(
                        """
                        select e.title,
                               (select i.summary from llm_insights i where i.event_id = e.id
                                 order by i.generated_at desc limit 1) as summary,
                               (select min(a.published_at) from event_articles ea
                                  join articles a on a.id = ea.article_id
                                 where ea.event_id = e.id) as first
                          from events e where e.id = :id
                        """
                    ),
                    {"id": event_id},
                )
            ).first()
            if row is None:
                raise PostSearchError(f"Nieuwsitem {event_id} bestaat niet")
            if not row.summary or row.first is None:
                raise PostSearchError(f"Nieuwsitem {event_id} heeft nog geen analyse")
            articles = (
                await session.execute(
                    text(
                        """
                        select a.title, a.url, a.source_name, coalesce(a.is_international, false) as foreign
                          from event_articles ea join articles a on a.id = ea.article_id
                         where ea.event_id = :id
                        """
                    ),
                    {"id": event_id},
                )
            ).all()
            names = (
                await session.execute(
                    text(
                        """
                        select name from event_entities
                         where event_id = :id and kind in ('person', 'org') and article_count >= 2
                         order by salience desc nulls last limit :n
                        """
                    ),
                    {"id": event_id, "n": NAMES_FOR_SEARCH},
                )
            ).scalars()
            sources = (
                await session.execute(text("select display_name, feed_url from news_sources"))
            ).all()
            # An outlet without a row in news_sources still has its articles here; a foreign outlet
            # of the last 60 days (Google News) counts by its site, not by its name ("Metro")
            recent = (
                await session.execute(
                    text(
                        """
                        select distinct source_name, substring(url from '://([^/]+)') as host,
                               coalesce(is_international, false) as foreign
                          from articles
                         where published_at > now() - interval '60 days'
                        """
                    )
                )
            ).all()
            stored = (
                await session.execute(
                    text(
                        "select url from event_documents"
                        " where event_id = :id and source = any(:sources)"
                    ),
                    {"id": event_id, "sources": list(POST_SOURCES)},
                )
            ).scalars()
            first = row.first if row.first.tzinfo else row.first.replace(tzinfo=timezone.utc)
            item = NewsItem(
                id=event_id,
                title=row.title,
                first=first,
                summary=row.summary,
                headlines=[a.title for a in articles if a.title and not a.foreign],
                names=[name for name in names if name],
                news_sites=news_sites_of(
                    {site(s.feed_url) for s in sources if s.feed_url}
                    | {site(a.url) for a in articles if a.url}
                    | {site(f"https://{r.host}") for r in recent if r.host}
                    | configured_sites()
                    | OTHER_NEWS_SITES
                ),
                outlet_names={s.display_name for s in sources if s.display_name}
                | {a.source_name for a in articles if a.source_name}
                | {r.source_name for r in recent if r.source_name and not r.foreign}
                | OTHER_OUTLET_NAMES,
                stored={ref.post_id for url in stored if (ref := parse_post_url(url))},
            )
        return item

    async def _free_search(self, item: NewsItem, note: dict[str, Any]) -> dict[str, str]:
        """Addresses from Google, Bluesky and Mastodon, each with who found it."""

        found: dict[str, str] = {}
        # A platform switched off in Beheer is not searched (INFRA-4)
        from backend.app.services.source_list import SourceListService

        off = await SourceListService(self._session_factory).off("platform")
        google = self._search_google
        if google is None:
            from backend.app.services.x_web_search import search_x_posts as google
        try:
            for post in (
                []
                if "x" in off
                else await google(
                    item.title, item.first, names=item.names, headlines=item.headlines
                )
            ):
                found.setdefault(post.url, "google")
        except SearchBlockedError:
            note["google"] = "captcha"
        except Exception as exc:  # noqa: BLE001 - no browser, Google down: Bluesky still counts
            note["google"] = f"mislukt: {str(exc)[:200]}"
        note["google_found"] = len(found)
        bluesky = self._search_bluesky
        if bluesky is None:
            from backend.app.services.bluesky_search import search_bluesky_posts as bluesky
        before = len(found)
        try:
            for post in (
                []
                if "bluesky" in off
                else await bluesky(item.title, item.first, news_sites=item.news_sites)
            ):
                found.setdefault(post.url, "bluesky")
        except Exception as exc:  # noqa: BLE001 - Bluesky down: X still counts
            note["bluesky"] = f"mislukt: {str(exc)[:200]}"
        note["bluesky_found"] = len(found) - before
        mastodon = self._search_mastodon
        if mastodon is None:
            from backend.app.services.mastodon_search import search_mastodon_posts as mastodon
        before = len(found)
        try:
            for post in (
                []
                if "mastodon" in off
                else await mastodon(item.title, item.first, news_sites=item.news_sites)
            ):
                found.setdefault(post.url, "mastodon")
        except Exception as exc:  # noqa: BLE001 - Mastodon down: X and Bluesky still count
            note["mastodon"] = f"mislukt: {str(exc)[:200]}"
        note["mastodon_found"] = len(found) - before
        return found

    async def _read(
        self, found: dict[str, str], item: NewsItem, client: httpx.AsyncClient
    ) -> tuple[list[tuple[Post, str]], list[dict[str, str]]]:
        candidates: list[tuple[Post, str]] = []
        dropped: list[dict[str, str]] = []
        seen: set[str] = set()
        for url, finder in found.items():
            ref = parse_post_url(url)
            if ref is None or ref.post_id in seen:
                continue
            seen.add(ref.post_id)
            if ref.post_id in item.stored:
                dropped.append({"url": url, "reason": "staat er al bij"})
                continue
            try:
                post = await self._reader(url, client)
            except PostError as exc:
                dropped.append({"url": url, "reason": f"niet te lezen: {str(exc)[:120]}"})
                continue
            reason = drop_reason(post, item)
            if reason:
                dropped.append({"url": post.ref.url, "reason": reason})
            else:
                candidates.append((post, finder))
        return candidates, dropped

    async def _check(
        self, item: NewsItem, candidates: list[tuple[Post, str]], correlation_id: str | None
    ) -> list[dict[str, str] | None]:
        verdicts: list[dict[str, str] | None] = []
        for start in range(0, len(candidates), BATCH):
            batch = [to_check(post) for post, _ in candidates[start : start + BATCH]]
            try:
                result = await self.llm_client.generate_json(
                    post_check_prompt(item.title, item.summary, batch),
                    PostVerdicts,
                    correlation_id=correlation_id,
                )
                verdicts.extend(apply_post_check(len(batch), result.payload))
            except Exception as exc:  # noqa: BLE001 - a failed check keeps nothing of its batch
                logger.warning(
                    "post_check_failed", event_id=item.id, posts=len(batch), error=str(exc)[:300]
                )
                verdicts.extend([None] * len(batch))
        return verdicts

    async def find(
        self,
        event_id: int,
        *,
        dry_run: bool = False,
        grok: bool = True,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        """Search posts about one news item and keep what adds something to it."""

        item = await self.load(event_id)
        note: dict[str, Any] = {"event_id": event_id, "title": item.title, "dry_run": dry_run}
        found = await self._free_search(item, note)
        async with httpx.AsyncClient(
            timeout=30.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}
        ) as client:
            candidates, dropped = await self._read(found, item, client)

            note["paid"] = "uit"
            if grok and len(candidates) < GROK_WHEN_FEWER and await self.paid_search_on():
                from backend.app.core.config import get_settings

                key = get_settings().xai_api_key
                spent = grok_spent_today()
                if not key:
                    note["paid"] = "geen sleutel (XAI_API_KEY)"
                elif spent >= GROK_DAILY_USD:
                    note["paid"] = f"dagbudget op (${spent:.2f})"
                else:
                    try:
                        urls, usd = await grok_search(item, key, client)
                    except (httpx.HTTPError, ValueError) as exc:
                        note["paid"] = f"mislukt: {str(exc)[:200]}"
                    else:
                        note["paid"] = f"Grok, ${usd:.3f} (vandaag ${note_grok_spent(usd):.2f})"
                        note["grok_found"] = len(urls)
                        extra = {url: "grok" for url in urls if url not in found}
                        more, gone = await self._read(extra, item, client)
                        candidates += [
                            (post, finder)
                            for post, finder in more
                            if post.ref.post_id not in {p.ref.post_id for p, _ in candidates}
                        ]
                        dropped += gone
            elif grok and len(candidates) >= GROK_WHEN_FEWER:
                note["paid"] = "niet nodig"

        candidates = candidates[:MAX_CHECKED]
        verdicts = await self._check(item, candidates, correlation_id) if candidates else []
        kept: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        for (post, finder), verdict in zip(candidates, verdicts, strict=True):
            entry = {"url": post.ref.url, "writer": post.name, "found_by": finder}
            if verdict is None:
                rejected.append(entry)
            else:
                kept.append({**entry, **verdict})
        kept = kept[:MAX_KEPT]

        stored = 0
        if kept and not dry_run:
            for entry in kept:
                try:
                    await self.posts.add(
                        event_id,
                        entry["url"],
                        kind=entry["kind"],
                        adds=entry["adds"],
                        found_by=entry["found_by"],
                    )
                    stored += 1
                except PostError as exc:
                    entry["error"] = str(exc)[:200]
            if stored:
                await self._place(event_id, correlation_id)
        note.update(
            found=len(found) + note.get("grok_found", 0),
            dropped=dropped,
            checked=len(candidates),
            kept=kept,
            rejected=rejected,
            stored=stored,
        )
        logger.info(
            "post_search_done",
            event_id=event_id,
            found=note["found"],
            checked=len(candidates),
            kept=len(kept),
            stored=stored,
            paid=note["paid"],
            dry_run=dry_run,
            correlation_id=correlation_id,
        )
        return note

    async def _place(self, event_id: int, correlation_id: str | None) -> None:
        from backend.app.services.insight_service import InsightService

        try:
            await InsightService().place_posts(event_id, correlation_id=correlation_id)
        except Exception as exc:  # noqa: BLE001 - a post without an angle still shows
            logger.warning("post_search_place_failed", event_id=event_id, error=str(exc)[:300])


_finder: PostFinder | None = None


def get_post_finder() -> PostFinder:
    global _finder
    if _finder is None:
        _finder = PostFinder()
    return _finder
