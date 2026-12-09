#!/usr/bin/env python3
"""Measure who speaks in the talk show pieces (Story 14.46, 2026-12-09).

Item 12088 (the Krimbrug) held two pieces of Lighthouse TV: the programme's own spoken
announcement of the topic stood as "in de talk wordt besproken dat …", a LinkedIn post the host
read out as a guest's statement, and every speaker was "een gast" although the description names
the guests and the host turns to them by first name. This script compares the stored pieces with
what the current split prompt makes of the same captions, for blind judges.

1. ``run``: the split alone (no repeat check, no verdicts, nothing written to the database) on
   stored videos of ``talkshow_videos`` (status "split", with captions), cut as ``process_video``
   cuts them. Resumable: a video already in the out file without an error is skipped.

       PYTHONPATH=. .venv/bin/python scripts/measure_talkshow_speakers.py run \
           --provider claude-code:haiku --out data/talkshow-measure/speakers/haiku.jsonl --limit 20

2. ``packets``: one packet per video: the whole captions with a time mark about every 15 s and
   the statements of the stored and the new pieces together, shuffled, without saying which is
   which (the key file says). ``--max-chars`` spreads the packets over several files.

       PYTHONPATH=. .venv/bin/python scripts/measure_talkshow_speakers.py packets \
           --results .../haiku.jsonl --out .../packets.jsonl --key .../key.json --max-chars 400000

3. ``score``: the judges answer per statement id, one JSON line each:
   {"id": ..., "verdict": "RIGHT" | "WRONG" | "UNSURE", "named_possible": true|false|null,
   "note": "..."}; RIGHT = the statement is said by who the piece says (a name, the host, the
   programme, a message read out, or "een gast" when nobody can tell), ``named_possible`` = the
   captions, title or description show who said it while the piece gives no name.

       PYTHONPATH=. .venv/bin/python scripts/measure_talkshow_speakers.py score \
           --key .../key.json --verdicts .../judge1.jsonl .../judge2.jsonl
"""

# ruff: noqa: E501, ASYNC230  (a measurement script: long report lines, blocking file writes)

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.feeds.talkshows import (  # noqa: E402
    CaptionLine,
    clock,
    duration_of,
    load_talkshows,
    marked_text,
    sections,
)

DESCRIPTION_CHARS = 1500
MARK_EVERY = 15
HOST_ROLES = frozenset(
    {"de presentator", "presentator", "de presentatrice", "presentatrice", "het programma"}
)
GUEST_ROLES = frozenset({"", "een gast", "gast", "de gast", "tafelgast"})


def _as_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _read_results(path: str) -> dict[str, dict[str, Any]]:
    """The last line per video (a video that failed and was run again has two)."""

    rows: dict[str, dict[str, Any]] = {}
    file = Path(path)
    if not file.exists():
        return rows
    for line in file.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            rows[row["video_id"]] = row
    return rows


async def _stored_videos(
    *,
    video_ids: list[str] | None = None,
    show_ids: list[str] | None = None,
    limit: int = 0,
    split_only: bool = True,
) -> list[Any]:
    """Rows of ``talkshow_videos`` that still hold their captions, by default only those that
    were split (read only)."""

    from sqlalchemy import select

    from backend.app.db.models import TalkshowVideo
    from backend.app.db.session import get_sessionmaker

    query = select(TalkshowVideo).where(TalkshowVideo.transcript.is_not(None))
    if split_only:
        query = query.where(TalkshowVideo.status == "split")
    if video_ids is not None:
        query = query.where(TalkshowVideo.video_id.in_(video_ids))
    if show_ids:
        query = query.where(TalkshowVideo.show.in_(show_ids))
    query = query.order_by(TalkshowVideo.published_at.desc())
    if limit:
        query = query.limit(limit)
    async with get_sessionmaker()() as session:
        rows = list((await session.execute(query)).scalars().all())
    if video_ids:  # in the order they were given
        order = {video_id: number for number, video_id in enumerate(video_ids)}
        rows.sort(key=lambda row: order.get(row.video_id, len(order)))
    return rows


# --- 1. run ----------------------------------------------------------------------------------


async def cmd_run(args: argparse.Namespace) -> None:
    from backend.app.core.config import get_settings
    from backend.app.llm.providers import build_llm_client
    from backend.app.services.talkshows import (
        TalkshowSplit,
        _lines_from_json,
        build_parts,
        split_prompt,
    )

    settings = get_settings()
    shows = {s.id: s for s in load_talkshows()}
    client = build_llm_client(args.provider, settings)
    rows = await _stored_videos(video_ids=args.video, show_ids=args.show, limit=args.limit)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = {video_id for video_id, row in _read_results(args.out).items() if not row.get("error")}
    calls = 0
    with out.open("a", encoding="utf-8") as handle:
        for number, row in enumerate(rows, 1):
            if row.video_id in done:
                continue
            base = shows.get(row.show)
            if base is None:
                print(
                    f"{number}/{len(rows)} unknown programme {row.show!r}: skipped", file=sys.stderr
                )
                continue
            show = base.for_video(row.title, row.description)
            lines = _lines_from_json(row.transcript)
            duration = duration_of(lines)
            published = _as_aware(row.published_at) or datetime.now(timezone.utc)
            # Cut as process_video cuts it (without the repeat check)
            pieces = sections(lines) if duration > settings.talkshows_max_minutes * 60 else [lines]
            if args.max_calls and calls + len(pieces) > args.max_calls:
                print(
                    f"stop: {row.video_id} needs {len(pieces)} calls, {args.max_calls - calls} left",
                    file=sys.stderr,
                )
                break
            parts = []
            error = None
            made = 0
            for section, piece in enumerate(pieces, 1):
                whole = len(pieces) == 1
                prompt = split_prompt(
                    show=show,
                    title=row.title,
                    description=row.description,
                    published_at=published,
                    lines=piece,
                    section=None if whole else (section, len(pieces), duration),
                )
                made += 1
                try:
                    answer = await client.generate_json(prompt, TalkshowSplit)
                except Exception as exc:  # recorded; a later run tries the video again
                    error = f"section {section}: {str(exc) or type(exc).__name__}"[:500]
                    break
                parts.extend(
                    build_parts(
                        answer.payload,
                        show=show,
                        title=row.title,
                        description=row.description,
                        lines=lines,
                        duration=duration,
                        span=None if whole else (int(piece[0].start), duration_of(piece)),
                    )
                )
            calls += made
            for index, part in enumerate(parts):
                part.index = index
            result: dict[str, Any] = {
                "video_id": row.video_id,
                "show": row.show,
                "programme": show.name,
                "title": row.title,
                "description": row.description,
                "published_at": published.isoformat(),
                "duration": duration,
                "provider": args.provider,
                "calls": made,
                "old_parts": row.parts or [],
                "new_parts": [part.as_json() for part in parts],
            }
            if error:
                result["error"] = error
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")
            handle.flush()
            print(
                f"{number}/{len(rows)} {len(row.parts or [])} → {len(parts)} parts, {made} calls"
                + (f"  ERROR {error}" if error else "")
                + f"  {row.title[:70]}",
                file=sys.stderr,
            )
    print(f"{calls} LLM calls")


# --- 2. packets ------------------------------------------------------------------------------


def who(statement: dict[str, Any]) -> str:
    """As the website shows it: the name with the role in brackets, else the role, else "een
    gast" (frontend/lib/explore/talkshow.ts)."""

    name = (statement.get("speaker") or "").strip()
    role = (statement.get("role") or "").strip()
    if name:
        return f"{name} ({role})" if role else name
    return role or "een gast"


def _numbered(path: Path, number: int) -> Path:
    return path.with_name(f"{path.stem}-{number}{path.suffix}")


async def cmd_packets(args: argparse.Namespace) -> None:
    from backend.app.services.talkshows import _lines_from_json

    results = [row for row in _read_results(args.results).values() if not row.get("error")]
    stored = {
        row.video_id: _lines_from_json(row.transcript)
        for row in await _stored_videos(
            video_ids=[r["video_id"] for r in results], split_only=False
        )
    }
    rng = random.Random(args.seed)  # noqa: S311 - an order for blind judges, not a secret
    rng.shuffle(results)
    key: dict[str, dict[str, Any]] = {}
    packets: list[str] = []
    missing = 0
    for row in results:
        lines: list[CaptionLine] = stored.get(row["video_id"]) or []
        if not lines:
            missing += 1
            continue
        video = len(packets) + 1
        statements = [
            (variant, part_index, statement_index, statement)
            for variant in ("old", "new")
            for part_index, part in enumerate(row.get(f"{variant}_parts") or [])
            for statement_index, statement in enumerate(part.get("quotes") or [])
        ]
        rng.shuffle(statements)
        shown = []
        for number, (variant, part_index, statement_index, statement) in enumerate(statements, 1):
            statement_id = f"v{video}s{number}"
            key[statement_id] = {
                "video": video,
                "video_id": row["video_id"],
                "variant": variant,
                "part": part_index,
                "statement": statement_index,
                "speaker": statement.get("speaker"),
                "role": statement.get("role"),
                "kind": statement.get("kind"),
            }
            entry: dict[str, Any] = {"id": statement_id, "who": who(statement)}
            if statement.get("kind"):
                entry["kind"] = statement["kind"]
            entry.update(
                {
                    "gist": statement.get("gist"),
                    "quote": statement.get("quote"),
                    "time": clock(statement.get("t") or 0),
                }
            )
            shown.append(entry)
        packet = {
            "video": video,
            "programme": row.get("programme") or row.get("show"),
            "title": row.get("title"),
            "description": (row.get("description") or "")[:DESCRIPTION_CHARS],
            "captions": marked_text(lines, every=MARK_EVERY),
            "statements": shown,
        }
        packets.append(json.dumps(packet, ensure_ascii=False))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    files: list[list[str]] = [[]]
    if args.max_chars:
        size = 0
        for packet in packets:
            if files[-1] and size + len(packet) + 1 > args.max_chars:
                files.append([])
                size = 0
            files[-1].append(packet)
            size += len(packet) + 1
        for number, chunk in enumerate(files, 1):
            _numbered(out, number).write_text("\n".join(chunk) + "\n", encoding="utf-8")
        names = ", ".join(str(_numbered(out, n)) for n in range(1, len(files) + 1))
    else:
        out.write_text("\n".join(packets) + "\n", encoding="utf-8")
        names = str(out)
    Path(args.key).write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(packets)} videos, {len(key)} statements → {names}; key → {args.key}")
    if missing:
        print(f"{missing} videos left out: their captions are no longer stored", file=sys.stderr)


# --- 3. score --------------------------------------------------------------------------------


def _category(entry: dict[str, Any]) -> str:
    if (entry.get("speaker") or "").strip():
        return "named"
    role = (entry.get("role") or "").strip().casefold()
    if role in HOST_ROLES:
        return "host"
    if role in GUEST_ROLES:
        return "unnamed"
    return "role"


def cmd_score(args: argparse.Namespace) -> None:
    key: dict[str, dict[str, Any]] = json.loads(Path(args.key).read_text(encoding="utf-8"))
    variants = ("old", "new")
    for path in args.verdicts:
        verdicts = {
            row["id"]: row
            for row in (
                json.loads(line)
                for line in Path(path).read_text(encoding="utf-8").splitlines()
                if line.strip()
            )
        }
        unknown = sorted(set(verdicts) - set(key))
        table: dict[str, Counter[str]] = {variant: Counter() for variant in variants}
        for statement_id, entry in key.items():
            counts = table[entry["variant"]]
            category = _category(entry)
            counts["statements"] += 1
            counts[category] += 1
            verdict = verdicts.get(statement_id)
            if verdict is None:
                counts["no verdict"] += 1
                continue
            answer = str(verdict.get("verdict") or "").upper()
            if answer not in {"RIGHT", "WRONG", "UNSURE"}:
                answer = "UNSURE"
            counts[f"{category} {answer}"] += 1
            if category == "unnamed" and verdict.get("named_possible") is True:
                counts["unnamed named_possible"] += 1

        rows = [
            ("statements", "statements"),
            ("without a verdict", "no verdict"),
            ("with a name", "named"),
            ("  named RIGHT", "named RIGHT"),
            ("  named WRONG", "named WRONG"),
            ("  named UNSURE", "named UNSURE"),
            ("host / programme", "host"),
            ("  RIGHT", "host RIGHT"),
            ("  WRONG", "host WRONG"),
            ("  UNSURE", "host UNSURE"),
            ('unnamed ("een gast"/no role)', "unnamed"),
            ("  RIGHT", "unnamed RIGHT"),
            ("  WRONG", "unnamed WRONG"),
            ("  UNSURE", "unnamed UNSURE"),
            ("  a name was possible", "unnamed named_possible"),
            ("another role without a name", "role"),
            ("  RIGHT", "role RIGHT"),
            ("  WRONG", "role WRONG"),
            ("  UNSURE", "role UNSURE"),
        ]
        print(f"== {path}")
        print(f"{'':34}{'old':>8}{'new':>8}")
        for label, name in rows:
            print(f"{label:34}" + "".join(f"{table[v][name]:>8}" for v in variants))
        if unknown:
            print(f"{len(unknown)} verdicts with an id that is not in the key: {unknown[:5]}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run")
    p.add_argument("--provider", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--video", action="append")
    p.add_argument("--show", action="append")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--max-calls", type=int, default=0)

    p = sub.add_parser("packets")
    p.add_argument("--results", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--max-chars", type=int, default=0)

    p = sub.add_parser("score")
    p.add_argument("--key", required=True)
    p.add_argument("--verdicts", nargs="+", required=True)

    args = parser.parse_args()
    if args.command == "run":
        asyncio.run(cmd_run(args))
    elif args.command == "packets":
        asyncio.run(cmd_packets(args))
    else:
        cmd_score(args)


if __name__ == "__main__":
    main()
