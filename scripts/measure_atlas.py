"""Stap 0 van Story 14.55 (Atlas van het nieuws): meet de onderwerpen voordat er iets voor de site komt.

Geen AI. Leest alleen de lokale werkdatabase en schrijft alleen in data/atlas-measure/:
  report.json            stabiliteit, aantallen, de 30 grootste onderwerpen, het gebied van Oekraïne
  sample_items.json      60 items uit benoemde onderwerpen (blind: hoort het erbij?)
  sample_topics.json     30 onderwerpen met naam en 8 titels (blind: zegt de naam het?)
  sample_attached.json   40 items van 9-19 november die aan een bestaand onderwerp haakten

    PYTHONPATH=. .venv/bin/python scripts/measure_atlas.py [--runs 8] [--keep 0.6]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import asyncpg
import numpy as np

from backend.app.services.event_atlas import (
    AtlasItem,
    NameIndex,
    build_areas,
    build_graph,
    build_topics,
    attach,
    clean_names,
    is_news,
    matched_share,
    name_topic,
    new_topics,
    is_shown,
    strict_edges,
)

OUT = Path("data/atlas-measure")
MAIN = {
    "AD",
    "De Telegraaf",
    "de Volkskrant",
    "Het Parool",
    "NOS",
    "NU.nl",
    "RTL Nieuws",
    "Trouw",
    "NRC",
}
UKR = re.compile(r"oekra|kyiv|kiev|zelensk|poetin|russ|rusland|krim|moskou|kremlin", re.I)
CUT = datetime(2026, 11, 9, tzinfo=timezone.utc)

SQL = """
with dutch as (
  select ea.event_id,
         array_agg(distinct a.source_name) filter (where not a.is_international) as outlets,
         (array_agg(a.title order by a.published_at nulls last) filter (where not a.is_international))[1:4] as headlines
  from event_articles ea join articles a on a.id = ea.article_id group by ea.event_id
),
ents as (
  select event_id, array_agg(name order by salience desc) filter (where rn <= 6) as names,
         array_agg(distinct name) filter (where kind <> 'country') as specific
  from (select event_id, name, kind, salience, row_number() over (partition by event_id order by salience desc) rn
        from event_entities where kind in ('person','org','place','country','group')) e
  group by event_id
)
select e.id, e.title, e.first_seen_at, e.event_type, d.outlets, d.headlines, ents.names, ents.specific,
       e.centroid_embedding::text as centroid
from events e
join dutch d on d.event_id = e.id
left join ents on ents.event_id = e.id
where e.merged_into_event_id is null and e.article_count >= 1
  and exists (select 1 from llm_insights li where li.event_id = e.id)
"""


def database_url() -> str:
    for line in Path(".env").read_text().splitlines():
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().replace("+asyncpg", "")
    raise SystemExit("geen DATABASE_URL in .env")


async def load() -> tuple[
    dict[int, AtlasItem],
    dict[int, datetime],
    list[tuple[int, int, float]],
    dict[int, np.ndarray],
]:
    conn = await asyncpg.connect(database_url())
    try:
        await conn.execute("set default_transaction_read_only = on")
        rows = await conn.fetch(SQL)
        rel = await conn.fetch("select event_id, related_event_id, score from event_relations")
    finally:
        await conn.close()
    items: dict[int, AtlasItem] = {}
    seen: dict[int, datetime] = {}
    vectors: dict[int, np.ndarray] = {}
    for r in rows:
        outlets = set(r["outlets"] or [])
        title = (r["title"] or "").strip()
        if not (outlets & MAIN) or not title or not is_news(title):
            continue
        items[r["id"]] = AtlasItem(
            id=r["id"],
            title=title,
            headlines=[h for h in (r["headlines"] or []) if h],
            names=clean_names(r["names"] or []),
            event_type=r["event_type"],
            specific=clean_names(r["specific"] or []),
        )
        seen[r["id"]] = r["first_seen_at"]
        if r["centroid"]:
            vectors[r["id"]] = np.asarray(json.loads(r["centroid"]), dtype=np.float32)
    edges = [(r["event_id"], r["related_event_id"], float(r["score"])) for r in rel]
    return items, seen, edges, vectors


def assignment(topics) -> dict[int, int]:
    return {i: k for k, t in enumerate(topics) for i in t.members}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=16)
    parser.add_argument("--keep", type=float, default=0.6)
    parser.add_argument("--distance", type=float, default=0.35)
    parser.add_argument("--graph", choices=["strict", "relations"], default="strict")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    rng = random.Random(55)

    items, seen, edges, vectors = asyncio.run(load())
    graph = build_graph(
        items.keys(), strict_edges(vectors, items) if args.graph == "strict" else edges
    )
    index = NameIndex.of(items)
    print(f"items {len(items)}, links {graph.number_of_edges()}")

    t0 = time.time()
    a = build_topics(graph, items, index, seeds=tuple(range(args.runs)), keep=args.keep)
    b = build_topics(graph, items, index, seeds=tuple(range(100, 100 + args.runs)), keep=args.keep)
    print(f"twee keer gemaakt in {time.time() - t0:.0f} s")
    ta, tb = assignment(a), assignment(b)
    stab = matched_share(ta, tb)
    both = len(set(ta) & set(tb))
    areas_a = build_areas(a, items, vectors, distance=args.distance)
    areas_b = build_areas(b, items, vectors, distance=args.distance)
    aa = {i: t.area for t in a for i in t.members}
    ab = {i: t.area for t in b for i in t.members}
    area_stab = matched_share(aa, ab)
    in_topic = len(ta)
    ukr = [i for i in items if UKR.search(items[i].title)]
    ukr_areas = Counter(aa.get(i) for i in ukr)
    best_area, best_n = max(
        ((k, n) for k, n in ukr_areas.items() if k is not None), key=lambda kv: kv[1]
    )

    # names with the area as context (what the site shows)
    area_items = {k: [i for t in a if t.area == k for i in t.members] for k in range(len(areas_a))}
    shown = [
        name_topic(sorted(t.members), items, index, context=area_items[t.area]) or t.label
        for t in a
    ]

    report = {
        "items": len(items),
        "runs": args.runs,
        "keep": args.keep,
        "topics": len(a),
        "topics_b": len(b),
        "items_in_topic": in_topic,
        "share_in_topic": round(in_topic / len(items), 3),
        "stability_topics": round(stab, 3),
        "stability_items_in_both": both,
        "areas": len(areas_a),
        "stability_areas": round(area_stab, 3),
        "ukraine_title_items": len(ukr),
        "ukraine_best_area_share": round(best_n / len(ukr), 3),
        "ukraine_area": {
            "kind": areas_a[best_area]["kind"],
            "lead": areas_a[best_area]["lead"],
            "topics": [
                {
                    "label": shown[k],
                    "n": len(a[k].members),
                    "coverage": round(a[k].coverage, 2),
                    "ukraine": sum(1 for i in a[k].members if UKR.search(items[i].title)),
                }
                for k in areas_a[best_area]["topics"]
            ],
        },
        "biggest": [
            {
                "label": shown[k],
                "name_check": a[k].label,
                "n": len(t.members),
                "coverage": round(t.coverage, 2),
                "area": areas_a[t.area]["kind"] or " · ".join(areas_a[t.area]["lead"]),
            }
            for k, t in enumerate(a[:30])
        ],
        "areas_list": [
            {"kind": x["kind"], "lead": x["lead"], "n": x["n"], "topics": len(x["topics"])}
            for x in areas_a
        ],
    }

    # through time: made on everything before 9 November, then 9-19 November attaches
    old = [i for i in items if seen[i] < CUT]
    new = [i for i in items if seen[i] >= CUT]
    g_old = graph.subgraph(old)
    idx_old = NameIndex.of({i: items[i] for i in old})
    t_old = build_topics(g_old, items, idx_old, seeds=tuple(range(args.runs)), keep=args.keep)
    a_old = assignment(t_old)
    joined = attach(graph, a_old, new)
    loose = [i for i in new if i not in joined]
    fresh = new_topics(graph, loose, items, index)
    report["through_time"] = {
        "old_items": len(old),
        "old_topics": len(t_old),
        "new_items": len(new),
        "attached": len(joined),
        "attached_share": round(len(joined) / max(1, len(new)), 3),
        "new_topics": [
            {"label": t.label, "n": len(t.members), "coverage": round(t.coverage, 2)} for t in fresh
        ],
        "new_topic_items": sum(len(t.members) for t in fresh),
        "loose": len(loose) - sum(len(t.members) for t in fresh),
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))

    def card(k: int, topics, names) -> dict:
        members = sorted(
            topics[k].members, key=lambda i: (-len(items[i].headlines), -seen[i].timestamp())
        )
        return {"name": " · ".join(names[k]), "titles": [items[i].title for i in members[:8]]}

    # blind samples
    shown_k = {k for k, t in enumerate(a) if is_shown(t, items)}
    report["shown_topics"] = len(shown_k)
    report["shown_items"] = sum(len(a[k].members) for k in shown_k)
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    named = [i for i in ta if ta[i] in shown_k]
    pick = rng.sample(named, min(60, len(named)))
    sample_items = []
    for n, i in enumerate(pick):
        c = card(ta[i], a, shown)
        c["titles"] = [x for x in c["titles"] if x != items[i].title][:8]
        sample_items.append(
            {"case": n + 1, "topic": c["name"], "topic_titles": c["titles"], "item": items[i].title}
        )
    (OUT / "sample_items.json").write_text(json.dumps(sample_items, ensure_ascii=False, indent=2))
    tpick = rng.sample(sorted(shown_k), min(30, len(shown_k)))
    sample_topics = [{"case": n + 1, **card(k, a, shown)} for n, k in enumerate(tpick)]
    (OUT / "sample_topics.json").write_text(json.dumps(sample_topics, ensure_ascii=False, indent=2))
    names_old = [t.label for t in t_old]
    shown_old = {k for k, t in enumerate(t_old) if is_shown(t, items)}
    joined_shown = sorted(i for i in joined if joined[i] in shown_old)
    report["through_time"]["attached_to_shown"] = len(joined_shown)
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    jpick = rng.sample(joined_shown, min(40, len(joined_shown)))
    sample_att = []
    for n, i in enumerate(jpick):
        c = card(joined[i], t_old, names_old)
        sample_att.append(
            {"case": n + 1, "topic": c["name"], "topic_titles": c["titles"], "item": items[i].title}
        )
    (OUT / "sample_attached.json").write_text(json.dumps(sample_att, ensure_ascii=False, indent=2))

    print(
        json.dumps(
            {
                k: v
                for k, v in report.items()
                if k not in ("biggest", "areas_list", "ukraine_area", "through_time")
            },
            indent=1,
        )
    )
    print("door de tijd:", {k: v for k, v in report["through_time"].items() if k != "new_topics"})
    print("Oekraïne:", report["ukraine_area"]["kind"], report["ukraine_area"]["lead"])
    for t in report["ukraine_area"]["topics"][:10]:
        print("   ", t)
    for t in report["biggest"][:30]:
        print(f"  n={t['n']:4d} dek={t['coverage']:.2f} | {' · '.join(t['label'])}   [{t['area']}]")


if __name__ == "__main__":
    main()
