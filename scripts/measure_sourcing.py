"""Waar heeft het artikel het van? (Story 14.59, gate A): is the no-AI reader right?

``backend/app/nlp/sourcing.py`` reads per article the press agency, other medium, own contact or
anonymous sources it names as its source, and whether the sentence points back to older reporting.
This script draws readings for two blind judges and scores their verdicts.

Without the backend; nothing is stored in the database. Output in data/sourcing-measure/ (not in git:
it holds article sentences).

    # how often each kind is read, per outlet and per news item
    PYTHONPATH=. .venv/bin/python scripts/measure_sourcing.py stats --since 2026-11-15
    # 120 readings for the judges (judge.json has no verdict of the reader) and 40 articles for recall
    PYTHONPATH=. .venv/bin/python scripts/measure_sourcing.py sample --since 2026-11-15
    # the judges' answers in judge-a.json and judge-b.json: precision, earlier, agreement, recall
    PYTHONPATH=. .venv/bin/python scripts/measure_sourcing.py score

A judge answers per reading {"id": …, "source": true|false, "earlier": true|false} and per recall
article {"article_id": …, "sources": ["ANP", "NOS", …]}. Gate: 90 % of the readings name that
source as the source of what the sentence says, and the reader's "earlier" agrees with the judges in
90 %. Recall is reported, not a gate.
"""

# ruff: noqa: E501, T201, S311
from __future__ import annotations

import argparse
import asyncio
import json
import random
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select

from backend.app.db.models import Article, Event, EventArticle, NewsSource
from backend.app.db.session import get_sessionmaker
from backend.app.nlp.sourcing import fold, item_sourcing
from backend.app.services.event_coverage import EXTRA_MEDIA, is_talkshow

OUT = Path(__file__).resolve().parent.parent / "data" / "sourcing-measure"
OUT.mkdir(parents=True, exist_ok=True)
# Of every kind at most this share of the sample, so a common kind does not fill it
SAMPLE_SIZE = 120
RECALL_SIZE = 40


async def load(since: str) -> tuple[dict[int, list[dict[str, Any]]], list[str]]:
    start = datetime.fromisoformat(since).replace(tzinfo=timezone.utc)
    async with get_sessionmaker()() as session:
        media = [
            str(n) for (n,) in (await session.execute(select(NewsSource.display_name))).all() if n
        ]
        rows = await session.execute(
            select(
                EventArticle.event_id,
                Event.title,
                Article.id,
                Article.source_name,
                Article.title,
                Article.content,
                Article.source_metadata,
                Article.published_at,
            )
            .join(Article, Article.id == EventArticle.article_id)
            .join(Event, Event.id == EventArticle.event_id)
            .where(
                Event.first_seen_at >= start,
                Event.merged_into_event_id.is_(None),
                or_(Article.is_international.is_(False), Article.is_international.is_(None)),
            )
        )
        items: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for event_id, event_title, aid, source, title, content, meta, published in rows.all():
            article = {
                "id": aid,
                "event_id": event_id,
                "event_title": event_title,
                "source_name": source,
                "title": title,
                "content": content,
                "source_metadata": meta,
                "published_at": published.isoformat() if published else None,
            }
            if content and not is_talkshow(article):
                items[event_id].append(article)
    return items, media + EXTRA_MEDIA


def read_all(items: dict[int, list[dict[str, Any]]], media: list[str]) -> list[dict[str, Any]]:
    readings: list[dict[str, Any]] = []
    for event_id, articles in items.items():
        by_id = {a["id"]: a for a in articles}
        outlets = {a["source_name"] for a in articles}
        for article_id, found in item_sourcing(articles, media).items():
            article = by_id[article_id]
            for reading in found:
                readings.append(
                    {
                        **reading,
                        "article_id": article_id,
                        "event_id": event_id,
                        "outlet_of_article": article["source_name"],
                        "headline": article["title"],
                        "event_title": article["event_title"],
                        "item_outlets": len(outlets),
                    }
                )
    return readings


async def stats(since: str) -> None:
    items, media = await load(since)
    readings = read_all(items, media)
    print(
        f"{len(items)} news items, {sum(len(a) for a in items.values())} Dutch written articles, {len(readings)} readings"
    )
    print("per kind:", Counter(r["kind"] for r in readings).most_common())
    print(
        "earlier:",
        sum(1 for r in readings if r.get("earlier")),
        "| whole text of an agency:",
        sum(1 for r in readings if r.get("whole")),
    )
    for minimum in (1, 2, 3):
        group = {e: a for e, a in items.items() if len({x["source_name"] for x in a}) >= minimum}
        with_kind: Counter[str] = Counter()
        for event_id in group:
            kinds = {r["kind"] for r in readings if r["event_id"] == event_id}
            for kind in kinds:
                with_kind[kind] += 1
            if kinds:
                with_kind["any"] += 1
        print(
            f"items with {minimum}+ outlets: {len(group)}",
            {k: f"{v} ({100 * v / max(1, len(group)):.0f} %)" for k, v in with_kind.most_common()},
        )
    names = Counter(
        r.get("name") for r in readings if r["kind"] == "medium" and not r.get("outlet")
    )
    print("named media not in their item:", names.most_common(25))
    per_outlet = Counter((r["outlet_of_article"], r["kind"]) for r in readings)
    print("per outlet:", per_outlet.most_common(25))


async def sample(since: str, seed: int) -> None:
    items, media = await load(since)
    readings = read_all(items, media)
    rng = random.Random(seed)
    # Datelines are trivially right: a few of them; the rest spread over the kinds
    by_kind: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for reading in readings:
        by_kind["dateline" if reading.get("whole") else reading["kind"]].append(reading)
    quota = {"dateline": 8, "persbureau": 25, "medium": 50, "eigen": 17, "anoniem": 20}
    drawn: list[dict[str, Any]] = []
    for kind, n in quota.items():
        pool = by_kind.get(kind, [])
        drawn += rng.sample(pool, min(n, len(pool)))
    rng.shuffle(drawn)
    for number, reading in enumerate(drawn, start=1):
        reading["id"] = number
    (OUT / "sample.json").write_text(json.dumps(drawn, ensure_ascii=False, indent=1))
    judge = [
        {
            "id": r["id"],
            "outlet_of_article": r["outlet_of_article"],
            "headline": r["headline"],
            "sentence": r["sentence"],
            "named_source": r.get("name") or r["outlet_of_article"],
            "kind": {
                "persbureau": "persbureau",
                "medium": "ander medium",
                "eigen": "het medium zelf (eigen navraag)",
                "anoniem": "anonieme bronnen",
            }[r["kind"]],
        }
        for r in drawn
    ]
    (OUT / "judge.json").write_text(json.dumps(judge, ensure_ascii=False, indent=1))
    # Recall: whole articles of items with 2+ outlets, the judges list every source they name
    pool = [
        a for arts in items.values() if len({x["source_name"] for x in arts}) >= 2 for a in arts
    ]
    recall = rng.sample(pool, min(RECALL_SIZE, len(pool)))
    (OUT / "recall.json").write_text(
        json.dumps(
            [
                {
                    "article_id": a["id"],
                    "outlet": a["source_name"],
                    "headline": a["title"],
                    "text": (a["content"] or "")[:6000],
                }
                for a in recall
            ],
            ensure_ascii=False,
            indent=1,
        )
    )
    print(
        f"{len(drawn)} readings ({Counter(r['kind'] for r in drawn)}) and {len(recall)} articles in {OUT}"
    )


def _load_judge(name: str) -> tuple[dict[int, dict[str, Any]], dict[int, list[str]]]:
    data = json.loads((OUT / name).read_text())
    readings = {int(x["id"]): x for x in data.get("readings", [])}
    recall = {
        int(x["article_id"]): [str(s) for s in x.get("sources", [])] for x in data.get("recall", [])
    }
    return readings, recall


def score() -> None:
    drawn = {int(r["id"]): r for r in json.loads((OUT / "sample.json").read_text())}
    a_read, a_recall = _load_judge("judge-a.json")
    b_read, b_recall = _load_judge("judge-b.json")
    both = [i for i in drawn if i in a_read and i in b_read]
    agree_source = sum(1 for i in both if bool(a_read[i]["source"]) == bool(b_read[i]["source"]))
    print(f"{len(both)} readings judged by both; the judges agree on 'source' in {agree_source}")
    for judge, verdicts in (("A", a_read), ("B", b_read)):
        right = sum(1 for i in both if verdicts[i]["source"])
        earlier = [i for i in both if verdicts[i]["source"]]
        same_earlier = sum(
            1 for i in earlier if bool(verdicts[i].get("earlier")) == bool(drawn[i].get("earlier"))
        )
        print(
            f"judge {judge}: source right {right}/{len(both)} ({100 * right / max(1, len(both)):.1f} %), earlier agrees {same_earlier}/{len(earlier)} ({100 * same_earlier / max(1, len(earlier)):.1f} %)"
        )
        per_kind: Counter[str] = Counter()
        wrong_kind: Counter[str] = Counter()
        for i in both:
            kind = "dateline" if drawn[i].get("whole") else drawn[i]["kind"]
            per_kind[kind] += 1
            if not verdicts[i]["source"]:
                wrong_kind[kind] += 1
        print("   wrong per kind:", {k: f"{wrong_kind[k]}/{per_kind[k]}" for k in per_kind})
    disagreements = [
        i
        for i in both
        if bool(a_read[i]["source"]) != bool(b_read[i]["source"]) or not a_read[i]["source"]
    ]
    for i in disagreements[:30]:
        r = drawn[i]
        print(
            f"  #{i} {r['kind']} {r.get('name')} A={a_read[i]['source']} B={b_read[i]['source']} | {r['sentence'][:150]}"
        )
    # Recall: of the sources a judge lists, how many the reader found in that article
    readings_by_article: dict[int, set[str]] = defaultdict(set)
    recall_articles = json.loads((OUT / "recall.json").read_text())
    from backend.app.nlp.sourcing import SourcingReader

    reader = SourcingReader()
    for article in recall_articles:
        for reading in reader.read(article["text"], article["outlet"]):
            readings_by_article[int(article["article_id"])].add(
                fold(str(reading.get("name") or article["outlet"]))
            )
    for judge, listed in (("A", a_recall), ("B", b_recall)):
        total = found = 0
        for article_id, sources in listed.items():
            for source in sources:
                total += 1
                key = fold(source)
                if any(key in got or got in key for got in readings_by_article[article_id]):
                    found += 1
        print(
            f"recall against judge {judge}: {found}/{total} ({100 * found / max(1, total):.0f} %)"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Gate A van Story 14.59")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("stats", "sample"):
        command = sub.add_parser(name)
        command.add_argument("--since", default="2026-11-15")
        command.add_argument("--seed", type=int, default=14_59)
    sub.add_parser("score")
    args = parser.parse_args()
    if args.command == "stats":
        asyncio.run(stats(args.since))
    elif args.command == "sample":
        asyncio.run(sample(args.since, args.seed))
    else:
        score()


if __name__ == "__main__":
    main()
