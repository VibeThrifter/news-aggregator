"""
Nederlands Dagblad feed reader (2026-12-08): a main source since 2026-12-11.

Owner 2026-12-08: "kunnen al deze bronnen als bron worden toegevoegd", after being told that the
ND's robots.txt allows every fetcher (``User-agent: *``) but says ``Content-Signal: ai-input=no``
(its text is not to be input for AI) and shuts out AI agents by name. The app reads it with its
own fetcher, like the other newspapers; the owner chose to add it with that signal.

The ND is the Christian quality daily (protestant, centre). Measured 2026-12-08:
- the feed (/rss, 50 items, about six hours) gives a lead of 30-60 words per item;
- two thirds of the items are ANP copy under /varia/ (free, but other outlets carry the same text):
  left out in source_profiles.yaml (``skip_urls``);
- its own articles are for subscribers (``isAccessibleForFree: False`` on all 7 checked): the page
  shows the first paragraphs (60-140 words) without the lead, so the feed's lead goes before them
  (``paywalled``) and the analysis reads the text as clipped;
- some of its own articles are Volkskrant articles (author "… / VK"); Copy Detection groups them
  with the Volkskrant's.
Until 2026-12-11 it joined news that was there, like the magazines; then the owner made it a main
source ("Hoofdbron" in Beheer, and "ja doe maar" to its articles starting news items, like NRC's).
"""

from .magazines import MagazineFeedReader


class NederlandsDagbladRssReader(MagazineFeedReader):
    """Nederlands Dagblad: lead from the feed, the free start of the article from the page."""

    reader_id = "nd_rss"
    default_url = "https://www.nd.nl/rss"
    metadata = {
        "name": "Nederlands Dagblad",
        "full_name": "Nederlands Dagblad",
        "spectrum": 5.5,  # Christian, centre; own estimate
        "media_type": "christian_daily",
    }
    text_from = "page"
    paywalled = True
    supplementary = False  # a main source: its article may start a news item (2026-12-11)
