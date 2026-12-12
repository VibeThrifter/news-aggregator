#!/usr/bin/env python3
"""Measure a change of the critical prompt on given news items. Writes nothing to the database.

    # the template file (the change) and what llm_config holds (the control of the same day)
    PYTHONPATH=. .venv/bin/python scripts/measure_fallacy_rule.py new new.json 12191 11792 12870
    PYTHONPATH=. .venv/bin/python scripts/measure_fallacy_rule.py old old.json 12191 11792 12870

One critical analysis per news item and arm (Claude Code, Haiku); it reuses the stored factual
summary. The output holds the fallacies and frames of the run, the stored fallacies and the size
of every part, so a rule can be checked on both sides: the findings it should drop and the ones
that must stay. `RULE_MARK` is a sentence only the changed template has.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

from backend.app.db.session import get_sessionmaker  # noqa: E402
from backend.app.llm import prompt_builder as pb  # noqa: E402
from backend.app.llm.prompt_builder import PromptBuilder  # noqa: E402
from backend.app.llm.schemas import CriticalPayloadNoStandards  # noqa: E402
from backend.app.services.insight_service import InsightService  # noqa: E402

COUNTED = (
    "fallacies",
    "frames",
    "coverage_gaps",
    "unsubstantiated_claims",
    "authority_analysis",
    "media_analysis",
    "statistical_issues",
)
RULE_MARK = "IN DE TEKST STAAT"
_db_prompt = pb._get_prompt_from_db


async def _file_prompt(key: str, fallback: str) -> str:
    if key == "critical":
        return pb._FILE_CRITICAL_TEMPLATE
    return await _db_prompt(key, fallback)


async def stored(event_id: int) -> dict[str, Any]:
    cols = ", ".join(f"i.{c}::text as {c}" for c in COUNTED)
    # The column names come from COUNTED, never from input
    sql = text(
        f"select e.title, i.summary, {cols} from llm_insights i join events e on e.id = i.event_id "  # noqa: S608
        "where i.event_id = :id order by i.generated_at desc limit 1"
    )
    async with get_sessionmaker()() as session:
        row = (await session.execute(sql, {"id": event_id})).mappings().one()
    out = dict(row)
    for c in COUNTED:
        value = json.loads(out[c]) if out[c] else []
        out[c] = value if isinstance(value, list) else []
    return out


async def main() -> None:
    arm, out_path, ids = sys.argv[1], sys.argv[2], [int(x) for x in sys.argv[3:]]
    if arm == "new":
        pb._get_prompt_from_db = _file_prompt  # type: ignore[assignment]
    builder = PromptBuilder()
    client = await InsightService()._get_client_for_phase("critical")
    semaphore = asyncio.Semaphore(2)

    async def one(event_id: int) -> dict[str, Any]:
        old = await stored(event_id)
        package = await builder.build_critical_prompt_package(event_id, old["summary"])
        has_rule = RULE_MARK in package.prompt
        if has_rule != (arm == "new"):
            raise RuntimeError(f"arm {arm} but rule in prompt = {has_rule}")
        async with semaphore:
            started = time.time()
            result = await client.generate_json(package.prompt, CriticalPayloadNoStandards)
        dumped = result.payload.model_dump(mode="json")
        print(f"done {event_id} in {time.time() - started:.0f}s", flush=True)
        return {
            "event_id": event_id,
            "title": old["title"],
            "seconds": round(time.time() - started),
            "tokens": (result.usage or {}).get("completion_tokens"),
            "answer_chars": len(result.raw_content or ""),
            "stored_counts": {c: len(old[c]) for c in COUNTED},
            "counts": {c: len(dumped.get(c) or []) for c in COUNTED},
            "stored_fallacies": old["fallacies"],
            "fallacies": dumped.get("fallacies") or [],
            "frames": dumped.get("frames") or [],
        }

    results = await asyncio.gather(*(one(i) for i in ids), return_exceptions=True)
    out = [r for r in results if isinstance(r, dict)]
    for event_id, r in zip(ids, results, strict=True):
        if isinstance(r, Exception):
            print(f"failed {event_id}: {type(r).__name__}: {r}")
    Path(out_path).write_text(json.dumps({"arm": arm, "events": out}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
