#!/usr/bin/env python3
"""Dry run: the writers of the news as candidates of "Wie is dit?" (Story 14.60). Read only.

Lists the writers of the Dutch articles in a window with the role label, the decision and the
priority the triage would give them (``EntityResearchService.triage`` with the same rules: the
byline as the role, the propaganda model only with a tie to the outlet), whether the news also
names them (then the mention's role stays), and their row in ``entity_research`` if they have one.
Then per day: how many writers wrote, how many were new, and how many of those would go to the
queue by themselves. The writers come from ``source_metadata.authors`` and, for articles stored
before them, the feed's author cleaned; NOS, NU.nl, RTL Nieuws, de Volkskrant, Trouw, Het Parool
and NRC give theirs only from the page (``scripts/backfill_authors.py --refetch``).

    PYTHONPATH=. .venv/bin/python scripts/writer_candidates.py --until 2026-11-19 --days 30
    PYTHONPATH=. .venv/bin/python scripts/writer_candidates.py --days 30 --list
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select, text  # noqa: E402

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.db.models import EntityResearch, EventEntity  # noqa: E402
from backend.app.db.session import get_sessionmaker  # noqa: E402
from backend.app.repositories.entity_research_repo import EntityResearchRepository  # noqa: E402
from backend.app.services.entity_research import priority as prio  # noqa: E402
from backend.app.services.entity_research.pm_coverage import PmCoverageIndex  # noqa: E402
from backend.app.services.entity_research.roles import clean_person_name, is_non_actor  # noqa: E402
from backend.app.services.entity_research.service import writer_candidate  # noqa: E402
from backend.app.services.entity_research.writers import AMSTERDAM, writers_of  # noqa: E402


def _day(moment: datetime | None) -> str:
    if moment is None:
        return "?"
    moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(AMSTERDAM).date().isoformat()


async def main(args: argparse.Namespace) -> None:
    settings = get_settings()
    until = (
        datetime.fromisoformat(args.until).replace(tzinfo=timezone.utc)
        if args.until
        else datetime.now(timezone.utc)
    )
    since = until - timedelta(days=args.days)
    async with get_sessionmaker()() as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        repo = EntityResearchRepository(session)
        rows = [
            row
            for row in await repo.writer_articles(fetched_after=since)
            if row["fetched_at"] is None
            or (
                row["fetched_at"]
                if row["fetched_at"].tzinfo
                else row["fetched_at"].replace(tzinfo=timezone.utc)
            )
            <= until
        ]
        writers = writers_of(rows)
        mentioned = set(
            (
                await session.execute(
                    select(EventEntity.entity_key).where(
                        EventEntity.entity_key.in_(list(writers) or [""]),
                        EventEntity.event_last_updated_at >= since,
                    )
                )
            ).scalars()
        )
        existing = {
            key: status
            for key, status in (
                await session.execute(
                    select(EntityResearch.entity_key, EntityResearch.status).where(
                        EntityResearch.entity_key.in_(list(writers) or [""])
                    )
                )
            ).all()
        }
        await session.rollback()

    coverage = PmCoverageIndex.load(settings.propaganda_db_path)
    decisions: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    labels: Counter[str] = Counter()
    by_outlet: dict[str, Counter[str]] = defaultdict(Counter)
    research_keys: set[str] = set()
    listing = []
    for key, writer in writers.items():
        candidate = writer_candidate(writer)
        assessment = writer.assessment()
        info = coverage.lookup_writer(writer.name, writer.outlets)
        decision = prio.decide(
            kind="person",
            category=assessment.category,
            prominence=candidate.prominence,
            pm_degree=info.degree if info else None,
            single_name=len(clean_person_name(writer.name).split()) < 2,
            non_actor=is_non_actor(writer.name),
            requested=False,
            has_role=True,
            sport_only=candidate.sport_only,
            leisure_only=candidate.leisure_only,
            min_relations=settings.entity_research_min_pm_relations,
            auto_threshold=settings.entity_research_auto_threshold,
            known_public=True,
        )
        also = key in mentioned
        status = existing.get(key, "-")
        outcome = "ook genoemd: rol uit het nieuws" if also else decision.decision
        decisions[outcome] += 1
        if not also:
            reasons[decision.reason or decision.decision] += 1
            labels[assessment.category] += 1
            if decision.decision == prio.RESEARCH:
                research_keys.add(key)
        by_outlet[writer.medium][outcome] += 1
        listing.append(
            (
                -decision.priority,
                f"{writer.name:32} {assessment.label[:58]:58} {outcome:12} "
                f"{decision.priority:6.1f}  {len(writer.articles):3} art  "
                f"pm {info.name + f' ({info.degree})' if info else '-':24} rij {status}"
                + (f"  [{decision.reason}]" if decision.reason else ""),
            )
        )

    print(f"Venster {since.date()} tot {until.date()}: {len(rows)} artikelen met een nieuwsitem")
    print(f"{len(writers)} schrijvers (personen of schuilnamen)")
    for outcome, count in decisions.most_common():
        print(f"  {outcome:34} {count}")
    print("redenen (niet genoemd):")
    for reason, count in reasons.most_common():
        print(f"  {reason:60} {count}")
    print("per medium:")
    for outlet, counts in sorted(by_outlet.items(), key=lambda item: -sum(item[1].values())):
        print(f"  {outlet:28} {dict(counts)}")

    # Per day: who wrote, who was new, and the new ones that would go by themselves
    first_day: dict[str, str] = {}
    wrote: dict[str, set[str]] = defaultdict(set)
    for key, writer in writers.items():
        days = sorted(_day(a.published_at or a.fetched_at) for a in writer.articles)
        first_day[key] = days[0]
        for day in days:
            wrote[day].add(key)
    print("per dag: schreven / nieuw / nieuw en vanzelf naar de wachtrij")
    for day in sorted(wrote):
        new = {key for key in wrote[day] if first_day[key] == day}
        print(f"  {day}  {len(wrote[day]):4} {len(new):4} {len(new & research_keys):4}")
    if args.list:
        print("schrijvers, hoogste prioriteit eerst:")
        for _priority, line in sorted(listing)[: args.list_limit]:
            print("  " + line)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--until", help="end of the window (ISO date), default now")
    parser.add_argument("--list", action="store_true", help="list every writer")
    parser.add_argument("--list-limit", type=int, default=400)
    asyncio.run(main(parser.parse_args()))
