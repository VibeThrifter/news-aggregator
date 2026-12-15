#!/usr/bin/env python3
"""Store the writers of stored articles (source_metadata.authors, Story 14.60).

Until 2026-12-15 an article kept only its feed's author (``source_metadata.author``): a desk as
often as a person, several writers in one string, and nothing for NOS, NU.nl, RTL Nieuws, de
Volkskrant, Trouw, Het Parool and NRC. Two ways, no LLM:

- free (default): from what is stored. The feed's author, cleaned by the rules of
  ``backend/app/ingestion/bylines.py`` (no desk, agency or outlet; "A en B" split), and for NOS the
  name line at the top of the stored text (until October 2026 "Name\\nfunction", since then glued
  as "Namefunction").
- ``--refetch``: the pages of the Dutch articles of the last ``--days`` again, the way the ingest
  fetches them (the source's profile, its headers, the Playwright route), one page at a time per
  outlet with the source's crawl delay (at least ``--pause``), at most ``--per-outlet`` pages per
  outlet. The writers the page names win over the feed's author.

Only articles without ``authors`` (``--force``: all). Nothing found = nothing written.

    PYTHONPATH=. .venv/bin/python scripts/backfill_authors.py --days 45 --dry-run
    PYTHONPATH=. .venv/bin/python scripts/backfill_authors.py --days 45
    PYTHONPATH=. .venv/bin/python scripts/backfill_authors.py --refetch --days 7 --per-outlet 200
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx  # noqa: E402
from sqlalchemy import select, update  # noqa: E402

from backend.app.db.models import Article, EventArticle  # noqa: E402
from backend.app.db.session import get_sessionmaker  # noqa: E402
from backend.app.ingestion import ArticleFetchError, fetch_article_html  # noqa: E402
from backend.app.ingestion.bylines import (  # noqa: E402
    authors_from_feed,
    extract_authors,
    nos_name_lines,
)
from backend.app.ingestion.fetcher import is_bot_check  # noqa: E402
from backend.app.ingestion.parser import site_of  # noqa: E402
from backend.app.ingestion.playwright_fetch import close_browser_pool  # noqa: E402
from backend.app.ingestion.profiles import SourceProfile, load_source_profiles  # noqa: E402

# A bot check bigger than ``is_bot_check`` looks at (De Telegraaf's Cloudflare page is 45 kB)
BOT_PAGE_MARKERS = ("Performing security verification", "Just a moment...")


def _profile_for(url: str, profiles: dict[str, SourceProfile]) -> SourceProfile | None:
    site = site_of(urlsplit(url).hostname or "")
    for profile in profiles.values():
        feed = str(profile.feed_url or "")
        if feed and site_of(urlsplit(feed).hostname or "") == site:
            return profile
    return None


def _skip(article: Article) -> bool:
    meta = article.source_metadata if isinstance(article.source_metadata, dict) else {}
    return bool(
        meta.get("talkshow")
        or meta.get("press_release")
        or meta.get("media_type") in ("talkshow", "persbericht")
    )


async def _articles(args: argparse.Namespace) -> list[Article]:
    async with get_sessionmaker()() as session:
        stmt = select(Article).where(Article.is_international.is_not(True))
        if args.event:
            stmt = stmt.join(EventArticle, EventArticle.article_id == Article.id).where(
                EventArticle.event_id == args.event
            )
        else:
            since = datetime.now(timezone.utc) - timedelta(days=args.days)
            stmt = stmt.where(Article.fetched_at >= since)
        if args.source:
            stmt = stmt.where(Article.source_name == args.source)
        stmt = stmt.order_by(Article.fetched_at.desc(), Article.id.desc())
        rows = (await session.execute(stmt)).scalars().all()
    picked = []
    for article in rows:
        meta = article.source_metadata if isinstance(article.source_metadata, dict) else {}
        if _skip(article) or (isinstance(meta.get("authors"), list) and not args.force):
            continue
        picked.append(article)
    return picked[: args.limit] if args.limit else picked


def free_authors(article: Article) -> list[dict[str, str]]:
    """The writers from what is stored: the feed's author, else NOS's name line in the text."""

    meta = article.source_metadata if isinstance(article.source_metadata, dict) else {}
    writers = authors_from_feed(meta.get("author"), article.source_name)
    if not writers and article.source_name == "NOS":
        writers = nos_name_lines(article.content)
    return writers


async def _store(article: Article, writers: list[dict[str, str]]) -> None:
    meta = dict(article.source_metadata or {})
    meta["authors"] = writers
    meta["author"] = writers[0]["name"]
    async with get_sessionmaker()() as session:
        await session.execute(
            update(Article).where(Article.id == article.id).values(source_metadata=meta)
        )
        await session.commit()


def _show(article: Article, writers: list[dict[str, Any]], how: str) -> str:
    names = "; ".join(
        ", ".join(part for part in (w["name"], w.get("role"), w.get("outlet")) if part)
        for w in writers
    )
    return f"  {article.id} {article.source_name} [{how}]: {names or '-'}"


async def run_free(args: argparse.Namespace, articles: list[Article]) -> None:
    found: Counter[str] = Counter()
    total: Counter[str] = Counter()
    for article in articles:
        total[article.source_name or "?"] += 1
        writers = free_authors(article)
        if not writers:
            continue
        found[article.source_name or "?"] += 1
        if args.verbose:
            print(_show(article, writers, "opgeslagen" if not args.dry_run else "gevonden"))
        if not args.dry_run:
            await _store(article, writers)
    for source in sorted(total, key=lambda s: -total[s]):
        print(f"{source:28} {found[source]:5} van {total[source]:5}")
    suffix = " (dry run, niets geschreven)" if args.dry_run else ""
    print(f"met schrijver {sum(found.values())} van {sum(total.values())}{suffix}")


async def _refetch_outlet(
    args: argparse.Namespace,
    source: str,
    articles: list[Article],
    profiles: dict[str, SourceProfile],
    counts: dict[str, Counter[str]],
) -> None:
    profile = _profile_for(articles[0].url, profiles)
    headers = {
        "User-Agent": profile.user_agent if profile and profile.user_agent else "News360Ingest/0.1"
    }
    if profile and profile.headers:
        headers.update(profile.headers)
    delay = max(args.pause, float(profile.crawl_delay or 0) if profile else 0.0)
    count = counts[source]
    async with httpx.AsyncClient(timeout=20.0, headers=headers, follow_redirects=True) as client:
        for article in articles:
            meta = article.source_metadata if isinstance(article.source_metadata, dict) else {}
            try:
                html = await fetch_article_html(article.url, profile=profile, client=client)
            except ArticleFetchError as exc:
                count["mislukt"] += 1
                print(f"  ✗ {article.id} {source}: {str(exc)[:120]}", flush=True)
                await asyncio.sleep(delay)
                continue
            if is_bot_check(html) or any(marker in html for marker in BOT_PAGE_MARKERS):
                count["botcontrole"] += 1
                await asyncio.sleep(delay)
                continue
            writers = extract_authors(
                html, url=article.url, source_name=source, feed_author=meta.get("author")
            ) or free_authors(article)
            count["gelezen"] += 1
            if writers:
                count["met schrijver"] += 1
                if not args.dry_run:
                    await _store(article, writers)
            if args.verbose:
                print(_show(article, writers, "pagina"), flush=True)
            await asyncio.sleep(delay)


async def run_refetch(args: argparse.Namespace, articles: list[Article]) -> None:
    by_source: dict[str, list[Article]] = defaultdict(list)
    for article in articles:
        if len(by_source[article.source_name or "?"]) < args.per_outlet:
            by_source[article.source_name or "?"].append(article)
    print(f"{sum(len(v) for v in by_source.values())} pagina's van {len(by_source)} bronnen")
    profiles = load_source_profiles()
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    try:
        await asyncio.gather(
            *(
                _refetch_outlet(args, source, items, profiles, counts)
                for source, items in by_source.items()
            )
        )
    finally:
        await close_browser_pool()
    for source in sorted(by_source):
        count = counts[source]
        print(
            f"{source:28} gelezen {count['gelezen']:4}  met schrijver {count['met schrijver']:4}"
            f"  mislukt {count['mislukt']:3}  botcontrole {count['botcontrole']:3}"
        )
    if args.dry_run:
        print("(dry run, niets geschreven)")


async def main(args: argparse.Namespace) -> None:
    articles = await _articles(args)
    print(f"{len(articles)} artikelen zonder schrijvers")
    if args.refetch:
        await run_refetch(args, articles)
    else:
        await run_free(args, articles)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=45, help="articles fetched in the last N days")
    parser.add_argument("--event", type=int, help="only the articles of this news item")
    parser.add_argument("--source", help="only this outlet (source_name)")
    parser.add_argument("--refetch", action="store_true", help="read the pages again")
    parser.add_argument("--per-outlet", type=int, default=200, help="pages per outlet (refetch)")
    parser.add_argument("--pause", type=float, default=2.0, help="seconds between two pages")
    parser.add_argument("--force", action="store_true", help="also articles that have authors")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--verbose", action="store_true", help="one line per article")
    parser.add_argument("--dry-run", action="store_true")
    asyncio.run(main(parser.parse_args()))
