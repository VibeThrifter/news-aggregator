"""Stap 0 van Story 14.61 (Conflicten): kandidaten, de keuring door Haiku en de blinde steekproeven.

    PYTHONPATH=. .venv/bin/python scripts/measure_conflicts.py candidates
    PYTHONPATH=. .venv/bin/python scripts/measure_conflicts.py judge --variant A|B [--run 2]
    PYTHONPATH=. .venv/bin/python scripts/measure_conflicts.py sample
    PYTHONPATH=. .venv/bin/python scripts/measure_conflicts.py score

Data in data/conflict-measure/ (niet in git: titels). ``judge`` bewaart elk antwoord
(answers_<variant><run>.json): opnieuw draaien vraagt niets twee keer. Variant A vraagt alleen
"hoort erbij", B ook de soort bericht. Run 2 vraagt de eerste vijf batches van Oekraïne opnieuw
(200 paren) voor de stabiliteit.

``sample`` schrijft twee blinde pakketten zonder het oordeel van het model:
- pairs.json: 100 goedgekeurde en 60 afgekeurde kandidaten door elkaar (conflict + bericht);
- loose.json: 100 berichten hard nieuws zonder kandidaatwoord, met de lijst van conflicten.
Twee beoordelaars vullen judge1.json en judge2.json in (zie de vorm in ``score``).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
from collections import defaultdict
from pathlib import Path

from sqlalchemy import text

from backend.app.core.config import get_settings
from backend.app.llm.conflict_check import BATCH, countries_nl
from backend.app.llm.providers import build_llm_client
from backend.app.services.conflict_register import FACETS, load_register
from backend.app.services.event_conflicts import EventConflictsService, batches

OUT = Path("data/conflict-measure")
EIGHT = (
    "oekraine",
    "gaza",
    "iran",
    "jemen",
    "sudan",
    "venezuela",
    "nigeria",
    "afghanistan-pakistan",
)
ATLAS_TOPICS = {
    "oekraine": (1,),
    "gaza": (2, 25),
    "iran": (5, 8, 16),
    "jemen": (13,),
    "venezuela": (33,),
}
HARD_NEWS_EXCLUDE = ("sports", "entertainment", "weather", "royal")
SAMPLE_APPROVED = {"oekraine": 40, "gaza": 20, "iran": 15}
REST_APPROVED = 25


def _load_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def _save_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1))


async def candidates_report(service: EventConflictsService) -> None:
    items = await service.load()
    pairs = service.candidate_pairs(items)
    print(f"{len(items)} berichten met een analyse sinds oktober 2025")
    print(
        f"{sum(len(v) for v in pairs.values())} kandidaatparen, "
        f"{len({i for v in pairs.values() for i in v})} berichten"
    )
    calls = sum((len(v) + BATCH - 1) // BATCH for v in pairs.values())
    print(f"{calls} aanroepen voor het hele archief")
    for cid, ids in sorted(pairs.items(), key=lambda kv: -len(kv[1])):
        print(f"  {len(ids):4d}  {cid}")
    print("zonder kandidaat:", ", ".join(c.id for c in service.register if c.id not in pairs))
    async with service._session() as session:
        rows = (
            await session.execute(
                text("select topic_id, event_id from event_atlas where topic_id is not null")
            )
        ).all()
    by_topic = defaultdict(set)
    for tid, eid in rows:
        by_topic[tid].add(eid)
    total = found = 0
    for cid, tids in ATLAS_TOPICS.items():
        members = set().union(*(by_topic[t] for t in tids)) & set(items)
        hit = members & set(pairs.get(cid, []))
        total += len(members)
        found += len(hit)
        print(f"  atlas {cid}: {len(hit)} van {len(members)}")
    print(f"atlas conflict-onderwerpen gevonden als kandidaat: {found} van {total}")


async def judge(service: EventConflictsService, variant: str, run: int, provider: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"answers_{variant}{run}.json"
    answers: dict[str, dict] = _load_json(path, {})
    client = build_llm_client(provider, get_settings())
    items = await service.load()
    pairs = service.candidate_pairs(items)
    sem = asyncio.Semaphore(2)
    facets = variant == "B"

    async def conflict_jobs(cid: str) -> None:
        ids = pairs.get(cid, [])
        chunks = batches(ids, BATCH)
        if run == 2:
            chunks = chunks[:5] if cid == "oekraine" else []
        examples: list[str] = []
        for k, chunk in enumerate(chunks):
            key = f"{cid}:{k}"
            if key in answers:
                verdicts = {int(i): v for i, v in answers[key].items()}
            else:
                async with sem:
                    got = await service.ask(
                        service.register[cid],
                        [items[i] for i in chunk],
                        examples,
                        facets=facets,
                        llm=client,
                    )
                if got is None:
                    print("mislukt of afgekeurd", key)
                    continue
                verdicts = {i: [b, f] for i, (b, f) in got.items()}
                answers[key] = {str(i): v for i, v in verdicts.items()}
                _save_json(path, answers)
                print("gevraagd", key, sum(1 for v in verdicts.values() if v[0]), "van", len(chunk))
            for i, (b, _f) in verdicts.items():
                if b and len(examples) < 8:
                    examples.append(items[int(i)].title)

    await asyncio.gather(*(conflict_jobs(cid) for cid in EIGHT))
    yes = sum(1 for a in answers.values() for v in a.values() if v[0])
    total = sum(len(a) for a in answers.values())
    print(f"variant {variant} run {run}: {total} paren, {yes} hoort erbij")


def verdicts_of(variant: str, run: int = 1) -> dict[tuple[str, int], tuple[bool, str | None]]:
    out = {}
    for key, ans in _load_json(OUT / f"answers_{variant}{run}.json", {}).items():
        cid = key.split(":")[0]
        for i, v in ans.items():
            out[(cid, int(i))] = (bool(v[0]), v[1])
    return out


def _case(register, cid: str, item) -> dict:
    c = register[cid]
    return {
        "conflict": c.label,
        "waar": countries_nl(c.countries),
        "fronten": list(c.fronts),
        "bericht": item.title,
        "koppen": [h for h in item.headlines[:3] if h != item.title],
    }


async def sample(service: EventConflictsService) -> None:
    rng = random.Random(61)  # noqa: S311 - a fixed sample, not security
    register = load_register()
    items = await service.load()
    a, b = verdicts_of("A"), verdicts_of("B")
    approved = sorted({k for k, v in a.items() if v[0]} | {k for k, v in b.items() if v[0]})
    rejected = sorted(k for k, v in a.items() if not v[0])
    pick: list[tuple[str, int]] = []
    for cid, n in SAMPLE_APPROVED.items():
        pool = [k for k in approved if k[0] == cid]
        pick += rng.sample(pool, min(n, len(pool)))
    rest = [k for k in approved if k[0] not in SAMPLE_APPROVED]
    pick += rng.sample(rest, min(REST_APPROVED, len(rest)))
    pick += rng.sample(rejected, min(60, len(rejected)))
    rng.shuffle(pick)
    cases = [{"case": n + 1, **_case(register, cid, items[i])} for n, (cid, i) in enumerate(pick)]
    _save_json(OUT / "pairs.json", cases)
    _save_json(OUT / "pairs_key.json", [[cid, i] for cid, i in pick])

    pairs = service.candidate_pairs(items)
    with_candidate = {i for ids in pairs.values() for i in ids}
    async with service._session() as session:
        types = dict((await session.execute(text("select id, event_type from events"))).all())
    pool = sorted(
        i
        for i in items
        if i not in with_candidate and (types.get(i) or "") not in HARD_NEWS_EXCLUDE
    )
    loose = rng.sample(pool, 100)
    _save_json(
        OUT / "loose.json",
        {
            "conflicten": [f"{c.label} ({countries_nl(c.countries)})" for c in register],
            "berichten": [
                {
                    "case": n + 1,
                    "bericht": items[i].title,
                    "koppen": [h for h in items[i].headlines[:3] if h != items[i].title],
                }
                for n, i in enumerate(loose)
            ],
        },
    )
    _save_json(OUT / "loose_key.json", loose)
    print(f"pairs.json: {len(cases)} gevallen; loose.json: 100 berichten (pool {len(pool)})")


def score() -> None:
    """judge<n>.json: {"pairs": {"<case>": {"hoort": true, "soort": "gevechten"}},
    "loose": {"<case>": "<conflictlabel of leeg>"}}"""

    key = [tuple(k) for k in _load_json(OUT / "pairs_key.json", [])]
    judges = [_load_json(OUT / f"judge{n}.json", None) for n in (1, 2)]
    judges = [j for j in judges if j]
    a, b = verdicts_of("A"), verdicts_of("B")
    a2 = verdicts_of("A", 2)
    report: dict = {"judges": len(judges)}
    for name, verdicts in (("A", a), ("B", b)):
        for j, judge in enumerate(judges, 1):
            ok_yes = tot_yes = wrong_no = tot_no = 0
            per = defaultdict(lambda: [0, 0])
            for n, k in enumerate(key, 1):
                if k not in verdicts:
                    continue
                truth = bool(judge["pairs"][str(n)]["hoort"])
                if verdicts[k][0]:
                    tot_yes += 1
                    ok_yes += truth
                    per[k[0]][0] += truth
                    per[k[0]][1] += 1
                else:
                    tot_no += 1
                    wrong_no += truth
            report[f"{name}_judge{j}_approved_right"] = f"{ok_yes}/{tot_yes}"
            report[f"{name}_judge{j}_rejected_wrong"] = f"{wrong_no}/{tot_no}"
            report[f"{name}_judge{j}_per_conflict"] = {c: f"{v[0]}/{v[1]}" for c, v in per.items()}
    if len(judges) == 2:
        agree = sum(
            bool(judges[0]["pairs"][str(n)]["hoort"]) == bool(judges[1]["pairs"][str(n)]["hoort"])
            for n in range(1, len(key) + 1)
        )
        report["judges_agree_pairs"] = f"{agree}/{len(key)}"
    for j, judge in enumerate(judges, 1):
        right = total = 0
        for n, k in enumerate(key, 1):
            jv = judge["pairs"][str(n)]
            if k in b and b[k][0] and jv["hoort"] and jv.get("soort") in FACETS:
                total += 1
                right += b[k][1] == jv["soort"]
        report[f"facet_judge{j}"] = f"{right}/{total}"
        loose = judge.get("loose", {})
        report[f"loose_belongs_judge{j}"] = sum(1 for v in loose.values() if v)
        report[f"loose_list_judge{j}"] = {c: v for c, v in loose.items() if v}
    same = [k for k in a2 if k in a]
    report["stability_A"] = f"{sum(a[k][0] == a2[k][0] for k in same)}/{len(same)}"
    _save_json(OUT / "score.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=1))


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["candidates", "judge", "sample", "score"])
    parser.add_argument("--variant", choices=["A", "B"], default="A")
    parser.add_argument("--run", type=int, default=1)
    parser.add_argument("--provider", default="claude-code:haiku")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    service = EventConflictsService()
    if args.action == "candidates":
        await candidates_report(service)
    elif args.action == "judge":
        await judge(service, args.variant, args.run, args.provider)
    elif args.action == "sample":
        await sample(service)
    else:
        score()


if __name__ == "__main__":
    asyncio.run(main())
