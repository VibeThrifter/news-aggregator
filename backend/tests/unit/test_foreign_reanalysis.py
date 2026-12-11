# ruff: noqa: S101
"""Story 14.57: a foreign paper with its own text that joins after the analysis starts one more
analysis, once per item, while the news is recent, at most a number a day."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backend.app.db.models import Article, Event, EventArticle, ForeignReanalysis, LLMInsight
from backend.tests.unit._exploration_fixtures import (
    make_session_factory,
    make_settings,
    real_module,
)

NOW = datetime.now(timezone.utc)
TEXT = " ".join(["Сотні тисяч людей знову залишилися без світла після атак."] * 30)


async def _seed(
    factory,
    slug: str,
    *,
    foreign: tuple[str, ...] = ("BBC",),
    text: str = TEXT,
    first_seen_ago: timedelta = timedelta(hours=10),
    dutch: int = 2,
) -> tuple[int, list[int]]:
    async with factory() as session:
        event = Event(
            slug=slug,
            title="Stroom",
            first_seen_at=NOW - first_seen_ago,
            last_updated_at=NOW,
            article_count=dutch + len(foreign),
        )
        session.add(event)
        await session.flush()
        foreign_ids: list[int] = []
        outlets = [(f"NL{idx}", False) for idx in range(dutch)] + [(f, True) for f in foreign]
        for idx, (outlet, international) in enumerate(outlets):
            article = Article(
                guid=f"{slug}-{idx}",
                url=f"https://example.com/{slug}-{idx}",
                title=f"Stroomstoring {idx}",
                content=text if international else "Een Nederlands artikel over de stroom.",
                source_name=outlet,
                is_international=international,
                published_at=NOW - timedelta(hours=1),
                fetched_at=NOW - timedelta(hours=1),
            )
            session.add(article)
            await session.flush()
            if international:
                foreign_ids.append(article.id)
            session.add(EventArticle(event_id=event.id, article_id=article.id))
        await session.commit()
        return event.id, foreign_ids


async def _analyse(factory, event_id: int, *, ago: timedelta, read: list[int]) -> None:
    async with factory() as session:
        session.add(
            LLMInsight(
                event_id=event_id,
                provider="claude-code",
                model="claude-code:haiku",
                prompt_metadata={"selected_article_ids": read, "foreign_text_ids": read},
                timeline=[],
                clusters=[],
                contradictions=[],
                fallacies=[],
                raw_response="{}",
                generated_at=NOW - ago,
            )
        )
        await session.commit()


def make_service(factory, monkeypatch, *, on: bool = True, daily: int = 10):
    module = real_module("backend.app.services.insight_service")

    async def flag() -> bool:
        return on

    monkeypatch.setattr(module, "foreign_as_source_on", flag)
    from backend.app.core import settings_registry

    real_read = settings_registry.read

    async def read(key: str):
        return daily if key == "foreign_reanalyse_daily" else await real_read(key)

    monkeypatch.setattr(settings_registry, "read", read)
    return module.InsightService(
        session_factory=factory,
        prompt_builder=SimpleNamespace(),
        client=SimpleNamespace(provider="stub"),
        settings=make_settings(mistral_api_key="test"),
    )


@pytest.mark.asyncio
async def test_a_foreign_text_read_by_no_analysis_starts_one_more(monkeypatch) -> None:
    factory, engine = await make_session_factory()
    event_id, _ = await _seed(factory, "stroom")
    await _analyse(factory, event_id, ago=timedelta(hours=1), read=[])

    off = make_service(factory, monkeypatch, on=False)
    assert await off._events_with_unread_foreign(limit=10) == []
    service = make_service(factory, monkeypatch)
    assert await service._events_with_unread_foreign(limit=10) == [event_id]

    # Once per item
    await service._mark_foreign_reanalysis(event_id)
    assert await service._events_with_unread_foreign(limit=10) == []
    await engine.dispose()


@pytest.mark.asyncio
async def test_no_extra_analysis_when_read_unreadable_young_old_or_over_the_day(
    monkeypatch,
) -> None:
    factory, engine = await make_session_factory()
    read, foreign_ids = await _seed(factory, "read")
    await _analyse(factory, read, ago=timedelta(hours=1), read=foreign_ids)
    headline, _ = await _seed(factory, "headline", text="BBC: Power cuts in Ukraine - BBC")
    await _analyse(factory, headline, ago=timedelta(hours=1), read=[])
    fresh, _ = await _seed(factory, "fresh")
    await _analyse(factory, fresh, ago=timedelta(minutes=10), read=[])
    old, _ = await _seed(factory, "old", first_seen_ago=timedelta(hours=80))
    await _analyse(factory, old, ago=timedelta(hours=1), read=[])
    service = make_service(factory, monkeypatch)

    assert await service._events_with_unread_foreign(limit=10) == []

    waiting, _ = await _seed(factory, "waiting")
    await _analyse(factory, waiting, ago=timedelta(hours=1), read=[])
    async with factory() as session:
        session.add(ForeignReanalysis(event_id=read, reanalysed_at=NOW - timedelta(hours=2)))
        await session.commit()
    capped = make_service(factory, monkeypatch, daily=1)
    assert await capped._events_with_unread_foreign(limit=10) == []
    service = make_service(factory, monkeypatch)
    assert await service._events_with_unread_foreign(limit=10) == [waiting]
    await engine.dispose()


@pytest.mark.asyncio
async def test_four_foreign_outlets_read_is_enough_and_more_dutch_outlets_go_first(
    monkeypatch,
) -> None:
    factory, engine = await make_session_factory()
    full, foreign_ids = await _seed(factory, "full", foreign=("A", "B", "C", "D", "E"))
    # Four of five read: the prompt has no fifth place, a new analysis would not read it
    await _analyse(factory, full, ago=timedelta(hours=1), read=foreign_ids[:4])
    small, _ = await _seed(factory, "small", dutch=1)
    await _analyse(factory, small, ago=timedelta(hours=1), read=[])
    big, _ = await _seed(factory, "big", dutch=5)
    await _analyse(factory, big, ago=timedelta(hours=1), read=[])
    service = make_service(factory, monkeypatch)

    assert await service._events_with_unread_foreign(limit=10) == [big, small]
    assert await service._events_with_unread_foreign(limit=1) == [big]
    await engine.dispose()


@pytest.mark.asyncio
async def test_backfill_marks_the_foreign_reanalysis(monkeypatch) -> None:
    factory, engine = await make_session_factory()
    event_id, _ = await _seed(factory, "stroom")
    await _analyse(factory, event_id, ago=timedelta(hours=1), read=[])
    service = make_service(factory, monkeypatch)
    done: list[int] = []

    async def generate(event_id: int, **kwargs) -> None:
        done.append(event_id)

    async def none(**kwargs) -> list[int]:
        return []

    service.generate_for_event = generate
    service._events_missing_dutch_outlets = none
    service._events_with_unread_documents = none

    stats = await service.backfill_missing_insights(limit=5)

    assert done == [event_id] and stats["events_foreign"] == 1
    async with factory() as session:
        assert await session.get(ForeignReanalysis, event_id) is not None
    assert await service._events_with_unread_foreign(limit=5) == []
    await engine.dispose()
