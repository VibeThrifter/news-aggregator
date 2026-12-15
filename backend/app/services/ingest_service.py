"""
Ingest service for orchestrating RSS feed polling and article collection.

This service manages the registry of feed readers and provides the main poll_feeds()
orchestration method used by the scheduler according to Story 1.1 requirements.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import structlog
import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.config import get_settings
from backend.app.db.session import get_sessionmaker
from backend.app.feeds.base import FeedItem, FeedReader, FeedReaderError
from backend.app.feeds.ad import AdRssReader
from backend.app.feeds.nos import NosRssReader
from backend.app.feeds.nunl import NuRssReader
from backend.app.feeds.rtl import RtlRssReader
from backend.app.feeds.telegraaf import TelegraafRssReader
from backend.app.feeds.volkskrant import VolkskrantRssReader
from backend.app.feeds.parool import ParoolRssReader
from backend.app.feeds.anderekrant import AndereKrantRssReader
from backend.app.feeds.trouw import TrouwRssReader
from backend.app.feeds.geenstijl import GeenStijlAtomReader
from backend.app.feeds.ninefornews import NineForNewsRssReader
from backend.app.feeds.nieuwrechts import NieuwRechtsRssReader
from backend.app.feeds.dagelijksestandaard import DagelijkseStandaardRssReader
from backend.app.feeds.magazines import MAGAZINE_READERS
from backend.app.feeds.nd import NederlandsDagbladRssReader
from backend.app.feeds.national import NATIONAL_READERS
from backend.app.feeds.opinion import OPINION_READERS
from backend.app.feeds.regional import REGIONAL_READERS
from backend.app.feeds.site_readers import SITE_READERS
from backend.app.feeds.nrc import NrcRssReader
from backend.app.feeds.vredessite import VredessiteReader
from backend.app.feeds.indepen import IndepenRssReader
from backend.app.feeds.eenblikopdenos import EenBlikOpDeNosReader
from backend.app.ingestion import (
    ArticleFetchError,
    ArticleParseError,
    ArticleParseResult,
    SourceProfile,
    fetch_article_html,
    load_source_profiles,
    naive_extract_text,
    parse_article_html,
)
from backend.app.ingestion.bylines import extract_authors
from backend.app.ingestion.parser import links_of_refs
from backend.app.db.models import Article
from backend.app.repositories import ArticleRepository, NewsSourceRepository
from backend.app.services.event_service import EventService
from backend.app.services.enrich_service import ArticleEnrichmentService
from backend.app.services.source_service import SourceService

logger = structlog.get_logger()


async def _get_enabled_source_ids(
    session_factory, readers: Optional[Dict[str, FeedReader]] = None
) -> set[str]:
    """Get the set of enabled source IDs from the database.

    A reader without a row yet (a source just added) gets one first, enabled, as
    POST /admin/sources/initialize gives it. Before, a new source was never polled: De Dagelijkse
    Standaard (added 2026-10-19) was skipped in every poll.
    """
    async with session_factory() as session:
        sources = await NewsSourceRepository(session).get_all()
    known = {s.source_id for s in sources}
    new_readers = {rid: reader for rid, reader in (readers or {}).items() if rid not in known}
    if new_readers:
        await SourceService(session_factory=session_factory).initialize_sources_from_readers(new_readers)
    return {s.source_id for s in sources if s.enabled} | set(new_readers)


# Only current news (owner 2026-10-08): feed items published longer ago are not fetched, and the
# catch-up leaves alone articles whose news is older. The backlog of earlier days cost LLM calls
# while the news of the day waited
CURRENT_NEWS_HOURS = 24
# Each poll cycle also retries this many left-behind articles of the current news
ORPHAN_CATCH_UP_LIMIT = 25
ORPHAN_CATCH_UP_MAX_AGE_HOURS = CURRENT_NEWS_HOURS
# Articles whose classification failed (type unknown) that a cycle asks again
RECLASSIFY_LIMIT = 10


def _published_before(published_at: Optional[datetime], cutoff: datetime) -> bool:
    """Whether a feed item appeared before the cutoff (a date without zone counts as UTC)."""

    if published_at is None:
        return False
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=timezone.utc)
    return published_at < cutoff


class IngestService:
    """Service for managing RSS feed ingestion across multiple sources."""

    def __init__(
        self,
        *,
        session_factory: Optional[async_sessionmaker[AsyncSession]] = None,
    ) -> None:
        """Initialize ingest service with registered feed readers."""

        self.settings = get_settings()
        self.readers: Dict[str, FeedReader] = {}
        self.reader_profiles: Dict[str, SourceProfile] = {}
        self.profiles_catalog = load_source_profiles()
        self.session_factory = session_factory or get_sessionmaker()
        self.enrichment_service = ArticleEnrichmentService(session_factory=self.session_factory)
        self.event_service = EventService(session_factory=self.session_factory)
        # Items whose text had fewer words than their profile's min_words (a paywalled page): not
        # fetched again while this process runs
        self._too_short: set[str] = set()
        self._register_readers()

    def _register_readers(self) -> None:
        """Register available feed readers with their configured URLs."""
        try:
            # Register NOS RSS reader
            nos_profile = self._resolve_profile("nos_rss", default_url=self.settings.rss_nos_url)
            nos_reader = NosRssReader(str(nos_profile.feed_url or self.settings.rss_nos_url))
            self.readers[nos_reader.id] = nos_reader
            self.reader_profiles[nos_reader.id] = nos_profile
            logger.info("Registered feed reader", reader_id=nos_reader.id, url=self.settings.rss_nos_url)

            # Register NU.nl RSS reader
            nunl_profile = self._resolve_profile("nunl_rss", default_url=self.settings.rss_nunl_url)
            nunl_reader = NuRssReader(str(nunl_profile.feed_url or self.settings.rss_nunl_url))
            self.readers[nunl_reader.id] = nunl_reader
            self.reader_profiles[nunl_reader.id] = nunl_profile
            logger.info("Registered feed reader", reader_id=nunl_reader.id, url=self.settings.rss_nunl_url)

            # Register AD.nl RSS reader
            ad_profile = self._resolve_profile("ad_rss", default_url=self.settings.rss_ad_url)
            ad_reader = AdRssReader(str(ad_profile.feed_url or self.settings.rss_ad_url))
            self.readers[ad_reader.id] = ad_reader
            self.reader_profiles[ad_reader.id] = ad_profile
            logger.info("Registered feed reader", reader_id=ad_reader.id, url=self.settings.rss_ad_url)

            # Register RTL Nieuws RSS reader
            rtl_profile = self._resolve_profile("rtl_rss", default_url=self.settings.rss_rtl_url)
            rtl_reader = RtlRssReader(str(rtl_profile.feed_url or self.settings.rss_rtl_url))
            self.readers[rtl_reader.id] = rtl_reader
            self.reader_profiles[rtl_reader.id] = rtl_profile
            logger.info("Registered feed reader", reader_id=rtl_reader.id, url=self.settings.rss_rtl_url)

            # Register De Telegraaf RSS reader
            telegraaf_profile = self._resolve_profile("telegraaf_rss", default_url=self.settings.rss_telegraaf_url)
            telegraaf_reader = TelegraafRssReader(str(telegraaf_profile.feed_url or self.settings.rss_telegraaf_url))
            self.readers[telegraaf_reader.id] = telegraaf_reader
            self.reader_profiles[telegraaf_reader.id] = telegraaf_profile
            logger.info("Registered feed reader", reader_id=telegraaf_reader.id, url=self.settings.rss_telegraaf_url)

            # Register de Volkskrant RSS reader
            volkskrant_profile = self._resolve_profile("volkskrant_rss", default_url=self.settings.rss_volkskrant_url)
            volkskrant_reader = VolkskrantRssReader(str(volkskrant_profile.feed_url or self.settings.rss_volkskrant_url))
            self.readers[volkskrant_reader.id] = volkskrant_reader
            self.reader_profiles[volkskrant_reader.id] = volkskrant_profile
            logger.info("Registered feed reader", reader_id=volkskrant_reader.id, url=self.settings.rss_volkskrant_url)

            # Register Het Parool RSS reader
            parool_profile = self._resolve_profile("parool_rss", default_url=self.settings.rss_parool_url)
            parool_reader = ParoolRssReader(str(parool_profile.feed_url or self.settings.rss_parool_url))
            self.readers[parool_reader.id] = parool_reader
            self.reader_profiles[parool_reader.id] = parool_profile
            logger.info("Registered feed reader", reader_id=parool_reader.id, url=self.settings.rss_parool_url)

            # Register De Andere Krant RSS reader
            anderekrant_profile = self._resolve_profile("anderekrant_rss", default_url=self.settings.rss_anderekrant_url)
            anderekrant_reader = AndereKrantRssReader(str(anderekrant_profile.feed_url or self.settings.rss_anderekrant_url))
            self.readers[anderekrant_reader.id] = anderekrant_reader
            self.reader_profiles[anderekrant_reader.id] = anderekrant_profile
            logger.info("Registered feed reader", reader_id=anderekrant_reader.id, url=self.settings.rss_anderekrant_url)

            # Register Trouw RSS reader
            trouw_profile = self._resolve_profile("trouw_rss", default_url=self.settings.rss_trouw_url)
            trouw_reader = TrouwRssReader(str(trouw_profile.feed_url or self.settings.rss_trouw_url))
            self.readers[trouw_reader.id] = trouw_reader
            self.reader_profiles[trouw_reader.id] = trouw_profile
            logger.info("Registered feed reader", reader_id=trouw_reader.id, url=self.settings.rss_trouw_url)

            # Register GeenStijl Atom reader
            geenstijl_profile = self._resolve_profile("geenstijl_atom", default_url=self.settings.rss_geenstijl_url)
            geenstijl_reader = GeenStijlAtomReader(str(geenstijl_profile.feed_url or self.settings.rss_geenstijl_url))
            self.readers[geenstijl_reader.id] = geenstijl_reader
            self.reader_profiles[geenstijl_reader.id] = geenstijl_profile
            logger.info("Registered feed reader", reader_id=geenstijl_reader.id, url=self.settings.rss_geenstijl_url)

            # Register NineForNews RSS reader
            ninefornews_profile = self._resolve_profile("ninefornews_rss", default_url=self.settings.rss_ninefornews_url)
            ninefornews_reader = NineForNewsRssReader(str(ninefornews_profile.feed_url or self.settings.rss_ninefornews_url))
            self.readers[ninefornews_reader.id] = ninefornews_reader
            self.reader_profiles[ninefornews_reader.id] = ninefornews_profile
            logger.info("Registered feed reader", reader_id=ninefornews_reader.id, url=self.settings.rss_ninefornews_url)

            # Register NieuwRechts RSS reader
            nieuwrechts_profile = self._resolve_profile("nieuwrechts_rss", default_url=self.settings.rss_nieuwrechts_url)
            nieuwrechts_reader = NieuwRechtsRssReader(str(nieuwrechts_profile.feed_url or self.settings.rss_nieuwrechts_url))
            self.readers[nieuwrechts_reader.id] = nieuwrechts_reader
            self.reader_profiles[nieuwrechts_reader.id] = nieuwrechts_profile
            logger.info("Registered feed reader", reader_id=nieuwrechts_reader.id, url=self.settings.rss_nieuwrechts_url)

            # Register De Dagelijkse Standaard RSS reader
            dds_profile = self._resolve_profile("dagelijksestandaard_rss", default_url=self.settings.rss_dagelijksestandaard_url)
            dds_reader = DagelijkseStandaardRssReader(str(dds_profile.feed_url or self.settings.rss_dagelijksestandaard_url))
            self.readers[dds_reader.id] = dds_reader
            self.reader_profiles[dds_reader.id] = dds_profile
            logger.info("Registered feed reader", reader_id=dds_reader.id, url=self.settings.rss_dagelijksestandaard_url)

            # Register INDEPEN RSS reader (the text comes from the feed)
            indepen_profile = self._resolve_profile("indepen_rss", default_url=self.settings.rss_indepen_url)
            indepen_reader = IndepenRssReader(str(indepen_profile.feed_url or self.settings.rss_indepen_url))
            self.readers[indepen_reader.id] = indepen_reader
            self.reader_profiles[indepen_reader.id] = indepen_profile
            logger.info("Registered feed reader", reader_id=indepen_reader.id, url=self.settings.rss_indepen_url)

            # Register NRC (a main source since 2026-12-08; the page gives the text)
            nrc_profile = self._resolve_profile(
                NrcRssReader.reader_id, default_url=NrcRssReader.default_url
            )
            nrc_reader = NrcRssReader(str(nrc_profile.feed_url or NrcRssReader.default_url))
            self.readers[nrc_reader.id] = nrc_reader
            self.reader_profiles[nrc_reader.id] = nrc_profile
            logger.info("Registered feed reader", reader_id=nrc_reader.id, url=nrc_reader.feed_url)

            # Register the supplementary sources that only join news: the magazines
            # (feeds/magazines.py), the Nederlands Dagblad and the Vredessite (2026-12-08), and the
            # regional, national, opinion and feedless outlets of 2026-12-11
            for magazine_cls in (
                *MAGAZINE_READERS,
                NederlandsDagbladRssReader,
                VredessiteReader,
                *REGIONAL_READERS,
                *NATIONAL_READERS,
                *OPINION_READERS,
                *SITE_READERS,
            ):
                magazine_profile = self._resolve_profile(
                    magazine_cls.reader_id, default_url=magazine_cls.default_url
                )
                magazine_url = str(magazine_profile.feed_url or magazine_cls.default_url)
                magazine_reader = magazine_cls(magazine_url)
                self.readers[magazine_reader.id] = magazine_reader
                self.reader_profiles[magazine_reader.id] = magazine_profile
                logger.info(
                    "Registered feed reader", reader_id=magazine_reader.id, url=magazine_url
                )

            # Register Een Blik op de NOS RSS reader
            eenblikopdenos_profile = self._resolve_profile("eenblikopdenos_rss", default_url=self.settings.rss_eenblikopdenos_url)
            eenblikopdenos_reader = EenBlikOpDeNosReader(str(eenblikopdenos_profile.feed_url or self.settings.rss_eenblikopdenos_url))
            self.readers[eenblikopdenos_reader.id] = eenblikopdenos_reader
            self.reader_profiles[eenblikopdenos_reader.id] = eenblikopdenos_profile
            logger.info("Registered feed reader", reader_id=eenblikopdenos_reader.id, url=self.settings.rss_eenblikopdenos_url)

            logger.info("Feed reader registration complete", total_readers=len(self.readers))

        except Exception as e:
            logger.error("Failed to register feed readers", error=str(e))
            raise

    async def poll_feeds(self, correlation_id: str = None) -> Dict[str, Any]:
        """
        Poll all registered feed readers and collect feed items.

        This is the main orchestration method called by the scheduler.
        Only polls sources that are enabled in the database.

        Args:
            correlation_id: Optional correlation ID for request tracing

        Returns:
            Dict containing polling results with statistics and any errors

        """
        logger_ctx = logger.bind(correlation_id=correlation_id) if correlation_id else logger

        # Get enabled source IDs from database
        try:
            enabled_ids = await _get_enabled_source_ids(self.session_factory, self.readers)
        except Exception as e:
            # If database check fails, fall back to polling all sources
            logger_ctx.warning(
                "Failed to get enabled sources, polling all",
                error=str(e),
            )
            enabled_ids = set(self.readers.keys())

        # Filter readers to only enabled ones (if any are configured)
        # If no sources are configured in DB yet, poll all readers
        if enabled_ids:
            active_readers = {
                rid: reader for rid, reader in self.readers.items()
                if rid in enabled_ids
            }
        else:
            # No sources configured yet, use all readers
            active_readers = self.readers

        skipped_readers = set(self.readers.keys()) - set(active_readers.keys())

        logger_ctx.info(
            "Starting RSS feed polling",
            total_readers=len(self.readers),
            enabled_readers=len(active_readers),
            skipped_readers=len(skipped_readers),
        )

        results: Dict[str, Any] = {
            "success": True,
            "total_readers": len(self.readers),
            "enabled_readers": len(active_readers),
            "skipped_readers": list(skipped_readers),
            "successful_readers": 0,
            "failed_readers": 0,
            "total_items": 0,
            "items_by_source": {},
            "errors": [],
            "ingestion_stats": {},
        }

        # Poll only active (enabled) readers concurrently
        tasks = []
        for reader_id, reader in active_readers.items():
            task = asyncio.create_task(
                self._poll_reader_and_ingest(reader, correlation_id),
                name=f"poll_ingest_{reader_id}",
            )
            tasks.append((reader_id, task))

        # Wait for all tasks to complete
        for reader_id, task in tasks:
            try:
                items, ingestion_stats = await task
                results["successful_readers"] += 1
                results["total_items"] += len(items)
                results["items_by_source"][reader_id] = {
                    "count": len(items),
                    "items": [self._serialize_item(item) for item in items]
                }
                results["ingestion_stats"][reader_id] = ingestion_stats
                logger_ctx.info("Feed reader completed successfully",
                              reader_id=reader_id, item_count=len(items))

            except Exception as e:
                results["failed_readers"] += 1
                results["success"] = False
                error_info = {
                    "reader_id": reader_id,
                    "error": str(e),
                    "error_type": type(e).__name__
                }
                results["errors"].append(error_info)
                logger_ctx.error("Feed reader failed",
                               reader_id=reader_id, error=str(e))

        # Log summary
        logger_ctx.info("RSS feed polling completed",
                      total_readers=results["total_readers"],
                      successful_readers=results["successful_readers"],
                      failed_readers=results["failed_readers"],
                      total_items=results["total_items"],
                      overall_success=results["success"])

        return results

    def _resolve_profile(self, reader_id: str, *, default_url: str) -> SourceProfile:
        profile = self.profiles_catalog.get(reader_id)
        if profile is None:
            profile = SourceProfile(
                id=reader_id,
                feed_url=default_url,
                fetch_strategy="simple",
                user_agent=None,
                parser="trafilatura",
                cookie_ttl_minutes=0,
            )
        elif not profile.feed_url:
            profile = profile.model_copy(update={"feed_url": default_url})
        return profile


    async def _poll_reader_and_ingest(
        self,
        reader: FeedReader,
        correlation_id: Optional[str] = None,
    ) -> tuple[List[FeedItem], Dict[str, Any]]:
        """Fetch feed items and run them through the article ingestion pipeline."""

        items = await self._poll_single_reader(reader, correlation_id)
        profile = self.reader_profiles.get(reader.id)
        ingestion_stats = await self.process_feed_items(
            reader_id=reader.id,
            items=items,
            profile=profile,
            correlation_id=correlation_id,
        )
        return items, ingestion_stats

    async def _poll_single_reader(self, reader: FeedReader, correlation_id: str = None) -> List[FeedItem]:
        """
        Poll a single feed reader with error handling and logging.

        Args:
            reader: The feed reader to poll
            correlation_id: Optional correlation ID for request tracing

        Returns:
            List of FeedItem objects from the reader

        Raises:
            FeedReaderError: When the reader fails after retries
        """
        logger_ctx = logger.bind(
            reader_id=reader.id,
            feed_url=reader.feed_url,
            correlation_id=correlation_id
        ) if correlation_id else logger.bind(reader_id=reader.id, feed_url=reader.feed_url)

        try:
            logger_ctx.debug("Polling feed reader")

            # Fetch items directly - HTTP client is now lazily initialized
            items = await reader.fetch()

            logger_ctx.info("Feed reader polling successful", item_count=len(items))
            return items

        except FeedReaderError as e:
            logger_ctx.error("Feed reader error", error=str(e))
            raise

        except Exception as e:
            logger_ctx.error("Unexpected error polling feed reader", error=str(e))
            raise FeedReaderError(f"Unexpected error in {reader.id}: {e}")

    def _serialize_item(self, item: FeedItem) -> Dict[str, Any]:
        """Serialize a FeedItem to a dictionary for JSON response."""
        return {
            "guid": item.guid,
            "url": item.url,
            "title": item.title,
            "summary": item.summary,
            "published_at": item.published_at.isoformat(),
            "source_metadata": item.source_metadata
        }

    async def process_feed_items(
        self,
        *,
        reader_id: str,
        items: List[FeedItem],
        profile: Optional[SourceProfile],
        correlation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run items through fetch → parse → persist sequence."""

        stats = {
            "ingested": 0,
            "duplicates": 0,
            "fetch_failures": 0,
            "parse_failures": 0,
            "enriched": 0,
            "enrichment_skipped": 0,
            "events_created": 0,
            "events_linked": 0,
            "events_skipped": 0,
        }

        if not items:
            return stats

        session_maker = self.session_factory
        logger_ctx = logger.bind(reader_id=reader_id, correlation_id=correlation_id)

        async with session_maker() as session:  # type: AsyncSession
            repo = ArticleRepository(session)
            new_article_ids: List[int] = []
            new_articles: List[Article] = []  # Collect for SQLite cache sync
            async for result in self._process_items_stream(
                session=session,
                repo=repo,
                items=items,
                reader_id=reader_id,
                profile=profile,
                correlation_id=correlation_id,
            ):
                status = result["status"]
                stats[status] += 1
                article_id = result.get("article_id")
                if status == "ingested" and article_id is not None:
                    new_article_ids.append(article_id)
                    article = result.get("article")
                    if article is not None:
                        new_articles.append(article)
                    # Closed before the next page is fetched
                    await session.commit()

            try:
                await session.commit()
            except SQLAlchemyError as exc:  # pragma: no cover - defensive
                logger_ctx.error("article_commit_failed", error=str(exc))
                await session.rollback()
                raise

        if new_article_ids:
            enrichment_stats = await self.enrichment_service.enrich_by_ids(new_article_ids)
            stats["enriched"] = enrichment_stats.get("processed", 0)
            stats["enrichment_skipped"] = enrichment_stats.get("skipped", 0)
            event_stats = await self._assign_events(
                article_ids=new_article_ids,
                correlation_id=correlation_id,
            )
            stats.update(event_stats)

        return stats

    async def catch_up_orphans(
        self,
        *,
        limit: int = ORPHAN_CATCH_UP_LIMIT,
        max_age_hours: float = ORPHAN_CATCH_UP_MAX_AGE_HOURS,
        correlation_id: Optional[str] = None,
    ) -> Dict[str, int]:
        """Enrich and assign Dutch articles of the current news a previous cycle left behind, and
        ask again the type of those whose classification failed. ``max_age_hours`` counts from
        publication: an article fetched today with news of yesterday is left alone.

        A poll cycle that times out between storing and assigning (or a feed reader that failed
        halfway) leaves articles without an event; re-polls see them as duplicates. An article the
        LLM had to judge while it was unavailable waits here too.
        """

        # Articles that are enriched already come first: while enrichment used up the time budget
        # (240 s), they never got an event and stayed off the site
        assigned = await self.event_service.assign_orphaned_articles(
            limit=limit, max_age_hours=max_age_hours, correlation_id=correlation_id
        )
        enriched = await self.enrichment_service.enrich_pending(limit=limit, max_age_hours=max_age_hours)
        reclassified = await self.enrichment_service.classify_pending(
            limit=RECLASSIFY_LIMIT, max_age_hours=max_age_hours
        )
        return {
            "enriched": enriched.get("processed", 0),
            **assigned,
            "reclassified": reclassified.get("classified", 0),
        }

    async def _assign_events(
        self,
        *,
        article_ids: List[int],
        correlation_id: Optional[str],
    ) -> Dict[str, int]:
        assignments = {
            "events_created": 0,
            "events_linked": 0,
            "events_skipped": 0,
        }
        for article_id in article_ids:
            result = await self.event_service.assign_article(article_id, correlation_id=correlation_id)
            if result is None:
                assignments["events_skipped"] += 1
            elif result.created:
                assignments["events_created"] += 1
            else:
                assignments["events_linked"] += 1
        return assignments

    async def _process_items_stream(
        self,
        *,
        session: AsyncSession,
        repo: ArticleRepository,
        items: List[FeedItem],
        reader_id: str,
        profile: Optional[SourceProfile],
        correlation_id: Optional[str],
    ) -> AsyncGenerator[Dict[str, Any], None]:
        logger_ctx = logger.bind(reader_id=reader_id, correlation_id=correlation_id)
        # Stored items are skipped before their page is fetched; then the read transaction ends, so
        # no transaction stays open while pages are fetched ("idle in transaction" for minutes)
        known = await repo.known_items(items)
        # Koppen die veranderen (Story 14.32): the feed's headline of an article already stored
        if known:
            try:
                changes = await repo.record_title_changes(
                    [item for item in items if (item.guid or item.url) in known]
                )
                if changes["headline"]:
                    logger_ctx.info("headlines_changed", **changes)
            except SQLAlchemyError as exc:  # a headline is extra: never stop the poll for it
                await session.rollback()
                logger_ctx.warning("headline_check_failed", error=str(exc)[:200])
        await session.commit()
        cutoff = datetime.now(timezone.utc) - timedelta(hours=CURRENT_NEWS_HOURS)
        too_old = 0
        # robots.txt's Crawl-Delay (the profile's crawl_delay): when this poll last fetched a page
        last_page_fetch: Optional[float] = None
        headers = {"User-Agent": (profile.user_agent if profile and profile.user_agent else "News360Ingest/0.1")}
        if profile and profile.headers:
            headers.update(profile.headers)

        async with httpx.AsyncClient(
            timeout=20.0,
            headers=headers,
            follow_redirects=True,
        ) as client:
            for item in items:
                if (item.guid or item.url) in known:
                    yield {"status": "duplicates", "article_id": None}
                    continue

                # Only current news: a feed can list days or months of items (YouTube back to July)
                if _published_before(item.published_at, cutoff):
                    too_old += 1
                    continue

                # No news (cartoons, recipes, edition promos, ...): source_profiles.yaml
                skip_rule = profile.skip_rule(url=item.url, title=item.title) if profile else None
                if skip_rule:
                    logger_ctx.info(
                        "skipping_non_news_item",
                        rule=skip_rule,
                        title=item.title,
                        url=item.url,
                    )
                    continue
                if (item.guid or item.url) in self._too_short:
                    continue

                # The page this item fetched (its writers are read from it, Story 14.60)
                page_html: Optional[str] = None
                # Check if feed already provides full content (e.g., GeenStijl Atom feed);
                # a feed whose pages hold no text (YouTube) never has its page fetched
                full_text_from_feed = item.source_metadata.get("full_text_from_feed")
                feed_only = bool(profile and profile.parser == "rss_only")
                if full_text_from_feed and (feed_only or len(full_text_from_feed.strip()) > 100):
                    logger_ctx.info(
                        "using_full_text_from_feed",
                        url=item.url,
                        guid=item.guid,
                        text_length=len(full_text_from_feed),
                    )
                    # The feed's HTML gave the links in the text (feeds/geenstijl.py, …)
                    refs = [
                        ref
                        for ref in item.source_metadata.get("link_refs") or []
                        if isinstance(ref, dict) and ref.get("url")
                    ]
                    parsed = ArticleParseResult(
                        text=full_text_from_feed,
                        summary=full_text_from_feed[:320],
                        links=links_of_refs(refs),
                        link_refs=refs,
                    )
                else:
                    if profile and profile.crawl_delay and last_page_fetch is not None:
                        wait = profile.crawl_delay - (time.monotonic() - last_page_fetch)
                        if wait > 0:
                            await asyncio.sleep(wait)
                    last_page_fetch = time.monotonic()
                    try:
                        html = await fetch_article_html(
                            item.url,
                            profile=profile,
                            client=client,
                            logger=logger_ctx.bind(article_url=item.url),
                        )
                    except ArticleFetchError:
                        # Use RSS summary as fallback when full article fetch fails
                        if item.summary and len(item.summary.strip()) > 0:
                            logger_ctx.info(
                                "article_fetch_failed_using_rss_summary",
                                url=item.url,
                                guid=item.guid,
                                summary_length=len(item.summary),
                            )
                            # Create minimal parsed result with RSS summary
                            parsed = ArticleParseResult(text=item.summary, summary=item.summary[:320])
                        else:
                            logger_ctx.warning(
                                "article_fetch_failed_skip",
                                url=item.url,
                                guid=item.guid,
                                reason="no_rss_summary",
                            )
                            yield {"status": "fetch_failures", "article_id": None}
                            continue
                    else:
                        page_html = html
                        # Only parse HTML if fetch succeeded
                        try:
                            parsed = parse_article_html(
                                html,
                                url=item.url,
                                page_data=bool(profile and profile.parser == "page_data"),
                            )
                        except ArticleParseError:
                            # "page_data" reads the article like trafilatura does: no page dump
                            own_parser = profile and profile.parser not in (
                                "",
                                "trafilatura",
                                "page_data",
                            )
                            if own_parser:
                                fallback_text = naive_extract_text(html)
                                if fallback_text:
                                    summary = fallback_text[:320] or (item.summary or "")
                                    parsed = ArticleParseResult(text=fallback_text, summary=summary)
                                    logger_ctx.info(
                                        "article_parse_fallback",
                                        parser=profile.parser,
                                        url=item.url,
                                        guid=item.guid,
                                    )
                                else:
                                    logger_ctx.warning(
                                        "article_parse_failed_skip",
                                        url=item.url,
                                        guid=item.guid,
                                        reason="fallback_empty",
                                    )
                                    yield {"status": "parse_failures", "article_id": None}
                                    continue
                            elif item.summary and item.summary.strip():
                                # Like a failed fetch: the RSS summary instead of nothing
                                logger_ctx.info(
                                    "article_parse_failed_using_rss_summary",
                                    url=item.url,
                                    guid=item.guid,
                                    summary_length=len(item.summary),
                                )
                                parsed = ArticleParseResult(text=item.summary, summary=item.summary[:320])
                            else:
                                logger_ctx.warning(
                                    "article_parse_failed_skip",
                                    url=item.url,
                                    guid=item.guid,
                                )
                                yield {"status": "parse_failures", "article_id": None}
                                continue

                # Wie schreef het? (Story 14.60): the writers the page names, else the feed's
                # author; no page read -> the repository takes the feed's author
                if page_html:
                    parsed = replace(
                        parsed,
                        authors=extract_authors(
                            page_html,
                            url=item.url,
                            source_name=item.source_metadata.get("name"),
                            feed_author=item.source_metadata.get("author"),
                        ),
                    )

                # A page that shows only the start of the article without its lead (the Nederlands
                # Dagblad): the feed's lead goes before it (feeds/magazines.py, ``paywalled``)
                lead = item.source_metadata.get("lead_from_feed")
                if lead and parsed.text and lead[:60] not in parsed.text:
                    parsed = replace(parsed, text=f"{lead}\n{parsed.text}")

                # Too little text to be an article (a paywalled page, a quiz): source_profiles.yaml
                min_words = profile.min_words if profile else None
                if min_words and len((parsed.text or "").split()) < min_words:
                    self._too_short.add(item.guid or item.url)
                    logger_ctx.info(
                        "skipping_short_text",
                        words=len((parsed.text or "").split()),
                        min_words=min_words,
                        title=item.title,
                        url=item.url,
                    )
                    continue

                persistence = await repo.upsert_from_feed_item(item, parsed)
                if persistence.created:
                    logger_ctx.info(
                        "article_ingested",
                        article_id=persistence.article.id,
                        url=item.url,
                    )
                    yield {"status": "ingested", "article_id": persistence.article.id, "article": persistence.article}
                else:
                    yield {"status": "duplicates", "article_id": persistence.article.id, "article": None}

        # They are never stored, so every poll sees them again: one line per feed, not per item
        if too_old:
            logger_ctx.info("skipping_old_items", count=too_old, max_age_hours=CURRENT_NEWS_HOURS)

    def get_reader_info(self) -> Dict[str, Any]:
        """Get information about registered feed readers."""
        return {
            "readers": {
                reader_id: {
                    "id": reader.id,
                    "url": reader.feed_url,
                    "source_metadata": reader.source_metadata
                }
                for reader_id, reader in self.readers.items()
            },
            "total_count": len(self.readers)
        }

    async def test_readers(self) -> Dict[str, Any]:
        """Test all registered readers without full polling (for health checks)."""
        results = {}

        for reader_id, reader in self.readers.items():
            try:
                # Reader is ready to use without context manager
                # HTTP client will be lazily initialized on first use
                results[reader_id] = {"status": "ok", "url": reader.feed_url}
            except Exception as e:
                results[reader_id] = {"status": "error", "error": str(e), "url": reader.feed_url}

        return results


# Global service instance
_ingest_service: IngestService = None


def get_ingest_service() -> IngestService:
    """Get the global ingest service instance (singleton pattern)."""
    global _ingest_service
    if _ingest_service is None:
        _ingest_service = IngestService()
    return _ingest_service
