"""Vind meer op X (Story 14.50): search posts about one news item, without the backend.

Free: Google (`site:x.com`, in a browser) and Bluesky. Grok joins only with the switch
`x_search_paid` on. Reads and checks every post; `--store` keeps what adds something and
`--publish` sends it to Supabase at once (the backend's publisher does that when it runs).

    PYTHONPATH=. .venv/bin/python scripts/find_posts.py 13036
    PYTHONPATH=. .venv/bin/python scripts/find_posts.py 13036 --store --publish
"""

from __future__ import annotations

import argparse
import asyncio
import json

from dotenv import load_dotenv

load_dotenv()

from backend.app.services.x_sources import PostSearchError, get_post_finder  # noqa: E402


async def main(args: argparse.Namespace) -> int:
    try:
        result = await get_post_finder().find(
            args.event, dry_run=not args.store, grok=not args.no_grok
        )
    except PostSearchError as exc:
        print(exc)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    else:
        print(f"{result['event_id']} {result['title']}")
        print(
            f"gevonden {result['found']} (Google {result.get('google_found', 0)}, "
            f"Bluesky {result.get('bluesky_found', 0)}, Grok {result.get('grok_found', 0)}), "
            f"afgevallen {len(result['dropped'])}, getoetst {result['checked']}, "
            f"behouden {len(result['kept'])}, opgeslagen {result['stored']}; betaald: {result['paid']}"
        )
        for key in ("google", "bluesky"):
            if key in result:
                print(f"  {key}: {result[key]}")
        for post in result["kept"]:
            print(f"+ {post['kind']:12} {post['writer']} ({post['found_by']}) {post['url']}")
            print(f"    {post['adds']}")
        for post in result["rejected"]:
            print(f"- {post['writer']} ({post['found_by']}) {post['url']}")
    if args.store and args.publish and result["stored"]:
        from backend.app.services.publish_service import get_publish_service

        await get_publish_service().publish_once()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("event", type=int)
    parser.add_argument("--store", action="store_true", help="keep what adds something")
    parser.add_argument("--publish", action="store_true", help="send to Supabase now")
    parser.add_argument("--no-grok", action="store_true", help="never the paid search")
    parser.add_argument("--json", action="store_true")
    raise SystemExit(asyncio.run(main(parser.parse_args())))
