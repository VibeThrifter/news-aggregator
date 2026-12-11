#!/usr/bin/env python3
"""Store the links of stored articles with the words they stand on (source_metadata.link_refs).

Until 2026-12-10 an article kept only the pages of other sites it links to, without the words,
and an article whose text came from its feed (GeenStijl, INDEPEN, EW, De Correspondent, Vrij
Nederland, …) kept none: the feed's HTML lost its links. GeenStijl's "decennia oude traditie in
de lokale Turkse gemeenschap" linked its own earlier piece (which rested on NRC) and the analysis
wrote "geen link naar bronnen". This script fetches the pages again and stores the links of the
article text; an own link only when its words stand in the stored text. ``links`` is filled only
when the article had none.

    PYTHONPATH=. .venv/bin/python scripts/backfill_link_refs.py --days 45 --dry-run
    PYTHONPATH=. .venv/bin/python scripts/backfill_link_refs.py --event 13411

By default only articles whose text came from the feed; --all also those read from their page.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx  # noqa: E402
from sqlalchemy import select, update  # noqa: E402

from backend.app.db.models import Article, EventArticle  # noqa: E402
from backend.app.db.session import get_sessionmaker  # noqa: E402
from backend.app.ingestion import ArticleFetchError, fetch_article_html  # noqa: E402
from backend.app.ingestion.parser import (  # noqa: E402
    extract_link_refs,
    in_text,
    links_of_refs,
    site_of,
)
from backend.app.ingestion.playwright_fetch import close_browser_pool  # noqa: E402
from backend.app.ingestion.profiles import SourceProfile, load_source_profiles  # noqa: E402


def _profile_for(url: str, profiles: dict[str, SourceProfile]) -> SourceProfile | None:
    site = site_of(urlsplit(url).hostname or "")
    for profile in profiles.values():
        feed = str(profile.feed_url or "")
        if feed and site_of(urlsplit(feed).hostname or "") == site:
            return profile
    return None


async def _articles(args: argparse.Namespace) -> list[Article]:
    async with get_sessionmaker()() as session:
        stmt = select(Article).where(Article.is_international.is_not(True))
        if args.event:
            stmt = stmt.join(EventArticle, EventArticle.article_id == Article.id).where(
                EventArticle.event_id == args.event
            )
        else:
            since = datetime.now(timezone.utc) - timedelta(days=args.days)
            stmt = stmt.where(Article.published_at >= since)
        rows = (await session.execute(stmt.order_by(Article.published_at.desc()))).scalars().all()
    picked = []
    for article in rows:
        metadata = article.source_metadata if isinstance(article.source_metadata, dict) else {}
        if metadata.get("link_refs") is not None and not args.force:
            continue
        if metadata.get("talkshow") or metadata.get("press_release") or not article.content:
            continue
        if not (args.all or args.event) and not metadata.get("full_text_from_feed"):
            continue
        picked.append(article)
    return picked[: args.limit] if args.limit else picked


async def main(args: argparse.Namespace) -> None:
    articles = await _articles(args)
    print(f"{len(articles)} artikelen")
    profiles = load_source_profiles()
    stored = failed = 0
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            for article in articles:
                try:
                    html = await fetch_article_html(
                        article.url, profile=_profile_for(article.url, profiles), client=client
                    )
                except ArticleFetchError as exc:
                    failed += 1
                    print(f"  ✗ {article.id} {article.source_name}: {exc}")
                    continue
                refs = in_text(extract_link_refs(html, url=article.url), article.content or "")
                own = sum(1 for ref in refs if ref.get("own"))
                print(f"  {article.id} {article.source_name}: {len(refs)} links ({own} eigen)")
                if args.dry_run:
                    continue
                metadata = dict(article.source_metadata or {})
                metadata["link_refs"] = refs
                if not metadata.get("links") and links_of_refs(refs):
                    metadata["links"] = links_of_refs(refs)
                async with get_sessionmaker()() as session:
                    await session.execute(
                        update(Article)
                        .where(Article.id == article.id)
                        .values(source_metadata=metadata)
                    )
                    await session.commit()
                stored += 1
                await asyncio.sleep(args.pause)
    finally:
        await close_browser_pool()
    print(f"opgeslagen {stored}, mislukt {failed}{' (dry run)' if args.dry_run else ''}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=45)
    parser.add_argument(
        "--event", type=int, help="only the articles of this news item (any source)"
    )
    parser.add_argument("--all", action="store_true", help="also articles read from their page")
    parser.add_argument("--force", action="store_true", help="also articles that have link_refs")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--pause", type=float, default=1.0, help="seconds between two pages")
    parser.add_argument("--dry-run", action="store_true")
    asyncio.run(main(parser.parse_args()))
