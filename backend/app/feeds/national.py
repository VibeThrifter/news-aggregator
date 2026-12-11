"""
National outlets added on 2026-12-11 (owner: "bouw alles er maar in"): supplementary sources.

Like the magazines their article joins a news item that is there and never starts one. Measured
2026-12-11 (items per day from the feed; text checked against the page on two articles each):
- EenVandaag (AVROTROS): /feed.rss, about five articles a day; the page has the text (80-1,100
  words: a short one is the introduction of a television item, dropped by ``min_words``).
  robots.txt names no AI agent.
- Het Financieele Dagblad: /?rss, about 25 a day, a lead of 20-30 words. Its articles are for
  subscribers: the page gives the bullets "In het kort" (50-130 words), so the feed's lead goes
  before them (``paywalled``, as for the Nederlands Dagblad) and the analysis reads the text as
  clipped. Live blogs of the stock exchange are left out. robots.txt shuts out AI agents by name.
- Metro: WordPress feed with the full text, about 12 a day (some short ANP copy, which Copy
  Detection groups with the other outlets' copy). robots.txt names no AI agent.
- NL Times and DutchNews: Dutch news in English (often a summary of what a Dutch outlet reported,
  with its name), about 30 and 10 a day; the page has the text. Their texts are English
  (``language``). NL Times gives its date as "11 December 2026 - 11:10", Amsterdam time.
  robots.txt names AI agents (NL Times) or only GPTBot (DutchNews).
- Tweakers (DPG Media): /feeds/nieuws.xml, about 25 a day, half of them games (left out); the page
  sits behind DPG's privacy gate, so it is fetched with the browser. robots.txt names no AI agent.
- Binnenlands Bestuur: /feeds/articles.rss, about 13 a day; the page has the text. robots.txt
  names no AI agent.
- Katholiek Nieuwsblad: WordPress feed with a one-line excerpt, a few a day; the page has the text.
  robots.txt names no AI agent.
"""

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from dateutil import parser

from .magazines import MagazineFeedReader

AMSTERDAM = ZoneInfo("Europe/Amsterdam")

# Spectrum: 0 = far left, 10 = far right; own estimates (2026-12-11), as in media-landscape.ts


class EenVandaagRssReader(MagazineFeedReader):
    """EenVandaag: current affairs of AVROTROS; the page gives the text."""

    reader_id = "eenvandaag_rss"
    default_url = "https://eenvandaag.avrotros.nl/feed.rss"
    metadata = {
        "name": "EenVandaag",
        "full_name": "EenVandaag (AVROTROS)",
        "spectrum": 5,  # public current affairs, centre
        "media_type": "public_broadcaster",
    }
    text_from = "page"


class FdRssReader(MagazineFeedReader):
    """Het Financieele Dagblad: lead from the feed, the bullets "In het kort" from the page."""

    reader_id = "fd_rss"
    default_url = "https://fd.nl/?rss"
    metadata = {
        "name": "Het Financieele Dagblad",
        "full_name": "Het Financieele Dagblad",
        "spectrum": 6.5,  # financial daily, economically liberal
        "media_type": "financial_daily",
    }
    text_from = "page"
    paywalled = True


class MetroRssReader(MagazineFeedReader):
    """Metro: the feed has the full text."""

    reader_id = "metro_rss"
    default_url = "https://www.metronieuws.nl/feed/"
    metadata = {
        "name": "Metro",
        "full_name": "Metro Nieuws",
        "spectrum": 5,  # free daily site, no party line
        "media_type": "online_news",
    }


class NlTimesRssReader(MagazineFeedReader):
    """NL Times: Dutch news in English; the page gives the text."""

    reader_id = "nltimes_rss"
    default_url = "https://nltimes.nl/rssfeed2"
    metadata = {
        "name": "NL Times",
        "full_name": "NL Times",
        "spectrum": 5,
        "media_type": "english_online",
    }
    text_from = "page"
    language = "en"

    def _parse_date(self, entry: Any) -> datetime:
        # "11 December 2026 - 11:10": Amsterdam time without a zone
        date_str = str(getattr(entry, "published", "") or "").replace(" - ", " ")
        try:
            moment = parser.parse(date_str)
        except (ValueError, TypeError, OverflowError):
            return super()._parse_date(entry)
        return moment if moment.tzinfo else moment.replace(tzinfo=AMSTERDAM)


class DutchNewsRssReader(MagazineFeedReader):
    """DutchNews: Dutch news in English; the page gives the text."""

    reader_id = "dutchnews_rss"
    default_url = "https://www.dutchnews.nl/feed/"
    metadata = {
        "name": "DutchNews",
        "full_name": "DutchNews.nl",
        "spectrum": 4.5,
        "media_type": "english_online",
    }
    text_from = "page"
    language = "en"


class TweakersRssReader(MagazineFeedReader):
    """Tweakers: technology news; games are left out."""

    reader_id = "tweakers_rss"
    default_url = "https://tweakers.net/feeds/nieuws.xml"
    metadata = {
        "name": "Tweakers",
        "full_name": "Tweakers",
        "spectrum": 5,
        "media_type": "tech_online",
    }
    text_from = "page"

    def skip_entry(self, entry: Any) -> bool:
        # The category is "Nieuws / Gaming / Games": release dates and trailers
        terms = [getattr(tag, "term", "") or "" for tag in getattr(entry, "tags", None) or []]
        return any(term.startswith("Nieuws / Gaming") for term in terms)


class BinnenlandsBestuurRssReader(MagazineFeedReader):
    """Binnenlands Bestuur: news on government and civil service; the page gives the text."""

    reader_id = "binnenlandsbestuur_rss"
    default_url = "https://www.binnenlandsbestuur.nl/feeds/articles.rss"
    metadata = {
        "name": "Binnenlands Bestuur",
        "full_name": "Binnenlands Bestuur",
        "spectrum": 5,  # trade journal of the public sector
        "media_type": "trade_journal",
    }
    text_from = "page"


class KatholiekNieuwsbladRssReader(MagazineFeedReader):
    """Katholiek Nieuwsblad: the feed has an excerpt, the page the article."""

    reader_id = "katholieknieuwsblad_rss"
    default_url = "https://www.kn.nl/feed/"
    metadata = {
        "name": "Katholiek Nieuwsblad",
        "full_name": "Katholiek Nieuwsblad",
        "spectrum": 6.5,  # Catholic, conservative on church and ethics
        "media_type": "christian_weekly",
    }
    text_from = "page"


NATIONAL_READERS: tuple[type[MagazineFeedReader], ...] = (
    EenVandaagRssReader,
    FdRssReader,
    MetroRssReader,
    NlTimesRssReader,
    DutchNewsRssReader,
    TweakersRssReader,
    BinnenlandsBestuurRssReader,
    KatholiekNieuwsbladRssReader,
)
