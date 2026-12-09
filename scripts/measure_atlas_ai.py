"""Stap 0b van Story 14.55: de onderwerpen met de Haiku-controle (stap ``atlas_check``).

Maakt de onderwerpen zoals scripts/measure_atlas.py (strenge graaf, alleen grote onderwerpen van
hard nieuws), laat Haiku per onderwerp zeggen welke koppen er niet bij horen en het een naam geven,
en per oud onderwerp welke later aangehaakte koppen erbij horen. Schrijft de blinde steekproeven
naar data/atlas-measure/ai/ (de antwoorden worden bewaard in answers.json: opnieuw draaien vraagt
niets twee keer).

    PYTHONPATH=. .venv/bin/python scripts/measure_atlas_ai.py [--provider claude-code:haiku]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from measure_atlas import CUT, load  # noqa: E402

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.llm.atlas_check import (  # noqa: E402
    JoinCheck,
    TopicCheck,
    checked_join,
    checked_topic,
    join_prompt,
    topic_prompt,
)
from backend.app.llm.providers import build_llm_client  # noqa: E402
from backend.app.services.event_atlas import (  # noqa: E402
    NameIndex,
    attach,
    build_graph,
    build_topics,
    fold,
    is_shown,
    strict_edges,
)

OUT = Path("data/atlas-measure/ai")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default="claude-code:haiku")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cache_path = OUT / "answers.json"
    cache: dict[str, dict] = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    client = build_llm_client(args.provider, get_settings())
    sem = asyncio.Semaphore(2)

    async def ask(key: str, prompt: str, schema):
        if key in cache:
            return schema(**cache[key])
        async with sem:
            try:
                result = await client.generate_json(prompt, schema)
            except Exception as exc:  # noqa: BLE001 - a failed call leaves the topic as it is
                print("mislukt", key, exc)
                return None
        payload = result.payload if hasattr(result, "payload") else result.data
        answer = payload if isinstance(payload, schema) else schema(**dict(payload))
        cache[key] = answer.model_dump()
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1))
        return answer

    items, seen, _, vectors = await load()
    order = lambda members: sorted(members, key=lambda i: seen[i])  # noqa: E731

    async def checked(topics, tag):
        """Haiku's verdict per shown topic: (name, kept members) or None."""

        shown = [k for k, t in enumerate(topics) if is_shown(t, items)]
        jobs = []
        for k in shown:
            ms = order(topics[k].members)
            jobs.append(
                ask(
                    f"{tag}:{min(ms)}:{len(ms)}",
                    topic_prompt([items[i].title for i in ms]),
                    TopicCheck,
                )
            )
        answers = await asyncio.gather(*jobs)
        out = {}
        for k, answer in zip(shown, answers):
            ms = order(topics[k].members)
            good = checked_topic(answer, len(ms)) if answer else None
            if good is None or good.geen_onderwerp:
                out[k] = None
                continue
            drop = {ms[n - 1] for n in good.hoort_niet}
            out[k] = (good.onderwerp, [i for i in ms if i not in drop] + [i for i in ms[60:]])
        return out

    graph = build_graph(items.keys(), strict_edges(vectors, items))
    index = NameIndex.of(items)
    topics = build_topics(graph, items, index, seeds=tuple(range(16)))
    now = await checked(topics, "nu")
    merged: dict[str, tuple[str, list[int]]] = {}
    for k, v in now.items():
        if v:
            key = fold(v[0])
            name, ms = merged.get(key, (v[0], []))
            merged[key] = (name, ms + v[1])
    kept = {n: v for n, v in enumerate(merged.values())}  # same name = one topic

    old = [i for i in items if seen[i] < CUT]
    new = [i for i in items if seen[i] >= CUT]
    t_old = build_topics(
        graph.subgraph(old), items, NameIndex.of({i: items[i] for i in old}), seeds=tuple(range(16))
    )
    then = await checked(t_old, "oud")
    a_old = {i: k for k, v in then.items() if v for i in v[1]}
    joined = attach(graph, a_old, new)
    by_topic: dict[int, list[int]] = {}
    for i, k in joined.items():
        by_topic.setdefault(k, []).append(i)
    jobs, keys = [], []
    for k, ms in by_topic.items():
        name, members = then[k]
        cand = order(ms)
        jobs.append(
            ask(
                f"join:{min(members)}:{min(cand)}:{len(cand)}",
                join_prompt(
                    name, [items[i].title for i in members[-12:]], [items[i].title for i in cand]
                ),
                JoinCheck,
            )
        )
        keys.append((k, cand))
    accepted: dict[int, int] = {}
    for (k, cand), answer in zip(keys, await asyncio.gather(*jobs)):
        numbers = checked_join(answer, len(cand)) if answer else None
        for n in numbers or []:
            accepted[cand[n - 1]] = k

    rng = random.Random(56)
    kept_items = {i: k for k, (_, ms) in kept.items() for i in ms}
    report = {
        "shown_topics": sum(1 for _ in now),
        "kept_topics": len(kept),
        "kept_before_merge": sum(1 for v in now.values() if v),
        "dropped_as_no_topic": sum(1 for v in now.values() if v is None),
        "items_before": sum(len(topics[k].members) for k in now),
        "items_kept": len(kept_items),
        "attached_candidates": len(joined),
        "attached_accepted": len(accepted),
        "names": sorted((v[0], len(v[1])) for v in kept.values()),
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))

    def card(name, members, leave_out=None):
        ms = [i for i in members if i != leave_out]
        pick = rng.sample(ms, min(8, len(ms)))
        return name, [items[i].title for i in sorted(pick, key=lambda i: seen[i])]

    s_items = []
    for n, i in enumerate(rng.sample(sorted(kept_items), min(60, len(kept_items)))):
        name, titles = card(*kept[kept_items[i]], leave_out=i)
        s_items.append(
            {"case": n + 1, "topic": name, "topic_titles": titles, "item": items[i].title}
        )
    (OUT / "sample_items.json").write_text(json.dumps(s_items, ensure_ascii=False, indent=2))
    s_topics = []
    for n, k in enumerate(rng.sample(sorted(kept), min(30, len(kept)))):
        name, titles = card(*kept[k])
        s_topics.append({"case": n + 1, "name": name, "titles": titles})
    (OUT / "sample_topics.json").write_text(json.dumps(s_topics, ensure_ascii=False, indent=2))
    s_att = []
    for n, i in enumerate(rng.sample(sorted(accepted), min(40, len(accepted)))):
        name, members = then[accepted[i]]
        name, titles = card(name, members)
        s_att.append({"case": n + 1, "topic": name, "topic_titles": titles, "item": items[i].title})
    (OUT / "sample_attached.json").write_text(json.dumps(s_att, ensure_ascii=False, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k != "names"}, indent=1))
    for name, n in report["names"]:
        print(f"  {n:3d}  {name}")


if __name__ == "__main__":
    asyncio.run(main())
