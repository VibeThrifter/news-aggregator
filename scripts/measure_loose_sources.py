"""Nog niet in de krant: what do the sources that are no main source hold that no main source brings?

Reads the local database only, no LLM, writes nothing. Per kind (press release, talk show topic,
Kamervraag, article of a small outlet) it counts what no main source covers, and lists the groups
in which two independent sources are about the same thing (rule 1 of the plan).

    PYTHONPATH=. .venv/bin/python scripts/measure_loose_sources.py --since 2026-10-20 --out groups.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
from sqlalchemy import text

from backend.app.db.session import get_sessionmaker
from backend.app.services.press_releases import TOPIC_MIN, topic_text, topic_vectorizer

BEFORE = timedelta(days=1)
AFTER = timedelta(days=3)
PAIR_DAYS = timedelta(days=3)


@dataclass
class Item:
    kind: str  # persbericht | talkshow | kamervraag | outlet
    sender: str
    title: str
    body: str
    when: datetime
    ref: str
    event_id: int | None = None
    covered: float = 0.0  # best score against a main source's article around it
    hours_to_main: float | None = None


async def load(since: datetime) -> tuple[list[Any], set[str], list[Item]]:
    async with get_sessionmaker()() as session:
        main = set(
            (
                await session.execute(
                    text("SELECT display_name FROM news_sources WHERE is_main_source")
                )
            ).scalars()
        )
        articles = (
            await session.execute(
                text(
                    "SELECT a.id, a.title, a.source_name, left(a.content, 4000) AS content,"
                    " a.published_at, ea.event_id, a.source_metadata->'talkshow' IS NOT NULL AS talk"
                    " FROM articles a LEFT JOIN event_articles ea ON ea.article_id = a.id"
                    " WHERE NOT a.is_international AND a.published_at >= :s"
                    " AND length(a.content) > 200"
                ),
                {"s": since - BEFORE},
            )
        ).all()
        main_events = {a.event_id for a in articles if a.source_name in main and a.event_id}
        items: list[Item] = []
        for a in articles:
            if a.source_name in main or a.talk or a.published_at < since:
                continue
            if a.event_id in main_events:
                continue
            items.append(
                Item("outlet", a.source_name, a.title, a.content, a.published_at, f"a{a.id}", a.event_id)
            )
        releases = (
            await session.execute(
                text(
                    "SELECT p.url, p.publisher, p.title, left(p.text, 4000) AS body, p.published_at,"
                    " (SELECT min(d.event_id) FROM event_documents d WHERE d.url = p.url"
                    "  AND d.source = 'persbericht') AS event_id"
                    " FROM press_releases p WHERE p.published_at >= :s AND p.publisher <> 'ajax'"
                ),
                {"s": since},
            )
        ).all()
        for r in releases:
            if r.event_id in main_events:
                continue
            items.append(
                Item("persbericht", r.publisher, r.title, r.body, r.published_at, r.url, r.event_id)
            )
        videos = (
            await session.execute(
                text(
                    "SELECT video_id, show, published_at, parts FROM talkshow_videos"
                    " WHERE jsonb_typeof(parts) = 'array' AND published_at >= :s"
                ),
                {"s": since},
            )
        ).all()
        for v in videos:
            for part in v.parts:
                if not part.get("news") or part.get("event_id") in main_events:
                    continue
                items.append(
                    Item(
                        "talkshow",
                        v.show,
                        part.get("headline") or part.get("topic") or "",
                        f"{part.get('topic') or ''} {part.get('text') or ''}",
                        v.published_at,
                        f"{v.video_id}#{part.get('index')}",
                        part.get("event_id"),
                    )
                )
        questions = (
            await session.execute(
                text(
                    "SELECT q.identifier, q.title, q.askers, q.published_at FROM"
                    " parliament_questions_read q WHERE q.published_at >= :s AND NOT EXISTS"
                    " (SELECT 1 FROM event_documents d WHERE d.source = 'kamervragen'"
                    "  AND d.url = q.url)"
                ),
                {"s": since},
            )
        ).all()
        for q in questions:
            items.append(
                Item("kamervraag", "Tweede Kamer", q.title, "", q.published_at, q.identifier)
            )
    return articles, main, items


def measure(since: datetime, articles: list[Any], main: set[str], items: list[Item]) -> dict[str, Any]:
    vectorizer = topic_vectorizer().fit([topic_text(a.title, a.content) for a in articles])
    main_articles = [a for a in articles if a.source_name in main]
    m = vectorizer.transform([topic_text(a.title, a.content) for a in main_articles])
    x = vectorizer.transform([topic_text(i.title, i.body) for i in items])
    times = np.array([a.published_at.timestamp() for a in main_articles])
    scores = (x @ m.T).toarray()
    for row, item in zip(scores, items, strict=True):
        t = item.when.timestamp()
        window = (times >= t - BEFORE.total_seconds()) & (times < t + AFTER.total_seconds())
        if window.any():
            masked = np.where(window, row, 0.0)
            item.covered = float(masked.max())
            hit = np.where(masked >= TOPIC_MIN)[0]
            if len(hit):
                item.hours_to_main = round((times[hit].min() - t) / 3600, 1)

    loose = [i for i in items if i.covered < TOPIC_MIN]
    lx = vectorizer.transform([topic_text(i.title, i.body) for i in loose])
    pair = (lx @ lx.T).toarray()
    parent = list(range(len(loose)))

    def find(n: int) -> int:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for a in range(len(loose)):
        for b in range(a + 1, len(loose)):
            if pair[a, b] < TOPIC_MIN or loose[a].sender == loose[b].sender:
                continue
            if abs(loose[a].when - loose[b].when) > PAIR_DAYS:
                continue
            parent[find(a)] = find(b)
    groups: dict[int, list[int]] = defaultdict(list)
    for n in range(len(loose)):
        groups[find(n)].append(n)
    found = []
    for members in groups.values():
        if len({loose[n].sender for n in members}) < 2:
            continue
        best = max(pair[a, b] for a in members for b in members if a != b)
        found.append(
            {
                "score": round(float(best), 3),
                "kinds": sorted({loose[n].kind for n in members}),
                "items": [
                    {
                        "kind": loose[n].kind,
                        "sender": loose[n].sender,
                        "when": loose[n].when.isoformat()[:16],
                        "title": loose[n].title[:140],
                        "ref": loose[n].ref,
                        "main_score": round(loose[n].covered, 2),
                    }
                    for n in sorted(members, key=lambda n: loose[n].when)
                ],
            }
        )
    found.sort(key=lambda g: -g["score"])

    per_kind: dict[str, Any] = {}
    for kind in ("persbericht", "talkshow", "kamervraag", "outlet"):
        of = [i for i in items if i.kind == kind]
        per_kind[kind] = {
            "all": len(of),
            "loose": sum(1 for i in of if i.covered < TOPIC_MIN),
            "senders": dict(Counter(i.sender for i in of if i.covered < TOPIC_MIN).most_common(8)),
        }
    waits = sorted(
        i.hours_to_main for i in items if i.kind == "persbericht" and i.hours_to_main is not None
    )
    return {
        "since": since.isoformat()[:10],
        "per_kind": per_kind,
        "hours_release_to_main": {
            "n": len(waits),
            "median": waits[len(waits) // 2] if waits else None,
            "p90": waits[int(len(waits) * 0.9)] if waits else None,
        },
        "groups": found,
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default="2026-10-20")
    parser.add_argument("--out")
    args = parser.parse_args()
    since = datetime.fromisoformat(args.since).replace(tzinfo=timezone.utc)
    articles, main_sources, items = await load(since)
    result = measure(since, articles, main_sources, items)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in result.items() if k != "groups"}, ensure_ascii=False, indent=1))
    print("groups:", len(result["groups"]), dict(Counter("+".join(g["kinds"]) for g in result["groups"])))
    for group in result["groups"]:
        print(f"\n{group['score']}")
        for item in group["items"]:
            print(f"  {item['kind']:11} {item['sender'][:22]:22} {item['when'][5:]} {item['title'][:95]}")


if __name__ == "__main__":
    asyncio.run(main())
