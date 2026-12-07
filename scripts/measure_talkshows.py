#!/usr/bin/env python3
"""Measure Aan tafel (Story 14.46) before a programme or a model goes live.

Three steps, each writes a file the next one reads:

1. ``list``: the videos of the programmes in a period, with date and description. The channel
   list comes from ``yt-dlp`` (a separate environment: ``--yt-dlp /path/to/yt-dlp``; the backend
   does not depend on it), date and Dutch description from each video's page, slowly (YouTube
   refused after ~80 quick requests on 2026-11-30).

       PYTHONPATH=. .venv/bin/python scripts/measure_talkshows.py list \
           --from 2026-11-16 --to 2026-11-19 --yt-dlp ~/yt/bin/yt-dlp --out data/talkshow-measure/videos.json

2. ``run``: the service on those videos with one provider, as a dry run (nothing is written to
   the database). Candidates are picked as they stood ``--at-hours`` after the video (24: the
   re-judging of 72 h has had the newspapers of the next day). Captions are cached, so a second
   provider reads the same text.

       PYTHONPATH=. .venv/bin/python scripts/measure_talkshows.py run --videos .../videos.json \
           --provider claude-code:haiku --out .../haiku.jsonl

3. ``packets``: one line per topic for blind judges: the piece, the statements with the captions
   around their time, and the item it went to (or the candidates it was judged against). The
   provider is left out. ``score`` adds up the judges' answers.

The gate (docs/stories/active/story-14-46-aan-tafel.md, "Drempel"): ≥ 90 % of the links right,
≥ 95 % of the statements in the captions, ≥ 95 % of the names from title, description or
address, 0 accusations under a wrong name.
"""

# ruff: noqa: E501, ASYNC230  (a measurement script: long report lines, blocking file writes)

from __future__ import annotations

import argparse
import asyncio
import html
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.feeds.base import FeedItem  # noqa: E402
from backend.app.feeds.talkshows import (  # noqa: E402
    CaptionLine,
    TranscriptUnavailableError,
    clock,
    fetch_transcript,
    load_talkshows,
    text_between,
    video_url,
)

PAGE_PAUSE_SECONDS = 4.0
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0 Safari/537.36"
)


# --- 1. list ---------------------------------------------------------------------------------


def _flat_list(yt_dlp: str, channel_id: str, items: int) -> list[dict[str, Any]]:
    out = subprocess.run(  # noqa: S603 - our own arguments
        [
            yt_dlp,
            "-q",
            "--no-warnings",
            "--flat-playlist",
            "--playlist-items",
            f"1-{items}",
            "--extractor-args",
            "youtube:lang=nl",
            "-J",
            f"https://www.youtube.com/channel/{channel_id}/videos",
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=True,
    )
    return [e for e in (json.loads(out.stdout).get("entries") or []) if e.get("id")]


def _page_facts(client: httpx.Client, video_id: str) -> dict[str, Any]:
    """Publication time, Dutch title and description from the video's page."""

    page = client.get(f"https://www.youtube.com/watch?v={video_id}&hl=nl").text
    facts: dict[str, Any] = {}
    found = re.search(r'"publishDate":"([^"]+)"', page) or re.search(
        r'"uploadDate":"([^"]+)"', page
    )
    if found:
        facts["published_at"] = found.group(1)
    description = re.search(r'"shortDescription":"((?:[^"\\]|\\.)*)"', page)
    if description:
        facts["description"] = json.loads(f'"{description.group(1)}"')
    title = re.search(r'<meta name="title" content="([^"]*)"', page)
    if title:
        facts["title"] = html.unescape(title.group(1))
    return facts


def _as_datetime(value: str) -> datetime:
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def cmd_list(args: argparse.Namespace) -> None:
    start = _as_datetime(args.date_from)
    end = _as_datetime(args.date_to) + timedelta(days=1)
    shows = [s for s in load_talkshows() if s.enabled and (not args.show or s.id in args.show)]
    videos: list[dict[str, Any]] = []
    with httpx.Client(
        headers={"User-Agent": USER_AGENT, "Cookie": "SOCS=CAI; CONSENT=YES+1"},
        follow_redirects=True,
        timeout=30,
    ) as client:
        for show in shows:
            entries = _flat_list(args.yt_dlp, show.channel_id, args.items)
            print(f"{show.name}: {len(entries)} in the channel list", file=sys.stderr)
            facts_of: dict[int, dict[str, Any]] = {}

            def published(
                index: int, entries: list = entries, facts_of: dict = facts_of
            ) -> datetime | None:
                """The date of the entry at ``index`` (one page, cached)."""
                if index not in facts_of:
                    facts_of[index] = _page_facts(client, entries[index]["id"])
                    time.sleep(PAGE_PAUSE_SECONDS)
                value = facts_of[index].get("published_at")
                return _as_datetime(value) if value else None

            # The list goes newest first: halve to the first video before the end of the period
            # (a few pages instead of one per newer video)
            low, high = 0, len(entries)
            while low < high:
                middle = (low + high) // 2
                moment = published(middle)
                if moment is not None and moment >= end:
                    low = middle + 1
                else:
                    high = middle
            older = 0
            for index in range(low, len(entries)):
                entry = entries[index]
                duration = entry.get("duration") or 0
                if duration and not (90 <= duration <= 30 * 60):
                    continue
                moment = published(index)
                if moment is None or moment >= end:
                    continue
                if moment < start:
                    older += 1
                    if older >= 3:
                        break
                    continue
                facts = facts_of[index]
                title = facts.get("title") or entry.get("title") or ""
                if show.skips(title):
                    continue
                videos.append(
                    {
                        "show": show.id,
                        "video_id": entry["id"],
                        "title": title,
                        "description": facts.get("description"),
                        "published_at": moment.isoformat(),
                        "duration": duration,
                    }
                )
                print(f"  {moment:%m-%d %H:%M} {title[:90]}", file=sys.stderr)
            print(f"  ({len(facts_of)} pages read)", file=sys.stderr)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(videos, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(videos)} videos → {args.out}")


# --- 2. run ----------------------------------------------------------------------------------


def _cached_fetcher(cache: Path):
    cache.mkdir(parents=True, exist_ok=True)

    def fetch(video_id: str) -> list[CaptionLine]:
        path = cache / f"{video_id}.json"
        if path.exists():
            rows = json.loads(path.read_text(encoding="utf-8"))
            if rows is None:
                raise TranscriptUnavailableError("cached: none")
            return [CaptionLine(*row) for row in rows]
        try:
            lines = fetch_transcript(video_id)
        except TranscriptUnavailableError:
            path.write_text("null")
            raise
        path.write_text(
            json.dumps(
                [[line.start, line.duration, line.text] for line in lines], ensure_ascii=False
            )
        )
        time.sleep(PAGE_PAUSE_SECONDS)
        return lines

    return fetch


async def cmd_run(args: argparse.Namespace) -> None:
    from backend.app.core.config import get_settings
    from backend.app.llm.providers import build_llm_client
    from backend.app.services.talkshows import TalkshowService, search_words

    settings = get_settings()
    videos = json.loads(Path(args.videos).read_text(encoding="utf-8"))[: args.limit or None]
    shows = {s.id: s for s in load_talkshows()}
    client = build_llm_client(args.provider, settings)

    class Named:
        """The provider's client with the name the service stores with a piece."""

        def __init__(self, inner):
            self.inner = inner

        async def resolved(self) -> str:
            return args.provider

        def __getattr__(self, name):
            return getattr(self.inner, name)

    cache = Path(args.cache or Path(args.videos).parent / "captions")
    service = TalkshowService(
        shows=list(shows.values()),
        split_client=Named(client),
        match_client=client,
        settings=settings,
        transcript_fetcher=_cached_fetcher(cache),
        pause_seconds=0,
        refresh_entities=False,
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = (
        {json.loads(line)["video_id"] for line in out.read_text().splitlines()}
        if out.exists()
        else set()
    )
    with out.open("a", encoding="utf-8") as handle:
        for number, video in enumerate(videos, 1):
            if video["video_id"] in done:
                continue
            show = shows[video["show"]]
            published = _as_datetime(video["published_at"])
            item = FeedItem(
                guid=f"youtube-{video['video_id']}",
                url=video_url(video["video_id"]),
                title=video["title"],
                summary=video.get("description"),
                published_at=published,
                source_metadata={"video_id": video["video_id"]},
            )
            budget = {"asks": 100, "transcripts": 100}
            started = time.monotonic()
            result = await service.process_video(
                show,
                item,
                now=published,
                budget=budget,
                start_items=True,
                dry_run=True,
                candidates_at=published + timedelta(hours=args.at_hours),
            )
            # The candidates of every part, for the judges (the dry run keeps only the verdict)
            for part in result.parts:
                found = await service.candidates(
                    f"{part['headline']}. {part['topic']} {part['text'][:400]}",
                    now=published + timedelta(hours=args.at_hours),
                    words=search_words(part["headline"], part["topic"]),
                    window=show.news_window,
                )
                part["candidates"] = [
                    {
                        "event_id": c.event.id,
                        "similarity": round(c.similarity, 3),
                        "title": c.event.title,
                        "articles": sorted({f"{a.source_name}: {a.title}" for a in c.articles})[:6],
                    }
                    for c in found
                ]
            row = {
                **video,
                "provider": args.provider,
                "status": result.status,
                "parts": result.parts,
                "seconds": round(time.monotonic() - started, 1),
                "llm_calls": 100 - budget["asks"],
            }
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            print(
                f"{number}/{len(videos)} {result.status:12} {len(result.parts)} parts  {video['title'][:70]}",
                file=sys.stderr,
            )


async def cmd_rematch(args: argparse.Namespace) -> None:
    """The verdicts again for the topics of an earlier run (the split stays): what a change in the
    candidate search or the verdict prompt does, on the same topics, at one call a topic."""

    from backend.app.core.config import get_settings
    from backend.app.llm.providers import build_llm_client
    from backend.app.services.talkshows import Part, TalkshowService, search_words

    settings = get_settings()
    shows = {s.id: s for s in load_talkshows()}
    service = TalkshowService(
        shows=list(shows.values()),
        match_client=build_llm_client(args.provider, settings),
        settings=settings,
        pause_seconds=0,
        refresh_entities=False,
    )
    rows = [json.loads(line) for line in Path(args.results).read_text().splitlines() if line]
    out = Path(args.out)
    done = (
        {json.loads(line)["video_id"] for line in out.read_text().splitlines()}
        if out.exists()
        else set()
    )
    with out.open("a", encoding="utf-8") as handle:
        for number, row in enumerate(rows, 1):
            if row["video_id"] in done:
                continue
            published = _as_datetime(row["published_at"])
            at = published + timedelta(hours=args.at_hours)
            base = shows[row["show"]]
            show = base.for_video(row["title"], row.get("description"))
            item = FeedItem(
                guid=f"youtube-{row['video_id']}",
                url=video_url(row["video_id"]),
                title=row["title"],
                summary=row.get("description"),
                published_at=published,
                source_metadata={"video_id": row["video_id"]},
            )
            budget = {"asks": 100, "transcripts": 0}
            parts = []
            for raw in row["parts"]:
                part = Part.from_json({**raw, "status": "waiting", "event_id": None, "judged": []})
                part.reason = None
                if show.name != base.name:  # the piece was written under the channel's name
                    part.headline = part.headline.replace(f"bij {base.name}:", f"bij {show.name}:")
                await service.place_part(
                    show,
                    item,
                    part,
                    now=at,
                    budget=budget,
                    start_items=True,
                    dry_run=True,
                    model=args.provider,
                    duration=row.get("duration") or 0,
                )
                found = await service.candidates(
                    part.embedding_text,
                    now=at,
                    words=search_words(part.headline, part.topic),
                    window=show.news_window,
                )
                parts.append(
                    {
                        **part.as_json(),
                        "candidates": [
                            {
                                "event_id": c.event.id,
                                "similarity": round(c.similarity, 3),
                                "title": c.event.title,
                                "articles": sorted(
                                    {f"{a.source_name}: {a.title}" for a in c.articles}
                                )[:6],
                            }
                            for c in found
                        ],
                    }
                )
            handle.write(
                json.dumps(
                    {
                        **row,
                        "provider": args.provider,
                        "parts": parts,
                        "llm_calls": 100 - budget["asks"],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            handle.flush()
            print(
                f"{number}/{len(rows)} "
                + " ".join(f"{p['status']}:{p['event_id']}" for p in parts),
                file=sys.stderr,
            )


# --- 3. packets and score --------------------------------------------------------------------


def cmd_packets(args: argparse.Namespace) -> None:
    """One line per topic, without the provider; the captions around every statement."""

    cache = Path(args.cache)
    lines_out = []
    for path in args.results:
        for row in map(json.loads, Path(path).read_text(encoding="utf-8").splitlines()):
            cached = cache / f"{row['video_id']}.json"
            captions = (
                [CaptionLine(*r) for r in json.loads(cached.read_text())] if cached.exists() else []
            )
            for part in row["parts"]:
                packet = {
                    "id": f"{Path(path).stem}:{row['video_id']}:{part['start']}",
                    "show": row["show"],
                    "video_title": row["title"],
                    "video_description": (row.get("description") or "")[:800],
                    "published_at": row["published_at"],
                    "topic": part["topic"],
                    "news": part["news"],
                    "headline": part["headline"],
                    "text": part["text"],
                    "statements": [
                        {
                            **q,
                            "at": clock(q["t"]),
                            "captions_around": text_between(
                                captions, max(q["t"] - 60, 0), q["t"] + 60
                            )[:1200],
                        }
                        for q in part["quotes"]
                    ],
                    "captions_of_topic": text_between(captions, part["start"], part["end"])[:6000],
                    "outcome": part["status"],
                    "linked_item": next(
                        (
                            c
                            for c in part.get("candidates", [])
                            if c["event_id"] == part.get("event_id")
                        ),
                        None,
                    ),
                    "candidates": part.get("candidates", []),
                }
                lines_out.append(json.dumps(packet, ensure_ascii=False))
    Path(args.out).write_text("\n".join(lines_out) + "\n", encoding="utf-8")
    print(f"{len(lines_out)} topics → {args.out}")


def cmd_score(args: argparse.Namespace) -> None:
    """Judges answer per packet id: {"id", "link_right": bool|null (linked topics),
    "missed_item": event_id|null (topics without an item only), "statements_in_captions":
    [bool], "names_allowed": [bool], "wrong_name_accusation": bool, "is_news": bool|null,
    "item_existed": bool|null}."""

    for path in args.verdicts:
        rows = [
            json.loads(line)
            for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

        def share(values: list[bool]) -> str:
            return (
                f"{sum(values)}/{len(values)} = {100 * sum(values) / len(values):.1f} %"
                if values
                else "-"
            )

        print(f"== {path}")
        for provider in sorted({r["id"].split(":")[0] for r in rows}):
            mine = [r for r in rows if r["id"].startswith(provider + ":")]
            print(f"  {provider}: {len(mine)} topics")
            print(
                "    link right:",
                share([r["link_right"] for r in mine if r.get("link_right") is not None]),
            )
            unlinked = [r for r in mine if "missed_item" in r]
            print(
                "    no item while a candidate was the same news:",
                share([r["missed_item"] is not None for r in unlinked]),
            )
            print(
                "    statements in captions:",
                share([v for r in mine for v in r.get("statements_in_captions") or []]),
            )
            print(
                "    names allowed:", share([v for r in mine for v in r.get("names_allowed") or []])
            )
            print(
                "    accusations under a wrong name:",
                sum(bool(r.get("wrong_name_accusation")) for r in mine),
            )
            print(
                "    started items that are news:",
                share([r["is_news"] for r in mine if r.get("is_news") is not None]),
            )
            print(
                "    started items without an existing item:",
                share([not r["item_existed"] for r in mine if r.get("item_existed") is not None]),
            )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list")
    p.add_argument("--from", dest="date_from", required=True)
    p.add_argument("--to", dest="date_to", required=True)
    p.add_argument("--yt-dlp", required=True)
    p.add_argument("--show", action="append")
    p.add_argument("--items", type=int, default=60)
    p.add_argument("--out", required=True)

    p = sub.add_parser("run")
    p.add_argument("--videos", required=True)
    p.add_argument("--provider", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--cache")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--at-hours", type=float, default=24)

    p = sub.add_parser("rematch")
    p.add_argument("--results", required=True)
    p.add_argument("--provider", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--at-hours", type=float, default=24)

    p = sub.add_parser("packets")
    p.add_argument("--results", nargs="+", required=True)
    p.add_argument("--cache", required=True)
    p.add_argument("--out", required=True)

    p = sub.add_parser("score")
    p.add_argument("--verdicts", nargs="+", required=True)

    args = parser.parse_args()
    if args.command == "list":
        cmd_list(args)
    elif args.command == "run":
        asyncio.run(cmd_run(args))
    elif args.command == "rematch":
        asyncio.run(cmd_rematch(args))
    elif args.command == "packets":
        cmd_packets(args)
    else:
        cmd_score(args)


if __name__ == "__main__":
    main()
