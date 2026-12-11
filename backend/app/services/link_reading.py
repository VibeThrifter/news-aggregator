"""Eén stap doorklikken: what stands on the page a claim links to (2026-12-10).

GeenStijl wrote on 9 December that vote harvesting "bleek toevallig een decennia oude traditie in
de lokale Turkse gemeenschap", with a link on those words to its own earlier piece, which rested on
NRC's reconstruction of April (two former council members, observers in 2014). The analysis did not
have the link and wrote "geen link naar bronnen". Since then the analysis sees every link with the
words it stands on (``source_metadata.link_refs``); this module reads the page behind a few of
them, without AI: the passage that shares the most words with the article's sentence around the
link, the page's title, and at most two links that passage passes on (the next step of the chain:
GeenStijl → its earlier piece → NRC). The analysis can then say what the link gives, instead of
"de bron is niet nagegaan".

Only with the switch ``links_in_analysis`` in Beheer (off by default; measure first:
``scripts/measure_link_reading.py``). At most ``MAX_LINKS_PER_ITEM`` pages per news item, only
public hosts, no posts or videos (they have their own route), no public-body documents while
``documents_in_analysis`` reads them. Pages are kept in memory for a day: the factual and the
critical step read the same links.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import urlsplit

import httpx
import trafilatura

from backend.app.core.logging import get_logger
from backend.app.ingestion import ArticleFetchError, ArticleParseError, fetch_article_html
from backend.app.ingestion.parser import parse_article_html, site_of
from backend.app.ingestion.profiles import SourceProfile, load_source_profiles
from backend.app.services.background_sources import public_body

logger = get_logger(__name__)

SWITCH_KEY = "links_in_analysis"
# Pages read per news item (over all its selected articles)
MAX_LINKS_PER_ITEM = 3
# The passage of a linked page the analysis reads
PASSAGE_CHARS = 350
# Links of the page passed on (the next step of the chain): those in the passage first, then the
# page's other links to other sites (GeenStijl's earlier piece names NRC two sentences before)
ONWARD_LINKS = 2
FETCH_TIMEOUT = 15.0
CACHE_SECONDS = 24 * 3600
# A passage needs this much in common with the claim's sentence (the link's words count double)
# and at least MIN_SHARED_WORDS different words, else the page's start is given
MIN_PASSAGE_SCORE = 3.0
MIN_SHARED_WORDS = 2
# A sentence whose words are this much the page's title is the headline again
TITLE_OVERLAP = 0.8
# Posts, videos and platforms: social_posts.py reads posts; a video has no text
SKIP_SITES = frozenset(
    {
        "x.com",
        "twitter.com",
        "bsky.app",
        "youtube.com",
        "youtu.be",
        "instagram.com",
        "facebook.com",
        "tiktok.com",
        "linkedin.com",
        "t.me",
        "threads.net",
        "reddit.com",
        "spotify.com",
        "vimeo.com",
    }
)
NO_PAGE = re.compile(r"\.(?:pdf|docx?|xlsx?|pptx?|zip|jpe?g|png|gif|mp[34])(?:$|\?)", re.IGNORECASE)
SENTENCE_END = re.compile(r"(?<=[.!?…])[\"'”’)]*\s+|\n+")
WORD = re.compile(r"[a-zà-ÿ0-9]+(?:-[a-zà-ÿ0-9]+)*", re.IGNORECASE)
# Frequent Dutch words of four letters or more: shared, they say nothing
STOPWORDS = frozenset(
    """aan alle alles also andere anders bij daar daarom dan dat deze dezelfde die dit door
    echter een eens eerst elke en enige enkele er geen haar heeft hebben heel hier hierbij hij hoe
    hun ieder iets ik in is jaar jaren juist kan kunnen maar meer meest men met mijn moet moeten
    naar niet niets nog nu of om omdat onder ons onze ook op over echt sinds staat steeds tegen
    toch toen tot tussen uit veel voor vooral waar waarom want was wat weer wel werd werden wie
    wij wordt worden zal zelf zich zijn zijnde zoals zodat zou zouden zullen volgens daarna eerder
    later alleen iemand maakt maken gaat gaan komen komt kwam laten liet nieuwe nieuw grote groot
    twee drie hebt heb hadden had waren wilde willen zegt zeggen zei""".split()
)


@dataclass
class LinkReading:
    """What the analysis reads of one linked page."""

    url: str
    title: str = ""
    passage: str = ""
    # The passage is the page's start: nothing in it shares enough words with the claim
    start_only: bool = False
    # '"<words>" → <url>' of the links the passage passes on
    onward: list[str] = field(default_factory=list)


async def links_on() -> bool:
    """The switch in Beheer: the analysis reads the pages a few links go to."""

    from backend.app.services.llm_config_service import get_llm_config_service

    try:
        return await get_llm_config_service().get_bool(SWITCH_KEY, False)
    except Exception as exc:  # no database (tests, scripts)
        logger.debug("links_switch_unavailable", error=str(exc))
        return False


# ---------------------------------------------------------------------------------------------
# Which links


def readable(url: str, *, with_documents: bool = False) -> bool:
    """A page this module reads: http(s), no post, video or file, no public-body document while
    the documents switch reads those."""

    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if site_of(parts.hostname) in SKIP_SITES or NO_PAGE.search(parts.path):
        return False
    return not (with_documents and public_body(url))


def claim_sentence(text: str, words: str) -> str:
    """The sentence of ``text`` the link's words stand in; the words alone when not found."""

    flat = " ".join(text.split())
    if not words:
        return ""
    at = flat.casefold().find(words.casefold())
    if at < 0:
        return words
    start = max(flat.rfind(". ", 0, at), flat.rfind("! ", 0, at), flat.rfind("? ", 0, at))
    start = start + 2 if start >= 0 else 0
    ends = [i for i in (flat.find(mark, at + len(words)) for mark in (". ", "! ", "? ")) if i >= 0]
    end = min(ends) + 1 if ends else len(flat)
    return flat[start:end].strip()


def _priority(ref: Mapping[str, Any]) -> int:
    """A link on a phrase (a claim) first, then one to the outlet's own earlier piece; a link on
    one word (a name: a profile page) last."""

    words = len(str(ref.get("text") or "").split())
    return (2 if words >= 3 else 1 if words == 2 else 0) + (1 if ref.get("own") else 0)


def pick_links(
    articles: Iterable[tuple[str, Sequence[Mapping[str, Any]]]],
    *,
    limit: int = MAX_LINKS_PER_ITEM,
    with_documents: bool = False,
) -> list[tuple[str, Mapping[str, Any]]]:
    """``articles``: per article its text and the links the analysis sees (in its order). The
    links to read, as (the article's text, the link): highest priority first, the order of the
    articles within a priority, every page once."""

    candidates: list[tuple[int, int, str, Mapping[str, Any]]] = []
    seen: set[str] = set()
    for text, refs in articles:
        for ref in refs:
            url = str(ref.get("url") or "")
            if (
                not ref.get("text")
                or url in seen
                or not readable(url, with_documents=with_documents)
            ):
                continue
            seen.add(url)
            candidates.append((-_priority(ref), len(candidates), text, ref))
    candidates.sort(key=lambda item: (item[0], item[1]))
    return [(text, ref) for _, _, text, ref in candidates[:limit]]


# ---------------------------------------------------------------------------------------------
# The passage


def _words(text: str) -> set[str]:
    return {
        word
        for word in (match.group(0).casefold() for match in WORD.finditer(text))
        if len(word) >= 4 and word not in STOPWORDS
    }


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in SENTENCE_END.split(text) if part and part.strip()]


def passage(
    text: str, claim: str, words: str = "", limit: int = PASSAGE_CHARS, title: str = ""
) -> tuple[str, bool]:
    """The piece of ``text`` that shares the most words with ``claim`` (the link's own ``words``
    count double), the best sentence with the next and, with room, the one before; the start of
    ``text`` when no sentence shares enough. The headline repeated in the text does not count.
    Returns the passage and whether it is the start."""

    title_words = _words(title)
    sentences = [
        sentence
        for sentence in _sentences(text)
        if not (
            title_words
            and (own := _words(sentence))
            and len(own & title_words) >= TITLE_OVERLAP * len(own)
        )
    ]
    if not sentences:
        return "", True
    weights = {word: 1.0 for word in _words(claim)}
    weights.update({word: 2.0 for word in _words(words)})
    shared = [_words(sentence) & weights.keys() for sentence in sentences]
    scores = [sum(weights[word] for word in common) for common in shared]
    best = max(range(len(sentences)), key=lambda i: (scores[i], -i))
    if scores[best] < MIN_PASSAGE_SCORE or len(shared[best]) < MIN_SHARED_WORDS:
        return _clip(" ".join(sentences[:3]), limit), True
    chosen = sentences[best]
    if best + 1 < len(sentences) and len(chosen) + 1 + len(sentences[best + 1]) <= limit:
        chosen = f"{chosen} {sentences[best + 1]}"
    if best > 0 and len(chosen) + 1 + len(sentences[best - 1]) <= limit:
        chosen = f"{sentences[best - 1]} {chosen}"
    return _clip(chosen, limit), False


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    cut = flat[:limit].rsplit(" ", 1)[0]
    return f"{cut} …"


def onward_links(
    refs: Sequence[Mapping[str, Any]], piece: str, limit: int = ONWARD_LINKS
) -> list[str]:
    """The links of the linked page, no posts or videos: to other sites with their words in
    ``piece`` (its passage) first, then its other links to other sites in the page's order (the
    source an outlet's earlier piece names: "dat schrijft ook NRC"), then its own links in the
    passage."""

    flat = f' {" ".join(WORD.findall(piece.casefold()))} '
    groups: tuple[list[str], list[str], list[str]] = ([], [], [])
    for ref in refs:
        words = " ".join(str(ref.get("text") or "").split())
        url = str(ref.get("url") or "")
        if not words or not url or site_of(urlsplit(url).hostname or "") in SKIP_SITES:
            continue
        inside = f' {" ".join(WORD.findall(words.casefold()))} ' in flat
        if not ref.get("own"):
            groups[0 if inside else 1].append(f'"{words}" → {url}')
        elif inside:
            groups[2].append(f'"{words}" → {url} (eigen eerder stuk)')
    return [*groups[0], *groups[1], *groups[2]][:limit]


# ---------------------------------------------------------------------------------------------
# Reading the page


@lru_cache(maxsize=1)
def _profiles() -> dict[str, SourceProfile]:
    return load_source_profiles()


def profile_for(url: str) -> SourceProfile | None:
    """The fetch profile of the outlet whose feed is on the same site (consent, Playwright)."""

    site = site_of(urlsplit(url).hostname or "")
    for profile in _profiles().values():
        feed = str(profile.feed_url or "")
        if feed and site_of(urlsplit(feed).hostname or "") == site:
            return profile
    return None


@dataclass
class _Page:
    title: str
    text: str
    refs: list[dict]


_cache: dict[str, tuple[float, _Page | None]] = {}


async def _read_page(client: httpx.AsyncClient, url: str) -> _Page | None:
    cached = _cache.get(url)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    page: _Page | None = None
    from backend.app.services.source_suggestions import is_public_host

    host = urlsplit(url).hostname or ""
    if await is_public_host(host):
        try:
            html = await asyncio.wait_for(
                fetch_article_html(url, profile=profile_for(url), client=client),
                timeout=FETCH_TIMEOUT * 2,
            )
            parsed = parse_article_html(html, url=url)
            metadata = trafilatura.extract_metadata(html)
            page = _Page(
                title=" ".join(((metadata.title if metadata else "") or "").split()),
                text=parsed.text,
                refs=parsed.link_refs,
            )
        except (ArticleFetchError, ArticleParseError, asyncio.TimeoutError) as exc:
            logger.info("link_reading_failed", url=url, error=str(exc) or type(exc).__name__)
        except Exception as exc:  # a link is extra: never stop the analysis
            logger.warning("link_reading_error", url=url, error=str(exc))
    _cache[url] = (time.monotonic(), page)
    return page


async def read_links(
    articles: Iterable[tuple[str, Sequence[Mapping[str, Any]]]],
    *,
    limit: int = MAX_LINKS_PER_ITEM,
    with_documents: bool = False,
) -> dict[str, LinkReading]:
    """What stands on the pages of the links ``pick_links`` chooses, by url."""

    picked = pick_links(articles, limit=limit, with_documents=with_documents)
    if not picked:
        return {}
    readings: dict[str, LinkReading] = {}
    async with httpx.AsyncClient(timeout=FETCH_TIMEOUT, follow_redirects=True) as client:
        pages = await asyncio.gather(*(_read_page(client, str(ref["url"])) for _, ref in picked))
    for (text, ref), page in zip(picked, pages):
        if page is None or not page.text:
            continue
        words = str(ref.get("text") or "")
        piece, start_only = passage(page.text, claim_sentence(text, words), words, title=page.title)
        # Without a passage that shares words with the sentence the page is not given: its
        # start was about the sentence in 6 of 19 (blind, 2026-12-10), a passage in 29 of 35
        if not piece or start_only:
            continue
        readings[str(ref["url"])] = LinkReading(
            url=str(ref["url"]),
            title=page.title,
            passage=piece,
            start_only=start_only,
            onward=onward_links(page.refs, piece),
        )
    logger.info("links_read", picked=len(picked), read=len(readings))
    return readings


def reading_line(reading: LinkReading) -> str:
    """How the analysis reads it, under the link."""

    head = f'titel "{reading.title}"; ' if reading.title else ""
    where = "begin van het stuk" if reading.start_only else "daar staat"
    line = f'{head}{where}: "{reading.passage}"'
    if reading.onward:
        line += "; dat stuk linkt verder: " + "; ".join(reading.onward)
    return line
