"""
NRC feed reader (2026-12-08).

Owner 2026-12-08: "NRC kan hoofdbron worden ja omdat ze zo populair zijn". NRC is a newspaper, not
a supplementary source: its articles start news items like those of the other main sources. Its
feed (/rss/, ~165 items, some back to 2025: the ingest takes the last 24 hours) gives a teaser of
20-50 words; a plain fetch of the page gives the article (480-1,500 words, measured 2026-12-08), so
the page is fetched (source_profiles.yaml: nrc_rss). The block under every article that asks to
choose NRC as preferred source in Google is pruned by the parser (``dmt-preferred-source``).

NRC's robots.txt shuts out AI agents by name (Claude-Code, ClaudeBot, anthropic-ai, ...), as those
of de Volkskrant, AD, Trouw, Het Parool, NU.nl and RTL do; the app reads it with its own fetcher,
like the other newspapers.
"""

from typing import Any

from .magazines import MagazineFeedReader

# Sections that are no news of NRC's own: puzzles, and The Economist's articles in translation
# (their claims would stand as NRC's in the analysis)
SKIPPED_SECTIONS = frozenset({"De puzzels van vandaag", "Uit The Economist"})


class NrcRssReader(MagazineFeedReader):
    """NRC: a main source; the feed has a teaser, the page the article."""

    reader_id = "nrc_rss"
    default_url = "https://www.nrc.nl/rss/"
    metadata = {
        "name": "NRC",
        "full_name": "NRC",
        "spectrum": 3.5,  # left-liberal quality daily; own estimate
        "media_type": "quality_daily",
    }
    text_from = "page"
    supplementary = False

    def skip_entry(self, entry: Any) -> bool:
        sections = {getattr(tag, "term", "") for tag in getattr(entry, "tags", None) or []}
        return bool(sections & SKIPPED_SECTIONS)
