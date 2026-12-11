"""
Unit tests for RSS feed readers and ingest service.

Tests cover parsing, deduplication, error handling, and retry logic
according to Story 1.1 acceptance criteria.
"""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path

import pytest
import httpx

import sys
import os

# Add backend directory to Python path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../..'))

from backend.app.feeds.base import FeedReader, FeedItem, FeedReaderError
from backend.app.feeds.nos import NosRssReader
from backend.app.feeds.nunl import NuRssReader
from backend.app.services.ingest_service import IngestService


# Test data paths
FIXTURES_DIR = Path(__file__).parent.parent / "fixtures" / "rss"
NOS_SAMPLE_RSS = FIXTURES_DIR / "nos_sample.xml"
NUNL_SAMPLE_RSS = FIXTURES_DIR / "nunl_sample.xml"


class TestFeedItem:
    """Test FeedItem data class validation."""

    def test_valid_feed_item(self):
        """Test creating a valid FeedItem."""
        item = FeedItem(
            guid="test-guid",
            url="https://example.com/article",
            title="Test Article",
            summary="Test summary",
            published_at=datetime.now(),
            source_metadata={"source": "test"}
        )
        assert item.guid == "test-guid"
        assert item.url == "https://example.com/article"
        assert item.title == "Test Article"

    def test_feed_item_missing_guid(self):
        """Test FeedItem validation with missing guid."""
        with pytest.raises(ValueError, match="guid is required"):
            FeedItem(
                guid="",
                url="https://example.com/article",
                title="Test Article",
                summary=None,
                published_at=datetime.now(),
                source_metadata={}
            )

    def test_feed_item_missing_url(self):
        """Test FeedItem validation with missing URL."""
        with pytest.raises(ValueError, match="url is required"):
            FeedItem(
                guid="test-guid",
                url="",
                title="Test Article",
                summary=None,
                published_at=datetime.now(),
                source_metadata={}
            )

    def test_feed_item_missing_title(self):
        """Test FeedItem validation with missing title."""
        with pytest.raises(ValueError, match="title is required"):
            FeedItem(
                guid="test-guid",
                url="https://example.com/article",
                title="",
                summary=None,
                published_at=datetime.now(),
                source_metadata={}
            )


class TestNosRssReader:
    """Test NOS RSS reader implementation."""

    def setup_method(self):
        """Set up test instance."""
        self.reader = NosRssReader("https://feeds.nos.nl/nosnieuwsalgemeen")

    def test_reader_properties(self):
        """Test reader ID and source metadata."""
        assert self.reader.id == "nos_rss"
        metadata = self.reader.source_metadata
        assert metadata["name"] == "NOS"
        assert metadata["spectrum"] == 4  # 0=far-left, 10=far-right
        assert metadata["country"] == "NL"

    @pytest.mark.asyncio
    async def test_fetch_success(self):
        """Test successful RSS feed fetching and parsing."""
        from contextlib import asynccontextmanager

        # Load sample RSS content
        with open(NOS_SAMPLE_RSS, "r", encoding="utf-8") as f:
            sample_rss = f.read()

        # Mock HTTP response
        mock_response = MagicMock()
        mock_response.content = sample_rss.encode("utf-8")
        mock_response.raise_for_status = MagicMock()

        # Mock the HTTP client context manager
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        @asynccontextmanager
        async def mock_http_client(*args, **kwargs):
            yield mock_client

        with patch('backend.app.feeds.nos.http_client', mock_http_client):
            items = await self.reader.fetch()

            # Verify HTTP call
            mock_client.get.assert_called_once_with(self.reader.feed_url)
            mock_response.raise_for_status.assert_called_once()

            # Verify parsed items
            assert len(items) == 3

            # Check first item details
            first_item = items[0]
            assert first_item.guid == "nos-2525901"
            assert first_item.title == "Kabinet presenteert nieuwe klimaatmaatregelen"
            assert "nos.nl" in first_item.url
            assert first_item.summary is not None
            assert first_item.published_at is not None
            assert first_item.source_metadata["name"] == "NOS"

    @pytest.mark.asyncio
    async def test_fetch_http_error(self):
        """Test HTTP error handling with retry."""
        from contextlib import asynccontextmanager

        mock_response = MagicMock()
        mock_response.status_code = 404

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.HTTPStatusError(
            "Not Found", request=MagicMock(), response=mock_response
        ))

        @asynccontextmanager
        async def mock_http_client(*args, **kwargs):
            yield mock_client

        with patch('backend.app.feeds.nos.http_client', mock_http_client):
            with pytest.raises(FeedReaderError, match="HTTP error fetching NOS RSS"):
                await self.reader.fetch()

            # Verify retries (at least one call, retry logic tested separately)
            assert mock_client.get.call_count >= 1

    @pytest.mark.asyncio
    async def test_fetch_network_error(self):
        """Test network error handling."""
        from contextlib import asynccontextmanager

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.RequestError("Connection failed"))

        @asynccontextmanager
        async def mock_http_client(*args, **kwargs):
            yield mock_client

        with patch('backend.app.feeds.nos.http_client', mock_http_client):
            with pytest.raises(FeedReaderError, match="Network error fetching NOS RSS"):
                await self.reader.fetch()

            # Verify retries (at least one call, retry logic tested separately)
            assert mock_client.get.call_count >= 1

    def test_filter_duplicates(self):
        """Test duplicate filtering by GUID and URL."""
        items = [
            FeedItem(
                guid="guid1", url="url1", title="Title 1",
                summary=None, published_at=datetime.now(), source_metadata={}
            ),
            FeedItem(
                guid="guid1", url="url2", title="Title 2",  # Duplicate GUID
                summary=None, published_at=datetime.now(), source_metadata={}
            ),
            FeedItem(
                guid="guid3", url="url1", title="Title 3",  # Duplicate URL
                summary=None, published_at=datetime.now(), source_metadata={}
            ),
            FeedItem(
                guid="guid4", url="url4", title="Title 4",  # Unique
                summary=None, published_at=datetime.now(), source_metadata={}
            ),
        ]

        filtered = self.reader._filter_duplicates(items)
        assert len(filtered) == 2  # Only first and last items should remain
        assert filtered[0].guid == "guid1"
        assert filtered[1].guid == "guid4"

    def test_clean_html(self):
        """Test HTML cleaning utility."""
        html_text = "<p>This is <strong>bold</strong> text with <a href='#'>links</a>.</p>"
        clean_text = self.reader._clean_html(html_text)
        assert clean_text == "This is bold text with links."

        # Test with None/empty
        assert self.reader._clean_html(None) == ""
        assert self.reader._clean_html("") == ""

    @pytest.mark.asyncio
    async def test_context_manager(self):
        """Test that http_client context manager works correctly."""
        from backend.app.feeds.base import http_client

        # Verify the context manager creates and closes clients properly
        async with http_client() as client:
            assert client is not None
            assert isinstance(client, httpx.AsyncClient)


class TestNuRssReader:
    """Test NU.nl RSS reader implementation."""

    def setup_method(self):
        """Set up test instance."""
        self.reader = NuRssReader("https://www.nu.nl/rss/Algemeen")

    def test_reader_properties(self):
        """Test reader ID and source metadata."""
        assert self.reader.id == "nunl_rss"
        metadata = self.reader.source_metadata
        assert metadata["name"] == "NU.nl"
        assert metadata["spectrum"] == 6  # 0=far-left, 10=far-right
        assert metadata["country"] == "NL"

    @pytest.mark.asyncio
    async def test_fetch_success(self):
        """Test successful RSS feed fetching and parsing."""
        from contextlib import asynccontextmanager

        # Load sample RSS content
        with open(NUNL_SAMPLE_RSS, "r", encoding="utf-8") as f:
            sample_rss = f.read()

        # Mock HTTP response
        mock_response = MagicMock()
        mock_response.content = sample_rss.encode("utf-8")
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        @asynccontextmanager
        async def mock_http_client(*args, **kwargs):
            yield mock_client

        with patch('backend.app.feeds.nunl.http_client', mock_http_client):
            items = await self.reader.fetch()

            # Verify parsed items
            assert len(items) == 3

            # Check first item details
            first_item = items[0]
            assert "tweede-kamer-debatteert" in first_item.url
            assert "Tweede Kamer" in first_item.title
            assert first_item.source_metadata["name"] == "NU.nl"


YOUTUBE_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/"
      xmlns="http://www.w3.org/2005/Atom">
 <title>Een blik op de NOS</title>
 <entry>
  <id>yt:video:MRWPnZVOtCc</id>
  <yt:videoId>MRWPnZVOtCc</yt:videoId>
  <yt:channelId>UCpsU4OfNLGVyTmKs4Ir28LQ</yt:channelId>
  <title>"vliegramp" = 9/11-achtige terreuraanslag</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=MRWPnZVOtCc"/>
  <published>2026-10-02T19:18:49+00:00</published>
  <media:group>
   <media:title>"vliegramp" = 9/11-achtige terreuraanslag</media:title>
   <media:thumbnail url="https://i2.ytimg.com/vi/MRWPnZVOtCc/hqdefault.jpg" width="480" height="360"/>
   <media:description>Bij monde van Winfried Baijens zegt de NOS dat de piloot een "vliegramp" heeft voorkomen.</media:description>
  </media:group>
 </entry>
</feed>
"""


class TestAndereKrantMetaContent:
    """De Andere Krant's feed carries the full article text, so only the title says what an item is."""

    @staticmethod
    def item(title: str, text: str) -> FeedItem:
        return FeedItem(
            guid=f"https://deanderekrant.nl/{abs(hash(title))}/",
            url=f"https://deanderekrant.nl/{abs(hash(title))}/",
            title=title,
            summary=text,
            published_at=datetime(2026, 10, 19, 7, 0, tzinfo=timezone.utc),
            source_metadata={},
        )

    @pytest.mark.parametrize(
        "title, text",
        [
            # 2026-10-19: dropped as a "table of contents" for using ook, verder and bovendien
            (
                "Kabinet Jetten jaagt huishoudens op kosten met verplichte slimme warmtepomp",
                "Het kabinet wil ook de bestaande ketels vervangen. Verder moeten huishoudens "
                "bovendien een slimme meter nemen.",
            ),
            # 2026-10-19: dropped as a promotion for the word "abonnementen" in the text
            (
                "Tweede Kamer bespreekt ‘recht op leven zonder digitale identiteit’",
                "Diploma's, banksaldo, medische gegevens, abonnementen, contractuele relaties.",
            ),
        ],
    )
    def test_news_with_such_words_in_its_text_stays(self, title, text):
        from backend.app.feeds.anderekrant import AndereKrantRssReader

        reader = AndereKrantRssReader("https://deanderekrant.nl/feed/")
        assert not reader._is_meta_content(self.item(title, text))

    @pytest.mark.parametrize(
        "title",
        ["2026 – Uitgave 42", "Deze week in De Andere Krant", "Neem een abonnement", "Bestel nu de krant"],
    )
    def test_editions_and_promotions_go(self, title):
        from backend.app.feeds.anderekrant import AndereKrantRssReader

        reader = AndereKrantRssReader("https://deanderekrant.nl/feed/")
        assert reader._is_meta_content(self.item(title, "Lees ook dit verder en bovendien dat."))


DDS_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:atom="http://www.w3.org/2005/Atom" version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
    <channel>
        <title>News - Dagelijksestandaard.nl</title>
        <link>https://www.dagelijksestandaard.nl/sitemap/news.xml</link>
        <item>
            <title>Macron praat, Parijs brandt</title>
            <link>https://www.dagelijksestandaard.nl/buitenland/macron-tv-toespraak-parijs</link>
            <guid isPermaLink="false">urn:uuid:3b64d167b128cd8ae0c5a7b4f76c8e44</guid>
            <description><![CDATA[ Je zit thuis, de televisie aan &#8211; en de president belooft orde... <img src="https://r.testifier.nl/x/macron.jpg" class="type:primaryImage"> ]]></description>
            <enclosure url="https://r.testifier.nl/x/macron.jpg" length="0" type="image/jpeg"></enclosure>
            <pubDate>Mon, 19 Oct 2026 15:00:00 +0200</pubDate>
        </item>
    </channel>
</rss>
"""


class TestDagelijkseStandaardReader:
    """De Dagelijkse Standaard: RSS at /sitemap/news.xml with a teaser; the page gives the text."""

    @pytest.mark.asyncio
    async def test_items_carry_teaser_date_and_image(self):
        from contextlib import asynccontextmanager

        from backend.app.feeds.dagelijksestandaard import DagelijkseStandaardRssReader

        response = MagicMock()
        response.content = DDS_FEED
        response.raise_for_status = MagicMock()
        client = AsyncMock()
        client.get = AsyncMock(return_value=response)

        @asynccontextmanager
        async def mock_http_client(*args, **kwargs):
            yield client

        url = "https://www.dagelijksestandaard.nl/sitemap/news.xml"
        reader = DagelijkseStandaardRssReader(url)
        with patch("backend.app.feeds.dagelijksestandaard.http_client", mock_http_client):
            items = await reader.fetch()

        client.get.assert_called_once_with(url)
        assert reader.id == "dagelijksestandaard_rss"
        [item] = items
        assert item.guid == "urn:uuid:3b64d167b128cd8ae0c5a7b4f76c8e44"
        assert item.url == "https://www.dagelijksestandaard.nl/buitenland/macron-tv-toespraak-parijs"
        assert item.title == "Macron praat, Parijs brandt"
        assert item.summary == "Je zit thuis, de televisie aan – en de president belooft orde..."
        assert item.published_at == datetime(2026, 10, 19, 13, 0, tzinfo=timezone.utc)
        assert item.image_url == "https://r.testifier.nl/x/macron.jpg"
        assert item.source_metadata["name"] == "De Dagelijkse Standaard"
        assert item.source_metadata["spectrum"] == 9
        # No full text in the feed: the ingest fetches the page
        assert "full_text_from_feed" not in item.source_metadata


EW_FEED = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"
    xmlns:content="http://purl.org/rss/1.0/modules/content/"
    xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:media="http://search.yahoo.com/mrss/"
    xmlns:article="http://ewmagazine.nl/modules/article/">
<channel>
    <title>EW</title>
    <link>https://www.ewmagazine.nl</link>
    <item>
        <title>Van Kaag tot Boekholt-O&#8217;Sullivan: D66 loopt vast</title>
        <link>https://www.ewmagazine.nl/politiek/2026/12/d66-kamerdebat-democratie-1596092/</link>
        <pubDate>Sun, 06 Dec 2026 15:00:00 +0000</pubDate>
        <dc:creator><![CDATA[Afshin Ellian]]></dc:creator>
        <category><![CDATA[Politiek]]></category>
        <guid isPermaLink="false">https://www.ewmagazine.nl/?p=1596092</guid>
        <article:type>free</article:type>
        <description><![CDATA[Et in Arcadia ego, zal de minister hebben gedacht. [&#8230;]]]></description>
        <content:encoded><![CDATA[<p>Een ontspoord begrotingsdebat legt een dieper probleem bloot.</p>
<h2>Het paradijs</h2>
<p>Et in Arcadia ego, zal de minister hebben gedacht.</p>
]]></content:encoded>
        <media:content type="image/jpeg" url="https://www.ewmagazine.nl/uploads/2026/12/download.jpeg">
            <media:thumbnail url="https://www.ewmagazine.nl/uploads/2026/12/download.jpeg" />
        </media:content>
    </item>
    <item>
        <title>&#8216;Willem III was een meester in intrige&#8217;</title>
        <link>https://www.ewmagazine.nl/kennis/2026/12/willem-iii-invasie-engeland-1688-1596046/</link>
        <pubDate>Mon, 07 Dec 2026 06:00:00 +0000</pubDate>
        <guid isPermaLink="false">https://www.ewmagazine.nl/?p=1596046</guid>
        <article:type>premium</article:type>
        <description><![CDATA[Alleen de eerste zin.]]></description>
        <content:encoded><![CDATA[<p>Alleen de eerste zin.</p>]]></content:encoded>
    </item>
</channel>
</rss>
"""


async def _fetch_magazine(reader_cls, feed: bytes):
    """Run a magazine reader on a feed (backend/app/feeds/magazines.py)."""
    from contextlib import asynccontextmanager

    response = MagicMock()
    response.content = feed
    response.raise_for_status = MagicMock()
    client = AsyncMock()
    client.get = AsyncMock(return_value=response)

    @asynccontextmanager
    async def mock_http_client(*args, **kwargs):
        yield client

    reader = reader_cls(reader_cls.default_url)
    with patch("backend.app.feeds.magazines.http_client", mock_http_client):
        items = await reader.fetch()
    client.get.assert_called_once_with(reader_cls.default_url)
    return reader, items


class TestMagazineReaders:
    """The magazines (2026-12-07): supplementary sources; where their text comes from differs."""

    @pytest.mark.asyncio
    async def test_ew_free_items_come_with_their_text_and_premium_items_are_left_out(self):
        from backend.app.feeds.magazines import EwMagazineRssReader

        reader, items = await _fetch_magazine(EwMagazineRssReader, EW_FEED)

        assert reader.id == "ewmagazine_rss"
        assert [item.guid for item in items] == ["https://www.ewmagazine.nl/?p=1596092"]
        item = items[0]
        assert item.url == "https://www.ewmagazine.nl/politiek/2026/12/d66-kamerdebat-democratie-1596092/"
        assert item.title == "Van Kaag tot Boekholt-O’Sullivan: D66 loopt vast"
        assert item.summary == "Et in Arcadia ego, zal de minister hebben gedacht.…"
        assert item.published_at == datetime(2026, 12, 6, 15, 0, 0, tzinfo=timezone.utc)
        assert item.image_url == "https://www.ewmagazine.nl/uploads/2026/12/download.jpeg"
        assert item.source_metadata["full_text_from_feed"] == (
            "Een ontspoord begrotingsdebat legt een dieper probleem bloot.\n"
            "Het paradijs\n"
            "Et in Arcadia ego, zal de minister hebben gedacht."
        )
        assert item.source_metadata["name"] == "EW"
        assert item.source_metadata["spectrum"] == 7
        assert item.source_metadata["author"] == "Afshin Ellian"
        assert item.source_metadata["categories"] == ["Politiek"]
        # Joins news, never starts a news item (event_service.is_supplementary)
        assert item.source_metadata["supplementary"] is True
        assert "text_is_intro" not in item.source_metadata

    @pytest.mark.asyncio
    async def test_de_correspondent_gives_its_introduction_once_without_tracking(self):
        from backend.app.feeds.magazines import DeCorrespondentRssReader

        _, items = await _fetch_magazine(DeCorrespondentRssReader, CORRESPONDENT_FEED)

        assert [item.url for item in items] == ["https://decorrespondent.nl/17439"]
        item = items[0]
        assert item.title == "De bitterzoete paradox van een suikertaks"
        assert item.source_metadata["full_text_from_feed"] == (
            "Een suikertaks werkt.\nMaar wie betaalt hem?"
        )
        assert item.source_metadata["text_is_intro"] is True
        assert item.source_metadata["supplementary"] is True
        assert item.source_metadata["name"] == "De Correspondent"

    @pytest.mark.asyncio
    async def test_de_groene_has_its_text_fetched_from_the_page(self):
        from backend.app.feeds.magazines import DeGroeneRssReader

        _, items = await _fetch_magazine(DeGroeneRssReader, GROENE_FEED)

        item = items[0]
        assert item.url == "https://www.groene.nl/artikel/een-bomgordel-van-karton"
        assert item.summary == "Hoe kan het dat je veroordeeld wordt?"
        assert item.published_at == datetime(2026, 12, 7, 0, 0, tzinfo=timezone(timedelta(hours=1)))
        assert item.source_metadata["author"] == "Anouk Kootstra"
        # No text from the feed: the ingest fetches the page
        assert "full_text_from_feed" not in item.source_metadata

    @pytest.mark.asyncio
    async def test_nrc_is_a_main_source_whose_page_gives_the_text(self):
        """Owner 2026-12-08: NRC a main source. Its articles start news items (not supplementary);
        puzzles and The Economist in translation are no news of NRC's own."""
        from backend.app.feeds.nrc import NrcRssReader
        from backend.app.services.source_service import DEFAULT_MAIN_SOURCES

        reader, items = await _fetch_magazine(NrcRssReader, NRC_FEED)

        assert reader.id == "nrc_rss" and reader.id in DEFAULT_MAIN_SOURCES
        assert [item.url for item in items] == ["https://www.nrc.nl/nieuws/2026/12/08/afder-ulrich-siegmund-a4943313"]
        metadata = items[0].source_metadata
        assert metadata["name"] == "NRC"
        assert "supplementary" not in metadata
        assert "full_text_from_feed" not in metadata

    @pytest.mark.asyncio
    async def test_reporters_online_ends_its_text_before_the_donation_form(self):
        from backend.app.feeds.magazines import ReportersOnlineRssReader

        reader, items = await _fetch_magazine(ReportersOnlineRssReader, REPORTERS_ONLINE_FEED)

        assert reader.id == "reportersonline_rss"
        metadata = items[0].source_metadata
        assert metadata["full_text_from_feed"] == (
            "Van de gevangenissen in Idlib tot de ministeries in Damascus.\n"
            "De vrouwen mogen thuisblijven."
        )
        assert metadata["supplementary"] is True
        assert metadata["author"] == "Domicela Heijmeriks"

    def test_reporters_online_leaves_out_its_daily_round_up_of_american_news(self):
        from backend.app.ingestion.profiles import load_source_profiles

        load_source_profiles.cache_clear()
        profile = load_source_profiles()["reportersonline_rss"]
        assert profile.skip_rule(url=None, title="Trump dag 687: Trump dreigt stopzetting hulp")
        assert not profile.skip_rule(url=None, title="Jihadist in een maatpak")

    @pytest.mark.asyncio
    async def test_the_nederlands_dagblad_gives_its_lead_for_the_free_start_of_the_page(self):
        """Owner 2026-12-11: a main source (2026-12-08 supplementary). An own article is for subscribers: the page
        shows its first paragraphs, the feed the lead; ANP copy (/varia/) is left out."""
        from backend.app.feeds.nd import NederlandsDagbladRssReader
        from backend.app.ingestion.profiles import load_source_profiles

        reader, items = await _fetch_magazine(NederlandsDagbladRssReader, ND_FEED)

        assert reader.id == "nd_rss"
        item = items[0]
        assert item.title == "Ruime Kamermeerderheid akkoord met permanente terrorismewet"
        assert item.image_url == "https://images.pubble.cloud/worker/jpg/default/840/854434/x"
        metadata = item.source_metadata
        assert metadata["name"] == "Nederlands Dagblad"
        assert "supplementary" not in metadata
        assert metadata["text_is_intro"] is True
        assert metadata["lead_from_feed"] == "De Tweede Kamer heeft dinsdag voor de terrorismewet gestemd."
        # The ingest fetches the page
        assert "full_text_from_feed" not in metadata

        load_source_profiles.cache_clear()
        profile = load_source_profiles()["nd_rss"]
        assert profile.skip_rule(url=items[1].url, title=items[1].title) == "/varia/"
        assert not profile.skip_rule(url=item.url, title=item.title)

    @pytest.mark.asyncio
    async def test_the_vredessite_is_read_from_the_blocks_of_its_news_menu(self):
        """The Vredessite has no feed (2026-12-08): the menu gives title, day, lead and link."""
        from contextlib import asynccontextmanager
        from zoneinfo import ZoneInfo

        from backend.app.feeds.vredessite import VredessiteReader

        response = MagicMock()
        response.content = VREDESSITE_MENU.encode("cp1252")
        response.raise_for_status = MagicMock()
        client = AsyncMock()
        client.get = AsyncMock(return_value=response)

        @asynccontextmanager
        async def mock_http_client(*args, **kwargs):
            yield client

        reader = VredessiteReader(VredessiteReader.default_url)
        with patch("backend.app.feeds.vredessite.http_client", mock_http_client):
            items = await reader.fetch()

        assert reader.id == "vredessite_html"
        assert [item.url for item in items] == [
            "https://www.vredessite.nl/nieuws/sipri_2686.html",
            "https://www.vredessite.nl/nieuws/lavrov_2684.html",
        ]
        item = items[0]
        assert item.title == "Wereldwijde omzet wapenindustrie stijgt met 7,7% naar recordhoogte"
        assert item.summary == "In 2025 is de omzet van de 100 grootste wapenproducenten gestegen, meldt SIPRI."
        assert item.source_metadata["name"] == "Vredessite"
        assert item.source_metadata["supplementary"] is True
        assert "full_text_from_feed" not in item.source_metadata
        # Only the day: an earlier day is the end of that day in Amsterdam
        assert items[1].published_at == datetime(2026, 12, 2, 23, 59, 59, tzinfo=ZoneInfo("Europe/Amsterdam"))

    def test_a_vredessite_piece_of_today_gets_the_moment_it_is_first_seen(self):
        from backend.app.feeds.vredessite import VredessiteReader

        now = datetime(2026, 12, 8, 21, 30, tzinfo=timezone.utc)  # 22:30 in Amsterdam
        assert VredessiteReader._published_at("8-12-2026", now=now) == now
        late = datetime(2026, 12, 8, 23, 30, tzinfo=timezone.utc)  # already 9 December there
        assert VredessiteReader._published_at("8-12-2026", now=late) < late
        with pytest.raises(ValueError):
            VredessiteReader._published_at("", now=now)

    def test_every_magazine_has_a_profile(self):
        """Without a profile a magazine has no min_words (paywalled pages would be stored)."""
        from backend.app.feeds.magazines import MAGAZINE_READERS
        from backend.app.feeds.nd import NederlandsDagbladRssReader
        from backend.app.feeds.vredessite import VredessiteReader
        from backend.app.ingestion.profiles import load_source_profiles

        load_source_profiles.cache_clear()
        profiles = load_source_profiles()
        for reader_cls in (*MAGAZINE_READERS, NederlandsDagbladRssReader, VredessiteReader):
            profile = profiles[reader_cls.reader_id]
            assert str(profile.feed_url) == reader_cls.default_url
            assert profile.min_words
            assert (profile.parser == "rss_only") == (reader_cls.text_from != "page")


CORRESPONDENT_FEED = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0">
<channel>
    <title>De Correspondent</title>
    <link>https://decorrespondent.nl</link>
    <item>
        <title>De bitterzoete paradox van een suikertaks</title>
        <link>https://decorrespondent.nl/17439?pk_campaign=rss-feed&amp;pk_medium=rss&amp;pk_source=publications</link>
        <guid>https://decorrespondent.nl/17439</guid>
        <author>Adriaan ter Braack</author>
        <pubDate>Fri, 04 Dec 2026 04:45:06 +0000</pubDate>
        <description><![CDATA[<p>Een suikertaks werkt.</p><p>Maar wie betaalt hem?</p>]]></description>
    </item>
    <item>
        <title>De bitterzoete paradox van een suikertaks</title>
        <link>https://decorrespondent.nl/17423?pk_campaign=rss-feed</link>
        <guid>https://decorrespondent.nl/17423</guid>
        <pubDate>Fri, 04 Dec 2026 04:45:00 +0000</pubDate>
        <description><![CDATA[<p>Een suikertaks werkt.</p>]]></description>
    </item>
</channel>
</rss>
"""


GROENE_FEED = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
    <title>De Groene Amsterdammer</title>
    <link href="https://www.groene.nl"/>
    <entry>
        <title>Hoe kan het dat je veroordeeld wordt voor een terroristisch misdrijf?</title>
        <link href="https://www.groene.nl/artikel/een-bomgordel-van-karton"/>
        <id>https://www.groene.nl/artikel/een-bomgordel-van-karton</id>
        <published>2026-12-07T00:00:00+01:00</published>
        <updated>2026-12-07T00:00:00+01:00</updated>
        <author><name>Anouk Kootstra</name></author>
        <summary>Hoe kan het dat je veroordeeld wordt?</summary>
    </entry>
</feed>
"""


REPORTERS_ONLINE_FEED = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"
    xmlns:content="http://purl.org/rss/1.0/modules/content/"
    xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel>
    <title>Reporters Online</title>
    <link>https://reportersonline.nl</link>
    <item>
        <title>Jihadist in een maatpak</title>
        <link>https://reportersonline.nl/jihadist-in-een-maatpak/</link>
        <dc:creator><![CDATA[Domicela Heijmeriks]]></dc:creator>
        <pubDate>Mon, 07 Dec 2026 07:00:00 +0000</pubDate>
        <guid isPermaLink="false">https://reportersonline.nl/?p=1</guid>
        <description><![CDATA[Van de gevangenissen in Idlib tot de ministeries in Damascus.]]></description>
        <content:encoded><![CDATA[<p>Van de gevangenissen in Idlib tot de ministeries in Damascus.</p>
<p>De vrouwen mogen thuisblijven.</p>
<div class="donatieformlinks"><h2>Waardeer dit artikel!</h2>Dit artikel las je gratis.</div>
<p>Steun de auteurs van Reporters Online</p>]]></content:encoded>
    </item>
</channel>
</rss>
"""


ND_FEED = b"""<?xml version="1.0" encoding="utf-8"?><rss version="2.0">
<channel>
    <title>RSS feed nd.nl </title>
    <link>https://www.nd.nl/</link>
    <item>
        <guid isPermaLink="true">https://www.nd.nl/nieuws/politiek/1341833/terrorismewet</guid>
        <link>https://www.nd.nl/nieuws/politiek/1341833/terrorismewet</link>
        <title>Ruime Kamermeerderheid akkoord met permanente terrorismewet</title>
        <description>De Tweede Kamer heeft dinsdag voor de terrorismewet gestemd.</description>
        <pubDate>Tue, 08 Dec 2026 21:25:53 Z</pubDate>
        <enclosure type="image/jpeg" length="0" url="https://images.pubble.cloud/worker/jpg/default/840/854434/x"></enclosure>
    </item>
    <item>
        <guid isPermaLink="true">https://www.nd.nl/varia/varia/1341848/afghanistan</guid>
        <link>https://www.nd.nl/varia/varia/1341848/afghanistan</link>
        <title>Afghanistan meldt aanvallen op Pakistaanse provincie</title>
        <description>Het Afghaanse ministerie van Defensie zegt aanvallen te hebben uitgevoerd.</description>
        <pubDate>Tue, 08 Dec 2026 21:46:29 Z</pubDate>
    </item>
</channel>
</rss>
"""


VREDESSITE_MENU = """<html><head><meta http-equiv="Content-Type" content="text/html;charset=ISO-8859-1"></head>
<body><div id="container"><article>
<div class='item'><p><b>Wereldwijde omzet wapenindustrie stijgt met 7,7% naar recordhoogte</b></p><p><span class='datum'>8-12-2026</span> In 2025 is de omzet van de 100 grootste wapenproducenten gestegen, meldt SIPRI.<br /><small><b><a href=sipri_2686.html>meer lezen</a></b></small></p><div class='gelijk'></div></div>
<div class='item'><p><b>De oorlog in Oekraïne escaleert. Begin met luisteren</b></p><p><span class='datum'>2-12-2026</span> Voor een diplomatieke oplossing is het nodig de standpunten te kennen.<br /><small><b><a href=lavrov_2684.html>meer lezen</a></b></small></p><div class='gelijk'></div></div>
<div class='item'><p><b>Een blok zonder link</b></p><p><span class='datum'>1-12-2026</span> Geen link.</p></div>
</article></div></body></html>
"""


NRC_FEED = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0">
<channel>
    <title>Nieuws, achtergronden en onderzoeksjournalistiek - NRC</title>
    <link>https://www.nrc.nl</link>
    <item>
        <title>AfD'er Ulrich Siegmund verkozen tot eerste extreemrechtse deelstaatpremier</title>
        <link>https://www.nrc.nl/nieuws/2026/12/08/afder-ulrich-siegmund-a4943313</link>
        <guid>https://www.nrc.nl/nieuws/2026/12/08/afder-ulrich-siegmund-a4943313</guid>
        <pubDate>Tue, 08 Dec 2026 12:45:00 +0100</pubDate>
        <category>Vandaag</category>
        <description><![CDATA[Ulrich Siegmund wordt de eerste minister-president namens de AfD.]]></description>
    </item>
    <item>
        <title>Waarom Europa zijn defensie zelf moet betalen</title>
        <link>https://www.nrc.nl/nieuws/2026/12/08/economist-defensie-a4943300</link>
        <pubDate>Tue, 08 Dec 2026 10:00:00 +0100</pubDate>
        <category>Uit The Economist</category>
        <description><![CDATA[Een vertaald artikel.]]></description>
    </item>
    <item>
        <title>De puzzels van dinsdag</title>
        <link>https://www.nrc.nl/puzzels/2026/12/08/sudoku</link>
        <pubDate>Tue, 08 Dec 2026 06:00:00 +0100</pubDate>
        <category>De puzzels van vandaag</category>
    </item>
</channel>
</rss>
"""


INDEPEN_FEED = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"
    xmlns:content="http://purl.org/rss/1.0/modules/content/"
    xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel>
    <title>INDEPEN</title>
    <link>https://indepen.eu</link>
    <item>
        <title>Migratie verantwoordelijk voor 60 procent van de woningvraag</title>
        <link>https://indepen.eu/migratie-verantwoordelijk-voor-60-procent-van-de-woningvraag/</link>
        <dc:creator><![CDATA[Redactie Indepen]]></dc:creator>
        <pubDate>Mon, 19 Oct 2026 06:16:53 +0000</pubDate>
        <category><![CDATA[Politiek]]></category>
        <category><![CDATA[Uitgelicht]]></category>
        <guid isPermaLink="false">https://indepen.eu/?p=73774</guid>
        <description><![CDATA[Deze kop staat boven een artikel van Binnenlands Bestuur en leidde recent tot nogal wat ophef. Eindelijk hebben [&#8230;]]]></description>
        <content:encoded><![CDATA[<p><em>Deze kop staat boven een artikel van Binnenlands Bestuur en leidde recent tot nogal wat ophef.</em></p>
<h2>Migratieonderzoek van het Economisch Instituut voor de Bouw</h2>
<p>Dat blijkt uit <a href="https://www.eib.nl/x.pdf" rel="noopener" target="_blank">onderzoek</a> van het EIB.</p>
<ul>
<li>arbeidsmigranten</li>
<li>asielmigranten</li>
</ul>
<p>Minister Boekholt-O&#8217;Sullivan reageerde.</p>
]]></content:encoded>
    </item>
    <item>
        <title>Een bericht zonder volledige tekst</title>
        <link>https://indepen.eu/een-bericht-zonder-volledige-tekst/</link>
        <pubDate>Mon, 19 Oct 2026 08:00:00 +0000</pubDate>
        <guid isPermaLink="false">https://indepen.eu/?p=73775</guid>
        <description><![CDATA[Alleen het begin [&#8230;]]]></description>
    </item>
</channel>
</rss>
"""


class TestIndepenReader:
    """INDEPEN: the WordPress feed holds the full text; the page (with comments) is never fetched."""

    @staticmethod
    async def fetch_items():
        from contextlib import asynccontextmanager

        from backend.app.feeds.indepen import IndepenRssReader

        response = MagicMock()
        response.content = INDEPEN_FEED
        response.raise_for_status = MagicMock()
        client = AsyncMock()
        client.get = AsyncMock(return_value=response)

        @asynccontextmanager
        async def mock_http_client(*args, **kwargs):
            yield client

        reader = IndepenRssReader("https://indepen.eu/feed/")
        with patch("backend.app.feeds.indepen.http_client", mock_http_client):
            items = await reader.fetch()
        client.get.assert_called_once_with("https://indepen.eu/feed/")
        assert reader.id == "indepen_rss"
        return items

    @pytest.mark.asyncio
    async def test_the_text_comes_from_the_feed_a_line_per_paragraph(self):
        item, _ = await self.fetch_items()

        assert item.guid == "https://indepen.eu/?p=73774"
        assert item.url == "https://indepen.eu/migratie-verantwoordelijk-voor-60-procent-van-de-woningvraag/"
        assert item.title == "Migratie verantwoordelijk voor 60 procent van de woningvraag"
        assert item.summary == (
            "Deze kop staat boven een artikel van Binnenlands Bestuur en leidde recent tot nogal wat "
            "ophef. Eindelijk hebben…"
        )
        assert item.published_at == datetime(2026, 10, 19, 6, 16, 53, tzinfo=timezone.utc)
        assert item.image_url is None
        assert item.source_metadata["full_text_from_feed"] == (
            "Deze kop staat boven een artikel van Binnenlands Bestuur en leidde recent tot nogal wat ophef.\n"
            "Migratieonderzoek van het Economisch Instituut voor de Bouw\n"
            "Dat blijkt uit onderzoek van het EIB.\n"
            "arbeidsmigranten\n"
            "asielmigranten\n"
            "Minister Boekholt-O’Sullivan reageerde."
        )
        assert item.source_metadata["name"] == "INDEPEN"
        assert item.source_metadata["spectrum"] == "alternative"
        assert item.source_metadata["author"] == "Redactie Indepen"
        assert item.source_metadata["categories"] == ["Politiek", "Uitgelicht"]

    @pytest.mark.asyncio
    async def test_without_full_text_the_excerpt_is_the_text(self):
        _, item = await self.fetch_items()

        # Never empty: an empty text would send the ingest to the page, comments and all
        assert item.source_metadata["full_text_from_feed"] == "Alleen het begin…"


class TestEenBlikOpDeNosReader:
    """Een Blik op de NOS comes from its YouTube channel since X answers 403 (2025-12)."""

    @pytest.mark.asyncio
    async def test_videos_become_items_with_the_description_as_text(self):
        from contextlib import asynccontextmanager

        from backend.app.feeds.eenblikopdenos import DEFAULT_FEED_URL, EenBlikOpDeNosReader

        response = MagicMock()
        response.content = YOUTUBE_FEED
        response.raise_for_status = MagicMock()
        client = AsyncMock()
        client.get = AsyncMock(return_value=response)

        @asynccontextmanager
        async def mock_http_client(*args, **kwargs):
            yield client

        reader = EenBlikOpDeNosReader(DEFAULT_FEED_URL)
        with patch("backend.app.feeds.eenblikopdenos.http_client", mock_http_client):
            items = await reader.fetch()

        client.get.assert_called_once_with(DEFAULT_FEED_URL)
        assert reader.id == "eenblikopdenos_rss"
        [item] = items
        assert item.guid == "youtube-MRWPnZVOtCc"
        assert item.url == "https://www.youtube.com/watch?v=MRWPnZVOtCc"
        assert item.title == '"vliegramp" = 9/11-achtige terreuraanslag'
        assert item.published_at == datetime(2026, 10, 2, 19, 18, 49, tzinfo=timezone.utc)
        assert item.image_url == "https://i2.ytimg.com/vi/MRWPnZVOtCc/hqdefault.jpg"
        assert item.source_metadata["name"] == "Een Blik op de NOS"
        text = item.source_metadata["full_text_from_feed"]
        assert text.startswith('"vliegramp"') and "Winfried Baijens" in text


class TestIngestService:
    """Test IngestService orchestration."""

    def setup_method(self):
        """Set up test instance with mocked config."""
        with patch('backend.app.services.ingest_service.get_settings') as mock_settings:
            mock_settings.return_value.rss_nos_url = "https://mock-nos.nl/rss"
            mock_settings.return_value.rss_nunl_url = "https://mock-nu.nl/rss"
            mock_settings.return_value.rss_ad_url = "https://mock-ad.nl/rss"
            mock_settings.return_value.rss_rtl_url = "https://mock-rtl.nl/rss"
            mock_settings.return_value.rss_telegraaf_url = "https://mock-telegraaf.nl/rss"
            mock_settings.return_value.rss_volkskrant_url = "https://mock-volkskrant.nl/rss"
            mock_settings.return_value.rss_parool_url = "https://mock-parool.nl/rss"
            mock_settings.return_value.rss_anderekrant_url = "https://mock-anderekrant.nl/rss"
            mock_settings.return_value.rss_trouw_url = "https://mock-trouw.nl/rss"
            mock_settings.return_value.rss_geenstijl_url = "https://mock-geenstijl.nl/atom"
            mock_settings.return_value.rss_ninefornews_url = "https://mock-ninefornews.nl/feed"
            mock_settings.return_value.rss_nieuwrechts_url = "https://mock-nieuwrechts.nl/rss"
            mock_settings.return_value.rss_dagelijksestandaard_url = "https://mock-dagelijksestandaard.nl/sitemap/news.xml"
            mock_settings.return_value.rss_indepen_url = "https://mock-indepen.eu/feed/"
            mock_settings.return_value.rss_eenblikopdenos_url = "https://mock-xcancel.com/eenblikopdenos/rss"
            self.service = IngestService()

    def test_reader_registration(self):
        """Test that readers are properly registered."""
        assert len(self.service.readers) == 62  # 36 outlets added on 2026-12-11
        assert "nos_rss" in self.service.readers
        assert "nunl_rss" in self.service.readers
        assert "ad_rss" in self.service.readers
        assert "rtl_rss" in self.service.readers
        assert "telegraaf_rss" in self.service.readers
        assert "volkskrant_rss" in self.service.readers
        assert "parool_rss" in self.service.readers
        assert "anderekrant_rss" in self.service.readers
        assert "trouw_rss" in self.service.readers
        assert "geenstijl_atom" in self.service.readers
        assert "ninefornews_rss" in self.service.readers
        assert "nieuwrechts_rss" in self.service.readers
        assert "dagelijksestandaard_rss" in self.service.readers
        assert "indepen_rss" in self.service.readers
        assert "nrc_rss" in self.service.readers
        assert "ewmagazine_rss" in self.service.readers
        assert "wyniasweek_rss" in self.service.readers
        assert "vrijnederland_rss" in self.service.readers
        assert "degroene_atom" in self.service.readers
        assert "ftm_rss" in self.service.readers
        assert "oneworld_rss" in self.service.readers
        assert "decorrespondent_rss" in self.service.readers
        assert "reportersonline_rss" in self.service.readers
        assert "nd_rss" in self.service.readers
        assert "vredessite_html" in self.service.readers
        assert "eenblikopdenos_rss" in self.service.readers

    def test_get_reader_info(self):
        """Test reader info retrieval."""
        info = self.service.get_reader_info()
        assert info["total_count"] == 62
        assert "nos_rss" in info["readers"]
        assert "nunl_rss" in info["readers"]
        assert "ad_rss" in info["readers"]
        assert "rtl_rss" in info["readers"]
        assert "telegraaf_rss" in info["readers"]
        assert "volkskrant_rss" in info["readers"]
        assert "parool_rss" in info["readers"]
        assert "anderekrant_rss" in info["readers"]
        assert "trouw_rss" in info["readers"]
        assert "geenstijl_atom" in info["readers"]
        assert "ninefornews_rss" in info["readers"]
        assert "nieuwrechts_rss" in info["readers"]
        assert "dagelijksestandaard_rss" in info["readers"]
        assert "indepen_rss" in info["readers"]
        assert "nrc_rss" in info["readers"]
        assert "ewmagazine_rss" in info["readers"]
        assert "wyniasweek_rss" in info["readers"]
        assert "vrijnederland_rss" in info["readers"]
        assert "degroene_atom" in info["readers"]
        assert "ftm_rss" in info["readers"]
        assert "oneworld_rss" in info["readers"]
        assert "decorrespondent_rss" in info["readers"]
        assert "reportersonline_rss" in info["readers"]
        assert "nd_rss" in info["readers"]
        assert "vredessite_html" in info["readers"]
        assert "eenblikopdenos_rss" in info["readers"]

        nos_info = info["readers"]["nos_rss"]
        assert nos_info["id"] == "nos_rss"
        # Check that url key exists (actual feed URL)
        assert "url" in nos_info
        assert nos_info["url"] == "https://feeds.nos.nl/nosnieuwsalgemeen"

    @pytest.mark.asyncio
    async def test_poll_feeds_success(self):
        """Test successful polling of all feeds."""
        # Mock successful fetch for all readers with valid URLs
        mock_items = [
            FeedItem(
                guid="test1", url="https://example.com/article1", title="Title 1",
                summary="Summary 1", published_at=datetime.now(),
                source_metadata={"source": "test"}
            )
        ]

        for reader in self.service.readers.values():
            reader.fetch = AsyncMock(return_value=mock_items)
            reader.__aenter__ = AsyncMock(return_value=reader)
            reader.__aexit__ = AsyncMock(return_value=None)

        # Mock article processing to avoid actual HTTP calls
        async def mock_process(reader_id, items, profile, **kwargs):
            return {"ingested": len(items), "duplicates": 0, "fetch_failures": 0}

        self.service.process_feed_items = AsyncMock(side_effect=mock_process)

        # Mock enabled sources to return all reader IDs
        all_reader_ids = set(self.service.readers.keys())
        with patch('backend.app.services.ingest_service._get_enabled_source_ids', AsyncMock(return_value=all_reader_ids)):
            results = await self.service.poll_feeds(correlation_id="test-123")

        # Verify results
        assert results["success"] is True
        assert results["total_readers"] == 62
        assert results["successful_readers"] == 62
        assert results["failed_readers"] == 0
        assert results["total_items"] == 62  # 1 item per reader
        assert len(results["errors"]) == 0

    @pytest.mark.asyncio
    async def test_poll_feeds_partial_failure(self):
        """Test polling with one reader failing."""
        mock_items = [
            FeedItem(
                guid="test1", url="https://example.com/article1", title="Title 1",
                summary="Summary 1", published_at=datetime.now(),
                source_metadata={"source": "test"}
            )
        ]

        # Mock article processing to avoid actual HTTP calls
        async def mock_process(reader_id, items, profile, **kwargs):
            return {"ingested": len(items), "duplicates": 0, "fetch_failures": 0}

        self.service.process_feed_items = AsyncMock(side_effect=mock_process)

        # Mock readers: first one fails, rest succeed
        readers = list(self.service.readers.values())
        readers[0].fetch = AsyncMock(side_effect=FeedReaderError("Test error"))
        readers[0].__aenter__ = AsyncMock(return_value=readers[0])
        readers[0].__aexit__ = AsyncMock(return_value=None)

        for reader in readers[1:]:
            reader.fetch = AsyncMock(return_value=mock_items)
            reader.__aenter__ = AsyncMock(return_value=reader)
            reader.__aexit__ = AsyncMock(return_value=None)

        # Mock enabled sources to return all reader IDs
        all_reader_ids = set(self.service.readers.keys())
        with patch('backend.app.services.ingest_service._get_enabled_source_ids', AsyncMock(return_value=all_reader_ids)):
            results = await self.service.poll_feeds()

        # Verify results
        assert results["success"] is False
        assert results["successful_readers"] == 61  # 61 out of 62 succeed
        assert results["failed_readers"] == 1
        assert results["total_items"] == 61
        assert len(results["errors"]) == 1
        assert "Test error" in results["errors"][0]["error"]

    def test_serialize_item(self):
        """Test FeedItem serialization."""
        item = FeedItem(
            guid="test-guid",
            url="https://example.com",
            title="Test Title",
            summary="Test Summary",
            published_at=datetime(2025, 9, 28, 12, 0, 0),
            source_metadata={"source": "test", "spectrum": "center"}
        )

        serialized = self.service._serialize_item(item)

        assert serialized["guid"] == "test-guid"
        assert serialized["url"] == "https://example.com"
        assert serialized["title"] == "Test Title"
        assert serialized["summary"] == "Test Summary"
        assert serialized["published_at"] == "2025-09-28T12:00:00"
        assert serialized["source_metadata"]["spectrum"] == "center"

    @pytest.mark.asyncio
    async def test_test_readers(self):
        """Test reader connectivity testing."""
        # Mock readers for testing
        for reader in self.service.readers.values():
            reader.__aenter__ = AsyncMock(return_value=reader)
            reader.__aexit__ = AsyncMock(return_value=None)

        results = await self.service.test_readers()

        # Verify all readers tested
        assert len(results) == 62
        for reader_id in ["nos_rss", "nunl_rss", "ad_rss", "rtl_rss", "telegraaf_rss", "volkskrant_rss", "parool_rss", "anderekrant_rss", "trouw_rss", "geenstijl_atom", "ninefornews_rss", "nieuwrechts_rss", "dagelijksestandaard_rss", "indepen_rss", "nrc_rss", "ewmagazine_rss", "wyniasweek_rss", "vrijnederland_rss", "degroene_atom", "ftm_rss", "oneworld_rss", "decorrespondent_rss", "reportersonline_rss", "nd_rss", "vredessite_html", "eenblikopdenos_rss"]:
            assert reader_id in results
            assert results[reader_id]["status"] == "ok"


@pytest.mark.asyncio
async def test_integration_feeds_with_fixtures():
    """Integration test using actual RSS fixtures."""
    from contextlib import asynccontextmanager

    # Test NOS reader with fixture
    nos_reader = NosRssReader("https://mock-nos.nl/rss")

    with open(NOS_SAMPLE_RSS, "r", encoding="utf-8") as f:
        sample_rss = f.read()

    mock_response = MagicMock()
    mock_response.content = sample_rss.encode("utf-8")
    mock_response.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_response)

    @asynccontextmanager
    async def mock_http_client(*args, **kwargs):
        yield mock_client

    with patch('backend.app.feeds.nos.http_client', mock_http_client):
        items = await nos_reader.fetch()

    assert len(items) == 3

    # Verify we have the expected articles
    titles = [item.title for item in items]
    assert "Kabinet presenteert nieuwe klimaatmaatregelen" in titles
    assert "Europese Unie stelt nieuwe sancties in tegen Rusland" in titles
    assert "Inflatie daalt naar laagste niveau in twee jaar" in titles

    # Verify metadata
    for item in items:
        assert item.source_metadata["name"] == "NOS"
        assert item.source_metadata["spectrum"] == 4  # 0=far-left, 10=far-right
        assert item.guid.startswith("nos-")
        assert "nos.nl" in item.url