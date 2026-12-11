"""Story 14.58: an analysis a newer one overwrites goes to the local history first."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.app.db.models import Base, Event, LLMInsight, LLMInsightHistory
from backend.app.repositories import insight_repo
from backend.app.repositories.insight_repo import InsightRepository


async def _factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False), engine


async def _event(factory) -> int:
    now = datetime.now(timezone.utc)
    async with factory() as session:
        event = Event(slug="fraude", title="Fraude", first_seen_at=now, last_updated_at=now)
        session.add(event)
        await session.commit()
        return event.id


def _analysis(claim: str, *, at: datetime) -> dict:
    return {
        "provider": "claude-code",
        "model": "haiku",
        "prompt_metadata": {"selected_article_ids": [1, 2]},
        "summary": f"Samenvatting over {claim}",
        "timeline": [{"time": "09:00", "headline": "Aanhouding", "sources": ["NOS"]}],
        "clusters": [],
        "contradictions": [],
        "fallacies": [],
        "unsubstantiated_claims": [
            {"claim": claim, "article_url": "https://nos.nl/a", "presented_as": "feit"}
        ],
        "authority_analysis": [{"authority": "OM", "speaks": "ja"}],
        "raw_response": "FACTUAL: ...",
        "generated_at": at,
    }


async def _history(factory) -> list[LLMInsightHistory]:
    async with factory() as session:
        stmt = select(LLMInsightHistory).order_by(LLMInsightHistory.id)
        return list((await session.execute(stmt)).scalars())


@pytest.mark.asyncio
async def test_first_analysis_leaves_no_history() -> None:
    factory, engine = await _factory()
    event_id = await _event(factory)
    async with factory() as session:
        result = await InsightRepository(session).upsert_insight(
            event_id=event_id, **_analysis("A", at=datetime.now(timezone.utc))
        )
        await session.commit()
    assert result.created
    assert await _history(factory) == []
    await engine.dispose()


@pytest.mark.asyncio
async def test_overwritten_analysis_goes_to_history_without_raw_response() -> None:
    factory, engine = await _factory()
    event_id = await _event(factory)
    first = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
    second = first + timedelta(hours=2)
    async with factory() as session:
        await InsightRepository(session).upsert_insight(
            event_id=event_id, **_analysis("de oude bewering", at=first)
        )
        await session.commit()
    async with factory() as session:
        result = await InsightRepository(session).upsert_insight(
            event_id=event_id, **_analysis("de nieuwe bewering", at=second)
        )
        await session.commit()

    assert not result.created
    rows = await _history(factory)
    assert len(rows) == 1
    old = rows[0]
    assert old.event_id == event_id
    assert old.provider == "claude-code"
    assert old.summary == "Samenvatting over de oude bewering"
    assert old.prompt_metadata == {"selected_article_ids": [1, 2]}
    assert old.generated_at.replace(tzinfo=timezone.utc) == first
    assert old.replaced_at.replace(tzinfo=timezone.utc) == second
    assert old.findings["unsubstantiated_claims"][0]["claim"] == "de oude bewering"
    assert old.findings["authority_analysis"] == [{"authority": "OM", "speaks": "ja"}]
    assert old.findings["timeline"][0]["headline"] == "Aanhouding"
    # every list of the row comes along under its column name; no raw response, no keys twice
    assert "raw_response" not in old.findings
    assert {"summary", "prompt_metadata", "generated_at", "id"}.isdisjoint(old.findings)
    assert {"coverage_gaps", "frames", "maatstaven", "timing_analysis"} <= set(old.findings)
    async with factory() as session:
        live = (await session.execute(select(LLMInsight))).scalar_one()
    assert live.unsubstantiated_claims[0]["claim"] == "de nieuwe bewering"
    await engine.dispose()


@pytest.mark.asyncio
async def test_same_analysis_saved_again_is_not_kept_twice() -> None:
    factory, engine = await _factory()
    event_id = await _event(factory)
    at = datetime.now(timezone.utc)
    for _ in range(2):
        async with factory() as session:
            await InsightRepository(session).upsert_insight(
                event_id=event_id, **_analysis("A", at=at)
            )
            await session.commit()
    assert await _history(factory) == []
    await engine.dispose()


@pytest.mark.asyncio
async def test_failed_history_write_never_costs_the_new_analysis(monkeypatch) -> None:
    factory, engine = await _factory()
    event_id = await _event(factory)
    first = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
    async with factory() as session:
        await InsightRepository(session).upsert_insight(
            event_id=event_id, **_analysis("A", at=first)
        )
        await session.commit()

    def broken(insight, *, replaced_at):
        # model is NOT NULL: the insert in the savepoint fails
        return LLMInsightHistory(
            event_id=insight.event_id, provider=insight.provider, model=None, generated_at=first
        )

    monkeypatch.setattr(insight_repo, "history_row", broken)
    async with factory() as session:
        await InsightRepository(session).upsert_insight(
            event_id=event_id, **_analysis("B", at=first + timedelta(hours=1))
        )
        await session.commit()

    assert await _history(factory) == []
    async with factory() as session:
        live = (await session.execute(select(LLMInsight))).scalar_one()
    assert live.unsubstantiated_claims[0]["claim"] == "B"
    await engine.dispose()
