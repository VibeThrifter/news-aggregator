"""
Feed readers of the opinion and background magazines: supplementary sources (2026-12-07).

Owner 2026-12-07: "voeg alles behalve jalta toe als aanvullende bronnen" (EW, Wynia's Week, Vrij
Nederland, De Groene Amsterdammer, Follow the Money, OneWorld, De Correspondent). A magazine writes
columns, analyses and investigations, often days after the news. Its article joins a news item that
is already there and never starts one (``supplementary`` in the metadata, read by the event
assignment): on its own it would be an item without a main source, which the front page never
shows but which still costs an analysis.

Where the text comes from differs per magazine, measured 2026-12-07:
- ``content``: the feed carries the full article in content:encoded (EW's free items, Wynia's
  Week, Vrij Nederland: VN's pages give a reader without an account only the first lines);
- ``page``: the feed has a teaser, the page the article (De Groene, Follow the Money, OneWorld);
  a page behind the paywall gives ~50 words and is dropped by the profile's ``min_words``;
- ``summary``: the page is for members only, so the feed's introduction (100-220 words) is the
  text (De Correspondent).
HP/De Tijd is not here: it answers every request with 403 and its robots.txt shuts out AI bots.
Reporters Online (2026-12-08, owner) is a collective of independent journalists: full text in the
feed. The Nederlands Dagblad (``nd.py``) and Vredessite (``vredessite.py``) build on this class,
and so do the outlets added on 2026-12-11 (owner: "bouw alles er maar in"): the regional
broadcasters and DPG's regional newspapers (``regional.py``), the national outlets
(``national.py``), opinion and investigative sites (``opinion.py``) and the sites without a
usable feed (``site_readers.py``).
"""

import html
import re
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import urlsplit, urlunsplit

import feedparser
import httpx
from dateutil import parser
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from backend.app.ingestion.parser import fragment_link_refs

from .base import FeedItem, FeedReader, FeedReaderError, http_client

# Where a paragraph, heading or list item ends, the text gets a line break
_BLOCK_END = re.compile(r"<br\s*/?>|</(?:p|h[1-6]|li|blockquote|div)>", re.IGNORECASE)
# The summary of an item: at most this many words of the feed's description
SUMMARY_WORDS = 60


class MagazineFeedReader(FeedReader):
    """A magazine's feed: one subclass per magazine sets the class attributes below."""

    reader_id: ClassVar[str]
    default_url: ClassVar[str]
    metadata: ClassVar[dict[str, Any]]
    # Where the article text comes from: "content", "page" or "summary" (see the module docstring)
    text_from: ClassVar[str] = "content"
    # The feed adds tracking parameters to its links (?pk_campaign=rss-feed)
    strip_query: ClassVar[bool] = False
    # Joins news that is there, never starts a news item; a newspaper sets False (NRC)
    supplementary: ClassVar[bool] = True
    # Joins only a news item that holds an article of a main source (the regional outlets, owner
    # 2026-12-11: regional news matters here only where it touches the main sources' news)
    joins_main_only: ClassVar[bool] = False
    # The page shows only the start of an article (the Nederlands Dagblad's own articles): the
    # feed's lead goes before the page's text (``lead_from_feed``, added by the ingest) and the
    # analysis reads the text as clipped (``text_is_intro``)
    paywalled: ClassVar[bool] = False
    # The feed's text ends in a block of the site (Reporters Online's donation form): the text
    # stops at the first line that starts with this
    text_end: ClassVar[str | None] = None
    # The language of the outlet's text: English for NL Times and DutchNews (feeds/national.py)
    language: ClassVar[str] = "nl"

    @property
    def id(self) -> str:
        return self.reader_id

    @property
    def source_metadata(self) -> dict[str, Any]:
        metadata = {**self.metadata, "country": "NL", "language": self.language}
        if self.supplementary:
            # Joins news that is there, never starts a news item (event_service.is_supplementary)
            metadata["supplementary"] = True
        if self.joins_main_only:
            metadata["joins_main_only"] = True
        return metadata

    def skip_entry(self, entry: Any) -> bool:
        """True for an item that has no article text for us (a premium item)."""
        return False

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=4, max=10),
        retry=retry_if_exception_type((httpx.RequestError, httpx.HTTPStatusError))
    )
    async def fetch(self) -> list[FeedItem]:
        """Fetch and parse the feed's entries (without the ones skip_entry leaves out)."""
        name = self.metadata["name"]
        try:
            self.logger.info("Fetching magazine feed", source=name, feed_url=self.feed_url)
            async with http_client() as client:
                response = await client.get(self.feed_url)
                response.raise_for_status()
                content = response.content

            feed = feedparser.parse(content)
            if feed.bozo:
                self.logger.warning("RSS feed has parsing issues",
                                  bozo_exception=str(feed.bozo_exception))

            items: list[FeedItem] = []
            skipped = 0
            titles: set[str] = set()
            for entry in feed.entries:
                if self.skip_entry(entry):
                    skipped += 1
                    continue
                try:
                    item = self._parse_entry(entry, feed)
                except Exception as e:
                    self.logger.warning("Failed to parse feed entry",
                                      entry_id=getattr(entry, "id", "unknown"),
                                      error=str(e))
                    continue
                # One article under two addresses (De Correspondent lists a piece again): the first
                key = item.title.casefold()
                if key in titles:
                    skipped += 1
                    continue
                titles.add(key)
                items.append(item)

            unique_items = self._filter_duplicates(items)
            self.logger.info("Successfully fetched magazine feed",
                           source=name,
                           total_entries=len(feed.entries),
                           skipped=skipped,
                           unique_items=len(unique_items))
            return unique_items

        except httpx.RequestError as e:
            self.logger.error("Network error fetching magazine feed",
                            source=name, error=str(e), feed_url=self.feed_url)
            raise FeedReaderError(f"Network error fetching {name} RSS: {e}") from e

        except httpx.HTTPStatusError as e:
            self.logger.error("HTTP error fetching magazine feed",
                            source=name, status_code=e.response.status_code,
                            error=str(e), feed_url=self.feed_url)
            raise FeedReaderError(f"HTTP error fetching {name} RSS: {e}") from e

        except Exception as e:
            self.logger.error("Unexpected error fetching magazine feed",
                            source=name, error=str(e), feed_url=self.feed_url)
            raise FeedReaderError(f"Unexpected error fetching {name} RSS: {e}") from e

    def _parse_entry(self, entry: Any, feed: Any) -> FeedItem:
        """Parse a single feed entry into a FeedItem."""
        url = getattr(entry, "link", None)
        if not url:
            raise ValueError("Entry has no link")
        if self.strip_query:
            url = urlunsplit(urlsplit(url)._replace(query="", fragment=""))
        guid = getattr(entry, "id", None) or url

        title = html.unescape(getattr(entry, "title", "")).strip()
        if not title:
            raise ValueError("Entry has no title")

        # The description: WordPress' excerpt ending in "[…]", De Correspondent's introduction,
        # or (Vrij Nederland) the whole article
        description = self._text(getattr(entry, "description", "") or getattr(entry, "summary", ""))
        description = re.sub(r"\s*\[…\]$", "…", description)
        words = description.split()
        summary = " ".join(words[:SUMMARY_WORDS]) + ("…" if len(words) > SUMMARY_WORDS else "")

        full_text = ""
        link_refs: list[dict] = []
        if self.text_from == "content":
            for content_item in getattr(entry, "content", None) or []:
                if content_item.get("type") in ("text/html", "html"):
                    full_text = self._text(content_item.get("value", ""))
                    link_refs = fragment_link_refs(content_item.get("value", ""), url=url)
                    break
            full_text = full_text or description
        elif self.text_from == "summary":
            full_text = description
        if full_text and self.text_end:
            lines = full_text.split("\n")
            end = next((i for i, line in enumerate(lines) if line.startswith(self.text_end)), None)
            full_text = "\n".join(lines[:end])

        categories = [tag.term for tag in getattr(entry, "tags", []) if getattr(tag, "term", None)]
        source_metadata = {
            **self.source_metadata,
            "feed_title": getattr(feed.feed, "title", self.metadata["name"]),
            "feed_link": getattr(feed.feed, "link", ""),
            "categories": categories,
            "author": getattr(entry, "author", ""),
        }
        if full_text:
            # The ingest takes this as the article text; without it the page is fetched
            source_metadata["full_text_from_feed"] = full_text
            if link_refs:
                # The links in that text, with the words they stand on
                source_metadata["link_refs"] = link_refs
        if self.text_from == "summary" or self.paywalled:
            # Only the introduction: the analysis reads it as a clipped text (prompt_builder.py)
            source_metadata["text_is_intro"] = True
        if self.paywalled and description:
            # The page's text lacks the lead; the ingest puts it before that text
            source_metadata["lead_from_feed"] = description

        return FeedItem(
            guid=guid,
            url=url,
            title=title,
            summary=summary or None,
            published_at=self._parse_date(entry),
            source_metadata=source_metadata,
            image_url=self._image_url(entry),
        )

    @staticmethod
    def _image_url(entry: Any) -> str | None:
        """The article image from <media:content> or an image <enclosure>, or None."""
        for media in getattr(entry, "media_content", None) or []:
            href = media.get("url")
            if href and str(media.get("type", "image/")).startswith("image/"):
                return href
        for enclosure in getattr(entry, "enclosures", None) or []:
            href = enclosure.get("href") or enclosure.get("url")
            if href and str(enclosure.get("type", "")).startswith("image/"):
                return href
        return None

    def _parse_date(self, entry: Any) -> datetime:
        """Parse the publication date of the entry."""
        for field in ("published", "updated", "created"):
            date_str = getattr(entry, field, None)
            if date_str:
                try:
                    return parser.parse(date_str)
                except (ValueError, TypeError):
                    continue
        self.logger.warning("No valid publication date found, using current time",
                          entry_id=getattr(entry, "id", "unknown"))
        return datetime.now()

    @staticmethod
    def _text(markup: str) -> str:
        """The text of HTML: a line per paragraph, heading or list item, entities decoded."""
        if not markup:
            return ""
        text = html.unescape(re.sub(r"<[^>]+>", "", _BLOCK_END.sub("\n", markup)))
        lines = (re.sub(r"\s+", " ", line).strip() for line in text.split("\n"))
        return "\n".join(line for line in lines if line)


# Spectrum: 0 = far left, 10 = far right; own estimates (2026-12-07), as in media-landscape.ts


class EwMagazineRssReader(MagazineFeedReader):
    """EW (the former Elsevier Weekblad): a free item has its text in the feed, a premium item one
    sentence and a login form on its page, so premium items are left out (like DDS Premium)."""

    reader_id = "ewmagazine_rss"
    default_url = "https://www.ewmagazine.nl/feed/"
    metadata = {
        "name": "EW",
        "full_name": "EW (Elsevier Weekblad)",
        "spectrum": 7,  # conservative-liberal, like De Telegraaf
        "media_type": "opinion_weekly",
    }

    def skip_entry(self, entry: Any) -> bool:
        # <article:type>premium</article:type> (feedparser: article_type)
        return str(entry.get("article_type", "")).strip().lower() == "premium"


class WyniasWeekRssReader(MagazineFeedReader):
    """Wynia's Week: an online weekly paid by donations, 4-5 pieces on Thursday and Saturday."""

    reader_id = "wyniasweek_rss"
    default_url = "https://www.wyniasweek.nl/feed/"
    metadata = {
        "name": "Wynia's Week",
        "full_name": "Wynia's Week",
        "spectrum": 8,  # right-conservative
        "media_type": "opinion_weekly",
    }


class VrijNederlandRssReader(MagazineFeedReader):
    """Vrij Nederland: the feed has the full text, the page only the first lines."""

    reader_id = "vrijnederland_rss"
    default_url = "https://www.vn.nl/feed/"
    metadata = {
        "name": "Vrij Nederland",
        "full_name": "Vrij Nederland",
        "spectrum": 3,  # left-progressive
        "media_type": "opinion_weekly",
    }


class DeGroeneRssReader(MagazineFeedReader):
    """De Groene Amsterdammer: an Atom feed of teasers; the page has the article unless it is
    behind the paywall (then ~50 words, dropped by min_words)."""

    reader_id = "degroene_atom"
    default_url = "https://www.groene.nl/rss"
    metadata = {
        "name": "De Groene Amsterdammer",
        "full_name": "De Groene Amsterdammer",
        "spectrum": 2.5,  # left
        "media_type": "opinion_weekly",
    }
    text_from = "page"


class FollowTheMoneyRssReader(MagazineFeedReader):
    """Follow the Money: investigative platform; the feed has a teaser, the page the article."""

    reader_id = "ftm_rss"
    default_url = "https://www.ftm.nl/feed"
    metadata = {
        "name": "Follow the Money",
        "full_name": "Follow the Money",
        "spectrum": 4,  # no party line; investigates power and money
        "media_type": "investigative",
    }
    text_from = "page"


class OneWorldRssReader(MagazineFeedReader):
    """OneWorld: a magazine on human rights, identity and activism (a few pieces a week)."""

    reader_id = "oneworld_rss"
    default_url = "https://www.oneworld.nl/feed/"
    metadata = {
        "name": "OneWorld",
        "full_name": "OneWorld",
        "spectrum": 2,  # left-progressive
        "media_type": "opinion_magazine",
    }
    text_from = "page"


class DeCorrespondentRssReader(MagazineFeedReader):
    """De Correspondent: articles are for members, so the feed's introduction is the text."""

    reader_id = "decorrespondent_rss"
    default_url = "https://decorrespondent.nl/feed/v1/publications"
    metadata = {
        "name": "De Correspondent",
        "full_name": "De Correspondent",
        "spectrum": 3,  # progressive
        "media_type": "background_online",
    }
    text_from = "summary"
    strip_query = True


class ReportersOnlineRssReader(MagazineFeedReader):
    """Reporters Online: a collective of independent journalists (reportage, background, culture;
    about three pieces a day). The feed has the full text, ending in a donation form."""

    reader_id = "reportersonline_rss"
    default_url = "https://reportersonline.nl/feed/"
    metadata = {
        "name": "Reporters Online",
        "full_name": "Reporters Online",
        "spectrum": 4.5,  # no party line; independent freelancers
        "media_type": "journalist_collective",
    }
    text_end = "Waardeer dit artikel!"


MAGAZINE_READERS: tuple[type[MagazineFeedReader], ...] = (
    EwMagazineRssReader,
    WyniasWeekRssReader,
    VrijNederlandRssReader,
    DeGroeneRssReader,
    FollowTheMoneyRssReader,
    OneWorldRssReader,
    DeCorrespondentRssReader,
    ReportersOnlineRssReader,
)
