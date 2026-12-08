#!/usr/bin/env python3
"""Op X en Bluesky (Story 14.50): put a post with a news item, or take it away.

The post is read from its platform (text, writer, time) and stored as a small source of the news
item (`backend/app/services/social_posts.py`). Works without the backend: `--publish` sends the
change to Supabase right away (with the backend running its publisher does that within 10 s).

Usage (from the repo root):
  PYTHONPATH=. .venv/bin/python scripts/add_post.py add --event 12301 \
      --url https://x.com/SGPnieuws/status/2122972135354253411 --kind stem \
      --adds "De SGP komt in geen artikel aan het woord" --publish
  PYTHONPATH=. .venv/bin/python scripts/add_post.py list --event 12301
  PYTHONPATH=. .venv/bin/python scripts/add_post.py remove --event 12301 \
      --url https://x.com/… --publish
  PYTHONPATH=. .venv/bin/python scripts/add_post.py read --url https://bsky.app/profile/…/post/…
  PYTHONPATH=. .venv/bin/python scripts/add_post.py place --event 12301 --publish

`add --place` and `place` put the posts in the angle whose view they share (one small LLM call with
the angles of the newest analysis; the analysis does this itself every time it runs). Until the
news item is analysed again, its summary does not mention a new post.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from backend.app.services.social_posts import (
    FOUND_BY,
    POST_KINDS,
    PostError,
    get_social_post_service,
    post_details,
    read_post,
)


async def publish() -> None:
    from backend.app.services.publish_service import get_publish_service

    run = await get_publish_service().publish_once()
    print(f"Gepubliceerd: {run.get('upserted') or {}} weg: {run.get('deleted') or {}}")


async def place(event_id: int) -> None:
    from backend.app.services.insight_service import InsightService

    result = await InsightService().place_posts(event_id)
    for item in result.get("angles", []):
        angle = item["angle"]
        where = "nog niet ingedeeld" if angle is None else angle["label"]
        print(f"    {item['writer']}: {where}{' (eigen kijk)' if angle and angle['own'] else ''}")
    if result.get("skipped"):
        print("    Niet ingedeeld: geen berichten of nog geen invalshoeken")
    if result.get("error"):
        print(f"    Indelen niet gelukt: {result['error'][:200]}")


async def main(args: argparse.Namespace) -> int:
    service = get_social_post_service()
    try:
        if args.command == "read":
            post = await read_post(args.url)
            print(json.dumps(post_details(post), ensure_ascii=False, indent=2))
            print(f"Geplaatst: {post.published_at}  Adres: {post.ref.url}")
            return 0
        if args.command == "list":
            for row in await service.list(args.event):
                body = (row["details"] or {}).get("post", {})
                print(f"{row['published_at']}  {row['writer']} ({row['source']})  {row['url']}")
                print(f"    {body.get('kind') or '-'}: {row['title']}")
            return 0
        if args.command == "add":
            row = await service.add(
                args.event, args.url, kind=args.kind, adds=args.adds, found_by=args.found_by
            )
            body = row["details"]["post"]
            print(f"Toegevoegd bij {args.event}: {body['name']} op {row['source']}")
            print(f"    {row['published_at']}")
            print(f"    {row['title']}")
            if body.get("clipped"):
                print("    Let op: alleen het begin van de tekst kon worden gelezen (ingekort)")
            if args.place:
                await place(args.event)
        elif args.command == "place":
            await place(args.event)
        else:
            removed = await service.remove(args.event, args.url)
            print(f"Weg bij {args.event}: {removed} bericht(en)")
        if args.publish:
            await publish()
        return 0
    except PostError as exc:
        print(f"Niet gelukt: {exc}", file=sys.stderr)
        return 1


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = root.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="Lees het bericht en zet het bij het nieuwsitem")
    add.add_argument("--event", type=int, required=True)
    add.add_argument("--url", required=True)
    add.add_argument("--kind", choices=POST_KINDS, help="Wat het toevoegt aan de artikelen")
    add.add_argument("--adds", help="Eén zin: wat het bericht toevoegt aan de artikelen")
    add.add_argument("--found-by", choices=FOUND_BY, default="admin")
    add.add_argument(
        "--publish", action="store_true", help="Stuur de wijziging meteen naar Supabase"
    )
    add.add_argument("--place", action="store_true", help="Zet het meteen bij zijn invalshoek")
    placing = commands.add_parser("place", help="Zet de berichten bij hun invalshoek (LLM)")
    placing.add_argument("--event", type=int, required=True)
    placing.add_argument("--publish", action="store_true")
    remove = commands.add_parser("remove", help="Haal het bericht weg bij het nieuwsitem")
    remove.add_argument("--event", type=int, required=True)
    remove.add_argument("--url", required=True)
    remove.add_argument("--publish", action="store_true")
    listing = commands.add_parser("list", help="De berichten bij een nieuwsitem")
    listing.add_argument("--event", type=int, required=True)
    read = commands.add_parser("read", help="Lees een bericht zonder iets op te slaan")
    read.add_argument("--url", required=True)
    return root


if __name__ == "__main__":
    sys.exit(asyncio.run(main(parser().parse_args())))
