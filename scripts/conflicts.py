"""Conflicten (Story 14.61) without the backend.

    PYTHONPATH=. .venv/bin/python scripts/conflicts.py register [--check]
    PYTHONPATH=. .venv/bin/python scripts/conflicts.py status
    PYTHONPATH=. .venv/bin/python scripts/conflicts.py build [--dry-run] [--publish]
    PYTHONPATH=. .venv/bin/python scripts/conflicts.py refresh [--dry-run] [--publish]
    PYTHONPATH=. .venv/bin/python scripts/conflicts.py set <event_id> <conflict|none> [--publish]
    PYTHONPATH=. .venv/bin/python scripts/conflicts.py import-measure [--publish]
    PYTHONPATH=. .venv/bin/python scripts/conflicts.py clear [--publish]
    PYTHONPATH=. .venv/bin/python scripts/conflicts.py publish
    PYTHONPATH=. .venv/bin/python scripts/conflicts.py sources [--due] [--publish]
    PYTHONPATH=. .venv/bin/python scripts/conflicts.py sources-status

``register`` reads Wikipedia's "List of ongoing armed conflicts" and reports what is new, gone or
in another class than the register says; it never writes the register (that changes by hand).
Without network it reads the snapshot in data/conflict-measure/wiki/ (``--check`` = the snapshot
only). ``build`` asks the LLM about every candidate pair not asked before (step
``conflict_check``, Haiku by default; about 100 calls for the archive) and needs the switch
``conflicts`` on, except with ``--dry-run``. ``import-measure`` takes the verdicts of Stap 0
(data/conflict-measure/answers_A1.json) as asked pairs, so the build does not ask them again.
``sources`` does what the weekly job Conflict Sources does, now (``--due``: only what is due):
the class from Wikipedia's list and the deaths per month from UCDP into ``conflicts``; no AI.
``--publish`` sends both tables to Supabase (whole tables, without the queue: a running backend
that does not know them yet would take their queued rows and drop them).
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from backend.app.services.conflict_register import compare, load_register, read_list
from backend.app.services.event_conflicts import get_event_conflicts_service

SNAPSHOT = Path("data/conflict-measure/wiki")
API = "https://en.wikipedia.org/w/api.php"
PAGE = "List of ongoing armed conflicts"


def fetch_sections(offline: bool) -> dict[int, str]:
    """The wikitext of the list's four sections (the network, else the snapshot)."""

    sections: dict[int, str] = {}
    if not offline:
        import httpx

        try:
            with httpx.Client(timeout=30, headers={"User-Agent": "news-aggregator/1.0"}) as client:
                for section in (3, 4, 5, 6):
                    response = client.get(
                        API,
                        params={
                            "action": "parse",
                            "page": PAGE,
                            "prop": "wikitext",
                            "section": section,
                            "format": "json",
                        },
                    )
                    response.raise_for_status()
                    data = response.json()
                    SNAPSHOT.mkdir(parents=True, exist_ok=True)
                    (SNAPSHOT / f"sec{section}.json").write_text(json.dumps(data))
                    sections[section] = data["parse"]["wikitext"]["*"]
            return sections
        except Exception as exc:  # noqa: BLE001 - fall back to the snapshot
            print("Wikipedia niet bereikbaar, de momentopname:", exc)
    for section in (3, 4, 5, 6):
        path = SNAPSHOT / f"sec{section}.json"
        if path.exists():
            sections[section] = json.loads(path.read_text())["parse"]["wikitext"]["*"]
    return sections


async def publish() -> None:
    from backend.app.services.publish_service import get_publish_service

    service = get_publish_service()
    without = await service.ensure_local_schema()
    if without:
        print("Zonder publicatietrigger:", without)
    run = await service.publish_tables(["conflicts", "event_conflicts"])
    print("Gepubliceerd:", {k: run[k] for k in ("upserted", "deleted", "unchanged", "refused")})


async def import_measure() -> dict[str, int]:
    """The verdicts of Stap 0 (variant A, run 1) as asked pairs."""

    service = get_event_conflicts_service()
    data = json.loads(Path("data/conflict-measure/answers_A1.json").read_text())
    by_conflict: dict[str, dict[int, tuple[bool, None]]] = {}
    for key, answers in data.items():
        cid = key.split(":")[0]
        for event_id, (belongs, _facet) in answers.items():
            by_conflict.setdefault(cid, {})[int(event_id)] = (bool(belongs), None)
    provider = "claude-code:haiku"
    for cid, verdicts in by_conflict.items():
        await service._record(verdicts, cid, provider)
    return {"conflicts": len(by_conflict), "pairs": sum(len(v) for v in by_conflict.values())}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "register",
            "status",
            "build",
            "refresh",
            "set",
            "import-measure",
            "clear",
            "publish",
            "sources",
            "sources-status",
        ],
    )
    parser.add_argument("args", nargs="*")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--due", action="store_true")
    args = parser.parse_args()
    service = get_event_conflicts_service()
    result: dict = {}
    if args.action == "register":
        register = load_register()
        rows = read_list(fetch_sections(offline=args.check))
        result = {"register": len(register), "rows_on_list": len(rows), **compare(rows, register)}
    elif args.action == "status":
        result = await service.status()
    elif args.action in ("build", "refresh"):
        if not args.dry_run and not await service.enabled():
            raise SystemExit("De schakelaar 'conflicts' staat uit (Beheer, Nieuwsitems).")
        if args.action == "build":
            result = await service.build(dry_run=args.dry_run)
        else:
            result = await service.refresh(dry_run=args.dry_run)
    elif args.action == "set":
        if len(args.args) != 2:
            raise SystemExit("set <event_id> <conflict|none>")
        event_id, conflict = int(args.args[0]), args.args[1]
        result = await service.set(event_id, None if conflict == "none" else conflict)
    elif args.action == "import-measure":
        result = await import_measure()
    elif args.action == "clear":
        result = await service.clear()
    elif args.action in ("sources", "sources-status"):
        from backend.app.services.conflict_sources import get_conflict_sources_service

        sources = get_conflict_sources_service()
        if args.action == "sources":
            result = await sources.run(force=not args.due)
        else:
            result = await sources.status()
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    if args.action == "publish" or (
        args.publish and not args.dry_run and args.action not in ("status", "register", "sources-status")
    ):
        await publish()


if __name__ == "__main__":
    asyncio.run(main())
