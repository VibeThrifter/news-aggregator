"""One reader for every foreign outlet's feed (Story 9.8).

The outlets stand in ``backend/app/data/foreign_feeds.yaml`` (name, feed, country). Their items
never enter the Dutch pipeline: the foreign feed service matches them to news items that exist.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import httpx
import yaml
from dateutil import parser as date_parser
from pydantic import BaseModel, Field, field_validator

from .base import FeedItem, FeedReader, FeedReaderError, http_client

FEEDS_FILE = Path(__file__).resolve().parents[1] / "data" / "foreign_feeds.yaml"

# Query parameters that only say where a reader came from: the same article without them is the
# same article (Al Jazeera's feed adds ?traffic_source=rss, Google News gives the plain link)
TRACKING_PARAMS = re.compile(
    r"^(utm_\w+|traffic_source|at_\w+|cmpid|ns_\w+|ito|ref)$", re.IGNORECASE
)


def canonical_url(url: str) -> str:
    """The link without tracking parameters and fragment."""

    parts = urlsplit(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not TRACKING_PARAMS.match(k)
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


class ForeignFeedConfig(BaseModel):
    """One outlet in foreign_feeds.yaml."""

    name: str = Field(min_length=1)
    feed_url: str = Field(min_length=8)
    country: str = Field(min_length=2, max_length=2)
    language: str = "en"
    skip_urls: list[str] = Field(default_factory=list)
    enabled: bool = True
    user_agent: str | None = None

    @field_validator("country")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.upper()

    @field_validator("skip_urls")
    @classmethod
    def _patterns_compile(cls, patterns: list[str]) -> list[str]:
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"Invalid skip pattern {pattern!r}: {exc}") from exc
        return patterns


@dataclass(frozen=True)
class ForeignFeed:
    """A foreign outlet with its feed."""

    id: str
    name: str
    feed_url: str
    country: str
    language: str = "en"
    skip_urls: tuple[str, ...] = field(default_factory=tuple)
    enabled: bool = True
    user_agent: str | None = None

    def skips(self, url: str) -> bool:
        return any(re.search(pattern, url, re.IGNORECASE) for pattern in self.skip_urls)


def load_foreign_feeds(path: Path = FEEDS_FILE) -> list[ForeignFeed]:
    """Every outlet in the file (also the ones switched off)."""

    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    feeds: list[ForeignFeed] = []
    names: set[str] = set()
    for feed_id, entry in (raw.get("feeds") or {}).items():
        config = ForeignFeedConfig.model_validate(entry or {})
        if config.name in names:
            raise ValueError(f"Two foreign feeds are called {config.name!r}")
        names.add(config.name)
        feeds.append(
            ForeignFeed(
                id=str(feed_id),
                name=config.name,
                feed_url=config.feed_url,
                country=config.country,
                language=config.language,
                skip_urls=tuple(config.skip_urls),
                enabled=config.enabled,
                user_agent=config.user_agent,
            )
        )
    return feeds


def _clean(text: str | None) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _published(entry: Any) -> datetime | None:
    for name in ("published", "updated", "created"):
        value = entry.get(name)
        if not value:
            continue
        try:
            moment = date_parser.parse(value)
        except (ValueError, TypeError, OverflowError):
            continue
        return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    return None


def _image(entry: Any) -> str | None:
    for enclosure in entry.get("enclosures") or []:
        url = enclosure.get("href") or enclosure.get("url")
        if url and str(enclosure.get("type") or "").startswith("image/"):
            return url
    for media in (entry.get("media_content") or []) + (entry.get("media_thumbnail") or []):
        url = media.get("url")
        kind = str(media.get("type") or media.get("medium") or "")
        if url and (not kind or "image" in kind):
            return url
    return None


class ForeignRssReader(FeedReader):
    """Reads the feed of one foreign outlet. Items without a date are left out: the service only
    takes current news, and a missing date would make an old item look new."""

    def __init__(self, feed: ForeignFeed):
        self.feed = feed
        super().__init__(feed.feed_url)

    @property
    def id(self) -> str:
        return f"foreign:{self.feed.id}"

    @property
    def source_metadata(self) -> dict[str, Any]:
        return {
            "name": self.feed.name,
            "country": self.feed.country,
            "language": self.feed.language,
            "media_type": "foreign",
        }

    async def fetch(self) -> list[FeedItem]:
        try:
            if self.feed.user_agent:
                async with http_client(user_agent=self.feed.user_agent) as client:
                    response = await client.get(self.feed_url)
            else:
                async with http_client() as client:
                    response = await client.get(self.feed_url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise FeedReaderError(f"{self.feed.name}: {exc}") from exc
        return self.parse(response.content)

    def parse(self, content: bytes | str) -> list[FeedItem]:
        parsed = feedparser.parse(content)
        items: list[FeedItem] = []
        for entry in parsed.entries:
            link = entry.get("link")
            title = _clean(entry.get("title"))
            published = _published(entry)
            if not link or not title or published is None:
                continue
            url = canonical_url(link)
            if self.feed.skips(url):
                continue
            summary = _clean(entry.get("summary") or entry.get("description")) or None
            if summary and summary.casefold() == title.casefold():
                summary = None  # Al Jazeera repeats the headline when it has no intro
            items.append(
                FeedItem(
                    guid=str(entry.get("id") or url),
                    url=url,
                    title=title,
                    summary=summary,
                    published_at=published,
                    source_metadata=dict(self.source_metadata),
                    image_url=_image(entry),
                )
            )
        return self._filter_duplicates(items)


__all__ = [
    "FEEDS_FILE",
    "ForeignFeed",
    "ForeignRssReader",
    "canonical_url",
    "load_foreign_feeds",
]
