"""Story 14.49: print what the no-AI coverage reading finds for one news item (read-only).

PYTHONPATH=. .venv/bin/python scripts/measure_coverage.py 11682 [--part voices|details|silent]
"""

from __future__ import annotations

import argparse
import asyncio
import json

from backend.app.services.event_coverage import EventCoverageService


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("event_ids", type=int, nargs="+")
    parser.add_argument("--part", default="voices")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    service = EventCoverageService()
    for event_id in args.event_ids:
        coverage = await service.compute(event_id)
        if coverage is None:
            print(event_id, "no Dutch articles")
            continue
        if args.json:
            print(json.dumps(coverage, ensure_ascii=False, indent=1))
            continue
        print(f"== {event_id}")
        if args.part == "voices":
            for voice in coverage["voices"]:
                speaks = [
                    f"{o['outlet']} ({o['verb']}, {o['position']})"
                    for o in voice["outlets"]
                    if o["speaks"]
                ]
                named = [o["outlet"] for o in voice["outlets"] if not o["speaks"]]
                print(
                    f"{voice['name']} [{voice['kind']}] | {', '.join(speaks)} | genoemd: {', '.join(named)}"
                )
        else:
            print(json.dumps(coverage.get(args.part), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
