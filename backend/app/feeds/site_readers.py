"""
Outlets without a usable feed (2026-12-11, owner: "bouw alles er maar in"): supplementary sources.

Like the magazines their article joins a news item that is there and never starts one. Each site
gives its newest articles another way (measured 2026-12-11):
- a Google News sitemap (``NewsSitemapReader``): address, headline and time per article.
  WNL (/news-sitemap.xml, about 12 a day; robots.txt names no AI agent), Hart van Nederland
  (/sitemap-news.xml, about 30 a day, much of it ANP copy; robots.txt names no AI agent, but every
  page ends with "Geen tekst- en datamining", Talpa's reservation of text and data mining: added
  like the Nederlands Dagblad with its ``Content-Signal: ai-input=no``) and Omroep Flevoland (no
  feed; its news sitemap is an index of week sitemaps, the newest last, about 14 a day; robots.txt
  names no AI agent). The page gives the text.
- the page data of BNNVARA's brand pages (``BnnvaraBrandReader``): bnnvara.nl/joop has no feed
  (its old /rss is gone); the page is a Next.js app whose data (``__NEXT_DATA__``) holds the newest
  articles with title, address and time. Joop: about eight a day; Zembla: a few a month. The page
  gives the text. robots.txt names no AI agent.
- the WordPress API (``WordPressApiReader``): De Kanttekening's feed holds all 10,000 articles
  since 2014 in full (62 MB, 40 seconds a request); /wp-json/wp/v2/posts gives the newest 20 with
  their text (120 KB). About ten a day. robots.txt names no AI agent.
"""

import html
import json
import re
from datetime import datetime, time, timezone
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

import httpx
from dateutil import parser
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from backend.app.ingestion.parser import fragment_link_refs

from .base import FeedItem, FeedReaderError, http_client
from .magazines import SUMMARY_WORDS, MagazineFeedReader

AMSTERDAM = ZoneInfo("Europe/Amsterdam")
_URL_BLOCK = re.compile(r"<url>(.*?)</url>", re.DOTALL)
_SITEMAP_BLOCK = re.compile(r"<sitemap>(.*?)</sitemap>", re.DOTALL)
_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)


def _tag(block: str, name: str) -> str:
    """The text of the first <name> in a sitemap block, unescaped ('' when it has none)."""
    match = re.search(rf"<{name}>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</{name}>", block, re.DOTALL)
    return html.unescape(match.group(1).strip()) if match else ""


class SiteReader(MagazineFeedReader):
    """A source whose newest articles come from something other than a feed."""

    text_from = "page"

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=4, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError)),
    )
    async def fetch(self) -> list[FeedItem]:
        """Read the newest articles (``read``) without duplicates."""
        name = self.metadata["name"]
        try:
            self.logger.info("Fetching site", source=name, url=self.feed_url)
            async with http_client() as client:
                items = await self.read(client, now=datetime.now(timezone.utc))
        except httpx.RequestError as e:
            self.logger.error("Network error fetching site", source=name, error=str(e))
            raise FeedReaderError(f"Network error fetching {name}: {e}") from e
        except httpx.HTTPStatusError as e:
            self.logger.error(
                "HTTP error fetching site",
                source=name,
                status_code=e.response.status_code,
                url=self.feed_url,
            )
            raise FeedReaderError(f"HTTP error fetching {name}: {e}") from e
        except (ValueError, KeyError, TypeError) as e:
            self.logger.error("Unreadable site data", source=name, error=str(e))
            raise FeedReaderError(f"Unreadable data of {name}: {e}") from e

        unique_items = self._filter_duplicates(items)
        self.logger.info("Successfully fetched site", source=name, unique_items=len(unique_items))
        return unique_items

    async def read(self, client: httpx.AsyncClient, *, now: datetime) -> list[FeedItem]:
        raise NotImplementedError

    async def _get(self, client: httpx.AsyncClient, url: str) -> httpx.Response:
        response = await client.get(url)
        response.raise_for_status()
        return response

    def _item(self, *, url: str, title: str, published_at: datetime, **extra: Any) -> FeedItem:
        summary = extra.pop("summary", None)
        image_url = extra.pop("image_url", None)
        return FeedItem(
            guid=url,
            url=url,
            title=title,
            summary=summary or None,
            published_at=published_at,
            source_metadata={**self.source_metadata, "feed_link": self.feed_url, **extra},
            image_url=image_url,
        )


class NewsSitemapReader(SiteReader):
    """A Google News sitemap: address, headline and time; the page gives the text."""

    # The sitemap is an index (Omroep Flevoland: one sitemap a week, the newest last): read the
    # last this many sitemaps it lists, so the articles of the end of last week stay in view
    index_follow: ClassVar[int] = 2

    async def read(self, client: httpx.AsyncClient, *, now: datetime) -> list[FeedItem]:
        markup = (await self._get(client, self.feed_url)).text
        if "<sitemapindex" in markup:
            locations = [_tag(block, "loc") for block in _SITEMAP_BLOCK.findall(markup)]
            items: list[FeedItem] = []
            for location in [loc for loc in locations if loc][-self.index_follow :]:
                if not location.startswith("http"):
                    location = f"https://{location}"
                items.extend(self.parse_sitemap((await self._get(client, location)).text, now=now))
            return sorted(items, key=lambda item: item.published_at, reverse=True)
        return self.parse_sitemap(markup, now=now)

    def parse_sitemap(self, markup: str, *, now: datetime) -> list[FeedItem]:
        """The sitemap's articles, newest first; one without headline or time is left out."""
        items: list[FeedItem] = []
        for block in _URL_BLOCK.findall(markup):
            url = _tag(block, "loc")
            title = _tag(block, "news:title")
            if not url or not title:
                continue
            if not url.startswith("http"):
                url = f"https://{url}"
            published_at = self._moment(
                _tag(block, "news:publication_date") or _tag(block, "lastmod"), now=now
            )
            if published_at is None:
                continue
            items.append(
                self._item(
                    url=url,
                    title=title,
                    published_at=published_at,
                    image_url=_tag(block, "image:loc") or None,
                )
            )
        items.sort(key=lambda item: item.published_at, reverse=True)
        return items

    @staticmethod
    def _moment(value: str, *, now: datetime) -> datetime | None:
        """A sitemap's time; a day without a time is the moment it is first seen when it is today
        in Amsterdam, else the end of that day (as for the Vredessite)."""
        if not value:
            return None
        try:
            moment = parser.isoparse(value)
        except (ValueError, OverflowError):
            return None
        if "T" in value:
            return moment if moment.tzinfo else moment.replace(tzinfo=AMSTERDAM)
        if moment.date() >= now.astimezone(AMSTERDAM).date():
            return now
        return datetime.combine(moment.date(), time(23, 59, 59), AMSTERDAM)


class WnlSitemapReader(NewsSitemapReader):
    """WNL: news and current affairs; the news sitemap gives the articles."""

    reader_id = "wnl_sitemap"
    default_url = "https://wnl.tv/news-sitemap.xml"
    metadata = {
        "name": "WNL",
        "full_name": "WNL (Omroep WNL)",
        "spectrum": 7,  # broadcaster with a conservative-liberal signature
        "media_type": "public_broadcaster",
    }


class HartVanNederlandSitemapReader(NewsSitemapReader):
    """Hart van Nederland (SBS6): the news sitemap gives the articles."""

    reader_id = "hartvannederland_sitemap"
    default_url = "https://www.hartvannederland.nl/sitemap-news.xml"
    metadata = {
        "name": "Hart van Nederland",
        "full_name": "Hart van Nederland (SBS6)",
        "spectrum": 6,  # popular commercial news, crime and region
        "media_type": "commercial_broadcaster",
    }


class OmroepFlevolandSitemapReader(NewsSitemapReader):
    """Omroep Flevoland: no feed; the weekly news sitemaps give the articles."""

    reader_id = "omroepflevoland_sitemap"
    joins_main_only = True  # a regional outlet, as in regional.py
    default_url = "https://www.omroepflevoland.nl/sitemap/news.xml"
    metadata = {
        "name": "Omroep Flevoland",
        "full_name": "Omroep Flevoland",
        "spectrum": 5,  # regional public broadcaster, no party line
        "media_type": "regional_broadcaster",
    }


class BnnvaraBrandReader(SiteReader):
    """A brand page of BNNVARA: its page data lists the newest articles."""

    brand: ClassVar[str]

    async def read(self, client: httpx.AsyncClient, *, now: datetime) -> list[FeedItem]:
        return self.parse_page((await self._get(client, self.feed_url)).text)

    def parse_page(self, markup: str) -> list[FeedItem]:
        """The brand's articles in the page data, newest first (videos and other brands out)."""
        match = _NEXT_DATA.search(markup)
        if not match:
            raise ValueError("The page has no __NEXT_DATA__")
        found: dict[str, FeedItem] = {}
        for node in self._nodes(json.loads(match.group(1))):
            if node.get("__typename") != "Article" or node.get("type", "article") != "article":
                continue
            if (node.get("brand") or {}).get("slug") != self.brand:
                continue
            slug, title, published = node.get("slug"), node.get("title"), node.get("publishDate")
            if not slug or not title or not published:
                continue
            url = f"https://www.bnnvara.nl/{self.brand}/artikelen/{slug}"
            try:
                published_at = parser.isoparse(published)
            except (ValueError, OverflowError):
                continue
            found[url] = self._item(
                url=url, title=html.unescape(str(title)).strip(), published_at=published_at
            )
        return sorted(found.values(), key=lambda item: item.published_at, reverse=True)

    @classmethod
    def _nodes(cls, value: Any):
        """Every object in the page data."""
        if isinstance(value, dict):
            yield value
            for child in value.values():
                yield from cls._nodes(child)
        elif isinstance(value, list):
            for child in value:
                yield from cls._nodes(child)


class JoopReader(BnnvaraBrandReader):
    """Joop (BNNVARA): opinion and news; the page gives the text."""

    reader_id = "joop_html"
    default_url = "https://www.bnnvara.nl/joop"
    brand = "joop"
    metadata = {
        "name": "Joop",
        "full_name": "Joop (BNNVARA)",
        "spectrum": 2.5,  # left-progressive opinion site
        "media_type": "opinion_blog",
    }


class ZemblaReader(BnnvaraBrandReader):
    """Zembla (BNNVARA): investigative television; the page gives the text."""

    reader_id = "zembla_html"
    default_url = "https://www.bnnvara.nl/zembla"
    brand = "zembla"
    metadata = {
        "name": "Zembla",
        "full_name": "Zembla (BNNVARA)",
        "spectrum": 3.5,  # public investigative programme
        "media_type": "investigative",
    }


class WordPressApiReader(SiteReader):
    """A WordPress site whose feed is too big: the REST API gives the newest posts with text."""

    text_from = "content"

    async def read(self, client: httpx.AsyncClient, *, now: datetime) -> list[FeedItem]:
        return self.parse_posts((await self._get(client, self.feed_url)).json())

    def parse_posts(self, posts: list[dict[str, Any]]) -> list[FeedItem]:
        items: list[FeedItem] = []
        for post in posts:
            url = post.get("link")
            title = self._text((post.get("title") or {}).get("rendered", ""))
            date_gmt = post.get("date_gmt")
            if not url or not title or not date_gmt:
                continue
            markup = (post.get("content") or {}).get("rendered", "")
            text = self._text(markup)
            excerpt = re.sub(
                r"\s*\[…\]$", "…", self._text((post.get("excerpt") or {}).get("rendered", ""))
            )
            words = excerpt.split()
            summary = " ".join(words[:SUMMARY_WORDS]) + ("…" if len(words) > SUMMARY_WORDS else "")
            extra: dict[str, Any] = {}
            if text:
                # The ingest takes this as the article text
                extra["full_text_from_feed"] = text
                link_refs = fragment_link_refs(markup, url=url)
                if link_refs:
                    extra["link_refs"] = link_refs
            items.append(
                self._item(
                    url=url,
                    title=title,
                    published_at=parser.isoparse(date_gmt).replace(tzinfo=timezone.utc),
                    summary=summary,
                    **extra,
                )
            )
        return items


class KanttekeningReader(WordPressApiReader):
    """De Kanttekening: news and opinion on migration, diversity and Turkey, from the WordPress
    API (the feed holds every article since 2014)."""

    reader_id = "kanttekening_wpapi"
    default_url = (
        "https://dekanttekening.nl/wp-json/wp/v2/posts"
        "?per_page=20&_fields=id,date_gmt,link,title,excerpt,content"
    )
    metadata = {
        "name": "De Kanttekening",
        "full_name": "De Kanttekening",
        "spectrum": 3.5,  # progressive, diaspora perspective
        "media_type": "opinion_online",
    }


SITE_READERS: tuple[type[MagazineFeedReader], ...] = (
    WnlSitemapReader,
    HartVanNederlandSitemapReader,
    OmroepFlevolandSitemapReader,
    JoopReader,
    ZemblaReader,
    KanttekeningReader,
)
