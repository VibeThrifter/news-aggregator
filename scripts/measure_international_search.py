#!/usr/bin/env python3
"""Measure the foreign-press search (Story 14.54 D) before trusting it: what the international
enrichment would add to a news item. Writes nothing to the database. It asks Google News (one
search per country and per world-press edition) and the LLM once per item: the check that judges
every candidate headline (step ``foreign_check``, the provider of ``provider_foreign_match``;
``--no-check`` leaves it out). ``--decode`` also decodes every kept link (a request to Google each)
and reads the page of every kept article whose Google time is only the day (a request to the
outlet each); without it the times are not checked.

    PYTHONPATH=. .venv/bin/python scripts/measure_international_search.py 12088 12090

Old items whose analysis has no queries in their own language yet can be tried with the queries
the keyword step would give (``--countries`` replaces the item's detected countries):

    PYTHONPATH=. .venv/bin/python scripts/measure_international_search.py 12088 \
        --countries UA,RU \
        --queries '{"UA": "Кримський міст атака", "RU": "Крымский мост атака"}' \
        --world '{"en": "Kerch bridge attack", "de": "Krim-Brücke Angriff",
                  "fr": "pont de Crimée attaque"}'

``--min-outlets N`` lowers (or raises) the number of Dutch outlets an item needs before the world
press is searched. Under the additions it lists what the check judged other news, with its
reason. The gate of the story: on 12 items of 16-19 November at least 90 % of what would be added
is about the news of the item (judge the printed headlines).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import structlog  # noqa: E402

# The service logs every search; the additions are what this script is for (--verbose shows both)
if "--verbose" not in sys.argv:
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING))

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.db.models import Event  # noqa: E402
from backend.app.db.session import get_sessionmaker  # noqa: E402
from backend.app.services.international_enrichment import (  # noqa: E402
    InternationalEnrichmentService,
)


def _json_dict(value: str | None, flag: str) -> dict[str, str] | None:
    if value is None:
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{flag}: not JSON ({exc})") from exc
    if not isinstance(parsed, dict):
        raise SystemExit(f"{flag}: expected an object like {{\"UA\": \"...\"}}")
    return {str(k): str(v) for k, v in parsed.items()}


async def run(args: argparse.Namespace) -> None:
    settings = get_settings()
    if args.min_outlets is not None:
        settings = settings.model_copy(
            update={"international_world_press_min_outlets": args.min_outlets}
        )
    factory = get_sessionmaker()
    service = InternationalEnrichmentService(session_factory=factory, settings=settings)
    countries = [c.strip().upper() for c in args.countries.split(",")] if args.countries else None
    country_queries = _json_dict(args.queries, "--queries")
    world_queries = _json_dict(args.world, "--world")

    total = world_total = checked_total = rejected_total = page_total = 0
    no_time_total = no_text_total = 0
    for event_id in args.event_ids:
        async with factory() as session:
            event = await session.get(Event, event_id)
            title = event.title if event else "(not found)"
            first_seen = event.first_seen_at if event else None
        header = f"\n== {event_id}  {title}"
        if first_seen is not None:
            header += f"  (first seen {first_seen:%Y-%m-%d %H:%M} UTC)"
        print(header)

        result = await service.enrich_event(
            event_id,
            country_queries=country_queries,
            world_queries=world_queries,
            countries=countries,
            dry_run=True,
            decode_in_dry_run=args.decode,
            check=not args.no_check,
        )
        print(f"countries: {', '.join(result.countries_detected) or '-'}"
              f"  searched: {', '.join(result.countries_fetched) or '-'}"
              f"  skipped: {', '.join(result.countries_excluded) or '-'}")
        for key, query in result.queries.items():
            print(f"  query {key:9} {query}")
        if result.world_press_skipped:
            print(f"  world press: {result.world_press_skipped}")
        for error in result.errors:
            print(f"  error: {error}")
        print(
            f"results from Google: {result.articles_found}, would add {result.articles_added}"
            f" ({result.world_press_added} world press),"
            f" already stored {result.articles_duplicate}"
        )
        if result.checked:
            print(f"check: {result.checked} headline(s) judged, {len(result.rejected)} other news")
        elif not args.no_check and not any(e == "check_unavailable" for e in result.errors):
            print("check: nothing to judge or switched off")
        if args.decode:
            print(f"times: {result.page_times} from the page, {result.no_time} left out (no time)")
            print(f"text: {result.no_text} left out (page gives too few words)")
        elif any(item.time_source == "unchecked" for item in result.additions):
            print("times not checked (Google gives only the day; --decode reads the pages)")
        for item in result.additions:
            if item.published_at is None:
                when = "????-??-?? --:--"
            elif item.time_source == "unchecked":
                when = f"{item.published_at:%Y-%m-%d} --:--"
            else:
                when = f"{item.published_at:%Y-%m-%d %H:%M}"
            mark = "  world" if item.world_press else ""
            source = "  (time from page)" if item.time_source == "page" else ""
            print(f"  {when}  {item.country or '--':2} via {item.search_country:2}  "
                  f"{item.outlet} [{item.domain or '?'}]  {item.title}{mark}{source}")
            if item.check_reason:
                print(f"      same news: {item.check_reason}")
            if args.decode and item.url:
                print(f"      {item.url}")
        if result.rejected:
            print("  judged other news:")
        for item in result.rejected:
            day = f"{item.published_at:%Y-%m-%d}" if item.published_at else "????-??-??"
            mark = "  world" if item.world_press else ""
            print(f"  x {day}  via {item.search_country:2}  {item.outlet}  {item.title}{mark}")
            print(f"      {item.reason}")
        if result.untimed:
            print("  left out without a time:")
        for item in result.untimed:
            print(f"  - via {item.search_country:2}  {item.outlet}  {item.title}")
            print(f"      {item.reason}")
        if result.unreadable:
            print("  left out without text:")
        for item in result.unreadable:
            print(f"  - via {item.search_country:2}  {item.outlet}  {item.title}")
            print(f"      {item.reason}")
        total += result.articles_added
        world_total += result.world_press_added
        checked_total += result.checked
        rejected_total += len(result.rejected)
        page_total += result.page_times
        no_time_total += result.no_time
        no_text_total += result.no_text

    summary = f"\n{len(args.event_ids)} item(s): would add {total} ({world_total} world press)"
    if checked_total:
        summary += f"; judged {checked_total}, other news {rejected_total}"
    if args.decode:
        summary += f"; time from the page {page_total}, left out without a time {no_time_total}"
        summary += f", without text {no_text_total}"
    print(summary)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("event_ids", nargs="+", type=int)
    parser.add_argument("--queries", help='per country: {"UA": "Кримський міст атака"}')
    parser.add_argument("--world", help='world press: {"en": "...", "de": "...", "fr": "..."}')
    parser.add_argument("--countries", help="ISO codes instead of the item's, e.g. UA,RU")
    parser.add_argument("--min-outlets", type=int, help="Dutch outlets the world press needs")
    parser.add_argument(
        "--decode", action="store_true", help="also decode the kept links and read their times"
    )
    parser.add_argument("--no-check", action="store_true", help="leave out the LLM check")
    parser.add_argument("--verbose", action="store_true", help="show the service's log lines")
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
