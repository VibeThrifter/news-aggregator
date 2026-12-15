"""Wie schreef het? (Story 14.60): the writers of an article, from its page.

Owner 2026-12-15, about a NOS article by "Boris van der Spek, correspondent Mexico en
Midden-Amerika": the writers of the articles go to the propaganda model through the agent that
researches the other names of the news ("Wie is dit?", Epic 12), with the outlet named in the
target. Until then only the feed's author was kept (``source_metadata.author``), and NOS, NU.nl,
RTL Nieuws, de Volkskrant, Trouw, Het Parool and NRC give none.

``extract_authors`` reads the page the ingest fetched anyway (no extra request, no AI). The first
source that names a person wins:

1. the page's own data: the JSON-LD ``author`` of the article's node (persons, with ``jobTitle``
   and the ``url`` of the author page). The Nederlands Dagblad writes its script type as
   ``application/ld&#x2B;json``, so the plus may come escaped;
2. the outlet's name line in the page. NOS: the ``biographies`` of the article in the page data
   (``__NEXT_DATA__``), the name with the function under it ("correspondent Mexico en
   Midden-Amerika"). Its JSON-LD names only "NOS Nieuws". Since NOS's new page of October 2026 the
   extraction glues the two spans of the name line together ("Noor de Kortredacteur Online") or,
   for a writer with a photo, drops the line, so the stored text lost it;
3. the page's meta author tag;
4. the feed's author.

A writer is a person as the page gives him. Left out: the outlet itself, an organisation, a desk
("Binnenlandredactie", "onze Telesportredactie", "Redactie Dagelijkse Standaard"), a press agency
and anything longer than a name. "A en B", "A, B" and "door A" are split. A pen name or a single
word ("Zorro") stays as the writer; the triage never researches a single name.

Each writer is ``{"name", "role"?, "url"?, "outlet"?}``: ``role`` is the function as the outlet
gives it, ``url`` its author page, ``outlet`` the paper of a piece another outlet carries ("Remco
Meijer / VK" at the Nederlands Dagblad). ``source_metadata.authors`` keeps the list,
``source_metadata.author`` its first name.
"""

from __future__ import annotations

import html as html_lib
import json
import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping
from typing import Any
from urllib.parse import urljoin, urlsplit

from backend.app.core.logging import get_logger
from backend.app.nlp.entity_keys import is_outlet, slugify

logger = get_logger(__name__)

# At most this many writers per article (a live blog can name a dozen)
AUTHOR_LIMIT = 6
NAME_MAX_WORDS = 6
NAME_MAX_CHARS = 60
ROLE_MAX_CHARS = 80

# Outlets whose writers are not read: an outlet below the gate of the measurement goes here
# (source name). The measurement of 2026-12-15 left none out.
OFF_OUTLETS: frozenset[str] = frozenset()

_LD_JSON = re.compile(
    r"<script[^>]*type=[\"']application/ld(?:\+|&#x2B;|&#43;|&plus;)json[\"'][^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)
_NEXT_DATA = re.compile(
    r"<script[^>]*id=[\"']__NEXT_DATA__[\"'][^>]*>(.*?)</script>", re.IGNORECASE | re.DOTALL
)
# NOS's name line in the page itself (when the page data is missing): two spans of one block
_NOS_SPANS = re.compile(
    r"<span class=\"[A-Za-z0-9]+_name\">([^<]{2,80})</span>"
    r"\s*<span class=\"[A-Za-z0-9]+_description\">([^<]{0,120})</span>"
)
_META_AUTHOR = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_META_ATTR = re.compile(r"([\w:-]+)\s*=\s*(\"[^\"]*\"|'[^']*')")
# DPG Media's own content author (``cXenseParse:dpn-content_author``) names the writers of a live
# blog whose JSON-LD gives only the paper (Het Parool)
_META_KEYS = frozenset(
    {"author", "article:author", "dc.creator", "sailthru.author", "cxenseparse:dpn-content_author"}
)

# JSON-LD types of the article itself
_ARTICLE_TYPES = frozenset(
    {
        "article",
        "newsarticle",
        "reportagenewsarticle",
        "analysisnewsarticle",
        "backgroundnewsarticle",
        "opinionnewsarticle",
        "reviewnewsarticle",
        "askpublicnewsarticle",
        "blogposting",
        "liveblogposting",
        "socialmediaposting",
        "report",
        "scholarlyarticle",
        "techarticle",
    }
)
# JSON-LD types that name an organisation, never a writer
_ORGANISATION_TYPES = frozenset(
    {
        "organization",
        "newsmediaorganization",
        "corporation",
        "governmentorganization",
        "ngo",
        "brand",
        "website",
        "webpage",
    }
)

# Words of a desk, a department or a byline that names nobody (folded, whole words or the end of
# a compound: "Binnenlandredactie", "onze Telesportredactie", "112Redactie")
_DESK_ENDINGS = ("redactie", "redaktie", "nieuwsdienst", "nieuwsdesk", "desk", "newsroom")
_NO_PERSON_WORDS = frozenset(
    {
        "redactie",
        "redaktie",
        "onze",
        "marketing",
        "partner",
        "partnercontent",
        "advertorial",
        "adverteerder",
        "promotie",
        "sponsored",
        "commercieel",
        "ingezonden",
        "opinie",
        "lezer",
        "lezers",
        "lezersbrief",
        "bericht",
        "automatisch",
        "onbekend",
        "anoniem",
        "staff",
        "editors",
        "editorial",
        "team",
        "persbericht",
        "gastauteur",
        "gastschrijver",
        "nieuws",
        "news",
        "media",
        "stichting",
        "vereniging",
        "instituut",
        "ministerie",
        "organisatie",
        "bedrijf",
        "groep",
        "partij",
        "universiteit",
        "hogeschool",
        "omroep",
        "krant",
        "agentschap",
        "autoriteit",
        "federatie",
        "commissie",
        "planbureau",
        "coalitie",
        "platform",
        "concern",
        "holding",
        "bv",
        "b.v.",
        "nv",
        "n.v.",
        "inc",
        "ltd",
        "gmbh",
    }
)
# A single word that ends like this is an organisation ("Consumentenbond"), not a pen name
_ORGANISATION_ENDINGS = (
    "bond",
    "stichting",
    "vereniging",
    "instituut",
    "bureau",
    "groep",
    "centrum",
    "partij",
    "media",
    "fonds",
    "redactie",
    "nieuws",
)
# Press agencies: as written (capitals), "AP" never as "Ap" (a Dutch first name)
_AGENCY_TOKENS = frozenset({"ANP", "AFP", "AP", "DPA", "EFE", "ANSA", "UPI", "Novum"})
_AGENCY_WORDS = frozenset({"reuters", "bloomberg", "belga", "novum"})
# Lowercase words that belong in a name ("Jan van der Berg", "Daisy dos Santos")
_NAME_PARTICLES = frozenset(
    {
        "van",
        "de",
        "der",
        "den",
        "ter",
        "ten",
        "te",
        "het",
        "'t",
        "’t",
        "in",
        "op",
        "aan",
        "la",
        "le",
        "du",
        "da",
        "di",
        "del",
        "della",
        "von",
        "zu",
        "vom",
        "el",
        "al",
        "bin",
        "ibn",
        "y",
        "e",
        "dos",
        "das",
        "do",
        "d'",
        "l'",
    }
)
# The paper after a slash in a byline of another outlet's piece ("Remco Meijer / VK")
OUTLET_ABBREVIATIONS = {
    "VK": "de Volkskrant",
    "Volkskrant": "de Volkskrant",
    "AD": "AD",
    "NRC": "NRC",
    "FD": "Het Financieele Dagblad",
    "RD": "Reformatorisch Dagblad",
    "ND": "Nederlands Dagblad",
    "Trouw": "Trouw",
    "Parool": "Het Parool",
    "NOS": "NOS",
    "RTL": "RTL Nieuws",
    "ANP": "ANP",
    "AFP": "AFP",
    "AP": "AP",
    "Reuters": "Reuters",
    "Bloomberg": "Bloomberg",
}
_SPLIT = re.compile(r"\s*(?:,|;|\s&\s|\s+en\s+|\s+and\s+|\s/\s|\|)\s*")
_PREFIX = re.compile(
    r"^(?:door|by|tekst(?:\s+en\s+beeld)?|text|auteur|bewerkt\s+door|geschreven\s+door)\s*:?\s+",
    re.IGNORECASE,
)
_PARENTHETICAL = re.compile(r"\s*\([^()]*\)\s*$")
_LETTER_WORD = re.compile(r"^[^\W\d_](?:[^\W\d_]|['’.\-])*$")
_PARTICLE_APOSTROPHE = re.compile(r"^['’][a-zA-Z]{1,2}$")


def _fold(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()


def _clean_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(html_lib.unescape(value).split()).strip(" \t\"'“”‘’«»-–—·,.:;")


def _is_outlet_name(name: str, source_name: str | None) -> bool:
    slug = slugify(name)
    if not slug:
        return True
    if is_outlet(name):
        return True
    if source_name:
        outlet = slugify(source_name)
        if slug == outlet or slug.startswith(outlet + "-") or slug.endswith("-" + outlet):
            return True
    return False


def clean_name(raw: Any, source_name: str | None = None) -> str | None:
    """The name of a person as a byline gives it, or None when it names no person.

    "door Jan Jansen" -> "Jan Jansen"; a desk, an agency, the outlet, an organisation, an address
    or a sentence -> None. A single capitalised word (a pen name) is kept."""

    name = _clean_text(raw)
    name = _PREFIX.sub("", name)
    name = _PARENTHETICAL.sub("", name).strip()
    if not name or len(name) > NAME_MAX_CHARS:
        return None
    if any(mark in name for mark in ("@", "http", "www.", "/", ":", "|", "(", ")", "?", "!")):
        return None
    if any(ch.isdigit() for ch in name):
        return None
    words = name.split()
    if len(words) > NAME_MAX_WORDS:
        return None
    for word in words:
        folded = _fold(word).strip(".,")
        if word in _AGENCY_TOKENS or folded in _AGENCY_WORDS:
            return None
        if folded in _NO_PERSON_WORDS or folded.endswith(_DESK_ENDINGS):
            return None
        if folded in _NAME_PARTICLES or _PARTICLE_APOSTROPHE.match(word):
            continue  # "van", "de", "'t", "'s" ("Tim 's Jongers")
        if not _LETTER_WORD.match(word) or word[0].islower():
            return None
    if not any(word[0].isupper() for word in words):
        return None
    if len(words) == 1 and _fold(name).endswith(_ORGANISATION_ENDINGS):
        return None
    if len(words) == 1 and name.isupper() and len(name) <= 5:
        return None  # an abbreviation ("VK", "ND"), not a pen name
    if _is_outlet_name(name, source_name):
        return None
    return name


def split_names(raw: Any) -> list[str]:
    """ "A, B en C" -> the three parts (a feed or meta tag names several writers in one line)."""

    text = _PREFIX.sub("", _clean_text(raw))
    return [part for part in _SPLIT.split(text) if part.strip()]


def _clean_role(value: Any, name: str, source_name: str | None) -> str | None:
    if isinstance(value, list):
        value = next((item for item in value if isinstance(item, str) and item.strip()), None)
    role = _clean_text(value)
    if not role or len(role) > ROLE_MAX_CHARS or "http" in role:
        return None
    if _fold(role) == _fold(name) or (source_name and _fold(role) == _fold(source_name)):
        return None
    return role


def _clean_url(value: Any, page_url: str | None) -> str | None:
    if isinstance(value, list):
        value = next((item for item in value if isinstance(item, str)), None)
    if not isinstance(value, str) or not value.strip():
        return None
    url = urljoin(page_url or "", value.strip())
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if page_url and url.split("#")[0].rstrip("/") == page_url.split("#")[0].rstrip("/"):
        return None
    return url.split("#")[0]


def other_outlet(raw: Any) -> tuple[str, str | None]:
    """ "Remco Meijer / VK" -> ("Remco Meijer", "de Volkskrant"): the Nederlands Dagblad carries
    pieces of de Volkskrant under the writer's name with the paper after a slash."""

    text = _clean_text(raw)
    head, slash, tail = text.rpartition("/")
    if not slash or not head.strip():
        return text, None
    tail = tail.strip()
    outlet = OUTLET_ABBREVIATIONS.get(tail) or (tail if is_outlet(tail) else None)
    return (head.strip(), outlet) if outlet else (text, None)


def _writer(
    name: Any,
    role: Any = None,
    url: Any = None,
    *,
    source_name: str | None = None,
    page_url: str | None = None,
) -> list[dict[str, str]]:
    """The writers one byline entry gives (a name may hold several: "A en B")."""

    name, outlet = other_outlet(name)
    parts = split_names(name)
    writers: list[dict[str, str]] = []
    for part in parts:
        clean = clean_name(part, source_name)
        if not clean:
            continue
        writer = {"name": clean}
        # A function or author page belongs to one person, not to a line that names two or
        # another paper (the page of "Remco Meijer / VK" is the carrying outlet's)
        if len(parts) == 1 and not outlet:
            if clean_role := _clean_role(role, clean, source_name):
                writer["role"] = clean_role
            if clean_url := _clean_url(url, page_url):
                writer["url"] = clean_url
        if outlet and _fold(outlet) != _fold(source_name or ""):
            writer["outlet"] = outlet
        writers.append(writer)
    return writers


def _unique(writers: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    seen: dict[str, dict[str, str]] = {}
    for writer in writers:
        key = slugify(writer["name"])
        if key in seen:
            for field in ("role", "url", "outlet"):  # the same writer twice: keep what either gives
                if field in writer and field not in seen[key]:
                    seen[key][field] = writer[field]
            continue
        seen[key] = dict(writer)
    return list(seen.values())[:AUTHOR_LIMIT]


# --- 1. JSON-LD ----------------------------------------------------------------------------------


def _ld_blocks(html: str) -> Iterator[Any]:
    for block in _LD_JSON.findall(html or ""):
        try:
            yield json.loads(block.strip(), strict=False)
        except json.JSONDecodeError:
            try:
                yield json.loads(html_lib.unescape(block.strip()), strict=False)
            except json.JSONDecodeError:
                continue


def _types(node: Mapping[str, Any]) -> set[str]:
    value = node.get("@type")
    values = value if isinstance(value, list) else [value]
    return {str(item).lower() for item in values if isinstance(item, str)}


def _nodes(data: Any) -> Iterator[dict[str, Any]]:
    if isinstance(data, dict):
        yield data
        for value in data.values():
            yield from _nodes(value)
    elif isinstance(data, list):
        for value in data:
            yield from _nodes(value)


def _node_url(node: Mapping[str, Any]) -> list[str]:
    urls = [node.get("url"), node.get("@id")]
    page = node.get("mainEntityOfPage")
    urls.append(page.get("@id") if isinstance(page, dict) else page)
    return [str(url) for url in urls if isinstance(url, str)]


def _same_page(candidate: str, page_url: str | None) -> bool:
    if not page_url:
        return False
    left, right = urlsplit(candidate), urlsplit(page_url)
    return bool(left.path) and left.path.rstrip("/") == right.path.rstrip("/")


def _article_node(blocks: list[Any], page_url: str | None) -> dict[str, Any] | None:
    """The JSON-LD node of the article itself: the one with the page's address, else the first
    article node that names an author."""

    articles = [
        node
        for block in blocks
        for node in _nodes(block)
        if _types(node) & _ARTICLE_TYPES and node.get("author")
    ]
    for node in articles:
        if any(_same_page(url, page_url) for url in _node_url(node)):
            return node
    return articles[0] if articles else None


def jsonld_authors(
    html: str, *, url: str | None = None, source_name: str | None = None
) -> list[dict[str, str]]:
    """The persons the JSON-LD of the article names as its author."""

    blocks = list(_ld_blocks(html))
    node = _article_node(blocks, url)
    if node is None:
        return []
    by_id = {
        str(item["@id"]): item
        for block in blocks
        for item in _nodes(block)
        if isinstance(item.get("@id"), str)
    }
    value = node.get("author")
    entries = value if isinstance(value, list) else [value]
    writers: list[dict[str, str]] = []
    for entry in entries:
        if isinstance(entry, str):
            writers.extend(_writer(entry, source_name=source_name, page_url=url))
            continue
        if not isinstance(entry, dict):
            continue
        if not entry.get("name") and isinstance(entry.get("@id"), str):
            entry = by_id.get(entry["@id"], entry)
        if _types(entry) & _ORGANISATION_TYPES:
            continue
        if _types(entry) and "person" not in _types(entry):
            continue
        name = entry.get("name")
        if isinstance(name, dict):
            name = name.get("name")
        writers.extend(
            _writer(
                name,
                entry.get("jobTitle"),
                entry.get("url"),
                source_name=source_name,
                page_url=url,
            )
        )
    return _unique(writers)


# --- 2. The outlet's name line -------------------------------------------------------------------


def _next_data(html: str) -> Any:
    match = _NEXT_DATA.search(html or "")
    if not match:
        return None
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return None


def nos_authors(html: str, *, url: str | None = None) -> list[dict[str, str]]:
    """NOS: the article's ``biographies`` (name and function) in its page data, else the two
    spans of the name line in the page."""

    data = _next_data(html)
    page = (data or {}).get("props", {}).get("pageProps", {}) if isinstance(data, dict) else {}
    holder = None
    if isinstance(page, dict):
        article = page.get("article")
        if isinstance(article, dict) and isinstance(article.get("biographies"), list):
            holder = article
        else:
            holder = next(
                (
                    node
                    for node in _nodes(page)
                    if isinstance(node.get("biographies"), list) and node.get("__typename")
                ),
                None,
            )
    if holder is not None:
        return _unique(
            writer
            for bio in holder["biographies"]
            if isinstance(bio, dict)
            for writer in _writer(bio.get("name"), bio.get("description"), source_name="NOS")
        )
    if data is not None:
        return []
    return _unique(
        writer
        for name, role in _NOS_SPANS.findall(html or "")
        for writer in _writer(name, role, source_name="NOS")
    )


_NU_ADDRESS = re.compile(
    r"<address\b[^>]*class=\"[^\"]*\bauthor\b[^\"]*\"[^>]*>(.*?)</address>",
    re.IGNORECASE | re.DOTALL,
)
_TAGS = re.compile(r"<[^>]+>")


def nu_authors(html: str, *, url: str | None = None) -> list[dict[str, str]]:
    """NU.nl: the older page names the organisation in its JSON-LD and the writers in the name
    line ("Door Sabine Krouwels en Ellen Vos"; "Door onze nieuwsredactie" names nobody)."""

    match = _NU_ADDRESS.search(html or "")
    if not match:
        return []
    return _unique(_writer(_TAGS.sub(" ", match.group(1)), source_name="NU.nl"))


_PEN_NIB = re.compile(r"fa-pen-nib[\"'][^>]*>\s*</i>([^<]{2,80})<")


def nieuwrechts_authors(html: str, *, url: str | None = None) -> list[dict[str, str]]:
    """NieuwRechts: the name after the pen in the article's head (its JSON-LD names only some)."""

    match = _PEN_NIB.search(html or "")
    return _unique(_writer(match.group(1), source_name="NieuwRechts")) if match else []


# Outlet rules by site: where a page keeps a personal name line the generic rules miss
OUTLET_RULES = {"nos.nl": nos_authors, "nu.nl": nu_authors, "nieuwrechts.nl": nieuwrechts_authors}
# Names an outlet gives as the author of a rubric its readers write: NRC's "Ikje" ("Lezers zijn
# de auteur van deze rubriek") names "Jan Jansen" in its JSON-LD and byline
PLACEHOLDER_NAMES: dict[str, frozenset[str]] = {"nrc.nl": frozenset({"jan-jansen"})}


def _site(url: str | None) -> str:
    host = (urlsplit(url).hostname or "").lower() if url else ""
    labels = host.split(".")
    return ".".join(labels[-2:]) if len(labels) >= 2 else host


# --- 3. Meta tags --------------------------------------------------------------------------------


def meta_authors(html: str, *, source_name: str | None = None) -> list[dict[str, str]]:
    """``<meta name="author">`` and ``article:author`` (a profile address is no name)."""

    writers: list[dict[str, str]] = []
    for tag in _META_AUTHOR.findall(html or ""):
        attributes = {
            key.lower(): value[1:-1] for key, value in _META_ATTR.findall(tag) if len(value) >= 2
        }
        key = (attributes.get("name") or attributes.get("property") or "").lower()
        if key not in _META_KEYS:
            continue
        content = attributes.get("content") or ""
        if content.strip().startswith("http"):
            continue
        writers.extend(_writer(content, source_name=source_name))
    return _unique(writers)


# --- 4. The feed ---------------------------------------------------------------------------------


def authors_from_feed(feed_author: Any, source_name: str | None = None) -> list[dict[str, str]]:
    """The feed's author line as writers ("Theo Besteman en Gert van Harskamp" -> two)."""

    if source_name in OFF_OUTLETS:
        return []
    return _unique(_writer(feed_author, source_name=source_name))


WRITER_FIELDS = ("name", "role", "url", "outlet")


def stored_authors(meta: Any, source_name: Any = None) -> list[dict[str, str]]:
    """The writers of a stored article (``source_metadata.authors``); an article stored before
    they were read gets its feed's author, cleaned."""

    if not isinstance(meta, Mapping):
        return []
    stored = meta.get("authors")
    if isinstance(stored, list):
        return [
            {key: str(writer[key]) for key in WRITER_FIELDS if writer.get(key)}
            for writer in stored
            if isinstance(writer, Mapping) and str(writer.get("name") or "").strip()
        ]
    return authors_from_feed(meta.get("author"), str(source_name or "") or None)


# --- NOS name lines in stored texts (backfill) ---------------------------------------------------

# The first word of an NOS function line ("redacteur Economie", "politiek verslaggever")
_FUNCTION_WORDS = (
    "correspondent",
    "redacteur",
    "verslaggever",
    "presentator",
    "presentatrice",
    "journalist",
    "datajournalist",
    "onderzoeksjournalist",
    "eindredacteur",
    "hoofdredacteur",
    "chef",
    "analist",
    "commentator",
    "politiek",
    "parlementair",
    "buitenlandredacteur",
    "economieredacteur",
    "cameraman",
    "fotograaf",
    "meteoroloog",
)
_FUNCTION_LINE = re.compile(r"^(?:" + "|".join(_FUNCTION_WORDS) + r")\b[^\n]{0,70}$")
_GLUED_LINE = re.compile(
    r"^(?P<name>[^\n]{3,50}?[a-zà-ÿ])(?P<role>(?:" + "|".join(_FUNCTION_WORDS) + r")\b[^\n]{0,70})$"
)
# Name lines stand right under the headline: never further than this many lines
_HEADER_LINES = 14


def nos_name_lines(text: str | None) -> list[dict[str, str]]:
    """The writers in the name lines at the top of a stored NOS text.

    Until October 2026: "Pomme Rademaker\\nredacteur Economie\\n"; since NOS's new page the
    extraction glued them: "Noor de Kortredacteur Online\\n-\\n"."""

    lines = [line.strip() for line in (text or "").split("\n")[:_HEADER_LINES]]
    writers: list[dict[str, str]] = []
    index = 1  # line 0 is the headline
    while index < len(lines):
        line = lines[index]
        following = lines[index + 1] if index + 1 < len(lines) else ""
        if line in ("-", ""):
            index += 1
            continue
        if _FUNCTION_LINE.match(following) and clean_name(line, "NOS"):
            writers.extend(_writer(line, following, source_name="NOS"))
            index += 2
            continue
        glued = _GLUED_LINE.match(line)
        if glued and clean_name(glued["name"], "NOS"):
            writers.extend(_writer(glued["name"], glued["role"], source_name="NOS"))
            index += 1
            continue
        break  # the text begins: no name line further down
    return _unique(writers)


# --- All together --------------------------------------------------------------------------------


def extract_authors(
    html: str | None,
    *,
    url: str | None = None,
    source_name: str | None = None,
    feed_author: Any = None,
) -> list[dict[str, str]]:
    """The writers of an article: its page's own data, the outlet's name line, the meta author
    tag, else the feed's author. Never raises: a page it cannot read gives the feed's author."""

    if source_name in OFF_OUTLETS:
        return []
    site = _site(url)
    placeholders = PLACEHOLDER_NAMES.get(site, frozenset())
    if html:
        rule = OUTLET_RULES.get(site)
        readers = (
            lambda: jsonld_authors(html, url=url, source_name=source_name),
            (lambda: rule(html, url=url)) if rule else (lambda: []),
            lambda: meta_authors(html, source_name=source_name),
        )
        for read in readers:
            try:
                writers = read()
            except Exception as exc:  # pragma: no cover - a byline is extra, never stop the ingest
                logger.warning("article_authors_failed", url=url, error=str(exc)[:200])
                writers = []
            if writers:
                return [w for w in writers if slugify(w["name"]) not in placeholders]
    return [
        w
        for w in authors_from_feed(feed_author, source_name)
        if slugify(w["name"]) not in placeholders
    ]


__all__ = [
    "AUTHOR_LIMIT",
    "OFF_OUTLETS",
    "authors_from_feed",
    "clean_name",
    "extract_authors",
    "jsonld_authors",
    "meta_authors",
    "nos_authors",
    "nos_name_lines",
    "split_names",
    "stored_authors",
]
