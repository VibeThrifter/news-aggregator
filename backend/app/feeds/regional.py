"""
Regional news (2026-12-11): the regional public broadcasters and DPG's regional newspapers.

Owner 2026-12-11: "bouw alles er maar in". Like the magazines they are supplementary sources: an
article joins a news item that is there and never starts one (``supplementary``). Most regional
news is local (a fire, a council vote) and would otherwise start items of its own, each costing an
analysis; what matters here is the regional outlet's view of news that is national too. Owner
2026-12-11 ("misschien wel als ze te maken hebben met de hoofdbronnen"): a regional article joins
only an item that holds an article of a main source (``joins_main_only``).

Regional broadcasters (measured 2026-12-11; ``RegionalBroadcasterRssReader``):
- twelve of them share one platform with a feed at /rss/index.xml (50 items, two to five days);
  NH Nieuws and AT5 have one at rss.<site>/rss (25 items), Omroep Brabant at /rss (25 items, its
  description holds the text but the page has it with its links);
- the feed gives a lead of 10-60 words, a plain fetch of the page the article (130-1,000 words,
  ``isAccessibleForFree: true``, no paywall); the text is checked against the page on two
  articles of each;
- robots.txt allows every fetcher and shuts out AI agents by name (Claude, GPTBot, CCBot, ...),
  as those of the national newspapers do; NH Nieuws and AT5 say ``Content-Signal: ai-train=no,
  search=yes, ai-input=yes``;
- not news for us (source_profiles.yaml): the weather, the bulletin of the day, the daily 112
  round-ups and "lees terug" blogs that sum up a day of local news;
- Omroep Flevoland has no feed; its weekly news sitemap is read (``site_readers.py``).

DPG's regional newspapers (de Gelderlander, Brabants Dagblad, Tubantia, PZC;
``DpgRegionalRssReader``): the /home/rss.xml feed (30 items, three to four hours: about 200 a
day) mixes regional news with the national sections they share with the AD (buitenland,
binnenland, politiek, show, voetbal, ...; often the AD's own text). Those sections are left out
here, the AD brings them, and so are paid articles (``dpp:paid``): their page gives teasers of
other articles instead of the text. The pages sit behind DPG's privacy gate, so they are fetched
with the browser like the AD's (source_profiles.yaml). robots.txt shuts out AI agents by name,
like the AD's.
"""

from typing import Any, ClassVar
from urllib.parse import urlsplit

from .magazines import MagazineFeedReader

# Spectrum: 0 = far left, 10 = far right; own estimates (2026-12-11), as in media-landscape.ts


class RegionalBroadcasterRssReader(MagazineFeedReader):
    """A regional public broadcaster: the feed has a lead, the page the article."""

    text_from = "page"
    joins_main_only = True


class OmroepBrabantRssReader(RegionalBroadcasterRssReader):
    """Omroep Brabant (Noord-Brabant)."""

    reader_id = "omroepbrabant_rss"
    default_url = "https://www.omroepbrabant.nl/rss"
    metadata = {
        "name": "Omroep Brabant",
        "full_name": "Omroep Brabant",
        "spectrum": 5,  # regional public broadcaster, no party line
        "media_type": "regional_broadcaster",
    }


class RtvNoordRssReader(RegionalBroadcasterRssReader):
    """RTV Noord (Groningen)."""

    reader_id = "rtvnoord_rss"
    default_url = "https://www.rtvnoord.nl/rss/index.xml"
    metadata = {
        "name": "RTV Noord",
        "full_name": "RTV Noord",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


class NhNieuwsRssReader(RegionalBroadcasterRssReader):
    """NH Nieuws (Noord-Holland)."""

    reader_id = "nhnieuws_rss"
    default_url = "https://rss.nhnieuws.nl/rss"
    metadata = {
        "name": "NH Nieuws",
        "full_name": "NH Nieuws",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


class RijnmondRssReader(RegionalBroadcasterRssReader):
    """Rijnmond (Rotterdam and surroundings)."""

    reader_id = "rijnmond_rss"
    default_url = "https://www.rijnmond.nl/rss/index.xml"
    metadata = {
        "name": "Rijnmond",
        "full_name": "RTV Rijnmond",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


class OmroepWestRssReader(RegionalBroadcasterRssReader):
    """Omroep West (Den Haag, Leiden and surroundings)."""

    reader_id = "omroepwest_rss"
    default_url = "https://www.omroepwest.nl/rss/index.xml"
    metadata = {
        "name": "Omroep West",
        "full_name": "Omroep West",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


class L1RssReader(RegionalBroadcasterRssReader):
    """L1 (Limburg); about ten items a day."""

    reader_id = "l1_rss"
    default_url = "https://www.l1nieuws.nl/rss/index.xml"
    metadata = {
        "name": "L1",
        "full_name": "L1 Nieuws",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


class At5RssReader(RegionalBroadcasterRssReader):
    """AT5 (Amsterdam)."""

    reader_id = "at5_rss"
    default_url = "https://rss.at5.nl/rss"
    metadata = {
        "name": "AT5",
        "full_name": "AT5",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


class OmroepGelderlandRssReader(RegionalBroadcasterRssReader):
    """Omroep Gelderland (gld.nl)."""

    reader_id = "omroepgelderland_rss"
    default_url = "https://www.gld.nl/rss/index.xml"
    metadata = {
        "name": "Omroep Gelderland",
        "full_name": "Omroep Gelderland",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


class RtvOostRssReader(RegionalBroadcasterRssReader):
    """RTV Oost (Overijssel), now at oost.nl."""

    reader_id = "rtvoost_rss"
    default_url = "https://www.oost.nl/rss/index.xml"
    metadata = {
        "name": "RTV Oost",
        "full_name": "RTV Oost",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


class RtvDrentheRssReader(RegionalBroadcasterRssReader):
    """RTV Drenthe."""

    reader_id = "rtvdrenthe_rss"
    default_url = "https://www.rtvdrenthe.nl/rss/index.xml"
    metadata = {
        "name": "RTV Drenthe",
        "full_name": "RTV Drenthe",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


class OmropFryslanRssReader(RegionalBroadcasterRssReader):
    """Omrop Fryslân: the feed has the Dutch articles (/nl/nieuws/)."""

    reader_id = "omropfryslan_rss"
    default_url = "https://www.omropfryslan.nl/rss/index.xml"
    metadata = {
        "name": "Omrop Fryslân",
        "full_name": "Omrop Fryslân",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


class OmroepZeelandRssReader(RegionalBroadcasterRssReader):
    """Omroep Zeeland."""

    reader_id = "omroepzeeland_rss"
    default_url = "https://www.omroepzeeland.nl/rss/index.xml"
    metadata = {
        "name": "Omroep Zeeland",
        "full_name": "Omroep Zeeland",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


class RtvUtrechtRssReader(RegionalBroadcasterRssReader):
    """RTV Utrecht."""

    reader_id = "rtvutrecht_rss"
    default_url = "https://www.rtvutrecht.nl/rss/index.xml"
    metadata = {
        "name": "RTV Utrecht",
        "full_name": "RTV Utrecht",
        "spectrum": 5,
        "media_type": "regional_broadcaster",
    }


# The sections of DPG's regional newspapers that hold national news, often the AD's own text: the
# AD brings it already (the first part of the article's path)
DPG_NATIONAL_SECTIONS = frozenset(
    {"buitenland", "binnenland", "politiek", "show", "voetbal", "sport", "economie", "tech"}
    | {"wonen", "koken-en-eten", "gezond", "cultuur", "wetenschap", "auto", "reizen", "geld"}
    | {"puzzels", "video", "podcasts"}
)


class DpgRegionalRssReader(MagazineFeedReader):
    """A regional newspaper of DPG Media: its free regional articles, the page gives the text."""

    text_from = "page"
    joins_main_only = True
    national_sections: ClassVar[frozenset[str]] = DPG_NATIONAL_SECTIONS

    def skip_entry(self, entry: Any) -> bool:
        # A paid article's page gives teasers of other articles (dpp:paid, as in feeds/ad.py)
        if str(entry.get("dpp_paid", "")).strip().lower() == "true":
            return True
        path = urlsplit(str(entry.get("link", ""))).path.strip("/")
        return path.split("/", 1)[0] in self.national_sections


class GelderlanderRssReader(DpgRegionalRssReader):
    """de Gelderlander (Gelderland, Nijmegen, Arnhem)."""

    reader_id = "gelderlander_rss"
    default_url = "https://www.gelderlander.nl/home/rss.xml"
    metadata = {
        "name": "de Gelderlander",
        "full_name": "de Gelderlander",
        "spectrum": 5.5,  # regional commercial daily, like the AD
        "media_type": "regional_daily",
    }


class BrabantsDagbladRssReader(DpgRegionalRssReader):
    """Brabants Dagblad (Den Bosch, Tilburg)."""

    reader_id = "brabantsdagblad_rss"
    default_url = "https://www.bd.nl/home/rss.xml"
    metadata = {
        "name": "Brabants Dagblad",
        "full_name": "Brabants Dagblad",
        "spectrum": 5.5,
        "media_type": "regional_daily",
    }


class TubantiaRssReader(DpgRegionalRssReader):
    """Tubantia (Twente)."""

    reader_id = "tubantia_rss"
    default_url = "https://www.tubantia.nl/home/rss.xml"
    metadata = {
        "name": "Tubantia",
        "full_name": "Tubantia",
        "spectrum": 5.5,
        "media_type": "regional_daily",
    }


class PzcRssReader(DpgRegionalRssReader):
    """PZC (Zeeland)."""

    reader_id = "pzc_rss"
    default_url = "https://www.pzc.nl/home/rss.xml"
    metadata = {
        "name": "PZC",
        "full_name": "Provinciale Zeeuwse Courant",
        "spectrum": 5.5,
        "media_type": "regional_daily",
    }


REGIONAL_READERS: tuple[type[MagazineFeedReader], ...] = (
    OmroepBrabantRssReader,
    RtvNoordRssReader,
    NhNieuwsRssReader,
    RijnmondRssReader,
    OmroepWestRssReader,
    L1RssReader,
    At5RssReader,
    OmroepGelderlandRssReader,
    RtvOostRssReader,
    RtvDrentheRssReader,
    OmropFryslanRssReader,
    OmroepZeelandRssReader,
    RtvUtrechtRssReader,
    GelderlanderRssReader,
    BrabantsDagbladRssReader,
    TubantiaRssReader,
    PzcRssReader,
)
