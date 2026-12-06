"""Story 14.49: a random sample of what the coverage reading finds, to judge by hand (read-only).

    PYTHONPATH=. .venv/bin/python scripts/measure_coverage_sample.py --days 45 --speaks 60 --silent 20 --seed 1

Prints "speaks" cells with the sentence that made them one, and "silent" cells with the news item's
title and the headlines of that outlet in those days that share one distinctive word (near misses).
"""

from __future__ import annotations

import argparse
import asyncio
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from backend.app.db.models import Article, Event, EventArticle
from backend.app.services.event_coverage import EventCoverageService


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=45)
    parser.add_argument("--speaks", type=int, default=60)
    parser.add_argument("--silent", type=int, default=20)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--min-outlets", type=int, default=2)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    service = EventCoverageService()
    since = datetime.now(timezone.utc) - timedelta(days=args.days)
    async with service._session() as session:
        rows = (
            await session.execute(
                select(Event.id)
                .join(EventArticle, EventArticle.event_id == Event.id)
                .join(Article, Article.id == EventArticle.article_id)
                .where(Event.first_seen_at >= since, Article.is_international.is_not(True))
                .group_by(Event.id)
                .having(func.count(func.distinct(Article.source_name)) >= args.min_outlets)
            )
        ).scalars()
        ids = [int(i) for i in rows]
    rng.shuffle(ids)
    speaks, silent, stats = (
        [],
        [],
        {
            "events": 0,
            "voices": 0,
            "speak_cells": 0,
            "named_cells": 0,
            "silent": 0,
            "elsewhere": 0,
            "with_silent": 0,
        },
    )
    for event_id in ids[:150]:
        coverage = await service.compute(event_id, with_evidence=True)
        if not coverage:
            continue
        stats["events"] += 1
        stats["voices"] += len(coverage["voices"])
        for voice in coverage["voices"]:
            for cell in voice["outlets"]:
                stats["speak_cells" if cell["speaks"] else "named_cells"] += 1
        for item in coverage["evidence"]:
            speaks.append((event_id, item))
        if coverage["silent"]:
            stats["with_silent"] += 1
            stats["silent"] += len(coverage["silent"]["silent"])
            stats["elsewhere"] += len(coverage["silent"]["elsewhere"])
            for outlet in coverage["silent"]["silent"]:
                silent.append((event_id, outlet, coverage["silent"]["have"]))
    print(stats)
    print("\n== SPEAKS")
    for n, (event_id, item) in enumerate(rng.sample(speaks, min(args.speaks, len(speaks))), 1):
        print(
            f"{n}. [{event_id}] {item['name']} ({item['kind']}) @ {item['outlet']} [{item['verb']}]\n     {(item['sentence'] or '')[:330]}"
        )
    print("\n== SILENT")
    async with service._session() as session:
        for n, (event_id, outlet, have) in enumerate(
            rng.sample(silent, min(args.silent, len(silent))), 1
        ):
            titles = (
                await session.execute(
                    select(Article.title, Article.source_name)
                    .join(EventArticle, EventArticle.article_id == Article.id)
                    .where(EventArticle.event_id == event_id, Article.is_international.is_not(True))
                    .limit(3)
                )
            ).all()
            print(f"{n}. [{event_id}] zwijgt: {outlet} | hebben: {', '.join(have)}")
            for title, source in titles:
                print(f"     {source}: {title[:110]}")


if __name__ == "__main__":
    asyncio.run(main())
