"""Zoek verder (Story 14.53): one more research round for one news item, on request.

A paying user or the admin asks it in the app (``request_research``, migration 037): a row in
``research_requests``, in Supabase, which signals the backend (``pg_notify('research_request')``).
The job "Research Requests" claims it and runs one round (``ResearchRoundsService.run_round``);
what the round finds stands with the questions of the news (``event_questions``, published), so
every reader sees it at once. The request row notes how many questions were looked up and how
many got a find. Goes on during the pause: someone asks with a button.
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
class ResearchRequestJob:
    id: int
    event_id: int


# A round on request runs at this level: every free route, and a new analysis when it added a source
REQUEST_LEVEL = "normaal"


async def _default_find(event_id: int, *, correlation_id: str | None = None) -> dict[str, Any]:
    from .research_rounds import get_research_rounds_service

    return await get_research_rounds_service().run_round(
        event_id, level=REQUEST_LEVEL, reason="request", correlation_id=correlation_id
    )


class ResearchRequestService:
    """Runs the research rounds requested in the app, one at a time."""

    def __init__(
        self,
        *,
        queue_session_factory: async_sessionmaker[AsyncSession] | None = None,
        find: Find | None = None,
    ) -> None:
        # The queue (research_requests) is the website's: in Supabase (Story INFRA-2)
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
                        text("select to_regclass('public.research_requests') is not null")
                    )
                ).scalar()
            )

    async def fail_stale(self) -> int:
        async with self._queue_sessions()() as session:
            result = await session.execute(
                text(
                    "update research_requests set status = 'fout', status_reason = 'afgebroken', "
                    "finished_at = now(), updated_at = now() where status = 'bezig' "
                    "and started_at < now() - make_interval(mins => :minutes)"
                ),
                {"minutes": STALE_MINUTES},
            )
            await session.commit()
            return int(result.rowcount or 0)

    async def claim(self) -> ResearchRequestJob | None:
        """The oldest queued request, marked as running (safe with more than one process)."""

        async with self._queue_sessions()() as session:
            row = (
                await session.execute(
                    text(
                        """
                        update research_requests
                        set status = 'bezig', started_at = now(), updated_at = now()
                        where id = (
                            select id from research_requests where status = 'wachtrij'
                            order by created_at limit 1 for update skip locked
                        )
                        returning id, event_id
                        """
                    )
                )
            ).first()
            await session.commit()
        return ResearchRequestJob(id=row.id, event_id=row.event_id) if row else None

    async def _finish(
        self, job_id: int, status: str, reason: str | None, questions: int | None, found: int | None
    ) -> None:
        async with self._queue_sessions()() as session:
            await session.execute(
                text(
                    "update research_requests set status = :status, status_reason = :reason, "
                    "questions = :questions, found = :found, finished_at = now(), updated_at = now() "
                    "where id = :id"
                ),
                {
                    "id": job_id,
                    "status": status,
                    "reason": reason,
                    "questions": questions,
                    "found": found,
                },
            )
            await session.commit()

    async def run_one(self, job: ResearchRequestJob, run_logger: Any) -> str:
        """Run one requested round: 'done' or 'failed'. Never raises."""

        started = time.monotonic()
        try:
            result = await self._find(job.event_id, correlation_id=f"research-request-{job.id}")
        except Exception as exc:  # noqa: BLE001 - the reader sees that it failed, the job goes on
            reason = (str(exc) or type(exc).__name__)[:300]
            await self._finish(job.id, "fout", reason, None, None)
            run_logger.error("research_request_failed", request_id=job.id, error=reason)
            return "failed"
        if result.get("skipped"):
            await self._finish(job.id, "fout", str(result["skipped"]), None, None)
            return "failed"
        questions = len(result.get("questions") or [])
        found = int(result.get("found") or 0)
        await self._finish(job.id, "klaar", result.get("stopped"), questions, found)
        run_logger.info(
            "research_request_done",
            request_id=job.id,
            event_id=job.event_id,
            questions=questions,
            found=found,
            reanalysed=result.get("reanalysed"),
            ms=int((time.monotonic() - started) * 1000),
        )
        return "done"

    async def run_pending(self, *, limit: int, correlation_id: str | None = None) -> dict[str, Any]:
        """Run up to ``limit`` queued requests. Never raises for one failed request."""

        run_logger = logger.bind(
            correlation_id=correlation_id or str(uuid.uuid4()), job="research_requests"
        )
        stats: dict[str, Any] = {"ran": 0, "done": 0, "failed": 0}
        if not self._table_ready:
            if not await self.table_ready():
                return {**stats, "skipped": "migratie 037 is nog niet gedraaid"}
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


_service: ResearchRequestService | None = None


def get_research_request_service() -> ResearchRequestService:
    global _service
    if _service is None:
        _service = ResearchRequestService()
    return _service


__all__ = ["ResearchRequestJob", "ResearchRequestService", "get_research_request_service"]
