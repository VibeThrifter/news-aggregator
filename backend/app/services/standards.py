"""Journalistieke maatstaven (Story 14.44): what an article's text shows against the Leidraad of the
Raad voor de Journalistiek (version 1 September 2026, https://rvdj.nl/leidraad/sept-2026/).

The critical analysis names, per article, accusations and whether the accused answers (B.3
wederhoor) and judgements in the journalist's own voice (C, facts and opinions apart). Nobody
reviews them by hand, so this module keeps a finding only when the text carries it:

- every sentence the model quotes must stand in the article (after normalising quotes, dashes and
  spaces); a finding with a sentence that is not there is dropped;
- a reaction ("ja", "weigert", "niet bereikbaar") needs the sentence of that reaction;
- "nee" (the accused does not answer) only when the analysis read the whole text: not when the
  prompt had only its start, when the text is short (a paywall intro, a find without text) or when
  it is a copy of which the prompt read only its own sentences; the reaction may stand in the part
  that was not read;
- opinion (columns, commentary, reviews, readers' letters) has no wederhoor and may give opinions;
  a report of a public meeting has no wederhoor (B.3); a foreign article (headline only) gets
  nothing.

Without AI it notes a correction in the text ("In een eerdere versie van dit artikel …", D).
The result is a list of plain dicts for ``llm_insights.maatstaven`` (migration 028).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

REACTIONS = ("ja", "weigert", "niet_bereikbaar", "nee")
KINDS = ("nieuws", "opinie", "verslag")
# Below this the text may be a paywall intro or a short notice of which the rest was not read
MIN_COMPLETE_CHARS = 600
# A quoted sentence needs this many words to count (a bare name or "zegt hij" proves nothing)
MIN_QUOTE_WORDS = 4
MAX_PER_ARTICLE = 3

# Rubrics of opinion in the URL (AD /commentaar/ is the editorial, NU.nl /blog/, Telegraaf
# /wat-u-zegt/lezersbrieven/; 31 such articles in 14 days, 2026-11-24)
OPINION_URL = re.compile(
    r"/(opinie|columns?|commentaar|blogs?|lezersbrieven|brieven|ingezonden|wat-u-zegt|recensies?)/",
    re.IGNORECASE,
)
# A correction the outlet notes in the text itself ("rectificatie" alone is often the subject)
CORRECTION = re.compile(
    r"[^.\n]*(?:in een eerdere versie van dit (?:artikel|bericht|stuk)|"
    r"^\s*correctie\s*:|dit (?:artikel|bericht|stuk) is (?:aangepast|gecorrigeerd))[^.\n]*[.\n]?",
    re.IGNORECASE | re.MULTILINE,
)

_QUOTES = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "‚": "'",
        "‛": "'",
        "`": "'",
        "´": "'",
        "“": "'",
        "”": "'",
        "„": "'",
        "‟": "'",
        '"': "'",
        "«": "'",
        "»": "'",
        "–": "-",
        "—": "-",
        "‐": "-",
        "‑": "-",
        "…": " ... ",
        " ": " ",
    }
)
_ELLIPSIS = re.compile(r"\s*(?:\.\.\.|\[\s*\.\.\.\s*\]|\(\s*\.\.\.\s*\))\s*")
_SPACES = re.compile(r"\s+")
_EDGES = " '.,;:!?-()[]"
_REACTION_ALIASES = {
    "ja": "ja",
    "reageert": "ja",
    "weigert": "weigert",
    "weigerde": "weigert",
    "geen_commentaar": "weigert",
    "niet_bereikbaar": "niet_bereikbaar",
    "onbereikbaar": "niet_bereikbaar",
    "nee": "nee",
    "geen": "nee",
    "geen_reactie": "nee",
}


@dataclass(frozen=True, slots=True)
class ArticleText:
    """An article the analysis read, as the check needs it."""

    article_id: int
    url: str
    source_name: str
    body: str
    is_international: bool = False
    # The prompt had only the start of the text
    clipped: bool = False
    # A copy (Zelfde tekst) of which the prompt read only its own sentences
    reduced: bool = False

    @property
    def complete(self) -> bool:
        """The analysis read the whole text, so "no reaction" means none in the article."""
        return (
            not self.clipped and not self.reduced and len(self.body.strip()) >= MIN_COMPLETE_CHARS
        )


def normalize(text: str) -> str:
    """Lower case, one kind of quote and dash, an ellipsis as '...', single spaces."""
    text = unicodedata.normalize("NFC", text or "").translate(_QUOTES).lower()
    return _SPACES.sub(" ", text).strip()


def stands_in(quote: str, body: str) -> bool:
    """True when the quoted sentence stands in the text. A quote the model shortened with an
    ellipsis counts when every part (of at least MIN_QUOTE_WORDS words) stands there in order."""
    text = normalize(body)
    parts = [part.strip(_EDGES) for part in _ELLIPSIS.split(normalize(quote))]
    parts = [part for part in parts if part]
    if not parts or sum(len(part.split()) for part in parts) < MIN_QUOTE_WORDS:
        return False
    position = 0
    for part in parts:
        if len(parts) > 1 and len(part.split()) < MIN_QUOTE_WORDS:
            continue
        found = text.find(part, position)
        if found < 0:
            return False
        position = found + len(part)
    return True


def _url_key(url: str) -> str:
    """Compare URLs without scheme, www, query, fragment and trailing slash."""
    url = (url or "").strip().lower()
    url = re.sub(r"^https?://", "", url)
    url = re.sub(r"^www\.", "", url)
    url = re.split(r"[?#]", url, maxsplit=1)[0]
    return url.rstrip("/")


def _value(item: Any, name: str) -> Any:
    if isinstance(item, Mapping):
        return item.get(name)
    return getattr(item, name, None)


def _text(item: Any, name: str) -> str:
    value = _value(item, name)
    return "" if value is None else str(value).strip()


def _reaction(value: str) -> str | None:
    key = re.sub(r"[\s-]+", "_", value.strip().lower())
    return _REACTION_ALIASES.get(key)


def kind_of(article: ArticleText, given: str) -> str:
    """nieuws, opinie or verslag; an opinion rubric in the URL wins."""
    if OPINION_URL.search(article.url or ""):
        return "opinie"
    given = (given or "").strip().lower()
    return given if given in KINDS else "nieuws"


def correction_in(body: str) -> str | None:
    """The sentence in which the outlet notes a correction, or None."""
    match = CORRECTION.search(body or "")
    if not match:
        return None
    sentence = _SPACES.sub(" ", match.group(0)).strip()
    return sentence[:300] or None


def _hearings(items: Iterable[Any], article: ArticleText) -> list[dict[str, str]]:
    kept: list[dict[str, str]] = []
    answered: set[str] = set()
    pending_no: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        zin, wie = _text(item, "zin"), _text(item, "wie")
        reaction = _reaction(_text(item, "reactie"))
        reaction_sentence = _text(item, "reactie_zin")
        if not wie or reaction is None or not stands_in(zin, article.body):
            continue
        entry = {"zin": zin, "wie": wie, "door": _text(item, "door"), "reactie": reaction}
        if reaction == "nee":
            if not article.complete:
                continue
            pending_no.append(entry)
            continue
        if not stands_in(reaction_sentence, article.body):
            continue
        entry["reactie_zin"] = reaction_sentence
        key = (normalize(wie), reaction)
        if key in seen:
            continue
        seen.add(key)
        answered.add(normalize(wie))
        kept.append(entry)
    for entry in pending_no:
        # The accused answers elsewhere in the same article: not "no reaction"
        key = (normalize(entry["wie"]), "nee")
        if normalize(entry["wie"]) in answered or key in seen:
            continue
        seen.add(key)
        kept.append(entry)
    return kept[:MAX_PER_ARTICLE]


def _opinions(items: Iterable[Any], article: ArticleText) -> list[dict[str, str]]:
    kept: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        zin = _text(item, "zin")
        if not stands_in(zin, article.body) or normalize(zin) in seen:
            continue
        seen.add(normalize(zin))
        kept.append({"zin": zin, "oordeel": _text(item, "oordeel")})
    return kept[:MAX_PER_ARTICLE]


def check_standards(
    items: Sequence[Any], articles: Sequence[ArticleText]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """The findings the texts carry, one entry per article with something to show, plus counts
    (given/kept per kind) for the prompt metadata.

    ``items`` are the model's ``maatstaven`` (``ArticleStandards`` or dicts); ``articles`` the
    articles the analysis read. Every Dutch article with a correction note gets an entry too.
    """
    by_url = {_url_key(article.url): article for article in articles}
    given: dict[int, list[Any]] = {}
    for item in items or []:
        article = by_url.get(_url_key(_text(item, "article_url")))
        if article is not None:
            given.setdefault(article.article_id, []).append(item)

    counts = {"hearings_given": 0, "hearings_kept": 0, "opinions_given": 0, "opinions_kept": 0}
    result: list[dict[str, Any]] = []
    for article in articles:
        if article.is_international:
            continue
        own = given.get(article.article_id, [])
        hearings_in = [h for item in own for h in (_value(item, "wederhoor") or [])]
        opinions_in = [o for item in own for o in (_value(item, "mening_eigen_stem") or [])]
        counts["hearings_given"] += len(hearings_in)
        counts["opinions_given"] += len(opinions_in)
        kind = kind_of(article, _text(own[0], "soort") if own else "")
        hearings = _hearings(hearings_in, article) if kind == "nieuws" else []
        opinions = _opinions(opinions_in, article) if kind != "opinie" else []
        correction = correction_in(article.body)
        counts["hearings_kept"] += len(hearings)
        counts["opinions_kept"] += len(opinions)
        if not (hearings or opinions or correction):
            continue
        entry: dict[str, Any] = {
            "article_id": article.article_id,
            "article_url": article.url,
            "source": article.source_name,
            "soort": kind,
            "wederhoor": hearings,
            "mening_eigen_stem": opinions,
        }
        if correction:
            entry["rectificatie"] = correction
        result.append(entry)
    return result, counts


__all__ = [
    "ArticleText",
    "MIN_COMPLETE_CHARS",
    "check_standards",
    "correction_in",
    "kind_of",
    "normalize",
    "stands_in",
]
