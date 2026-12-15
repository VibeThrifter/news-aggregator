"""HTML parsing helpers using Trafilatura for article normalization."""

from __future__ import annotations

import html as html_lib
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from textwrap import shorten
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import trafilatura

from backend.app.core.logging import get_logger

logger = get_logger(__name__)


class ArticleParseError(Exception):
    """Raised when article parsing fails."""


@dataclass
class ArticleParseResult:
    """Normalized article content returned by the parser."""

    text: str
    summary: str
    # Pages of other sites the article text links to (not the menu or footer): the documents,
    # reports and statements it rests on. Outlets that link to the same page share that source.
    links: list[str] = field(default_factory=list)
    # Every link in the text with the words it stands on, also those to the outlet's own earlier
    # articles (``own``): GeenStijl's claim of 9 December rested on its own piece, which rested
    # on NRC, and the analysis called it unsourced (see ``link_refs``)
    link_refs: list[dict] = field(default_factory=list)
    # The section the page gives itself (JSON-LD ``articleSection``, else ``article:section``):
    # NRC's opinion pieces stand under /nieuws/ like its news, only the page says "opinie"
    section: Optional[str] = None
    # The writers the page names (Story 14.60, ``bylines.extract_authors``); None when no page
    # was read, so the repository takes the feed's author
    authors: Optional[list[dict]] = None


def _fallback_summary(text: str, max_chars: int = 320) -> str:
    clean = " ".join(text.split())
    if not clean:
        return ""
    return shorten(clean, width=max_chars, placeholder="…")


# Text that is page code rather than an article (a paywall widget as JSON, De Telegraaf): quotes,
# braces and backslashes make up a large share of it, which they never do in sentences.
_CODE_CHARS = frozenset('{}[]"\\')
_CODE_SHARE = 0.08


def looks_like_code(text: str) -> bool:
    """True when extracted text is mostly code, such as the JSON of a paywall."""
    sample = text[:2000]
    if not sample:
        return False
    return sum(1 for char in sample if char in _CODE_CHARS) / len(sample) > _CODE_SHARE


# Blocks inside an article that are no article text, and that the extraction returned instead of
# the article: NU.nl's "Stel een vraag" (log in to ask a question). With that block on the page
# the stored text of 38 of 228 NU.nl articles in a week was the block (2026-11-19).
# NRC ends every article with a hidden block asking to choose it as preferred source in Google;
# in every NRC text, it would make two NRC articles in one news item look like the same text.
# The Nederlands Dagblad ends an article with comments a call to subscribe ("Word abonnee om alle
# reacties te lezen"); the Vredessite starts its lead with the day (<span class='datum'>).
# The outlets of 2026-12-11: the cookie banner of the Complianz plugin (Katholiek Nieuwsblad),
# teasers of other articles under the text (Binnenlands Bestuur's c-teaser, Omroep Flevoland's
# cards), and DutchNews' "See more DutchNews articles in your Google search results" and its
# call to donate
_FURNITURE_XPATH = (
    '//*[contains(@class, "qa-block-login-wall")]'
    ' | //*[contains(concat(" ", @class, " "), " dmt-preferred-source ")]'
    ' | //*[@id="openweb-subscribe-cta"]'
    ' | //span[@class="datum"]'
    ' | //*[@id="cmplz-cookiebanner-container"]'
    ' | //article[contains(concat(" ", @class, " "), " c-teaser ")]'
    ' | //a[contains(concat(" ", @class, " "), " card--hover ")]'
    ' | //div[p[starts-with(normalize-space(.), "See more DutchNews articles")]]'
    ' | //div[h6[contains(., "Thank you for donating to DutchNews")]]'
)


def _line_breaks(text: str) -> str:
    """Give a text its line breaks back when they come written out as backslash-n.

    The extraction takes the text of some pages from the page's data (JSON-LD ``articleBody``)
    without decoding it: half of the NU.nl texts since October 2026 had a written-out
    backslash-n between their paragraphs and no line break at all, so the end of one paragraph
    and the start of the next came out as one name ("blokkade\\nDe", "eindigen.\\nMaandag").
    """

    if "\\n" in text and "\n" not in text:
        return text.replace("\\n", "\n")
    return text


_LD_JSON = re.compile(
    r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)
# A text the page's data gives is the article from this length on (a teaser is shorter)
PAGE_DATA_MIN_CHARS = 200


def page_data_text(html: str) -> Optional[str]:
    """The article text as the page's own data gives it (JSON-LD ``articleBody``), or None.

    The publisher writes it for search engines: the whole article, without the blocks around
    and inside it.
    """

    def bodies(node: object):
        if isinstance(node, dict):
            body = node.get("articleBody")
            if isinstance(body, str):
                yield body
            for value in node.values():
                yield from bodies(value)
        elif isinstance(node, list):
            for value in node:
                yield from bodies(value)

    best = ""
    for block in _LD_JSON.findall(html):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        for body in bodies(data):
            lines = [" ".join(line.split()) for line in body.splitlines()]
            body = "\n".join(line for line in lines if line)
            if len(body) > len(best):
                best = body
    return best if len(best) >= PAGE_DATA_MIN_CHARS else None


_META_SECTION = re.compile(
    r"<meta[^>]+property=[\"']article:section[\"'][^>]+content=[\"']([^\"']{1,60})[\"']",
    re.IGNORECASE,
)


def page_section(html: str) -> Optional[str]:
    """The section the page names for its article (JSON-LD ``articleSection``, else the
    ``article:section`` meta tag), or None."""

    def sections(node: object):
        if isinstance(node, dict):
            value = node.get("articleSection")
            if isinstance(value, list):
                value = next((v for v in value if isinstance(v, str) and v.strip()), None)
            if isinstance(value, str) and value.strip():
                yield value.strip()
            for child in node.values():
                yield from sections(child)
        elif isinstance(node, list):
            for child in node:
                yield from sections(child)

    for block in _LD_JSON.findall(html or ""):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        for section in sections(data):
            return section[:60]
    match = _META_SECTION.search(html or "")
    return match.group(1).strip() if match else None


def parse_article_html(
    html: str, *, url: Optional[str] = None, page_data: bool = False
) -> ArticleParseResult:
    """Parse raw HTML into normalized text and summary using Trafilatura.

    ``page_data``: take the text from the page's own data when it has it (a source whose profile
    says ``parser: page_data``). On NU.nl the extraction finds the article only through that
    data, and returned a block of the page instead whenever one held enough text: "Stel een
    vraag", or the readers' comments that come under an article later (2026-11-19).
    """

    if not html or not html.strip():
        raise ArticleParseError("Empty HTML payload received")

    own_text = page_data_text(html) if page_data else None
    extraction = trafilatura.extract(
        html,
        include_comments=False,
        include_tables=False,
        include_images=False,
        favor_recall=True,
        output_format="json",
        prune_xpath=_FURNITURE_XPATH,
    )

    if not extraction and own_text is None:
        logger.warning("article_parse_failed", url=url, reason="empty_extraction")
        raise ArticleParseError("Trafilatura returned no content")

    try:
        data = json.loads(extraction) if extraction else {}
    except json.JSONDecodeError as exc:
        logger.warning("article_parse_failed", url=url, reason="invalid_json", error=str(exc))
        raise ArticleParseError("Failed to decode trafilatura JSON output") from exc

    text = own_text or _line_breaks((data.get("text") or data.get("raw_text") or "").strip())
    if not text:
        logger.warning("article_parse_failed", url=url, reason="no_text")
        raise ArticleParseError("Article contains no readable text")
    if looks_like_code(text):
        logger.warning("article_parse_failed", url=url, reason="looks_like_code")
        raise ArticleParseError("Extracted text is page code (paywall?), not an article")

    summary = (data.get("summary") or data.get("title") or "").strip()
    if not summary:
        summary = _fallback_summary(text)

    refs = in_text(extract_link_refs(html, url=url), text)
    return ArticleParseResult(
        text=text,
        summary=summary,
        links=links_of_refs(refs),
        link_refs=refs,
        section=page_section(html),
    )


# At most this many links per article; a live blog can hold hundreds
LINK_LIMIT = 20
# and at most this many to the outlet's own earlier articles
OWN_LINK_LIMIT = 10
# Sharing buttons and "volg ons" links inside the text are no source
_SHARE_LINK = re.compile(
    r"^https?://(?:[\w-]+\.)*(?:"
    r"facebook\.com/(?:sharer|share|dialog)|(?:twitter|x)\.com/(?:intent|share)|wa\.me/|api\.whatsapp\.com/"
    r"|(?:www\.)?linkedin\.com/(?:share|sharing|shareArticle)|t\.me/share|reddit\.com/submit"
    r"|pinterest\.\w+/pin/create|news\.google\.com/publications|whatsapp\.com/channel"
    r"|google\.\w+/preferences/source"
    r")",
    re.IGNORECASE,
)
# Tracking parameters: the same page with another campaign tag is the same page
_TRACKING_PARAM = re.compile(
    r"^(?:utm_\w+|fbclid|gclid|mc_cid|mc_eid|at_\w+|xtor|ref_src)$", re.IGNORECASE
)
# Two-letter country domains with a second level (bbc.co.uk, abc.net.au)
_SECOND_LEVEL = {"co", "com", "net", "org", "gov", "ac", "edu"}


def site_of(host: str) -> str:
    """The registrable part of a host name: nos.nl for www.nos.nl, bbc.co.uk for www.bbc.co.uk."""
    labels = host.lower().rstrip(".").split(".")
    if labels and labels[0] == "www":
        labels = labels[1:]
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def clean_link(link: str) -> Optional[str]:
    """The link without fragment and tracking parameters; None when it is no web page."""
    try:
        parts = urlsplit(link.strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    # A post on X is the same post whoever shared it (?s=20, ?t=...)
    if site_of(parts.hostname) in ("x.com", "twitter.com"):
        return urlunsplit(("https", "x.com", parts.path, "", ""))
    params = parse_qsl(parts.query, keep_blank_values=True)
    query = urlencode([(key, value) for key, value in params if not _TRACKING_PARAM.match(key)])
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path or "/", query, ""))


# The words a link stands on are kept up to this length
LINK_TEXT_CHARS = 120
# Pages of the outlet's own site that are navigation, not an earlier article: tags, authors,
# sections, search, comments
_OWN_NAVIGATION = re.compile(
    r"^/(?:$|tags?/|auteurs?/|authors?/|author/|categor(?:y|ie)/|rubrieken?/|zoeken|search|"
    r"onderwerpen?/|thema/|dossiers?/|video/?$|nieuws/?$|$)",
    re.IGNORECASE,
)
# Embedded players and scripts are no page
_NO_PAGE = re.compile(r"\.(?:js|css|png|jpe?g|gif|webp|svg|mp4|mp3)(?:$|\?)", re.IGNORECASE)
# The words of an embedded post's placeholder (GeenStijl: "Social") say nothing
_PLACEHOLDER_WORDS = {"social"}
_REF = re.compile(r'<ref target="([^"]+)"[^>]*>(.*?)</ref>', re.DOTALL)


def _link_ref(target: str, words: str, own_site: str) -> Optional[dict]:
    """One link as ``{"url", "text", "own"?}``; None for a sharing button, navigation or a
    script."""

    link = clean_link(target)
    if not link or _SHARE_LINK.match(link) or _NO_PAGE.search(urlsplit(link).path):
        return None
    text = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", words)).split())
    if text.casefold() in _PLACEHOLDER_WORDS:
        text = ""
    if text:
        text = shorten(text, LINK_TEXT_CHARS, placeholder="…")
    ref: dict = {"url": link, "text": text}
    if own_site and site_of(urlsplit(link).hostname or "") == own_site:
        if _OWN_NAVIGATION.match(urlsplit(link).path or "/"):
            return None
        ref["own"] = True
    return ref


def _unique_refs(refs: list[dict]) -> list[dict]:
    """The first time each page is linked (its words there): at most LINK_LIMIT of other sites
    and OWN_LINK_LIMIT of the outlet's own."""

    seen: set[str] = set()
    unique: list[dict] = []
    counts = {False: 0, True: 0}
    for ref in refs:
        own = bool(ref.get("own"))
        if ref["url"] in seen or counts[own] >= (OWN_LINK_LIMIT if own else LINK_LIMIT):
            continue
        seen.add(ref["url"])
        counts[own] += 1
        unique.append(ref)
    return unique


def extract_link_refs(html: str, *, url: Optional[str] = None) -> list[dict]:
    """The links in the article text with the words they stand on, in order of appearance.

    Only the text Trafilatura takes as the article counts, so menus, footers and "lees ook"
    blocks around it stay out. A link to the outlet's own site is kept with ``own``: an earlier
    article it rests on (its tag and author pages are left out); sharing buttons are left out.
    """
    try:
        extraction = trafilatura.extract(
            html,
            url=url,
            include_comments=False,
            include_tables=False,
            include_images=False,
            include_links=True,
            favor_recall=True,
            output_format="xml",
        )
    except Exception as exc:  # pragma: no cover - the text is what matters, links are extra
        logger.warning("article_links_failed", url=url, error=str(exc))
        return []
    if not extraction:
        return []
    own_site = site_of(urlsplit(url).hostname or "") if url else ""
    refs = [
        ref
        for target, words in _REF.findall(extraction)
        if (ref := _link_ref(html_lib.unescape(target), words, own_site))
    ]
    return _unique_refs(refs)


class _AnchorCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: list[tuple[str, str]] = []
        self._href: Optional[str] = None
        self._words: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag == "a":
            self._href = dict(attrs).get("href") or None
            self._words = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._words.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._href is not None:
            self.anchors.append((self._href, "".join(self._words)))
            self._href = None


def fragment_link_refs(fragment: str, *, url: Optional[str] = None) -> list[dict]:
    """The links in a piece of HTML that is all article text (a feed's full content), with the
    words they stand on. Relative links resolve against ``url``; the same filters as
    ``extract_link_refs``."""

    if not fragment or "<a" not in fragment:
        return []
    collector = _AnchorCollector()
    try:
        collector.feed(fragment)
    except Exception:  # pragma: no cover - defensive, links are extra
        return []
    own_site = site_of(urlsplit(url).hostname or "") if url else ""
    refs = [
        ref
        for href, words in collector.anchors
        if (ref := _link_ref(urljoin(url or "", href), words, own_site))
    ]
    return _unique_refs(refs)


def in_text(refs: list[dict], text: str) -> list[dict]:
    """``refs`` without the links to the outlet's own site whose words are not in the article
    text: the "lees ook" blocks under it ("| 29-04-26 | 09:29 | 128 reacties")."""

    flat = " ".join(text.split()).casefold()
    return [
        ref
        for ref in refs
        if not ref.get("own") or (len(ref["text"]) >= 2 and ref["text"].casefold() in flat)
    ]


def links_of_refs(refs: list[dict]) -> list[str]:
    """``source_metadata.links``: the pages of other sites among ``refs`` (Story 14.30)."""

    return [ref["url"] for ref in refs if not ref.get("own")]


def extract_links(html: str, *, url: Optional[str] = None) -> list[str]:
    """Links in the article text to pages of other sites, in order of appearance."""

    return links_of_refs(extract_link_refs(html, url=url))


class _HTMLStripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._chunks: list[str] = []

    def handle_data(self, data: str) -> None:  # pragma: no cover - simple extractor
        if data:
            self._chunks.append(data)

    def get_text(self) -> str:
        return " ".join(chunk.strip() for chunk in self._chunks if chunk.strip())


def naive_extract_text(html: str) -> str:
    """Simplistic fallback extractor for sources where Trafilatura fails."""

    stripper = _HTMLStripper()
    try:
        stripper.feed(html)
    except Exception:  # pragma: no cover - defensive fallback
        return ""
    return stripper.get_text()
