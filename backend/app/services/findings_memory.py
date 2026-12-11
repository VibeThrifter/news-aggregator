"""Geheugen van de analyse (Story 14.58): what an earlier analysis found stays, without AI.

Asked twice about the same articles, the model lists a different half of the claims without support
(39 pairs of the daily backups: 47 % came back, and 104 of the 112 that did not still stand in their
article's text). The new analysis stays made from scratch and its prompts do not change; afterwards
this module keeps, from the analysis it overwrites, a claim the new one does not have when:

1. its article is still in the item and the claim has an anchor sentence in that article's text;
2. no article that the earlier analysis had not read and the new one did speaks about it (a sentence
   holding half of the claim's words): the new analysis judged it with that source in view;
3. it was not left out by three analyses that read its article (``of - seen >= 3``).

Same claim = the same article and the same sentence (or the next one with a third of the words in
common), or enough shared words, so a kept claim is never a double of a new one. Counters in the
claim: ``seen`` (analyses that listed it), ``of`` (analyses that read its article), ``carried`` on
a kept one. The new analysis's own claims come first, then at most ``FINDINGS_CARRY_MAX`` kept
ones, most seen first. Only claims: authorities wait for their own gate; what is missing (coverage
gaps, missing context, questions) always comes from the newest analysis, because a new source can
fill it. Switch ``findings_memory`` in Beheer (off by default).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any
from urllib.parse import urlsplit

SWITCH_KEY = "findings_memory"
FINDINGS_CARRY_MAX = 6
ANCHOR_MIN_SHARE = 0.6  # of the claim's words in one sentence (or two in a row) of its article
SPOKEN_MIN_SHARE = 0.5  # of the claim's words in a sentence of a newly read article
MISSES_MAX = 3  # left out by this many analyses that read its article: gone
MIN_WORDS = 3  # a claim with fewer words of its own cannot be anchored
NEXT_SENTENCE_MIN_SHARED = 0.34  # claims on two sentences in a row are one when they share this

# Words that say nothing about which claim it is
STOP = frozenset(
    "de het een en van in op te dat die is zijn was werd wordt worden met voor als aan door ook "
    "niet maar om bij uit over naar dan nog wel er of tot heeft hebben had zich deze dit haar hun "
    "hij zij ze je we wat wie waar hoe kan kunnen zou zal meer geen alle alleen zoals tegen onder "
    "na tussen omdat terwijl volgens artikel artikelen bron bronnen welke".split()
)
_WORD = re.compile(r"[a-zà-ÿ0-9]{4,}")
_SENTENCE_END = re.compile(r"(?<=[.!?…])[\"'”’)\]]*\s+|\n+")


def _stem(word: str) -> str:
    """A light Dutch stem: "verdachten", "verdachte" and "verdacht" are one word."""

    if word.endswith("en") and len(word) > 5:
        return word[:-2]
    if word[-1] in "se" and len(word) > 4:
        return word[:-1]
    return word


def words(text: str | None) -> frozenset[str]:
    return frozenset(
        _stem(word) for word in _WORD.findall((text or "").lower()) if word not in STOP
    )


def similar(one: frozenset[str], other: frozenset[str]) -> bool:
    """Two claims say the same in other words (the rule of the measurement)."""

    if not one or not other:
        return False
    shared = len(one & other)
    return shared / len(one | other) >= 0.22 or shared / min(len(one), len(other)) >= 0.5


def url_key(url: Any) -> str:
    """The same address in another spelling (scheme, www, trailing slash, fragment)."""

    if not url:
        return ""
    parts = urlsplit(str(url).strip().lower())
    host = parts.netloc.removeprefix("www.")
    path = parts.path.rstrip("/")
    return f"{host}{path}?{parts.query}" if parts.query else f"{host}{path}"


@dataclass
class ArticleText:
    """One article of the news item, as the memory reads it."""

    article_id: int
    url: str
    text: str

    @cached_property
    def sentences(self) -> list[frozenset[str]]:
        return [words(part) for part in _SENTENCE_END.split(self.text or "") if part.strip()]


def anchor(
    claim: frozenset[str], article: ArticleText | None, min_share: float = ANCHOR_MIN_SHARE
) -> int | None:
    """The sentence of the article that holds most of the claim's words, when it holds at least
    ``min_share`` of them; else two sentences in a row that do (the one with most of the words);
    else None."""

    if article is None or len(claim) < MIN_WORDS:
        return None
    sentences = article.sentences
    if not sentences:
        return None
    held = [len(claim & sentence) for sentence in sentences]
    single = max(range(len(sentences)), key=lambda index: held[index])
    if held[single] / len(claim) >= min_share:
        return single
    pairs = [len(claim & (one | two)) for one, two in zip(sentences, sentences[1:], strict=False)]
    if not pairs:
        return None
    start = max(range(len(pairs)), key=lambda index: pairs[index])
    if pairs[start] / len(claim) < min_share:
        return None
    return start if held[start] >= held[start + 1] else start + 1


def claim_words(claim: Mapping[str, Any]) -> frozenset[str]:
    return words(str(claim.get("claim") or ""))


@dataclass
class Memory:
    """The claims to store and what happened to the earlier ones."""

    claims: list[dict[str, Any]]
    counts: dict[str, int] = field(default_factory=dict)


class _Item:
    """The item's articles by address, with the anchor of every claim worked out once."""

    def __init__(self, articles: Iterable[ArticleText]) -> None:
        self.by_url: dict[str, ArticleText] = {}
        for article in articles:
            self.by_url.setdefault(url_key(article.url), article)

    def article(self, claim: Mapping[str, Any]) -> ArticleText | None:
        return self.by_url.get(url_key(claim.get("article_url")))

    def anchor(self, claim: Mapping[str, Any]) -> int | None:
        return anchor(claim_words(claim), self.article(claim))

    def same(self, one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
        said, other_said = claim_words(one), claim_words(other)
        if similar(said, other_said):
            return True
        if not one.get("article_url") or url_key(one.get("article_url")) != url_key(
            other.get("article_url")
        ):
            return False
        first, second = self.anchor(one), self.anchor(other)
        if first is None or second is None:
            return False
        if first == second:
            return True
        # the next sentence: the same claim told over two sentences, not a claim beside it
        shared = len(said & other_said) / max(min(len(said), len(other_said)), 1)
        return abs(first - second) == 1 and shared >= NEXT_SENTENCE_MIN_SHARED


def _count(claim: Mapping[str, Any], key: str) -> int:
    value = claim.get(key)
    return value if isinstance(value, int) and value > 0 else 1


def remember(
    earlier: Sequence[Mapping[str, Any]] | None,
    new: Sequence[Mapping[str, Any]] | None,
    *,
    earlier_read: Iterable[int],
    new_read: Iterable[int],
    articles: Iterable[ArticleText],
    cap: int = FINDINGS_CARRY_MAX,
) -> Memory:
    """The new analysis's claims with counters, then the earlier claims it lacks that still hold.

    ``earlier``/``new``: the claims of the analysis that is overwritten and of the new one;
    ``earlier_read``/``new_read``: the article ids each read (``selected_article_ids``);
    ``articles``: the item's articles now, with their text.
    """

    item = _Item(articles)
    earlier_ids, new_ids = set(earlier_read), set(new_read)
    newly_read = [
        article
        for article in item.by_url.values()
        if article.article_id in new_ids and article.article_id not in earlier_ids
    ]
    own: list[dict[str, Any]] = []
    for claim in new or []:
        if not isinstance(claim, Mapping):
            continue
        fresh = {key: value for key, value in claim.items() if key != "carried"}
        fresh["seen"], fresh["of"] = 1, 1
        own.append(fresh)

    counts = {
        "own": len(own),
        "again": 0,
        "kept": 0,
        "article_gone": 0,
        "no_anchor": 0,
        "new_source": 0,
        "left_out": 0,
        "over_cap": 0,
    }
    kept: list[dict[str, Any]] = []
    for claim in earlier or []:
        if not isinstance(claim, Mapping) or not str(claim.get("claim") or "").strip():
            continue
        seen, of = _count(claim, "seen"), _count(claim, "of")
        match = next((mine for mine in own if item.same(claim, mine)), None)
        if match is not None:
            match["seen"] = max(match["seen"], seen + 1)
            match["of"] = max(match["of"], of + 1)
            counts["again"] += 1
            continue
        article = item.article(claim)
        if article is None:
            counts["article_gone"] += 1
            continue
        if article.article_id in new_ids:  # read and left out
            of += 1
        if item.anchor(claim) is None:
            counts["no_anchor"] += 1
            continue
        said = claim_words(claim)
        if any(
            anchor(said, other, SPOKEN_MIN_SHARE) is not None
            for other in newly_read
            if other is not article
        ):
            counts["new_source"] += 1
            continue
        if of - seen >= MISSES_MAX:
            counts["left_out"] += 1
            continue
        # the earlier list had them apart; only the same words make two of them one
        if any(similar(said, claim_words(other)) for other in kept):
            continue
        kept.append({**claim, "seen": seen, "of": of, "carried": True})

    kept.sort(key=lambda claim: -claim["seen"])
    counts["kept"] = min(len(kept), max(cap, 0))
    counts["over_cap"] = len(kept) - counts["kept"]
    return Memory(claims=own + kept[: counts["kept"]], counts=counts)


async def findings_memory_on() -> bool:
    from backend.app.services.llm_config_service import get_llm_config_service

    try:
        return await get_llm_config_service().get_bool(SWITCH_KEY, False)
    except Exception:  # noqa: BLE001 - no database (tests, scripts): off
        return False


__all__ = [
    "FINDINGS_CARRY_MAX",
    "SWITCH_KEY",
    "ArticleText",
    "Memory",
    "anchor",
    "findings_memory_on",
    "remember",
    "similar",
    "url_key",
    "words",
]
