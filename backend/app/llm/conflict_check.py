"""Conflicten (Story 14.61): the LLM says which candidate news items belong to one conflict
(step ``conflict_check``, Haiku by default).

One kind of call: one conflict, a numbered list of news items (their analysis title and at most
three Dutch headlines), the answer per number. The form of the atlas's join check (``join_prompt``
in ``atlas_check.py``, blind 34 of 34). With ``facets`` the answer also gives the kind of piece
(gevechten, diplomatie, ...), which is shown only after its own gate (Stap 0).

What comes back is checked here: every number exactly once, a known kind of piece. An answer that
fails the check is not used; nothing is written and a later round asks again.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, Field

from backend.app.services.conflict_register import FACETS, Conflict

BATCH = 40
MAX_EXAMPLES = 8
MAX_HEADLINES = 3

COUNTRY_NL = {
    "UA": "Oekraïne",
    "RU": "Rusland",
    "BY": "Wit-Rusland",
    "KP": "Noord-Korea",
    "KR": "Zuid-Korea",
    "PS": "Palestijnse gebieden",
    "IL": "Israël",
    "LB": "Libanon",
    "IR": "Iran",
    "US": "Verenigde Staten",
    "IQ": "Irak",
    "JO": "Jordanië",
    "SA": "Saoedi-Arabië",
    "KW": "Koeweit",
    "BH": "Bahrein",
    "QA": "Qatar",
    "AE": "Verenigde Arabische Emiraten",
    "OM": "Oman",
    "SY": "Syrië",
    "YE": "Jemen",
    "SD": "Sudan",
    "SS": "Zuid-Sudan",
    "TD": "Tsjaad",
    "EG": "Egypte",
    "LY": "Libië",
    "ET": "Ethiopië",
    "CF": "Centraal-Afrikaanse Republiek",
    "MM": "Myanmar",
    "IN": "India",
    "BD": "Bangladesh",
    "TH": "Thailand",
    "CN": "China",
    "CD": "Congo (DRC)",
    "RW": "Rwanda",
    "UG": "Oeganda",
    "BI": "Burundi",
    "SO": "Somalië",
    "KE": "Kenia",
    "ML": "Mali",
    "BF": "Burkina Faso",
    "NE": "Niger",
    "BJ": "Benin",
    "DZ": "Algerije",
    "CM": "Kameroen",
    "CI": "Ivoorkust",
    "MX": "Mexico",
    "GT": "Guatemala",
    "HN": "Honduras",
    "SV": "El Salvador",
    "BZ": "Belize",
    "NI": "Nicaragua",
    "TR": "Turkije",
    "AF": "Afghanistan",
    "PK": "Pakistan",
    "TJ": "Tadzjikistan",
    "ER": "Eritrea",
    "NG": "Nigeria",
    "CO": "Colombia",
    "VE": "Venezuela",
    "EC": "Ecuador",
    "HT": "Haïti",
    "PH": "Filipijnen",
    "ID": "Indonesië",
    "PG": "Papoea-Nieuw-Guinea",
    "BR": "Brazilië",
    "JM": "Jamaica",
    "MZ": "Mozambique",
    "TZ": "Tanzania",
    "AO": "Angola",
    "AM": "Armenië",
    "AZ": "Azerbeidzjan",
    "EH": "Westelijke Sahara",
    "MA": "Marokko",
    "GE": "Georgië",
    "GH": "Ghana",
    "SN": "Senegal",
    "GM": "Gambia",
    "MY": "Maleisië",
    "LA": "Laos",
    "PE": "Peru",
    "PY": "Paraguay",
    "LK": "Sri Lanka",
    "TW": "Taiwan",
    "XK": "Kosovo",
    "RS": "Servië",
    "BT": "Bhutan",
}

FACET_NL = {
    "gevechten": "gevechten, aanvallen, aanslagen, militaire acties",
    "diplomatie": "onderhandelingen, toppen, bestanden, vredesplannen, verklaringen van regeringen",
    "steun": "wapens, militaire of financiële steun, sancties",
    "burgers": "slachtoffers onder burgers, vluchtelingen, humanitaire hulp",
    "recht": "rechtszaken, onderzoeken, oorlogsmisdaden, internationale hoven",
    "nederland": (
        "wat Nederland of Nederlanders doen of merken (kabinet, Kamer, demonstraties hier)"
    ),
    "gevolgen": (
        "gevolgen elders die het bericht zelf aan het conflict koppelt (energie, economie)"
    ),
    "overig": "past in geen van de andere",
}

_RULE = (
    "Een bericht hoort bij het conflict als het over het conflict gaat, met alles eromheen: "
    "gevechten en aanvallen, onderhandelingen en bestanden, sancties, wapens en steun, "
    "vluchtelingen en slachtoffers, rechtszaken erover, gevolgen die het bericht zelf aan het "
    "conflict koppelt (energieprijzen door de oorlog) en reacties in Nederland. Een bericht "
    "hoort er niet bij als het alleen hetzelfde land, dezelfde persoon of dezelfde partij "
    "noemt in ander nieuws (binnenlandse politiek, sport, economie, een ramp, een misdaad), "
    "of als het een jaaroverzicht, nieuwsoverzicht van de dag of beursbericht is."
)


class ItemVerdict(BaseModel):
    nr: int
    hoort: bool
    soort: str | None = None


class ConflictCheck(BaseModel):
    """The model's verdict on a numbered list of items for one conflict."""

    oordeel: list[ItemVerdict] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class CheckItem:
    """What the model sees of one news item."""

    title: str
    headlines: tuple[str, ...] = ()


def countries_nl(codes: Sequence[str]) -> str:
    return ", ".join(COUNTRY_NL.get(c, c) for c in codes)


def _describe(conflict: Conflict) -> str:
    lines = [f"Conflict: {conflict.label}"]
    if conflict.countries:
        lines.append(f"Waar: {countries_nl(conflict.countries)}")
    if conflict.involved:
        lines.append(f"Ook betrokken: {countries_nl(conflict.involved)}")
    if conflict.fronts:
        lines.append("Fronten: " + ", ".join(conflict.fronts))
    return "\n".join(lines)


def _item_block(n: int, item: CheckItem) -> str:
    out = [f"{n}. {item.title}"]
    seen = {item.title.strip().lower()}
    for h in item.headlines:
        key = h.strip().lower()
        if key and key not in seen and len(out) <= MAX_HEADLINES:
            out.append(f"   - {h.strip()}")
            seen.add(key)
    return "\n".join(out)


def conflict_prompt(
    conflict: Conflict,
    examples: Sequence[str],
    items: Sequence[CheckItem],
    *,
    facets: bool = False,
) -> str:
    """Ask, per numbered item, whether it is about ``conflict`` (and with ``facets`` its kind)."""

    parts = [
        "Hieronder staan Nederlandse nieuwsberichten die een computer bij een conflict heeft "
        "gezocht omdat ze een woord ervan noemen. Zeg per bericht of het over dat conflict gaat.",
        _describe(conflict),
    ]
    if examples:
        parts.append(
            "Berichten die er al bij horen:\n"
            + "\n".join(f"- {t}" for t in list(examples)[:MAX_EXAMPLES])
        )
    parts.append(_RULE)
    if facets:
        parts.append(
            "Geef bij elk bericht dat erbij hoort ook de soort (`soort`), één van:\n"
            + "\n".join(f"- {k}: {v}" for k, v in FACET_NL.items())
        )
        shape = (
            '{"oordeel": [{"nr": 1, "hoort": true, "soort": "gevechten"}, '
            '{"nr": 2, "hoort": false}]}'
        )
    else:
        shape = '{"oordeel": [{"nr": 1, "hoort": true}, {"nr": 2, "hoort": false}]}'
    parts.append(
        "Elk bericht staat onder een nummer, met de koppen die kranten erboven zetten op de regels "
        "eronder. Geef elk nummer precies één keer. Antwoord alleen met JSON in deze vorm: " + shape
    )
    parts.append("Berichten:\n" + "\n".join(_item_block(n, it) for n, it in enumerate(items, 1)))
    return "\n\n".join(parts)


def checked(
    answer: ConflictCheck, count: int, *, facets: bool = False
) -> dict[int, tuple[bool, str | None]] | None:
    """Per number (1-based) the verdict and the kind of piece, or None when the answer does not
    hold up: a number missing, given twice or outside the list, or an unknown kind."""

    out: dict[int, tuple[bool, str | None]] = {}
    for v in answer.oordeel:
        if v.nr < 1 or v.nr > count or v.nr in out:
            return None
        facet = None
        if facets and v.hoort:
            facet = (v.soort or "").strip().lower() or None
            if facet not in FACETS:
                return None
        out[v.nr] = (bool(v.hoort), facet)
    if len(out) != count:
        return None
    return out
