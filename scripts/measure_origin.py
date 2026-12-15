"""De oorsprong in de feitenanalyse (Story 14.59, gate B): does asking for it keep the rest, and
is it right?

Each item gets three factual analyses on the same day: with the origin block ("origin") and twice
without ("control", "control2"), so the spread of two controls is the yardstick. Only the factual
step runs (the origin is a field of it); nothing is stored in the database. Output in
data/origin-measure/ (not in git: it holds summaries and article sentences).

    # the items: the 40 read by hand in the story plus 20 with two outlets (deterministic)
    PYTHONPATH=. .venv/bin/python scripts/measure_origin.py items
    # three factual calls per item (Haiku through the CLI; minutes per item); --variants to limit
    PYTHONPATH=. .venv/bin/python scripts/measure_origin.py run [ids…] [--variants origin control control2]
    # sizes against the control spread, the checked origins, the blind packet for two judges
    PYTHONPATH=. .venv/bin/python scripts/measure_origin.py report

Gate: words of the summary, timeline items, angles and contradictions with the block within the
spread of the two controls (on the median over the items); the slowest call under 300 s; two blind
judges rate every kept origin ("wie" and "hoe" right according to the articles): 90 %. Reported:
the share of items that get an origin and the reasons the check left one out.
"""

# ruff: noqa: E501, T201, S311
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from backend.app.db.models import Article, Event, EventArticle
from backend.app.db.session import get_sessionmaker
from backend.app.llm import prompt_builder
from backend.app.llm.origin import OriginArticle, check_origin
from backend.app.llm.schemas import FactualPayload, FactualPayloadNoOrigin
from backend.app.services.insight_service import InsightService

OUT = Path(__file__).resolve().parent.parent / "data" / "origin-measure"
OUT.mkdir(parents=True, exist_ok=True)
VARIANTS = ("origin", "control", "control2")
# Read by hand for the story (2026-12-15): 40 items with three or more Dutch outlets
HAND_READ = [
    11682, 12161, 13203, 11728, 11432, 11766, 12253, 12535, 12670, 13006, 12538, 13363, 12436, 11969,
    13361, 11418, 11428, 11562, 12673, 12967, 12262, 13254, 11405, 13349, 11740, 11424, 13244, 13258,
    12540, 12895, 12503, 11491, 12946, 12532, 11674, 12089, 11517, 12227, 12530, 12966,
]  # fmt: skip


async def items() -> list[int]:
    """The hand-read 40 plus 20 items with exactly two Dutch outlets (the newest analysed ones)."""

    async with get_sessionmaker()() as session:
        outlets = func.count(func.distinct(Article.source_name))
        rows = (
            await session.execute(
                select(EventArticle.event_id)
                .join(Article, Article.id == EventArticle.article_id)
                .join(Event, Event.id == EventArticle.event_id)
                .where(Article.is_international.is_(False), Event.merged_into_event_id.is_(None))
                .group_by(EventArticle.event_id)
                .having(outlets == 2)
                .order_by(EventArticle.event_id.desc())
                .limit(20)
            )
        ).all()
    chosen = HAND_READ + [int(r[0]) for r in rows if int(r[0]) not in HAND_READ]
    (OUT / "items.json").write_text(json.dumps(chosen))
    return chosen


def _switch(on: bool) -> None:
    async def flag() -> bool:
        return on

    prompt_builder.origin_on = flag


async def one(service: InsightService, event_id: int, variant: str) -> None:
    target = OUT / f"{event_id}-{variant}.json"
    if target.exists():
        print(f"RESULT {event_id} {variant} already there", flush=True)
        return
    _switch(variant == "origin")
    package = await service.prompt_builder.build_factual_prompt_package(event_id, max_articles=None)
    client = await service._get_client_for_phase("factual")
    started = time.monotonic()
    try:
        result = await service._call_with_fallback(
            client,
            package.prompt,
            FactualPayload if package.origin_asked else FactualPayloadNoOrigin,
            phase="factual",
        )
    except Exception as exc:  # the next one goes on
        print(
            f"RESULT {event_id} {variant} FAILED {type(exc).__name__}: {str(exc)[:200]}", flush=True
        )
        return
    seconds = round(time.monotonic() - started)
    payload = result.payload
    checked: dict[str, Any] = {}
    if package.origin_asked:
        async with get_sessionmaker()() as session:
            rows = (
                await session.execute(
                    select(Article.url, Article.content).where(
                        Article.id.in_(package.selected_article_ids)
                    )
                )
            ).all()
        origin, reason = check_origin(
            payload.oorsprong, [OriginArticle(url=r.url or "", text=r.content or "") for r in rows]
        )
        checked = {"raw": payload.oorsprong, "kept": origin, "reason": reason}
    target.write_text(
        json.dumps(
            {
                "event_id": event_id,
                "variant": variant,
                "model": result.model,
                "prompt_chars": package.prompt_length,
                "seconds": seconds,
                "factual": payload.model_dump(mode="json"),
                "origin": checked,
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    print(
        f"RESULT {event_id} {variant} ok {seconds}s prompt={package.prompt_length} origin={checked.get('reason') or ('kept' if checked else '-')}",
        flush=True,
    )


async def run(ids: list[int], variants: list[str]) -> None:
    service = InsightService()
    for event_id in ids:  # one variant at a time: the switch is module-wide
        for variant in variants:
            await one(service, event_id, variant)
    print("RESULT done", flush=True)


def _sizes(factual: dict[str, Any]) -> dict[str, int]:
    return {
        "summary_words": len(str(factual.get("summary") or "").split()),
        "timeline": len(factual.get("timeline") or []),
        "angles": len(factual.get("clusters") or []),
        "contradictions": len(factual.get("contradictions") or []),
    }


def report() -> None:
    runs: dict[int, dict[str, dict[str, Any]]] = {}
    for path in OUT.glob("*-*.json"):
        data = json.loads(path.read_text())
        runs.setdefault(int(data["event_id"]), {})[data["variant"]] = data
    complete = {e: v for e, v in runs.items() if all(k in v for k in VARIANTS)}
    print(f"{len(complete)} items with all three runs ({len(runs)} with any)")
    if complete:
        for size in ("summary_words", "timeline", "angles", "contradictions"):
            med = {
                variant: statistics.median(
                    _sizes(v[variant]["factual"])[size] for v in complete.values()
                )
                for variant in VARIANTS
            }
            spread = abs(med["control"] - med["control2"])
            delta = med["origin"] - (med["control"] + med["control2"]) / 2
            verdict = "binnen" if abs(delta) <= max(spread, 0.5) else "BUITEN"
            print(
                f"  {size:15} origin {med['origin']:>6} control {med['control']:>6} control2 {med['control2']:>6} → {verdict} de spreiding"
            )
        slow = max(v[k]["seconds"] for v in complete.values() for k in VARIANTS)
        print(
            f"  slowest call {slow} s; median origin {statistics.median(v['origin']['seconds'] for v in complete.values())} s, control {statistics.median(v['control']['seconds'] for v in complete.values())} s"
        )
    origins = [v["origin"] for v in runs.values() if "origin" in v]
    reasons = Counter(o["origin"].get("reason") or "kept" for o in origins)
    print(f"origin asked in {len(origins)} items: {dict(reasons)}")
    packet = [
        {
            "id": i,
            "event_id": o["event_id"],
            "wie": o["origin"]["kept"]["wie"],
            "hoe": o["origin"]["kept"]["hoe"],
            "zin": o["origin"]["kept"]["zin"],
            "article_url": o["origin"]["kept"]["article_url"],
        }
        for i, o in enumerate((o for o in origins if o["origin"].get("kept")), start=1)
    ]
    (OUT / "judge.json").write_text(json.dumps(packet, ensure_ascii=False, indent=1))
    print(f"{len(packet)} kept origins for the blind judges in {OUT / 'judge.json'}")
    for path in (OUT / "judge-a.json", OUT / "judge-b.json"):
        if path.exists():
            verdicts = json.loads(path.read_text())
            right = sum(1 for v in verdicts if v.get("right"))
            print(
                f"  {path.name}: right {right}/{len(verdicts)} ({100 * right / max(1, len(verdicts)):.0f} %)"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Gate B van Story 14.59")
    parser.add_argument("command", choices=["items", "run", "report"])
    parser.add_argument("ids", nargs="*", type=int)
    parser.add_argument("--variants", nargs="*", default=list(VARIANTS), choices=list(VARIANTS))
    args = parser.parse_args()
    if args.command == "items":
        print(asyncio.run(items()))
    elif args.command == "run":
        ids = args.ids or json.loads((OUT / "items.json").read_text())
        asyncio.run(run(ids, args.variants))
    else:
        report()


if __name__ == "__main__":
    main()
