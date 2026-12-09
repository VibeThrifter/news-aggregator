#!/usr/bin/env python3
"""Measure the rules of the event assignment (Story 14.54) on labelled cases before a version goes
live. Never writes to a database: it only reads articles from the local one. ``run`` asks the LLM
(one call per case, the client and settings of the event service); ``run --dry`` and ``report``
do not.

    PYTHONPATH=. .venv/bin/python scripts/measure_event_assignment.py run --rules v3 --dry
    PYTHONPATH=. .venv/bin/python scripts/measure_event_assignment.py run --rules v3 --parallel 2
    PYTHONPATH=. .venv/bin/python scripts/measure_event_assignment.py run --rules v1
    PYTHONPATH=. .venv/bin/python scripts/measure_event_assignment.py report --rules v1 v2 v3 v4

A second pass of a version goes to its own directory (``--answers DIR``): two passes of the same
rules differed by three cases in a hundred (2026-12-09), so a difference that small between two
versions says nothing.

Cases (``data/event-assignment-measure/cases.json``, written by hand; ``cases.example.json`` holds
three)::

    {"cases": [
      {"id": "krim-111451", "group": "krimbrug", "article_id": 111451,
       "candidates": [
         {"event_id": 12088, "title": "...", "event_type": "international",
          "article_ids": [111034, 111248, 111380], "label": "same"},
         {"event_id": 11896, "title": "...", "event_type": "international",
          "article_ids": [110345, 110232], "label": "follows", "score": 0.52}]}]}

A case is a frozen snapshot of what the backend showed the LLM: the new article (``article_id``)
and at most four candidates in the order given (the backend's order: best score, then the same
headline, then the rest). Each candidate holds exactly the articles of ``article_ids`` (read from
the local database) and is a stand-in built from the case: its ``title`` and ``event_type``, no
summary, its last update = its newest article; never the events row of now, which kept changing.
``score`` is optional (the score the prompt shows; without it DEFAULT_SCORE, the threshold).
``group`` names the story; ``--only GROUP`` runs one.

Labels per candidate:

- ``same``: the article is about that occurrence and belongs in that item;
- ``follows``: another occurrence of the same story, the item FOLLOWS should name;
- ``either``: a borderline case: joining that item and a new item are both right;
- ``loose``: another occurrence that may or may not count as the same story (the next episode of a
  programme, another match of a tournament, a sequel days later): joining is wrong, FOLLOWS may
  name it or say NONE;
- ``other``: neither.

Answers go to ``answers-<rules>.jsonl`` next to the cases (``--answers DIR``), one line per case;
a case already in the file is skipped, so a stopped run goes on where it was. A failed call is
reported and not written.

The gates (story A.5), per rules version, over all cases, per group and over the groups that are
not in the prompt's examples (``--example-groups``, default krimbrug and top):

- G1: of the cases with a ``same`` candidate, the share that joined one: >= 95 %;
- G2: of the cases without a ``same`` candidate, the share that joined nothing (an ``either``
  candidate counts as fine): >= 90 %;
- G3: of the answers with a FOLLOWS candidate, the share that names a ``follows``, ``either`` or
  ``loose`` candidate: >= 90 %; also the recall: of the NEW_EVENT answers on a case with a
  ``follows`` candidate, the share that named a ``follows`` candidate.

An unclear answer fails G1 and G2.

Two wider counts stand next to the gates, without a threshold of their own:

- "G1 with either": of the cases with a ``same`` candidate, the share that joined a ``same`` or an
  ``either`` item. The article then stands with its news; that the news is in two items was so
  before this verdict;
- "G3 right story": FOLLOWS also counts when it names a ``same`` item. The article should have
  joined that item (G1 counts that), but the link points to the right story.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select, text  # noqa: E402

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.db.models import Article  # noqa: E402
from backend.app.db.session import get_sessionmaker  # noqa: E402
from backend.app.llm.providers import NEWS_PIPELINE_PRIORITY, StepLLMClient  # noqa: E402
from backend.app.services.event_service import (  # noqa: E402
    ASSIGNMENT_RULES,
    RULES_BY_NAME,
    AssignmentRules,
    assignment_prompt,
    parse_assignment,
)

DATA = ROOT / "data" / "event-assignment-measure"
LABELS = ("same", "follows", "either", "loose", "other")
MAX_CANDIDATES = 4
DEFAULT_SCORE = 0.60
EXAMPLE_GROUPS = ("krimbrug", "top")
GATES = {"G1": 0.95, "G2": 0.90, "G3": 0.90}


@dataclass(frozen=True)
class CaseEvent:
    """A candidate event as the case froze it (what ``assignment_prompt`` reads)."""

    id: int
    title: str
    event_type: str | None
    description: str | None = None
    last_updated_at: datetime | None = None


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def load_cases(path: Path) -> list[dict[str, Any]]:
    """The cases of ``path``, checked: an error stops the script before any call."""

    cases = json.loads(path.read_text())["cases"]
    seen: set[str] = set()
    for case in cases:
        name = case.get("id")
        if not name or name in seen:
            raise SystemExit(f"{path}: a case without an id, or {name!r} twice")
        seen.add(name)
        if not isinstance(case.get("article_id"), int):
            raise SystemExit(f"{name}: article_id must be a number")
        candidates = case.get("candidates") or []
        if not 1 <= len(candidates) <= MAX_CANDIDATES:
            raise SystemExit(f"{name}: 1 to {MAX_CANDIDATES} candidates, not {len(candidates)}")
        events = [c.get("event_id") for c in candidates]
        if len(set(events)) != len(events):
            raise SystemExit(f"{name}: a candidate event twice")
        for candidate in candidates:
            if candidate.get("label") not in LABELS:
                raise SystemExit(f"{name}: label {candidate.get('label')!r} is not one of {LABELS}")
            if not candidate.get("title") or not isinstance(candidate.get("article_ids"), list):
                raise SystemExit(f"{name}: every candidate needs a title and article_ids")
            if case["article_id"] in candidate["article_ids"]:
                raise SystemExit(f"{name}: the new article is among the articles of a candidate")
        case.setdefault("group", "ungrouped")
    return cases


async def load_articles(ids: set[int]) -> dict[int, Article]:
    """The articles of the cases, read in a read-only transaction of the local database."""

    async with get_sessionmaker()() as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        rows = await session.execute(select(Article).where(Article.id.in_(sorted(ids))))
        articles = {article.id: article for article in rows.scalars()}
        # Detached with what was read, so that closing the session expires nothing
        session.expunge_all()
    return articles


def frozen(
    case: dict[str, Any], articles: dict[int, Article]
) -> tuple[Article, list[tuple[CaseEvent, float]], dict[int, list[Article]]] | None:
    """The article, the candidates and their articles of a case, or None without its article."""

    article = articles.get(case["article_id"])
    if article is None:
        print(f"{case['id']}: article {case['article_id']} is not in the database, skipped")
        return None
    candidates: list[tuple[CaseEvent, float]] = []
    event_articles: dict[int, list[Article]] = {}
    for candidate in case["candidates"]:
        own = [articles[i] for i in candidate["article_ids"] if i in articles]
        missing = [i for i in candidate["article_ids"] if i not in articles]
        if missing:
            print(f"{case['id']}: articles {missing} of event {candidate['event_id']} not found")
        moments = [
            _aware(moment) for moment in (a.published_at or a.fetched_at for a in own) if moment
        ]
        event = CaseEvent(
            id=candidate["event_id"],
            title=candidate["title"],
            event_type=candidate.get("event_type"),
            last_updated_at=max(moments) if moments else None,
        )
        candidates.append((event, float(candidate.get("score", DEFAULT_SCORE))))
        event_articles[event.id] = own
    return article, candidates, event_articles


def answered(path: Path) -> dict[str, dict[str, Any]]:
    """The answers in ``path`` by case (the last line of a case counts)."""

    if not path.exists():
        return {}
    records = (json.loads(line) for line in path.read_text().splitlines() if line.strip())
    return {record["case"]: record for record in records}


async def run(args: argparse.Namespace) -> None:
    rules: AssignmentRules = RULES_BY_NAME[args.rules]
    cases = load_cases(args.cases)
    if args.only:
        cases = [case for case in cases if case["group"] == args.only]
    if args.limit:
        cases = cases[: args.limit]
    out = args.answers / f"answers-{rules.name}.jsonl"
    done = answered(out)
    todo = [case for case in cases if case["id"] not in done]
    print(f"rules {rules.name}: {len(cases)} cases, {len(cases) - len(todo)} answered in {out}")

    # The dry run shows the first prompt also when every case is answered
    chosen = (todo or cases[:1]) if args.dry else todo
    if not chosen:
        return
    ids = {case["article_id"] for case in chosen}
    ids |= {i for case in chosen for c in case["candidates"] for i in c["article_ids"]}
    articles = await load_articles(ids)
    prompts = []
    for case in chosen:
        built = frozen(case, articles)
        if built is None:
            continue
        article, candidates, event_articles = built
        prompt = assignment_prompt(article, candidates, event_articles, rules=rules)
        prompts.append((case, article, candidates, prompt))
        if args.dry:
            print(f"--- prompt of {case['id']} ({len(prompt)} characters) ---")
            print(prompt)
            print(f"--- dry: {len(todo)} cases to ask, no LLM call ---")
            return

    client = StepLLMClient(
        "provider_event_assignment",
        fallback_keys=("provider_factual",),
        settings=get_settings(),
        priority=NEWS_PIPELINE_PRIORITY,
    )
    print(f"asking {await client.resolved()}, at most {args.parallel} at once")
    semaphore = asyncio.Semaphore(max(1, args.parallel))
    counts = {"written": 0, "failed": 0}

    async def ask(case, article, candidates, prompt) -> None:
        async with semaphore:
            started = time.monotonic()
            try:
                response = await client.generate_text(
                    prompt=prompt, temperature=0.1, max_tokens=260
                )
            except Exception as exc:  # noqa: BLE001 - reported, not written; the next run asks again
                counts["failed"] += 1
                print(f"{case['id']}: failed ({type(exc).__name__}: {exc})")
                return
            seconds = time.monotonic() - started
        verdict, follows = parse_assignment(response.content, len(candidates))
        record = {
            "case": case["id"],
            "rules": rules.name,
            "article_id": article.id,
            "article_title": article.title,
            "answer": response.content,
            "verdict": verdict,
            "follows": follows,
            "event_id": candidates[verdict - 1][0].id if verdict else None,
            "follows_event_id": candidates[follows - 1][0].id if follows else None,
            "seconds": round(seconds, 1),
            "model": f"{response.provider}:{response.model}",
        }
        with out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        counts["written"] += 1
        shown = "unclear" if verdict is None else f"EVENT_{verdict}" if verdict else "NEW_EVENT"
        print(f"{case['id']}: {shown}" + (f" FOLLOWS EVENT_{follows}" if follows else ""))

    out.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.gather(*(ask(*item) for item in prompts))
    print(f"{counts['written']} written, {counts['failed']} failed")


# --- report -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    case: dict[str, Any]
    record: dict[str, Any]
    g1: bool | None  # None: the gate does not apply to this case
    g2: bool | None
    g3: bool | None
    g1_wide: bool | None  # also right when it joined an ``either`` item
    g3_wide: bool | None  # also right when FOLLOWS names a ``same`` item
    recall: bool | None
    either_chosen: bool
    stale: bool  # The answer names an event the case no longer has


def judge(case: dict[str, Any], record: dict[str, Any]) -> Outcome:
    labels = {c["event_id"]: c["label"] for c in case["candidates"]}
    verdict = record.get("verdict")
    chosen, follows = record.get("event_id"), record.get("follows_event_id")
    chosen_label = labels.get(chosen) if chosen is not None else None
    follows_label = labels.get(follows) if follows is not None else None
    has_same = "same" in labels.values()
    either_chosen = not has_same and chosen_label == "either"
    return Outcome(
        case=case,
        record=record,
        g1=chosen_label == "same" if has_same else None,
        g2=None if has_same else (verdict == 0 or either_chosen),
        g3=follows_label in ("follows", "either", "loose") if follows is not None else None,
        g1_wide=chosen_label in ("same", "either") if has_same else None,
        g3_wide=(
            follows_label in ("same", "follows", "either", "loose")
            if follows is not None
            else None
        ),
        recall=(
            follows_label == "follows"
            if verdict == 0 and "follows" in labels.values()
            else None
        ),
        either_chosen=either_chosen,
        stale=(chosen is not None and chosen not in labels)
        or (follows is not None and follows not in labels),
    )


def _share(values: list[bool | None], gate: str | None = None) -> str:
    counted = [value for value in values if value is not None]
    if not counted:
        return "-"
    share = sum(counted) / len(counted)
    mark = ""
    if gate:
        mark = " ok" if share >= GATES[gate] else " FAIL"
    return f"{sum(counted)}/{len(counted)} {share:.1%}{mark}"


def _row(title: str, outcomes: list[Outcome]) -> str:
    either = sum(o.either_chosen for o in outcomes)
    return (
        f"{title:<28} {_share([o.g1 for o in outcomes], 'G1'):<20} "
        f"{_share([o.g2 for o in outcomes], 'G2'):<20} {either:<7} "
        f"{_share([o.g3 for o in outcomes], 'G3'):<20} {_share([o.recall for o in outcomes]):<15} "
        f"{_share([o.g1_wide for o in outcomes]):<16} {_share([o.g3_wide for o in outcomes])}"
    )


def _reason(answer: str) -> str:
    found = re.search(r"REASON\W{0,4}(.*)", answer, re.IGNORECASE)
    return (found.group(1) if found else answer).strip()[:200]


def _chosen(outcome: Outcome) -> str:
    record = outcome.record
    labels = {c["event_id"]: c["label"] for c in outcome.case["candidates"]}
    verdict = record.get("verdict")
    if verdict is None:
        return "unclear"
    if verdict:
        event = record.get("event_id")
        return f"EVENT_{verdict} = {event} ({labels.get(event, 'not in the case')})"
    follows = record.get("follows_event_id")
    if follows is None:
        return "NEW_EVENT"
    return f"NEW_EVENT, FOLLOWS {follows} ({labels.get(follows, 'not in the case')})"


def report(args: argparse.Namespace) -> None:
    cases = {case["id"]: case for case in load_cases(args.cases)}
    example_groups = set(args.example_groups)
    for name in args.rules:
        path = args.answers / f"answers-{name}.jsonl"
        records = answered(path)
        outcomes = [judge(cases[key], record) for key, record in records.items() if key in cases]
        unknown = [key for key in records if key not in cases]
        print(
            f"\nrules {name}: {len(outcomes)} of {len(cases)} cases answered ({path})"
            + (f", {len(unknown)} answers for cases not in the file" if unknown else "")
        )
        if not outcomes:
            continue
        unclear = sum(o.record.get("verdict") is None for o in outcomes)
        seconds = [o.record["seconds"] for o in outcomes if o.record.get("seconds") is not None]
        print(
            f"{unclear} unclear"
            + (f", {sum(seconds) / len(seconds):.1f} s per call" if seconds else "")
        )
        stale = [o.case["id"] for o in outcomes if o.stale]
        if stale:
            print(f"answers that name an event the case no longer has (run them again): {stale}")
        print(
            f"{'':<28} {'G1 same joined':<20} {'G2 nothing joined':<20} {'either':<7} "
            f"{'G3 follows right':<20} {'follows recall':<15} {'G1 with either':<16} G3 right story"
        )
        print(_row(f"all ({len(outcomes)})", outcomes))
        groups = sorted({o.case["group"] for o in outcomes})
        for group in groups:
            members = [o for o in outcomes if o.case["group"] == group]
            print(_row(f"{group} ({len(members)})", members))
        if example_groups & set(groups):
            others = [o for o in outcomes if o.case["group"] not in example_groups]
            print(_row(f"other stories ({len(others)})", others))

        failing = [o for o in outcomes if False in (o.g1, o.g2, o.g3)]
        if failing:
            print("failing:")
        for outcome in failing:
            gates = (("G1", outcome.g1), ("G2", outcome.g2), ("G3", outcome.g3))
            failed = [gate for gate, ok in gates if ok is False]
            title = outcome.record.get("article_title") or f"article {outcome.case['article_id']}"
            print(
                f"  [{','.join(failed)}] {outcome.case['id']} '{title}': {_chosen(outcome)}\n"
                f"      REASON: {_reason(outcome.record.get('answer') or '')}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)

    run_parser = commands.add_parser("run", help="ask the LLM per case (--dry: show one prompt)")
    run_parser.add_argument("--rules", choices=sorted(RULES_BY_NAME), required=True)
    run_parser.add_argument("--cases", type=Path, default=DATA / "cases.json")
    run_parser.add_argument("--answers", type=Path, default=DATA, help="directory of the answers")
    run_parser.add_argument("--only", metavar="GROUP")
    run_parser.add_argument("--limit", type=int)
    run_parser.add_argument("--parallel", type=int, default=2)
    run_parser.add_argument("--dry", action="store_true", help="print the first prompt, no LLM")

    report_parser = commands.add_parser("report", help="the gates per rules version, no LLM")
    # Any version with an answers file: the versions that were measured and not kept (v2, v4) have
    # their answers but no rules in the code anymore
    report_parser.add_argument(
        "--rules", nargs="+", default=["v1", ASSIGNMENT_RULES.name], metavar="VERSION"
    )
    report_parser.add_argument("--cases", type=Path, default=DATA / "cases.json")
    report_parser.add_argument(
        "--answers", type=Path, default=DATA, help="directory of the answers"
    )
    report_parser.add_argument("--example-groups", nargs="*", default=list(EXAMPLE_GROUPS))

    args = parser.parse_args()
    if args.command == "run":
        asyncio.run(run(args))
    else:
        report(args)


if __name__ == "__main__":
    main()
