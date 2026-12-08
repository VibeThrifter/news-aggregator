"""Op Bluesky (Story 14.50): find posts on Bluesky about a news item, for free.

Like the search on X (`x_web_search.py`) this gives candidates, never a verdict: which post adds
something to the articles is decided after it, by the same check (`scripts/measure_x_sources.py`).
Bluesky's public AppView searches without a key (`app.bsky.feed.searchPosts` on api.bsky.app;
public.api.bsky.app refuses a search), and its answer is the post itself (text, writer, time,
likes, links) from the platform, so nothing has to be read again.

A query asks for every word in it. One query of the three most distinctive headline words found
46 posts at the 21 news items of the pilot, and on 2026-12-08 "EU-landen Rwanda terugkeerhub" found
nothing where "Rwanda terugkeerhub" found 23. So three queries go out per news item: three words,
two words, and the first word with the third (together 335 posts at those 21 items). Many of those
are about something near the news, so the posts are ordered by how many headline words their text
holds, then by likes, and only the first ``max_posts`` go on.

Left out: answers to other posts (they lean on a post that is not shown), texts shorter than
``MIN_CHARS``, posts outside the window (a day before the first article to four days after it, as
on X), the own account of a news site (a handle that is its domain, such as trouw.nl), and a text
another post already has (one headline shared by several accounts).

No key, no LLM. A search that fails is logged, and raised when nothing was found yet
(`BlueskySearchError`): a failure never reads as "no posts".
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import structlog

from backend.app.services.social_posts import BLUESKY_API, TIMEOUT_SECONDS, USER_AGENT

logger = structlog.get_logger(__name__)

SEARCH_URL = f"{BLUESKY_API}/app.bsky.feed.searchPosts"
LANGUAGE = "nl"
RESULTS_PER_QUERY = 25
MIN_CHARS = 60
MAX_POSTS = 10
PAUSE_SECONDS = 0.5
WINDOW_BEFORE = timedelta(days=1)
WINDOW_AFTER = timedelta(days=4)
# The headline words of a query, by their place in `title_words`
QUERY_SHAPES = ((0, 1, 2), (0, 1), (0, 2))
# How many headline words count when the posts are ordered
RANK_WORDS = 6
# Two posts with the same start are one text
SAME_TEXT_CHARS = 100

_WORD = re.compile(r"[\w']+")
_PAGE = re.compile(r"(?:https?://|www\.)\S+")
_STOP = frozenset(
    "de het een en van in op te voor met na bij uit over aan om als is zijn nog niet ook door naar "
    "tot gaat wordt worden heeft hebben alsnog vijf vier twee drie tijdens steeds meer weer wil "
    "tegen zegt volgens dat die dit deze maar wel geen".split()
)


class BlueskySearchError(Exception):
    """Bluesky did not answer the search (refused, down, unreadable)."""


@dataclass(frozen=True)
class FoundBlueskyPost:
    """A post Bluesky's search gave, as the platform gives it."""

    handle: str
    post_id: str
    query: str
    name: str
    text: str
    at: datetime
    likes: int
    links: tuple[str, ...]
    # How many of the headline's distinctive words its text holds
    matched: int

    @property
    def url(self) -> str:
        return f"https://bsky.app/profile/{self.handle}/post/{self.post_id}"


def title_words(title: str) -> list[str]:
    """The words of a headline that set it apart: names first, then the longest."""

    words: list[str] = []
    for word in _WORD.findall(title or ""):
        named = word.isupper() and len(word) > 1
        known = {w.lower() for w in words} | _STOP
        if (len(word) > 2 or named) and word.lower() not in known:
            words.append(word)
    words.sort(key=lambda w: (not w[0].isupper(), -len(w)))
    return words


def queries_for(title: str) -> list[str]:
    """The queries for one news item, each once."""

    words = title_words(title)
    queries: list[str] = []
    for shape in QUERY_SHAPES:
        query = " ".join(words[i] for i in shape if i < len(words))
        if query and query not in queries:
            queries.append(query)
    return queries


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def search_params(query: str, first: datetime) -> dict[str, Any]:
    first = _utc(first).astimezone(timezone.utc)
    return {
        "q": query,
        "lang": LANGUAGE,
        "sort": "top",
        "limit": RESULTS_PER_QUERY,
        "since": (first - WINDOW_BEFORE).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "until": (first + WINDOW_AFTER).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def matched_words(text: str, words: Iterable[str]) -> int:
    """How many of the words stand in the text, each at the start of a word ("terugkeerhubs")."""

    lower = (text or "").lower()
    return sum(1 for word in words if re.search(r"(?<!\w)" + re.escape(word.lower()), lower))


def is_news_account(handle: str, news_sites: Iterable[str]) -> bool:
    """The account's handle is the domain of a news site (trouw.nl, nieuws.nos.nl)."""

    handle = (handle or "").lower()
    return any(handle == site or handle.endswith("." + site) for site in news_sites if site)


def _links(record: Mapping[str, Any]) -> tuple[str, ...]:
    """The pages a post links to: in its text, and the card under it."""

    found: list[str] = []

    def add(uri: Any) -> None:
        if isinstance(uri, str) and uri.startswith("http") and uri not in found:
            found.append(uri)

    for facet in record.get("facets") or []:
        for feature in (facet.get("features") or []) if isinstance(facet, Mapping) else []:
            if isinstance(feature, Mapping):
                add(feature.get("uri"))
    embed = record.get("embed") if isinstance(record.get("embed"), Mapping) else {}
    for holder in (embed, embed.get("media") if isinstance(embed.get("media"), Mapping) else {}):
        external = holder.get("external") if isinstance(holder.get("external"), Mapping) else {}
        add(external.get("uri"))
    return tuple(found)


def post_from_hit(hit: Mapping[str, Any], query: str, words: list[str]) -> FoundBlueskyPost | None:
    """A post from one search hit; None for an answer, a short text or a hit without the basics."""

    record = hit.get("record") if isinstance(hit.get("record"), Mapping) else {}
    author = hit.get("author") if isinstance(hit.get("author"), Mapping) else {}
    text = record.get("text")
    uri = hit.get("uri")
    handle = author.get("handle")
    if not isinstance(text, str) or not isinstance(uri, str) or not isinstance(handle, str):
        return None
    if record.get("reply") or len(text.strip()) < MIN_CHARS:
        return None
    try:
        at = _utc(datetime.fromisoformat(str(record.get("createdAt")).replace("Z", "+00:00")))
    except ValueError:
        return None
    likes = hit.get("likeCount")
    return FoundBlueskyPost(
        handle=handle,
        post_id=uri.rsplit("/", 1)[-1],
        query=query,
        name=" ".join(str(author.get("displayName") or handle).split()),
        text=text.strip(),
        at=at,
        likes=likes if isinstance(likes, int) and likes > 0 else 0,
        links=_links(record),
        matched=matched_words(text, words[:RANK_WORDS]),
    )


def _text_key(text: str) -> str:
    return " ".join(_PAGE.sub("", text).lower().split())[:SAME_TEXT_CHARS]


def choose(
    posts: Iterable[FoundBlueskyPost],
    first: datetime,
    *,
    news_sites: Iterable[str] = (),
    max_posts: int = MAX_POSTS,
) -> list[FoundBlueskyPost]:
    """The posts that go on: in the window, no news site, each text once, best first."""

    first = _utc(first)
    sites = {site.lower() for site in news_sites}
    seen: set[str] = set()
    chosen: list[FoundBlueskyPost] = []
    for post in sorted(posts, key=lambda p: (-p.matched, -p.likes, p.at)):
        if not first - WINDOW_BEFORE <= post.at <= first + WINDOW_AFTER:
            continue
        if is_news_account(post.handle, sites):
            continue
        key = _text_key(post.text)
        if key in seen:
            continue
        seen.add(key)
        chosen.append(post)
    return chosen[:max_posts]


async def search_bluesky_posts(
    title: str,
    first: datetime,
    *,
    max_posts: int = MAX_POSTS,
    news_sites: Iterable[str] = (),
    client: httpx.AsyncClient | None = None,
) -> list[FoundBlueskyPost]:
    """The posts on Bluesky about this news, written in the days around it, best first."""

    words = title_words(title)
    queries = queries_for(title)
    if not queries:
        return []
    own = client is None
    http = client or httpx.AsyncClient(timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT})
    found: dict[str, FoundBlueskyPost] = {}
    try:
        for number, query in enumerate(queries):
            if number:
                await asyncio.sleep(PAUSE_SECONDS)
            try:
                response = await http.get(SEARCH_URL, params=search_params(query, first))
                response.raise_for_status()
                hits = response.json().get("posts") or []
            except (httpx.HTTPError, ValueError, AttributeError) as exc:
                logger.warning("bluesky_search_failed", query=query, error=str(exc)[:200])
                if not found:
                    raise BlueskySearchError(f"{query}: {str(exc)[:200]}") from exc
                break
            for hit in hits if isinstance(hits, list) else []:
                post = post_from_hit(hit, query, words) if isinstance(hit, Mapping) else None
                if post is not None and post.post_id not in found:
                    found[post.post_id] = post
            logger.info("bluesky_search_query", query=query, hits=len(hits), found=len(found))
    finally:
        if own:
            await http.aclose()
    return choose(found.values(), first, news_sites=news_sites, max_posts=max_posts)
