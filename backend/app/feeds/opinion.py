"""
Opinion and investigative sites added on 2026-12-11 (owner: "bouw alles er maar in").

Supplementary sources: their article joins a news item that is there and never starts one.
Measured 2026-12-11 (items per day from the feed; text checked against the page):
- ThePostOnline: WordPress feed with the full text, about ten a day (short news pieces and
  opinion). robots.txt names no AI agent.
- Sargasso: WordPress feed with the full text, two or three a day; "Closing Time" is a music
  column (left out in source_profiles.yaml). robots.txt names no AI agent.
- Frontnieuws: WordPress feed with the full text, about ten a day, most of them translations of
  foreign alternative sites. robots.txt names no AI agent.
- Investico: a platform for investigative journalism, a few pieces a month, published with a
  partner (De Groene, Trouw, Argos: Copy Detection groups the same text); the feed has a teaser,
  the page the whole piece with its sources (3,000-5,500 words). robots.txt names no AI agent.
- Argos (VPRO/HUMAN): investigative radio, a few pieces a month; the feed has a teaser, the page
  the article (800 words). robots.txt shuts out AI agents by name.
Joop, Zembla and De Kanttekening have no usable feed: ``site_readers.py``.
"""

from .magazines import MagazineFeedReader

# Spectrum: 0 = far left, 10 = far right; own estimates (2026-12-11), as in media-landscape.ts


class ThePostOnlineRssReader(MagazineFeedReader):
    """ThePostOnline: news and opinion; the feed has the full text."""

    reader_id = "tpo_rss"
    default_url = "https://tpo.nl/feed/"
    metadata = {
        "name": "ThePostOnline",
        "full_name": "ThePostOnline",
        "spectrum": 7,  # right-liberal opinion site
        "media_type": "opinion_blog",
    }


class SargassoRssReader(MagazineFeedReader):
    """Sargasso: a weblog of opinion and analysis; the feed has the full text."""

    reader_id = "sargasso_rss"
    default_url = "https://sargasso.nl/feed/"
    metadata = {
        "name": "Sargasso",
        "full_name": "Sargasso",
        "spectrum": 3,  # left-progressive weblog
        "media_type": "opinion_blog",
    }


class FrontnieuwsRssReader(MagazineFeedReader):
    """Frontnieuws: alternative site, mostly translations; the feed has the full text."""

    reader_id = "frontnieuws_rss"
    default_url = "https://www.frontnieuws.com/feed/"
    metadata = {
        "name": "Frontnieuws",
        "full_name": "Frontnieuws",
        "spectrum": 9,  # alternative, anti-establishment right
        "media_type": "alternative_online",
    }


class InvesticoRssReader(MagazineFeedReader):
    """Investico: investigative platform; the page gives the piece."""

    reader_id = "investico_rss"
    default_url = "https://www.platform-investico.nl/feed/"
    metadata = {
        "name": "Investico",
        "full_name": "Investico, platform voor onderzoeksjournalistiek",
        "spectrum": 3.5,  # no party line; investigates government and social policy
        "media_type": "investigative",
    }
    text_from = "page"


class ArgosRssReader(MagazineFeedReader):
    """Argos (VPRO/HUMAN): investigative radio; the page gives the article."""

    reader_id = "argos_rss"
    default_url = "https://argos.vpro.nl/rss.xml"
    metadata = {
        "name": "Argos",
        "full_name": "Argos (VPRO/HUMAN)",
        "spectrum": 3.5,  # public investigative programme
        "media_type": "investigative",
    }
    text_from = "page"


OPINION_READERS: tuple[type[MagazineFeedReader], ...] = (
    ThePostOnlineRssReader,
    SargassoRssReader,
    FrontnieuwsRssReader,
    InvesticoRssReader,
    ArgosRssReader,
)
