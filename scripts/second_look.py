"""Tweede blik (Story 14.54): judge again the news items of a few Dutch articles, without the
backend.

A dry run unless `--apply`: it asks the LLM (at most EVENT_SECOND_LOOK_MAX_ASKS verdicts) but
writes nothing, and lists per item where each newspaper article would go. Without `--since` and
`--until` the items of 2 to 30 hours old; with them (a date such as 2026-11-15 or an ISO time,
Amsterdam's when without a zone; `--until` excluded) that window, each item judged as at the time
the job would have. `--out` writes the whole result as JSON. Starts no scheduler; with `--apply`
the moves start no analyses either (the backend's Insight Backfill does those).

    PYTHONPATH=. .venv/bin/python scripts/second_look.py --limit 20
    PYTHONPATH=. .venv/bin/python scripts/second_look.py --since 2026-11-15 --until 2026-11-20 \
        --limit 200 --out data/second-look-15-19.json
    PYTHONPATH=. .venv/bin/python scripts/second_look.py --limit 20 --apply
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from backend.app.services.event_service import EventService, second_look_moment  # noqa: E402


def _target(line: dict) -> str:
    to = line.get("to")
    if not isinstance(to, dict):
        return "blijft"
    headlines = "; ".join(to.get("headlines") or [])
    return f"-> {to['event_id']} {to.get('title')!r}" + (f" [{headlines}]" if headlines else "")


def _print(result: dict) -> None:
    for item in result["items"]:
        print(f"\n{item['event_id']} [{item['outcome']}] {item.get('title')!r}")
        as_of = f", als op {item['as_of']}" if item.get("as_of") else ""
        print(f"  eerst gezien {item['first_seen_at']}{as_of}")
        lines = [("", line) for line in item.get("articles", [])]
        lines += [("(mee) ", line) for line in item.get("rest", [])]
        for prefix, line in lines:
            article = f"{line['article_id']} {line.get('source')}: {line.get('title')!r}"
            print(f"  {prefix}{article} {_target(line)}")
        if item.get("follows"):
            follows = item["follows"]
            print(f"  volgt {follows['event_id']} {follows.get('title')!r}")
    keys = ("looked", "kept", "kept_unchanged", "merged", "partly", "skipped", "left_for_later")
    counts = ", ".join(f"{key} {result[key]}" for key in keys)
    print(f"\nin venster {result['items_in_window']}; {counts}; LLM-oproepen {result['asked']}")
    print(f"verplaatsingen {len(result['moves'])}; gestopt: {result['stopped'] or '-'}")


async def main(args: argparse.Namespace) -> int:
    try:
        since = second_look_moment(args.since)
        until = second_look_moment(args.until)
    except ValueError:
        print("--since/--until: een datum (2026-11-15) of een ISO-tijd")
        return 2
    service = EventService(auto_generate_insights=False)
    result = await service.second_look(
        limit=args.limit, dry_run=not args.apply, since=since, until=until
    )
    _print(result)
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
        print(f"JSON: {path}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--limit", type=int, default=None, help="at most this many items")
    parser.add_argument("--since", help="first seen from (date or ISO time)")
    parser.add_argument("--until", help="first seen before (date or ISO time)")
    parser.add_argument("--apply", action="store_true", help="move and note (else a dry run)")
    parser.add_argument("--out", help="write the whole result as JSON to this file")
    sys.exit(asyncio.run(main(parser.parse_args())))
