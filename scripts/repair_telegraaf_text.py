#!/usr/bin/env python3
"""Repair stored De Telegraaf texts (2026-12-12): the intro stood only in the page's data, and some
articles hold Cloudflare's bot check as their text.

    PYTHONPATH=. .venv/bin/python scripts/repair_telegraaf_text.py --days 45 [--apply]

Per article of the period: a bot check is fetched again (the page's text, else the feed's intro);
every other text gets the feed's intro (the stored summary) in front when it lacks it, like the
ingest does now (``lead_from_feed``). Then the articles are enriched again (type kept).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select, update  # noqa: E402

from backend.app.db.models import Article  # noqa: E402
from backend.app.db.session import get_sessionmaker  # noqa: E402
from backend.app.ingestion import (  # noqa: E402
    ArticleFetchError,
    ArticleParseError,
    fetch_article_html,
    parse_article_html,
)
from backend.app.ingestion.fetcher import is_bot_check  # noqa: E402
from backend.app.ingestion.playwright_fetch import close_browser_pool  # noqa: E402
from backend.app.ingestion.profiles import load_source_profiles  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from refetch_article_text import _enrich  # noqa: E402


async def main(args: argparse.Namespace) -> None:
    since = datetime.now(timezone.utc) - timedelta(days=args.days)
    async with get_sessionmaker()() as session:
        rows = (
            await session.execute(
                select(Article.id, Article.url, Article.summary, Article.content)
                .where(Article.source_name == "De Telegraaf")
                .where(Article.published_at >= since)
                .order_by(Article.id)
            )
        ).all()
    profile = load_source_profiles()["telegraaf_rss"]
    changes: dict[int, str] = {}
    try:
        for article_id, url, summary, content in rows:
            lead = (summary or "").strip()
            text = content or ""
            if is_bot_check(text):
                try:
                    html = await fetch_article_html(url, profile=profile)
                    text = parse_article_html(html, url=url).text
                except (ArticleFetchError, ArticleParseError) as exc:
                    print(f"  {article_id}: page not read ({exc}); the feed's intro is the text")
                    text = ""
            if lead and lead[:60] not in text:
                text = f"{lead}\n{text}".strip()
            if text and text != content:
                changes[article_id] = text
    finally:
        await close_browser_pool()
    print(f"{len(rows)} articles, {len(changes)} to change")
    if not args.apply:
        return
    async with get_sessionmaker()() as session:
        for article_id, text in changes.items():
            await session.execute(update(Article).where(Article.id == article_id).values(content=text))
        await session.commit()
    print("enriched:", await _enrich(list(changes)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=45)
    parser.add_argument("--apply", action="store_true")
    asyncio.run(main(parser.parse_args()))
