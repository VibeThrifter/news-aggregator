"""Conflicten (Story 14.61): what the pages say about a conflict apart from our news, kept current.

Two sources, no AI, once a week (job Conflict Sources):

- Wikipedia's "List of ongoing armed conflicts": the class of every conflict of the register (deaths
  in this or last year, four steps) is taken over from the list (``list_classes``); a row the
  register does not know and a conflict that left the list are reported in Beheer, never added or
  ended by themselves (a name and the choice to split a row are a person's).
- UCDP (Uppsala Conflict Data Program, CC BY 4.0, free downloads, no key): the deaths per month.
  The last whole year comes from the final dataset (GED, ``ged<yy>1-csv.zip``: version 26.1 holds
  1989-2025), the months after it from the monthly candidate files (``GEDEvent_v<yy>_0_<m>.csv``,
  about a month behind, preliminary). Every death of UCDP belongs to a UCDP conflict
  (``conflict_new_id``); a conflict of the register names its UCDP conflicts in ``ucdp`` in the
  register, and its deaths are the events of those conflicts in the countries the register names
  for it (``landen`` and ``betrokken``): "IS - Civilians" is one UCDP conflict in Congo and Niger.
  ``ucdp: land`` takes all organised violence of its countries (UCDP's preliminary months put new
  violence under a placeholder per country, "XXX475" in Nigeria, so numbers alone would miss it),
  except what another conflict counts by number there. A conflict without ``ucdp`` shows no
  deaths. A UCDP conflict with deaths in a country of the
  register that no conflict names is reported in Beheer.

The aggregates are kept locally (table ``ucdp_months``, migration 045); the conflicts get their
months in ``conflicts.deaths`` (published).
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.logging import get_logger
from backend.app.services.conflict_register import (
    ListRow,
    Register,
    compare,
    load_register,
    read_list,
)

logger = get_logger(__name__)

STATE_PATH = "data/conflict_sources_state.json"
USER_AGENT = "news-aggregator/1.0"
CHECK_DAYS = 7
UCDP_BASE = "https://ucdp.uu.se/downloads"
WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKI_PAGE = "List of ongoing armed conflicts"
# A UCDP conflict with fewer deaths than this in a year is not worth a line in Beheer
UNMAPPED_MIN_DEATHS = 25
# The newest candidate months are re-read every check (UCDP may republish them)
REFRESH_MONTHS = 2

# Gleditsch-Ward country codes as UCDP uses them (``country_id``) for the register's ISO codes.
# Gaza and the West Bank are Israel (666) at UCDP, Western Sahara is Morocco (600).
GW = {
    "AE": 696, "AF": 700, "AM": 371, "AO": 540, "AZ": 373, "BD": 771, "BF": 439, "BH": 692,
    "BI": 516,
    "BJ": 434, "BR": 140, "BT": 760, "BY": 370, "BZ": 80, "CD": 490, "CF": 482, "CI": 437,
    "CM": 471, "CN": 710, "CO": 100, "DZ": 615, "EC": 130, "EG": 651, "EH": 600, "ER": 531,
    "ET": 530, "GE": 372, "GH": 452, "GM": 420, "GT": 90, "HN": 91, "HT": 41, "ID": 850,
    "IL": 666, "IN": 750, "IQ": 645, "IR": 630, "JM": 51, "JO": 663, "KE": 501, "KP": 731,
    "KR": 732, "KW": 690, "LA": 812, "LB": 660, "LK": 780, "LY": 620, "MA": 600, "ML": 432,
    "MM": 775, "MX": 70, "MY": 820, "MZ": 541, "NE": 436, "NG": 475, "NI": 93, "OM": 698,
    "PE": 135, "PG": 910, "PH": 840, "PK": 770, "PS": 666, "PY": 150, "QA": 694, "RS": 345,
    "RU": 365, "RW": 517, "SA": 670, "SD": 625, "SN": 433, "SO": 520, "SS": 626, "SV": 92,
    "SY": 652, "TD": 483, "TH": 800, "TJ": 702, "TR": 640, "TW": 713, "TZ": 510, "UA": 369,
    "UG": 500, "US": 2, "VE": 101, "XK": 347, "YE": 678,
}  # fmt: skip

Key = tuple[str, int, int, str, int]  # month, country_id, conflict_new_id, conflict_name, violence


def _read_state() -> dict[str, Any]:
    try:
        with open(STATE_PATH, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def _write_state(state: Mapping[str, Any]) -> None:
    try:
        with open(STATE_PATH, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=1)
    except OSError as exc:
        logger.warning("conflict_sources_state_not_saved", error=str(exc))


def live_classes() -> dict[str, int]:
    """The classes the last check of Wikipedia's list found (``sync_register`` uses them)."""

    classes = (_read_state().get("list") or {}).get("classes") or {}
    return {k: int(v) for k, v in classes.items() if v in (1, 2, 3, 4)}


def _due(stamp: str | None, now: datetime, days: int = CHECK_DAYS) -> bool:
    if not stamp:
        return True
    try:
        return now - datetime.fromisoformat(stamp) >= timedelta(days=days)
    except ValueError:
        return True


# ---------------------------------------------------------------------- Wikipedia


def list_classes(rows: Sequence[ListRow], register: Register) -> dict[str, int]:
    """Per conflict of the list (not by hand, not ended) the class of the row the register names,
    like ``compare`` does (a split label has its row's class)."""

    on_list: dict[str, ListRow] = {}
    for row in rows:
        for page in row.pages:
            on_list.setdefault(page, row)
        on_list.setdefault(row.page, row)
    out: dict[str, int] = {}
    for c in register:
        if c.source == "hand" or c.until:
            continue
        row = on_list.get(c.row or "") or on_list.get(c.wikipedia or "")
        if row is not None:
            out[c.id] = row.intensity
    return out


async def fetch_list_sections(client: httpx.AsyncClient) -> dict[int, str]:
    """The wikitext of the list's four class sections."""

    sections: dict[int, str] = {}
    for section in (3, 4, 5, 6):
        response = await client.get(
            WIKI_API,
            params={
                "action": "parse",
                "page": WIKI_PAGE,
                "prop": "wikitext",
                "section": section,
                "format": "json",
            },
        )
        response.raise_for_status()
        sections[section] = response.json()["parse"]["wikitext"]["*"]
    return sections


# ---------------------------------------------------------------------- UCDP files


def candidate_url(year: int, month: int) -> str:
    return f"{UCDP_BASE}/candidateged/GEDEvent_v{year % 100:02d}_0_{month}.csv"


def ged_url(release_year: int) -> str:
    """The final GED released in ``release_year`` (26.1 in 2026) covers up to the year before."""

    return f"{UCDP_BASE}/ged/ged{release_year % 100:02d}1-csv.zip"


def month_key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def window(today: date) -> list[str]:
    """The months kept: from January of last year up to last month."""

    out = []
    year, month = today.year - 1, 1
    while (year, month) < (today.year, today.month):
        out.append(month_key(year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def aggregate(rows: Iterable[Mapping[str, str]], months: set[str]) -> dict[Key, list[int]]:
    """Deaths (``best``) and events per month, country, UCDP conflict and kind of violence, for
    the events whose end falls in ``months`` (a monthly file also holds a few of the next)."""

    out: dict[Key, list[int]] = defaultdict(lambda: [0, 0])
    for row in rows:
        month = (row.get("date_end") or "")[:7]
        if month not in months:
            continue
        try:
            key = (
                month,
                int(row["country_id"]),
                int(row["conflict_new_id"]),
                (row.get("conflict_name") or "").strip(),
                int(row["type_of_violence"]),
            )
            deaths = int(float(row.get("best") or 0))
        except (KeyError, TypeError, ValueError):
            continue
        out[key][0] += deaths
        out[key][1] += 1
    return dict(out)


def csv_rows(data: bytes) -> Iterator[dict[str, str]]:
    """The rows of a CSV file or of the one CSV in a zip."""

    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            name = next(n for n in archive.namelist() if n.lower().endswith(".csv"))
            with archive.open(name) as handle:
                yield from csv.DictReader(io.TextIOWrapper(handle, encoding="utf-8-sig"))
        return
    yield from csv.DictReader(io.StringIO(data.decode("utf-8-sig")))


# ---------------------------------------------------------------------- deaths per conflict


@dataclass(frozen=True, slots=True)
class UcdpRow:
    month: str
    country_id: int
    conflict_id: int
    conflict_name: str
    violence: int
    deaths: int
    events: int


def _countries(conflict) -> set[int]:
    return {GW[c] for c in (*conflict.countries, *conflict.involved) if c in GW}


def _fought(conflict) -> set[int]:
    return {GW[c] for c in conflict.countries if c in GW}


def claims(register: Register) -> dict[tuple[int, int], str]:
    """(UCDP conflict, country) -> the conflict of the register that counts it by number."""

    out: dict[tuple[int, int], str] = {}
    for c in register:
        for i in c.ucdp:
            for gw in _countries(c):
                out.setdefault((i, gw), c.id)
    return out


def owner(row: UcdpRow, register: Register, claimed: Mapping[tuple[int, int], str]) -> str | None:
    """The conflict of the register a UCDP row counts for: the one that names its number there,
    else the one that takes all violence of its country (``ucdp: land``), else none."""

    by_number = claimed.get((row.conflict_id, row.country_id))
    if by_number:
        return by_number
    for c in register:
        if c.ucdp_land and row.country_id in _fought(c):
            return c.id
    return None


def deaths_by_conflict(rows: Iterable[UcdpRow], register: Register) -> dict[str, dict[str, Any]]:
    """Per conflict of the register with ``ucdp``: the deaths per month and the UCDP names
    counted (most deaths first). Every UCDP row counts for at most one conflict (``owner``)."""

    claimed = claims(register)
    months: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    names: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rows:
        cid = owner(r, register, claimed)
        if cid is None:
            continue
        months[cid][r.month] += r.deaths
        names[cid][r.conflict_name] += r.deaths
    return {
        c.id: {
            "months": dict(sorted(months[c.id].items())),
            "names": [n for n, _ in sorted(names[c.id].items(), key=lambda kv: -kv[1])],
        }
        for c in register
        if c.ucdp or c.ucdp_land
    }


def unmapped(
    rows: Iterable[UcdpRow], register: Register, min_deaths: int = UNMAPPED_MIN_DEATHS
) -> list[dict[str, Any]]:
    """UCDP conflicts with at least ``min_deaths`` deaths in one year in a country where a conflict
    of the register is fought (``landen``) that no conflict of the register counts there."""

    claimed = claims(register)
    fought = {gw for c in register for gw in _fought(c)}
    names = {gw: code for code, gw in GW.items()}
    per: dict[tuple[int, str, int, str], int] = defaultdict(int)
    for r in rows:
        if r.country_id in fought and owner(r, register, claimed) is None:
            per[(r.conflict_id, r.conflict_name, r.country_id, r.month[:4])] += r.deaths
    best: dict[tuple[int, int], dict[str, Any]] = {}
    for (cid, name, country, year), deaths in per.items():
        if deaths < min_deaths:
            continue
        key = (cid, country)
        if key not in best or deaths > best[key]["deaths"]:
            best[key] = {
                "ucdp": cid,
                "name": name,
                "country": names.get(country, str(country)),
                "year": year,
                "deaths": deaths,
            }
    return sorted(best.values(), key=lambda v: -v["deaths"])


def source_line(files: Iterable[str]) -> str:
    """ "UCDP GED 26.1, Candidate 26.0.1–26.0.10" from the file names the numbers come from."""

    ged: list[str] = []
    monthly: list[tuple[int, int]] = []
    for name in files:
        if m := re.fullmatch(r"ged(\d\d)(\d)-csv\.zip", name):
            ged.append(f"{m.group(1)}.{m.group(2)}")
        elif m := re.fullmatch(r"GEDEvent_v(\d\d)_0_(\d+)\.csv", name):
            monthly.append((int(m.group(1)), int(m.group(2))))
    parts = [f"GED {v}" for v in sorted(ged)]
    if monthly:
        monthly.sort()
        first, last = monthly[0], monthly[-1]
        parts.append(
            f"Candidate {first[0]}.0.{first[1]}"
            + (f"–{last[0]}.0.{last[1]}" if last != first else "")
        )
    return "UCDP " + ", ".join(parts) if parts else "UCDP"


# ---------------------------------------------------------------------- the service


SessionFactory = Any


def _default_session_factory() -> AbstractAsyncContextManager[AsyncSession]:
    from backend.app.db.session import get_sessionmaker

    return get_sessionmaker()()


class ConflictSourcesService:
    """The weekly check of Wikipedia's list and UCDP's deaths."""

    def __init__(
        self,
        session_factory: SessionFactory | None = None,
        register: Register | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._session = session_factory or _default_session_factory
        self._register = register
        self._client = client

    @property
    def register(self) -> Register:
        return self._register or load_register()

    def _http(self) -> httpx.AsyncClient:
        return self._client or httpx.AsyncClient(
            timeout=120, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        )

    async def run(self, *, force: bool = False, today: date | None = None) -> dict[str, Any]:
        """Check what is due (or everything with ``force``), then put it in ``conflicts``."""

        now = datetime.now(timezone.utc)
        today = today or now.date()
        state = _read_state()
        result: dict[str, Any] = {}
        client = self._http()
        try:
            if force or _due((state.get("list") or {}).get("checked_at"), now):
                result["list"] = await self._check_list(client, state, now)
            if force or _due((state.get("ucdp") or {}).get("checked_at"), now):
                result["ucdp"] = await self._check_ucdp(client, state, now, today)
        finally:
            if self._client is None:
                await client.aclose()
        _write_state(state)
        if result:
            result["conflicts"] = await self.apply()
        return result

    async def _check_list(
        self, client: httpx.AsyncClient, state: dict[str, Any], now: datetime
    ) -> dict[str, Any]:
        try:
            rows = read_list(await fetch_list_sections(client))
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            logger.warning("conflict_list_unreachable", error=str(exc))
            return {"error": str(exc) or type(exc).__name__}
        if len(rows) < 20:  # the page changed shape: keep the classes we had
            logger.warning("conflict_list_too_short", rows=len(rows))
            return {"error": f"maar {len(rows)} rijen gelezen"}
        changes = compare(rows, self.register)
        state["list"] = {
            "checked_at": now.isoformat(),
            "rows": len(rows),
            "classes": list_classes(rows, self.register),
            **changes,
        }
        return {"rows": len(rows), **{k: len(v) for k, v in changes.items()}}

    async def _download(
        self, client: httpx.AsyncClient, url: str, seen: dict[str, str]
    ) -> bytes | None:
        """The file, or None when it is not there (yet) or unchanged since ``seen[url]``."""

        headers = {"If-None-Match": seen[url]} if url in seen else {}
        response = await client.get(url, headers=headers)
        if response.status_code in (304, 404):
            return None
        response.raise_for_status()
        etag = response.headers.get("etag")
        if etag:
            seen[url] = etag
        return response.content

    async def _check_ucdp(
        self, client: httpx.AsyncClient, state: dict[str, Any], now: datetime, today: date
    ) -> dict[str, Any]:
        ucdp = state.setdefault("ucdp", {})
        seen: dict[str, str] = ucdp.setdefault("etags", {})
        done: dict[str, str] = ucdp.setdefault("months", {})  # month -> its source
        months = window(today)
        # The final dataset: the newest release that is there covers up to the year before it
        ged_years: set[str] = set()
        for release in (today.year, today.year - 1):
            url = ged_url(release)
            covered = {m for m in months if int(m[:4]) <= release - 1}
            if not covered:
                continue
            if all(done.get(m) == url for m in covered):
                ged_years = {m[:4] for m in covered}
                break
            try:
                data = await self._download(client, url, {})
            except httpx.HTTPError as exc:
                return {"error": f"{url}: {exc}"}
            if data is None:
                continue
            counts = aggregate(csv_rows(data), covered)
            await self._store(counts, covered, url)
            for m in covered:
                done[m] = url
            ged_years = {m[:4] for m in covered}
            break
        read = 0
        recent = set(months[-REFRESH_MONTHS:])
        for m in months:
            if m[:4] in ged_years:
                continue
            url = candidate_url(int(m[:4]), int(m[5:]))
            if done.get(m) == url and m not in recent:
                continue
            try:
                data = await self._download(client, url, seen if done.get(m) == url else {})
            except httpx.HTTPError as exc:
                logger.warning("ucdp_download_failed", url=url, error=str(exc))
                continue
            if data is None:
                continue
            await self._store(aggregate(csv_rows(data), {m}), {m}, url)
            done[m] = url
            read += 1
        for m in list(done):
            if m not in months:
                done.pop(m)
        ucdp["checked_at"] = now.isoformat()
        ucdp["until"] = max(done) if done else None
        return {"months": len(done), "read": read, "until": ucdp["until"]}

    async def _store(self, counts: Mapping[Key, list[int]], months: set[str], url: str) -> None:
        async with self._session() as session:
            await session.execute(
                text("delete from ucdp_months where month = any(:months)"),
                {"months": sorted(months)},
            )
            rows = [
                {
                    "month": k[0],
                    "country_id": k[1],
                    "conflict_id": k[2],
                    "conflict_name": k[3],
                    "violence": k[4],
                    "deaths": v[0],
                    "events": v[1],
                    "source": url.rsplit("/", 1)[-1],
                }
                for k, v in counts.items()
            ]
            for start in range(0, len(rows), 1000):
                await session.execute(
                    text(
                        "insert into ucdp_months (month, country_id, conflict_id, conflict_name,"
                        " violence, deaths, events, source) values (:month, :country_id,"
                        " :conflict_id, :conflict_name, :violence, :deaths, :events, :source)"
                    ),
                    rows[start : start + 1000],
                )
            await session.commit()

    async def rows(self) -> list[UcdpRow]:
        async with self._session() as session:
            result = await session.execute(
                text(
                    "select month, country_id, conflict_id, conflict_name, violence,"
                    " sum(deaths), sum(events) from ucdp_months"
                    " group by month, country_id, conflict_id, conflict_name, violence"
                )
            )
            return [UcdpRow(*r[:5], int(r[5]), int(r[6])) for r in result.all()]

    async def apply(self) -> dict[str, Any]:
        """The live classes (through ``sync_register``) and the deaths into ``conflicts``."""

        from backend.app.services.event_conflicts import get_event_conflicts_service

        synced = await get_event_conflicts_service().sync_register()
        rows = await self.rows()
        per = deaths_by_conflict(rows, self.register)
        sources = source_line(await self._sources())
        until = max((r.month for r in rows), default=None)
        changed = 0
        async with self._session() as session:
            current = {
                cid: (deaths, names, until_, source)
                for cid, deaths, names, until_, source in (
                    await session.execute(
                        text(
                            "select id, deaths, deaths_names, deaths_until, deaths_source"
                            " from conflicts"
                        )
                    )
                ).all()
            }
            for c in self.register:
                got = per.get(c.id)
                months = got["months"] if got and any(got["months"].values()) else {}
                names = got["names"][:5] if months else []
                value = (
                    months,
                    names,
                    until if months else None,
                    sources if months else None,
                )
                if current.get(c.id) == value:
                    continue
                await session.execute(
                    text(
                        "update conflicts set deaths = cast(:deaths as jsonb),"
                        " deaths_names = cast(:names as jsonb), deaths_until = :until,"
                        " deaths_source = :source, computed_at = now() where id = :id"
                    ),
                    {
                        "deaths": json.dumps(months),
                        "names": json.dumps(names, ensure_ascii=False),
                        "until": value[2],
                        "source": value[3],
                        "id": c.id,
                    },
                )
                changed += 1
            await session.commit()
        return {**synced, "deaths_changed": changed}

    async def _sources(self) -> list[str]:
        async with self._session() as session:
            return [
                r[0]
                for r in (
                    await session.execute(text("select distinct source from ucdp_months"))
                ).all()
            ]

    async def status(self) -> dict[str, Any]:
        state = _read_state()
        listed = state.get("list") or {}
        ucdp = state.get("ucdp") or {}
        try:
            rows = await self.rows()
        except Exception:  # noqa: BLE001 - before migration 045 the table is not there
            rows = []
        missing = unmapped(rows, self.register) if rows else []
        return {
            "list": {
                "checked_at": listed.get("checked_at"),
                "rows": listed.get("rows"),
                "new": listed.get("new") or [],
                "gone": listed.get("gone") or [],
                "class": listed.get("class") or [],
            },
            "ucdp": {
                "checked_at": ucdp.get("checked_at"),
                "until": ucdp.get("until"),
                "months": len(ucdp.get("months") or {}),
                "with_deaths": sum(1 for c in self.register if c.ucdp or c.ucdp_land),
                "unmapped": missing[:20],
            },
        }


_service: ConflictSourcesService | None = None


def get_conflict_sources_service() -> ConflictSourcesService:
    global _service
    if _service is None:
        _service = ConflictSourcesService()
    return _service


__all__ = [
    "GW",
    "ConflictSourcesService",
    "UcdpRow",
    "aggregate",
    "candidate_url",
    "csv_rows",
    "deaths_by_conflict",
    "get_conflict_sources_service",
    "ged_url",
    "list_classes",
    "source_line",
    "live_classes",
    "unmapped",
    "window",
]
