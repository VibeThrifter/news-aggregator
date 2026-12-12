"""Doorzoeken in rondes (Story 14.53): look up what the analysis of a news item leaves open.

One round for one news item:

1. the open questions come from the newest analysis (``event_questions.py``, no AI);
2. the round takes the most important ones (a claim of someone with a name first);
3. each is looked up along the cheapest route first, the next only when the one before gave
   nothing: what already stands with the news and own articles elsewhere (no AI), the texts of the
   item's documents and press releases (no AI), posts on X, Bluesky and Mastodon (free search,
   one LLM check), Gemini with Google Search (free tier), and paid search only at level "diep"
   with the switch ``research_paid`` on;
4. only when the round added a source to the item (an article, a post) the item is analysed
   again, within the day's budget;
5. the new analysis gives new questions for the next round.

It stops at the level's number of rounds, when a round found nothing, when the new analysis asks
nothing new, when the day's budget is spent or when the news is too old. The level per kind of
item (top stories, "Nog niet in de krant", the rest) and every number are settings of Beheer
(``settings_registry.py``, group "Doorzoeken").

What a no-AI route finds is noted with the question ("Nagezocht: gevonden bij …") and never
changes the item: an own article that is about the same news stays in its own item. Only a find
the LLM checked (Gemini's, a post) becomes a source of the item, without approval (owner
2026-12-08).
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.logging import get_logger
from backend.app.db.models import EventResearchRun
from backend.app.db.session import get_sessionmaker
from backend.app.services.event_questions import (
    EventQuestionService,
    Question,
    questions_of,
)

logger = get_logger(__name__)

ROUTE_OWN = "own"
ROUTE_DOCUMENTS = "documents"
ROUTE_POSTS = "posts"
ROUTE_GEMINI = "gemini"
ROUTE_LABELS = {
    ROUTE_OWN: "eigen artikelen en wat bij het nieuws staat",
    ROUTE_DOCUMENTS: "stukken en persberichten",
    ROUTE_POSTS: "X, Bluesky en Mastodon",
    ROUTE_GEMINI: "Google",
}
# Setting that switches each route
ROUTE_SETTINGS = {
    ROUTE_OWN: "research_route_own",
    ROUTE_DOCUMENTS: "research_route_documents",
    ROUTE_POSTS: "research_route_posts",
    ROUTE_GEMINI: "research_route_gemini",
}


@dataclass(frozen=True, slots=True)
class Level:
    name: str
    rounds: int
    questions: int
    routes: tuple[str, ...]
    # How many of its rounds may end in a new analysis
    analyses: int
    paid: bool = False


LEVELS: dict[str, Level] = {
    "zuinig": Level("zuinig", 1, 2, (ROUTE_OWN, ROUTE_DOCUMENTS), 0),
    "normaal": Level("normaal", 2, 3, (ROUTE_OWN, ROUTE_DOCUMENTS, ROUTE_POSTS, ROUTE_GEMINI), 1),
    "diep": Level(
        "diep", 3, 5, (ROUTE_OWN, ROUTE_DOCUMENTS, ROUTE_POSTS, ROUTE_GEMINI), 3, paid=True
    ),
}

# Between two rounds of one item: what comes in by itself counts first
ROUND_GAP = timedelta(minutes=30)
# Top stories as the front page picks them: the last day, most Dutch outlets first
LEAD_HOURS = 24
LEAD_COUNT = 3
# An own article elsewhere is about the same news from this tf-idf score (Story 14.40's measure)
SAME_NEWS_MIN = 0.30
SAME_NEWS_BEFORE = timedelta(days=1)
SAME_NEWS_AFTER = timedelta(days=3)
MIN_CORPUS = 200
TEXT_CHARS = 6000
FINDS_PER_QUESTION = 2
# Gemini's free tier allows 20 requests a day per model; the admin's own searches keep room
GEMINI_PER_DAY = 12
# Only these kinds go to the web search: its prompt asks for a voice or for context
GEMINI_KINDS = ("stem", "context")
# The route "own" only answers these: an outlet that repeats a claim does not support it
OWN_KINDS = ("stem", "context")
# The questions of a kind share this many words with a text that answers them
MENTION_SHARE = 0.6
# A word in more than this share of the articles of these days says nothing about a question
COMMON_SHARE = 0.05
MENTION_MIN = 3

WORD = re.compile(r"[^\W\d_]{5,}", re.UNICODE)
# Words of a question that say nothing about its subject
STOP = frozenset(
    "heeft hebben hadden altijd alleen omdat zoals waren wordt werden zullen zouden kunnen"
    " zelf andere anderen artikel artikelen bericht berichten bronnen direct eerder eigen"
    " enkele geven geeft tegen tussen volgens waarom welke wordt worden zonder betrokken"
    " betrokkenen woordvoerder woordvoerders reactie reacties standpunt partij partijen".split()
)


CLAIM_KINDS = ("bewering", "tegenspraak")


def debate_record(url: str | None, title: str | None) -> bool:
    """A plenary record or Handelingen of the Kamer: the words of the debate itself."""

    address = (url or "").lower()
    name = (title or "").lower()
    return (
        "plenaire_verslagen" in address
        or "/h-tk-" in address
        or "/h-ek-" in address
        or name.startswith(("plenaire verslagen", "plenair verslag", "handelingen"))
    )


# The reason of a round someone asked for with "Zoek verder"
REQUEST = "request"


def subject_words(value: str, common: frozenset[str] | set[str] = frozenset()) -> list[str]:
    """The words of a question that say what it is about: five letters or more, no filler, and
    not a word that stands in many articles of these days (``common``)."""

    seen: list[str] = []
    for match in WORD.finditer(value or ""):
        word = match.group(0).lower()
        if word not in STOP and word not in common and word not in seen:
            seen.append(word)
    return seen


def voice_names(question: str) -> list[str]:
    """The name of a missing party as the reader of who speaks (``nlp/voices.py``) writes it:
    the question up to its first bracket or comma, and each part around "en" or "of" ("Politie en
    Openbaar Ministerie"). The analysis' possible sources are not used: they say who could be
    asked, and a ministry that speaks is not "the Russian authorities"."""

    from backend.app.nlp.voices import fold

    head = re.split(r"[(,:;]", question, maxsplit=1)[0].strip()
    names: list[str] = []
    for part in (head, *re.split(r"\s+(?:en|of)\s+", head)):
        value = fold(part).strip()
        if len(value) >= 3 and value not in names:
            names.append(value)
    return names


def same_voice(name: str, speaker: str) -> bool:
    """Whether a speaker is the party: every word of the party's name (four letters or more)
    stands in the speaker's name ("openbaar ministerie" in "het openbaar ministerie", "nvidia" in
    "nvidia-topman …" does not count: another word). A surname alone is not enough: in news about
    Wayne Rooney, Coleen Rooney is someone else."""

    wanted = {word for word in name.split() if len(word) >= 4}
    got = {word for word in speaker.split() if len(word) >= 4}
    return bool(wanted) and wanted <= got


def mentions(
    kind: str,
    question: str,
    details: dict[str, Any],
    body: str,
    *,
    common: frozenset[str] | set[str] = frozenset(),
    author: str = "",
) -> str | None:
    """What of the question a text answers, or None.

    A missing party (stem): the party speaks in the text (a verb of speaking next to its name,
    read without AI), or the text is its own (``author``: the sender of a press release, the
    writer of a post). Being named is not enough: every article names the Openbaar Ministerie.
    The other kinds: the text holds most of the question's subject words (at least
    ``MENTION_MIN``, words that are common in these days' articles do not count)."""

    if not (body or "").strip():
        return None
    if kind == "stem":
        from backend.app.nlp.voices import fold, read_article

        names = voice_names(question)
        if not names:
            return None
        writer = fold(author).strip()
        if writer and any(same_voice(name, writer) for name in names):
            return f"van {author.strip()} zelf"
        for key, mention in read_article(body).mentions.items():
            if mention.speaks and any(same_voice(name, key) for name in names):
                said = " ".join((mention.sentence or "").split())
                return f"aan het woord: {said[:200]}" if said else "aan het woord"
        return None
    wanted = subject_words(question, common)[:10]
    if len(wanted) < MENTION_MIN:
        return None
    lowered = body.lower()
    hits = [word for word in wanted if re.search(rf"\b{re.escape(word)}", lowered)]
    if len(hits) >= max(MENTION_MIN, round(len(wanted) * MENTION_SHARE)):
        return "noemt " + ", ".join(hits[:5])
    return None


@dataclass(slots=True)
class Find:
    route: str
    url: str
    title: str
    source: str
    note: str
    kind: str = "artikel"
    # A new source of the item (an article or post put with it): only that asks for a new analysis
    added: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "route": self.route,
            "url": self.url,
            "title": self.title[:300],
            "source": self.source,
            "note": self.note[:300],
            "kind": self.kind,
            "added": self.added,
        }


@dataclass(slots=True)
class ItemTexts:
    """What the no-AI routes read of one news item."""

    event_id: int
    title: str
    first: datetime
    last: datetime
    own: list[Any] = field(default_factory=list)
    elsewhere: list[Any] = field(default_factory=list)
    scores: dict[int, float] = field(default_factory=dict)
    attached: list[Any] = field(default_factory=list)
    # Words that stand in many articles of these days
    common: frozenset[str] = frozenset()


ITEM_ARTICLES_SQL = """
SELECT a.id, a.url, a.title, left(a.content, :chars) AS content, a.source_name, a.published_at
FROM event_articles ea JOIN articles a ON a.id = ea.article_id
WHERE ea.event_id = :id AND NOT a.is_international
  AND coalesce(a.source_metadata->>'media_type', '') <> 'persbericht'
"""

WINDOW_ARTICLES_SQL = """
SELECT a.id, a.url, a.title, left(a.content, :chars) AS content, a.source_name, a.published_at
FROM articles a
WHERE NOT a.is_international AND a.published_at >= :start AND a.published_at < :end
  AND length(a.content) > 200
  AND coalesce(a.source_metadata->>'media_type', '') <> 'persbericht'
  AND NOT EXISTS (SELECT 1 FROM event_articles ea WHERE ea.article_id = a.id AND ea.event_id = :id)
"""

# The documents, press releases and posts that stand with the item, with the text there is
ATTACHED_SQL = """
SELECT d.url, d.title, d.source, d.doc_type, d.location, d.details,
       coalesce(nullif(t.text, ''), p.text, '') AS body
FROM event_documents d
LEFT JOIN document_texts t ON t.url = d.url AND t.status = 'ok'
LEFT JOIN press_releases p ON p.url = d.url
WHERE d.event_id = :id
"""

CANDIDATES_SQL = """
WITH dutch AS (
    SELECT ea.event_id, count(DISTINCT a.source_name) AS outlets,
           bool_or(s.is_main_source AND s.enabled
                   AND NOT coalesce((a.source_metadata->>'supplementary')::boolean, false)) AS main
    FROM event_articles ea JOIN articles a ON a.id = ea.article_id
    LEFT JOIN news_sources s ON s.display_name = a.source_name
    WHERE NOT a.is_international
      AND coalesce(a.source_metadata->>'media_type', '') <> 'persbericht'
    GROUP BY ea.event_id
)
SELECT e.id, e.first_seen_at, e.loose_since, coalesce(d.outlets, 0) AS outlets,
       coalesce(d.main, false) AS main
FROM events e LEFT JOIN dutch d ON d.event_id = e.id
WHERE e.archived_at IS NULL AND e.first_seen_at >= :since
  AND EXISTS (SELECT 1 FROM llm_insights i WHERE i.event_id = e.id)
ORDER BY e.first_seen_at DESC
"""


def lead_ids(rows: Sequence[Any], now: datetime) -> set[int]:
    """The top stories: news of the last day with a main source, most Dutch outlets first."""

    recent = [
        row for row in rows if row.main and row.first_seen_at >= now - timedelta(hours=LEAD_HOURS)
    ]
    recent.sort(key=lambda row: (-row.outlets, -row.first_seen_at.timestamp()))
    return {row.id for row in recent[:LEAD_COUNT]}


def next_step(level: Level, runs: Sequence[Any], now: datetime) -> tuple[bool, str]:
    """Whether an item gets another round now, and why not. ``runs``: its rounds, oldest first
    (``stopped``, ``finished_at``, ``reason``). A round someone asked for with "Zoek verder" is
    extra: it neither ends the item's own rounds nor counts as one of them."""

    own = [run for run in runs if getattr(run, "reason", None) != REQUEST]
    if any(run.stopped for run in own):
        return False, "gestopt"
    if len(own) >= level.rounds:
        return False, "max_rounds"
    last = runs[-1] if runs else None
    if last is not None and (last.finished_at is None or now - last.finished_at < ROUND_GAP):
        return False, "wacht"
    return True, ""


class ResearchRoundsService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        questions: EventQuestionService | None = None,
        post_finder: Any | None = None,
        voice_search: Any | None = None,
        analyse: Any | None = None,
    ) -> None:
        self._session_factory = session_factory
        self.questions = questions or EventQuestionService(session_factory)
        self._post_finder = post_finder
        self._voice_search = voice_search
        self._analyse = analyse
        self.last_run: dict[str, Any] | None = None
        # The items a round runs for now: a round takes minutes (the search for posts, a new
        # analysis), and a second one next to it would look up the same questions
        self._running: set[int] = set()

    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._session_factory or get_sessionmaker()

    # --- settings and budget --------------------------------------------------------------------

    async def _settings(self) -> dict[str, Any]:
        from backend.app.core import settings_registry

        values = await settings_registry.read_all()
        return {key: value for key, value in values.items() if key.startswith("research_")}

    async def _today(self, now: datetime) -> dict[str, int]:
        """Rounds, analyses and Gemini requests of the rounds since midnight (UTC)."""

        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        async with self._sessions()() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT count(*) AS rounds,"
                        " count(*) FILTER (WHERE reanalysed) AS analyses,"
                        " coalesce(sum((cost->>'gemini')::int), 0) AS gemini"
                        " FROM event_research_runs WHERE started_at >= :start"
                    ),
                    {"start": start},
                )
            ).one()
        return {"rounds": row.rounds, "analyses": row.analyses, "gemini": row.gemini}

    # --- which item is next ---------------------------------------------------------------------

    async def pending(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """The news items that get a round now, the most important first: top stories and "Nog
        niet in de krant" before the rest, newest first."""

        now = now or datetime.now(timezone.utc)
        settings = await self._settings()
        since = now - timedelta(hours=float(settings["research_max_age_hours"]))
        async with self._sessions()() as session:
            rows = (await session.execute(text(CANDIDATES_SQL), {"since": since})).all()
            if not rows:
                return []
            runs_rows = (
                await session.execute(
                    text(
                        "SELECT event_id, stopped, finished_at, reason FROM event_research_runs"
                        " WHERE event_id = ANY(:ids) ORDER BY started_at"
                    ),
                    {"ids": [row.id for row in rows]},
                )
            ).all()
        runs: dict[int, list[Any]] = {}
        for run in runs_rows:
            runs.setdefault(run.event_id, []).append(run)
        leads = lead_ids(rows, now)
        result: list[dict[str, Any]] = []
        for row in rows:
            if row.loose_since is not None:
                reason = "loose"
            elif row.id in leads:
                reason = "lead"
            else:
                reason = "default"
            level = LEVELS.get(str(settings[f"research_level_{reason}"]))
            if level is None:
                continue
            go, _why = next_step(level, runs.get(row.id, []), now)
            if go:
                result.append(
                    {
                        "event_id": row.id,
                        "reason": reason,
                        "level": level.name,
                        "round": len(runs.get(row.id, [])) + 1,
                    }
                )
        order = {"lead": 0, "loose": 1, "default": 2}
        result.sort(key=lambda item: order[item["reason"]])
        return result

    # --- reading the item -----------------------------------------------------------------------

    async def item_texts(self, session: AsyncSession, event_id: int) -> ItemTexts | None:
        from backend.app.services.press_releases import topic_text, topic_vectorizer

        event = (
            await session.execute(
                text("SELECT id, title, first_seen_at FROM events WHERE id = :id"), {"id": event_id}
            )
        ).first()
        if event is None:
            return None
        own = (
            await session.execute(text(ITEM_ARTICLES_SQL), {"id": event_id, "chars": TEXT_CHARS})
        ).all()
        dated = [row.published_at for row in own if row.published_at]
        first = min(dated) if dated else event.first_seen_at
        last = max(dated) if dated else event.first_seen_at
        item = ItemTexts(event_id, event.title or "", first, last, own=list(own))
        item.attached = list((await session.execute(text(ATTACHED_SQL), {"id": event_id})).all())
        if not own:
            return item
        window = (
            await session.execute(
                text(WINDOW_ARTICLES_SQL),
                {
                    "id": event_id,
                    "chars": TEXT_CHARS,
                    "start": first - SAME_NEWS_BEFORE,
                    "end": last + SAME_NEWS_AFTER,
                },
            )
        ).all()
        if len(window) + len(own) < MIN_CORPUS:
            return item

        def score() -> tuple[list[float], frozenset[str]]:
            texts = [topic_text(row.title, row.content) for row in (*window, *own)]
            vectorizer = topic_vectorizer().fit(texts)
            theirs = vectorizer.transform(texts[: len(window)])
            mine = vectorizer.transform(texts[len(window) :])
            in_texts: Counter[str] = Counter()
            for value in texts:
                in_texts.update({match.group(0).lower() for match in WORD.finditer(value)})
            limit = len(texts) * COMMON_SHARE
            common = frozenset(word for word, count in in_texts.items() if count > limit)
            best = (theirs @ mine.T).max(axis=1).toarray().ravel()
            return [float(value) for value in best], common

        scores, item.common = await asyncio.to_thread(score)
        for row, value in zip(window, scores, strict=True):
            if value >= SAME_NEWS_MIN:
                item.elsewhere.append(row)
                item.scores[row.id] = round(value, 3)
        item.elsewhere.sort(key=lambda row: -item.scores[row.id])
        return item

    # --- the routes without AI ------------------------------------------------------------------

    def route_own(self, item: ItemTexts, question: Any) -> list[Find]:
        """A post that already stands with the news, and own articles in other items that are
        about the same news. Only for a missing party and missing context: another outlet that
        repeats a claim does not support it."""

        if question.kind not in OWN_KINDS:
            return []
        details = question.details or {}
        finds: list[Find] = []
        for row in item.attached:
            meta = row.details if isinstance(row.details, dict) else {}
            post = meta.get("post") if isinstance(meta.get("post"), dict) else None
            if not post:
                continue
            writer = str(post.get("name") or post.get("handle") or "")
            hit = mentions(
                question.kind,
                question.question,
                details,
                str(post.get("text") or ""),
                common=item.common,
                author=writer,
            )
            if hit:
                finds.append(
                    Find(
                        ROUTE_OWN,
                        row.url,
                        row.title,
                        writer,
                        f"staat al bij het nieuws; {hit}",
                        kind="bericht",
                    )
                )
        for row in item.elsewhere:
            hit = mentions(
                question.kind,
                question.question,
                details,
                f"{row.title}. {row.content}",
                common=item.common,
            )
            if hit:
                finds.append(
                    Find(
                        ROUTE_OWN,
                        row.url,
                        row.title,
                        row.source_name or "",
                        f"over hetzelfde nieuws; {hit}",
                    )
                )
        return finds[:FINDS_PER_QUESTION]

    def route_documents(self, item: ItemTexts, question: Any) -> list[Find]:
        """The texts of the item's documents and press releases: a release of the missing party
        itself, a document that holds what a claim is about."""

        details = question.details or {}
        finds: list[Find] = []
        for row in item.attached:
            if not (row.body or "").strip():
                continue
            # The record of the debate is where a claim was made, never what supports it
            if question.kind in CLAIM_KINDS and debate_record(row.url, row.title):
                continue
            sender = (row.location or "") if row.source == "persbericht" else ""
            hit = mentions(
                question.kind,
                question.question,
                details,
                row.body,
                common=item.common,
                author=sender,
            )
            if hit:
                finds.append(
                    Find(
                        ROUTE_DOCUMENTS,
                        row.url,
                        row.title,
                        row.location or row.doc_type or row.source,
                        f"staat al bij het nieuws; {hit}",
                        kind="stuk",
                    )
                )
        return finds[:FINDS_PER_QUESTION]

    # --- the routes with a search ---------------------------------------------------------------

    async def route_posts(
        self, event_id: int, *, paid: bool, correlation_id: str | None
    ) -> dict[str, Any]:
        """Posts about the item on X, Bluesky and Mastodon (PostFinder): once per item."""

        finder = self._post_finder
        if finder is None:
            from backend.app.services.x_sources import PostFinder

            finder = PostFinder()
        return await finder.find(event_id, grok=paid, correlation_id=correlation_id)

    async def route_gemini(self, event_id: int, question: Any) -> tuple[list[Find], dict[str, Any]]:
        """Gemini with Google Search finds and judges articles for one question; what it keeps
        becomes an article of the item (as an approved find of Zoek met AI does)."""

        service = self._voice_search
        if service is None:
            from backend.app.services.voice_search import VoiceSearchService

            # G: the search model; no Google News fallback, no own-article check (route "own")
            service = VoiceSearchService(strategies=("G",))
        from backend.app.services.voice_search import VoiceSearchJob

        job = VoiceSearchJob(
            id=0,
            event_id=event_id,
            perspective=question.question,
            context=(question.details or {}).get("description") or None,
            origin="ronde",
            gap_key=None,
        )
        outcome = await service.search(job)
        finds: list[Find] = []
        for candidate in outcome.candidates[:FINDS_PER_QUESTION]:
            await service._link_find(
                {
                    "id": None,
                    "event_id": event_id,
                    "perspective": question.question,
                    "gap_key": None,
                },
                candidate,
            )
            finds.append(
                Find(
                    ROUTE_GEMINI,
                    str(candidate.get("url") or ""),
                    str(candidate.get("title") or ""),
                    str(candidate.get("outlet") or ""),
                    str(candidate.get("gist") or candidate.get("who") or ""),
                    added=True,
                )
            )
        web = (outcome.stats or {}).get("web") or {}
        return finds, {"kept": len(outcome.candidates), "error": str(web.get("error") or "")}

    # --- one round ------------------------------------------------------------------------------

    async def run_round(
        self,
        event_id: int,
        *,
        level: str,
        reason: str = REQUEST,
        dry_run: bool = False,
        correlation_id: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """One round for one news item. ``dry_run``: only the routes without AI, nothing written."""

        chosen = LEVELS.get(level)
        if chosen is None:
            return {"event_id": event_id, "skipped": "level_off"}
        if dry_run:
            return await self._round(event_id, chosen, reason, dry_run, correlation_id, now)
        if event_id in self._running:
            return {"event_id": event_id, "skipped": "loopt_al"}
        self._running.add(event_id)
        try:
            return await self._round(event_id, chosen, reason, dry_run, correlation_id, now)
        finally:
            self._running.discard(event_id)

    async def _round(
        self,
        event_id: int,
        chosen: Level,
        reason: str,
        dry_run: bool,
        correlation_id: str | None,
        now: datetime | None,
    ) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        settings = await self._settings()
        today = await self._today(now)
        routes = [route for route in chosen.routes if settings.get(ROUTE_SETTINGS[route], True)]
        async with self._sessions()() as session:
            item = await self.item_texts(session, event_id)
            done = (
                await session.execute(
                    text("SELECT count(*) FROM event_research_runs WHERE event_id = :id"),
                    {"id": event_id},
                )
            ).scalar_one()
            own_done = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM event_research_runs"
                        " WHERE event_id = :id AND reason <> :request"
                    ),
                    {"id": event_id, "request": REQUEST},
                )
            ).scalar_one()
            reanalysed = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM event_research_runs"
                        " WHERE event_id = :id AND reanalysed"
                    ),
                    {"id": event_id},
                )
            ).scalar_one()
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
        if item is None:
            return {"event_id": event_id, "skipped": "onbekend"}
        round_number = done + 1
        result: dict[str, Any] = {
            "event_id": event_id,
            "title": item.title,
            "round": round_number,
            "level": chosen.name,
            "reason": reason,
            "dry_run": dry_run,
            "routes": routes,
            "questions": [],
        }

        if dry_run:
            picked: list[Any] = sorted(
                questions_of(dict(insight)) if insight else [], key=lambda q: -q.priority
            )[: chosen.questions]
        else:
            result["sync"] = await self.questions.sync(event_id)
            picked = await self.questions.open_questions(event_id, chosen.questions)

        cost = {"gemini": 0, "posts": 0, "llm_checks": 0}
        added = 0
        found_total = 0
        posts_note: dict[str, Any] | None = None
        gemini_down = ""
        for question in picked:
            tried: list[dict[str, Any]] = []
            finds: list[Find] = []
            for route in routes:
                if finds:
                    break
                at = datetime.now(timezone.utc).isoformat()
                try:
                    if route == ROUTE_OWN:
                        finds = self.route_own(item, question)
                    elif route == ROUTE_DOCUMENTS:
                        finds = self.route_documents(item, question)
                    elif route == ROUTE_POSTS:
                        if dry_run or round_number > 1:
                            continue
                        if posts_note is None:
                            posts_note = await self.route_posts(
                                event_id,
                                paid=chosen.paid and bool(settings.get("research_paid")),
                                correlation_id=correlation_id,
                            )
                            cost["posts"] += 1
                            cost["llm_checks"] += 1 if posts_note.get("checked") else 0
                        finds = self._posts_for(question, posts_note)
                    elif route == ROUTE_GEMINI:
                        if dry_run or question.kind not in GEMINI_KINDS:
                            continue
                        if today["gemini"] + cost["gemini"] >= GEMINI_PER_DAY:
                            tried.append(
                                {"route": route, "found": 0, "at": at, "note": "dagbudget"}
                            )
                            continue
                        if gemini_down:
                            tried.append(
                                {"route": route, "found": 0, "at": at, "note": gemini_down}
                            )
                            continue
                        cost["gemini"] += 1
                        finds, stats = await self.route_gemini(event_id, question)
                        if stats.get("error") and not finds:
                            # Google refused (the free tier's day limit): not "nothing found",
                            # and no use asking again this round
                            limit = "429" in stats["error"] or "limiet" in stats["error"]
                            note = "daglimiet" if limit else "mislukt"
                            gemini_down = note if limit else ""
                            tried.append({"route": route, "found": 0, "at": at, "note": note})
                            continue
                except Exception as exc:  # noqa: BLE001 - one route down: the next one goes on
                    logger.warning(
                        "research_route_failed",
                        event_id=event_id,
                        route=route,
                        error=str(exc)[:300],
                    )
                    tried.append({"route": route, "found": 0, "at": at, "note": "mislukt"})
                    continue
                tried.append({"route": route, "found": len(finds), "at": at})
            added += sum(1 for find in finds if find.added)
            found_total += 1 if finds else 0
            payload = [find.as_dict() for find in finds]
            result["questions"].append(
                {
                    "kind": question.kind,
                    "question": question.question,
                    "priority": question.priority,
                    "tried": tried,
                    "found": payload,
                }
            )
            if not dry_run:
                await self.questions.record(
                    question.id, round_number=round_number, routes=tried, found=payload
                )
        # Posts the search kept that answer no question are still new sources of the item
        if posts_note is not None:
            added += int(posts_note.get("stored") or 0)
            kept_posts = posts_note.get("kept")
            result["posts"] = {
                "found": posts_note.get("found"),
                "kept": len(kept_posts) if isinstance(kept_posts, list) else 0,
                "stored": posts_note.get("stored"),
                "paid": posts_note.get("paid"),
            }

        stopped: str | None = None
        did_reanalyse = False
        new_questions = 0
        if not dry_run:
            if not picked:
                stopped = "no_questions"
            elif found_total == 0 and added == 0:
                stopped = "nothing_found"
            elif added and reanalysed < chosen.analyses:
                if today["analyses"] >= int(settings["research_daily_analyses"]):
                    stopped = "budget"
                else:
                    did_reanalyse = await self._reanalyse(event_id, correlation_id)
                    if did_reanalyse:
                        synced = await self.questions.sync(event_id)
                        new_questions = synced["new"]
                        result["sync_after"] = synced
                        if not new_questions:
                            stopped = "no_new_questions"
            if stopped is None and reason != REQUEST and own_done + 1 >= chosen.rounds:
                stopped = "max_rounds"
            if stopped is None and not (await self.questions.counts(event_id)).get("open"):
                stopped = "no_questions"
            async with self._sessions()() as session:
                session.add(
                    EventResearchRun(
                        event_id=event_id,
                        round=round_number,
                        level=chosen.name,
                        reason=reason,
                        questions=len(picked),
                        found=found_total,
                        reanalysed=did_reanalyse,
                        stopped=stopped,
                        cost=cost,
                        started_at=now,
                        finished_at=datetime.now(timezone.utc),
                    )
                )
                await session.commit()
        result.update(
            found=found_total,
            added=added,
            reanalysed=did_reanalyse,
            new_questions=new_questions,
            stopped=stopped,
            cost=cost,
        )
        logger.info(
            "research_round",
            event_id=event_id,
            round=round_number,
            level=chosen.name,
            reason=reason,
            questions=len(picked),
            found=found_total,
            added=added,
            reanalysed=did_reanalyse,
            stopped=stopped,
            dry_run=dry_run,
        )
        return result

    def _posts_for(self, question: Any, note: dict[str, Any]) -> list[Find]:
        finds: list[Find] = []
        kept = note.get("kept")
        for entry in kept if isinstance(kept, list) else []:
            if not isinstance(entry, dict) or entry.get("error"):
                continue
            hit = mentions(
                question.kind,
                question.question,
                question.details or {},
                str(entry.get("adds") or ""),
                author=str(entry.get("writer") or ""),
            )
            if hit:
                finds.append(
                    Find(
                        ROUTE_POSTS,
                        str(entry.get("url") or ""),
                        str(entry.get("adds") or ""),
                        str(entry.get("writer") or ""),
                        f"bericht; {hit}",
                        kind="bericht",
                        added=True,
                    )
                )
        return finds[:FINDS_PER_QUESTION]

    async def _reanalyse(self, event_id: int, correlation_id: str | None) -> bool:
        try:
            if self._analyse is not None:
                await self._analyse(event_id)
            else:
                from backend.app.services.insight_service import InsightService

                await InsightService().generate_for_event(event_id, correlation_id=correlation_id)
        except Exception as exc:  # noqa: BLE001 - the finds stay; the next analysis reads them
            logger.warning("research_reanalyse_failed", event_id=event_id, error=str(exc)[:300])
            return False
        return True

    # --- the job --------------------------------------------------------------------------------

    async def run_pending(
        self, *, limit: int = 1, dry_run: bool = False, correlation_id: str | None = None
    ) -> dict[str, Any]:
        """Rounds for the news items that are due, at most ``limit`` and within the day's budget."""

        now = datetime.now(timezone.utc)
        settings = await self._settings()
        today = await self._today(now)
        room = int(settings["research_daily_rounds"]) - today["rounds"]
        todo = await self.pending(now)
        runs: list[dict[str, Any]] = []
        if room <= 0 and not dry_run:
            outcome = {"due": len(todo), "run": 0, "skipped": "dagbudget", "rounds": runs}
            self.last_run = {
                "at": now.isoformat(),
                **{k: v for k, v in outcome.items() if k != "rounds"},
            }
            return outcome
        for entry in todo[: min(limit, room) if not dry_run else limit]:
            runs.append(
                await self.run_round(
                    entry["event_id"],
                    level=entry["level"],
                    reason=entry["reason"],
                    dry_run=dry_run,
                    correlation_id=correlation_id,
                )
            )
        outcome = {"due": len(todo), "run": len(runs), "rounds": runs}
        self.last_run = {"at": now.isoformat(), "due": len(todo), "run": len(runs)}
        return outcome

    async def status(self) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        settings = await self._settings()
        today = await self._today(now)
        async with self._sessions()() as session:
            questions = dict(
                (
                    await session.execute(
                        text("SELECT status, count(*) FROM event_questions GROUP BY 1")
                    )
                ).all()
            )
            stopped = dict(
                (
                    await session.execute(
                        text(
                            "SELECT coalesce(stopped, 'loopt'), count(*) FROM event_research_runs"
                            " WHERE started_at >= :since GROUP BY 1"
                        ),
                        {"since": now - timedelta(days=7)},
                    )
                ).all()
            )
        return {
            "levels": {key: settings[key] for key in settings if key.startswith("research_level_")},
            "today": today,
            "budget": {
                "rounds": int(settings["research_daily_rounds"]),
                "analyses": int(settings["research_daily_analyses"]),
                "gemini": GEMINI_PER_DAY,
            },
            "paid": bool(settings.get("research_paid")),
            "due": len(await self.pending(now)),
            "questions": questions,
            "rounds_last_week": stopped,
            "last_run": self.last_run,
        }


_service: ResearchRoundsService | None = None


def get_research_rounds_service() -> ResearchRoundsService:
    global _service
    if _service is None:
        _service = ResearchRoundsService()
    return _service


__all__ = [
    "LEVELS",
    "Find",
    "Level",
    "Question",
    "ResearchRoundsService",
    "get_research_rounds_service",
    "lead_ids",
    "mentions",
    "next_step",
    "voice_names",
]
