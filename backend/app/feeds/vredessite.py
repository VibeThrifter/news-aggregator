"""
Vredessite reader (2026-12-08): a supplementary source without a feed.

Owner 2026-12-08: "en deze: https://www.vredessite.nl/nieuws/nieuwsmenu.php", then "kunnen al
deze bronnen als bron worden toegevoegd". VredesNieuws of the Vredessite is the news of the Dutch
peace movement: commentary on war, arms and NATO, often on a report (SIPRI, Amnesty) or a
statement, a few pieces a week, and now and then an announcement (a demonstration, a play).

The site has no feed. Its news menu lists the last 30 or so pieces as blocks with a title, the
day (no time), a lead and a "meer lezen" link; this reader reads those blocks. The page gives the
article (200-3,600 words, measured 2026-12-08; the parser prunes the day before the lead).
robots.txt allows every fetcher with ``Crawl-Delay: 5`` (``crawl_delay`` in
source_profiles.yaml) and says nothing about AI. Like the magazines it joins news that is there
and never starts a news item.
"""

import re
from datetime import datetime, time, timezone
from typing import Any
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx
from lxml import html as lxml_html
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from .base import FeedItem, FeedReaderError, http_client
from .magazines import SUMMARY_WORDS, MagazineFeedReader

AMSTERDAM = ZoneInfo("Europe/Amsterdam")
_DAY = re.compile(r"^(\d{1,2})-(\d{1,2})-(\d{4})$")


class VredessiteReader(MagazineFeedReader):
    """Vredessite: the blocks of the news menu; the page gives the text."""

    reader_id = "vredessite_html"
    default_url = "https://www.vredessite.nl/nieuws/nieuwsmenu.php"
    metadata = {
        "name": "Vredessite",
        "full_name": "Vredessite (VredesNieuws)",
        "spectrum": 1.5,  # peace movement, pacifist left; own estimate
        "media_type": "activist_online",
    }
    text_from = "page"

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=4, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError))
    )
    async def fetch(self) -> list[FeedItem]:
        """Fetch the news menu and read its blocks."""
        try:
            self.logger.info("Fetching news menu", source="Vredessite", url=self.feed_url)
            async with http_client() as client:
                response = await client.get(self.feed_url)
                response.raise_for_status()
                # Declared ISO-8859-1; cp1252 reads the same letters and also curly quotes
                markup = response.content.decode("cp1252", errors="replace")
        except httpx.RequestError as e:
            self.logger.error("Network error fetching news menu", error=str(e), url=self.feed_url)
            raise FeedReaderError(f"Network error fetching Vredessite: {e}") from e
        except httpx.HTTPStatusError as e:
            self.logger.error("HTTP error fetching news menu",
                              status_code=e.response.status_code, url=self.feed_url)
            raise FeedReaderError(f"HTTP error fetching Vredessite: {e}") from e

        items = self.parse_menu(markup, now=datetime.now(timezone.utc))
        unique_items = self._filter_duplicates(items)
        self.logger.info("Successfully fetched news menu", source="Vredessite",
                         unique_items=len(unique_items))
        return unique_items

    def parse_menu(self, markup: str, *, now: datetime) -> list[FeedItem]:
        """The menu's blocks as items; a block without title, day or link is left out."""
        items: list[FeedItem] = []
        for block in lxml_html.fromstring(markup).xpath('//div[@class="item"]'):
            try:
                items.append(self._parse_block(block, now=now))
            except ValueError as e:
                self.logger.warning("Failed to parse news block", error=str(e))
        return items

    def _parse_block(self, block: Any, *, now: datetime) -> FeedItem:
        title = " ".join(block.xpath("string(./p[1]/b)").split())
        day = block.xpath("string(.//span[@class='datum'])").strip()
        links = block.xpath(".//a[contains(., 'meer lezen')]/@href")
        if not title or not links:
            raise ValueError("Block has no title or link")
        url = urljoin(self.feed_url, links[0].strip())

        # The lead: the second paragraph without the day and "meer lezen"
        paragraphs = block.xpath("./p")
        lead = " ".join(paragraphs[1].text_content().split()) if len(paragraphs) > 1 else ""
        lead = lead.removeprefix(day).removesuffix("meer lezen").strip()
        words = lead.split()
        summary = " ".join(words[:SUMMARY_WORDS]) + ("…" if len(words) > SUMMARY_WORDS else "")

        return FeedItem(
            guid=url,
            url=url,
            title=title,
            summary=summary or None,
            published_at=self._published_at(day, now=now),
            source_metadata={**self.source_metadata, "feed_title": "VredesNieuws",
                             "feed_link": self.feed_url},
        )

    @staticmethod
    def _published_at(day: str, *, now: datetime) -> datetime:
        """The menu gives only the day. A piece of today gets the moment it is first seen (the poll
        runs every 15 minutes); one of an earlier day the end of that day, the latest it can have
        been published, so a piece first seen after midnight is still current news."""
        match = _DAY.match(day)
        if not match:
            raise ValueError(f"Block has no day: {day!r}")
        date = datetime(int(match[3]), int(match[2]), int(match[1])).date()
        if date >= now.astimezone(AMSTERDAM).date():
            return now
        return datetime.combine(date, time(23, 59, 59), AMSTERDAM)
