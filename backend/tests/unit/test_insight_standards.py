# ruff: noqa: S101
"""Journalistieke maatstaven in the critical analysis, behind STANDARDS_ENABLED (Story 14.44)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from backend.app.db.models import LLMInsight
from backend.app.llm.client import BaseLLMClient, LLMGenericResult
from backend.app.llm.prompt_builder import PromptGenerationResult
from backend.app.llm.schemas import (
    ArticleStandards,
    CriticalPayload,
    CriticalPayloadNoStandards,
    FactualPayload,
)
from backend.tests.unit._exploration_fixtures import (
    make_session_factory,
    make_settings,
    real_module,
    seed_event,
)

SUMMARY = "Raad besluit over windpark\n\n" + "De gemeenteraad stemde in met het windpark. " * 5
KEPT = [
    {"article_id": 1, "article_url": "https://nos.nl/a", "wederhoor": [], "mening_eigen_stem": []}
]


class _PromptBuilder:
    def __init__(self) -> None:
        self.result = PromptGenerationResult(
            prompt="PROMPT",
            prompt_length=6,
            selected_article_ids=[1],
            selected_count=1,
            total_articles=1,
        )

    async def build_factual_prompt_package(self, event_id: int, max_articles=None):
        return self.result

    async def build_critical_prompt_package(
        self, event_id: int, factual_summary: str, max_articles=None
    ):
        return self.result


class _Client(BaseLLMClient):
    provider = "mistral"

    def __init__(self) -> None:
        self.schemas: list[type] = []
        # The model answers with maatstaven even when it was not asked for them
        self.critical = CriticalPayload(
            maatstaven=[
                ArticleStandards(
                    article_url="https://nos.nl/a",
                    mening_eigen_stem=[{"zin": "Een blunder", "oordeel": "blunder"}],
                )
            ]
        )

    async def generate(self, prompt: str, *, correlation_id=None):  # pragma: no cover
        raise NotImplementedError

    async def generate_json(self, prompt: str, schema_class, *, correlation_id=None):
        self.schemas.append(schema_class)
        payload = FactualPayload(summary=SUMMARY, timeline=[], clusters=[], contradictions=[])
        if not issubclass(schema_class, FactualPayload):
            payload = self.critical
        return LLMGenericResult(
            provider="mistral", model="m", payload=payload, raw_content="{}", usage=None
        )


async def _analyse(monkeypatch, **settings_overrides) -> tuple[_Client, LLMInsight, list[Any]]:
    module = real_module("backend.app.services.insight_service")
    factory, engine = await make_session_factory()
    event_id = await seed_event(factory, slug="windpark", llm_title=None)
    client = _Client()
    service = module.InsightService(
        session_factory=factory,
        prompt_builder=_PromptBuilder(),
        client=client,
        settings=make_settings(mistral_api_key="test", **settings_overrides),
        exploration_hook=None,
    )
    checked: list[Any] = []

    async def client_for_phase(phase: str):
        return client

    async def standards_for(package, payload, *, event_id, correlation_id=None):
        checked.append(payload.maatstaven)
        return KEPT, {"hearings_given": 0}

    monkeypatch.setattr(service, "_get_client_for_phase", client_for_phase)
    monkeypatch.setattr(service, "standards_for", standards_for)
    await service.generate_for_event(event_id, skip_international_enrichment=True)
    async with factory() as session:
        insight = (await session.execute(select(LLMInsight))).scalars().one()
    await engine.dispose()
    return client, insight, checked


@pytest.mark.asyncio
async def test_off_the_model_is_not_asked_and_nothing_is_stored(monkeypatch) -> None:
    client, insight, checked = await _analyse(monkeypatch)
    assert CriticalPayloadNoStandards in client.schemas and CriticalPayload not in client.schemas
    assert checked == []
    assert insight.maatstaven is None
    assert "maatstaven" not in (insight.prompt_metadata or {})


@pytest.mark.asyncio
async def test_on_the_findings_are_checked_and_stored(monkeypatch) -> None:
    client, insight, checked = await _analyse(monkeypatch, standards_enabled=True)
    assert CriticalPayload in client.schemas and CriticalPayloadNoStandards not in client.schemas
    assert len(checked) == 1 and len(checked[0]) == 1
    assert insight.maatstaven == KEPT
    assert insight.prompt_metadata["maatstaven"] == {"hearings_given": 0}
