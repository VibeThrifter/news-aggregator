"""Conflicten (Story 14.61): every news item about a conflict of the register carries its label.

Candidates come without AI (the register's words in title, description, Dutch headlines and
names; ``conflict_register.py``); a small model (step ``conflict_check``, Haiku by default) says per
conflict which candidates belong (``backend/app/llm/conflict_check.py``). Every pair is asked once
(``event_conflict_checks``, local). A specific label takes the item from the broader one, and an
item keeps at most two. A row set by hand always stays.

Writes ``conflicts`` (the register with its counts, the news per week, the kinds of piece and the
topics of Onderwerpen inside it) and ``event_conflicts`` (one row per item and conflict), both
published. Off while the switch ``conflicts`` is off: nothing is asked, what stands stays.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.logging import get_logger
from backend.app.services.conflict_register import (
    MAX_LABELS,
    Conflict,
    Register,
    candidates,
    item_text,
    labels,
    load_register,
)

logger = get_logger(__name__).bind(component="EventConflicts")

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
CHECK_PARALLEL = 2
SINCE = datetime(2025, 10, 1, tzinfo=timezone.utc)  # older items have a wrong date (79)
RECENT_DAYS = 30
TOPIC_SHARE = 0.5  # a topic of Onderwerpen lies in a conflict when half its items carry it
# The kind of piece (gevechten, diplomatie, ...) is asked in the same call and shown only after
# its own gate (Stap 0 of the story)
ASK_FACETS = False
STATE_PATH = "data/conflicts_state.json"

_STARS = re.compile(r"\*+")
_NON_NEWS = re.compile(
    r"horoscoop|sterrenbeeld|wekdienst|puzzel|kruiswoord|weerbericht vandaag", re.I
)

_ITEMS_SQL = """
with dutch as (
  select ea.event_id,
         array_agg(distinct a.source_name) as outlets,
         (array_agg(a.title order by a.published_at nulls last))[1:20] as headlines,
         (array_agg(a.image_url order by a.published_at nulls last)
            filter (where a.image_url like 'http%'))[1] as image_url
  from event_articles ea join articles a on a.id = ea.article_id
  where not coalesce(a.is_international, false) {article_filter}
  group by ea.event_id
),
ents as (
  select event_id, array_agg(name) as names
  from event_entities
  where kind in ('person', 'org', 'place', 'country', 'group') {entity_filter}
  group by event_id
)
select e.id, e.title, e.description, e.slug, e.first_seen_at,
       d.outlets, d.headlines, d.image_url, ents.names
from events e
join dutch d on d.event_id = e.id
left join ents on ents.event_id = e.id
where e.merged_into_event_id is null
  and e.first_seen_at >= :since
  and exists (select 1 from llm_insights li where li.event_id = e.id)
  {event_filter}
"""


def clean_title(title: str | None) -> str:
    return " ".join(_STARS.sub("", title or "").split())


@dataclass(slots=True)
class ConflictItem:
    """What the conflicts need of one news item."""

    id: int
    title: str
    slug: str | None
    first_seen_at: datetime
    outlets: list[str]
    headlines: list[str] = field(default_factory=list)
    image_url: str | None = None
    text: str = ""

    @property
    def check_item(self):
        from backend.app.llm.conflict_check import CheckItem

        return CheckItem(title=self.title, headlines=tuple(self.headlines[:4]))


def _default_session_factory() -> AbstractAsyncContextManager[AsyncSession]:
    from backend.app.db.session import get_sessionmaker

    return get_sessionmaker()()


def _read_state() -> dict[str, Any]:
    try:
        with open(STATE_PATH, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def _write_state(state: Mapping[str, Any]) -> None:
    try:
        with open(STATE_PATH, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
    except OSError as exc:
        logger.warning("conflicts_state_not_saved", error=str(exc))


def batches(ids: Sequence[int], size: int) -> list[list[int]]:
    return [list(ids[i : i + size]) for i in range(0, len(ids), size)]


def pending_jobs(
    pairs: Mapping[str, Sequence[int]], asked: set[tuple[int, str]], size: int
) -> tuple[dict[str, list[int]], list[tuple[str, list[int]]]]:
    """The candidate pairs not asked before, per conflict, and the calls they need."""

    todo = {cid: [i for i in ids if (i, cid) not in asked] for cid, ids in pairs.items()}
    todo = {cid: ids for cid, ids in todo.items() if ids}
    return todo, [(cid, chunk) for cid, ids in todo.items() for chunk in batches(ids, size)]


def stale_rows(
    have: Iterable[tuple[int, str]],
    wanted: Mapping[int, Mapping[str, Any]],
    loaded: Iterable[int],
) -> list[tuple[int, str]]:
    """Stored rows that go: no longer wanted, or of an item that is not loaded although it is
    in scope (merged into another item, or without analysis): it loses its rows, also by hand."""

    loaded = set(loaded)
    return [(e, c) for e, c in have if e not in loaded or c not in wanted.get(e, {})]


def wanted_rows(
    belongs: Mapping[int, Mapping[str, str | None]],
    hand: Mapping[int, Mapping[str, str | None]],
    register: Register,
    size: Mapping[str, int],
) -> dict[int, dict[str, tuple[str | None, str]]]:
    """Per item the rows it should have: {conflict: (facet, decided_by)}. Hand rows always stay;
    the model's verdicts fill up to two labels after ``gaat_voor``."""

    out: dict[int, dict[str, tuple[str | None, str]]] = {}
    for item in set(belongs) | set(hand):
        rows: dict[str, tuple[str | None, str]] = {
            cid: (facet, "hand") for cid, facet in (hand.get(item) or {}).items()
        }
        llm = belongs.get(item) or {}
        for cid in labels([*rows, *llm], register, size, limit=None):
            if len(rows) >= MAX_LABELS:
                break
            if cid not in rows:
                rows[cid] = (llm.get(cid), "llm")
        if rows:
            out[item] = rows
    return out


def week_of(moment: datetime) -> str:
    """Monday of the item's week (Amsterdam time), as yyyy-mm-dd."""

    from zoneinfo import ZoneInfo

    local = moment.astimezone(ZoneInfo("Europe/Amsterdam")).date()
    return date.fromordinal(local.toordinal() - local.weekday()).isoformat()


class EventConflictsService:
    """Keeps the labels of the conflicts on the news (Story 14.61)."""

    def __init__(
        self,
        session_factory: SessionFactory | None = None,
        llm: Any | None = None,
        register: Register | None = None,
    ) -> None:
        self._session = session_factory or _default_session_factory
        self._llm = llm
        self._register = register

    # ---------------------------------------------------------------- inputs
    @property
    def register(self) -> Register:
        if self._register is None:
            self._register = load_register()
        return self._register

    async def enabled(self) -> bool:
        from backend.app.core import settings_registry

        return bool(await settings_registry.read("conflicts"))

    async def daily_calls(self) -> int:
        from backend.app.core import settings_registry

        try:
            return int(await settings_registry.read("conflicts_daily_calls"))
        except (TypeError, ValueError):
            return 60

    def llm(self):
        if self._llm is None:
            from backend.app.llm.providers import StepLLMClient

            self._llm = StepLLMClient(
                "provider_conflict_check",
                fallback_keys=(),
                default="claude-code:haiku",
                step="conflict_check",
            )
        return self._llm

    async def _provider(self) -> str:
        resolved = getattr(self.llm(), "resolved", None)
        if resolved is None:
            return str(getattr(self.llm(), "provider", "llm"))
        try:
            return str(await resolved())
        except Exception:  # noqa: BLE001 - only a label for the record
            return "llm"

    async def load(self, event_ids: Iterable[int] | None = None) -> dict[int, ConflictItem]:
        ids = sorted(set(event_ids)) if event_ids is not None else None
        if ids is not None and not ids:
            return {}
        sql = _ITEMS_SQL.format(
            article_filter="and ea.event_id = any(:ids)" if ids is not None else "",
            entity_filter="and event_id = any(:ids)" if ids is not None else "",
            event_filter="and e.id = any(:ids)" if ids is not None else "",
        )
        params: dict[str, Any] = {"since": SINCE}
        if ids is not None:
            params["ids"] = ids
        async with self._session() as session:
            rows = (await session.execute(text(sql), params)).mappings().all()
        out: dict[int, ConflictItem] = {}
        for r in rows:
            title = clean_title(r["title"])
            if not title or _NON_NEWS.search(title):
                continue
            headlines = [clean_title(h) for h in (r["headlines"] or []) if h]
            out[r["id"]] = ConflictItem(
                id=r["id"],
                title=title,
                slug=r["slug"],
                first_seen_at=r["first_seen_at"],
                outlets=sorted(set(r["outlets"] or [])),
                headlines=headlines,
                image_url=r["image_url"],
                text=item_text(title, r["description"], headlines, r["names"] or []),
            )
        return out

    def candidate_pairs(self, items: Mapping[int, ConflictItem]) -> dict[str, list[int]]:
        """Per conflict the candidate items, oldest first."""

        out: dict[str, list[int]] = defaultdict(list)
        for i in sorted(items, key=lambda i: (items[i].first_seen_at, i)):
            for cid in candidates(items[i].text, self.register):
                out[cid].append(i)
        return dict(out)

    # ---------------------------------------------------------------- the LLM
    async def ask(
        self,
        conflict: Conflict,
        items: Sequence[ConflictItem],
        examples: Sequence[str],
        *,
        facets: bool = ASK_FACETS,
        llm: Any | None = None,
    ) -> dict[int, tuple[bool, str | None]] | None:
        """The model's verdict per item id, or None (the call failed or the answer did not hold
        up; nothing is written and a later round asks again)."""

        from backend.app.llm.conflict_check import ConflictCheck, checked, conflict_prompt

        prompt = conflict_prompt(conflict, examples, [i.check_item for i in items], facets=facets)
        try:
            result = await (llm or self.llm()).generate_json(prompt, ConflictCheck)
        except Exception as exc:  # noqa: BLE001 - asked again in a later round
            logger.warning("conflict_check_failed", conflict=conflict.id, error=str(exc)[:200])
            return None
        payload = result.payload
        answer = payload if isinstance(payload, ConflictCheck) else ConflictCheck(**dict(payload))
        good = checked(answer, len(items), facets=facets)
        if good is None:
            logger.warning("conflict_check_refused", conflict=conflict.id, size=len(items))
            return None
        return {items[n - 1].id: verdict for n, verdict in good.items()}

    async def _examples(self) -> dict[str, list[str]]:
        async with self._session() as session:
            rows = (
                await session.execute(
                    text(
                        "select conflict_id, title from ("
                        " select conflict_id, title, row_number() over (partition by conflict_id"
                        " order by first_seen_at desc) rn from event_conflicts) x where rn <= 8"
                    )
                )
            ).all()
        out: dict[str, list[str]] = defaultdict(list)
        for cid, title in rows:
            out[cid].append(title)
        return out

    async def _record(
        self, verdicts: Mapping[int, tuple[bool, str | None]], cid: str, provider: str
    ):
        from sqlalchemy.dialects.postgresql import insert

        from backend.app.db.models import EventConflictCheck

        now = datetime.now(timezone.utc)
        rows = [
            {
                "event_id": i,
                "conflict_id": cid,
                "belongs": belongs,
                "facet": facet,
                "provider": provider,
                "asked_at": now,
            }
            for i, (belongs, facet) in verdicts.items()
        ]
        if not rows:
            return
        stmt = insert(EventConflictCheck).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["event_id", "conflict_id"],
            set_={k: stmt.excluded[k] for k in ("belongs", "facet", "provider", "asked_at")},
            where=EventConflictCheck.provider.is_distinct_from("hand"),
        )
        async with self._session() as session:
            await session.execute(stmt)
            await session.commit()

    async def _asked(self, items: Mapping[int, ConflictItem]) -> set[tuple[int, str]]:
        from backend.app.db.models import EventConflictCheck

        if not items:
            return set()
        async with self._session() as session:
            rows = await session.execute(
                select(EventConflictCheck.event_id, EventConflictCheck.conflict_id).where(
                    EventConflictCheck.event_id.in_(list(items))
                )
            )
            return {(r[0], r[1]) for r in rows.all()}

    async def _ask_pending(
        self,
        items: Mapping[int, ConflictItem],
        *,
        max_calls: int | None,
        dry_run: bool,
    ) -> dict[str, int]:
        """Ask the model about every candidate pair not asked before (``BATCH`` per call)."""

        from backend.app.llm.conflict_check import BATCH

        pairs = self.candidate_pairs(items)
        asked = await self._asked(items)
        todo, jobs = pending_jobs(pairs, asked, BATCH)
        stats = {
            "candidates": sum(len(v) for v in pairs.values()),
            "pending": sum(len(v) for v in todo.values()),
            "calls_needed": len(jobs),
            "calls": 0,
            "failed": 0,
        }
        if dry_run or not jobs:
            return stats
        if max_calls is not None:
            jobs = jobs[: max(0, max_calls)]
        examples = await self._examples()
        provider = await self._provider()
        sem = asyncio.Semaphore(CHECK_PARALLEL)

        async def one(cid: str, chunk: list[int]) -> None:
            async with sem:
                verdicts = await self.ask(
                    self.register[cid], [items[i] for i in chunk], examples.get(cid, [])
                )
            stats["calls"] += 1
            if verdicts is None:
                stats["failed"] += 1
                return
            await self._record(verdicts, cid, provider)
            examples.setdefault(cid, [])
            for i, (belongs, _facet) in verdicts.items():
                if belongs and len(examples[cid]) < 8:
                    examples[cid].append(items[i].title)

        await asyncio.gather(*(one(cid, chunk) for cid, chunk in jobs))
        return stats

    def _calls_left(self, limit: int) -> int:
        state = _read_state()
        today = datetime.now(timezone.utc).date().isoformat()
        used = int(state.get("calls", {}).get(today, 0))
        return max(0, limit - used)

    def _count_calls(self, n: int) -> None:
        if not n:
            return
        state = _read_state()
        today = datetime.now(timezone.utc).date().isoformat()
        calls = {k: v for k, v in (state.get("calls") or {}).items() if k >= today[:8]}
        calls[today] = int(calls.get(today, 0)) + n
        state["calls"] = calls
        _write_state(state)

    # ---------------------------------------------------------------- refresh
    async def refresh(
        self,
        event_ids: Iterable[int] | None = None,
        *,
        dry_run: bool = False,
        max_calls: int | None = None,
        capped: bool = True,
    ) -> dict[str, Any]:
        """Ask about new candidate pairs, then write the labels of the items and the counts.

        ``event_ids`` None = every item since ``SINCE`` (the daily round and the build). The
        daily cap ``conflicts_daily_calls`` holds unless ``capped`` is False (a build by hand)."""

        if not dry_run and not await self.enabled():
            return {"skipped": "off"}
        await self.sync_register(dry_run=dry_run)
        ids = list(event_ids) if event_ids is not None else None
        items = await self.load(ids)
        if capped and max_calls is None:
            max_calls = self._calls_left(await self.daily_calls())
        stats = await self._ask_pending(items, max_calls=max_calls, dry_run=dry_run)
        self._count_calls(stats["calls"])
        if dry_run:
            return stats
        stats.update(await self._write(items, ids))
        stats.update(await self.recount())
        if stats["calls"] or stats.get("written") or stats.get("removed"):
            logger.info("conflicts_refreshed", **stats)
        return stats

    async def build(self, *, dry_run: bool = False) -> dict[str, Any]:
        """The whole archive, by hand, without the daily cap."""

        return await self.refresh(None, dry_run=dry_run, capped=False)

    async def _write(
        self, items: Mapping[int, ConflictItem], ids: list[int] | None
    ) -> dict[str, int]:
        from backend.app.db.models import Conflict as ConflictRow
        from backend.app.db.models import EventConflict, EventConflictCheck

        async with self._session() as session:
            scope = list(items) if ids is None else sorted(set(ids) | set(items))
            checks = (
                (
                    await session.execute(
                        select(EventConflictCheck).where(
                            EventConflictCheck.belongs.is_(True),
                            EventConflictCheck.event_id.in_(list(items)),
                        )
                    )
                )
                .scalars()
                .all()
                if items
                else []
            )
            if ids is None:
                stored = (await session.execute(select(EventConflict))).scalars().all()
            else:
                stored = (
                    (
                        await session.execute(
                            select(EventConflict).where(EventConflict.event_id.in_(scope))
                        )
                    )
                    .scalars()
                    .all()
                )
            size = {
                c.id: c.item_count for c in (await session.execute(select(ConflictRow))).scalars()
            }
            belongs: dict[int, dict[str, str | None]] = defaultdict(dict)
            hand: dict[int, dict[str, str | None]] = defaultdict(dict)
            for c in checks:
                if c.conflict_id not in self.register:
                    continue
                if c.provider == "hand":
                    hand[c.event_id][c.conflict_id] = c.facet
                else:
                    belongs[c.event_id][c.conflict_id] = c.facet
            for r in stored:
                if r.decided_by == "hand" and r.event_id in items:
                    hand[r.event_id][r.conflict_id] = r.facet
            wanted = wanted_rows(belongs, hand, self.register, size)
            now = datetime.now(timezone.utc)
            have = {(r.event_id, r.conflict_id): r for r in stored}
            written = removed = 0
            for key in stale_rows(have, wanted, items):
                await session.delete(have[key])
                removed += 1
            for event_id, rows in wanted.items():
                item = items.get(event_id)
                if item is None:
                    continue
                for cid, (facet, decided_by) in rows.items():
                    row = have.get((event_id, cid))
                    values = {
                        "facet": facet if ASK_FACETS or decided_by == "hand" else None,
                        "decided_by": decided_by,
                        "title": item.title,
                        "slug": item.slug,
                        "first_seen_at": item.first_seen_at,
                        "outlets": item.outlets,
                        "outlet_count": len(item.outlets),
                        "image_url": item.image_url,
                    }
                    if row is None:
                        session.add(
                            EventConflict(
                                event_id=event_id, conflict_id=cid, computed_at=now, **values
                            )
                        )
                        written += 1
                    elif any(getattr(row, k) != v for k, v in values.items()):
                        for k, v in values.items():
                            setattr(row, k, v)
                        row.computed_at = now
                        written += 1
            await session.commit()
        return {"written": written, "removed": removed, "items_with_label": len(wanted)}

    # ---------------------------------------------------------------- register and counts
    async def sync_register(self, *, dry_run: bool = False) -> dict[str, Any]:
        """The register to ``conflicts`` (the class from the last check of Wikipedia's list). An id
        that left the register is reported, not wiped."""

        from backend.app.db.models import Conflict as ConflictRow
        from backend.app.services.conflict_sources import live_classes

        # The class as Wikipedia's list has it now (the weekly check), else the register's
        live = live_classes()
        async with self._session() as session:
            stored = {c.id: c for c in (await session.execute(select(ConflictRow))).scalars()}
            changed = 0
            now = datetime.now(timezone.utc)
            for c in self.register:
                values = {
                    "label": c.label,
                    "kind": c.kind,
                    "intensity": live.get(c.id, c.intensity)
                    if c.source == "wikipedia"
                    else c.intensity,
                    "intensity_of_row": c.intensity_of_row,
                    "since_year": c.since,
                    "current_since": c.current_since,
                    "until_year": c.until,
                    "region": c.region,
                    "countries": list(c.countries),
                    "involved": list(c.involved),
                    "fronts": list(c.fronts),
                    "source": c.source,
                    "source_page": c.wikipedia,
                    "source_row": c.row,
                    "position": c.position,
                }
                row = stored.get(c.id)
                if row is None:
                    if not dry_run:
                        session.add(ConflictRow(id=c.id, computed_at=now, **values))
                    changed += 1
                elif any(getattr(row, k) != v for k, v in values.items()):
                    if not dry_run:
                        for k, v in values.items():
                            setattr(row, k, v)
                        row.computed_at = now
                    changed += 1
            if not dry_run:
                await session.commit()
        left = sorted(set(stored) - set(self.register.conflicts))
        if left:
            logger.warning("conflicts_left_register", ids=left)
        return {"register_changed": changed, "left_register": left}

    async def recount(self) -> dict[str, int]:
        """Counts, weeks, kinds of piece and topics of every conflict, written when changed."""

        from backend.app.db.models import Conflict as ConflictRow

        async with self._session() as session:
            rows = (
                await session.execute(
                    text(
                        "select conflict_id, event_id, title, slug, first_seen_at, facet"
                        " from event_conflicts order by first_seen_at"
                    )
                )
            ).all()
            newest = (
                await session.execute(
                    text(
                        "select max(first_seen_at) from events where merged_into_event_id is null"
                        " and first_seen_at <= now()"
                    )
                )
            ).scalar()
            topics = (
                await session.execute(
                    text(
                        "select t.id, t.label, ea.event_id from atlas_topics t"
                        " join event_atlas ea on ea.topic_id = t.id where t.level = 2"
                    )
                )
            ).all()
            by_conflict: dict[str, list[Any]] = defaultdict(list)
            for r in rows:
                by_conflict[r.conflict_id].append(r)
            topic_items: dict[int, tuple[str, set[int]]] = {}
            for tid, label, event_id in topics:
                topic_items.setdefault(tid, (label, set()))[1].add(event_id)
            changed = 0
            for row in (await session.execute(select(ConflictRow))).scalars():
                mine = by_conflict.get(row.id, [])
                ids = {r.event_id for r in mine}
                weeks: dict[str, int] = defaultdict(int)
                facets: dict[str, int] = defaultdict(int)
                for r in mine:
                    weeks[week_of(r.first_seen_at)] += 1
                    if r.facet:
                        facets[r.facet] += 1
                inside = sorted(
                    (
                        {"id": tid, "label": label, "n": len(members & ids)}
                        for tid, (label, members) in topic_items.items()
                        if members and len(members & ids) >= TOPIC_SHARE * len(members)
                    ),
                    key=lambda t: -t["n"],
                )
                recent = (
                    sum(1 for r in mine if (newest - r.first_seen_at).days < RECENT_DAYS)
                    if newest
                    else 0
                )
                last = mine[-1] if mine else None
                values = {
                    "item_count": len(mine),
                    "recent_count": recent,
                    "first_item_at": mine[0].first_seen_at if mine else None,
                    "last_item_at": last.first_seen_at if last else None,
                    "last_item_title": last.title if last else None,
                    "last_item_slug": last.slug if last else None,
                    "weeks": dict(sorted(weeks.items())),
                    "facets": dict(facets) if ASK_FACETS else {},
                    "topics": inside,
                }
                if any(getattr(row, k) != v for k, v in values.items()):
                    for k, v in values.items():
                        setattr(row, k, v)
                    row.computed_at = datetime.now(timezone.utc)
                    changed += 1
            await session.commit()
        return {"conflicts_recounted": changed}

    # ---------------------------------------------------------------- by hand
    async def set(self, event_id: int, conflict_id: str | None) -> dict[str, Any]:
        """By hand: the item belongs to ``conflict_id`` (kept whatever the model says), or with
        None to no conflict at all (every candidate pair noted as 'no' by hand)."""

        from sqlalchemy.dialects.postgresql import insert

        from backend.app.db.models import EventConflict, EventConflictCheck

        if conflict_id is not None and conflict_id not in self.register:
            raise ValueError(f"unknown conflict {conflict_id!r}")
        items = await self.load([event_id])
        item = items.get(event_id)
        if item is None:
            raise LookupError(f"event {event_id} has no analysis title or is merged")
        now = datetime.now(timezone.utc)
        async with self._session() as session:
            if conflict_id is None:
                cids = set(candidates(item.text, self.register)) | set(
                    (
                        await session.execute(
                            select(EventConflict.conflict_id).where(
                                EventConflict.event_id == event_id
                            )
                        )
                    ).scalars()
                )
                await session.execute(
                    delete(EventConflict).where(EventConflict.event_id == event_id)
                )
                rows = [(cid, False) for cid in cids]
            else:
                rows = [(conflict_id, True)]
            for cid, belongs in rows:
                stmt = insert(EventConflictCheck).values(
                    event_id=event_id,
                    conflict_id=cid,
                    belongs=belongs,
                    provider="hand",
                    asked_at=now,
                )
                await session.execute(
                    stmt.on_conflict_do_update(
                        index_elements=["event_id", "conflict_id"],
                        set_={"belongs": belongs, "provider": "hand", "asked_at": now},
                    )
                )
            if conflict_id is not None:
                stmt = insert(EventConflict).values(
                    event_id=event_id,
                    conflict_id=conflict_id,
                    decided_by="hand",
                    title=item.title,
                    slug=item.slug,
                    first_seen_at=item.first_seen_at,
                    outlets=item.outlets,
                    outlet_count=len(item.outlets),
                    image_url=item.image_url,
                    computed_at=now,
                )
                await session.execute(
                    stmt.on_conflict_do_update(
                        index_elements=["event_id", "conflict_id"],
                        set_={"decided_by": "hand", "computed_at": now},
                    )
                )
            await session.commit()
        await self._write(items, [event_id])
        await self.recount()
        return {"event_id": event_id, "conflict": conflict_id}

    async def clear(self) -> dict[str, int]:
        """Take the conflicts off the website. The verdicts stay, so nothing is asked again."""

        from backend.app.db.models import Conflict as ConflictRow
        from backend.app.db.models import EventConflict

        async with self._session() as session:
            items = (await session.execute(delete(EventConflict))).rowcount
            conflicts = (await session.execute(delete(ConflictRow))).rowcount
            await session.commit()
        return {"items": items or 0, "conflicts": conflicts or 0}

    async def status(self) -> dict[str, Any]:
        async with self._session() as session:
            row = (
                await session.execute(
                    text(
                        "select (select count(*) from conflicts),"
                        " (select count(*) from conflicts where item_count > 0),"
                        " (select count(*) from event_conflicts),"
                        " (select count(distinct event_id) from event_conflicts),"
                        " (select count(*) from event_conflict_checks),"
                        " (select count(*) from event_conflict_checks where belongs),"
                        " (select max(computed_at) from event_conflicts)"
                    )
                )
            ).one()
        return {
            "enabled": await self.enabled(),
            "register": len(self.register),
            "conflicts": row[0],
            "conflicts_with_news": row[1],
            "rows": row[2],
            "items": row[3],
            "asked": row[4],
            "asked_yes": row[5],
            "last_change": row[6].isoformat() if row[6] else None,
            "calls_left_today": self._calls_left(await self.daily_calls()),
        }


_service: EventConflictsService | None = None


def get_event_conflicts_service() -> EventConflictsService:
    global _service
    if _service is None:
        _service = EventConflictsService()
    return _service
