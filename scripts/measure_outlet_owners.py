"""Measure Eigenaar in de analyse (services/outlet_owners.py, 2026-12-11).

    PYTHONPATH=. .venv/bin/python scripts/measure_outlet_owners.py scan [--days 45]
        the analysed items of the last days where the rule fires, with the names that fire it
    PYTHONPATH=. .venv/bin/python scripts/measure_outlet_owners.py run 11671 12055
        factual + critical analysis per item without (control) and with the owners (owners);
        two LLM calls each, results in data/outlet-owners-measure/ (not in git)
    PYTHONPATH=. .venv/bin/python scripts/measure_outlet_owners.py show 11671
        what each variant writes about owners, "Wie vindt wat?" and the media analysis

The question of the run: does the analysis use the owner where the news makes the group a party,
and only there (no motive or influence the articles do not give)?
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text

from backend.app.db.session import get_sessionmaker
from backend.app.llm import prompt_builder
from backend.app.llm.schemas import CriticalPayloadNoStandards, FactualPayload
from backend.app.services.insight_service import InsightService
from backend.app.services.outlet_owners import groups_in_news, holdings_of, outlet_owners

OUT = Path(__file__).resolve().parent.parent / "data" / "outlet-owners-measure"
OWNER_WORDS = re.compile(r"eigena|DPG|Mediahuis|zustertitel|eigen krant|moederbedrijf", re.IGNORECASE)

SCAN_SQL = """
select ea.event_id, e.title as event_title, a.title, a.source_name, a.entities
from events e
join event_articles ea on ea.event_id = e.id
join articles a on a.id = ea.article_id
where e.first_seen_at > now() - make_interval(days => :days) and not a.is_international
  and exists (select 1 from llm_insights i where i.event_id = e.id)
"""


@dataclass
class _Piece:
    title: str
    source_name: str
    entities: list[str]
    is_international: bool = False


async def scan(days: int) -> None:
    async with get_sessionmaker()() as session:
        rows = (await session.execute(text(SCAN_SQL), {"days": days})).all()
        items: dict[int, list[_Piece]] = defaultdict(list)
        titles: dict[int, str] = {}
        for event_id, event_title, title, source, entities in rows:
            names = [e.get("text", "") for e in entities or [] if isinstance(e, dict)]
            items[event_id].append(_Piece(title or "", source or "", names))
            titles[event_id] = event_title or ""
        owners = await outlet_owners(session, {p.source_name for ps in items.values() for p in ps})
        holdings = await holdings_of(session, set(owners.values()), owners)
    fired = 0
    for event_id, pieces in sorted(items.items()):
        groups = groups_in_news(pieces, holdings)
        outlets = sorted({p.source_name for p in pieces if owners.get(p.source_name) in groups})
        if groups and outlets:
            fired += 1
            print(f"{event_id} {groups} {outlets} | {titles[event_id][:70]}")
    print(f"{fired} of {len(items)} analysed items of {days} days")


def _switch(on: bool) -> None:
    async def flag() -> bool:
        return on

    prompt_builder.owners_on = flag


async def one(service: InsightService, event_id: int, variant: str) -> None:
    target = OUT / f"{event_id}-{variant}.json"
    if target.exists():
        print(f"RESULT {event_id} {variant} already there", flush=True)
        return
    _switch(variant == "owners")
    factual_package = await service.prompt_builder.build_factual_prompt_package(event_id)
    factual_client = await service._get_client_for_phase("factual")
    critical_client = await service._get_client_for_phase("critical")
    started = time.monotonic()
    try:
        factual = await service._call_with_fallback(
            factual_client, factual_package.prompt, FactualPayload, phase="factual"
        )
        critical_package = await service.prompt_builder.build_critical_prompt_package(
            event_id, factual_summary=factual.payload.summary
        )
        critical = await service._call_with_fallback(
            critical_client, critical_package.prompt, CriticalPayloadNoStandards, phase="critical"
        )
    except Exception as exc:  # the next one goes on
        print(f"RESULT {event_id} {variant} FAILED {type(exc).__name__}: {str(exc)[:200]}", flush=True)
        return
    owner_lines = [line for line in factual_package.prompt.splitlines() if "| Eigenaar:" in line]
    target.write_text(
        json.dumps(
            {
                "event_id": event_id,
                "variant": variant,
                "seconds": round(time.monotonic() - started),
                "owner_lines": owner_lines,
                "factual": factual.payload.model_dump(mode="json"),
                "critical": critical.payload.model_dump(mode="json"),
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    print(f"RESULT {event_id} {variant} ok, {len(owner_lines)} owner lines", flush=True)


async def run(ids: list[int]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    service = InsightService()
    for event_id in ids:  # one variant at a time: the switch is module-wide
        for variant in ("control", "owners"):
            await one(service, event_id, variant)
    print("RESULT done", flush=True)


def _sentences(value: object) -> list[str]:
    found: list[str] = []
    if isinstance(value, str):
        found.extend(s.strip() for s in re.split(r"(?<=[.!?])\s+", value) if OWNER_WORDS.search(s))
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(_sentences(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_sentences(item))
    return found


def show(event_id: int) -> None:
    for variant in ("control", "owners"):
        path = OUT / f"{event_id}-{variant}.json"
        if not path.exists():
            print(f"{variant}: not run")
            continue
        data = json.loads(path.read_text())
        print(f"\n=== {variant} ({data['seconds']} s), owner lines: {data['owner_lines']}")
        for sentence in _sentences(data["factual"]) + _sentences(data["critical"]):
            print(f"  - {sentence[:300]}")
        summary = data["factual"].get("summary") or ""
        opinions = summary.split("Wie vindt wat?", 1)[-1] if "Wie vindt wat?" in summary else ""
        print(f"  Wie vindt wat? {len(opinions.split())} woorden")


def main() -> None:
    parser = argparse.ArgumentParser(description="Eigenaar in de analyse meten")
    sub = parser.add_subparsers(dest="command", required=True)
    scan_parser = sub.add_parser("scan")
    scan_parser.add_argument("--days", type=int, default=45)
    run_parser = sub.add_parser("run")
    run_parser.add_argument("ids", type=int, nargs="+")
    show_parser = sub.add_parser("show")
    show_parser.add_argument("id", type=int)
    args = parser.parse_args()
    if args.command == "scan":
        asyncio.run(scan(args.days))
    elif args.command == "run":
        asyncio.run(run(args.ids))
    else:
        show(args.id)


if __name__ == "__main__":
    main()
