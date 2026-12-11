"""Foreign outlets through their own feed (Story 9.8).

A foreign outlet (Al Jazeera, ...) stands with its name, feed and country in
``backend/app/data/foreign_feeds.yaml``. Every run reads those feeds. A headline of the last 24
hours gets the news items of the current Dutch news that lie near it (the embedding model is
multilingual), and one short LLM question decides whether it reports the same news as one of
them. If so the article joins that item the way international enrichment (Epic 9) adds one:
``is_international``, no embedding, no text (Article Digest writes the Dutch gist "Wat schreef
…?"). A foreign article never starts a news item or an analysis.

Cost: the Mac picks the candidates; only a headline with a candidate costs an LLM call (about as
much as an event assignment). A "no" is remembered with the items it was asked about
(``data/foreign_feeds_state.json``), so the headline is asked again only when a new item comes
near it (a Dutch outlet that reports the news hours later).

Measured on 2026-11-18 (feeds of four outlets against 72 hours of news, one judge): the
embedding alone is no verdict (precision 42 % at 0.50, 59 % at 0.60) but at 0.50 it finds 97 %
of the same news, so it picks candidates and the LLM decides. Measure a new outlet with
``scripts/measure_foreign_match.py`` before switching it on.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import get_logger
from backend.app.db.models import Article, Event, EventArticle
from backend.app.db.session import get_sessionmaker
from backend.app.feeds.base import FeedItem, FeedReaderError
from backend.app.feeds.foreign import ForeignFeed, ForeignRssReader, load_foreign_feeds
from backend.app.llm.client import BaseLLMClient
from backend.app.services.foreign_text import digest_soon, readable

logger = get_logger(__name__)

# Only current news, as for the Dutch feeds (ingest_service.CURRENT_NEWS_HOURS)
CURRENT_NEWS = timedelta(hours=24)
# A news item is a candidate when the headline lies this near its centroid. At 0.50 the
# embedding found 97 % of the same news on 2026-11-18 (and 42 % of what it found was)
MIN_SIMILARITY = 0.50
# Nearest items asked from the index, and how many of them the LLM sees
QUERY_TOP_K = 10
LLM_TOP_N = 3
# The item must be current Dutch news: a Dutch article of the last 48 hours (the headline may
# come up to a day before or after the Dutch outlets)
DUTCH_WINDOW = timedelta(hours=48)
# What the LLM reads of the foreign article: the start of its page, else the feed's intro
ARTICLE_TEXT_CHARS = 1200
STATE_FILE = Path("data") / "foreign_feeds_state.json"
STATE_KEEP = timedelta(hours=48)


def embedding_text(item: FeedItem) -> str:
    return f"{item.title}. {item.summary or ''}".strip()


@dataclass
class Candidate:
    """A news item near a foreign headline."""

    event: Event
    similarity: float
    articles: list[Article] = field(default_factory=list)


@dataclass
class Judgement:
    """What happened to one foreign headline."""

    feed_id: str
    url: str
    title: str
    candidates: list[Candidate] = field(default_factory=list)
    asked: bool = False
    # None: no verdict (not asked, or the call failed); 0: none of the items; k: the k-th item
    choice: int | None = None
    reason: str | None = None
    status: str = "no_candidates"
    # The page's text, read for the verdict and stored with the article (Story 14.57)
    text: str | None = None

    @property
    def event_id(self) -> int | None:
        if self.choice:
            return self.candidates[self.choice - 1].event.id
        return None

    @property
    def similarity(self) -> float | None:
        if self.choice:
            return self.candidates[self.choice - 1].similarity
        return None

    def summary(self) -> dict[str, Any]:
        return {
            "feed": self.feed_id,
            "url": self.url,
            "title": self.title,
            "status": self.status,
            "event_id": self.event_id,
            "reason": self.reason,
            "candidates": [
                {
                    "event_id": c.event.id,
                    "similarity": round(c.similarity, 3),
                    "title": c.event.title,
                }
                for c in self.candidates
            ],
        }


VERDICT_FORMAT = (
    "Answer in exactly two lines:\n"
    "REASON: one short sentence: what the foreign article reports, and whether a candidate item "
    "reports that same news.\n"
    'VERDICT: "ITEM_1" or "ITEM_2" or "ITEM_3" or "NONE"'
)
_VERDICT = r"NONE|ITEM[_ ]?(\d+)"


def parse_verdict(answer: str) -> int | None:
    """0 for none of the items, k for the k-th item, None for an unclear answer. The verdict
    after "VERDICT:" counts (the reason before it names the items)."""

    upper = answer.upper()
    labelled = re.findall(r"VERDICT\W{0,6}(" + _VERDICT + ")", upper)
    found = re.search(_VERDICT, labelled[-1][0]) if labelled else re.search(_VERDICT, upper)
    if found is None:
        return None
    if found.group(1) is None:
        return 0
    return int(found.group(1)) or None


def _reason(answer: str) -> str | None:
    found = re.search(r"REASON\W{0,3}(.+)", answer, re.IGNORECASE)
    return found.group(1).strip()[:300] if found else None


def build_prompt(
    *, feed: ForeignFeed, item: FeedItem, text: str | None, candidates: Sequence[Candidate]
) -> str:
    """The question for the LLM: is this foreign article the news of one of these Dutch items?"""

    # Imported here: event_service pulls in the insight pipeline
    from backend.app.services.event_service import _sample_articles

    probe = Article(title=item.title, published_at=item.published_at)
    blocks = []
    for number, candidate in enumerate(candidates, 1):
        lines = [f"ITEM {number}:", f"  Headline: {candidate.event.title or 'unknown'}"]
        samples = _sample_articles(probe, candidate.articles)
        if samples:
            lines.append("  Articles of Dutch outlets:")
            for article in samples:
                snippet = (article.content or "")[:150].replace("\n", " ").strip()
                lines.append(
                    f"    - {article.source_name}: '{article.title}'"
                    + (f" ({snippet}...)" if snippet else "")
                )
        newest = max(
            (
                a.published_at or a.fetched_at
                for a in candidate.articles
                if a.published_at or a.fetched_at
            ),
            default=None,
        )
        if newest is not None:
            lines.append(f"  Newest article: {newest:%Y-%m-%d}")
        blocks.append("\n".join(lines))

    body = (text or item.summary or "").strip()[:ARTICLE_TEXT_CHARS]
    return f"""You match an article of a foreign outlet to Dutch news items. A news item is ONE piece of news that several outlets report. Decide: does the foreign article report the news of one of the candidate items, or of none of them?

FOREIGN ARTICLE ({feed.name}, {item.published_at:%Y-%m-%d}):
Title: {item.title}
Text: {body or '(none)'}

CANDIDATE ITEMS:
{chr(10).join(blocks)}

DECISION RULES:

SAME NEWS = the foreign article is about the same occurrence as the item: the same statement, decision, verdict, attack, accident, election result, study or announcement. It may tell it from another country's side, with other details or other voices, or explain and comment on that occurrence.

NONE = other news, also inside the same larger story: an earlier or later development, another attack or battle in the same war, someone else's statement on another day, a side story, or a background piece that is not about the item's occurrence.

A live blog is the same news only when its title or text reports the item's occurrence.

{VERDICT_FORMAT}"""


def _as_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def _fetch_text(url: str) -> str | None:
    from backend.app.services.article_digest import fetch_article_text

    try:
        return await asyncio.wait_for(asyncio.to_thread(fetch_article_text, url), timeout=30)
    except Exception as exc:  # the intro of the feed will do
        logger.info("foreign_feed_text_unavailable", url=url, error=str(exc) or type(exc).__name__)
        return None


class ForeignFeedService:
    """Reads the foreign outlets' feeds and links their articles to the Dutch news items."""

    def __init__(
        self,
        *,
        feeds: Sequence[ForeignFeed] | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        vector_index: Any | None = None,
        embedder: Any | None = None,
        llm_client: BaseLLMClient | None = None,
        settings: Settings | None = None,
        state_path: Path = STATE_FILE,
        text_fetcher: Callable[[str], Awaitable[str | None]] | None = None,
        reader_factory: Callable[[ForeignFeed], Any] = ForeignRssReader,
    ) -> None:
        self.settings = settings or get_settings()
        self._feeds = list(feeds) if feeds is not None else None
        self.session_factory = session_factory or get_sessionmaker()
        self._vector_index = vector_index
        self._embedder = embedder
        self._llm_client = llm_client
        self.state_path = state_path
        self.text_fetcher = text_fetcher or _fetch_text
        self.reader_factory = reader_factory
        self.log = logger.bind(component="ForeignFeedService")

    # Built when first needed: the index, the model and the client are heavy or read the config
    @property
    def feeds(self) -> list[ForeignFeed]:
        return self._feeds if self._feeds is not None else load_foreign_feeds()

    @property
    def vector_index(self) -> Any:
        if self._vector_index is None:
            from backend.app.services.vector_index import shared_vector_index

            self._vector_index = shared_vector_index()
        return self._vector_index

    @property
    def embedder(self) -> Any:
        if self._embedder is None:
            from backend.app.nlp.embeddings import shared_embedding_service

            self._embedder = shared_embedding_service()
        return self._embedder

    @property
    def llm_client(self) -> BaseLLMClient:
        if self._llm_client is None:
            from backend.app.llm.providers import StepLLMClient

            # Its own step in "AI-gebruik"; the provider of the event assignment unless
            # llm_config sets provider_foreign_match. No priority: the Dutch news goes first
            self._llm_client = StepLLMClient(
                "provider_foreign_match",
                fallback_keys=("provider_event_assignment", "provider_factual"),
                settings=self.settings,
                step="foreign_match",
            )
        return self._llm_client

    async def run_cycle(
        self,
        *,
        dry_run: bool = False,
        max_asks: int | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        """Read every enabled feed once and link what is the same news. ``dry_run`` asks the LLM
        but writes nothing (no article, no state)."""

        log = self.log.bind(correlation_id=correlation_id, dry_run=dry_run)
        now = datetime.now(timezone.utc)
        state = self._read_state(now)
        asks_left = self.settings.foreign_feeds_max_asks if max_asks is None else max_asks
        stats: Counter[str] = Counter()
        errors: list[str] = []
        judgements: list[Judgement] = []
        linked_ids: list[int] = []

        for feed in self.feeds:
            if not feed.enabled:
                continue
            stats["feeds"] += 1
            try:
                items = await self.reader_factory(feed).fetch()
            except FeedReaderError as exc:
                errors.append(f"{feed.id}: {exc}")
                log.warning("foreign_feed_failed", feed=feed.id, error=str(exc))
                continue
            current = [
                item
                for item in items
                if now - (_as_aware(item.published_at) or now) <= CURRENT_NEWS
            ]
            stats["items"] += len(items)
            stats["current"] += len(current)
            known = await self._known_urls([item.url for item in current])
            for item in sorted(current, key=lambda i: i.published_at, reverse=True):
                if item.url in known:
                    stats["known"] += 1
                    continue
                entry = state.get(item.url) or {}
                judgement = await self.judge(
                    feed,
                    item,
                    now=now,
                    judged=frozenset(entry.get("judged") or ()),
                    may_ask=asks_left > 0,
                )
                judgements.append(judgement)
                stats[judgement.status] += 1
                if judgement.asked:
                    asks_left -= 1
                if judgement.choice == 0 and not dry_run:
                    judged = set(entry.get("judged") or ()) | {
                        c.event.id for c in judgement.candidates
                    }
                    state[item.url] = {"at": now.isoformat(), "judged": sorted(judged)}
                if judgement.event_id is not None and not readable(
                    judgement.text, self.settings.foreign_min_words
                ):
                    # The same news, but its page gives no text to read: no source (Story 14.57).
                    # Not kept in the state: a later run reads the page again
                    judgement.status = "no_text"
                    stats["no_text"] += 1
                    continue
                if judgement.event_id is not None and not dry_run:
                    article_id = await self._link(feed, item, judgement, now=now)
                    if article_id is not None:
                        stats["linked"] += 1
                        linked_ids.append(article_id)
                        state.pop(item.url, None)

        if not dry_run:
            self._write_state(state)
            # The Dutch gist right away, also when the job Article Digest is paused
            digest_soon(linked_ids)
        result: dict[str, Any] = {**stats, "errors": errors, "asks_left": max(asks_left, 0)}
        if dry_run:
            result["judgements"] = [j.summary() for j in judgements]
        log.info("foreign_feeds_cycle", **{k: v for k, v in result.items() if k != "judgements"})
        return result

    async def judge(
        self,
        feed: ForeignFeed,
        item: FeedItem,
        *,
        now: datetime,
        candidates: list[Candidate] | None = None,
        judged: frozenset[int] = frozenset(),
        may_ask: bool = True,
    ) -> Judgement:
        """Find the news items near the headline and ask the LLM when one of them is new to it.
        ``candidates``: given by the caller (the measurement script), else from the index."""

        judgement = Judgement(feed_id=feed.id, url=item.url, title=item.title)
        if candidates is None:
            embedding = await self.embedder.embed(embedding_text(item))
            async with self.session_factory() as session:
                candidates = await self.candidates_for(session, embedding, now=now)
        judgement.candidates = candidates
        if not candidates:
            return judgement
        if all(c.event.id in judged for c in candidates):
            judgement.status = "judged_before"
            return judgement
        if not may_ask:
            judgement.status = "waiting"
            return judgement

        text = await self.text_fetcher(item.url)
        judgement.text = text
        prompt = build_prompt(feed=feed, item=item, text=text, candidates=candidates)
        judgement.asked = True
        try:
            response = await self.llm_client.generate_text(
                prompt=prompt, temperature=0.1, max_tokens=200
            )
        except Exception as exc:
            judgement.status = "failed"
            self.log.warning(
                "foreign_match_failed", url=item.url, error=str(exc) or type(exc).__name__
            )
            return judgement
        answer = response.content.strip()
        choice = parse_verdict(answer)
        judgement.reason = _reason(answer) or answer[:300]
        if choice is None or choice > len(candidates):
            judgement.status = "unclear"
            self.log.warning("foreign_match_unclear", url=item.url, answer=answer[:200])
            return judgement
        judgement.choice = choice
        judgement.status = "same_news" if choice else "other_news"
        self.log.info(
            "foreign_match_verdict",
            feed=feed.id,
            url=item.url,
            event_id=judgement.event_id,
            candidates=[c.event.id for c in candidates],
            reason=judgement.reason,
        )
        return judgement

    async def candidates_for(
        self, session: AsyncSession, embedding: Sequence[float], *, now: datetime
    ) -> list[Candidate]:
        """The current Dutch news items nearest the headline, nearest first."""

        if not embedding:
            return []
        index = self.vector_index
        # The lock of the event assignment: the index is not read while an item is added
        async with index.assignment_lock:
            await index.ensure_ready(session)
            found = await index.query_candidates(embedding, top_k=QUERY_TOP_K, now=now)
        near = {c.event_id: c.similarity for c in found if c.similarity >= MIN_SIMILARITY}
        if not near:
            return []
        return await self._load_candidates(session, near, now=now)

    async def _load_candidates(
        self, session: AsyncSession, near: dict[int, float], *, now: datetime
    ) -> list[Candidate]:
        events = (
            (
                await session.execute(
                    select(Event).where(Event.id.in_(near), Event.archived_at.is_(None))
                )
            )
            .scalars()
            .all()
        )
        rows = await session.execute(
            select(EventArticle.event_id, Article)
            .join(Article, Article.id == EventArticle.article_id)
            .where(EventArticle.event_id.in_(near), Article.is_international.is_(False))
        )
        articles: dict[int, list[Article]] = {}
        for event_id, article in rows.all():
            articles.setdefault(event_id, []).append(article)
        since = now - DUTCH_WINDOW
        candidates = [
            Candidate(event=event, similarity=near[event.id], articles=articles.get(event.id, []))
            for event in events
            if any(
                (_as_aware(a.published_at or a.fetched_at) or since) >= since
                for a in articles.get(event.id, [])
            )
        ]
        candidates.sort(key=lambda c: c.similarity, reverse=True)
        return candidates[:LLM_TOP_N]

    async def _known_urls(self, urls: list[str]) -> set[str]:
        if not urls:
            return set()
        async with self.session_factory() as session:
            rows = await session.execute(select(Article.url).where(Article.url.in_(urls)))
            return {row[0] for row in rows.all()}

    async def _link(
        self, feed: ForeignFeed, item: FeedItem, judgement: Judgement, *, now: datetime
    ) -> int | None:
        """Store the article with its page's text and put it in the news item (Epic 9's way: no
        embedding, no tf-idf; the text stays local, Story 14.57). Returns the article's id, None
        when it was not stored."""

        event_id = judgement.event_id
        similarity = judgement.similarity
        async with self.session_factory() as session:
            event = await session.get(Event, event_id)
            if event is None or event.archived_at is not None:
                return None
            article = Article(
                guid=f"{feed.id}:{item.guid}"[:255],
                url=item.url[:1024],
                title=item.title[:512],
                # The feed's intro is what the website shows; the page's text is the content
                summary=item.summary,
                content=judgement.text or item.summary or "",
                source_name=feed.name,
                source_metadata={"feed": feed.id, "language": feed.language},
                published_at=_as_aware(item.published_at),
                fetched_at=now,
                is_international=True,
                source_country=feed.country,
            )
            session.add(article)
            try:
                await session.flush()
            except IntegrityError:  # stored meanwhile (Google News, an earlier run)
                await session.rollback()
                return None
            session.add(
                EventArticle(
                    event_id=event_id,
                    article_id=article.id,
                    similarity_score=round(similarity, 4) if similarity is not None else None,
                    scoring_breakdown={
                        "source": "foreign_feed",
                        "feed": feed.id,
                        "similarity": round(similarity, 4) if similarity is not None else None,
                        "reason": judgement.reason,
                    },
                    linked_at=now,
                )
            )
            # The count, not the time: a foreign article is no new development of the news
            await session.execute(
                update(Event)
                .where(Event.id == event_id)
                .values(
                    article_count=Event.article_count + 1, last_updated_at=Event.last_updated_at
                )
            )
            await session.commit()
        self.log.info("foreign_article_linked", feed=feed.id, event_id=event_id, url=item.url)
        return article.id

    def _read_state(self, now: datetime) -> dict[str, dict[str, Any]]:
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        keep: dict[str, dict[str, Any]] = {}
        for url, entry in (raw.get("judged") or {}).items():
            try:
                at = datetime.fromisoformat(entry["at"])
            except (KeyError, TypeError, ValueError):
                continue
            if now - _as_aware(at) <= STATE_KEEP:
                keep[url] = entry
        return keep

    def _write_state(self, state: dict[str, dict[str, Any]]) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"judged": state}, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            tmp.replace(self.state_path)
        except OSError as exc:
            self.log.warning("foreign_feed_state_not_written", error=str(exc))


_service: ForeignFeedService | None = None


def get_foreign_feed_service() -> ForeignFeedService:
    global _service
    if _service is None:
        _service = ForeignFeedService()
    return _service


__all__ = [
    "Candidate",
    "ForeignFeedService",
    "Judgement",
    "build_prompt",
    "get_foreign_feed_service",
    "parse_verdict",
]
