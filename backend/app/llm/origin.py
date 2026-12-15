"""De oorsprong van een nieuwsitem (Story 14.59): one field of the factual analysis, checked here.

With the switch ``origin_in_analysis`` the factual prompt asks how the news came out, as an article
says it (``templates/origin_block.txt``): who, how (one of ``HOW``), the literal sentence and the
article's address. Before it is stored the backend checks without AI that the sentence stands in
that article (at least ``MIN_SHARE`` of its words in one sentence, or in two in a row) and stores
the article's own sentence. Anything that does not hold gives no origin, with the reason; it never
fails an analysis.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.app.nlp.voices import split_sentences
from backend.app.services.findings_memory import url_key, words

ORIGIN_KEY = "origin_in_analysis"
BLOCK = (Path(__file__).parent / "templates" / "origin_block.txt").read_text(encoding="utf-8")

HOW = (
    "aankondiging",
    "persconferentie",
    "persbericht",
    "bericht op sociale media",
    "zitting of uitspraak",
    "debat of stemming",
    "rapport of cijfers",
    "eigen onderzoek van een medium",
    "uitzending of interview",
    "openbare gebeurtenis",
    "anonieme bronnen",
)
# Of the sentence's own words this share must stand in one sentence of the article
MIN_SHARE = 0.8
MIN_WORDS = 4
FIELD_CHARS = 200
SENTENCE_CHARS = 400


@dataclass(frozen=True)
class OriginArticle:
    url: str
    text: str


def _clean(value: Any, limit: int = FIELD_CHARS) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _how(value: Any) -> str | None:
    text = _clean(value).lower()
    if text in HOW:
        return text
    # "persbericht." or "Persconferentie" in other spelling; never a kind that is not in the list
    for how in HOW:
        if re.sub(r"[^a-z ]", "", text) == how:
            return how
    return None


def find_sentence(sentence: str, text: str) -> str | None:
    """The article's own sentence (or two in a row) that holds the given sentence."""

    wanted = words(sentence)
    if len(wanted) < MIN_WORDS:
        return None
    parts = [part for _offset, part in split_sentences((text or "").replace("\\n", "\n"))]
    best: tuple[float, str] | None = None
    for i, part in enumerate(parts):
        for chunk in (part, " ".join(parts[i : i + 2])):
            share = len(wanted & words(chunk)) / len(wanted)
            if share >= MIN_SHARE and (
                best is None or share > best[0] or (share == best[0] and len(chunk) < len(best[1]))
            ):
                best = (share, chunk)
    return " ".join(best[1].split())[:SENTENCE_CHARS] if best else None


def check_origin(
    raw: Any, articles: Iterable[OriginArticle]
) -> tuple[dict[str, Any] | None, str | None]:
    """(origin to store, None) or (None, reason): null, a field missing, the article not in this
    news, the sentence not in its text, a kind of origin outside the list."""

    if raw is None:
        return None, "null"
    if not isinstance(raw, Mapping):
        return None, "geen object"
    who = _clean(raw.get("wie"))
    how = _how(raw.get("hoe"))
    sentence = _clean(raw.get("zin"), SENTENCE_CHARS)
    url = _clean(raw.get("article_url"), 1000)
    if not how:
        return None, "hoe niet in de lijst"
    if not who and how != "openbare gebeurtenis":
        return None, "wie ontbreekt"
    if not sentence or not url:
        return None, "zin of artikel ontbreekt"
    key = url_key(url)
    article = next((a for a in articles if url_key(a.url) == key), None)
    if article is None:
        return None, "artikel niet in dit nieuws"
    own = find_sentence(sentence, article.text)
    if own is None:
        return None, "zin staat niet in het artikel"
    earlier = _clean(raw.get("eerder_bij")) or None
    if earlier and earlier.lower() in {"null", "none", "geen", "onbekend"}:
        earlier = None
    origin: dict[str, Any] = {"wie": who, "hoe": how, "zin": own, "article_url": article.url}
    if earlier:
        origin["eerder_bij"] = earlier
    return origin, None


async def origin_on() -> bool:
    from backend.app.services.llm_config_service import get_llm_config_service

    try:
        return await get_llm_config_service().get_bool(ORIGIN_KEY, False)
    except Exception:  # no database (tests, scripts)
        return False


def with_origin_block(prompt: str) -> str:
    return f"{prompt.rstrip()}\n\n{BLOCK.strip()}\n"
