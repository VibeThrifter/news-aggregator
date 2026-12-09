"""Atlas van het nieuws (Story 14.55) without the backend.

    PYTHONPATH=. .venv/bin/python scripts/atlas.py status
    PYTHONPATH=. .venv/bin/python scripts/atlas.py build [--dry-run] [--keep-places] [--publish]
    PYTHONPATH=. .venv/bin/python scripts/atlas.py refresh [--dry-run] [--publish]
    PYTHONPATH=. .venv/bin/python scripts/atlas.py clear [--publish]

``build`` asks the LLM once per candidate topic (step ``atlas_check``, Haiku by default) and
needs the switch ``atlas`` on, except with ``--dry-run``. ``--publish`` compares both tables
with Supabase and sends what differs (a backend started after Story 14.55 also does this through
its publisher within 10 s).
"""

from __future__ import annotations

import argparse
import asyncio
import json

from backend.app.services.event_atlas import get_event_atlas_service


async def publish() -> None:
    from backend.app.services.publish_service import get_publish_service

    service = get_publish_service()
    without = await service.ensure_local_schema()
    if without:
        print("Zonder publicatietrigger:", without)
    # Whole tables, without the queue: a running backend that does not know these tables yet
    # would take their queued rows and drop them
    run = await service.publish_tables(["atlas_topics", "event_atlas"])
    print("Gepubliceerd:", {k: run[k] for k in ("upserted", "deleted", "unchanged", "refused")})


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["status", "build", "refresh", "clear", "publish"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--keep-places", action="store_true")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    service = get_event_atlas_service()
    if args.action == "status":
        result = await service.status()
    elif args.action == "build":
        if not args.dry_run and not await service.enabled():
            raise SystemExit("De schakelaar 'atlas' staat uit (Beheer, Nieuwsitems).")
        result = await service.build(dry_run=args.dry_run, relayout=not args.keep_places)
    elif args.action == "refresh":
        result = await service.refresh(dry_run=args.dry_run)
    elif args.action == "clear":
        result = await service.clear()
    else:
        result = {}
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    if args.action == "publish" or (args.publish and not args.dry_run and args.action != "status"):
        await publish()


if __name__ == "__main__":
    asyncio.run(main())
