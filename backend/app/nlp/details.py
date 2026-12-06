"""Welke getallen geeft een medium? (Story 14.49): numbers with what they count, read without AI.

"46 hulporganisaties", "21 tegen 18", "3 miljoen euro", "32-jarige": the hard details of a news
item, per text. Two texts have the same detail when the number and the word it counts are the
same. Years, dates, times and durations are left out: every text has them and they say little.

Pure. The label is the way the first text wrote it; no sentence of an article is kept.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable
from dataclasses import dataclass

_WORD_NUMBERS = {
    "twee": 2, "drie": 3, "vier": 4, "vijf": 5, "zes": 6, "zeven": 7, "acht": 8, "negen": 9,
    "tien": 10, "elf": 11, "twaalf": 12, "dertien": 13, "veertien": 14, "vijftien": 15,
    "zestien": 16, "zeventien": 17, "achttien": 18, "negentien": 19, "twintig": 20, "dertig": 30,
    "veertig": 40, "vijftig": 50, "zestig": 60, "zeventig": 70, "tachtig": 80, "negentig": 90,
    "honderd": 100, "duizend": 1000, "tientallen": -10, "honderden": -100, "duizenden": -1000,
}  # fmt: skip
_MULTIPLIER = {
    "duizend": "duizend",
    "miljoen": "miljoen",
    "miljard": "miljard",
    "mln": "miljoen",
    "mld": "miljard",
}
_MONTHS = {
    "januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september",
    "oktober", "november", "december", "jan", "feb", "mrt", "apr", "jun", "jul", "aug", "sep",
    "sept", "okt", "nov", "dec",
}  # fmt: skip
# What every text counts: time
_TIME_WORDS = {
    "uur", "minuten", "minuut", "seconden", "dagen", "dag", "weken", "week", "maanden", "maand",
    "jaar", "jaren", "keer", "maal", "eeuw", "decennia", "kwartier", "nachten", "ochtend", "avond",
    "graden", "x",
}  # fmt: skip
_SKIP_NOUN = {
    "van", "de", "het", "een", "en", "of", "in", "op", "tot", "tegen", "voor", "na", "is", "was",
    "zijn", "waren", "wordt", "werd", "die", "dat", "per", "à", "a", "bij", "om", "uit", "naar",
    "over", "met", "al", "nog", "ook", "niet", "meer", "minder", "andere", "ander", "nieuwe",
    "extra", "grote", "kleine", "eerste", "laatste", "jonge", "oude", "zware", "lichte",
    "nederlandse", "europese", "verschillende", "ton",
}  # fmt: skip
_TOKEN = re.compile(
    r"€|\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?|[^\W\d_][\w’'\-]*|%", re.UNICODE
)


@dataclass(frozen=True)
class Detail:
    key: str
    label: str


def _number(token: str) -> str | None:
    low = token.lower()
    if low in _WORD_NUMBERS:
        value = _WORD_NUMBERS[low]
        return low if value < 0 else str(value)
    if not token[0].isdigit():
        return None
    return (
        token.replace(".", "")
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", token)
        else token.replace(".", ",")
    )


def _small(value: str) -> bool:
    """A count up to ten without a unit."""

    return bool(re.fullmatch(r"\d+", value)) and int(value) <= 10


def read_details(text: str) -> list[Detail]:
    """The numbers of a text with what they count, in the order of the text (each once)."""

    text = html.unescape(text.replace("\\n", "\n"))
    tokens = _TOKEN.findall(text)
    found: dict[str, Detail] = {}
    n = len(tokens)
    for i, token in enumerate(tokens):
        value = _number(token)
        if value is None:
            continue
        nxt = tokens[i + 1] if i + 1 < n else ""
        nxt2 = tokens[i + 2] if i + 2 < n else ""
        low, low2 = nxt.lower(), nxt2.lower()
        previous = tokens[i - 1].lower() if i else ""
        surface = [token]
        unit: str | None = None
        if low in _MONTHS or previous in _MONTHS or low in {"uur", "u"}:
            continue
        if re.fullmatch(r"(19|20)\d\d", token) and low not in _MULTIPLIER:
            continue
        if low in _MULTIPLIER:
            value = f"{value} {_MULTIPLIER[low]}"
            surface.append(nxt)
            nxt, low = nxt2, low2
            nxt2 = tokens[i + 3] if i + 3 < n else ""
            low2 = nxt2.lower()
        if low in {"%", "procent"}:
            unit, label_unit = "%", "procent"
            surface.append(label_unit)
        elif previous == "€" or low == "euro":
            unit = "euro"
            surface = ["€", *surface] if previous == "€" else [*surface, "euro"]
        elif low.endswith("jarige") or low.endswith("jarigen"):
            unit = "jarige"
            surface.append(nxt)
        elif low == "tegen" and _number(nxt2):
            unit = f"tegen {_number(nxt2)}"
            surface += [nxt, nxt2]
        else:
            # A small count ("drie partijen", a numbered heading) is in every text and says little
            if _small(value) or nxt[:1].isupper():
                continue
            noun = nxt
            if (low in _SKIP_NOUN or (low.endswith("e") and low not in _TIME_WORDS)) and nxt2[
                :1
            ].islower():
                # "vier andere landen": the word after the adjective
                if low in {"van", "de", "het", "tot", "tegen", "en", "of", "is", "was", "in", "op"}:
                    continue
                noun = nxt2
                surface.append(nxt)
            if not noun[:1].isalpha() or noun[:1].isupper() or len(noun) < 4:
                continue
            noun_low = noun.lower()
            if noun_low in _TIME_WORDS or noun_low in _SKIP_NOUN or noun_low in _MONTHS:
                continue
            # The number is the fact: "honderd plekken" and "honderd opvangplekken" are one detail
            unit = "aantal"
            surface.append(noun)
        key = f"{value}|{unit}"
        if key not in found:
            found[key] = Detail(key, " ".join(surface).replace("€ ", "€ "))
    return list(found.values())


def event_details(
    texts: Iterable[tuple[str, str]], *, min_words: int = 120, limit: int = 14
) -> list[dict[str, object]]:
    """Per number the outlets that give it and the outlets that tell the news without it.

    ``texts``: (outlet, text) per article. Only outlets with a text of ``min_words`` words in all
    count as "without": a short text says nothing about what an outlet leaves out. A number every
    outlet has, or with one outlet in all, is no difference and is left out.
    """

    words: dict[str, int] = {}
    have: dict[str, dict[str, None]] = {}
    spellings: dict[str, dict[str, int]] = {}
    for outlet, text in texts:
        words[outlet] = words.get(outlet, 0) + len(text.split())
        for detail in read_details(text):
            counts = spellings.setdefault(detail.key, {})
            counts[detail.label.lower()] = counts.get(detail.label.lower(), 0) + 1
            have.setdefault(detail.key, {})[outlet] = None
    # The way most texts wrote it
    labels = {
        key: max(counts, key=lambda label: (counts[label], -len(label)))
        for key, counts in spellings.items()
    }
    full = [outlet for outlet, count in words.items() if count >= min_words]
    if len(full) < 2:
        return []
    rows: list[dict[str, object]] = []
    for key, outlets in have.items():
        without = [outlet for outlet in full if outlet not in outlets]
        if not without:
            continue
        rows.append({"label": labels[key], "outlets": list(outlets), "without": without})
    # What most outlets give and a few leave out comes first
    rows.sort(key=lambda row: (-len(row["outlets"]), len(row["without"]), str(row["label"])))  # type: ignore[arg-type]
    shared = [row for row in rows if len(row["outlets"]) >= 2]  # type: ignore[arg-type]
    alone = [row for row in rows if len(row["outlets"]) == 1]  # type: ignore[arg-type]
    return (shared + alone[: max(0, limit - len(shared))])[:limit]
