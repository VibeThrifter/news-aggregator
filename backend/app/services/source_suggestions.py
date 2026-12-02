"""Bron voorstellen (Story 14.42): what is there on a site a reader asked for.

A reader who misses a newspaper or website gives its web address in the app (``suggest_source``,
migration 027): a row in ``source_suggestions``, in Supabase. The job "Source Suggestions" looks
every few minutes for sites it has not checked and notes what it found: does the site answer, does
it have a feed, and how many words does the text of the newest article give (a paywall leaves few).
Other readers only see a site that answered; the admin sees the rest in Beheer and decides.

No AI. The address comes from a stranger and is fetched from this machine, so every address (also
after a redirect) must be a public one: nothing on this machine or its network is ever asked.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

import feedparser
import httpx
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.supabase import get_frontend_sessionmaker

logger = structlog.get_logger(__name__)

USER_AGENT = "Mozilla/5.0 (compatible; Pluriformiteit/1.0; feed check)"
TIMEOUT_SECONDS = 12.0
MAX_BYTES = 3_000_000
MAX_REDIRECTS = 4
# Where a site keeps its feed when its front page does not say
COMMON_FEED_PATHS = ("/feed/", "/rss", "/rss.xml", "/feed.xml", "/atom.xml", "/index.xml")
MAX_FEED_TRIES = 8
FEED_TYPES = ("application/rss+xml", "application/atom+xml")
DOMAIN = re.compile(r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")


@dataclass(slots=True)
class Page:
    url: str
    body: str


@dataclass(slots=True)
class SiteCheck:
    reachable: bool
    feed_url: str | None = None
    feed_items: int | None = None
    text_words: int | None = None
    note: str | None = None


Fetch = Callable[[str], Awaitable[Page | None]]


def is_public_address(address: str) -> bool:
    """An address on the internet: not this machine, its network or a reserved range."""

    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False


async def is_public_host(host: str) -> bool:
    """Every address the name points to is a public one (a name without addresses is not)."""

    if not DOMAIN.match(host.lower().rstrip(".")):
        return False
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    addresses = {info[4][0] for info in found}
    return bool(addresses) and all(is_public_address(address) for address in addresses)


async def fetch_public(url: str) -> Page | None:
    """The page at ``url`` (at most MAX_BYTES), following redirects by hand so every stop is
    checked; None when it does not answer, is not public or is not http(s)."""

    async with httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS, follow_redirects=False, headers={"User-Agent": USER_AGENT}
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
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
                    if response.status_code != 200:
                        return None
                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in response.aiter_bytes():
                        chunks.append(chunk)
                        size += len(chunk)
                        if size >= MAX_BYTES:
                            break
                    encoding = response.encoding or "utf-8"
            except (httpx.HTTPError, OSError):
                return None
            try:
                body = b"".join(chunks).decode(encoding, errors="replace")
            except LookupError:
                body = b"".join(chunks).decode("utf-8", errors="replace")
            return Page(url=url, body=body)
    return None


class _FeedLinks(HTMLParser):
    """The feeds a page names in its head: <link rel="alternate" type="application/rss+xml">."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "link":
            return
        values = {name: (value or "") for name, value in attrs}
        if (
            "alternate" in values.get("rel", "").lower()
            and values.get("type", "").lower() in FEED_TYPES
            and values.get("href")
        ):
            self.links.append(values["href"])


def feed_links(page: Page) -> list[str]:
    """The feeds the page names, then the usual places; each once, on http(s)."""

    parser = _FeedLinks()
    # A broken page still has the usual places
    with contextlib.suppress(Exception):
        parser.feed(page.body)
    candidates = [urljoin(page.url, link) for link in parser.links]
    candidates += [urljoin(page.url, path) for path in COMMON_FEED_PATHS]
    seen: set[str] = set()
    result: list[str] = []
    for candidate in candidates:
        if candidate.startswith(("http://", "https://")) and candidate not in seen:
            seen.add(candidate)
            result.append(candidate)
    return result[:MAX_FEED_TRIES]


def feed_entries(body: str) -> list[str]:
    """The article links of a feed; [] when the text is not a feed with articles."""

    parsed = feedparser.parse(body)
    return [
        entry.link
        for entry in parsed.entries
        if isinstance(entry.get("link"), str) and entry.link.startswith(("http://", "https://"))
    ]


def article_words(html: str, url: str) -> int:
    """Words of the article text the app would read on this page; 0 when it finds none."""

    from ..ingestion import ArticleParseError, parse_article_html

    try:
        return len(parse_article_html(html, url=url).text.split())
    except ArticleParseError:
        return 0


async def check_site(domain: str, fetch: Fetch = fetch_public) -> SiteCheck:
    """What a reader's site gives: reachable, a feed with articles, a readable text."""

    if not DOMAIN.match(domain):
        return SiteCheck(reachable=False, note="geen webadres")
    front = await fetch(f"https://{domain}/") or await fetch(f"https://www.{domain}/")
    if front is None:
        return SiteCheck(reachable=False, note="de site antwoordt niet")
    for candidate in feed_links(front):
        feed = await fetch(candidate)
        links = feed_entries(feed.body) if feed else []
        if not links:
            continue
        article = await fetch(links[0])
        words = article_words(article.body, article.url) if article else None
        return SiteCheck(
            reachable=True,
            feed_url=feed.url[:1024],
            feed_items=len(links),
            text_words=words,
            note=None if article else "het nieuwste artikel antwoordt niet",
        )
    return SiteCheck(reachable=True, note="geen feed gevonden")


class SourceSuggestionService:
    """Checks the sites readers asked for and notes what it found."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        fetch: Fetch = fetch_public,
    ) -> None:
        # source_suggestions is the website's table: in Supabase (Story INFRA-2)
        self._session_factory = session_factory
        self._fetch = fetch
        self._table_ready = False

    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._session_factory or get_frontend_sessionmaker()

    async def table_ready(self) -> bool:
        async with self._sessions()() as session:
            return bool(
                (
                    await session.execute(
                        text("select to_regclass('public.source_suggestions') is not null")
                    )
                ).scalar()
            )

    async def unchecked(self, limit: int) -> list[str]:
        async with self._sessions()() as session:
            rows = await session.execute(
                text(
                    "select domain from source_suggestions where checked_at is null "
                    "order by created_at limit :limit"
                ),
                {"limit": limit},
            )
            return [str(row.domain) for row in rows]

    async def note(self, domain: str, check: SiteCheck) -> None:
        async with self._sessions()() as session:
            await session.execute(
                text(
                    "update source_suggestions set checked_at = now(), reachable = :reachable, "
                    "feed_url = :feed_url, feed_items = :feed_items, text_words = :text_words, "
                    "check_note = :note where domain = :domain"
                ),
                {
                    "domain": domain,
                    "reachable": check.reachable,
                    "feed_url": check.feed_url,
                    "feed_items": check.feed_items,
                    "text_words": check.text_words,
                    "note": check.note,
                },
            )
            await session.commit()

    async def run_pending(self, *, limit: int = 5) -> dict[str, Any]:
        """Check up to ``limit`` sites nobody checked yet. Never raises for one site."""

        stats: dict[str, Any] = {"checked": 0, "reachable": 0, "with_feed": 0}
        if not self._table_ready:
            if not await self.table_ready():
                return {**stats, "skipped": "migratie 027 is nog niet gedraaid"}
            self._table_ready = True
        for domain in await self.unchecked(limit):
            try:
                check = await check_site(domain, self._fetch)
            except Exception as exc:  # noqa: BLE001 - one site never stops the rest
                check = SiteCheck(reachable=False, note=(str(exc) or type(exc).__name__)[:200])
            await self.note(domain, check)
            stats["checked"] += 1
            stats["reachable"] += int(check.reachable)
            stats["with_feed"] += int(bool(check.feed_url))
            logger.info(
                "source_suggestion_checked",
                domain=domain,
                reachable=check.reachable,
                feed=check.feed_url,
                feed_items=check.feed_items,
                text_words=check.text_words,
                note=check.note,
            )
        return stats


_service: SourceSuggestionService | None = None


def get_source_suggestion_service() -> SourceSuggestionService:
    global _service
    if _service is None:
        _service = SourceSuggestionService()
    return _service


__all__ = [
    "Page",
    "SiteCheck",
    "SourceSuggestionService",
    "check_site",
    "feed_entries",
    "feed_links",
    "fetch_public",
    "get_source_suggestion_service",
    "is_public_address",
    "is_public_host",
]
