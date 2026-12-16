"""Admin endpoints for manual job triggers and system status."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.app.core.logging import get_logger
from backend.app.core.scheduler import get_scheduler
from backend.app.services.article_digest import get_article_digest_service
from backend.app.services.background_documents import get_background_documents_service
from backend.app.services.document_texts import get_document_text_service
from backend.app.services.copy_detection import get_copy_detection_service
from backend.app.services.event_coverage import get_event_coverage_service
from backend.app.services.event_places import get_event_places_service
from backend.app.services.official_sources import get_official_sources_service
from backend.app.services.enrich_service import ArticleEnrichmentService
from backend.app.services.entity_research.service import get_entity_research_service
from backend.app.services.evidence_research import get_evidence_research_service
from backend.app.services.event_service import EventService, second_look_moment
from backend.app.services.insight_service import InsightGenerationOutcome, InsightService
from backend.app.services.international_enrichment import (
    get_international_enrichment_service,
)
from backend.app.services.bias_service import BiasAnalysisOutcome, get_bias_detection_service
from backend.app.services.bias_requests import get_bias_request_service
from backend.app.services.post_search_requests import get_post_search_request_service
from backend.app.services.source_suggestions import get_source_suggestion_service
from backend.app.services.exploration_service import (
    EventNotFoundError,
    get_exploration_service,
)
from backend.app.services.llm_config_service import get_llm_config_service
from backend.app.services.llm_usage import get_llm_usage_service
from backend.app.services.propaganda_model_sync import (
    UnsecuredTargetError,
    get_propaganda_sync_service,
)
from backend.app.services.social_posts import PostError, get_social_post_service
from backend.app.services.source_service import get_source_service
from backend.app.services.voice_search import get_voice_search_service

router = APIRouter(prefix="/admin", tags=["admin"])
logger = get_logger(__name__)


# Pydantic models for request/response
class SourceResponse(BaseModel):
    source_id: str
    display_name: str
    feed_url: str
    spectrum: str | int | float | None
    enabled: bool
    is_main_source: bool


class SourceUpdateRequest(BaseModel):
    enabled: bool | None = None
    is_main_source: bool | None = None


class SourcesListResponse(BaseModel):
    sources: list[SourceResponse]
    total: int


# LLM Config models
class LlmConfigResponse(BaseModel):
    id: int
    key: str
    value: str
    config_type: str
    description: str | None
    updated_at: datetime


class LlmConfigUpdateRequest(BaseModel):
    value: str
    description: str | None = None


class LlmConfigListResponse(BaseModel):
    configs: list[LlmConfigResponse]
    total: int


# Source management endpoints
@router.get("/sources", response_model=SourcesListResponse)
async def list_sources():
    """List all configured news sources with their settings."""
    service = get_source_service()
    sources = await service.get_all_sources()
    return SourcesListResponse(
        sources=[SourceResponse(**s.to_dict()) for s in sources],
        total=len(sources),
    )


@router.patch("/sources/{source_id}")
async def update_source(source_id: str, update: SourceUpdateRequest):
    """Update source settings (enabled, is_main_source)."""
    service = get_source_service()

    result = None
    if update.enabled is not None:
        result = await service.update_source_enabled(source_id, update.enabled)
    if update.is_main_source is not None:
        result = await service.update_source_is_main(source_id, update.is_main_source)

    if result is None:
        # Try to get the source to check if it exists
        sources = await service.get_all_sources()
        exists = any(s.source_id == source_id for s in sources)
        if not exists:
            raise HTTPException(status_code=404, detail=f"Source {source_id} not found")
        # If exists but no update was made
        for s in sources:
            if s.source_id == source_id:
                return SourceResponse(**s.to_dict())

    return SourceResponse(**result.to_dict())


@router.post("/sources/initialize")
async def initialize_sources():
    """Initialize sources from registered feed readers.

    Creates source entries for any reader that doesn't have one yet.
    """
    from backend.app.services.ingest_service import get_ingest_service

    ingest_service = get_ingest_service()
    source_service = get_source_service()

    stats = await source_service.initialize_sources_from_readers(ingest_service.readers)

    return {
        "message": "Sources initialized from readers",
        "stats": stats,
    }


@router.post("/sources/sync-spectrum")
async def sync_sources_spectrum():
    """Sync spectrum values from feed readers to existing sources.

    Updates spectrum for all sources based on their reader's metadata.
    """
    from backend.app.services.ingest_service import get_ingest_service

    ingest_service = get_ingest_service()
    source_service = get_source_service()

    stats = await source_service.sync_spectrum_from_readers(ingest_service.readers)

    return {
        "message": "Source spectrum values synced from readers",
        "stats": stats,
    }


@router.post("/trigger/poll-feeds")
async def trigger_poll_feeds():
    """Manually trigger RSS feed polling."""
    scheduler = get_scheduler()
    result = await scheduler.run_poll_feeds_now()
    return result


@router.post("/trigger/maintenance")
async def trigger_maintenance():
    """Manually trigger the event maintenance job."""
    scheduler = get_scheduler()
    result = await scheduler.run_event_maintenance_now()
    return result


@router.post("/trigger/enrich")
async def trigger_enrich():
    """Enrich every Dutch article not processed yet, also older news (foreign articles never)."""
    enrichment_service = ArticleEnrichmentService()
    result = await enrichment_service.enrich_pending(limit=None)
    return result


@router.post("/trigger/assign-events")
async def trigger_assign_events(limit: int = 200, max_age_hours: float | None = None):
    """Assign enriched Dutch articles that are in no event (oldest first; optionally recent only)."""
    event_service = EventService()
    result = await event_service.assign_orphaned_articles(limit=limit, max_age_hours=max_age_hours)
    return result


@router.post("/trigger/catch-up")
async def trigger_catch_up(limit: int = 25, max_age_hours: float = 24):
    """Enrich and assign Dutch articles that earlier cycles left behind (newest first), as every
    poll does for 25 of them, and ask again the type of those whose classification failed.
    Like the poll, only news published in the last `max_age_hours`."""
    scheduler = get_scheduler()
    return await scheduler.run_catch_up_now(limit=limit, max_age_hours=max_age_hours)


@router.post("/trigger/merge-split-events")
async def trigger_merge_split_events(
    hours: float = 72, limit: int = 100, dry_run: bool = True, older_than_hours: float = 0
):
    """Merge news items of one Dutch article (published in the last `hours`, but not in the last
    `older_than_hours`) into the item that has the same news, on the LLM's verdict; dry_run
    (default) only lists the moves."""
    scheduler = get_scheduler()
    return await scheduler.merge_split_events_now(
        hours=hours, limit=limit, dry_run=dry_run, older_than_hours=older_than_hours
    )


@router.post("/trigger/second-look")
async def trigger_second_look(
    limit: int = 20, dry_run: bool = True, since: str | None = None, until: str | None = None
):
    """Tweede blik (Story 14.54): judge again the active news items of a few Dutch newspaper
    articles, at most `limit`; their articles move to the item with the same news on the LLM's
    verdict. Without `since`/`until` the items of 2 to 30 hours old; with them (a date such as
    2026-11-15 or an ISO time, Amsterdam's when without a zone; `until` excluded) that window,
    judged as at the time the job would have. dry_run (default) only lists what would happen."""
    try:
        since_at = second_look_moment(since)
        until_at = second_look_moment(until)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail="since/until: a date (2026-11-15) or an ISO time"
        ) from exc
    return await get_scheduler().second_look_now(
        limit=limit, dry_run=dry_run, since=since_at, until=until_at
    )


@router.post("/trigger/move-articles")
async def trigger_move_articles(
    to_event: int, article_ids: str = "", from_event: int | None = None
):
    """Put articles in another news item: the repair for news that stands in two items, or for an
    article in the wrong one. `article_ids` is a comma-separated list; `from_event` moves all
    articles of that item. An item left without articles is archived (unless readers worked on
    it), and the item the articles go to is analysed again."""
    try:
        ids = [int(part) for part in article_ids.split(",") if part.strip()]
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail="article_ids: numbers separated by commas"
        ) from exc
    if not ids and from_event is None:
        raise HTTPException(status_code=400, detail="Give article_ids or from_event")
    try:
        return await get_scheduler().move_articles_now(
            article_ids=ids, to_event=to_event, from_event=from_event
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/trigger/classify-pending")
async def trigger_classify_pending(limit: int = 50, max_age_hours: float | None = 24):
    """Ask again the type of enriched Dutch articles whose classification failed (newest first;
    published in the last `max_age_hours`, leave it empty for all)."""
    scheduler = get_scheduler()
    return await scheduler.classify_pending_now(limit=limit, max_age_hours=max_age_hours)


@router.get("/scheduler/status")
async def scheduler_status():
    """Get current scheduler status and job information."""
    scheduler = get_scheduler()
    return scheduler.get_job_status()


class PauseRequest(BaseModel):
    paused: bool


@router.get("/pause")
async def pause_status() -> dict[str, Any]:
    """Pauze: whether the admin switched off everything that looks for something new."""
    return get_scheduler().pause_state()


@router.post("/pause")
async def set_pause(request: PauseRequest) -> dict[str, Any]:
    """Pause or resume the news, its analyses and the research (the website keeps working: the
    backend still publishes and does what a reader or the admin asks for with a button)."""
    return get_scheduler().set_paused(request.paused)


def _build_links(event_id: int) -> dict[str, str]:
    base_id = str(event_id)
    return {
        "self": f"/admin/trigger/generate-insights/{base_id}",
        "event": f"/api/v1/events/{base_id}",
        "insights": f"/api/v1/insights/{base_id}",
    }


def _build_data_envelope(result: InsightGenerationOutcome) -> dict[str, Any]:
    status = "created" if result.created else "updated"
    generated_at: datetime | None = getattr(result.insight, "generated_at", None)
    return {
        "type": "insight-job",
        "id": str(result.insight.id),
        "attributes": {
            "event_id": result.insight.event_id,
            "status": status,
            "generated_at": generated_at.isoformat() if generated_at else None,
        },
    }


def _build_meta(result: InsightGenerationOutcome) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "provider": result.llm_result.provider,
        "model": result.llm_result.model,
        "message": "Insights-run gestart" if result.created else "Bestaande insights geüpdatet",
    }
    if result.llm_result.usage:
        meta["usage"] = result.llm_result.usage
    return meta


def _json_api_error(
    status_code: int, *, code: str, message: str, details: Any | None = None
) -> JSONResponse:
    content: dict[str, Any] = {"error": {"code": code, "message": message}}
    if details is not None:
        content["error"]["details"] = details
    return JSONResponse(status_code=status_code, content=content)


@router.post("/trigger/generate-insights/{event_id}")
async def trigger_generate_insights(event_id: int):
    """Manually trigger LLM insight generation for a specific event."""
    service = InsightService()
    try:
        result = await service.generate_for_event(event_id)
        return {
            "data": _build_data_envelope(result),
            "meta": _build_meta(result),
            "links": _build_links(event_id),
        }
    except ValueError as e:
        return _json_api_error(
            status_code=404,
            code="EVENT_NOT_FOUND",
            message=str(e),
        )
    except Exception as e:
        # The reason only went to the caller; a batch of failed runs left no trace in the log
        logger.warning("insight_generation_failed", event_id=event_id, error=str(e)[:500])
        return _json_api_error(
            status_code=500,
            code="INSIGHT_GENERATION_FAILED",
            message="Insight generation failed",
            details={"reason": str(e)},
        )


@router.post("/trigger/backfill-insights")
async def trigger_backfill_insights(limit: int | None = None):
    """Manually trigger insight backfill for events missing insights.

    Args:
        limit: Optional maximum number of events to process (default: from config)
    """
    scheduler = get_scheduler()
    result = await scheduler.run_insight_backfill_now(limit=limit)
    return result


# LLM Config endpoints
def _config_to_response(config) -> LlmConfigResponse:
    """Convert LlmConfig model to response."""
    return LlmConfigResponse(
        id=config.id,
        key=config.key,
        value=config.value,
        config_type=config.config_type,
        description=config.description,
        updated_at=config.updated_at,
    )


@router.get("/llm-config", response_model=LlmConfigListResponse)
async def list_llm_configs(config_type: str | None = None):
    """List all LLM configuration entries.

    Args:
        config_type: Optional filter by type (prompt, parameter, scoring)
    """
    service = get_llm_config_service()

    if config_type:
        configs = await service.list_by_type(config_type)
    else:
        configs = await service.list_all()

    return LlmConfigListResponse(
        configs=[_config_to_response(c) for c in configs],
        total=len(configs),
    )


@router.get("/llm-config/{key}", response_model=LlmConfigResponse)
async def get_llm_config(key: str):
    """Get a specific LLM config entry by key."""
    from backend.app.db.session import get_sessionmaker
    from backend.app.repositories.llm_config_repo import LlmConfigRepository

    session_factory = get_sessionmaker()
    async with session_factory() as session:
        repo = LlmConfigRepository(session)
        config = await repo.get_by_key(key)

        if not config:
            raise HTTPException(status_code=404, detail=f"Config '{key}' not found")

        return _config_to_response(config)


@router.patch("/llm-config/{key}", response_model=LlmConfigResponse)
async def update_llm_config(key: str, update: LlmConfigUpdateRequest):
    """Update an LLM config entry value."""
    service = get_llm_config_service()
    config = await service.update_config(
        key=key,
        value=update.value,
        description=update.description,
    )

    if not config:
        raise HTTPException(status_code=404, detail=f"Config '{key}' not found")

    return _config_to_response(config)


@router.get("/llm-usage")
async def llm_usage() -> dict[str, Any]:
    """AI-gebruik: tokens per provider, model and step, and the Claude subscription's limits."""

    return await get_llm_usage_service().summary()


@router.post("/llm-config/seed")
async def seed_llm_config(overwrite: bool = False):
    """Seed default LLM configuration values.

    Args:
        overwrite: If True, overwrite existing values with defaults.
    """
    service = get_llm_config_service()
    stats = await service.seed_defaults(overwrite=overwrite)
    return {
        "message": "LLM config seeded",
        "stats": stats,
    }


@router.post("/llm-config/invalidate-cache")
async def invalidate_llm_config_cache():
    """Manually invalidate the LLM config cache."""
    service = get_llm_config_service()
    service.invalidate_cache()
    return {"message": "Config cache invalidated"}


# International Enrichment endpoints (Epic 9)
class InternationalEnrichmentResponse(BaseModel):
    """Response for international enrichment operations."""

    event_id: int
    countries_detected: list[str]
    countries_fetched: list[str]
    countries_excluded: list[str]
    articles_found: int
    articles_added: int
    articles_duplicate: int
    errors: list[str]


class BatchEnrichmentResponse(BaseModel):
    """Response for batch international enrichment."""

    success: bool
    events_processed: int
    total_articles_added: int
    results: list[InternationalEnrichmentResponse]
    errors: list[str]


@router.post(
    "/trigger/enrich-international/{event_id}",
    response_model=InternationalEnrichmentResponse,
)
async def trigger_international_enrichment(
    event_id: int,
    max_per_country: int = 5,
):
    """Trigger international enrichment for a specific event.

    Fetches international news articles from Google News based on the
    countries detected in the event's LLM insight.

    Args:
        event_id: ID of the event to enrich
        max_per_country: Maximum articles to fetch per country (1-20)
    """
    if max_per_country < 1 or max_per_country > 20:
        raise HTTPException(
            status_code=400,
            detail="max_per_country must be between 1 and 20",
        )

    service = get_international_enrichment_service()
    result = await service.enrich_event(
        event_id=event_id,
        max_articles_per_country=max_per_country,
    )

    return InternationalEnrichmentResponse(
        event_id=result.event_id,
        countries_detected=result.countries_detected,
        countries_fetched=result.countries_fetched,
        countries_excluded=result.countries_excluded,
        articles_found=result.articles_found,
        articles_added=result.articles_added,
        articles_duplicate=result.articles_duplicate,
        errors=result.errors,
    )


@router.post(
    "/trigger/enrich-international-batch",
    response_model=BatchEnrichmentResponse,
)
async def trigger_batch_international_enrichment(
    limit: int = 5,
    max_per_country: int = 5,
):
    """Enrich multiple events with international perspectives.

    Finds events that have detected countries but haven't been enriched yet,
    and fetches international articles for each.

    Args:
        limit: Maximum number of events to process (1-20)
        max_per_country: Maximum articles to fetch per country per event (1-20)
    """
    import asyncio

    from backend.app.db.session import get_sessionmaker
    from backend.app.repositories.event_repo import EventRepository

    if limit < 1 or limit > 20:
        raise HTTPException(
            status_code=400,
            detail="limit must be between 1 and 20",
        )
    if max_per_country < 1 or max_per_country > 20:
        raise HTTPException(
            status_code=400,
            detail="max_per_country must be between 1 and 20",
        )

    session_factory = get_sessionmaker()
    async with session_factory() as session:
        event_repo = EventRepository(session)
        events = await event_repo.get_events_without_international(limit=limit)

    if not events:
        return BatchEnrichmentResponse(
            success=True,
            events_processed=0,
            total_articles_added=0,
            results=[],
            errors=[],
        )

    enrichment_service = get_international_enrichment_service()
    results: list[InternationalEnrichmentResponse] = []
    errors: list[str] = []
    total_added = 0

    for event in events:
        try:
            result = await enrichment_service.enrich_event(
                event_id=event.id,
                max_articles_per_country=max_per_country,
            )
            results.append(
                InternationalEnrichmentResponse(
                    event_id=result.event_id,
                    countries_detected=result.countries_detected,
                    countries_fetched=result.countries_fetched,
                    countries_excluded=result.countries_excluded,
                    articles_found=result.articles_found,
                    articles_added=result.articles_added,
                    articles_duplicate=result.articles_duplicate,
                    errors=result.errors,
                )
            )
            total_added += result.articles_added
        except Exception as e:
            errors.append(f"Event {event.id}: {e}")

        # Rate limiting between events
        await asyncio.sleep(2)

    return BatchEnrichmentResponse(
        success=len(errors) == 0,
        events_processed=len(results),
        total_articles_added=total_added,
        results=results,
        errors=errors,
    )


# Bias Analysis endpoints (Epic 10)
class BiasAnalysisResponse(BaseModel):
    """Response for single article bias analysis."""

    article_id: int
    provider: str
    model: str
    total_sentences: int
    journalist_bias_count: int
    quote_bias_count: int
    journalist_bias_percentage: float
    overall_rating: float
    created: bool


class BatchBiasAnalysisResponse(BaseModel):
    """Response for batch bias analysis."""

    success: bool
    articles_found: int
    articles_analyzed: int
    articles_failed: int
    failed_article_ids: list[int] | None = None


@router.post(
    "/trigger/analyze-bias/{article_id}",
    response_model=BiasAnalysisResponse,
)
async def trigger_bias_analysis(article_id: int):
    """Trigger per-sentence bias analysis for a specific article.

    Analyzes the article content using LLM to detect 26 types of journalistic
    biases at sentence level. Results are persisted to the database.

    Args:
        article_id: ID of the article to analyze
    """
    service = get_bias_detection_service()

    try:
        outcome = await service.analyze_article(article_id)
        return BiasAnalysisResponse(
            article_id=article_id,
            provider=outcome.analysis.provider,
            model=outcome.analysis.model,
            total_sentences=outcome.analysis.total_sentences,
            journalist_bias_count=outcome.analysis.journalist_bias_count,
            quote_bias_count=outcome.analysis.quote_bias_count,
            journalist_bias_percentage=outcome.analysis.journalist_bias_percentage,
            overall_rating=outcome.analysis.overall_rating,
            created=outcome.created,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Bias analysis failed: {e}",
        )


@router.post(
    "/trigger/analyze-bias-batch",
    response_model=BatchBiasAnalysisResponse,
)
async def trigger_batch_bias_analysis(limit: int = 10):
    """Trigger batch bias analysis for articles without existing analysis.

    Finds articles that haven't been analyzed yet and runs bias detection
    on each. Articles must have content to be analyzed.

    Args:
        limit: Maximum number of articles to analyze (1-50, default 10)
    """
    if limit < 1 or limit > 50:
        raise HTTPException(
            status_code=400,
            detail="limit must be between 1 and 50",
        )

    service = get_bias_detection_service()
    result = await service.analyze_batch(limit=limit)

    return BatchBiasAnalysisResponse(
        success=result["articles_failed"] == 0,
        articles_found=result["articles_found"],
        articles_analyzed=result["articles_analyzed"],
        articles_failed=result["articles_failed"],
        failed_article_ids=result.get("failed_article_ids"),
    )


# Foreign article digest ("Wat schreef …?"): Dutch gist of what foreign articles report
class ArticleDigestResponse(BaseModel):
    """The stored digest of one article."""

    article_id: int
    digest: dict[str, Any]


class ArticleDigestBatchResponse(BaseModel):
    """Statistics of a digest batch; ``pending`` counts what is left for the same age window."""

    articles_found: int
    articles_digested: int
    from_text: int
    from_title: int
    articles_failed: int
    failed_article_ids: list[int] | None = None
    # Set when the batch stopped at a problem of the LLM provider (rate limit, quota, outage)
    stopped: str | None = None
    pending: int


@router.post("/trigger/article-digest/{article_id}", response_model=ArticleDigestResponse)
async def trigger_article_digest(article_id: int):
    """Fetch and digest one article now, also when it already has a digest."""

    try:
        outcome = await get_article_digest_service().digest_article(article_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Article digest failed: {exc}") from exc
    return ArticleDigestResponse(article_id=outcome.article_id, digest=outcome.digest)


@router.post("/trigger/article-digests", response_model=ArticleDigestBatchResponse)
async def trigger_article_digests(limit: int = 10, max_age_hours: int | None = None):
    """Digest foreign articles of news that is not archived, newest first.

    Args:
        limit: Maximum number of articles (1-50, default 10)
        max_age_hours: Only articles added in the last N hours. Leave it out to backfill all
            foreign articles of active news (the scheduled job only takes recent ones).
    """
    if limit < 1 or limit > 50:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 50")
    if max_age_hours is not None and max_age_hours < 1:
        raise HTTPException(status_code=400, detail="max_age_hours must be at least 1")
    stats = await get_article_digest_service().digest_batch(
        limit=limit, max_age_hours=max_age_hours
    )
    return ArticleDigestBatchResponse(**stats)


# Buitenlandse outlets via hun feed (Story 9.8): backend/app/data/foreign_feeds.yaml
@router.post("/trigger/foreign-feeds")
async def trigger_foreign_feeds(dry_run: bool = False, max_asks: int = 30):
    """Read the foreign outlets' feeds now and link what is the same news (the job does this
    every 15 minutes when FOREIGN_FEEDS_ENABLED is on).

    Args:
        dry_run: ask the LLM but write nothing; the answer lists every headline and its verdict
        max_asks: at most this many LLM verdicts (0-200, default 30)
    """
    if max_asks < 0 or max_asks > 200:
        raise HTTPException(status_code=400, detail="max_asks must be between 0 and 200")
    from backend.app.services.foreign_feeds import get_foreign_feed_service

    return await get_foreign_feed_service().run_cycle(dry_run=dry_run, max_asks=max_asks)


# Aan tafel (Story 14.46): talk shows on YouTube, backend/app/data/talkshows.yaml
@router.post("/trigger/talkshows")
async def trigger_talkshows(dry_run: bool = False, max_asks: int = 20, max_transcripts: int = 10):
    """Read the talk shows' new videos now: captions, topics (LLM) and per topic its news item (the
    job does this every 15 minutes when TALKSHOWS_ENABLED is on).

    Args:
        dry_run: ask the LLM but write nothing; returns per video its topics and verdicts.
        max_asks: at most this many LLM calls (topic splits and verdicts together).
        max_transcripts: at most this many captions (YouTube refuses an address that asks too many).
    """
    from backend.app.services.talkshows import get_talkshow_service

    return await get_talkshow_service().run_cycle(
        dry_run=dry_run, max_asks=max_asks, max_transcripts=max_transcripts
    )


# Op X en Bluesky (Story 14.50): a post as a small source of a news item
@router.post("/trigger/event-post/{event_id}")
async def trigger_event_post(
    event_id: int, url: str, kind: str | None = None, adds: str | None = None
):
    """Read a post on X or Bluesky from its address and put it with the news item (again: its
    row is replaced). The analysis reads it the next time it runs.

    Args:
        url: the address of the post (x.com/…/status/… or bsky.app/profile/…/post/…)
        kind: what it adds to the articles: invalshoek, stem, feit, weerspreking or officieel
        adds: one sentence on what it adds
    """
    try:
        return await get_social_post_service().add(event_id, url, kind=kind, adds=adds)
    except PostError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/trigger/event-post/{event_id}")
async def remove_event_post(event_id: int, url: str):
    """Take a post away from the news item."""
    try:
        return {"removed": await get_social_post_service().remove(event_id, url)}
    except PostError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/trigger/place-posts/{event_id}")
async def trigger_place_posts(event_id: int):
    """Put the posts of the news item in the angle whose view they share (one small LLM call
    with the angles of the newest analysis; every analysis does this itself)."""
    return await InsightService().place_posts(event_id)


@router.post("/trigger/find-posts/{event_id}")
async def trigger_find_posts(event_id: int, dry_run: bool = False, grok: bool = True):
    """Vind meer op X (Story 14.50): search posts on X and Bluesky about one news item, read
    and check them, and keep what adds something (minutes: Google is asked in a browser).

    Free by default (Google, Bluesky). Grok's paid search joins only with the switch "Betaald
    zoeken op X" on (llm_config ``x_search_paid``) and when the free search found little;
    ``grok=false`` leaves it out for this call. ``dry_run=true`` stores nothing.
    """
    from backend.app.services.x_sources import PostSearchError, get_post_finder

    try:
        return await get_post_finder().find(event_id, dry_run=dry_run, grok=grok)
    except PostSearchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/event-posts/{event_id}")
async def list_event_posts(event_id: int):
    """The posts on X and Bluesky of a news item."""
    return await get_social_post_service().list(event_id)


# Stemmen zoeken (Epic 14, Story 14.10): AI searches for missing voices, queued in the app
@router.post("/trigger/voice-search")
async def trigger_voice_search(limit: int = 2):
    """Run the queued AI searches for missing voices now (the job does this every few seconds).

    Args:
        limit: Maximum number of queued searches (1-10, default 2)
    """
    if limit < 1 or limit > 10:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 10")
    return await get_voice_search_service().run_pending(limit=limit)


# Gekleurde zinnen op verzoek (Story 10.7): bias analyses a paying user or the admin requested
@router.post("/trigger/bias-requests")
async def trigger_bias_requests(limit: int = 1):
    """Run the bias analyses requested in the app now (the job does this after every signal).

    Args:
        limit: Maximum number of queued requests (1-5, default 1)
    """
    if limit < 1 or limit > 5:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 5")
    return await get_bias_request_service().run_pending(limit=limit)


# Vind meer op X (Story 14.50): searches for posts a paying user or the admin requested
@router.post("/trigger/post-searches")
async def trigger_post_searches(limit: int = 1):
    """Run the searches for posts requested in the app now (the job does this after every signal).

    Args:
        limit: Maximum number of queued requests (1-3, default 1); a search takes minutes
    """
    if limit < 1 or limit > 3:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 3")
    return await get_post_search_request_service().run_pending(limit=limit)


# Bron voorstellen (Story 14.42): what is there on the sites readers asked for
@router.post("/trigger/source-suggestions")
async def trigger_source_suggestions(limit: int = 5):
    """Check the sites readers asked for that nobody checked yet (the job does this every few
    minutes): does the site answer, a feed, the words of its newest article. No AI.

    Args:
        limit: Maximum number of sites (1-20, default 5)
    """
    if limit < 1 or limit > 20:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 20")
    return await get_source_suggestion_service().run_pending(limit=limit)


# Zelfde tekst (Epic 14, Story 14.27): articles of a news item that are the same text
@router.post("/trigger/copy-detection")
async def trigger_copy_detection(
    hours: int | None = None,
    force: bool = False,
    include_archived: bool = False,
    dry_run: bool = False,
):
    """Compare the news items that got an article in the last ``hours`` and store which of their
    articles are the same text (the job does this every minute for the ones that changed).

    Args:
        hours: Window in hours (1-8760, default COPY_DETECTION_WINDOW_HOURS)
        force: Also the news items that did not change since the last comparison
        include_archived: Also archived news items (a backfill)
        dry_run: Only count the links that would change
    """
    if hours is not None and (hours < 1 or hours > 8760):
        raise HTTPException(status_code=400, detail="hours must be between 1 and 8760")
    return await get_copy_detection_service().refresh_recent(
        hours=hours, force=force, include_archived=include_archived, dry_run=dry_run
    )


@router.post("/trigger/copy-detection/{event_id}")
async def trigger_copy_detection_event(event_id: int):
    """Compare the articles of one news item now and return its groups."""

    service = get_copy_detection_service()
    stats = await service.refresh_events([event_id])
    if not stats["events"]:
        raise HTTPException(status_code=404, detail=f"Event {event_id} has no articles")
    return {"event_id": event_id, **stats, "groups": await service.stored_groups(event_id)}


# Het beoordelingskader zonder AI (Epic 14, Story 14.49): who speaks where, numbers, form, silence
@router.post("/trigger/event-coverage")
async def trigger_event_coverage(days: int = 45, dry_run: bool = False):
    """Recompute what the article texts show for every news item that started in the last
    ``days`` days, then the pattern per outlet (the exploration refresh does this after every
    analysis and every day). No AI.
    """
    if days < 1 or days > 3650:
        raise HTTPException(status_code=400, detail="days must be between 1 and 3650")
    return await get_event_coverage_service().refresh_recent(days=days, dry_run=dry_run)


@router.post("/trigger/event-coverage/{event_id}")
async def trigger_event_coverage_event(event_id: int):
    """Recompute the coverage of one news item now and return it."""

    service = get_event_coverage_service()
    coverage = await service.compute(event_id)
    if coverage is None:
        raise HTTPException(status_code=404, detail=f"Event {event_id} has no Dutch articles")
    result = await service.refresh_events([event_id])
    return {"event_id": event_id, **result, **coverage}


# Atlas van het nieuws (Story 14.55): topics on a map, checked and named by the LLM
@router.post("/trigger/atlas")
async def trigger_atlas(
    rebuild: bool = False, relayout: bool = True, dry_run: bool = False, clear: bool = False
):
    """Keep the atlas up to date (new items, the exploration refresh does this too), make it
    again (``rebuild``: one LLM call per candidate topic, keeps topic numbers; ``relayout=false``
    keeps the places), or take it off the website (``clear``)."""

    from backend.app.services.event_atlas import get_event_atlas_service

    service = get_event_atlas_service()
    if clear:
        return await service.clear()
    if rebuild:
        if not dry_run and not await service.enabled():
            raise HTTPException(status_code=409, detail="switch 'atlas' is off")
        return await service.build(dry_run=dry_run, relayout=relayout)
    return await service.refresh(dry_run=dry_run)


@router.get("/atlas/status")
async def atlas_status():
    """How many items and topics the atlas holds and whether the switch is on."""

    from backend.app.services.event_atlas import get_event_atlas_service

    return await get_event_atlas_service().status()


# Conflicten (Story 14.61): every conflict of the register a label on its news
@router.post("/trigger/conflicts")
async def trigger_conflicts(rebuild: bool = False, dry_run: bool = False, clear: bool = False):
    """Ask about new candidate items within the day's cap (the exploration refresh does this
    too), the whole archive without the cap (``rebuild``), or take the labels off the website
    (``clear``; the verdicts stay, so nothing is asked again)."""

    from backend.app.services.event_conflicts import get_event_conflicts_service

    service = get_event_conflicts_service()
    if clear:
        return await service.clear()
    if not dry_run and not await service.enabled():
        raise HTTPException(status_code=409, detail="switch 'conflicts' is off")
    if rebuild:
        return await service.build(dry_run=dry_run)
    return await service.refresh(dry_run=dry_run)


@router.post("/trigger/conflicts/{event_id}")
async def trigger_conflicts_event(event_id: int, conflict: str | None = None):
    """By hand: ``conflict=<id>`` puts the item under that conflict (kept whatever the model
    says), ``conflict=none`` takes it out of every conflict. Without ``conflict``: ask about this
    item now (within the day's cap)."""

    from backend.app.services.event_conflicts import get_event_conflicts_service

    service = get_event_conflicts_service()
    if conflict is None:
        if not await service.enabled():
            raise HTTPException(status_code=409, detail="switch 'conflicts' is off")
        return await service.refresh([event_id])
    try:
        return await service.set(event_id, None if conflict == "none" else conflict)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/conflicts/status")
async def conflicts_status():
    """How many conflicts, labelled items and verdicts there are, and whether the switch is on."""

    from backend.app.services.conflict_sources import get_conflict_sources_service
    from backend.app.services.event_conflicts import get_event_conflicts_service

    status = await get_event_conflicts_service().status()
    return {**status, "sources": await get_conflict_sources_service().status()}


@router.post("/trigger/conflict-sources")
async def trigger_conflict_sources(force: bool = True):
    """Check Wikipedia's list and UCDP's deaths now (``force=false``: only what is due, as the
    weekly job does) and put class and deaths in ``conflicts``. No AI."""

    from backend.app.services.conflict_sources import get_conflict_sources_service

    return await get_conflict_sources_service().run(force=force)


# Kaart (Epic 14, Story 14.38): where a news item takes place, without AI
@router.post("/trigger/event-places")
async def trigger_event_places(days: int = 45, dry_run: bool = False):
    """Recompute the places of every news item that started in the last ``days`` days (the
    exploration refresh does this after every analysis and every day).

    Args:
        days: Window in days (1-3650, default 45)
        dry_run: Only count the rows that would be inserted, updated or deleted
    """
    if days < 1 or days > 3650:
        raise HTTPException(status_code=400, detail="days must be between 1 and 3650")
    return await get_event_places_service().refresh_recent(days=days, dry_run=dry_run)


@router.post("/trigger/event-places/{event_id}")
async def trigger_event_places_event(event_id: int):
    """Recompute the places of one news item now and return them."""

    service = get_event_places_service()
    inputs = await service.load_inputs([event_id])
    if event_id not in inputs:
        raise HTTPException(status_code=404, detail=f"Event {event_id} not found")
    result = await service.refresh_events([event_id])
    return {
        "event_id": event_id,
        **result.as_dict(),
        "places": [
            {
                key: row[key]
                for key in (
                    "place_key",
                    "kind",
                    "name",
                    "iso_code",
                    "region",
                    "article_count",
                    "in_title",
                )
            }
            for row in service.build_rows(inputs[event_id])
        ],
    }


# Achtergrondstukken (Epic 14, Story 14.29): documents in Bron about a news item
@router.post("/trigger/background-documents")
async def trigger_background_documents(limit: int = 20):
    """Search the terms of news items with a new analysis in Bron now (the job does this every
    15 minutes)."""
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 500")
    return await get_background_documents_service().run(limit=limit)


@router.post("/trigger/background-documents/{event_id}")
async def trigger_background_documents_event(event_id: int):
    """Search the terms of one news item again, also when they were searched before."""

    stats = await get_background_documents_service().run(event_ids=[event_id])
    if not stats["events"] and not stats["failed"]:
        raise HTTPException(status_code=404, detail=f"Event {event_id} has no search terms")
    return {"event_id": event_id, **stats}


# Overheidsstukken in de analyse (Story 14.51)
@router.post("/trigger/document-texts")
async def trigger_document_texts(limit: int = 20, event_id: int | None = None):
    """Read the texts of the documents tied to the news that have none yet (the job
    "Achtergrondstukken" does this every 15 minutes); ``event_id``: only of that news item."""

    if limit < 1 or limit > 500:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 500")
    return await get_document_text_service().run(
        limit=limit, event_ids=[event_id] if event_id else None
    )


# Officiële bronnen (Stories 14.33/14.34): Kamervragen, votes, press releases
@router.post("/trigger/official-sources")
async def trigger_official_sources(days: int = 4, steps: str = "kamervragen,persberichten"):
    """Read new Kamervragen (and their citations of articles), the Kamer's votes on motions in the
    Tijdlijn and new Rijksoverheid releases now (the job does this every 15 minutes). ``days``
    widens the window for a backfill; a long window takes several calls (60 sets and 60
    releases per call)."""

    if days < 1 or days > 90:
        raise HTTPException(status_code=400, detail="days must be between 1 and 90")
    chosen = tuple(step.strip() for step in steps.split(",") if step.strip())
    if not chosen or any(step not in ("kamervragen", "persberichten") for step in chosen):
        raise HTTPException(status_code=400, detail="steps: kamervragen and/or persberichten")
    return await get_official_sources_service().run(days=days, steps=chosen)


@router.post("/trigger/kamervragen-rematch")
async def trigger_kamervragen_rematch(days: int = 90):
    """Match the links of the Kamervragen read in the last ``days`` days against the articles
    again (articles that came in after a set was read)."""

    if days < 1 or days > 365:
        raise HTTPException(status_code=400, detail="days must be between 1 and 365")
    return await get_official_sources_service().parliament.rematch(days=days)


# Onderzoek in opdracht van (Story 14.36): who paid for a study, read from the text (no AI)
@router.post("/trigger/sponsored-research")
async def trigger_sponsored_research(days: int = 60):
    """Read who paid for the research in the texts of the Dutch articles of the last ``days``
    days (new articles get it when they are stored)."""

    if days < 1 or days > 365:
        raise HTTPException(status_code=400, detail="days must be between 1 and 365")
    from datetime import timedelta, timezone

    from backend.app.db.session import get_sessionmaker
    from backend.app.repositories.article_repo import ArticleRepository

    async with get_sessionmaker()() as session:
        stats = await ArticleRepository(session).backfill_sponsored(
            datetime.now(timezone.utc) - timedelta(days=days)
        )
        await session.commit()
    return stats


# Exploration endpoints (Epic 11, Story 11.8)
class ExplorationEventResponse(BaseModel):
    """Response for a single-event exploration refresh."""

    event_id: int
    skipped: bool
    reason: str | None = None
    entities_written: int = 0
    relations_written: int = 0
    relations_deleted: int = 0


class ExplorationBackfillResponse(BaseModel):
    """Response for one page of the exploration backfill."""

    processed: int
    entities_written: int
    relations_written: int
    next_offset: int
    done: bool
    skipped: bool = False
    reason: str | None = None
    total_events: int | None = None
    entity_events_refreshed: int | None = None
    skipped_no_title: int | None = None


class ExplorationRefreshResponse(BaseModel):
    """Response for the exploration refresh of all active events."""

    skipped: bool = False
    reason: str | None = None
    active_events: int = 0
    entity_events_refreshed: int = 0
    entities_written: int = 0
    relations_written: int = 0
    relations_deleted: int = 0


class ExplorationStatusResponse(BaseModel):
    """Exploration table counts, last runs and cache statistics."""

    enabled: bool
    event_entities_rows: int
    events_with_entities: int
    entities_last_computed_at: str | None
    event_relations_rows: int
    events_with_relations: int
    relations_last_computed_at: str | None
    last_runs: dict[str, Any]
    cache: dict[str, Any]


@router.post(
    "/trigger/exploration/{event_id}",
    response_model=ExplorationEventResponse,
)
async def trigger_exploration_event(event_id: int):
    """Recompute entities and related events for one event."""

    service = get_exploration_service()
    try:
        result = await service.refresh_for_event(event_id)
    except EventNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Exploration refresh failed: {exc}") from exc
    return ExplorationEventResponse(**{"event_id": event_id, **result})


@router.post(
    "/trigger/exploration-backfill",
    response_model=ExplorationBackfillResponse,
)
async def trigger_exploration_backfill(
    limit: int = 100,
    offset: int = 0,
    include_archived: bool = True,
    force: bool = False,
):
    """Backfill entities + relations for one page of events (ordered by id).

    Repeat with ``offset=next_offset`` until ``done`` is true.

    Args:
        limit: Events per page (1-500)
        offset: Page offset (>= 0)
        include_archived: Also process archived events (default true)
        force: Recompute entities even when they are up to date (needed once to fill
            ``event_entities.article_ids`` of rows written before migration 004 added it)
    """
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 500")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset must be >= 0")

    service = get_exploration_service()
    result = await service.backfill(
        limit=limit,
        offset=offset,
        include_archived=include_archived,
        force=force,
    )
    return ExplorationBackfillResponse(**result)


@router.post(
    "/trigger/exploration-refresh",
    response_model=ExplorationRefreshResponse,
)
async def trigger_exploration_refresh():
    """Recompute stale entities and related events for all active events."""

    service = get_exploration_service()
    result = await service.refresh_active()
    return ExplorationRefreshResponse(**result)


@router.get("/exploration/status", response_model=ExplorationStatusResponse)
async def exploration_status():
    """Row counts of event_entities/event_relations, last runs and cache statistics."""

    service = get_exploration_service()
    return ExplorationStatusResponse(**await service.status())


# Propagandamodel-koppeling (Epic 11, Story 11.17)
class PropagandaSyncResponse(BaseModel):
    """Response for a propaganda-model sync run."""

    skipped: bool
    reason: str | None = None
    forced: bool = False
    db_path: str | None = None
    db_mtime: str | None = None
    version: str | None = None
    entities: int = 0
    relations: int = 0
    sources: int = 0
    aliases: int = 0


class PropagandaStatusResponse(BaseModel):
    """Propaganda-model sync configuration, file state, last sync and table counts."""

    enabled: bool
    db_path: str
    db_exists: bool
    db_mtime: str | None
    interval_minutes: int
    synced: dict[str, str]
    up_to_date: bool
    counts: dict[str, int]
    last_run: dict[str, Any] | None


@router.post("/trigger/propagandamodel-sync", response_model=PropagandaSyncResponse)
async def trigger_propagandamodel_sync(force: bool = False):
    """Sync the approved propaganda-model graph to the pm_* tables.

    Skips when the database file did not change since the last sync, unless ``force=true``.
    Returns 409 when the pm_* tables are not secured yet (run migration 005 first).
    """

    service = get_propaganda_sync_service()
    try:
        result = await service.sync(force=force)
    except UnsecuredTargetError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Propaganda-model sync failed: {exc}") from exc
    return PropagandaSyncResponse(**result)


@router.get("/propagandamodel/status", response_model=PropagandaStatusResponse)
async def propagandamodel_status():
    """Configuration, database file state, last sync metadata, row counts and last run."""

    service = get_propaganda_sync_service()
    return PropagandaStatusResponse(**await service.status())


# Wie is dit? (Epic 12): research of named entities by the propaganda-model agents
class EntityResearchCycleResponse(BaseModel):
    """Outcome of one entity research cycle (status, triage, Wikidata, queue)."""

    skipped: bool
    reason: str | None = None
    status: dict[str, Any] | None = None
    triage: dict[str, Any] | None = None
    wikidata: dict[str, Any] | None = None
    queue: dict[str, Any] | None = None
    enqueue: dict[str, Any] | None = None


class EntityResearchKeyResponse(BaseModel):
    """Outcome of researching one name now."""

    key: str
    found: bool
    status: str | None = None
    status_reason: str | None = None
    role_category: str | None = None
    priority: float | None = None
    reason: str | None = None
    triage: dict[str, Any] | None = None
    enqueue: dict[str, Any] | None = None


class EntityResearchStatusResponse(BaseModel):
    """Queue counts, daily budgets, the research agent's rounds (scheduled by the propaganda
    model), LinkedIn brake and last runs."""

    enabled: bool
    pm_db: str
    pm_db_exists: bool
    pm_server: bool
    pm_token_present: bool
    counts: dict[str, int]
    budget: dict[str, int]
    runner: dict[str, Any]
    linkedin: dict[str, Any] | None = None
    last_runs: dict[str, Any]
    watermark: str | None = None


@router.post("/trigger/entity-research", response_model=EntityResearchCycleResponse)
async def trigger_entity_research():
    """Run one cycle now: pull the research status, triage names, queue targets."""

    try:
        result = await get_entity_research_service().run_cycle()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Entity research failed: {exc}") from exc
    return EntityResearchCycleResponse(**result)


@router.post("/trigger/entity-research/{key}", response_model=EntityResearchKeyResponse)
async def trigger_entity_research_key(key: str):
    """Assess one name now (e.g. ``person:dilan-yesilgoz``) and queue it, ignoring budgets and
    cooldown. Private persons and names that are not in the news are still never researched."""

    if ":" not in key or key.partition(":")[0] not in ("person", "org", "actor"):
        raise HTTPException(
            status_code=400, detail="Key must be person:<slug>, org:<slug> or actor:<slug>"
        )
    try:
        result = await get_entity_research_service().research_key(key)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Entity research failed: {exc}") from exc
    if not result.get("found"):
        raise HTTPException(status_code=404, detail=result.get("reason") or "Name not found")
    return EntityResearchKeyResponse(**result)


@router.get("/entity-research/status", response_model=EntityResearchStatusResponse)
async def entity_research_status():
    """Queue counts, budgets, the nieuws-scout rounds, LinkedIn brake and the last runs."""

    return EntityResearchStatusResponse(**await get_entity_research_service().status())


class EvidenceResearchCycleResponse(BaseModel):
    """Outcome of one evidence research cycle (status, queue) - Story 14.13."""

    skipped: bool
    reason: str | None = None
    status: dict[str, Any] | None = None
    enqueue: dict[str, Any] | None = None


class EvidenceResearchRelationResponse(BaseModel):
    """Outcome of queueing one link for evidence research now."""

    relation_id: int
    found: bool
    reason: str | None = None
    label: str | None = None
    evidence: str | None = None
    missing: list[str] = []
    status: str | None = None
    enqueue: dict[str, Any] | None = None


class EvidenceResearchStatusResponse(BaseModel):
    """Queue counts, daily budget, the nieuws-bewijs rounds (scheduled by the propaganda model)
    and the last runs."""

    enabled: bool
    pm_db: str
    pm_db_exists: bool
    pm_server: bool
    counts: dict[str, int]
    budget: dict[str, int]
    runner: dict[str, Any]
    last_runs: dict[str, Any]


@router.post("/trigger/evidence-research", response_model=EvidenceResearchCycleResponse)
async def trigger_evidence_research():
    """Run one evidence research cycle now: pull the status, queue requested thin links and give
    them priority in the propaganda model (which schedules the rounds of nieuws-bewijs itself)."""

    try:
        result = await get_evidence_research_service().run_cycle()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Evidence research failed: {exc}") from exc
    return EvidenceResearchCycleResponse(**result)


@router.post(
    "/trigger/evidence-research/{relation_id}", response_model=EvidenceResearchRelationResponse
)
async def trigger_evidence_research_relation(relation_id: int):
    """Queue one propaganda-model link for evidence research now (ignores the budget and the
    cooldown)."""

    try:
        result = await get_evidence_research_service().research_relation(relation_id)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Evidence research failed: {exc}") from exc
    if not result.get("found"):
        raise HTTPException(status_code=404, detail=result.get("reason") or "Link not found")
    return EvidenceResearchRelationResponse(**result)


@router.get("/evidence-research/status", response_model=EvidenceResearchStatusResponse)
async def evidence_research_status():
    """Queue counts, budget, the nieuws-bewijs rounds and the last runs (Story 14.13)."""

    return EvidenceResearchStatusResponse(**await get_evidence_research_service().status())


# Instellingen (INFRA-4): every setting of Beheer from one register
class SettingUpdateRequest(BaseModel):
    value: Any


@router.get("/settings")
async def list_settings() -> dict[str, Any]:
    """Every setting per group with its current value (``backend/app/core/settings_registry.py``)."""

    from backend.app.core import settings_registry

    return settings_registry.describe(await settings_registry.read_all(), get_scheduler().job_ids())


@router.patch("/settings/{key}")
async def update_setting(key: str, update: SettingUpdateRequest) -> dict[str, Any]:
    """Change one setting; a job switch is applied to the running scheduler at once."""

    from backend.app.core import settings_registry

    try:
        value = await settings_registry.write(key, update.value)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Instelling '{key}' bestaat niet") from exc
    except settings_registry.SettingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if key.startswith(settings_registry.JOB_PREFIX):
        get_scheduler().apply_job_switches(await settings_registry.read_all())
    if key in ("loose_items", "loose_wait_hours"):
        from backend.app.services.loose_items import get_loose_items_service

        await get_loose_items_service().refresh()
    return {"key": key, "value": value}


# Eén bronnenlijst (INFRA-4): outlets, senders of press releases, talk shows and platforms
class SourceListUpdateRequest(BaseModel):
    enabled: bool | None = None
    is_main_source: bool | None = None
    counts_loose: bool | None = None


@router.get("/source-list")
async def source_list() -> dict[str, Any]:
    """Everything that is a source, with its switches (``backend/app/services/source_list.py``)."""

    from backend.app.services.source_list import get_source_list_service

    sources = await get_source_list_service().list_all()
    return {"sources": sources, "total": len(sources)}


@router.patch("/source-list/{key}")
async def update_source_list(key: str, update: SourceListUpdateRequest) -> dict[str, Any]:
    """Change the switches of one source (key ``outlet:<id>``, ``persbericht:<id>``, …)."""

    from backend.app.services.source_list import get_source_list_service

    try:
        result = await get_source_list_service().update(
            key,
            enabled=update.enabled,
            is_main_source=update.is_main_source,
            counts_loose=update.counts_loose,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail=f"Bron '{key}' bestaat niet")
    return result


# Nog niet in de krant (Story 14.52)
@router.post("/trigger/loose-items")
async def trigger_loose_items(dry_run: bool = False, assume_on: bool = False) -> dict[str, Any]:
    """Recompute which news no main source brings (two independent sources, old enough).
    ``dry_run=true&assume_on=true`` shows what the switch would give while it is off."""

    from backend.app.services.loose_items import get_loose_items_service

    return await get_loose_items_service().refresh(dry_run=dry_run, assume_on=assume_on)


# Doorzoeken in rondes (Story 14.53)
@router.post("/trigger/research-rounds")
async def trigger_research_rounds(limit: int = 1, dry_run: bool = False) -> dict[str, Any]:
    """Rounds for the news items that are due now (the job does one every 5 minutes).
    ``dry_run=true``: only the routes without AI, nothing written."""

    from backend.app.services.research_rounds import get_research_rounds_service

    return await get_research_rounds_service().run_pending(
        limit=max(1, min(limit, 10)), dry_run=dry_run
    )


@router.post("/trigger/research-rounds/{event_id}")
async def trigger_research_round(
    event_id: int, level: str = "normaal", dry_run: bool = False
) -> dict[str, Any]:
    """One round for one news item now, at the given level (zuinig, normaal, diep)."""

    from backend.app.services.research_rounds import LEVELS, get_research_rounds_service

    if level not in LEVELS:
        raise HTTPException(status_code=422, detail=f"Niveau moet een van {', '.join(LEVELS)} zijn")
    return await get_research_rounds_service().run_round(
        event_id, level=level, reason="request", dry_run=dry_run
    )


@router.get("/research-rounds/status")
async def research_rounds_status() -> dict[str, Any]:
    """Levels, today's budget, the items that are due and the questions per status."""

    from backend.app.services.research_rounds import get_research_rounds_service

    return await get_research_rounds_service().status()


@router.post("/trigger/research-requests")
async def trigger_research_requests(limit: int = 1) -> dict[str, Any]:
    """Run the rounds requested in the app now ("Zoek verder"; the job does this after a signal)."""

    from backend.app.services.research_requests import get_research_request_service

    return await get_research_request_service().run_pending(limit=max(1, min(limit, 5)))
