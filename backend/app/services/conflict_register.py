"""Conflicten (Story 14.61): the register of the world's conflicts and the candidates, without AI.

The register is a file in git (``backend/app/data/conflicts.yaml``), made by hand from Wikipedia's
"List of ongoing armed conflicts" plus a few additions. The news does not decide which conflicts
exist. Here: read and check the register, read the list (wikitext of its four tables) and compare
it with the register, and find the candidate conflicts of a news item by words. Whether a
candidate belongs is a judgment about meaning that a small model makes
(``backend/app/llm/conflict_check.py``): naming a country says too little (about half of 40 items
that name Ukraine were about the war, 2026-12-15).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

REGISTER_PATH = Path(__file__).resolve().parent.parent / "data" / "conflicts.yaml"

KINDS = ("oorlog", "burgeroorlog", "opstand", "bende", "grens")
REGIONS = ("Europa", "Azië", "Afrika", "Noord-Amerika", "Zuid-Amerika", "Oceanië")
FACETS = ("gevechten", "diplomatie", "steun", "burgers", "recht", "nederland", "gevolgen", "overig")
# Countries Python's ISO tables do not know but the register uses
EXTRA_ISO = frozenset({"XK", "EH", "PS"})
MAX_LABELS = 2

# Wikipedia's four tables: section number -> class (deaths in this or last year)
LIST_SECTIONS = {3: 1, 4: 2, 5: 3, 6: 4}
_LINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")
_FLAG = re.compile(r"\{\{\s*(?:flag|flagcountry|flagu|flagicon)\s*\|\s*([^}|]+)", re.I)


class RegisterError(ValueError):
    """The register does not hold up (a duplicate id, an unknown kind, a broken pattern)."""


@dataclass(frozen=True, slots=True)
class Conflict:
    """One conflict of the register."""

    id: str
    label: str
    kind: str
    intensity: int | None
    intensity_of_row: bool
    since: int | None
    current_since: int | None
    until: int | None
    region: str
    countries: tuple[str, ...]
    involved: tuple[str, ...]
    wikipedia: str | None
    row: str | None
    fronts: tuple[str, ...]
    words: re.Pattern[str]
    goes_before: tuple[str, ...] = ()
    source: str = "wikipedia"
    position: int = 0
    ucdp: tuple[int, ...] = ()
    ucdp_land: bool = False

    @property
    def specific(self) -> bool:
        """A label that goes before broader ones (the war between Afghanistan and Pakistan)."""

        return bool(self.goes_before)


@dataclass(slots=True)
class Register:
    conflicts: dict[str, Conflict] = field(default_factory=dict)

    def __iter__(self):
        return iter(self.conflicts.values())

    def __len__(self) -> int:
        return len(self.conflicts)

    def __getitem__(self, key: str) -> Conflict:
        return self.conflicts[key]

    def __contains__(self, key: object) -> bool:
        return key in self.conflicts


def fold(text: str | None) -> str:
    """Lower case without accents (Oekraïne -> oekraine, Haïti -> haiti)."""

    decomposed = unicodedata.normalize("NFD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def _known_iso() -> frozenset[str]:
    try:
        import pycountry  # type: ignore[import-not-found]

        return frozenset(c.alpha_2 for c in pycountry.countries) | EXTRA_ISO
    except ImportError:  # pragma: no cover - pycountry is optional; then only the shape counts
        return frozenset()


def parse_register(data: Mapping[str, Any]) -> Register:
    """The register from its YAML, checked; raises ``RegisterError`` with every problem."""

    problems: list[str] = []
    known_iso = _known_iso()
    register = Register()
    raw = list(data.get("conflicten") or [])
    for n, entry in enumerate(raw):
        cid = str(entry.get("id") or "").strip()
        where = cid or f"#{n + 1}"
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", cid):
            problems.append(f"{where}: id moet kleine letters, cijfers en streepjes zijn")
        if cid in register.conflicts:
            problems.append(f"{where}: id staat er twee keer")
        kind = entry.get("soort")
        if kind not in KINDS:
            problems.append(f"{where}: onbekende soort {kind!r}")
        intensity = entry.get("klasse")
        if intensity is not None and intensity not in (1, 2, 3, 4):
            problems.append(f"{where}: klasse moet 1 tot 4 of leeg zijn")
        region = entry.get("werelddeel")
        if region not in REGIONS:
            problems.append(f"{where}: onbekend werelddeel {region!r}")
        codes = [*(entry.get("landen") or []), *(entry.get("betrokken") or [])]
        for code in codes:
            if not re.fullmatch(r"[A-Z]{2}", str(code)) or (known_iso and code not in known_iso):
                problems.append(f"{where}: onbekende landcode {code!r}")
        try:
            words = re.compile(str(entry.get("woorden") or ""))
        except re.error as exc:
            problems.append(f"{where}: woorden compileren niet ({exc})")
            words = re.compile(r"(?!)")
        if not entry.get("woorden"):
            problems.append(f"{where}: geen woorden")
        elif words.search(""):
            problems.append(f"{where}: woorden passen op een lege tekst")
        source = entry.get("bron") or "wikipedia"
        if source not in ("wikipedia", "hand"):
            problems.append(f"{where}: bron moet wikipedia of hand zijn")
        if source == "wikipedia" and intensity is None:
            problems.append(f"{where}: een conflict van de lijst heeft een klasse")
        if not entry.get("label"):
            problems.append(f"{where}: geen label")
        ucdp = entry.get("ucdp") or []
        ucdp_land = ucdp == "land"
        if ucdp_land:
            ucdp = []
            if not entry.get("landen"):
                problems.append(f"{where}: ucdp: land zonder landen")
        elif not isinstance(ucdp, list) or not all(isinstance(i, int) for i in ucdp):
            problems.append(f"{where}: ucdp moet 'land' of een lijst van UCDP-conflictnummers zijn")
            ucdp = []
        register.conflicts[cid] = Conflict(
            id=cid,
            label=str(entry.get("label") or ""),
            kind=str(kind),
            intensity=intensity,
            intensity_of_row=bool(entry.get("van_rij")),
            since=entry.get("sinds"),
            current_since=entry.get("nu"),
            until=entry.get("tot"),
            region=str(region),
            countries=tuple(entry.get("landen") or ()),
            involved=tuple(entry.get("betrokken") or ()),
            wikipedia=entry.get("wikipedia"),
            row=entry.get("rij"),
            fronts=tuple(entry.get("fronten") or ()),
            words=words,
            goes_before=tuple(entry.get("gaat_voor") or ()),
            source=source,
            position=n,
            ucdp=tuple(ucdp),
            ucdp_land=ucdp_land,
        )
    land_of: dict[str, str] = {}
    for c in register:
        for code in c.countries if c.ucdp_land else ():
            if code in land_of:
                problems.append(f"{c.id}: ucdp: land deelt {code} met {land_of[code]}")
            land_of[code] = c.id
    for c in register:
        for other in c.goes_before:
            if other not in register.conflicts or other == c.id:
                problems.append(f"{c.id}: gaat_voor wijst naar onbekend id {other!r}")
    if problems:
        raise RegisterError("; ".join(problems))
    return register


@lru_cache(maxsize=1)
def load_register(path: str | None = None) -> Register:
    with open(path or REGISTER_PATH, encoding="utf-8") as handle:
        return parse_register(yaml.safe_load(handle) or {})


# ---------------------------------------------------------------------- candidates


def item_text(
    title: str | None,
    description: str | None = None,
    headlines: Iterable[str] = (),
    names: Iterable[str] = (),
) -> str:
    """What the words are matched against: title, description, Dutch headlines and names."""

    parts = [title or "", description or "", *headlines, *names]
    return fold(" | ".join(p for p in parts if p))


def candidates(text: str, register: Register) -> list[str]:
    """The conflicts whose words occur in ``text`` (folded, see ``item_text``), register order."""

    return [c.id for c in register if c.words.search(text)]


def labels(
    belongs: Iterable[str],
    register: Register,
    size: Mapping[str, int] | None = None,
    limit: int | None = MAX_LABELS,
) -> list[str]:
    """The labels of one item from the conflicts it belongs to: a specific label takes the item
    from the broader ones it goes before, and at most ``MAX_LABELS`` stay (the specific ones
    first, then the conflict with the most items, then register order)."""

    ids = [i for i in dict.fromkeys(belongs) if i in register]
    drop = {other for i in ids for other in register[i].goes_before}
    kept = [i for i in ids if i not in drop]
    size = size or {}
    kept.sort(key=lambda i: (not register[i].specific, -size.get(i, 0), register[i].position))
    return kept if limit is None else kept[:limit]


# ---------------------------------------------------------------------- the list on Wikipedia


@dataclass(slots=True)
class ListRow:
    """One row of Wikipedia's list: its class, start year, the tree of its parts, countries."""

    intensity: int
    start: int | None
    page: str
    shown: str
    pages: list[str]
    continent: str
    countries: list[str]


def _cells(row: str) -> list[str]:
    out: list[str] = []
    current: list[str] = []
    for line in row.split("\n"):
        if line.startswith("|") and not line.startswith(("|-", "|}")):
            if current:
                out.append("\n".join(current))
            current = [line[1:]]
        elif current:
            current.append(line)
    if current:
        out.append("\n".join(current))
    return out


def _tree(cell: str) -> list[tuple[str, str]]:
    """(page, shown name) per line of the conflict cell, the row itself first."""

    out: list[tuple[str, str]] = []
    for line in cell.split("\n"):
        m = re.match(r"\s*\*+\s*(.*)", line)
        body = m.group(1) if m else line
        links = _LINK.findall(body)
        if not links:
            continue
        shown = re.sub(r"\{\{[^}]*\}\}", "", body)
        shown = _LINK.sub(lambda mm: mm.group(2) or mm.group(1), shown).strip()
        out.append((links[0][0].strip(), shown))
        out.extend((page.strip(), page.strip()) for page, _ in links[1:])
    return out


def read_list(sections: Mapping[int, str]) -> list[ListRow]:
    """The rows of the list from the wikitext of its four sections (``LIST_SECTIONS``)."""

    rows: list[ListRow] = []
    for section, intensity in LIST_SECTIONS.items():
        text = sections.get(section) or ""
        if "{|" not in text:
            continue
        table = text[text.index("{|") :]
        for raw in table.split("\n|-")[2:]:
            cells = _cells(raw)
            if len(cells) < 4:
                continue
            year = re.sub(r"[^0-9]", "", re.sub(r"style=[^|]*\|", "", cells[0]))[:4]
            tree = _tree(cells[1])
            if not tree:
                continue
            rows.append(
                ListRow(
                    intensity=intensity,
                    start=int(year) if year else None,
                    page=tree[0][0],
                    shown=tree[0][1],
                    pages=[page for page, _ in tree],
                    continent=", ".join(a for a, _ in _LINK.findall(cells[2])),
                    countries=[c.strip() for c in _FLAG.findall(cells[3])],
                )
            )
    return rows


def compare(rows: Sequence[ListRow], register: Register) -> dict[str, list[dict[str, Any]]]:
    """What changed on the list against the register. Writes nothing: the list is kept by
    volunteers and changes often, so the register changes only by hand.

    - ``new``: a row none of whose pages is a conflict or row of the register;
    - ``gone``: a conflict of the list (not by hand, not ended) whose page and row are no longer
      on it;
    - ``class``: a conflict whose row now stands in another class.
    """

    on_list: dict[str, ListRow] = {}
    for row in rows:
        for page in row.pages:
            on_list.setdefault(page, row)
        on_list.setdefault(row.page, row)
    known = {c.wikipedia for c in register} | {c.row for c in register}
    new = [
        {"rij": row.shown or row.page, "klasse": row.intensity, "sinds": row.start}
        for row in rows
        if not (set(row.pages) | {row.page}) & known
    ]
    gone: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    for c in register:
        if c.source == "hand" or c.until:
            continue
        row = on_list.get(c.row or "") or on_list.get(c.wikipedia or "")
        if row is None:
            gone.append({"id": c.id, "label": c.label, "rij": c.row})
            continue
        # A split label inherits its row's class; compare with the row the register names
        own = on_list.get(c.row or "") or row
        if c.intensity is not None and own.intensity != c.intensity:
            changed.append({"id": c.id, "label": c.label, "was": c.intensity, "nu": own.intensity})
    return {"new": new, "gone": gone, "class": changed}
