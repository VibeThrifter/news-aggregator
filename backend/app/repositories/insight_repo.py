"""Repository helpers for persisting LLM insights."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import desc, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.logging import get_logger
from backend.app.db.models import LLMInsight, LLMInsightHistory

logger = get_logger(__name__)

# Columns of llm_insights that are no finding: the history keeps them in their own column or,
# the raw response, not at all
_NOT_FINDINGS = frozenset(
    {
        "id",
        "event_id",
        "provider",
        "model",
        "prompt_metadata",
        "summary",
        "raw_response",
        "generated_at",
    }
)


def _same_moment(first: datetime | None, second: datetime) -> bool:
    """The same analysis saved again (a naive time from the database is UTC)."""

    if first is None:
        return False
    if first.tzinfo is None:
        first = first.replace(tzinfo=timezone.utc)
    if second.tzinfo is None:
        second = second.replace(tzinfo=timezone.utc)
    return first == second


def history_row(insight: LLMInsight, *, replaced_at: datetime) -> LLMInsightHistory:
    """The history row of an analysis that is about to be overwritten (Story 14.58): every list
    and block of the row under its column name, so a list added to llm_insights comes along."""

    findings = {
        attribute.key: getattr(insight, attribute.key)
        for attribute in inspect(LLMInsight).column_attrs
        if attribute.key not in _NOT_FINDINGS
    }
    return LLMInsightHistory(
        event_id=insight.event_id,
        provider=insight.provider,
        model=insight.model,
        generated_at=insight.generated_at,
        replaced_at=replaced_at,
        prompt_metadata=insight.prompt_metadata,
        summary=insight.summary,
        findings=findings,
    )


@dataclass
class InsightPersistenceResult:
    """Describe the outcome of an insight persistence operation."""

    insight: LLMInsight
    created: bool


class InsightRepository:
    """Encapsulates read/write operations for LLM insights."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.log = logger.bind(component="InsightRepository")

    async def get_by_event_and_provider(self, event_id: int, provider: str) -> Optional[LLMInsight]:
        stmt = (
            select(LLMInsight)
            .where(LLMInsight.event_id == event_id)
            .where(LLMInsight.provider == provider)
        )
        result = await self.session.execute(stmt)
        insight = result.scalar_one_or_none()
        return insight

    async def get_latest_insight(self, event_id: int) -> Optional[LLMInsight]:
        """Return the most recent insight for an event regardless of provider."""

        stmt = (
            select(LLMInsight)
            .where(LLMInsight.event_id == event_id)
            .order_by(desc(LLMInsight.generated_at))
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert_insight(
        self,
        *,
        event_id: int,
        provider: str,
        model: str,
        prompt_metadata: Dict[str, Any] | None,
        summary: str | None,
        timeline: list[Dict[str, Any]],
        clusters: list[Dict[str, Any]],
        contradictions: list[Dict[str, Any]],
        fallacies: list[Dict[str, Any]],
        frames: list[Dict[str, Any]] | None = None,
        involved_countries: list[Dict[str, Any]] | None = None,
        coverage_gaps: list[Dict[str, Any]] | None = None,
        # Kritische analyse velden
        unsubstantiated_claims: list[Dict[str, Any]] | None = None,
        authority_analysis: list[Dict[str, Any]] | None = None,
        media_analysis: list[Dict[str, Any]] | None = None,
        statistical_issues: list[Dict[str, Any]] | None = None,
        timing_analysis: Dict[str, Any] | None = None,
        scientific_plurality: Dict[str, Any] | None = None,
        maatstaven: list[Dict[str, Any]] | None = None,
        origin: Dict[str, Any] | None = None,
        raw_response: str | None,
        generated_at: datetime | None = None,
    ) -> InsightPersistenceResult:
        """Create or update an insight for the given event/provider tuple."""

        timestamp = generated_at or datetime.now(timezone.utc)
        existing = await self.get_by_event_and_provider(event_id, provider)
        created = False

        if existing:
            if not _same_moment(existing.generated_at, timestamp):
                await self._keep_in_history(existing, replaced_at=timestamp)
            existing.model = model
            existing.prompt_metadata = prompt_metadata
            existing.summary = summary
            existing.timeline = timeline
            existing.clusters = clusters
            existing.contradictions = contradictions
            existing.involved_countries = involved_countries
            existing.fallacies = fallacies
            existing.frames = frames
            existing.coverage_gaps = coverage_gaps
            existing.unsubstantiated_claims = unsubstantiated_claims
            existing.authority_analysis = authority_analysis
            existing.media_analysis = media_analysis
            existing.statistical_issues = statistical_issues
            existing.timing_analysis = timing_analysis
            existing.scientific_plurality = scientific_plurality
            existing.maatstaven = maatstaven
            existing.origin = origin
            existing.raw_response = raw_response
            existing.generated_at = timestamp
            insight = existing
            self.log.info("insight_updated", event_id=event_id, provider=provider)
        else:
            insight = LLMInsight(
                event_id=event_id,
                provider=provider,
                model=model,
                prompt_metadata=prompt_metadata,
                summary=summary,
                timeline=timeline,
                clusters=clusters,
                contradictions=contradictions,
                involved_countries=involved_countries,
                fallacies=fallacies,
                frames=frames,
                coverage_gaps=coverage_gaps,
                unsubstantiated_claims=unsubstantiated_claims,
                authority_analysis=authority_analysis,
                media_analysis=media_analysis,
                statistical_issues=statistical_issues,
                timing_analysis=timing_analysis,
                scientific_plurality=scientific_plurality,
                maatstaven=maatstaven,
                origin=origin,
                raw_response=raw_response,
                generated_at=timestamp,
            )
            self.session.add(insight)
            created = True
            self.log.info("insight_created", event_id=event_id, provider=provider)

        await self.session.flush()
        return InsightPersistenceResult(insight=insight, created=created)

    async def _keep_in_history(self, insight: LLMInsight, *, replaced_at: datetime) -> None:
        """Story 14.58: the analysis a new one overwrites goes to the local history first. In a
        savepoint, so a failure here never costs the new analysis."""

        row = history_row(insight, replaced_at=replaced_at)
        try:
            async with self.session.begin_nested():
                self.session.add(row)
        except Exception as exc:  # noqa: BLE001 - the history is extra, the analysis goes on
            self.log.warning(
                "insight_history_failed",
                event_id=insight.event_id,
                provider=insight.provider,
                error=str(exc),
                error_type=type(exc).__name__,
            )


__all__ = ["InsightRepository", "InsightPersistenceResult"]
