"""Vind meer op X (Story 14.50): the search for posts about one news item, on request.

The search (``PostFinder.find``: Google, Bluesky and Mastodon, one LLM step) takes minutes, so it
never runs by itself. A paying user or the admin starts it for one news item in the app
(``request_post_search``, migration 032): a row in ``post_searches``, in Supabase, which signals
the backend (``pg_notify('post_search')``). The job "Post Searches" claims it and runs the search;
what it keeps is stored with the news in the local database and published to Supabase from there,
so every reader sees it at once (owner 2026-12-08). The request row notes what was found.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.supabase import get_frontend_sessionmaker

logger = structlog.get_logger(__name__)

# A request that has been running this long died with its process: it is marked as failed and
# the button shows again
STALE_MINUTES = 40
STALE_CHECK_SECONDS = 60

Find = Callable[..., Awaitable[dict[str, Any]]]


@dataclass(slots=True)
class PostSearchJob:
    id: int
    event_id: int


async def _default_find(event_id: int, *, correlation_id: str | None = None) -> dict[str, Any]:
    from .x_sources import get_post_finder

    return await get_post_finder().find(event_id, correlation_id=correlation_id)


class PostSearchRequestService:
    """Runs the searches for posts requested in the app, one at a time."""

    def __init__(
        self,
        *,
        queue_session_factory: async_sessionmaker[AsyncSession] | None = None,
        find: Find | None = None,
    ) -> None:
        # The queue (post_searches) is the website's: in Supabase (Story INFRA-2)
        self._queue_session_factory = queue_session_factory
        self._find = find or _default_find
        self._table_ready = False
        self._stale_checked_at = float("-inf")

    def _queue_sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._queue_session_factory or get_frontend_sessionmaker()

    async def table_ready(self) -> bool:
        async with self._queue_sessions()() as session:
            return bool(
                (
                    await session.execute(
                        text("select to_regclass('public.post_searches') is not null")
                    )
                ).scalar()
            )

    async def fail_stale(self) -> int:
        async with self._queue_sessions()() as session:
            result = await session.execute(
                text(
                    "update post_searches set status = 'fout', status_reason = 'afgebroken', "
                    "finished_at = now(), updated_at = now() where status = 'bezig' "
                    "and started_at < now() - make_interval(mins => :minutes)"
                ),
                {"minutes": STALE_MINUTES},
            )
            await session.commit()
            return int(result.rowcount or 0)

    async def claim(self) -> PostSearchJob | None:
        """The oldest queued request, marked as running (safe with more than one process)."""

        async with self._queue_sessions()() as session:
            row = (
                await session.execute(
                    text(
                        """
                        update post_searches
                        set status = 'bezig', started_at = now(), updated_at = now()
                        where id = (
                            select id from post_searches where status = 'wachtrij'
                            order by created_at limit 1 for update skip locked
                        )
                        returning id, event_id
                        """
                    )
                )
            ).first()
            await session.commit()
        return PostSearchJob(id=row.id, event_id=row.event_id) if row else None

    async def _finish(
        self, job_id: int, status: str, reason: str | None, found: int | None, kept: int | None
    ) -> None:
        async with self._queue_sessions()() as session:
            await session.execute(
                text(
                    "update post_searches set status = :status, status_reason = :reason, "
                    "found = :found, kept = :kept, finished_at = now(), updated_at = now() "
                    "where id = :id"
                ),
                {"id": job_id, "status": status, "reason": reason, "found": found, "kept": kept},
            )
            await session.commit()

    async def run_one(self, job: PostSearchJob, run_logger: Any) -> str:
        """Run one requested search: 'done' or 'failed'. Never raises."""

        started = time.monotonic()
        try:
            result = await self._find(job.event_id, correlation_id=f"post-search-{job.id}")
        except Exception as exc:  # noqa: BLE001 - the reader sees that it failed, the job goes on
            reason = (str(exc) or type(exc).__name__)[:300]
            await self._finish(job.id, "fout", reason, None, None)
            run_logger.error("post_search_request_failed", request_id=job.id, error=reason)
            return "failed"
        found = int(result.get("found") or 0)
        stored = int(result.get("stored") or 0)
        await self._finish(job.id, "klaar", None, found, stored)
        run_logger.info(
            "post_search_request_done",
            request_id=job.id,
            event_id=job.event_id,
            found=found,
            kept=stored,
            paid=result.get("paid"),
            ms=int((time.monotonic() - started) * 1000),
        )
        return "done"

    async def run_pending(self, *, limit: int, correlation_id: str | None = None) -> dict[str, Any]:
        """Run up to ``limit`` queued requests. Never raises for one failed request."""

        run_logger = logger.bind(
            correlation_id=correlation_id or str(uuid.uuid4()), job="post_searches"
        )
        stats: dict[str, Any] = {"ran": 0, "done": 0, "failed": 0}
        if not self._table_ready:
            if not await self.table_ready():
                return {**stats, "skipped": "migratie 032 is nog niet gedraaid"}
            self._table_ready = True
        stats["stale"] = 0
        if time.monotonic() - self._stale_checked_at >= STALE_CHECK_SECONDS:
            self._stale_checked_at = time.monotonic()
            stats["stale"] = await self.fail_stale()
        for _ in range(limit):
            job = await self.claim()
            if job is None:
                break
            stats["ran"] += 1
            stats[await self.run_one(job, run_logger)] += 1
        return stats


_service: PostSearchRequestService | None = None


def get_post_search_request_service() -> PostSearchRequestService:
    global _service
    if _service is None:
        _service = PostSearchRequestService()
    return _service


__all__ = ["PostSearchJob", "PostSearchRequestService", "get_post_search_request_service"]
