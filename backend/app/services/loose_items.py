"""Nog niet in de krant (Story 14.52): news no newspaper brings, with two independent sources.

No AI. A news item counts when

1. it has no article of a newspaper or news site, big or small (owner 2026-12-10: "ik wil geen
   onderscheid in grote of kleine kranten"; until then only the main sources counted as the
   papers, so an item at De Dagelijkse Standaard and NieuwRechts stood here),
2. two independent other sources that count are about it: a talk show, a sender of press
   releases, the writer of a post (``counts_loose`` in the source list), and
3. its oldest piece is at least ``loose_wait_hours`` old (the papers get that time) and at
   most ``MAX_AGE`` old,
4. no paper brings the same news in another item (``covered_elsewhere``), nor is it the
   smaller of two such items with the same news, and
5. it has an analysis (its title; without one the headline of one source would stand there).

Independent means another family. All government senders are one family (the OM and the Politie
post the same release, Defensie and the Rijksoverheid too: 17 false pairs in five days). Titles
of one publisher are one family (the propaganda model's owner). Articles that are the same text
(Zelfde tekst, Story 14.27) are one. A talk show is its own family, and so is the writer of a
post. Kamervragen do not count: they cite an article of the item.

``events.loose_since`` is set when the rule first holds and cleared when a paper joins or
the switch ``loose_items`` is off; ``events.loose_sources`` names who brings it. Runs in the
exploration refresh, after a change of the switch and from ``POST /admin/trigger/loose-items``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.logging import get_logger
from backend.app.db.session import get_sessionmaker

logger = get_logger(__name__)

MAX_AGE = timedelta(days=7)
MIN_FAMILIES = 2
MAX_NAMES = 4
# A paper wrote about it in another item: an article this much alike (tf-idf, as the press
# releases of Story 14.40), from a day before to three days after
ELSEWHERE_MIN = 0.30
# Or less alike in words but the same in meaning (both at once, for one pair of articles). A short
# piece about big news scores low in words (the cabinet crisis of 16 November: 0.20 to 0.25);
# the embedding alone says too little (0.80 and more for other news about asylum).
ELSEWHERE_NEAR_MIN = 0.20
ELSEWHERE_NEAR_EMBEDDING = 0.75
# Or still less alike in words, but then at this many papers at once: big news that a short
# piece only touches (GeenStijl's four lines on the cabinet crisis: 0.16 to 0.20 at four papers)
ELSEWHERE_MANY_MIN = 0.15
ELSEWHERE_MANY_OUTLETS = 3
ELSEWHERE_BEFORE = timedelta(days=1)
ELSEWHERE_AFTER = timedelta(days=3)
GOVERNMENT = "overheid"


@dataclass(frozen=True, slots=True)
class Piece:
    """One thing about a news item: an article, a talk show piece, a press release, a post."""

    family: str
    name: str
    when: datetime | None
    counts: bool = True
    # An article of a newspaper or news site: with one the item is ordinary news
    paper: bool = False


@dataclass(frozen=True, slots=True)
class Verdict:
    loose: bool
    sources: tuple[str, ...] = ()
    reason: str = ""


def judge(pieces: Sequence[Piece], *, now: datetime, wait: timedelta) -> Verdict:
    """Whether the pieces of one news item make it "Nog niet in de krant"."""

    if any(piece.paper for piece in pieces):
        return Verdict(False, reason="in_de_krant")
    counting = [piece for piece in pieces if piece.counts and piece.when is not None]
    families = {piece.family for piece in counting}
    if len(families) < MIN_FAMILIES:
        return Verdict(False, reason="een_bron")
    oldest = min(piece.when for piece in counting)  # type: ignore[type-var]
    if now - oldest < wait:
        return Verdict(False, reason="te_vers")
    if now - oldest > MAX_AGE:
        return Verdict(False, reason="te_oud")
    names: list[str] = []
    seen: set[str] = set()
    for piece in sorted(counting, key=lambda piece: piece.when):  # type: ignore[arg-type,return-value]
        if piece.family in seen or piece.name in names:
            continue
        seen.add(piece.family)
        names.append(piece.name)
    return Verdict(True, tuple(names[:MAX_NAMES]))


def same_news(words: float, meaning: float) -> bool:
    """Whether an article of a paper brings the news of a piece: alike in words (tf-idf),
    or a little less alike in words and the same in meaning (the cosine of the embeddings)."""

    if words >= ELSEWHERE_MIN:
        return True
    return words >= ELSEWHERE_NEAR_MIN and meaning >= ELSEWHERE_NEAR_EMBEDDING


def article_family(
    outlet: str, *, talkshow: bool, publisher: str | None, copy_group: Any | None
) -> str:
    """The family of an article: the text it copies, else its programme or its publisher."""

    if copy_group is not None:
        return f"tekst:{copy_group}"
    if talkshow:
        return f"talkshow:{outlet.lower()}"
    return f"uitgever:{publisher.lower()}" if publisher else f"outlet:{outlet.lower()}"


# The Dutch articles of the candidates (a foreign article never makes news Dutch news)
ARTICLES_SQL = """
SELECT ea.event_id, a.source_name, a.published_at,
       coalesce(a.source_metadata->>'media_type', '') = 'talkshow' AS talkshow,
       ea.scoring_breakdown::jsonb->'copy'->>'group' AS copy_group
FROM event_articles ea JOIN articles a ON a.id = ea.article_id
WHERE ea.event_id = ANY(:ids) AND NOT a.is_international
  -- a press release as a source (Story 14.56) counts once, as its document (DOCUMENTS_SQL)
  AND coalesce(a.source_metadata->>'media_type', '') <> 'persbericht'
"""

DOCUMENTS_SQL = """
SELECT d.event_id, d.source, d.published_at, d.location, d.details, p.publisher
FROM event_documents d LEFT JOIN press_releases p ON p.url = d.url
WHERE d.event_id = ANY(:ids) AND d.source = ANY(:sources)
"""

CANDIDATES_SQL = """
SELECT e.id, e.loose_since FROM events e
WHERE e.archived_at IS NULL AND (e.first_seen_at >= :since OR e.loose_since IS NOT NULL)
"""


class LooseItemsService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession] | None = None) -> None:
        self._session_factory = session_factory
        self.last_run: dict[str, Any] | None = None
        # Item -> the item with the same news that stands for both (set by ``covered_elsewhere``)
        self.doubles: dict[int, int] = {}

    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._session_factory or get_sessionmaker()

    async def _settings(self) -> tuple[bool, timedelta]:
        from backend.app.core import settings_registry

        on = bool(await settings_registry.read("loose_items"))
        hours = float(await settings_registry.read("loose_wait_hours"))
        return on, timedelta(hours=hours)

    async def _publishers(self, session: AsyncSession, outlets: Iterable[str]) -> dict[str, str]:
        from backend.app.services.copy_detection import PUBLISHERS_SQL

        names = sorted({outlet.lower() for outlet in outlets if outlet})
        if not names:
            return {}
        try:
            rows = (await session.execute(text(PUBLISHERS_SQL), {"names": names})).mappings().all()
        except Exception as exc:  # noqa: BLE001 - no propaganda model tables: every outlet its own
            await session.rollback()
            logger.debug("loose_items_publishers_unavailable", error=str(exc)[:200])
            return {}
        return {row["name"]: row["publisher"] for row in rows}

    async def pieces(
        self, session: AsyncSession, event_ids: Sequence[int]
    ) -> dict[int, list[Piece]]:
        """Everything that is about each news item, with its family."""

        from backend.app.services.release_sites import SITE_BY_KEY
        from backend.app.services.social_posts import PLATFORM_NAMES, POST_SOURCES
        from backend.app.services.source_list import SourceListService

        result: dict[int, list[Piece]] = {event_id: [] for event_id in event_ids}
        if not event_ids:
            return result
        source_list = SourceListService(self._session_factory)
        senders = await source_list.switches("persbericht")
        platforms = await source_list.switches("platform")
        shows = await source_list.switches("talkshow")
        show_names = await self._show_names()

        articles = (
            (await session.execute(text(ARTICLES_SQL), {"ids": list(event_ids)})).mappings().all()
        )
        publishers = await self._publishers(session, (row["source_name"] for row in articles))
        for row in articles:
            outlet = row["source_name"] or ""
            if row["talkshow"]:
                show_id = show_names.get(outlet.lower())
                counts = shows.get(show_id, {}).get("counts_loose", True) if show_id else True
            else:
                counts = False
            result[row["event_id"]].append(
                Piece(
                    article_family(
                        outlet,
                        talkshow=row["talkshow"],
                        publisher=publishers.get(outlet.lower()),
                        copy_group=row["copy_group"],
                    ),
                    outlet,
                    row["published_at"],
                    counts=counts,
                    paper=not row["talkshow"],
                )
            )

        documents = (
            (
                await session.execute(
                    text(DOCUMENTS_SQL),
                    {"ids": list(event_ids), "sources": ["persbericht", *POST_SOURCES]},
                )
            )
            .mappings()
            .all()
        )
        for row in documents:
            if row["source"] == "persbericht":
                sender = row["publisher"] or ""
                site = SITE_BY_KEY.get(sender)
                result[row["event_id"]].append(
                    Piece(
                        GOVERNMENT,
                        site.name if site else (row["location"] or "Persbericht"),
                        row["published_at"],
                        counts=senders.get(sender, {}).get("counts_loose", True),
                    )
                )
                continue
            post = (row["details"] or {}).get("post") or {}
            handle = str(post.get("handle") or post.get("name") or "").lower()
            if not handle:
                continue
            platform = PLATFORM_NAMES.get(row["source"], row["source"])
            result[row["event_id"]].append(
                Piece(
                    f"bericht:{row['source']}:{handle}",
                    f"{post.get('name') or handle} op {platform}",
                    row["published_at"],
                    counts=platforms.get(row["source"], {}).get("counts_loose", True),
                )
            )
        return result

    async def covered_elsewhere(
        self, session: AsyncSession, event_ids: Sequence[int], papers: Sequence[str]
    ) -> dict[int, float]:
        """The items a paper did write about, in another news item: an article of a newspaper
        or news site from a day before to three days after the item's first article is about the
        same (tf-idf of title and text, the measure of Story 14.40, ``ELSEWHERE_MIN`` or more, or
        ``ELSEWHERE_NEAR_MIN`` with an embedding of ``ELSEWHERE_NEAR_EMBEDDING`` or more, or
        ``ELSEWHERE_MANY_MIN`` with that embedding at ``ELSEWHERE_MANY_OUTLETS`` papers). The
        same news sometimes stands in two items; without this check the second one would count
        as "not in the papers". Returns item -> its best score."""

        from backend.app.services.press_releases import (
            TOPIC_CORPUS_DAYS,
            TOPIC_MIN_CORPUS,
            TOPIC_TEXT_CHARS,
            topic_text,
            topic_vectorizer,
        )

        if not event_ids or not papers:
            return {}
        own = (
            await session.execute(
                text(
                    "SELECT ea.event_id, a.title, left(a.content, :chars) AS content,"
                    " a.published_at, a.embedding"
                    " FROM event_articles ea JOIN articles a ON a.id = ea.article_id"
                    " WHERE ea.event_id = ANY(:ids) AND NOT a.is_international"
                    " AND a.published_at IS NOT NULL"
                ),
                {"ids": list(event_ids), "chars": TOPIC_TEXT_CHARS},
            )
        ).all()
        if not own:
            return {}
        first = min(row.published_at for row in own)
        last = max(row.published_at for row in own)
        corpus = (
            await session.execute(
                text(
                    "SELECT a.title, left(a.content, :chars) AS content, a.published_at,"
                    " a.source_name, a.embedding FROM articles a WHERE NOT a.is_international"
                    " AND a.published_at >= :start AND a.published_at < :end"
                    " AND length(a.content) > 200"
                ),
                {
                    "chars": TOPIC_TEXT_CHARS,
                    "start": first - timedelta(days=TOPIC_CORPUS_DAYS),
                    "end": last + ELSEWHERE_AFTER,
                },
            )
        ).all()
        mains = [row for row in corpus if row.source_name in set(papers)]
        if len(corpus) < TOPIC_MIN_CORPUS or not mains:
            return {}

        def scores() -> Any:
            vectorizer = topic_vectorizer().fit([topic_text(r.title, r.content) for r in corpus])
            theirs = vectorizer.transform([topic_text(r.title, r.content) for r in mains])
            mine = vectorizer.transform([topic_text(r.title, r.content) for r in own])
            return (mine @ theirs.T).toarray(), (mine @ mine.T).toarray()

        import asyncio

        matrix, among = await asyncio.to_thread(scores)
        # The same news in two of these items (Máxima's rank stood in two): the smaller one, or
        # the newer of two alike, is a double of the other
        size: dict[int, int] = {}
        for article in own:
            size[article.event_id] = size.get(article.event_id, 0) + 1
        self.doubles = {}
        for i, one in enumerate(own):
            for j, other in enumerate(own):
                # Strict, alike in words and in meaning: two pieces of one outlet share its
                # wording (0.33 for a royal and a TV family), two asylum stories their subject
                if (
                    one.event_id == other.event_id
                    or among[i][j] < ELSEWHERE_MIN
                    or _cosine(one.embedding, other.embedding) < ELSEWHERE_NEAR_EMBEDDING
                ):
                    continue
                keep, drop = sorted(
                    (one.event_id, other.event_id), key=lambda event_id: (-size[event_id], event_id)
                )
                self.doubles[drop] = keep
        best: dict[int, float] = {}
        near: dict[int, dict[str, float]] = {}
        for row, article in zip(matrix, own, strict=True):
            for score, main in zip(row, mains, strict=True):
                if score < ELSEWHERE_MANY_MIN:
                    continue
                if not (
                    article.published_at - ELSEWHERE_BEFORE
                    <= main.published_at
                    < article.published_at + ELSEWHERE_AFTER
                ):
                    continue
                meaning = _cosine(article.embedding, main.embedding)
                if meaning >= ELSEWHERE_NEAR_EMBEDDING:
                    outlets = near.setdefault(article.event_id, {})
                    outlets[main.source_name] = max(outlets.get(main.source_name, 0.0), score)
                if not same_news(float(score), meaning):
                    continue
                if score > best.get(article.event_id, 0.0):
                    best[article.event_id] = round(float(score), 3)
        for event_id, outlets in near.items():
            if event_id not in best and len(outlets) >= ELSEWHERE_MANY_OUTLETS:
                best[event_id] = round(float(max(outlets.values())), 3)
        return best

    async def _papers(self, session: AsyncSession) -> list[str]:
        """Every newspaper and news site that is read, main source or not."""

        rows = await session.execute(text("SELECT display_name FROM news_sources WHERE enabled"))
        return [row[0] for row in rows]

    async def _show_names(self) -> dict[str, str]:
        """Programme name (lower case) -> its id in talkshows.yaml."""

        try:
            from backend.app.feeds.talkshows import load_talkshows

            return {show.name.lower(): show.id for show in load_talkshows()}
        except Exception:  # noqa: BLE001 - a broken yaml: every programme counts
            return {}

    async def refresh(
        self,
        event_ids: Sequence[int] | None = None,
        *,
        dry_run: bool = False,
        assume_on: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Set or clear ``loose_since`` of the given news items, or of every active one of the
        last days. Returns counts and the items that count now. ``assume_on`` (with ``dry_run``)
        shows what the switch would give; ``now`` is for measuring a past moment."""

        now = now or datetime.now(timezone.utc)
        on, wait = await self._settings()
        on = on or (assume_on and dry_run)
        async with self._sessions()() as session:
            if event_ids is None:
                rows = (await session.execute(text(CANDIDATES_SQL), {"since": now - MAX_AGE})).all()
            else:
                rows = (
                    await session.execute(
                        text("SELECT id, loose_since FROM events WHERE id = ANY(:ids)"),
                        {"ids": list(event_ids)},
                    )
                ).all()
            current = {row.id: row.loose_since for row in rows}
            pieces = await self.pieces(session, list(current)) if on else {}
            stats = {
                "checked": len(current),
                "loose": 0,
                "set": 0,
                "cleared": 0,
                "elsewhere": 0,
                "on": on,
            }
            items: list[dict[str, Any]] = []
            verdicts = {
                event_id: (
                    judge(pieces.get(event_id, []), now=now, wait=wait) if on else Verdict(False)
                )
                for event_id in current
            }
            elsewhere = await self.covered_elsewhere(
                session,
                [event_id for event_id, verdict in verdicts.items() if verdict.loose],
                await self._papers(session),
            )
            stats["elsewhere"] = len(elsewhere)
            doubles = dict(self.doubles)
            # Without an analysis the card would carry the headline of one source as its title
            analysed = {
                row[0]
                for row in await session.execute(
                    text("SELECT DISTINCT event_id FROM llm_insights WHERE event_id = ANY(:ids)"),
                    {"ids": [i for i, verdict in verdicts.items() if verdict.loose]},
                )
            }
            # A double gives way only to an item that itself counts
            keepers = {
                event_id
                for event_id, verdict in verdicts.items()
                if verdict.loose
                and event_id not in elsewhere
                and event_id in analysed
                and event_id not in doubles
            }
            for event_id, since in current.items():
                verdict = verdicts[event_id]
                if event_id in elsewhere:
                    verdict = Verdict(False, reason="elders_in_de_krant")
                elif verdict.loose and event_id not in analysed:
                    verdict = Verdict(False, reason="geen_analyse")
                elif verdict.loose and doubles.get(event_id) in keepers:
                    verdict = Verdict(False, reason="dubbel")
                if verdict.loose:
                    stats["loose"] += 1
                    items.append({"event_id": event_id, "sources": list(verdict.sources)})
                    if since is None:
                        stats["set"] += 1
                    if not dry_run:
                        await session.execute(
                            text(
                                "UPDATE events SET loose_since = coalesce(loose_since, :now),"
                                " loose_sources = cast(:sources AS jsonb) WHERE id = :id AND"
                                " (loose_since IS NULL OR loose_sources IS DISTINCT FROM"
                                " cast(:sources AS jsonb))"
                            ),
                            {"now": now, "sources": _json(verdict.sources), "id": event_id},
                        )
                elif since is not None:
                    stats["cleared"] += 1
                    if not dry_run:
                        await session.execute(
                            text(
                                "UPDATE events SET loose_since = NULL, loose_sources = NULL"
                                " WHERE id = :id"
                            ),
                            {"id": event_id},
                        )
            if not dry_run:
                await session.commit()
        self.last_run = {"at": now.isoformat(), **stats}
        if stats["set"] or stats["cleared"]:
            logger.info("loose_items_refreshed", **stats)
        return {**stats, "dry_run": dry_run, "items": items}


def _cosine(one: bytes | None, other: bytes | None) -> float:
    """The cosine of two stored embeddings; 0 when one is missing (a talk show piece has none)."""

    import numpy as np

    if not one or not other:
        return 0.0
    a = np.frombuffer(bytes(one), dtype=np.float32)
    b = np.frombuffer(bytes(other), dtype=np.float32)
    norm = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(a @ b) / norm if norm and a.shape == b.shape else 0.0


def _json(values: Sequence[str]) -> str:
    import json

    return json.dumps(list(values), ensure_ascii=False)


_service: LooseItemsService | None = None


def get_loose_items_service() -> LooseItemsService:
    global _service
    if _service is None:
        _service = LooseItemsService()
    return _service
