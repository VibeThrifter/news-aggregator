"""The outlets added on 2026-12-11 (owner: "bouw alles er maar in"): regional broadcasters and
newspapers, national outlets, opinion and investigative sites and sites without a usable feed.
Every one is a supplementary source; the feeds below are cut down from the real ones."""

import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

from backend.app.feeds.national import NATIONAL_READERS
from backend.app.feeds.opinion import OPINION_READERS
from backend.app.feeds.regional import REGIONAL_READERS
from backend.app.feeds.site_readers import SITE_READERS
from backend.app.ingestion.profiles import load_source_profiles

NEW_READERS = (*REGIONAL_READERS, *NATIONAL_READERS, *OPINION_READERS, *SITE_READERS)
AMSTERDAM = ZoneInfo("Europe/Amsterdam")


def _client(pages: dict[str, bytes]):
    """An http_client whose GET answers from ``pages`` (by address)."""

    async def get(url):
        response = MagicMock()
        response.content = pages[url]
        response.text = pages[url].decode("utf-8")
        response.json = lambda: json.loads(pages[url])
        response.raise_for_status = MagicMock()
        return response

    client = AsyncMock()
    client.get = AsyncMock(side_effect=get)

    @asynccontextmanager
    async def http_client(*args, **kwargs):
        yield client

    return client, http_client


async def _fetch(reader_cls, pages: dict[str, bytes], module: str = "magazines"):
    client, http_client = _client(pages)
    reader = reader_cls(reader_cls.default_url)
    with patch(f"backend.app.feeds.{module}.http_client", http_client):
        items = await reader.fetch()
    return reader, items, client


def _profile(reader_id: str):
    load_source_profiles.cache_clear()
    return load_source_profiles()[reader_id]


class TestEveryNewOutlet:
    def test_every_new_outlet_is_supplementary_with_a_profile(self):
        """Each joins news and never starts it; without a profile it would have no min_words."""
        load_source_profiles.cache_clear()
        profiles = load_source_profiles()
        for reader_cls in NEW_READERS:
            reader = reader_cls(reader_cls.default_url)
            assert reader.source_metadata["supplementary"] is True, reader_cls.reader_id
            # The regional outlets join only news of a main source (owner 2026-12-11)
            regional = reader.source_metadata["media_type"] in {
                "regional_broadcaster",
                "regional_daily",
            }
            assert reader.source_metadata.get("joins_main_only", False) is regional, reader.id
            assert reader.source_metadata["country"] == "NL"
            assert 0 <= reader.source_metadata["spectrum"] <= 10
            assert reader.source_metadata["media_type"]
            profile = profiles[reader_cls.reader_id]
            assert str(profile.feed_url) == reader_cls.default_url
            assert profile.min_words
            assert (profile.parser == "rss_only") == (reader_cls.text_from != "page")

    def test_ids_and_names_are_unique_and_registered(self):
        from backend.app.services.ingest_service import IngestService

        assert len({cls.reader_id for cls in NEW_READERS}) == len(NEW_READERS)
        assert len({cls.metadata["name"] for cls in NEW_READERS}) == len(NEW_READERS)
        with patch("backend.app.services.ingest_service.get_settings") as settings:
            for name in (
                "nos",
                "nunl",
                "ad",
                "rtl",
                "telegraaf",
                "volkskrant",
                "parool",
                "anderekrant",
                "trouw",
                "ninefornews",
                "nieuwrechts",
                "indepen",
            ):
                setattr(settings.return_value, f"rss_{name}_url", f"https://mock-{name}.nl/rss")
            settings.return_value.rss_geenstijl_url = "https://mock-geenstijl.nl/atom"
            settings.return_value.rss_dagelijksestandaard_url = "https://mock-dds.nl/news.xml"
            settings.return_value.rss_eenblikopdenos_url = "https://mock-xcancel.com/rss"
            service = IngestService()
        for reader_cls in NEW_READERS:
            assert reader_cls.reader_id in service.readers


class TestRegional:
    @pytest.mark.asyncio
    async def test_a_regional_broadcaster_gives_the_page_its_text(self):
        from backend.app.feeds.regional import RijnmondRssReader

        reader, items, _ = await _fetch(
            RijnmondRssReader, {RijnmondRssReader.default_url: RIJNMOND_FEED}
        )

        assert reader.id == "rijnmond_rss"
        assert [item.title for item in items] == [
            "Mogelijke sabotage zet de Rotterdamse haven op scherp",
            "Het weer van vandaag: frisser met enkele buien",
        ]
        metadata = items[0].source_metadata
        assert metadata["name"] == "Rijnmond"
        assert metadata["media_type"] == "regional_broadcaster"
        assert "full_text_from_feed" not in metadata  # the ingest fetches the page
        assert items[0].image_url == "https://images.rijnmond.nl/haven.jpg"

    def test_the_weather_and_the_round_ups_of_a_day_are_no_news(self):
        for reader_id, title in (
            ("rijnmond_rss", "Het weer van vandaag: frisser met enkele buien"),
            ("rtvdrenthe_rss", "Dit wordt het weer: hagelbui, herfst en een knipoog van de zon"),
            ("rtvnoord_rss", "112-nieuws donderdag 10 december: Boom waait om"),
            ("at5_rss", "Het AT5 Nieuws van donderdag 10 december"),
            ("rtvutrecht_rss", "Teruglezen: Gelukt! Hercules geland"),
            ("omroepzeeland_rss", "Lees terug: Tholen stemt in met noodopvang"),
            ("omroepflevoland_sitemap", "Het weer van vrijdag"),
        ):
            assert _profile(reader_id).skip_rule(url=None, title=title), (reader_id, title)
        assert not _profile("rijnmond_rss").skip_rule(
            url=None, title="Mogelijke sabotage zet de Rotterdamse haven op scherp"
        )

    @pytest.mark.asyncio
    async def test_dpg_regional_papers_keep_free_regional_articles_only(self):
        """Paid articles give teasers of others; the national sections are the AD's news."""
        from backend.app.feeds.regional import GelderlanderRssReader

        _, items, _ = await _fetch(
            GelderlanderRssReader, {GelderlanderRssReader.default_url: GELDERLANDER_FEED}
        )

        assert [item.url for item in items] == [
            "https://www.gelderlander.nl/brabant/weerloze-man-wordt-op-de-grond-geduwd-in-vught~a3a1/"
        ]
        assert items[0].source_metadata["name"] == "de Gelderlander"
        assert items[0].source_metadata["supplementary"] is True
        assert _profile("gelderlander_rss").fetch_strategy == "playwright"

    def test_dpg_pages_accept_the_privacy_gate_on_their_own_homepage(self):
        from backend.app.ingestion.playwright_fetch import _get_dpg_homepage

        assert _get_dpg_homepage("https://www.pzc.nl/terneuzen/x~a1/") == "https://www.pzc.nl/"
        assert (
            _get_dpg_homepage("https://tweakers.net/nieuws/1/x.html") == "https://www.tweakers.net/"
        )
        assert _get_dpg_homepage("https://www.ad.nl/binnenland/x~a1/") == "https://www.ad.nl/"
        # "ad.nl" is also the end of another site's name
        assert _get_dpg_homepage("https://www.noordhollandsdagblad.nl/regio/x.html") is None


class TestNational:
    @pytest.mark.asyncio
    async def test_the_fd_gives_its_lead_for_the_bullets_of_the_page(self):
        from backend.app.feeds.national import FdRssReader

        _, items, _ = await _fetch(FdRssReader, {FdRssReader.default_url: FD_FEED})

        metadata = items[0].source_metadata
        assert metadata["name"] == "Het Financieele Dagblad"
        assert metadata["lead_from_feed"] == "Een crisisteam kreeg carte blanche."
        assert metadata["text_is_intro"] is True
        assert "full_text_from_feed" not in metadata
        assert _profile("fd_rss").skip_rule(url=items[1].url, title=items[1].title) == "^Live:"

    @pytest.mark.asyncio
    async def test_nl_times_is_english_with_amsterdam_time(self):
        from backend.app.feeds.national import NlTimesRssReader

        _, items, _ = await _fetch(NlTimesRssReader, {NlTimesRssReader.default_url: NLTIMES_FEED})

        item = items[0]
        assert item.published_at == datetime(2026, 12, 11, 11, 10, tzinfo=AMSTERDAM)
        assert item.source_metadata["language"] == "en"
        assert item.source_metadata["supplementary"] is True

    @pytest.mark.asyncio
    async def test_tweakers_leaves_out_games(self):
        from backend.app.feeds.national import TweakersRssReader

        _, items, _ = await _fetch(
            TweakersRssReader, {TweakersRssReader.default_url: TWEAKERS_FEED}
        )

        assert [item.title for item in items] == [
            "NCSC: kritiek lek in Microsoft .NET Framework wordt actief misbruikt"
        ]

    @pytest.mark.asyncio
    async def test_metro_has_its_text_in_the_feed(self):
        from backend.app.feeds.national import MetroRssReader

        _, items, _ = await _fetch(MetroRssReader, {MetroRssReader.default_url: METRO_FEED})

        assert items[0].source_metadata["full_text_from_feed"] == (
            "Van de 22.000 huishoudens hebben er 16.000 weer stroom.\nANP"
        )
        assert items[0].source_metadata["language"] == "nl"


class TestOpinion:
    @pytest.mark.asyncio
    async def test_sargasso_has_its_text_in_the_feed_and_its_music_column_is_no_news(self):
        from backend.app.feeds.opinion import SargassoRssReader

        _, items, _ = await _fetch(
            SargassoRssReader, {SargassoRssReader.default_url: SARGASSO_FEED}
        )

        assert (
            items[0].source_metadata["full_text_from_feed"]
            == "De rijken hebben klanten nodig.\nDat is economie."
        )
        assert items[0].source_metadata["spectrum"] == 3
        profile = _profile("sargasso_rss")
        assert profile.skip_rule(url=None, title="Closing Time | Working as Intended")
        assert not profile.skip_rule(url=None, title=items[0].title)


class TestSiteReaders:
    @pytest.mark.asyncio
    async def test_a_news_sitemap_gives_address_headline_and_time(self):
        from backend.app.feeds.site_readers import HartVanNederlandSitemapReader

        _, items, _ = await _fetch(
            HartVanNederlandSitemapReader,
            {HartVanNederlandSitemapReader.default_url: HVN_SITEMAP},
            module="site_readers",
        )

        assert [item.title for item in items] == [
            "Dit zijn de 3 meisjes die een moeder in Barendrecht mishandelden",
            "Kortsluiting oorzaak van stroomstoring Raalte: 'Toevalligheid en pech'",
        ]
        item = items[0]
        assert item.url == "https://www.hartvannederland.nl/112/crime/artikelen/moeder-barendrecht"
        assert item.published_at == datetime(2026, 12, 11, 10, 7, 53, tzinfo=timezone.utc)
        assert item.source_metadata["name"] == "Hart van Nederland"
        assert item.source_metadata["supplementary"] is True
        assert "full_text_from_feed" not in item.source_metadata

    @pytest.mark.asyncio
    async def test_a_sitemap_index_is_read_through_its_newest_sitemaps(self):
        """Omroep Flevoland: an index of week sitemaps (without scheme), the newest last."""
        from backend.app.feeds.site_readers import OmroepFlevolandSitemapReader

        _, items, client = await _fetch(
            OmroepFlevolandSitemapReader,
            {
                OmroepFlevolandSitemapReader.default_url: FLEVOLAND_INDEX,
                "https://www.omroepflevoland.nl/sitemap/news/week/2026_49.xml": FLEVOLAND_WEEK_49,
                "https://www.omroepflevoland.nl/sitemap/news/week/2026_50.xml": FLEVOLAND_WEEK_50,
            },
            module="site_readers",
        )

        assert client.get.await_count == 3  # the index and the last two weeks, not the month
        assert [item.title for item in items] == [
            "Duurder Batavialand is gemeenteraad Lelystad extra geld waard",
            "Windstoten zorgen voor stormschade in de polder",
        ]

    def test_a_sitemap_day_without_a_time(self):
        from backend.app.feeds.site_readers import NewsSitemapReader

        now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
        assert NewsSitemapReader._moment("2026-12-11", now=now) == now
        assert NewsSitemapReader._moment("2026-12-10", now=now) == datetime(
            2026, 12, 10, 23, 59, 59, tzinfo=AMSTERDAM
        )
        assert NewsSitemapReader._moment("", now=now) is None
        assert NewsSitemapReader._moment("gisteren", now=now) is None

    @pytest.mark.asyncio
    async def test_joop_comes_from_the_page_data_of_its_brand_page(self):
        from backend.app.feeds.site_readers import JoopReader

        _, items, _ = await _fetch(
            JoopReader, {JoopReader.default_url: JOOP_PAGE}, module="site_readers"
        )

        assert [(item.url, item.title) for item in items] == [
            (
                "https://www.bnnvara.nl/joop/artikelen/domrechts-asielbeleid-kost-miljarden",
                "Domrechts asielbeleid kost de belastingbetaler miljarden euro’s",
            ),
            (
                "https://www.bnnvara.nl/joop/artikelen/suikerbelasting-vanaf-2030",
                "Suikerbelasting vanaf 2030",
            ),
        ]
        assert items[0].published_at == datetime(2026, 12, 11, 10, 16, tzinfo=timezone.utc)
        assert items[0].source_metadata["name"] == "Joop"

    @pytest.mark.asyncio
    async def test_a_page_without_its_data_is_an_error(self):
        from backend.app.feeds.base import FeedReaderError
        from backend.app.feeds.site_readers import ZemblaReader

        with pytest.raises(FeedReaderError):
            await _fetch(
                ZemblaReader, {ZemblaReader.default_url: b"<html></html>"}, module="site_readers"
            )

    @pytest.mark.asyncio
    async def test_de_kanttekening_comes_from_the_wordpress_api_with_its_text(self):
        from backend.app.feeds.site_readers import KanttekeningReader

        _, items, _ = await _fetch(
            KanttekeningReader,
            {KanttekeningReader.default_url: KANTTEKENING_POSTS},
            module="site_readers",
        )

        assert len(items) == 1
        item = items[0]
        assert item.title == "Tofik Dibi pleit voor meer veilige ontmoetingsplekken voor lhbti’ers"
        assert item.published_at == datetime(2026, 12, 11, 10, 0, 33, tzinfo=timezone.utc)
        assert item.summary == "Bij1-Kamerlid Tofik Dibi pleit voor meer plekken…"
        metadata = item.source_metadata
        assert (
            metadata["full_text_from_feed"]
            == "Bij1-Kamerlid Tofik Dibi pleit voor meer plekken.\nDat zegt hij in een motie."
        )
        assert metadata["link_refs"][0]["url"] == "https://www.tweedekamer.nl/motie"
        assert metadata["supplementary"] is True


class TestFurniture:
    def test_teasers_banners_and_calls_to_donate_are_pruned(self):
        from backend.app.ingestion.parser import parse_article_html

        body = " ".join(["De gemeente neemt een besluit over het datacenter in de woonwijk."] * 6)
        html = f"""<html><body><article><h1>Datacenter</h1><p>{body}</p>
        <div class="bg-light"><p>See more DutchNews articles in your Google search results</p></div>
        <div><h6>Thank you for donating to DutchNews.nl.</h6><p>Your donations allow us to report.</p></div>
        <article class="c-teaser c-teaser--sm"><a href="/x"><h2>Loonkloof zit in de schalen</h2></a></article>
        </article><div id="cmplz-cookiebanner-container"><p>De technische opslag of toegang is nodig.</p></div>
        </body></html>"""
        text = parse_article_html(html).text
        assert "datacenter in de woonwijk" in text
        for furniture in (
            "See more DutchNews",
            "Thank you for donating",
            "Loonkloof",
            "technische opslag",
        ):
            assert furniture not in text


class TestFlemishOutlets:
    def test_the_flemish_outlets_stand_in_the_foreign_feeds_switched_off_until_measured(self):
        from backend.app.feeds.foreign import load_foreign_feeds

        feeds = {feed.id: feed for feed in load_foreign_feeds()}
        for feed_id, name in (
            ("vrtnws", "VRT NWS"),
            ("standaard", "De Standaard"),
            ("demorgen", "De Morgen"),
            ("hln", "HLN"),
        ):
            assert feeds[feed_id].name == name
            assert feeds[feed_id].country == "BE"
            assert feeds[feed_id].enabled is False
        assert feeds["demorgen"].skips("https://www.demorgen.be/puzzels-cartoons/x~b1/")
        assert feeds["aljazeera"].enabled is True


RIJNMOND_FEED = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
<channel><title>Rijnmond</title><link>https://www.rijnmond.nl</link>
<item><title>Mogelijke sabotage zet de Rotterdamse haven op scherp</title>
<link>https://www.rijnmond.nl/nieuws/2296115/mogelijke-sabotage</link><guid>2296115</guid>
<pubDate>Thu, 10 Dec 2026 18:13:00 GMT</pubDate><category>breaking</category>
<description>De brand bij een waterstofleiding was mogelijk sabotage.</description>
<enclosure url="https://images.rijnmond.nl/haven.jpg" type="image/jpeg" length="0"/></item>
<item><title>Het weer van vandaag: frisser met enkele buien</title>
<link>https://www.rijnmond.nl/nieuws/2296291/het-weer-van-vandaag</link><guid>2296291</guid>
<pubDate>Fri, 11 Dec 2026 05:10:00 GMT</pubDate><description>Frisser.</description></item>
</channel></rss>"""

GELDERLANDER_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:dpp="https://www.dpgmedia.cloud/paidrss" xmlns:media="http://search.yahoo.com/mrss/" version="2.0">
<channel><title>de Gelderlander:home</title><link>https://www.gelderlander.nl</link>
<item><title>Weerloze man wordt op de grond geduwd in Vught</title>
<link>https://www.gelderlander.nl/brabant/weerloze-man-wordt-op-de-grond-geduwd-in-vught~a3a1/</link>
<description>Een oproep op Facebook.</description><pubDate>Fri, 11 Dec 2026 10:05:00 GMT</pubDate>
<guid>https://www.gelderlander.nl/brabant/weerloze-man-wordt-op-de-grond-geduwd-in-vught~a3a1/</guid><dpp:paid>false</dpp:paid></item>
<item><title>Gerwin redde de dorpssuper</title>
<link>https://www.gelderlander.nl/montferland/gerwin-redde-de-dorpssuper~a3a2/</link>
<description>De rekening van de gemeente.</description><pubDate>Fri, 11 Dec 2026 10:16:00 GMT</pubDate>
<guid>https://www.gelderlander.nl/montferland/gerwin-redde-de-dorpssuper~a3a2/</guid><dpp:paid>true</dpp:paid></item>
<item><title>Arrestaties na aanslag op president Colombia</title>
<link>https://www.gelderlander.nl/buitenland/arrestaties-na-aanslag~ade0700d/</link>
<description>Vier mensen aangehouden.</description><pubDate>Fri, 11 Dec 2026 10:39:15 GMT</pubDate>
<guid>https://www.gelderlander.nl/buitenland/arrestaties-na-aanslag~ade0700d/</guid><dpp:paid>false</dpp:paid></item>
</channel></rss>"""

FD_FEED = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>FD</title><link>https://fd.nl</link>
<item><title>Hoe honderden miljoenen aan COA-opvanggeld werden verbrast</title>
<link>https://fd.nl/politiek/1621690/coa-opvanggeld</link><guid>1621690</guid>
<pubDate>Fri, 11 Dec 2026 09:00:00 +0100</pubDate><description>Een crisisteam kreeg carte blanche.</description></item>
<item><title>Live: AEX lager door Shell en financiële waarden</title>
<link>https://fd.nl/financiele-markten/1622212/live-beleggers</link><guid>1622212</guid>
<pubDate>Fri, 11 Dec 2026 06:58:00 +0100</pubDate><description>De beurs.</description></item>
</channel></rss>""".encode()

NLTIMES_FEED = b"""<?xml version="1.0" encoding="utf-8"?>
<rss xmlns:dc="http://purl.org/dc/elements/1.1/" version="2.0" xml:base="https://nltimes.nl/"><channel>
<title>News feed</title><link>https://nltimes.nl/</link>
<item><title>Geminid meteor shower peaking on Monday morning</title>
<link>https://nltimes.nl/2026/12/11/geminid-meteor-shower</link>
<description>&lt;p&gt;The Geminid meteor shower will peak.&lt;/p&gt;</description>
<pubDate>11 December 2026 - 11:10</pubDate><dc:creator>93804</dc:creator><guid isPermaLink="false">93804</guid></item>
</channel></rss>"""

TWEAKERS_FEED = b"""<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>Tweakers</title><link>https://tweakers.net</link>
<item><title>NCSC: kritiek lek in Microsoft .NET Framework wordt actief misbruikt</title>
<link>https://tweakers.net/nieuws/255516/ncsc-kritiek-lek.html</link><guid>255516</guid>
<category>Nieuws / Computers / Beveiliging en antivirus</category>
<pubDate>Fri, 11 Dec 2026 10:38:00 +0100</pubDate><description>Hackers misbruiken een lek.</description></item>
<item><title>BioShock-bedenker Ken Levine brengt Judas in 2027 uit</title>
<link>https://tweakers.net/nieuws/255512/judas.html</link><guid>255512</guid>
<category>Nieuws / Gaming / Games</category>
<pubDate>Fri, 11 Dec 2026 10:00:00 +0100</pubDate><description>Een game.</description></item>
</channel></rss>"""

METRO_FEED = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel><title>Metro</title><link>https://www.metronieuws.nl</link>
<item><title>In Raalte hebben 16.000 van de 22.000 huishoudens weer stroom</title>
<link>https://www.metronieuws.nl/in-het-nieuws/binnenland/2026/12/stroomstoring-raalte/</link>
<guid isPermaLink="false">https://www.metronieuws.nl/?p=1</guid>
<pubDate>Fri, 11 Dec 2026 09:27:00 +0000</pubDate>
<description><![CDATA[Van de 22.000 huishoudens hebben er 16.000 weer stroom.]]></description>
<content:encoded><![CDATA[<p>Van de 22.000 huishoudens hebben er 16.000 weer stroom.</p><p>ANP</p>]]></content:encoded></item>
</channel></rss>"""

SARGASSO_FEED = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel><title>Sargasso</title><link>https://sargasso.nl</link>
<item><title>De rijken hebben klanten nodig</title><link>https://sargasso.nl/de-rijken-hebben-klanten-nodig/</link>
<guid isPermaLink="false">https://sargasso.nl/?p=1</guid><pubDate>Wed, 09 Dec 2026 08:54:00 +0000</pubDate>
<description><![CDATA[De rijken hebben klanten nodig.]]></description>
<content:encoded><![CDATA[<p>De rijken hebben klanten nodig.</p><p>Dat is economie.</p>]]></content:encoded></item>
</channel></rss>"""

HVN_SITEMAP = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">
<url><loc>https://www.hartvannederland.nl/tech/storing/artikelen/kortsluiting-raalte</loc><lastmod>2026-12-11</lastmod>
<news:news><news:publication><news:name>Hart van Nederland</news:name><news:language>nl</news:language></news:publication>
<news:publication_date>2026-12-11T10:05:00+01:00</news:publication_date>
<news:title>Kortsluiting oorzaak van stroomstoring Raalte: &apos;Toevalligheid en pech&apos;</news:title></news:news></url>
<url><loc>https://www.hartvannederland.nl/112/crime/artikelen/moeder-barendrecht</loc><lastmod>2026-12-11</lastmod>
<news:news><news:publication><news:name>Hart van Nederland</news:name><news:language>nl</news:language></news:publication>
<news:publication_date>2026-12-11T11:07:53+01:00</news:publication_date>
<news:title>Dit zijn de 3 meisjes die een moeder in Barendrecht mishandelden</news:title></news:news></url>
<url><loc>https://www.hartvannederland.nl/over-ons</loc><lastmod>2026-12-01</lastmod></url>
</urlset>"""

FLEVOLAND_INDEX = b"""<?xml version="1.0" encoding="UTF_8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<sitemap><loc>www.omroepflevoland.nl/sitemap/news/month/2026_12.xml</loc></sitemap>
<sitemap><loc>www.omroepflevoland.nl/sitemap/news/week/2026_49.xml</loc></sitemap>
<sitemap><loc>www.omroepflevoland.nl/sitemap/news/week/2026_50.xml</loc></sitemap>
</sitemapindex>"""

FLEVOLAND_WEEK_49 = b"""<?xml version="1.0" encoding="UTF_8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">
<url><loc>https://www.omroepflevoland.nl/nieuws/534000/windstoten</loc>
<news:news><news:publication_date>2026-12-06T20:00:00.000Z</news:publication_date>
<news:title>Windstoten zorgen voor stormschade in de polder</news:title></news:news></url>
</urlset>"""

FLEVOLAND_WEEK_50 = b"""<?xml version="1.0" encoding="UTF_8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">
<url><loc>https://www.omroepflevoland.nl/nieuws/534835/duurder-batavialand</loc>
<lastmod>2026-12-11T09:00:00.000Z</lastmod>
<news:news><news:publication_date>2026-12-11T08:30:00.000Z</news:publication_date>
<news:title>Duurder Batavialand is gemeenteraad Lelystad extra geld waard</news:title></news:news></url>
</urlset>"""

JOOP_DATA = {
    "props": {
        "pageProps": {
            "apolloState": {
                "Article:1": {
                    "__typename": "Article",
                    "id": "1",
                    "type": "article",
                    "title": "Domrechts asielbeleid kost de belastingbetaler miljarden euro’s",
                    "slug": "domrechts-asielbeleid-kost-miljarden",
                    "publishDate": "2026-12-11T10:16:00.000Z",
                    "brand": {"__typename": "Brand", "name": "Joop", "slug": "joop"},
                },
                "Article:2": {
                    "__typename": "Article",
                    "id": "2",
                    "type": "article",
                    "title": "Suikerbelasting vanaf 2030",
                    "slug": "suikerbelasting-vanaf-2030",
                    "publishDate": "2026-12-11T07:33:00.000Z",
                    "brand": {"__typename": "Brand", "name": "Joop", "slug": "joop"},
                },
                "Article:3": {
                    "__typename": "Article",
                    "id": "3",
                    "type": "video",
                    "title": "Een video",
                    "slug": "een-video",
                    "publishDate": "2026-12-11T09:00:00.000Z",
                    "brand": {"__typename": "Brand", "name": "Joop", "slug": "joop"},
                },
                "Article:4": {
                    "__typename": "Article",
                    "id": "4",
                    "type": "article",
                    "title": "Zembla onthult",
                    "slug": "zembla-onthult",
                    "publishDate": "2026-12-11T08:00:00.000Z",
                    "brand": {"__typename": "Brand", "name": "Zembla", "slug": "zembla"},
                },
            }
        }
    }
}
JOOP_PAGE = (
    '<html><head><script id="__NEXT_DATA__" type="application/json">'
    + json.dumps(JOOP_DATA)
    + "</script></head><body></body></html>"
).encode()

KANTTEKENING_POSTS = json.dumps(
    [
        {
            "id": 1,
            "date_gmt": "2026-12-11T10:00:33",
            "link": "https://dekanttekening.nl/nieuws/tofik-dibi-pleit-voor-meer-veilige-ontmoetingsplekken/",
            "title": {
                "rendered": "Tofik Dibi pleit voor meer veilige ontmoetingsplekken voor lhbti&#8217;ers"
            },
            "excerpt": {
                "rendered": "<p>Bij1-Kamerlid Tofik Dibi pleit voor meer plekken [&hellip;]</p>"
            },
            "content": {
                "rendered": "<p>Bij1-Kamerlid Tofik Dibi pleit voor meer plekken.</p>"
                '<p>Dat zegt hij <a href="https://www.tweedekamer.nl/motie">in een motie</a>.</p>'
            },
        },
        {
            "id": 2,
            "date_gmt": None,
            "link": "https://dekanttekening.nl/x/",
            "title": {"rendered": "Zonder datum"},
        },
    ]
).encode()
