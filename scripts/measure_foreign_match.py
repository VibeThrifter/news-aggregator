#!/usr/bin/env python3
"""Measure the foreign feed match (Story 9.8) before an outlet is switched on. Writes nothing to
the database; it does ask the LLM (one short call per headline with a candidate).

History (the outlet's daily sitemap; the pages give headline, intro and time, as the feed does):

    PYTHONPATH=. .venv/bin/python scripts/measure_foreign_match.py --feed aljazeera \
        --sitemap 'https://www.aljazeera.com/sitemap.xml?yyyy={y}&mm={m:02d}&dd={d:02d}' \
        --days 2026-11-17,2026-11-18,2026-11-19 --until 2026-11-19T12:00 --out run.json

Live (the current feed against the current news; needs the news to be fetched):

    PYTHONPATH=. .venv/bin/python scripts/measure_foreign_match.py --feed aljazeera --live \
        --out run.json

Then ``--blind run.json`` writes the cases for a judge without the verdicts or the scores, and
``--score run.json labels.json`` compares the judge's labels (``{"<case>": "ITEM_2" | "NONE"}``)
with the verdicts: precision of the links (the gate: at least 90 %) and how many of the judge's
links the LLM made.

History builds the candidates as the job would have seen them: every news item that existed a day
after the headline, with a Dutch article from 48 hours before to 24 hours after it, nearest
centroid first (cosine, the same embedding of headline and intro).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
import numpy as np  # noqa: E402
import trafilatura  # noqa: E402
from sqlalchemy import select  # noqa: E402

from backend.app.db.models import Article, Event, EventArticle  # noqa: E402
from backend.app.db.session import get_sessionmaker  # noqa: E402
from backend.app.feeds.base import FeedItem  # noqa: E402
from backend.app.feeds.foreign import canonical_url, load_foreign_feeds  # noqa: E402
from backend.app.services.foreign_feeds import (  # noqa: E402
    DUTCH_WINDOW,
    LLM_TOP_N,
    MIN_SIMILARITY,
    Candidate,
    ForeignFeedService,
    embedding_text,
)

BROWSER = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0 Safari/537.36"
)


def _meta(page: str, name: str) -> str | None:
    for pattern in (
        rf'<meta[^>]+(?:property|name)="{re.escape(name)}"[^>]+content="([^"]*)"',
        rf'<meta[^>]+content="([^"]*)"[^>]+(?:property|name)="{re.escape(name)}"',
    ):
        found = re.search(pattern, page, re.IGNORECASE)
        if found:
            import html

            return html.unescape(found.group(1)).strip()
    return None


async def history_items(feed, template: str, days: list[date], until: datetime | None, limit: int):
    """Headline, intro, time and text of the outlet's pages of these days (sitemap order)."""

    urls: list[str] = []
    async with httpx.AsyncClient(
        headers={"User-Agent": BROWSER}, timeout=30, follow_redirects=True
    ) as client:
        for day in days:
            sitemap = await client.get(template.format(y=day.year, m=day.month, d=day.day))
            urls += [canonical_url(u) for u in re.findall(r"<loc>([^<]+)</loc>", sitemap.text)]
        urls = [u for u in dict.fromkeys(urls) if not feed.skips(u)]
        items: list[tuple[FeedItem, str | None]] = []
        for url in urls:
            if len(items) >= limit:
                break
            try:
                page = (await client.get(url)).text
            except httpx.HTTPError:
                continue
            title = _meta(page, "og:title")
            published = _meta(page, "article:published_time") or _meta(page, "datePublished")
            if not title or not published:
                found = re.search(r'"datePublished"\s*:\s*"([^"]+)"', page)
                published = published or (found.group(1) if found else None)
            if not title or not published:
                continue
            moment = datetime.fromisoformat(published.replace("Z", "+00:00"))
            moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
            if until and moment > until:
                continue
            summary = _meta(page, "og:description") or _meta(page, "description")
            text = trafilatura.extract(
                page, favor_precision=True, include_comments=False, include_tables=False
            )
            items.append(
                (
                    FeedItem(
                        guid=url,
                        url=url,
                        title=title,
                        summary=summary,
                        published_at=moment,
                        source_metadata={},
                    ),
                    text,
                )
            )
            await asyncio.sleep(0.3)
    return items


async def history_candidates(session, embedding: list[float], moment: datetime) -> list[Candidate]:
    """The items the job would have had as candidates during the day after the headline."""

    vector = np.asarray(embedding, dtype=np.float32)
    vector /= np.linalg.norm(vector) or 1.0
    start, end = moment - DUTCH_WINDOW, moment + timedelta(hours=24)
    rows = await session.execute(
        select(EventArticle.event_id, Article)
        .join(Article, Article.id == EventArticle.article_id)
        .join(Event, Event.id == EventArticle.event_id)
        .where(
            Article.is_international.is_(False),
            Event.first_seen_at <= end,
            Event.first_seen_at >= start - timedelta(days=3),
        )
    )
    articles: dict[int, list[Article]] = {}
    for event_id, article in rows.all():
        articles.setdefault(event_id, []).append(article)
    current = [
        event_id
        for event_id, items in articles.items()
        if any(start <= _aware(a.published_at or a.fetched_at) <= end for a in items)
    ]
    if not current:
        return []
    events = (await session.execute(select(Event).where(Event.id.in_(current)))).scalars().all()
    scored = []
    for event in events:
        if not event.centroid_embedding:
            continue
        centroid = np.asarray(event.centroid_embedding, dtype=np.float32)
        norm = np.linalg.norm(centroid)
        if not norm:
            continue
        similarity = float(vector @ (centroid / norm))
        if similarity >= MIN_SIMILARITY:
            scored.append(
                Candidate(event=event, similarity=similarity, articles=articles[event.id])
            )
    scored.sort(key=lambda c: c.similarity, reverse=True)
    return scored[:LLM_TOP_N]


def _aware(value: datetime | None) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _case(judgement, item: FeedItem, text: str | None) -> dict[str, Any]:
    return {
        "url": item.url,
        "title": item.title,
        "summary": item.summary,
        "published_at": item.published_at.isoformat(),
        "text_start": (text or "")[:600],
        "status": judgement.status,
        "choice": judgement.choice,
        "reason": judgement.reason,
        "candidates": [
            {
                "event_id": c.event.id,
                "similarity": round(c.similarity, 3),
                "headline": c.event.title,
                "articles": [
                    {"source": a.source_name, "title": a.title, "start": (a.content or "")[:200]}
                    for a in sorted(c.articles, key=lambda a: _aware(a.published_at), reverse=True)[
                        :4
                    ]
                ],
            }
            for c in judgement.candidates
        ],
    }


async def run(args) -> None:
    feed = next(f for f in load_foreign_feeds() if f.id == args.feed)
    if args.live:
        service = ForeignFeedService(feeds=[feed])
        result = await service.run_cycle(dry_run=True, max_asks=args.limit)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1))
        print({k: v for k, v in result.items() if k != "judgements"})
        return

    days = [date.fromisoformat(d) for d in args.days.split(",")]
    until = datetime.fromisoformat(args.until).replace(tzinfo=timezone.utc) if args.until else None
    items = await history_items(feed, args.sitemap, days, until, args.limit)
    print(f"{len(items)} headlines read")
    texts = {item.url: text for item, text in items}

    async def cached_text(url: str) -> str | None:
        return texts.get(url)

    service = ForeignFeedService(feeds=[feed], text_fetcher=cached_text)
    cases = []
    async with get_sessionmaker()() as session:
        for number, (item, text) in enumerate(items, 1):
            embedding = await service.embedder.embed(embedding_text(item))
            candidates = await history_candidates(session, embedding, item.published_at)
            judgement = await service.judge(
                feed, item, now=item.published_at, candidates=candidates, may_ask=not args.no_llm
            )
            cases.append(_case(judgement, item, text))
            if number % 20 == 0:
                print(f"{number}/{len(items)}", flush=True)
    args.out.write_text(json.dumps({"feed": feed.id, "cases": cases}, ensure_ascii=False, indent=1))
    asked = [c for c in cases if c["status"] in ("same_news", "other_news")]
    print(
        f"{len(cases)} headlines, {sum(1 for c in cases if c['candidates'])} with a candidate, "
        f"{len(asked)} verdicts, {sum(1 for c in asked if c['choice'])} linked"
    )


def blind(path: Path, out: Path) -> None:
    """The cases with a candidate, without verdict, reason or scores, candidates in id order."""

    data = json.loads(path.read_text())
    cases = {}
    for number, case in enumerate(data["cases"]):
        if not case["candidates"]:
            continue
        cases[str(number)] = {
            "foreign_article": {
                "title": case["title"],
                "intro": case["summary"],
                "published_at": case["published_at"][:16],
                "text_start": case["text_start"],
            },
            "items": {
                f"ITEM_{i}": {"headline": c["headline"], "articles": c["articles"]}
                for i, c in enumerate(case["candidates"], 1)
            },
        }
    out.write_text(json.dumps(cases, ensure_ascii=False, indent=1))
    print(f"{len(cases)} cases for the judge in {out}")


def score(path: Path, labels_path: Path) -> None:
    data = json.loads(path.read_text())
    labels = json.loads(labels_path.read_text())
    linked = correct = judge_links = found = verdicts = 0
    wrong = []
    for key, label in labels.items():
        case = data["cases"][int(key)]
        if case["choice"] is None:
            continue
        verdicts += 1
        judge_choice = 0 if label.upper() == "NONE" else int(label.split("_")[1])
        if case["choice"]:
            linked += 1
            if case["choice"] == judge_choice:
                correct += 1
            else:
                wrong.append((key, case["title"], case["choice"], judge_choice, case["reason"]))
        if judge_choice:
            judge_links += 1
            if case["choice"] == judge_choice:
                found += 1
            elif not case["choice"]:
                wrong.append((key, case["title"], case["choice"], judge_choice, case["reason"]))
    print(f"verdicts compared: {verdicts}")
    print(
        f"links made: {linked}, judge agrees: {correct} -> precision {correct / linked:.1%}"
        if linked
        else "no links"
    )
    print(
        f"judge's links: {judge_links}, LLM made {found} -> recall {found / judge_links:.1%}"
        if judge_links
        else ""
    )
    for row in wrong:
        print("  disagree", row)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--feed", default="aljazeera")
    parser.add_argument("--sitemap")
    parser.add_argument("--days")
    parser.add_argument("--until")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--limit", type=int, default=250)
    parser.add_argument("--no-llm", action="store_true", help="only the candidates")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--blind", nargs=2, type=Path, metavar=("RUN", "OUT"))
    parser.add_argument("--score", nargs=2, type=Path, metavar=("RUN", "LABELS"))
    args = parser.parse_args()
    if args.blind:
        blind(*args.blind)
    elif args.score:
        score(*args.score)
    else:
        asyncio.run(run(args))


if __name__ == "__main__":
    main()
