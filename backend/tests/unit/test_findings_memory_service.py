"""Story 14.58: the analysis keeps earlier claims with the switch on, and the overwritten analysis
goes to the history either way."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from backend.app.db.models import Article, Event, EventArticle, LLMInsight, LLMInsightHistory
from backend.app.llm.client import BaseLLMClient, LLMGenericResult
from backend.app.llm.prompt_builder import PromptGenerationResult
from backend.app.llm.schemas import FactualPayload, UnsubstantiatedClaim
from backend.tests.unit._exploration_fixtures import (
    make_session_factory,
    make_settings,
    real_module,
)

NOS = "https://nos.nl/artikel/1"
TEXT = (
    "De politie heeft in Gorinchem drie verdachten aangehouden voor stemfraude. "
    "Volgens de burgemeester zijn honderden stempassen gekocht bij kwetsbare bewoners. "
    "Een woordvoerder zegt dat de uitslag van de verkiezingen niet in gevaar is."
)
OLD_CLAIM = {
    "claim": "Honderden stempassen zijn gekocht bij kwetsbare bewoners",
    "presented_as": "feit",
    "source_in_article": "de burgemeester",
    "article_url": NOS,
    "evidence_provided": "geen",
}
SUMMARY = "Stemfraude in Gorinchem\n\n" + "De politie hield drie verdachten aan. " * 5


class _PromptBuilder:
    result = PromptGenerationResult(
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

    async def generate(self, prompt: str, *, correlation_id=None):  # pragma: no cover
        raise NotImplementedError

    async def generate_json(self, prompt: str, schema_class, *, correlation_id=None):
        payload = FactualPayload(summary=SUMMARY, timeline=[], clusters=[], contradictions=[])
        if not issubclass(schema_class, FactualPayload):
            payload = schema_class(
                unsubstantiated_claims=[
                    UnsubstantiatedClaim(
                        claim="De uitslag van de verkiezingen is niet in gevaar",
                        presented_as="feit",
                        source_in_article="een woordvoerder",
                        article_url=NOS,
                        evidence_provided="geen",
                    )
                ]
            )
        return LLMGenericResult(
            provider="mistral", model="m", payload=payload, raw_content="{}", usage=None
        )


async def _analyse(monkeypatch, *, on: bool) -> tuple[LLMInsight, list[LLMInsightHistory]]:
    module = real_module("backend.app.services.insight_service")
    factory, engine = await make_session_factory()
    now = datetime.now(timezone.utc)
    async with factory() as session:
        event = Event(slug="fraude", title="Fraude", first_seen_at=now, last_updated_at=now)
        article = Article(
            id=1, guid="nos-1", url=NOS, title="Stemfraude", content=TEXT, source_name="NOS"
        )
        session.add_all([event, article])
        await session.flush()
        session.add_all(
            [
                EventArticle(event_id=event.id, article_id=1),
                LLMInsight(
                    event_id=event.id,
                    provider="mistral",
                    model="m",
                    prompt_metadata={"selected_article_ids": [1]},
                    summary="Oud",
                    unsubstantiated_claims=[OLD_CLAIM],
                    generated_at=datetime(2026, 12, 10, 9, tzinfo=timezone.utc),
                ),
            ]
        )
        await session.commit()
        event_id = event.id
    client = _Client()
    service = module.InsightService(
        session_factory=factory,
        prompt_builder=_PromptBuilder(),
        client=client,
        settings=make_settings(mistral_api_key="test"),
        exploration_hook=None,
    )

    async def client_for_phase(phase: str):
        return client

    async def switch() -> bool:
        return on

    monkeypatch.setattr(service, "_get_client_for_phase", client_for_phase)
    monkeypatch.setattr(module.findings_memory, "findings_memory_on", switch)
    await service.generate_for_event(event_id, skip_international_enrichment=True)
    async with factory() as session:
        insight = (await session.execute(select(LLMInsight))).scalars().one()
        history = list((await session.execute(select(LLMInsightHistory))).scalars())
    await engine.dispose()
    return insight, history


@pytest.mark.asyncio
async def test_off_the_new_analysis_keeps_only_its_own_claims(monkeypatch) -> None:
    insight, history = await _analyse(monkeypatch, on=False)
    assert [claim["claim"] for claim in insight.unsubstantiated_claims] == [
        "De uitslag van de verkiezingen is niet in gevaar"
    ]
    assert "seen" not in insight.unsubstantiated_claims[0]
    assert "findings_memory" not in insight.prompt_metadata
    # the overwritten analysis is kept either way
    assert len(history) == 1
    assert history[0].findings["unsubstantiated_claims"] == [OLD_CLAIM]


@pytest.mark.asyncio
async def test_on_the_earlier_claim_that_still_holds_stays_after_the_own_one(monkeypatch) -> None:
    insight, history = await _analyse(monkeypatch, on=True)
    claims = insight.unsubstantiated_claims
    assert [claim["claim"] for claim in claims] == [
        "De uitslag van de verkiezingen is niet in gevaar",
        OLD_CLAIM["claim"],
    ]
    assert claims[1]["carried"] is True
    assert (claims[1]["seen"], claims[1]["of"]) == (1, 2)
    assert insight.prompt_metadata["findings_memory"]["kept"] == 1
    assert len(history) == 1
