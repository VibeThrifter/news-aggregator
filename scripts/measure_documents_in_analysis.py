"""Story 14.51, phase 0: does the analysis get better when it reads the government documents?

Without the backend (a start archives the paused news): nothing is stored in the database except
the texts of the documents (document_texts, local). Every answer goes to
data/documents-measure/<event>-<variant>.json (not in git).

    # read the texts of the documents tied to the news (no LLM)
    PYTHONPATH=. .venv/bin/python scripts/measure_documents_in_analysis.py read
    # news items of the last 45 days with a document that has a text
    PYTHONPATH=. .venv/bin/python scripts/measure_documents_in_analysis.py list
    # factual + critical analysis without and with the documents (4 LLM calls an item)
    PYTHONPATH=. .venv/bin/python scripts/measure_documents_in_analysis.py run 12696 11798
    # what the version with documents says about them, next to the one without
    PYTHONPATH=. .venv/bin/python scripts/measure_documents_in_analysis.py show 12696

The judgment is by two blind judges per item (docs/stories/active/story-14-51-stukken-in-de-analyse.md,
gate: no new error in 18 of 20, something added in half, no call above 450 s).
"""

# ruff: noqa: E501, T201
import asyncio
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select

from backend.app.db.models import Article, DocumentText, Event, EventArticle, EventDocument
from backend.app.db.session import get_sessionmaker
from backend.app.llm import prompt_builder
from backend.app.llm.schemas import CriticalPayloadNoStandards, FactualPayload
from backend.app.services.document_texts import STATUS_OK, DocumentTextService, phase_one_clause
from backend.app.services.insight_service import InsightService

OUT = Path(__file__).resolve().parent.parent / "data" / "documents-measure"
OUT.mkdir(parents=True, exist_ok=True)
DAYS = 45
# Words a summary uses when it names a document
DOCUMENT_WORDS = re.compile(
    r"Kamerbrief|brief aan de Kamer|motie|amendement|Kamervragen|vragen gesteld|uitspraak|rechtbank|"
    r"kantonrechter|gerechtshof|Hoge Raad|wetsartikel|artikel \d|Staatsblad|Kamerstuk|beslisnota|"
    r"persconferentie|rapport",
    re.IGNORECASE,
)


async def read() -> None:
    total: dict[str, int] = {}
    while True:
        stats = await DocumentTextService().run(limit=50)
        for key in ("read", "ok", "none", "failed"):
            total[key] = total.get(key, 0) + stats.get(key, 0)
        print(stats, flush=True)
        if not stats["read"]:
            break
    print("TOTAL", total)


async def candidates() -> list[tuple[int, str, int, list[str]]]:
    since = datetime.now(timezone.utc) - timedelta(days=DAYS)
    async with get_sessionmaker()() as session:
        rows = (
            await session.execute(
                select(Event.id, Event.title, EventDocument.doc_type, DocumentText.kind, EventDocument.title)
                .join(EventDocument, EventDocument.event_id == Event.id)
                .join(DocumentText, DocumentText.url == EventDocument.url)
                .where(
                    Event.archived_at.is_(None),
                    Event.first_seen_at >= since,
                    phase_one_clause(),
                    DocumentText.status == STATUS_OK,
                )
                .order_by(Event.id.desc())
            )
        ).all()
        outlets = dict(
            (
                await session.execute(
                    select(EventArticle.event_id, func.count(func.distinct(Article.source_name)))
                    .join(Article, Article.id == EventArticle.article_id)
                    .where(EventArticle.event_id.in_({row[0] for row in rows}), Article.is_international.is_(False))
                    .group_by(EventArticle.event_id)
                )
            ).all()
        ) if rows else {}
    items: dict[int, tuple[str, list[str]]] = {}
    for event_id, title, doc_type, kind, doc_title in rows:
        items.setdefault(event_id, (title, []))[1].append(f"{doc_type or kind or 'Stuk'}: {doc_title[:80]}")
    return [(event_id, title, outlets.get(event_id, 0), docs) for event_id, (title, docs) in items.items()]


async def show_list() -> None:
    for event_id, title, count, docs in await candidates():
        print(f"{event_id}  {count} outlets  {title[:70]}")
        for line in docs:
            print(f"        {line}")


def _switch(on: bool) -> None:
    async def flag() -> bool:
        return on

    prompt_builder.documents_on = flag


async def one(service: InsightService, event_id: int, variant: str) -> None:
    target = OUT / f"{event_id}-{variant}.json"
    if target.exists():
        print(f"RESULT {event_id} {variant} already there", flush=True)
        return
    _switch(variant == "documents")
    factual_package = await service.prompt_builder.build_factual_prompt_package(event_id, max_articles=None)
    factual_client = await service._get_client_for_phase("factual")
    critical_client = await service._get_client_for_phase("critical")
    started = time.monotonic()
    try:
        factual = await service._call_with_fallback(factual_client, factual_package.prompt, FactualPayload, phase="factual")
        factual_seconds = round(time.monotonic() - started)
        _switch(variant == "documents")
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
                "document_urls": factual_package.document_urls,
                "factual_prompt_chars": factual_package.prompt_length,
                "critical_prompt_chars": critical_package.prompt_length,
                "factual_seconds": factual_seconds,
                "critical_seconds": critical_seconds,
                "factual": factual.payload.model_dump(mode="json"),
                "critical": critical.payload.model_dump(mode="json"),
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    print(
        f"RESULT {event_id} {variant} ok factual {factual_seconds}s critical {critical_seconds}s "
        f"documents={len(factual_package.document_urls)} prompt={factual_package.prompt_length}",
        flush=True,
    )


async def run(ids: list[int]) -> None:
    service = InsightService()
    # One variant at a time per item: the switch is module-wide
    for event_id in ids:
        for variant in ("control", "documents"):
            await one(service, event_id, variant)
    print("RESULT done", flush=True)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]


def show(event_id: int) -> None:
    for variant in ("control", "documents"):
        path = OUT / f"{event_id}-{variant}.json"
        if not path.exists():
            print(f"{variant}: not run")
            continue
        data = json.loads(path.read_text())
        summary = data["factual"]["summary"]
        print(f"\n=== {variant}: {len(summary.split())} words, factual {data['factual_seconds']} s, critical {data['critical_seconds']} s, documents {len(data['document_urls'])}")
        for sentence in _sentences(summary):
            if DOCUMENT_WORDS.search(sentence):
                print(f"  - {sentence}")
        critical = json.dumps(data["critical"], ensure_ascii=False)
        hits = sorted({m.group(0).lower() for m in DOCUMENT_WORDS.finditer(critical)})
        print(f"  critical names: {', '.join(hits) or '-'}")


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        return
    command, rest = sys.argv[1], sys.argv[2:]
    if command == "read":
        asyncio.run(read())
    elif command == "list":
        asyncio.run(show_list())
    elif command == "run":
        asyncio.run(run([int(arg) for arg in rest]))
    elif command == "show":
        for arg in rest:
            show(int(arg))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
