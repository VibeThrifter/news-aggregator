"""Service orchestrating prompt building, LLM calls, and insight persistence."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import exists, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import get_logger
from backend.app.db.models import (
    Article,
    DocumentReanalysis,
    DocumentText,
    Event,
    EventArticle,
    EventDocument,
    ForeignReanalysis,
    LLMInsight,
)
from backend.app.db.session import get_sessionmaker
from backend.app.llm.claude_code import is_claude_code
from backend.app.llm.origin import OriginArticle, check_origin
from backend.app.llm.client import (
    BaseLLMClient,
    DeepSeekClient,
    GeminiClient,
    LLMGenericResult,
    LLMQuotaExhaustedError,
    LLMRateLimitError,
    LLMResult,
    LLMTimeoutError,
    MistralClient,
)
from backend.app.llm.angle_groups import AngleDivision, apply_division, simple_division_prompt
from backend.app.llm.post_angles import (
    PostAngles,
    PostForAngle,
    apply_post_angles,
    post_angles_prompt,
)
from backend.app.llm.prompt_builder import (
    FOREIGN_RESERVE,
    FOREIGN_RESERVE_SOURCE,
    PromptBuilder,
    PromptGenerationResult,
)
from backend.app.llm.providers import build_llm_client
from backend.app.llm.schemas import (
    CriticalPayload,
    CriticalPayloadNoStandards,
    FactualPayload,
    FactualPayloadNoOrigin,
    InsightCluster,
    InsightsPayload,
    KeywordExtractionPayload,
)
from backend.app.llm.title import extract_title_from_summary
from backend.app.llm.usage import llm_step
from backend.app.repositories import InsightRepository
from backend.app.services import findings_memory
from backend.app.services.llm_config_service import get_llm_config_service
from backend.app.services.standards import ArticleText, check_standards
from backend.app.services.social_posts import PLATFORM_NAMES, POST_SOURCES
from backend.app.services.release_flags import not_release_clause, release_as_source_on
from backend.app.services.talkshow_flags import not_talkshow_clause, reanalyse_on
from backend.app.services.document_texts import STATUS_OK, documents_on, phase_one_clause
from backend.app.services.foreign_text import foreign_as_source_on, readable

logger = get_logger(__name__).bind(component="InsightService")


# Backwards-compatible alias; the implementation lives in backend.app.llm.title (Story 11.8).
_extract_title_from_summary = extract_title_from_summary

# Story 11.8: signature of the exploration refresh hook called after insight generation.
ExplorationHook = Callable[..., Awaitable[Any]]
# Maximum time the exploration refresh may add to an insight generation run.
EXPLORATION_HOOK_TIMEOUT_SECONDS = 30
# A growing event gets a new analysis at most this often (EventService and the backfill).
INSIGHT_REFRESH_TTL = timedelta(minutes=30)


@dataclass(slots=True)
class InsightGenerationOutcome:
    """Return type describing stored insights and associated payload."""

    insight: LLMInsight
    created: bool
    payload: InsightsPayload
    llm_result: LLMResult


class InsightService:
    """Generate LLM insights for events and persist them."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        prompt_builder: PromptBuilder | None = None,
        client: BaseLLMClient | None = None,
        settings: Settings | None = None,
        exploration_hook: ExplorationHook | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = session_factory or get_sessionmaker()
        self.prompt_builder = prompt_builder or PromptBuilder(settings=self.settings)
        self.client = client or self._build_client()
        # Story 11.8: refresh precomputed entities/related events after insight generation.
        self._exploration_hook = exploration_hook

    def _build_client(self, provider: str | None = None) -> BaseLLMClient:
        """Build an LLM client for the specified provider."""
        provider = (provider or self.settings.llm_provider or "mistral").lower()
        if is_claude_code(provider):
            return build_llm_client(provider, self.settings)
        if provider == "mistral":
            return MistralClient(settings=self.settings)
        if provider == "deepseek":
            return DeepSeekClient(settings=self.settings, use_reasoner=False)
        if provider == "deepseek-r1":
            return DeepSeekClient(settings=self.settings, use_reasoner=True)
        if provider == "gemini":
            return GeminiClient(settings=self.settings)
        raise ValueError(f"LLM provider '{provider}' wordt nog niet ondersteund")

    async def _get_client_for_phase(self, phase: str) -> BaseLLMClient:
        """Get the configured LLM client for a specific phase (factual/critical)."""
        config_service = get_llm_config_service()
        provider = await config_service.get_value(f"provider_{phase}", default="mistral")
        return self._build_client(provider)

    async def _call_with_fallback(
        self,
        client: BaseLLMClient,
        prompt: str,
        schema_class: type,
        *,
        phase: str,
        correlation_id: str | None = None,
    ) -> LLMGenericResult:
        """Call LLM with automatic Mistral fallback on rate limit or quota errors.

        If the primary provider fails due to rate limits, quota exhaustion, or
        timeouts after all retries, automatically falls back to Mistral.
        """
        with llm_step(phase):
            try:
                return await client.generate_json(
                    prompt, schema_class, correlation_id=correlation_id
                )
            except (LLMRateLimitError, LLMQuotaExhaustedError, LLMTimeoutError) as exc:
                # Don't fallback if already using Mistral
                if client.provider == "mistral":
                    raise

                logger.warning(
                    "llm_fallback_triggered",
                    phase=phase,
                    original_provider=client.provider,
                    fallback_provider="mistral",
                    error_type=type(exc).__name__,
                    error=str(exc),
                    correlation_id=correlation_id,
                )

                # Create Mistral client as fallback
                fallback_client = MistralClient(settings=self.settings)
                return await fallback_client.generate_json(
                    prompt, schema_class, correlation_id=correlation_id
                )

    async def _simple_division(
        self,
        clusters: list[InsightCluster],
        client: BaseLLMClient,
        *,
        event_id: int,
        correlation_id: str | None = None,
    ) -> list[InsightCluster]:
        """At most `angle_groups_max` angle groups: the model merges the ones that look most alike.

        One small call, only for a news item with more groups than that (6 of 1,365 analyses in
        30 days, 5 of the 16 with six or more outlets). The answer is checked (every angle once,
        few enough groups); an answer that fails, or a call that fails, leaves the groups as they
        were. The analysis never fails on its division (Story 14.41).
        """

        limit = self.settings.angle_groups_max
        if limit <= 0 or len(clusters) <= limit:
            return clusters
        try:
            result = await self._call_with_fallback(
                client,
                simple_division_prompt(clusters, limit=limit),
                AngleDivision,
                phase="angles",
                correlation_id=correlation_id,
            )
            merged = apply_division(clusters, result.payload, limit=limit)
        except Exception as exc:  # noqa: BLE001 - the division is extra, the analysis goes on
            logger.warning(
                "angle_division_failed",
                event_id=event_id,
                groups=len(clusters),
                error=str(exc),
                error_type=type(exc).__name__,
                correlation_id=correlation_id,
            )
            return clusters
        if merged is None:
            logger.warning(
                "angle_division_invalid",
                event_id=event_id,
                groups=len(clusters),
                answer=[group.members for group in result.payload.groups],
                correlation_id=correlation_id,
            )
            return clusters
        logger.info(
            "angle_division_applied",
            event_id=event_id,
            groups_before=len(clusters),
            groups_after=len(merged),
            correlation_id=correlation_id,
        )
        return merged

    async def _extract_keywords_and_enrich(
        self,
        event_id: int,
        *,
        correlation_id: str | None = None,
        queries_out: dict[str, dict[str, str]] | None = None,
    ) -> int:
        """Extract keywords via small LLM call and fetch international articles.

        This is Phase 0 of the efficient insight generation flow:
        1. Build lightweight keyword extraction prompt (no full articles)
        2. Call LLM to get search keywords + involved countries
        3. Store countries on event
        4. Call international enrichment service synchronously
        5. Return number of articles added

        ``queries_out`` gets the step's queries (``search_queries``: ISO code → query in that
        country's language, ``world_queries``: en/de/fr → query) once the step answered, so the
        analysis keeps them in its prompt_metadata (Story 14.54 D); it stays empty when the step
        failed.

        Returns:
            Number of international articles added (0 if none or error)
        """
        log = logger.bind(event_id=event_id, correlation_id=correlation_id)

        try:
            # Build lightweight keyword extraction prompt
            keyword_prompt_result = await self.prompt_builder.build_keyword_extraction_prompt(event_id)

            log.info(
                "keyword_extraction_start",
                prompt_length=keyword_prompt_result.prompt_length,
            )

            # Use a fast/cheap provider for keyword extraction (Mistral is good for this)
            keyword_client = await self._get_client_for_phase("factual")  # Reuse factual provider

            keyword_result = await self._call_with_fallback(
                keyword_client,
                keyword_prompt_result.prompt,
                KeywordExtractionPayload,
                phase="keyword_extraction",
                correlation_id=correlation_id,
            )
            keyword_payload: KeywordExtractionPayload = keyword_result.payload
            # Story 14.54 D: one short query per country in its own language and script, and
            # the world press's queries (en, de, fr)
            country_queries = {
                c.iso_code.upper(): c.search_query
                for c in keyword_payload.involved_countries
                if c.search_query
            }
            world_queries = dict(keyword_payload.world_queries)
            if queries_out is not None:
                queries_out["search_queries"] = country_queries
                queries_out["world_queries"] = world_queries

            log.info(
                "keyword_extraction_complete",
                keywords=keyword_payload.search_keywords,
                countries=[c.iso_code for c in keyword_payload.involved_countries],
                country_queries=country_queries,
                world_queries=world_queries,
            )

            # If no countries detected, skip enrichment
            if not keyword_payload.involved_countries:
                log.info("no_countries_detected_skipping_enrichment")
                return 0

            # Store countries on event for enrichment service
            async with self.session_factory() as session:
                event = await session.get(Event, event_id)
                if event:
                    event.detected_countries = [
                        c.iso_code for c in keyword_payload.involved_countries
                    ]
                    await session.commit()
                    log.info(
                        "countries_stored_on_event",
                        countries=event.detected_countries,
                    )

            # Import here to avoid circular imports
            from backend.app.services.international_enrichment import (
                get_international_enrichment_service,
            )

            enrichment_service = get_international_enrichment_service()

            # Pass extracted keywords directly to enrichment service
            result = await enrichment_service.enrich_event(
                event_id,
                search_keywords=keyword_payload.search_keywords,
                country_queries=country_queries,
                world_queries=world_queries,
                correlation_id=correlation_id,
            )

            log.info(
                "international_enrichment_complete",
                articles_added=result.articles_added,
                world_press_added=result.world_press_added,
                countries_fetched=result.countries_fetched,
            )

            return result.articles_added

        except Exception as exc:
            log.warning(
                "keyword_extraction_or_enrichment_failed",
                error=str(exc),
                error_type=type(exc).__name__,
            )
            # Don't fail the whole insight generation if enrichment fails
            return 0

    async def _keep_search_queries(
        self,
        event_id: int,
        prompt_metadata: dict[str, Any],
        keyword_queries: dict[str, dict[str, str]],
        *,
        correlation_id: str | None = None,
    ) -> None:
        """Put the keyword step's queries in ``prompt_metadata`` (``search_queries``,
        ``world_queries``); without a keyword step (skipped or failed) the ones of the newest
        analysis, so a re-analysis does not lose them. Never fails the analysis."""

        try:
            if keyword_queries:
                country_queries = keyword_queries.get("search_queries") or {}
                world_queries = keyword_queries.get("world_queries") or {}
            else:
                # Import here to avoid circular imports
                from backend.app.services.international_enrichment import newest_search_queries

                async with self.session_factory() as session:
                    country_queries, world_queries = await newest_search_queries(
                        session, event_id
                    )
        except Exception as exc:  # noqa: BLE001 - the queries are extra, the analysis goes on
            logger.warning(
                "search_queries_not_kept",
                event_id=event_id,
                error=str(exc),
                error_type=type(exc).__name__,
                correlation_id=correlation_id,
            )
            return
        if country_queries:
            prompt_metadata["search_queries"] = dict(country_queries)
        if world_queries:
            prompt_metadata["world_queries"] = dict(world_queries)

    async def origin_for(
        self,
        package: PromptGenerationResult,
        payload: FactualPayload,
        prompt_metadata: dict[str, Any],
        *,
        event_id: int,
    ) -> dict[str, Any] | None:
        """Oorsprong (Story 14.59): the model's origin, kept only when its sentence stands in the
        article it names (``llm/origin.py``); the reason it was left out goes to the metadata.
        Never fails the analysis."""

        try:
            async with self.session_factory() as session:
                rows = (
                    await session.execute(
                        select(Article.url, Article.content).where(
                            Article.id.in_(package.selected_article_ids)
                        )
                    )
                ).all()
            texts = [OriginArticle(url=row.url or "", text=row.content or "") for row in rows]
            origin, reason = check_origin(payload.oorsprong, texts)
        except Exception as exc:  # noqa: BLE001 - the origin is extra, the analysis goes on
            logger.warning("origin_check_failed", event_id=event_id, error=str(exc))
            return None
        if reason:
            prompt_metadata["origin_rejected"] = reason
        logger.info("origin_checked", event_id=event_id, kept=origin is not None, reason=reason)
        return origin

    async def standards_for(
        self,
        package: PromptGenerationResult,
        payload: CriticalPayload,
        *,
        event_id: int,
        correlation_id: str | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """Journalistieke maatstaven (Story 14.44): the model's findings per article, kept only where
        the article's text carries them (``services/standards.py``). Never fails the analysis."""

        try:
            async with self.session_factory() as session:
                rows = (
                    await session.execute(
                        select(
                            Article.id,
                            Article.url,
                            Article.source_name,
                            Article.content,
                            Article.is_international,
                        ).where(Article.id.in_(package.selected_article_ids))
                    )
                ).all()
            clipped = set(package.clipped_article_ids)
            reduced = set(package.reduced_article_ids)
            articles = [
                ArticleText(
                    article_id=row.id,
                    url=row.url or "",
                    source_name=row.source_name or "",
                    body=row.content or "",
                    is_international=bool(row.is_international),
                    clipped=row.id in clipped,
                    reduced=row.id in reduced,
                )
                for row in rows
            ]
            kept, counts = check_standards(payload.maatstaven, articles)
        except Exception as exc:  # noqa: BLE001 - the standards are extra, the analysis goes on
            logger.warning(
                "standards_check_failed",
                event_id=event_id,
                error=str(exc),
                error_type=type(exc).__name__,
                correlation_id=correlation_id,
            )
            return [], {}
        logger.info(
            "standards_checked",
            event_id=event_id,
            articles=len(kept),
            correlation_id=correlation_id,
            **counts,
        )
        return kept, counts

    async def remember_claims(
        self,
        event_id: int,
        claims: list[dict[str, Any]],
        new_read: list[int],
        *,
        correlation_id: str | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """Geheugen van de analyse (Story 14.58): with the switch on, the claims of the analysis
        about to be overwritten that the new one lacks and that still hold stay
        (``services/findings_memory.py``, no AI). Never fails the analysis."""

        if not await findings_memory.findings_memory_on():
            return claims, {}
        try:
            async with self.session_factory() as session:
                earlier = await InsightRepository(session).get_latest_insight(event_id)
                if earlier is None:
                    return claims, {}
                rows = (
                    await session.execute(
                        select(Article.id, Article.url, Article.content)
                        .join(EventArticle, EventArticle.article_id == Article.id)
                        .where(EventArticle.event_id == event_id)
                    )
                ).all()
            memory = findings_memory.remember(
                earlier.unsubstantiated_claims or [],
                claims,
                earlier_read=(earlier.prompt_metadata or {}).get("selected_article_ids") or [],
                new_read=new_read,
                articles=[
                    findings_memory.ArticleText(
                        article_id=row.id, url=row.url or "", text=row.content or ""
                    )
                    for row in rows
                ],
            )
        except Exception as exc:  # noqa: BLE001 - the memory is extra, the analysis goes on
            logger.warning(
                "findings_memory_failed",
                event_id=event_id,
                error=str(exc),
                error_type=type(exc).__name__,
                correlation_id=correlation_id,
            )
            return claims, {}
        logger.info(
            "findings_memory_applied",
            event_id=event_id,
            correlation_id=correlation_id,
            **memory.counts,
        )
        return memory.claims, memory.counts

    async def generate_for_event(
        self,
        event_id: int,
        *,
        correlation_id: str | None = None,
        skip_international_enrichment: bool = False,
    ) -> InsightGenerationOutcome:
        """Generate and persist insights for a specific event using 3-phase LLM calls.

        New efficient flow (Epic 9 optimization):
        1. Keyword extraction (small LLM call) - get search keywords + countries
        2. International enrichment (synchronous) - fetch articles from Google News
        3. Factual + Critical analysis (with all sources including international)

        Args:
            event_id: The event to generate insights for
            correlation_id: Optional correlation ID for logging
            skip_international_enrichment: Skip enrichment (used by scheduled jobs to avoid loops)
        """
        # Phase 0: Keyword extraction (lightweight LLM call for international search)
        international_added = 0
        keyword_queries: dict[str, dict[str, str]] = {}
        if not skip_international_enrichment:
            international_added = await self._extract_keywords_and_enrich(
                event_id, correlation_id=correlation_id, queries_out=keyword_queries
            )

        # Get clients for each phase (may be different providers)
        factual_client = await self._get_client_for_phase("factual")
        critical_client = await self._get_client_for_phase("critical")

        # Phase 1: Factual analysis (now includes international articles if any were added)
        factual_package = await self.prompt_builder.build_factual_prompt_package(event_id, max_articles=None)
        prompt_metadata = self._build_prompt_metadata(factual_package)
        prompt_metadata["phase"] = "three_phase" if international_added > 0 else "two_phase"
        prompt_metadata["international_articles_added"] = international_added

        logger.info(
            "insight_generation_phase1_start",
            event_id=event_id,
            provider=factual_client.provider,
            international_articles=international_added,
            correlation_id=correlation_id,
        )
        factual_result = await self._call_with_fallback(
            factual_client,
            factual_package.prompt,
            FactualPayload if factual_package.origin_asked else FactualPayloadNoOrigin,
            phase="factual",
            correlation_id=correlation_id,
        )
        factual_payload: FactualPayload = factual_result.payload
        # Story 14.59: the origin only when the sentence stands in that article
        origin = None
        if factual_package.origin_asked:
            origin = await self.origin_for(
                factual_package, factual_payload, prompt_metadata, event_id=event_id
            )
        factual_payload.clusters = await self._simple_division(
            factual_payload.clusters,
            factual_client,
            event_id=event_id,
            correlation_id=correlation_id,
        )

        logger.info(
            "insight_generation_phase1_complete",
            event_id=event_id,
            provider=factual_client.provider,
            summary_length=len(factual_payload.summary),
            correlation_id=correlation_id,
        )

        # Phase 2: Critical analysis (receives summary from phase 1)
        critical_package = await self.prompt_builder.build_critical_prompt_package(
            event_id,
            factual_summary=factual_payload.summary,
            max_articles=None,
        )

        logger.info(
            "insight_generation_phase2_start",
            event_id=event_id,
            provider=critical_client.provider,
            correlation_id=correlation_id,
        )
        standards_on = self.settings.standards_enabled
        critical_result = await self._call_with_fallback(
            critical_client,
            critical_package.prompt,
            CriticalPayload if standards_on else CriticalPayloadNoStandards,
            phase="critical",
            correlation_id=correlation_id,
        )
        critical_payload: CriticalPayload = critical_result.payload
        if not standards_on and critical_payload.maatstaven:
            critical_payload = critical_payload.model_copy(update={"maatstaven": []})

        logger.info(
            "insight_generation_phase2_complete",
            event_id=event_id,
            provider=critical_client.provider,
            authority_count=len(critical_payload.authority_analysis),
            correlation_id=correlation_id,
        )

        # Story 14.44: keep the findings of the journalistic standards that the texts carry
        maatstaven: list[dict[str, Any]] | None = None
        standards_counts: dict[str, int] = {}
        if standards_on:
            maatstaven, standards_counts = await self.standards_for(
                critical_package, critical_payload, event_id=event_id, correlation_id=correlation_id
            )

        # Merge both payloads
        merged_payload = InsightsPayload.from_phases(factual_payload, critical_payload)
        payload_dict = merged_payload.model_dump(mode="json")

        # Update metadata with both phases (include provider info)
        prompt_metadata["factual_provider"] = factual_client.provider
        prompt_metadata["factual_model"] = factual_result.model
        prompt_metadata["critical_provider"] = critical_client.provider
        prompt_metadata["critical_model"] = critical_result.model
        prompt_metadata["model"] = critical_result.model  # backwards compat
        prompt_metadata["factual_prompt_length"] = factual_package.prompt_length
        prompt_metadata["critical_prompt_length"] = critical_package.prompt_length
        if standards_counts:
            prompt_metadata["maatstaven"] = standards_counts
        total_usage: dict[str, Any] = {}
        if factual_result.usage:
            for k, v in factual_result.usage.items():
                total_usage[f"factual_{k}"] = v
        if critical_result.usage:
            for k, v in critical_result.usage.items():
                total_usage[f"critical_{k}"] = v
        if total_usage:
            prompt_metadata["usage"] = total_usage

        # Create a synthetic LLMResult for backward compatibility
        llm_result = LLMResult(
            provider=critical_result.provider,
            model=critical_result.model,
            payload=merged_payload,
            raw_content=f"FACTUAL:\n{factual_result.raw_content}\n\nCRITICAL:\n{critical_result.raw_content}",
            usage=total_usage if total_usage else None,
        )

        # Store search_keywords in prompt_metadata BEFORE upsert (Epic 9)
        if merged_payload.search_keywords:
            prompt_metadata["search_keywords"] = merged_payload.search_keywords
            logger.info(
                "search_keywords_generated",
                event_id=event_id,
                keywords=merged_payload.search_keywords,
                correlation_id=correlation_id,
            )

        # Search terms for background documents in Bron (Story 14.29): the job reads them here
        if merged_payload.zoektermen:
            prompt_metadata["zoektermen"] = merged_payload.zoektermen

        # The queries per country and for the world press (Story 14.54 D): the 2-hourly
        # enrichment job reads them here
        await self._keep_search_queries(
            event_id, prompt_metadata, keyword_queries, correlation_id=correlation_id
        )

        # Geheugen van de analyse (Story 14.58, switch findings_memory): the earlier analysis's
        # claims that this one lacks and that still hold stay, without AI
        claims, memory_counts = await self.remember_claims(
            event_id,
            payload_dict.get("unsubstantiated_claims", []),
            critical_package.selected_article_ids,
            correlation_id=correlation_id,
        )
        if memory_counts:
            prompt_metadata["findings_memory"] = memory_counts

        async with self.session_factory() as session:
            repo = InsightRepository(session)
            persistence = await repo.upsert_insight(
                event_id=event_id,
                provider=llm_result.provider,
                model=llm_result.model,
                prompt_metadata=prompt_metadata,
                summary=payload_dict.get("summary"),
                timeline=payload_dict.get("timeline", []),
                clusters=payload_dict.get("clusters", []),
                contradictions=payload_dict.get("contradictions", []),
                involved_countries=payload_dict.get("involved_countries", []),
                fallacies=payload_dict.get("fallacies", []),
                frames=payload_dict.get("frames", []),
                coverage_gaps=payload_dict.get("coverage_gaps", []),
                # Kritische analyse velden
                unsubstantiated_claims=claims,
                authority_analysis=payload_dict.get("authority_analysis", []),
                media_analysis=payload_dict.get("media_analysis", []),
                statistical_issues=payload_dict.get("statistical_issues", []),
                timing_analysis=payload_dict.get("timing_analysis"),
                scientific_plurality=payload_dict.get("scientific_plurality"),
                maatstaven=maatstaven,
                origin=origin,
                raw_response=llm_result.raw_content,
            )

            # Verify the saved insight matches the event_id
            if persistence.insight.event_id != event_id:
                await session.rollback()
                raise RuntimeError(
                    f"Data integrity error: insight was saved for event {persistence.insight.event_id} "
                    f"but should be for event {event_id}"
                )

            # Update event fields from LLM insights
            event = await session.get(Event, event_id)
            if event:
                # Update title with LLM-generated title (first line of summary)
                llm_title = _extract_title_from_summary(merged_payload.summary)
                if llm_title:
                    old_title = event.title
                    event.title = llm_title
                    logger.info(
                        "event_title_updated",
                        event_id=event_id,
                        old_title=old_title,
                        new_title=llm_title,
                        correlation_id=correlation_id,
                    )

                # Store detected countries for international enrichment (Epic 9)
                if merged_payload.involved_countries:
                    event.detected_countries = [
                        c.iso_code for c in merged_payload.involved_countries
                    ]
                    logger.info(
                        "event_countries_detected",
                        event_id=event_id,
                        countries=event.detected_countries,
                        correlation_id=correlation_id,
                    )

            await session.commit()

        # Story 14.50: the angle each post on X or Bluesky shares (never fails the analysis)
        await self.place_posts(event_id, client=factual_client, correlation_id=correlation_id)

        # Story 11.8: precompute entities + related events (never fails insight generation)
        await self._refresh_exploration(event_id, merged_payload.summary, correlation_id)

        logger.info(
            "insight_generation_completed",
            event_id=event_id,
            provider=llm_result.provider,
            model=llm_result.model,
            created=persistence.created,
            phases=2,
            correlation_id=correlation_id,
        )
        return InsightGenerationOutcome(
            insight=persistence.insight,
            created=persistence.created,
            payload=merged_payload,
            llm_result=llm_result,
        )

    async def place_posts(
        self,
        event_id: int,
        *,
        client: BaseLLMClient | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        """Put every post on X or Bluesky of the news item in the angle whose view it shares.

        Story 14.50: one small call with the angles of the newest analysis; the answer per post
        goes with the post (``event_documents.details.post.angle``: the angle's label, or a name
        of its own view with ``own``). A post whose answer fails the check loses its angle; a
        call that fails changes nothing. Never fails the analysis.
        """

        async with self.session_factory() as session:
            documents = (
                (
                    await session.execute(
                        select(EventDocument)
                        .where(
                            EventDocument.event_id == event_id,
                            EventDocument.source.in_(POST_SOURCES),
                        )
                        .order_by(EventDocument.published_at, EventDocument.id)
                    )
                )
                .scalars()
                .all()
            )
            stored = (
                await session.execute(
                    select(LLMInsight.clusters)
                    .where(LLMInsight.event_id == event_id)
                    .order_by(LLMInsight.generated_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        posts: list[tuple[EventDocument, PostForAngle]] = []
        for document in documents:
            body = (document.details or {}).get("post") or {}
            text = str(body.get("text") or "").strip()
            if not text:
                continue
            quoted = body.get("quoted") if isinstance(body.get("quoted"), dict) else {}
            posts.append(
                (
                    document,
                    PostForAngle(
                        name=str(body.get("name") or document.location or "").strip(),
                        platform=PLATFORM_NAMES.get(document.source, document.source),
                        text=text,
                        quoted_name=quoted.get("name"),
                        quoted_text=quoted.get("text"),
                    ),
                )
            )
        clusters: list[InsightCluster] = []
        for item in stored or []:
            try:
                clusters.append(InsightCluster.model_validate(item))
            except Exception:  # noqa: BLE001 - an old cluster that no longer validates
                continue
        if not posts or not clusters:
            return {"event_id": event_id, "posts": len(posts), "placed": 0, "skipped": True}
        try:
            result = await self._call_with_fallback(
                client or await self._get_client_for_phase("factual"),
                post_angles_prompt(clusters, [post for _, post in posts]),
                PostAngles,
                phase="post_angles",
                correlation_id=correlation_id,
            )
        except Exception as exc:  # noqa: BLE001 - the placing is extra, the analysis goes on
            logger.warning(
                "post_angles_failed",
                event_id=event_id,
                posts=len(posts),
                error=str(exc)[:300],
                error_type=type(exc).__name__,
                correlation_id=correlation_id,
            )
            return {"event_id": event_id, "posts": len(posts), "placed": 0, "error": str(exc)}
        angles = apply_post_angles(clusters, len(posts), result.payload)
        async with self.session_factory() as session:
            for (document, _), angle in zip(posts, angles, strict=True):
                row = await session.get(EventDocument, document.id)
                if row is None:
                    continue
                details = dict(row.details or {})
                body = dict(details.get("post") or {})
                if angle is None:
                    body.pop("angle", None)
                else:
                    body["angle"] = angle
                details["post"] = body
                row.details = details
            await session.commit()
        placed = [
            {"writer": post.name, "angle": angle} for (_, post), angle in zip(posts, angles)
        ]
        logger.info(
            "post_angles_placed",
            event_id=event_id,
            placed=placed,
            correlation_id=correlation_id,
        )
        return {
            "event_id": event_id,
            "posts": len(posts),
            "placed": sum(angle is not None for angle in angles),
            "angles": placed,
        }

    async def _refresh_exploration(
        self,
        event_id: int,
        summary: str | None,
        correlation_id: str | None,
    ) -> None:
        """Refresh exploration data (Story 11.8). Errors are logged, never raised."""

        if not getattr(self.settings, "exploration_enabled", True):
            return
        try:
            hook = self._exploration_hook
            if hook is None:
                # Lazy import avoids an import cycle (exploration -> llm -> services)
                from backend.app.services.exploration_service import get_exploration_service

                hook = get_exploration_service().refresh_for_event
            await asyncio.wait_for(
                hook(event_id, summary=summary, correlation_id=correlation_id),
                timeout=EXPLORATION_HOOK_TIMEOUT_SECONDS,
            )
        except Exception as exc:  # must never break insight generation
            logger.warning(
                "exploration_refresh_failed",
                event_id=event_id,
                error=str(exc) or type(exc).__name__,
                error_type=type(exc).__name__,
                correlation_id=correlation_id,
            )

    async def _events_missing_dutch_outlets(self, *, limit: int) -> list[int]:
        """Active events whose newest analysis leaves out a Dutch outlet it has room for.

        A Dutch article that joins while the analysis runs, or less than INSIGHT_REFRESH_TTL
        after it, starts no new one (EventService waits that long). Without a later article
        its outlet kept no sentence or stance on the event page, and the summary could still
        call the other outlet the only source (event 7955, 2026-10-06).

        Checked: events with a Dutch article linked from INSIGHT_REFRESH_TTL before their
        newest analysis on, once that analysis is INSIGHT_REFRESH_TTL old. An outlet counts
        as missing only while the prompt has room for it (`_select_balanced_subset` puts the
        newest article of every Dutch outlet first), so the new analysis always ends it.
        """
        now = datetime.now(timezone.utc)
        # A talk show piece (Story 14.46) counts as an outlet only when the analysis may read it
        dutch = Article.is_international.is_(False)
        if not await reanalyse_on():
            dutch = dutch & not_talkshow_clause()
        # A press release that became a source (Story 14.56) counts the same way, with its switch
        if not await release_as_source_on():
            dutch = dutch & not_release_clause()
        async with self.session_factory() as session:
            latest = (
                select(LLMInsight.event_id, func.max(LLMInsight.generated_at).label("generated_at"))
                .group_by(LLMInsight.event_id)
                .subquery()
            )
            rows = (
                await session.execute(
                    select(
                        latest.c.event_id, latest.c.generated_at, func.max(EventArticle.linked_at)
                    )
                    .join(Event, Event.id == latest.c.event_id)
                    .join(EventArticle, EventArticle.event_id == latest.c.event_id)
                    .join(Article, Article.id == EventArticle.article_id)
                    .where(Event.archived_at.is_(None), dutch)
                    .group_by(latest.c.event_id, latest.c.generated_at)
                )
            ).all()
            dated = [
                (event_id, _as_utc(generated_at), _as_utc(linked_at))
                for event_id, generated_at, linked_at in rows
                if generated_at and linked_at
            ]
            candidates = [
                event_id
                for event_id, generated_at, linked_at in sorted(
                    dated, key=lambda row: row[2], reverse=True
                )
                if generated_at <= now - INSIGHT_REFRESH_TTL
                and linked_at > generated_at - INSIGHT_REFRESH_TTL
            ]
            if not candidates:
                return []

            read: dict[int, set[int]] = {}
            newest: dict[int, datetime] = {}
            for event_id, generated_at, metadata in await session.execute(
                select(
                    LLMInsight.event_id, LLMInsight.generated_at, LLMInsight.prompt_metadata
                ).where(LLMInsight.event_id.in_(candidates))
            ):
                stamp = (
                    _as_utc(generated_at)
                    if generated_at
                    else datetime.min.replace(tzinfo=timezone.utc)
                )
                if event_id in newest and stamp <= newest[event_id]:
                    continue
                newest[event_id] = stamp
                read[event_id] = set((metadata or {}).get("selected_article_ids") or [])

            outlets: dict[int, set[str]] = {}
            covered: dict[int, set[str]] = {}
            for event_id, article_id, source_name in await session.execute(
                select(EventArticle.event_id, Article.id, Article.source_name)
                .join(Article, Article.id == EventArticle.article_id)
                .where(EventArticle.event_id.in_(candidates), dutch)
            ):
                outlet = source_name or "onbekend"
                outlets.setdefault(event_id, set()).add(outlet)
                if article_id in read.get(event_id, set()):
                    covered.setdefault(event_id, set()).add(outlet)

        # With foreign papers as a source four places are kept for them (Story 14.57); counted
        # with two, an item of 13-14 Dutch outlets would ask for a new analysis every round
        reserve = FOREIGN_RESERVE_SOURCE if await foreign_as_source_on() else FOREIGN_RESERVE
        room = max(self.settings.llm_prompt_article_cap - reserve, 1)
        return [
            event_id
            for event_id in candidates
            if len(covered.get(event_id, set())) < min(len(outlets.get(event_id, set())), room)
        ][:limit]

    async def _events_with_unread_documents(self, *, limit: int) -> list[int]:
        """Active news items whose newest analysis did not read a government document of theirs
        that has a text now (Story 14.51), newest item first.

        Only with the switch ``documents_in_analysis``; only while the item's news is at most
        ``document_reanalyse_hours`` old; once per item (``document_reanalyses``); at most
        ``document_reanalyse_daily`` a day; and only when the analysis is INSIGHT_REFRESH_TTL old.
        The documents a new analysis finds with its own search terms are never read, so this never
        loops.
        """
        if limit <= 0 or not await documents_on():
            return []
        now = datetime.now(timezone.utc)
        since = now - timedelta(hours=self.settings.document_reanalyse_hours)
        async with self.session_factory() as session:
            done: dict[int, datetime] = {
                event_id: _as_utc(at)
                for event_id, at in await session.execute(
                    select(DocumentReanalysis.event_id, DocumentReanalysis.reanalysed_at)
                )
            }
            room = self.settings.document_reanalyse_daily - sum(
                1 for at in done.values() if at > now - timedelta(days=1)
            )
            if room <= 0:
                return []
            urls: dict[int, set[str]] = {}
            for event_id, url, first_seen_at in await session.execute(
                select(EventDocument.event_id, EventDocument.url, Event.first_seen_at)
                .join(DocumentText, DocumentText.url == EventDocument.url)
                .join(Event, Event.id == EventDocument.event_id)
                .where(
                    Event.archived_at.is_(None),
                    phase_one_clause(),
                    DocumentText.status == STATUS_OK,
                )
            ):
                if event_id in done or not first_seen_at or _as_utc(first_seen_at) < since:
                    continue
                urls.setdefault(event_id, set()).add(url)
            if not urls:
                return []
            newest: dict[int, tuple[datetime, set[str]]] = {}
            for event_id, generated_at, metadata in await session.execute(
                select(
                    LLMInsight.event_id, LLMInsight.generated_at, LLMInsight.prompt_metadata
                ).where(LLMInsight.event_id.in_(list(urls)))
            ):
                if not generated_at:
                    continue
                stamp = _as_utc(generated_at)
                if event_id in newest and stamp <= newest[event_id][0]:
                    continue
                read = (metadata or {}).get("document_urls") or []
                newest[event_id] = (stamp, {u for u in read if isinstance(u, str)})
        candidates = [
            event_id
            for event_id in sorted(urls, reverse=True)
            if event_id in newest
            and newest[event_id][0] <= now - INSIGHT_REFRESH_TTL
            and urls[event_id] - newest[event_id][1]
        ]
        return candidates[: min(limit, room)]

    async def _events_with_unread_foreign(self, *, limit: int) -> list[int]:
        """Active news items whose newest analysis did not read a foreign paper that has its own
        text now (Story 14.57), the items with the most Dutch outlets first.

        Only with the switch ``foreign_as_source``; only while the item's news is at most
        ``foreign_reanalyse_hours`` old; once per item (``foreign_reanalyses``); at most
        ``foreign_reanalyse_daily`` (Beheer) a day; and only when the analysis is
        INSIGHT_REFRESH_TTL old. A foreign outlet counts as unread only while the prompt has a
        place for it (four, ``FOREIGN_RESERVE_SOURCE``), so the new analysis always ends it. An
        analysis from before the switch read no foreign text (``foreign_text_ids``), so recent
        news with foreign papers gets its one extra analysis when the switch goes on.
        """
        if limit <= 0 or not await foreign_as_source_on():
            return []
        from backend.app.core import settings_registry

        daily = int(await settings_registry.read("foreign_reanalyse_daily"))
        now = datetime.now(timezone.utc)
        since = now - timedelta(hours=self.settings.foreign_reanalyse_hours)
        min_words = self.settings.foreign_min_words
        async with self.session_factory() as session:
            done: dict[int, datetime] = {
                event_id: _as_utc(at)
                for event_id, at in await session.execute(
                    select(ForeignReanalysis.event_id, ForeignReanalysis.reanalysed_at)
                )
            }
            room = daily - sum(1 for at in done.values() if at > now - timedelta(days=1))
            if room <= 0:
                return []
            # Foreign outlets with a readable text per item, and their article ids
            foreign: dict[int, dict[str, set[int]]] = {}
            for event_id, article_id, source_name, content, first_seen_at in await session.execute(
                select(
                    EventArticle.event_id,
                    Article.id,
                    Article.source_name,
                    Article.content,
                    Event.first_seen_at,
                )
                .join(Article, Article.id == EventArticle.article_id)
                .join(Event, Event.id == EventArticle.event_id)
                .where(
                    Event.archived_at.is_(None),
                    Article.is_international.is_(True),
                    # a Google line is about 100 characters; 150 words are many more
                    func.length(Article.content) >= min_words * 3,
                )
            ):
                if event_id in done or not first_seen_at or _as_utc(first_seen_at) < since:
                    continue
                if not readable(content, min_words):
                    continue
                outlets = foreign.setdefault(event_id, {})
                outlets.setdefault(source_name or "onbekend", set()).add(article_id)
            if not foreign:
                return []
            newest: dict[int, tuple[datetime, set[int]]] = {}
            for event_id, generated_at, metadata in await session.execute(
                select(
                    LLMInsight.event_id, LLMInsight.generated_at, LLMInsight.prompt_metadata
                ).where(LLMInsight.event_id.in_(list(foreign)))
            ):
                if not generated_at:
                    continue
                stamp = _as_utc(generated_at)
                if event_id in newest and stamp <= newest[event_id][0]:
                    continue
                read = (metadata or {}).get("foreign_text_ids") or []
                newest[event_id] = (stamp, {int(i) for i in read if isinstance(i, int)})
            dutch_outlets: dict[int, int] = dict(
                (
                    await session.execute(
                        select(
                            EventArticle.event_id, func.count(func.distinct(Article.source_name))
                        )
                        .join(Article, Article.id == EventArticle.article_id)
                        .where(
                            EventArticle.event_id.in_(list(foreign)),
                            Article.is_international.is_(False),
                        )
                        .group_by(EventArticle.event_id)
                    )
                ).all()
            )

        def unread(event_id: int) -> bool:
            outlets = foreign[event_id]
            read = newest[event_id][1]
            covered = sum(1 for ids in outlets.values() if ids & read)
            return covered < min(len(outlets), FOREIGN_RESERVE_SOURCE)

        candidates = sorted(
            (
                event_id
                for event_id in foreign
                if event_id in newest
                and newest[event_id][0] <= now - INSIGHT_REFRESH_TTL
                and unread(event_id)
            ),
            key=lambda event_id: (dutch_outlets.get(event_id, 0), event_id),
            reverse=True,
        )
        return candidates[: min(limit, room)]

    async def _mark_foreign_reanalysis(self, event_id: int) -> None:
        async with self.session_factory() as session:
            row = await session.get(ForeignReanalysis, event_id)
            if row is None:
                session.add(ForeignReanalysis(event_id=event_id))
            else:
                row.reanalysed_at = datetime.now(timezone.utc)
            await session.commit()

    async def _mark_document_reanalysis(self, event_id: int) -> None:
        async with self.session_factory() as session:
            row = await session.get(DocumentReanalysis, event_id)
            if row is None:
                session.add(DocumentReanalysis(event_id=event_id))
            else:
                row.reanalysed_at = datetime.now(timezone.utc)
            await session.commit()

    @staticmethod
    def _build_prompt_metadata(package: PromptGenerationResult) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            "selected_article_ids": package.selected_article_ids,
            "selected_count": package.selected_count,
            "total_articles": package.total_articles,
            "prompt_length": package.prompt_length,
        }
        # Story 14.51: the government documents it read (a later one starts one more analysis)
        document_urls = getattr(package, "document_urls", None)
        if document_urls:
            metadata["document_urls"] = list(document_urls)
        # Story 14.57: the foreign articles it read with their text (a later one starts one more)
        foreign_text_ids = getattr(package, "foreign_text_ids", None)
        if foreign_text_ids:
            metadata["foreign_text_ids"] = list(foreign_text_ids)
        return metadata

    async def backfill_missing_insights(
        self,
        *,
        limit: int = 10,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        """Generate insights for events that are missing them.

        This method is designed to be called periodically by a scheduler job
        to catch up on events that didn't get insights due to server restarts
        or other failures. Analyses that leave out a Dutch outlet of the event
        (`_events_missing_dutch_outlets`) go first: they are few and about recent news,
        while a run times out after about 7 and the events without one were 996 on
        2026-10-07. Those then go newest news first (`first_seen_at`, as the feed sorts):
        `last_updated_at` is moved by maintenance and catch-ups, so old news went first.

        Args:
            limit: Maximum number of events to process per run (rate limiting)
            correlation_id: Optional correlation ID for logging

        Returns:
            Statistics about the backfill run
        """
        log = logger.bind(correlation_id=correlation_id, component="backfill")

        outdated = await self._events_missing_dutch_outlets(limit=limit)
        # Story 14.51: then items with a government document their analysis did not read yet
        documents = [
            event_id
            for event_id in await self._events_with_unread_documents(limit=limit - len(outdated))
            if event_id not in outdated
        ]
        outdated = outdated + documents
        # Story 14.57: then items with a foreign paper whose text their analysis did not read
        foreign = [
            event_id
            for event_id in await self._events_with_unread_foreign(limit=limit - len(outdated))
            if event_id not in outdated
        ]
        outdated = outdated + foreign
        # An item that only has a talk show piece waits for a newspaper, unless the switch in
        # Beheer lets the analysis read talk shows (Story 14.46)
        readable = (
            true()
            if await reanalyse_on()
            else exists().where(
                EventArticle.event_id == Event.id,
                EventArticle.article_id == Article.id,
                not_talkshow_clause(),
            )
        )

        # Find active events without insights, newest news first
        async with self.session_factory() as session:
            # Subquery to find event_ids that have insights
            insight_subq = select(LLMInsight.event_id).distinct().subquery()

            # Select active events without insights
            stmt = (
                select(Event.id)
                .outerjoin(insight_subq, Event.id == insight_subq.c.event_id)
                .where(
                    Event.archived_at.is_(None),  # Only active events
                    insight_subq.c.event_id.is_(None),  # No insight exists
                    readable,
                )
                .order_by(Event.first_seen_at.desc())
                .limit(limit - len(outdated))
            )
            result = await session.execute(stmt)
            event_ids: list[int] = outdated + [row[0] for row in result.fetchall()]

        if not event_ids:
            log.info("backfill_no_events_needed")
            return {
                "events_found": 0,
                "events_outdated": 0,
                "events_processed": 0,
                "events_failed": 0,
            }

        log.info(
            "backfill_starting", events_to_process=len(event_ids), events_outdated=len(outdated)
        )

        processed = 0
        failed = 0
        failed_ids: list[int] = []

        for event_id in event_ids:
            try:
                await self.generate_for_event(event_id, correlation_id=correlation_id)
                processed += 1
                if event_id in documents:
                    await self._mark_document_reanalysis(event_id)
                if event_id in foreign:
                    await self._mark_foreign_reanalysis(event_id)
                log.info("backfill_event_completed", event_id=event_id)
            except Exception as exc:
                failed += 1
                failed_ids.append(event_id)
                log.warning(
                    "backfill_event_failed",
                    event_id=event_id,
                    error=str(exc),
                )

        log.info(
            "backfill_completed",
            events_found=len(event_ids),
            events_processed=processed,
            events_failed=failed,
        )

        return {
            "events_found": len(event_ids),
            "events_outdated": len(outdated),
            "events_documents": len(documents),
            "events_foreign": len(foreign),
            "events_processed": processed,
            "events_failed": failed,
            "failed_event_ids": failed_ids if failed_ids else None,
        }


def _as_utc(value: datetime) -> datetime:
    """SQLite gives naive datetimes; Postgres aware ones."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


__all__ = ["InsightGenerationOutcome", "InsightService"]
