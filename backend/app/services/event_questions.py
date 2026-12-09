"""The questions an analysis leaves open (Story 14.53, "Doorzoeken in rondes"). No AI.

The newest analysis of a news item already names what is open: a party that does not speak
(``coverage_gaps`` with kind stem), context no article gives (kind context), a claim without
support (``unsubstantiated_claims``) and a contradiction between outlets (``contradictions``).
``sync`` writes them to ``event_questions``: a question a later analysis words a little
differently is the same row (``same_question``), one the later analysis no longer has is
answered when something was found for it, and gone when nobody looked.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.logging import get_logger
from backend.app.db.models import EventQuestion
from backend.app.db.session import get_sessionmaker

logger = get_logger(__name__)

KINDS = ("stem", "bewering", "context", "tegenspraak")
# The order questions are looked up in (the plan): a claim of someone with a name, a party the
# news is about that does not speak, a contradiction, the rest
PRIORITY_NAMED_CLAIM = 40
PRIORITY_VOICE = 30
PRIORITY_CONTRADICTION = 20
PRIORITY_REST = 10
# Two wordings are the same question when they share this share of their words
SAME_MIN = 0.6
WORD = re.compile(r"[^\W\d_]{4,}", re.UNICODE)
# An outlet "says" its own headline: that is no named person
OUTLET_WORDS = ("kop", "redactie", "artikel", "krant", "omroep")
NAME = re.compile(r"\b[A-Z][\w'’-]+(?:\s+(?:van|de|der|den|ter|ten|el|al|bin)\b)*\s+[A-Z][\w'’-]+")


@dataclass(frozen=True, slots=True)
class Question:
    kind: str
    question: str
    priority: int
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        digest = hashlib.sha1(  # noqa: S324 - a key, not a secret
            f"{self.kind}|{' '.join(sorted(words(self.question)))}".encode()
        ).hexdigest()
        return f"{self.kind}:{digest[:40]}"


def words(value: str) -> set[str]:
    return {match.group(0).lower() for match in WORD.finditer(value or "")}


def same_question(one: str, other: str) -> bool:
    """Whether two wordings ask the same (the share of shared words of the shorter one)."""

    a, b = words(one), words(other)
    if not a or not b:
        return one.strip().lower() == other.strip().lower()
    return len(a & b) / min(len(a), len(b)) >= SAME_MIN


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def named(by: str) -> bool:
    """Whether a claim comes from someone with a name (not from an outlet's own headline)."""

    if not by or any(word in by.lower() for word in OUTLET_WORDS):
        return False
    return NAME.search(by) is not None


def questions_of(insight: Any) -> list[Question]:
    """The open questions of one analysis (a row or mapping with ``coverage_gaps``,
    ``unsubstantiated_claims`` and ``contradictions``)."""

    get = insight.get if isinstance(insight, dict) else lambda key: getattr(insight, key, None)
    found: list[Question] = []
    for gap in _list(get("coverage_gaps")):
        if not isinstance(gap, dict):
            continue
        perspective = _text(gap.get("perspective"))
        if not perspective:
            continue
        kind = "context" if _text(gap.get("kind")).lower() == "context" else "stem"
        found.append(
            Question(
                kind,
                perspective,
                PRIORITY_VOICE if kind == "stem" else PRIORITY_REST,
                {
                    "description": _text(gap.get("description")),
                    "potential_sources": [
                        _text(item) for item in _list(gap.get("potential_sources")) if _text(item)
                    ][:5],
                },
            )
        )
    for claim in _list(get("unsubstantiated_claims")):
        if not isinstance(claim, dict):
            continue
        wording = _text(claim.get("claim"))
        if not wording:
            continue
        by = _text(claim.get("source_in_article"))
        found.append(
            Question(
                "bewering",
                wording,
                PRIORITY_NAMED_CLAIM if named(by) else PRIORITY_REST,
                {
                    "by": by,
                    "article_url": _text(claim.get("article_url")),
                    "questions": [
                        _text(item)
                        for item in _list(claim.get("critical_questions"))
                        if _text(item)
                    ][:3],
                },
            )
        )
    for contradiction in _list(get("contradictions")):
        if not isinstance(contradiction, dict):
            continue
        topic = _text(contradiction.get("topic"))
        if not topic:
            continue
        sides = [
            _text((contradiction.get(side) or {}).get("summary"))
            for side in ("claim_a", "claim_b")
            if isinstance(contradiction.get(side), dict)
        ]
        found.append(
            Question(
                "tegenspraak", topic, PRIORITY_CONTRADICTION, {"sides": [s for s in sides if s]}
            )
        )
    unique: list[Question] = []
    for question in found:
        if not any(
            question.kind == other.kind and same_question(question.question, other.question)
            for other in unique
        ):
            unique.append(question)
    return unique


@dataclass(slots=True)
class SyncResult:
    new: int = 0
    kept: int = 0
    answered: int = 0
    dropped: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "new": self.new,
            "kept": self.kept,
            "answered": self.answered,
            "dropped": self.dropped,
        }


def plan_sync(
    existing: Sequence[Any], current: Sequence[Question]
) -> tuple[list[Question], list[Any], list[Any]]:
    """What a new analysis changes: the questions to add, the rows that are answered (something
    was found, and the analysis no longer asks) and the rows to drop (never looked up, no longer
    asked). ``existing`` rows have ``kind``, ``question`` and ``status``."""

    matched: set[int] = set()
    new: list[Question] = []
    for question in current:
        hit = next(
            (
                index
                for index, row in enumerate(existing)
                if index not in matched
                and row.kind == question.kind
                and same_question(row.question, question.question)
            ),
            None,
        )
        if hit is None:
            new.append(question)
        else:
            matched.add(hit)
    answered: list[Any] = []
    dropped: list[Any] = []
    for index, row in enumerate(existing):
        if index in matched:
            continue
        if row.status == "gevonden":
            answered.append(row)
        elif row.status == "open":
            dropped.append(row)
    return new, answered, dropped


class EventQuestionService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession] | None = None) -> None:
        self._session_factory = session_factory

    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._session_factory or get_sessionmaker()

    async def sync(self, event_id: int) -> dict[str, int]:
        """Bring the questions of one news item in line with its newest analysis."""

        result = SyncResult()
        async with self._sessions()() as session:
            insight = (
                (
                    await session.execute(
                        text(
                            "SELECT coverage_gaps, unsubstantiated_claims, contradictions FROM"
                            " llm_insights WHERE event_id = :id ORDER BY generated_at DESC LIMIT 1"
                        ),
                        {"id": event_id},
                    )
                )
                .mappings()
                .first()
            )
            if insight is None:
                return result.as_dict()
            current = questions_of(dict(insight))
            existing = (
                (
                    await session.execute(
                        select(EventQuestion).where(EventQuestion.event_id == event_id)
                    )
                )
                .scalars()
                .all()
            )
            new, answered, dropped = plan_sync(existing, current)
            keys = {row.key for row in existing}
            for question in new:
                if question.key in keys:
                    continue
                keys.add(question.key)
                session.add(
                    EventQuestion(
                        event_id=event_id,
                        kind=question.kind,
                        key=question.key,
                        question=question.question[:2000],
                        details=question.details,
                        priority=question.priority,
                    )
                )
                result.new += 1
            for row in answered:
                row.status = "beantwoord"
                result.answered += 1
            for row in dropped:
                await session.delete(row)
                result.dropped += 1
            result.kept = len(existing) - len(answered) - len(dropped)
            await session.commit()
        return result.as_dict()

    async def open_questions(self, event_id: int, limit: int) -> list[EventQuestion]:
        async with self._sessions()() as session:
            rows = (
                (
                    await session.execute(
                        select(EventQuestion)
                        .where(EventQuestion.event_id == event_id, EventQuestion.status == "open")
                        .order_by(EventQuestion.priority.desc(), EventQuestion.id)
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
        return list(rows)

    async def record(
        self,
        question_id: int,
        *,
        round_number: int,
        routes: list[dict[str, Any]],
        found: list[dict[str, Any]],
    ) -> None:
        """Note what looking a question up gave: found, or searched and nothing."""

        async with self._sessions()() as session:
            row = await session.get(EventQuestion, question_id)
            if row is None:
                return
            row.round = round_number
            row.routes = [*(row.routes or []), *routes]
            row.found = [*(row.found or []), *found]
            row.status = "gevonden" if row.found else "niets"
            row.searched_at = datetime.now(timezone.utc)
            await session.commit()

    async def counts(self, event_id: int) -> dict[str, int]:
        async with self._sessions()() as session:
            rows = await session.execute(
                text(
                    "SELECT status, count(*) FROM event_questions WHERE event_id = :id GROUP BY 1"
                ),
                {"id": event_id},
            )
            return {status: count for status, count in rows}


_service: EventQuestionService | None = None


def get_event_question_service() -> EventQuestionService:
    global _service
    if _service is None:
        _service = EventQuestionService()
    return _service
