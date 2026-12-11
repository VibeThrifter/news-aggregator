"""Eén stap doorklikken (2026-12-10): does the analysis judge a linked claim better when it reads
the linked page?

GeenStijl's "decennia oude traditie in de lokale Turkse gemeenschap" linked its own earlier piece
(which rested on NRC); the analysis called it unsourced. This script finds such claims in the
newest analyses: an unsubstantiated claim of an article whose link stands in the claim's sentence.

Without the backend; nothing is stored in the database. Output in data/link-reading-measure/ (not
in git).

    # claims the analysis called unsourced while a link stands in their sentence
    PYTHONPATH=. .venv/bin/python scripts/measure_link_reading.py list --days 14
    # what link_reading.py reads for them (no LLM): data/link-reading-measure/passages.json
    PYTHONPATH=. .venv/bin/python scripts/measure_link_reading.py passages --days 14
    # factual + critical analysis without and with the reading (4 LLM calls an item)
    PYTHONPATH=. .venv/bin/python scripts/measure_link_reading.py run 13411 13390
    # how each variant writes about those claims
    PYTHONPATH=. .venv/bin/python scripts/measure_link_reading.py show 13411

Gate (owner, 2026-12-10, "eerst meten op een stuk of tien beweringen met een link"): the passage
is about the claim in 9 of 10 (blind judge), the analysis with the reading names the source of the
claim where the passage carries it and makes no new error, no call above 450 s.
"""

# ruff: noqa: E501, T201
from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select

from backend.app.db.models import Article, Event, EventArticle, LLMInsight
from backend.app.db.session import get_sessionmaker
from backend.app.llm import prompt_builder
from backend.app.llm.schemas import CriticalPayloadNoStandards, FactualPayload
from backend.app.services import link_reading
from backend.app.services.insight_service import InsightService

OUT = Path(__file__).resolve().parent.parent / "data" / "link-reading-measure"
OUT.mkdir(parents=True, exist_ok=True)
WORD = re.compile(r"[a-zà-ÿ0-9]{4,}", re.IGNORECASE)


def _words(text: str) -> set[str]:
    return {word.casefold() for word in WORD.findall(text or "")} - link_reading.STOPWORDS


def linked_claim(claim: str, content: str, refs: list[dict]) -> dict | None:
    """The link whose sentence in ``content`` is the claim: half of the claim's words (at least
    three) stand in it, and the link stands on two words or more."""

    claim_words = _words(claim)
    need = max(3, len(claim_words) / 2)
    best: tuple[float, dict] | None = None
    for ref in refs:
        words = str(ref.get("text") or "")
        if len(words.split()) < 2:
            continue
        sentence = link_reading.claim_sentence(content, words)
        common = len(claim_words & _words(sentence))
        if common >= need and (best is None or common > best[0]):
            best = (common, {**ref, "sentence": sentence})
    return best[1] if best else None


async def claims(days: int) -> list[dict[str, Any]]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    found: list[dict[str, Any]] = []
    async with get_sessionmaker()() as session:
        rows = (
            await session.execute(
                select(LLMInsight.event_id, LLMInsight.unsubstantiated_claims, LLMInsight.generated_at, Event.title)
                .join(Event, Event.id == LLMInsight.event_id)
                .where(Event.first_seen_at >= since, LLMInsight.unsubstantiated_claims.is_not(None))
                .order_by(LLMInsight.generated_at.desc())
            )
        ).all()
        newest: dict[int, tuple[Any, str]] = {}
        for event_id, items, _, title in rows:
            newest.setdefault(event_id, (items, title))
        for event_id, (items, title) in newest.items():
            articles = {
                article.url: article
                for article in (
                    await session.execute(
                        select(Article)
                        .join(EventArticle, EventArticle.article_id == Article.id)
                        .where(EventArticle.event_id == event_id, Article.is_international.is_not(True))
                    )
                ).scalars()
            }
            for item in items or []:
                article = articles.get(str(item.get("article_url") or ""))
                if article is None:
                    continue
                refs = [dict(ref) for ref in (article.source_metadata or {}).get("link_refs") or []]
                ref = linked_claim(str(item.get("claim") or ""), article.content or "", refs)
                if ref is None:
                    continue
                found.append(
                    {
                        "event_id": event_id,
                        "event": title,
                        "outlet": article.source_name,
                        "claim": item.get("claim"),
                        "evidence_provided": item.get("evidence_provided"),
                        "link": ref,
                        "content": article.content,
                    }
                )
    return found


async def show_list(days: int) -> None:
    items = await claims(days)
    for item in items:
        print(f"{item['event_id']}  {item['outlet']}: {str(item['claim'])[:90]}")
        print(f"        link \"{item['link']['text']}\" → {item['link']['url'][:90]}{' (eigen)' if item['link'].get('own') else ''}")
        print(f"        analyse: {str(item['evidence_provided'])[:120]}")
    print(f"{len(items)} beweringen in {len({i['event_id'] for i in items})} items")


async def passages(days: int) -> None:
    items = await claims(days)
    out = []
    for item in items:
        readings = await link_reading.read_links([(item["content"], [item["link"]])], limit=1)
        reading = readings.get(item["link"]["url"])
        out.append(
            {
                "event_id": item["event_id"],
                "outlet": item["outlet"],
                "claim": item["claim"],
                "sentence": item["link"]["sentence"],
                "link_words": item["link"]["text"],
                "url": item["link"]["url"],
                "own": bool(item["link"].get("own")),
                "analysis_said": item["evidence_provided"],
                "read": link_reading.reading_line(reading) if reading else None,
            }
        )
        print(f"{item['event_id']} {item['outlet']}: {'gelezen' if reading else 'NIET gelezen'}  {item['link']['url'][:80]}")
    (OUT / "passages.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"{sum(1 for o in out if o['read'])} van {len(out)} gelezen → {OUT / 'passages.json'}")


def _switch(on: bool) -> None:
    async def flag() -> bool:
        return on

    prompt_builder.links_on = flag


async def one(service: InsightService, event_id: int, variant: str) -> None:
    target = OUT / f"{event_id}-{variant}.json"
    if target.exists():
        print(f"RESULT {event_id} {variant} already there", flush=True)
        return
    _switch(variant == "reading")
    factual_package = await service.prompt_builder.build_factual_prompt_package(event_id, max_articles=None)
    factual_client = await service._get_client_for_phase("factual")
    critical_client = await service._get_client_for_phase("critical")
    started = time.monotonic()
    try:
        factual = await service._call_with_fallback(factual_client, factual_package.prompt, FactualPayload, phase="factual")
        factual_seconds = round(time.monotonic() - started)
        critical_package = await service.prompt_builder.build_critical_prompt_package(
            event_id, factual_summary=factual.payload.summary, max_articles=None
        )
        started = time.monotonic()
        critical = await service._call_with_fallback(
            critical_client, critical_package.prompt, CriticalPayloadNoStandards, phase="critical"
        )
        critical_seconds = round(time.monotonic() - started)
    except Exception as exc:  # the next one goes on
        print(f"RESULT {event_id} {variant} FAILED {type(exc).__name__}: {str(exc)[:200]}", flush=True)
        return
    target.write_text(
        json.dumps(
            {
                "event_id": event_id,
                "variant": variant,
                "model": factual.model,
                "factual_prompt_chars": factual_package.prompt_length,
                "critical_prompt_chars": critical_package.prompt_length,
                "factual_seconds": factual_seconds,
                "critical_seconds": critical_seconds,
                "critical_prompt": critical_package.prompt,
                "factual": factual.payload.model_dump(mode="json"),
                "critical": critical.payload.model_dump(mode="json"),
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    print(
        f"RESULT {event_id} {variant} ok factual {factual_seconds}s critical {critical_seconds}s "
        f"prompt={factual_package.prompt_length}/{critical_package.prompt_length}",
        flush=True,
    )


async def run(ids: list[int]) -> None:
    service = InsightService()
    for event_id in ids:  # one variant at a time: the switch is module-wide
        for variant in ("control", "reading"):
            await one(service, event_id, variant)
    print("RESULT done", flush=True)


def show(event_id: int) -> None:
    for variant in ("control", "reading"):
        path = OUT / f"{event_id}-{variant}.json"
        if not path.exists():
            print(f"{variant}: not run")
            continue
        data = json.loads(path.read_text())
        print(f"\n=== {variant}: factual {data['factual_seconds']} s, critical {data['critical_seconds']} s")
        for item in data["critical"].get("unsubstantiated_claims") or []:
            print(f"  - {item.get('claim', '')[:110]}")
            print(f"      bewijs: {item.get('evidence_provided', '')[:300]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Eén stap doorklikken meten")
    parser.add_argument("command", choices=["list", "passages", "run", "show"])
    parser.add_argument("ids", nargs="*", type=int)
    parser.add_argument("--days", type=int, default=14)
    args = parser.parse_args()
    if args.command == "list":
        asyncio.run(show_list(args.days))
    elif args.command == "passages":
        asyncio.run(passages(args.days))
    elif args.command == "run":
        asyncio.run(run(args.ids))
    else:
        for event_id in args.ids:
            show(event_id)


if __name__ == "__main__":
    main()
