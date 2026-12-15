"""Entity research orchestration (Epic 12 "Wie is dit?", Story 12.7).

One cycle (scheduler job, every 15 minutes):

1. **status**  - pull the research queue of the propaganda model (read-only SQLite) into
   ``entity_research``: queued -> in progress -> finished, with what was found and approved
2. **triage**  - names of recently updated events and names tapped in the app: role, importance,
   coverage in the propaganda model -> ``entity_research`` (private persons are never researched,
   nor artists and athletes without a place in the network)
   **wikidata** - persons without any role cue that may be researched on request: Wikidata says
   whether they only do sport or art, or are a fictional character (then they are not sent)
3. **enqueue** - the most important thin/missing names go to ``POST /api/nieuws/doelen`` within a
   daily budget (automatic names and tapped names have separate budgets)

The rounds of the propaganda-model agent ``nieuws-scout`` and its auto-approval are scheduled by
the propaganda model itself (since 2026-10-07); when the status shows newly approved results, the
pm sync copies the approved graph to Supabase.

The research, every proposal and the approval gates live in the propaganda model; this service
only decides WHO and shows the outcome.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import get_logger
from backend.app.db.models import EntityResearch, EventEntity
from backend.app.nlp.entity_keys import slugify
from backend.app.repositories.entity_research_repo import (
    EntityResearchRepository,
    TriageInputRepository,
)
from backend.app.services.entity_research import priority as prio
from backend.app.services.entity_research.pm_client import (
    PmApiError,
    PmApiRateLimitError,
    PmApiUnavailableError,
    PmClient,
)
from backend.app.services.entity_research.pm_coverage import (
    PmCoverageIndex,
    local_title,
    read_doelen,
    research_outcome,
)
from backend.app.services.entity_research.roles import (
    NO_NETWORK_SUFFIX,
    ONBEKEND,
    ORGANISATIE,
    MentionContext,
    RoleAssessment,
    assess_organisation,
    assess_person,
    classify_word,
    clean_person_name,
    infer_kind,
    is_non_actor,
)
from backend.app.services.entity_research.runner import PmAgentConfig, PmAgentRuns
from backend.app.services.entity_research.wikidata import (
    WikidataClient,
    WikidataUnavailableError,
    WikidataVerdict,
)
from backend.app.services.entity_research.wikidata import verdict as wikidata_verdict
from backend.app.services.entity_research.writers import (
    Writer,
    is_writer_row,
    name_token,
    newest,
    own_name_line,
    writers_of,
)
from backend.app.services.entity_research.writers import ask_again as ask_writer_again
from backend.app.services.entity_research.writers import changed as writer_changed
from backend.app.services.website_requests import pull_requests

logger = get_logger(__name__).bind(component="EntityResearchService")

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]

ACTIVE_STATUSES: tuple[str, ...] = ("wachtrij", "bezig")
FINAL_STATUSES: tuple[str, ...] = ("klaar", "niets_gevonden", "overgeslagen", "twijfel", "fout")
DOEL_TO_STATUS: dict[str, str] = {
    "open": "wachtrij",
    "bezig": "bezig",
    "klaar": "klaar",
    "niets_gevonden": "niets_gevonden",
    "overgeslagen": "overgeslagen",
    "twijfel": "twijfel",
    "fout": "fout",
}
DOEL_REASONS: dict[str, str] = {
    "overgeslagen": "Geen publieke rol gevonden — niet uitgezocht",
    "twijfel": "Meerdere personen met deze naam — niet eenduidig",
    "niets_gevonden": "Geen bronnen gevonden",
    "fout": "Onderzoek mislukt — wordt later opnieuw geprobeerd",
}
LINKEDIN_FOLLOW_UP = "Aanvulling via LinkedIn volgt"
NOT_IN_NEWS = "Niet gevonden in het nieuws — wordt niet uitgezocht"
NO_PUBLIC_ROLE = "Geen publieke rol gevonden in het nieuws — wordt (nog) niet uitgezocht"
REQUEST_WINDOW = timedelta(days=7)
RETRY_FAILED_AFTER = timedelta(days=1)
MAX_MENTIONS_PER_ARTICLE = 6
SUMMARY_LIMIT = 2000
# Kept in ``prominence`` when the triage rewrites it: the Wikidata verdict, the admin's force and
# the rules under which the target was last sent (``sent_version``)
CARRIED_PROMINENCE: tuple[str, ...] = ("wikidata", "forced", "sent_version")
# Raised when the triage rules change: persons that may still be sent and were triaged under older
# rules are assessed again (the watermark alone only re-reads names whose news changed).
# 2 = no place in the network (artists, athletes, Wikidata), "betrokken partij" (2026-10-16)
# 3 = the full name of a mention marked only by its last name, 8 articles read (2026-10-19)
# 4 = organisations too: pieces of sentences and markup are no names, one mention or only sport
#     news is on request, the sentences that name it go along (2026-11-17)
# 5 = media figures count as much as politicians (2026-11-17)
# 6 = opinion makers and talk show hosts are media figures; influencers, vloggers and podcast
#     makers stay on request (2026-11-18)
# 7 = foreign persons are researched, after Dutch ones; whoever is only in entertainment or sport
#     news is on request (politicians excepted); an organisation's name that is an ordinary word
#     or a person's surname is on request (2026-11-18)
TRIAGE_VERSION = 7
# Sentences of the articles that name the entity, sent along as context ("Cultureel Centrum" says
# nothing by itself): at most this many, each at most this long
MAX_MENTION_SENTENCES = 3
MENTION_SENTENCE_CHARS = 280
# News of at most this age goes first in the automatic queue (the owner's rule: current news)
FRESH_NEWS = timedelta(hours=24)
SPORT_EVENT_TYPES: frozenset[str] = frozenset({"sports", "sport"})
LEISURE_EVENT_TYPES: frozenset[str] = SPORT_EVENT_TYPES | {"entertainment"}
_LETTER_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


def _default_read_factory() -> AbstractAsyncContextManager[AsyncSession]:
    from backend.app.db.session import get_sessionmaker

    return get_sessionmaker()()


def _default_write_factory() -> AbstractAsyncContextManager[AsyncSession]:
    from backend.app.db.session import get_sessionmaker

    return get_sessionmaker()()


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _clip(text: str | None, limit: int) -> str | None:
    if not text:
        return None
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def key_kind(key: str) -> str:
    prefix = key.partition(":")[0]
    return prefix if prefix in ("person", "org") else "unknown"


def key_slug(key: str) -> str:
    return key.partition(":")[2] or key


# --------------------------------------------------------------------------------------
# Pure helpers (tested directly)
# --------------------------------------------------------------------------------------


def span_matches(span_text: str, aliases: set[str]) -> bool:
    """Does a NER span refer to the entity? Handles titles inside the span and trailing
    appositions ("Boudewijn de Jong van De Hypotheker"); never surname prefixes."""

    slug = slugify(span_text)
    if not slug:
        return False
    if slug in aliases:
        return True
    words = span_text.split()
    while len(words) > 1 and classify_word(words[0]) is not None:
        words = words[1:]
        if slugify(" ".join(words)) in aliases:
            return True
    return any("-" in alias and slug.startswith(alias + "-") for alias in aliases)


def mention_contexts(
    article: Mapping[str, Any], aliases: set[str], limit: int = MAX_MENTIONS_PER_ARTICLE
) -> list[MentionContext]:
    """Text around the PERSON mentions of the entity in one article (NER offsets)."""

    content = str(article.get("content") or "")
    contexts: list[MentionContext] = []
    for entity in article.get("entities") or []:
        if not isinstance(entity, Mapping) or entity.get("label") != "PERSON":
            continue
        start, end = entity.get("start"), entity.get("end")
        if not isinstance(start, int) or not isinstance(end, int) or not 0 <= start < end:
            continue
        if end > len(content):
            continue  # beyond the prefix that was read
        span = content[start:end]
        if not span_matches(span, aliases):
            continue
        start = _full_name_start(content, start, end, aliases)
        span = content[start:end]
        line_start = start == 0 or content[start - 1] == "\n"
        next_line = None
        if line_start and (end == len(content) or content[end] == "\n"):
            stop = content.find("\n", end + 1)
            next_line = content[end + 1 : stop if stop != -1 else end + 81]
        contexts.append(
            MentionContext(
                before=content[max(0, start - 90) : start],
                after=content[end : end + 120],
                span=span,
                line_start=line_start,
                next_line=next_line,
                outlet=article.get("source_name"),
            )
        )
        if len(contexts) >= limit:
            break
    return contexts


_SENTENCE_END = re.compile(r"[.!?](?=\s|$)|\n")


def _sentence_around(content: str, start: int, end: int) -> str:
    """The sentence that holds ``content[start:end]``, on one line and clipped."""

    begin = 0
    for match in _SENTENCE_END.finditer(content, 0, start):
        begin = match.end()
    stop = _SENTENCE_END.search(content, end)
    sentence = " ".join(content[begin : stop.end() if stop else len(content)].split())
    return _clip(sentence, MENTION_SENTENCE_CHARS) or ""


def mention_sentences(
    articles: Sequence[Mapping[str, Any]],
    name: str,
    aliases: set[str],
    limit: int = MAX_MENTION_SENTENCES,
) -> list[dict[str, Any]]:
    """Sentences that name the entity, for whoever researches it: the first mention of every
    article first (it introduces the name), then later ones. Found by the NER offsets, else by
    the name itself."""

    per_article: list[list[dict[str, Any]]] = []
    seen: set[str] = set()
    for article in articles:
        content = str(article.get("content") or "")
        if not content:
            continue
        offsets: list[tuple[int, int]] = []
        for entity in article.get("entities") or []:
            if not isinstance(entity, Mapping):
                continue
            start, end = entity.get("start"), entity.get("end")
            if not isinstance(start, int) or not isinstance(end, int):
                continue
            if 0 <= start < end <= len(content) and span_matches(content[start:end], aliases):
                offsets.append((start, end))
        if not offsets and name:
            position = content.find(name)
            while position != -1 and len(offsets) < limit + 1:
                offsets.append((position, position + len(name)))
                position = content.find(name, position + len(name))
        found: list[dict[str, Any]] = []
        for start, end in sorted(offsets):
            sentence = _sentence_around(content, start, end)
            if len(sentence) <= len(name) + 3 or sentence in seen:
                continue  # only the name itself (a heading, a caption)
            seen.add(sentence)
            found.append({"bron": article.get("source_name"), "zin": sentence})
        if found:
            per_article.append(found)
    sentences: list[dict[str, Any]] = []
    for rank in range(limit):
        for found in per_article:
            if rank < len(found) and len(sentences) < limit:
                sentences.append(found[rank])
    return sentences


_WORD_BEFORE = re.compile(r"(\S+)\s+$")


def _full_name_start(content: str, start: int, end: int, aliases: set[str]) -> int:
    """Start of the full name when NER marked only its last part: "schilder Wassily [Kandinsky]"
    is a mention of "Wassily Kandinsky", so the title before it counts (2026-10-19)."""

    best, position = start, start
    for _ in range(3):  # "Hans van der [Berg]"
        match = _WORD_BEFORE.search(content[max(0, position - 40) : position])
        if match is None:
            break
        position -= len(match.group(0))
        if slugify(content[position:end]) in aliases:
            best = position
    return best


def authority_slugs(name: str) -> set[str]:
    """Slugs of an LLM authority name: full name and without a parenthetical."""

    slugs = {slugify(name)}
    if "(" in name:
        outer, _, inner = name.partition("(")
        slugs.add(slugify(outer))
        inner = inner.rstrip(") ").strip()
        if inner.isupper() and 2 <= len(inner) <= 12:
            slugs.add(slugify(inner))
    return {slug for slug in slugs if slug}


def matching_authorities(
    authorities: Sequence[Mapping[str, Any]], aliases: set[str], kind: str
) -> list[Mapping[str, Any]]:
    matched: list[Mapping[str, Any]] = []
    for authority in authorities:
        name = str(authority.get("authority") or "").strip()
        if not name:
            continue
        slugs = authority_slugs(name)
        if kind == "person":
            # persons: full-name match only (surname aliases may be ambiguous)
            hit = bool(slugs & {alias for alias in aliases if "-" in alias})
        else:
            hit = bool(slugs & aliases)
        if hit:
            matched.append(authority)
    return matched


@dataclass(slots=True)
class Candidate:
    """Aggregated news presence of one name over its recent events."""

    key: str
    name: str
    kind: str
    aliases: set[str] = field(default_factory=set)
    article_ids: list[int] = field(default_factory=list)
    outlets: set[str] = field(default_factory=set)
    articles: int = 0
    mentions: int = 0
    event_ids: list[int] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    last_seen: datetime | None = None
    canonical: str | None = None  # an actor key resolved to an entity key
    authorities: list[Mapping[str, Any]] = field(default_factory=list)
    event_types: set[str] = field(default_factory=set)
    # Story 14.60: the articles this person wrote (the byline), and whether the news also names
    # him (else his role is the byline's, not a guess from the text)
    writer: Writer | None = None
    mentioned: bool = True

    @property
    def sport_only(self) -> bool:
        """Every news item that names it is sport news."""

        return bool(self.event_types) and self.event_types <= SPORT_EVENT_TYPES

    @property
    def leisure_only(self) -> bool:
        """Every news item that names it is entertainment or sport news."""

        return bool(self.event_types) and self.event_types <= LEISURE_EVENT_TYPES

    @property
    def prominence(self) -> prio.Prominence:
        return prio.Prominence(
            articles=self.articles,
            outlets=len(self.outlets),
            events=len(self.event_ids),
            mentions=self.mentions,
        )


def aggregate_candidates(
    rows: Sequence[EventEntity], max_article_ids: int = 40
) -> dict[str, Candidate]:
    """Group event_entities rows (newest event first) per entity key."""

    candidates: dict[str, Candidate] = {}
    for row in rows:
        candidate = candidates.get(row.entity_key)
        if candidate is None:
            candidate = Candidate(key=row.entity_key, name=row.name, kind=row.kind)
            candidates[row.entity_key] = candidate
        candidate.aliases.update(row.aliases or [])
        candidate.aliases.add(key_slug(row.entity_key))
        for article_id in row.article_ids or []:
            if (
                article_id not in candidate.article_ids
                and len(candidate.article_ids) < max_article_ids
            ):
                candidate.article_ids.append(article_id)
        candidate.outlets.update((row.outlet_counts or {}).keys())
        candidate.articles += int(row.article_count or 0)
        candidate.mentions += int(row.mention_count or 0)
        if row.event_id not in candidate.event_ids:
            candidate.event_ids.append(row.event_id)
            candidate.event_types.add(row.event_type or "")
            if len(candidate.events) < 3:
                candidate.events.append({"slug": row.event_slug, "titel": row.event_title})
        seen = _utc(row.event_last_updated_at)
        if seen and (candidate.last_seen is None or seen > candidate.last_seen):
            candidate.last_seen = seen
    return candidates


def writer_candidate(writer: Writer, max_article_ids: int = 40) -> Candidate:
    """A writer the news does not name (Story 14.60): a candidate from his bylines, with the
    articles and news items he wrote for as his prominence."""

    candidate = Candidate(
        key=writer.key,
        name=writer.name,
        kind="person",
        aliases={key_slug(writer.key)},
        writer=writer,
        mentioned=False,
    )
    for article in writer.articles:
        if len(candidate.article_ids) < max_article_ids:
            candidate.article_ids.append(article.article_id)
        candidate.outlets.add(article.outlet)
        if article.event_id not in candidate.event_ids:
            candidate.event_ids.append(article.event_id)
            candidate.event_types.add(article.event_type or "")
            if len(candidate.events) < 3:
                candidate.events.append({"slug": article.event_slug, "titel": article.event_title})
        seen = _utc(article.event_last_updated_at)
        if seen and (candidate.last_seen is None or seen > candidate.last_seen):
            candidate.last_seen = seen
    candidate.articles = len(writer.articles)
    return candidate


def not_a_name(name: str, articles: Sequence[Mapping[str, Any]]) -> str | None:
    """Why an organisation's name is no name, read from the articles that have it: one word (or
    words in capitals) that the text also uses as an ordinary lowercase word ("Kom", "Verder",
    "HIERONDER DIRECT"), or the surname of a person in the same article ("Wilders" next to
    "Geert Wilders"). The pm agent skipped these one by one (2026-11-18)."""

    tokens = name.split()
    if not tokens or not (len(tokens) == 1 or name.isupper()):
        return None
    lowercase: set[str] = set()
    surnames: set[str] = set()
    for article in articles:
        content = str(article.get("content") or "")
        lowercase.update(word for word in _LETTER_WORD.findall(content) if word.islower())
        for entity in article.get("entities") or []:
            if isinstance(entity, Mapping) and entity.get("label") == "PERSON":
                parts = str(entity.get("text") or "").split()
                if len(parts) > 1:
                    surnames.add(parts[-1])
    if all(token.lower() in lowercase for token in tokens):
        return prio.PLAIN_WORD
    if len(tokens) == 1 and tokens[0] in surnames:
        return prio.PERSON_NAME
    return None


def doel_payload(row: EntityResearch, base_url: str | None = None) -> dict[str, Any]:
    """The research target sent to the propaganda model (``POST /api/nieuws/doelen``)."""

    prominence = row.prominence or {}
    context = dict(prominence.get("context") or {})
    events = context.get("events") or []
    if base_url:
        for event in events:
            if event.get("slug") and not event.get("url"):
                event["url"] = f"{base_url.rstrip('/')}/event/{event['slug']}"
    kind = (
        row.kind if row.kind in ("person", "org") else key_kind(prominence.get("canonical") or "")
    )
    payload: dict[str, Any] = {
        "sleutel": prominence.get("canonical") or row.entity_key,
        "naam": row.name,
        "soort": "persoon" if kind == "person" else "organisatie",
        "rol_categorie": row.role_category,
        "rol_hint": row.role_label,
        "context": {
            "events": events,
            "artikelen": context.get("artikelen") or [],
            "organisaties": context.get("organisaties") or [],
            "rolzinnen": context.get("rolzinnen") or [],
            "zinnen": context.get("zinnen") or [],
        },
        "prioriteit": round(float(row.priority or 0.0), 2),
    }
    if context.get("schrijver"):
        # Story 14.60: the writer of the articles, with his outlet and function
        payload["context"]["schrijver"] = context["schrijver"]
    if row.pm_entity_id:
        payload["entity_id"] = row.pm_entity_id
    return payload


def status_from_doel(doel: Mapping[str, Any]) -> tuple[str, str | None]:
    status = DOEL_TO_STATUS.get(str(doel.get("status") or ""), "wachtrij")
    reason = DOEL_REASONS.get(status)
    if status == "klaar" and doel.get("vervolg") == "linkedin":
        reason = LINKEDIN_FOLLOW_UP
    return status, reason


# --------------------------------------------------------------------------------------
# Service
# --------------------------------------------------------------------------------------


class EntityResearchService:
    """Decides which names are researched and keeps ``entity_research`` in sync."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        read_session_factory: SessionFactory | None = None,
        write_session_factory: SessionFactory | None = None,
        pm_client: PmClient | None = None,
        runner: PmAgentRuns | None = None,
        coverage_loader: Callable[[Path], PmCoverageIndex] | None = None,
        pm_sync: Callable[[], Any] | None = None,
        wikidata: WikidataClient | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self.settings = settings or get_settings()
        self._read = read_session_factory or _default_read_factory
        self._write = write_session_factory or _default_write_factory
        self.pm_client = pm_client or PmClient(
            self.settings.pm_api_base_url, self.settings.pm_agent_token_file
        )
        self.runner = runner or PmAgentRuns(
            PmAgentConfig(
                project_dir=self.settings.propaganda_project_dir,
                python=self.settings.nieuws_scout_python,
                active_start_hour=self.settings.nieuws_scout_active_start_hour,
                active_end_hour=self.settings.nieuws_scout_active_end_hour,
            )
        )
        self._coverage_loader = coverage_loader or PmCoverageIndex.load
        self._pm_sync = pm_sync
        self.wikidata = wikidata or WikidataClient(
            contact=self.settings.entity_research_wikidata_contact
        )
        self._clock = clock
        self._coverage: PmCoverageIndex | None = None
        self._watermark: datetime | None = None
        self._lock = asyncio.Lock()
        self.last_runs: dict[str, dict[str, Any] | None] = {"cycle": None}

    # ------------------------------------------------------------------ helpers
    @property
    def enabled(self) -> bool:
        return bool(self.settings.entity_research_enabled)

    @property
    def db_path(self) -> Path:
        return Path(self.settings.propaganda_db_path)

    def coverage(self) -> PmCoverageIndex | None:
        """The pm coverage index, reloaded when the pm database changed."""

        if not self.db_path.exists():
            return None
        from backend.app.services.propaganda_model_sync import db_fingerprint

        fingerprint = db_fingerprint(self.db_path)
        if self._coverage is None or self._coverage.fingerprint != fingerprint:
            self._coverage = self._coverage_loader(self.db_path)
        return self._coverage

    def _start_of_day(self, now: datetime) -> datetime:
        local = now.astimezone()
        return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    # ------------------------------------------------------------------ cycle
    async def run_cycle(self, correlation_id: str | None = None) -> dict[str, Any]:
        """status -> triage -> enqueue. Never raises for a missing propaganda model."""

        if not self.enabled:
            return {"skipped": True, "reason": "disabled"}
        started, started_at = time.monotonic(), datetime.now(timezone.utc)
        async with self._lock:
            requests = await self.pull_requests()
            status = await self.sync_status()
            triage = await self.triage()
            wikidata = await self.wikidata_check()
            queue = await self.tidy_queue()
            enqueue = await self.enqueue()
        outcome = {
            "skipped": False,
            "requests": requests,
            "status": status,
            "triage": triage,
            "wikidata": wikidata,
            "queue": queue,
            "enqueue": enqueue,
        }
        self.last_runs["cycle"] = {
            "started_at": started_at.isoformat(),
            "duration_seconds": round(time.monotonic() - started, 3),
            **outcome,
        }
        logger.info("entity_research_cycle", correlation_id=correlation_id, **outcome)
        return outcome

    async def pull_requests(self) -> dict[str, Any]:
        """Story INFRA-2: the names readers tapped (written in Supabase) into the local database."""

        if not self.settings.supabase_database_url:
            return {"skipped": "one database"}
        try:
            return await pull_requests("entity_research")
        except Exception as exc:  # the next cycle tries again
            logger.warning("entity_research_pull_failed", error=str(exc)[:300])
            return {"error": str(exc)[:300]}

    # ------------------------------------------------------------------ triage
    async def _stale(self, repo: EntityResearchRepository, limit: int) -> list[EntityResearch]:
        """Persons and organisations that may still be sent (queued, or researchable) but were
        triaged under older rules: queued ones first, then tapped ones, then by priority."""

        stale = [
            row
            for row in await repo.by_status(("nieuw", "wachtrij"))
            if row.kind in ("person", "org")
            and not row.entity_key.startswith("actor:")
            and int((row.prominence or {}).get("triage_version") or 1) < TRIAGE_VERSION
            and (row.prominence or {}).get("decision") in (prio.RESEARCH, prio.ON_REQUEST)
        ]
        stale.sort(key=lambda row: (row.status != "wachtrij", row.last_requested_at is None))
        return stale[:limit]

    async def _load_candidates(
        self, repo: EntityResearchRepository, now: datetime
    ) -> tuple[dict[str, Candidate], dict[str, EntityResearch], list[str], list[str]]:
        """Changed names of recent events, unassessed taps and names triaged under older rules;
        returns (candidates, rows, missing, stale keys)."""

        since = now - timedelta(days=self.settings.entity_research_lookback_days)
        watermark = self._watermark or since
        batch = self.settings.entity_research_triage_batch
        requests = await repo.requests_to_triage(batch)
        keys = await repo.changed_entity_keys(
            computed_after=watermark, updated_after=since, limit=batch
        )
        stale = [row.entity_key for row in await self._stale(repo, batch)]
        latest = await repo.latest_computed_at()
        if latest is not None:
            self._watermark = _utc(latest)

        entity_keys = {*keys, *stale}
        actor_requests: list[EntityResearch] = []
        for row in requests:
            if row.entity_key.startswith("actor:"):
                actor_requests.append(row)
            else:
                entity_keys.add(row.entity_key)
        # Story 14.60: the writers of the news, new since their last assessment (and tapped ones);
        # a writer the news also names is assessed with his mentions
        writers = await self._writers(repo, since, requests)
        assessed = await repo.get_many(writers)
        first = {row.entity_key for row in requests} | set(stale)
        changed_writers = [
            writer.key
            for writer in sorted(newest(list(writers.values())), key=lambda w: w.key not in first)
            if writer.key in first
            or writer_changed(
                writer,
                assessed[writer.key].triaged_at if writer.key in assessed else None,
            )
        ][:batch]
        entity_keys.update(changed_writers)
        # Tapped names are assessed over all their events (the tap may come from an older event)
        rows = await repo.entity_rows(sorted(entity_keys), updated_after=None)
        # tapped and stale names are assessed over all their events
        recent_or_requested = {*(row.entity_key for row in requests), *stale}
        filtered = [
            row
            for row in rows
            if row.entity_key in recent_or_requested
            or (_utc(row.event_last_updated_at) or since) >= since
        ]
        candidates = aggregate_candidates(filtered)
        for key, writer in writers.items():
            if key in candidates:
                candidates[key].writer = writer
        for key in changed_writers:
            if key not in candidates:
                candidates[key] = writer_candidate(writer=writers[key])

        missing: list[str] = []
        for request in actor_requests:
            candidate = await self._resolve_actor(repo, request)
            if candidate is None:
                missing.append(request.entity_key)
            else:
                candidates[request.entity_key] = candidate
        for request in requests:
            if request.entity_key not in candidates and request.entity_key not in missing:
                missing.append(request.entity_key)
        existing = await repo.get_many([*candidates, *missing, *stale])
        return candidates, existing, missing, stale

    async def _writers(
        self,
        repo: EntityResearchRepository,
        since: datetime,
        requests: Sequence[EntityResearch],
    ) -> dict[str, Writer]:
        """The writers of the Dutch articles of the window (Story 14.60), plus a tapped writer's
        articles outside it."""

        writers = writers_of(await repo.writer_articles(fetched_after=since))
        for request in requests:
            key = request.entity_key
            if not key.startswith("person:") or key in writers:
                continue
            name = request.name or key_slug(key).replace("-", " ")
            rows = await repo.writer_articles(name_like=name_token(name), limit=200)
            found = writers_of(rows).get(key)
            if found is not None:
                writers[key] = found
        return writers

    async def _resolve_actor(
        self, repo: EntityResearchRepository, request: EntityResearch
    ) -> Candidate | None:
        """An actor key (LLM authority) tapped on an event page -> its entity or authority."""

        slug = key_slug(request.entity_key)
        if not request.request_event_slug:
            return None
        event_rows = await repo.event_rows_by_slug(request.request_event_slug)
        for row in event_rows:
            if row.kind in ("person", "org") and slug in (row.aliases or []):
                rows = await repo.entity_rows([row.entity_key])
                candidate = aggregate_candidates(rows).get(row.entity_key)
                if candidate is not None:
                    candidate.canonical = row.entity_key
                    candidate.key = request.entity_key
                    return candidate
        event_ids = sorted({row.event_id for row in event_rows})
        if not event_ids:
            return None
        async with self._read() as session:
            authorities = await TriageInputRepository(session).authorities_by_event(event_ids)
        for event_id, items in authorities.items():
            for authority in items:
                name = str(authority.get("authority") or "")
                if slug in authority_slugs(name):
                    kind = (
                        request.kind
                        if request.kind in ("person", "org")
                        else infer_kind(name, str(authority.get("authority_type") or ""))
                    )
                    event = next((row for row in event_rows if row.event_id == event_id), None)
                    return Candidate(
                        key=request.entity_key,
                        name=name,
                        kind=kind,
                        aliases=authority_slugs(name),
                        event_ids=[event_id],
                        events=(
                            [{"slug": event.event_slug, "titel": event.event_title}]
                            if event
                            else []
                        ),
                        articles=1,
                        outlets=set(),
                        authorities=[authority],
                        last_seen=_utc(event.event_last_updated_at) if event else None,
                    )
        return None

    async def _assess(
        self, candidates: Mapping[str, Candidate]
    ) -> dict[str, tuple[RoleAssessment, dict[int, dict[str, Any]]]]:
        """Role assessment per candidate. Reads the start of the articles: for the role cues of
        persons, and for the sentences that name the entity (sent along as context)."""

        max_articles = self.settings.entity_research_max_articles
        person_ids: set[int] = set()
        ref_ids: set[int] = set()
        event_ids: set[int] = set()
        for candidate in candidates.values():
            if not candidate.mentioned:
                continue  # a writer only: his role is the byline's (Story 14.60)
            event_ids.update(candidate.event_ids[:5])
            if candidate.kind == "person":
                person_ids.update(candidate.article_ids[:max_articles])
            else:
                ref_ids.update(candidate.article_ids[:3])
        async with self._read() as session:
            inputs = TriageInputRepository(session)
            wanted = sorted(person_ids | ref_ids)
            articles = await inputs.article_snippets(wanted) if wanted else {}
            authorities = await inputs.authorities_by_event(sorted(event_ids)) if event_ids else {}

        results: dict[str, tuple[RoleAssessment, dict[int, dict[str, Any]]]] = {}
        for key, candidate in candidates.items():
            if not candidate.mentioned and candidate.writer is not None:
                results[key] = (candidate.writer.assessment(), {})
                continue
            matched = list(candidate.authorities)
            for event_id in candidate.event_ids[:5]:
                matched.extend(
                    matching_authorities(
                        authorities.get(event_id, []), candidate.aliases, candidate.kind
                    )
                )
            own = {
                article_id: articles[article_id]
                for article_id in candidate.article_ids[
                    : max_articles if candidate.kind == "person" else 3
                ]
                if article_id in articles
            }
            if candidate.kind == "person":
                contexts = [
                    context
                    for article in own.values()
                    for context in mention_contexts(article, candidate.aliases)
                ]
                assessment = assess_person(contexts, matched)
            else:
                assessment = assess_organisation(matched)
            if candidate.writer is not None and candidate.kind == "person":
                if own_name_line(
                    candidate.writer,
                    outlets=candidate.outlets,
                    category=assessment.category,
                    has_role=bool(assessment.label or assessment.no_network_role),
                ):
                    # only his own outlet names him, as its journalist or without a role: the
                    # name line read as a name in the text. He is the writer
                    candidate.mentioned = False
                    assessment = candidate.writer.assessment(named=assessment)
                else:
                    # the news names him and someone of that name writes: the mention's role stays
                    assessment.evidence = [*assessment.evidence, candidate.writer.also_writes()]
            results[key] = (assessment, own)
        return results

    async def triage(self) -> dict[str, Any]:
        """Assess changed and tapped names; write role, priority and coverage."""

        now = self._clock().astimezone(timezone.utc)
        coverage = self.coverage()
        async with self._write() as session:
            repo = EntityResearchRepository(session)
            candidates, existing, missing, stale = await self._load_candidates(repo, now)
            assessments = await self._assess(candidates) if candidates else {}
            counts: dict[str, int] = defaultdict(int)
            for key, candidate in candidates.items():
                assessment, articles = assessments[key]
                row = existing.get(key)
                requested = bool(
                    row is not None
                    and row.last_requested_at is not None
                    and now - _utc(row.last_requested_at) <= REQUEST_WINDOW
                )
                kind = candidate.kind if candidate.kind in ("person", "org") else "unknown"
                lookup_aliases = {*candidate.aliases, slugify(candidate.name)}
                writer_only = not candidate.mentioned and candidate.writer is not None
                if writer_only:
                    # a writer is linked only with a tie to his outlet (or the exact name and a
                    # journalist's role), never on the name alone (Story 14.60)
                    info = (
                        coverage.lookup_writer(candidate.name, candidate.writer.outlets)
                        if coverage
                        else None
                    )
                else:
                    info = coverage.lookup(lookup_aliases, kind) if coverage else None
                if info is None and coverage and kind == "person" and not writer_only:
                    # a local office holder the register names with initials (Epic 15)
                    info = coverage.lookup_official(
                        candidate.name, assessment.label, assessment.organisations
                    )
                not_in_network = self._not_in_network(assessment, row)
                decision = prio.decide(
                    kind=kind,
                    category=assessment.category,
                    prominence=candidate.prominence,
                    pm_degree=info.degree if info else None,
                    is_foreign=assessment.is_foreign,
                    single_name=kind == "person"
                    and len(clean_person_name(candidate.name).split()) < 2,
                    non_actor=is_non_actor(candidate.name),
                    not_in_network=not_in_network,
                    requested=requested,
                    has_role=bool(assessment.label),
                    sport_only=candidate.sport_only,
                    leisure_only=candidate.leisure_only,
                    not_a_name=(
                        not_a_name(candidate.name, list(articles.values()))
                        if kind == "org" and not assessment.label
                        else None
                    ),
                    min_relations=self.settings.entity_research_min_pm_relations,
                    auto_threshold=self.settings.entity_research_auto_threshold,
                    # a guest writer has a public voice: the agent may look him up on request
                    known_public=writer_only,
                )
                values = self._triage_values(
                    candidate,
                    assessment,
                    decision,
                    articles,
                    info.id if info else None,
                    info.degree if info else None,
                    now,
                )
                if coverage and coverage.is_pending(lookup_aliases):
                    values["prominence"]["pending_in_pm"] = True
                if row is not None:
                    for carried in CARRIED_PROMINENCE:
                        if carried in (row.prominence or {}):
                            values["prominence"][carried] = row.prominence[carried]
                if (
                    not_in_network
                    and decision.decision == prio.SKIP
                    and (decision.reason or "").startswith(not_in_network)
                ):
                    values["prominence"]["not_in_network"] = not_in_network
                if requested and decision.decision == prio.WAIT:
                    # a tap on a name without a known public role: say so instead of "aangevraagd"
                    # (re-assessed when new articles about it arrive)
                    values["status"] = "overgeslagen"
                    values["status_reason"] = NO_PUBLIC_ROLE
                if row is not None and row.status in (*ACTIVE_STATUSES, *FINAL_STATUSES):
                    # research in progress or done: keep its status, refresh the rest
                    if not (row.status == "overgeslagen" and row.pm_doel_id is None):
                        values.pop("status")
                        values.pop("status_reason")
                await repo.upsert(key, values)
                counts[values.get("status", row.status if row else "nieuw")] += 1
            for key in missing:
                row = existing.get(key)
                if row is None or row.status in ACTIVE_STATUSES:
                    continue
                await repo.upsert(
                    key, {"status": "overgeslagen", "status_reason": NOT_IN_NEWS, "triaged_at": now}
                )
                counts["overgeslagen"] += 1
            for key in stale:
                row = existing.get(key)
                if key not in candidates and row is not None:
                    # no news rows left to assess: stamped, so it is not picked again every cycle
                    row.prominence = {**(row.prominence or {}), "triage_version": TRIAGE_VERSION}
            linked = await self._link_register_officials(repo, coverage) if coverage else 0
            await session.commit()
        return {
            "assessed": len(candidates),
            "retriaged": len(stale),
            "not_in_news": len(missing),
            "by_status": dict(counts),
            "register_linked": linked,
        }

    @staticmethod
    def _not_in_network(assessment: RoleAssessment, row: EntityResearch | None) -> str | None:
        """Why a person has no place in the network: the role cues name only an art or sport
        ("Sporter zonder rol in het netwerk"), or, without any cue, Wikidata says so."""

        if assessment.no_network_role:
            return f"{assessment.no_network_role} {NO_NETWORK_SUFFIX}"
        if assessment.category == ONBEKEND and row is not None:
            return ((row.prominence or {}).get("wikidata") or {}).get("reason") or None
        return None

    async def wikidata_check(self) -> dict[str, Any]:
        """Persons without any role cue that may be researched on request (prominent in the news,
        or tapped) are looked up once in Wikidata; an athlete or artist without office or party,
        or a fictional character, is not sent (a queued target is withdrawn by ``tidy_queue``).
        At most ``entity_research_wikidata_per_cycle`` lookups, tapped names first; the lookups
        run outside a database transaction."""

        limit = self.settings.entity_research_wikidata_per_cycle
        if not self.settings.entity_research_wikidata_enabled or limit <= 0:
            return {"skipped": "disabled"}
        now = self._clock().astimezone(timezone.utc)
        async with self._write() as session:
            rows = await EntityResearchRepository(session).people(("nieuw", "wachtrij"), ONBEKEND)
            todo = [
                (row.entity_key, row.name, row.last_requested_at)
                for row in rows
                if (row.prominence or {}).get("decision") == prio.ON_REQUEST
                and "wikidata" not in (row.prominence or {})
            ]
        todo.sort(key=lambda item: item[2] is None)  # tapped first, then by priority
        verdicts: dict[str, WikidataVerdict] = {}
        counts: dict[str, int] = defaultdict(int)
        deadline = time.monotonic() + self.settings.entity_research_wikidata_seconds_per_cycle
        for key, name, _requested in todo[:limit]:
            if time.monotonic() >= deadline:  # paced requests: the rest waits for the next cycle
                break
            try:
                entries = await self.wikidata.lookup(clean_person_name(name))
            except WikidataUnavailableError as exc:
                logger.info("entity_research_wikidata_unavailable", error=str(exc)[:200])
                counts["unavailable"] += 1
                break
            verdicts[key] = wikidata_verdict(entries)
        async with self._write() as session:
            repo = EntityResearchRepository(session)
            current = await repo.get_many(verdicts)
            for key, verdict in verdicts.items():
                row = current.get(key)
                if row is None:
                    continue
                prominence = {**(row.prominence or {}), "wikidata": verdict.as_json(now)}
                if verdict.reason:
                    prominence["not_in_network"] = verdict.reason
                    if row.status == "nieuw":
                        prominence["decision"] = prio.SKIP
                        row.status = "overgeslagen"
                        row.status_reason = f"{verdict.reason} — wordt niet uitgezocht"
                        row.priority = 0.0
                    counts["not_in_network"] += 1
                else:
                    counts["no_verdict"] += 1
                row.prominence = prominence
            await session.commit()
        counts["checked"] = len(verdicts)
        counts["waiting"] = max(0, len(todo) - len(verdicts))
        return dict(counts)

    async def _link_register_officials(
        self, repo: EntityResearchRepository, coverage: PmCoverageIndex
    ) -> int:
        """Epic 15: link local office holders the register names with initials ("B.C.M. Vostermans
        (burgemeester Peel en Maas)") on surname, office and initial or place, also names triaged
        before the model had them. A link with enough relations makes research unnecessary."""

        linked = 0
        for row in await repo.unlinked_people():
            if local_title(row.role_label) is None:
                continue
            context = (row.prominence or {}).get("context") or {}
            places = context.get("organisaties") or []
            info = coverage.lookup_official(row.name, row.role_label, places)
            if info is None:
                continue
            values: dict[str, Any] = {"pm_entity_id": info.id, "pm_degree": info.degree}
            enough = info.degree >= self.settings.entity_research_min_pm_relations
            if row.status == "nieuw" and enough:
                values["status"] = "niet_nodig"
                values["status_reason"] = (
                    f"Staat al in het propagandamodel met {info.degree} verbanden"
                )
            await repo.upsert(row.entity_key, values)
            linked += 1
        return linked

    def _triage_values(
        self,
        candidate: Candidate,
        assessment: RoleAssessment,
        decision: prio.Decision,
        articles: Mapping[int, Mapping[str, Any]],
        pm_entity_id: int | None,
        pm_degree: int | None,
        now: datetime,
    ) -> dict[str, Any]:
        if decision.decision == prio.NOT_NEEDED:
            status = "niet_nodig"
        elif decision.decision == prio.SKIP:
            status = "overgeslagen"
        else:
            status = "nieuw"
        artikelen = [
            {
                "url": article.get("url"),
                "bron": article.get("source_name"),
                "datum": _iso(article.get("published_at")),
            }
            for article in list(articles.values())[:5]
            if article.get("url")
        ]
        published = [
            moment
            for article in articles.values()
            if (moment := _utc(article.get("published_at"))) is not None
        ]
        writer_only = not candidate.mentioned and candidate.writer is not None
        if writer_only:
            artikelen = candidate.writer.article_refs()
            published = [moment] if (moment := candidate.writer.newest_published) else []
        prominence: dict[str, Any] = {
            "articles": candidate.articles,
            "outlets": len(candidate.outlets),
            "events": len(candidate.event_ids),
            "mentions": candidate.mentions,
            "last_seen": _iso(candidate.last_seen),
            "decision": decision.decision,
            "triage_version": TRIAGE_VERSION,
            "confidence": assessment.confidence,
            "context": {
                "events": candidate.events,
                "artikelen": artikelen,
                "organisaties": assessment.organisations,
                "rolzinnen": assessment.evidence,
                "zinnen": mention_sentences(
                    list(articles.values()), candidate.name, candidate.aliases
                ),
            },
        }
        if writer_only:
            prominence["context"]["schrijver"] = candidate.writer.context()
        if published:
            prominence["newest_article"] = _iso(max(published))
        if decision.decision == prio.ON_REQUEST and decision.reason:
            prominence["on_request_reason"] = decision.reason
        if candidate.canonical:
            prominence["canonical"] = candidate.canonical
        kind = candidate.kind if candidate.kind in ("person", "org") else "unknown"
        return {
            "name": _clip(candidate.name, 255) or candidate.key,
            "kind": kind,
            "role_category": (
                assessment.category
                if kind == "person" or assessment.category != ORGANISATIE
                else ORGANISATIE
            ),
            "role_label": _clip(assessment.label, 255),
            "is_foreign": assessment.is_foreign,
            "priority": decision.priority,
            "prominence": prominence,
            "pm_entity_id": pm_entity_id,
            "pm_degree": pm_degree,
            "status": status,
            "status_reason": (
                decision.reason if status != "nieuw" or decision.decision == prio.WAIT else None
            ),
            "triaged_at": now,
        }

    # ------------------------------------------------------------------ queue
    async def tidy_queue(self) -> dict[str, int]:
        """Queued targets the scout did not pick up yet, against the model as it is now (the
        registers add names every week). Withdrawn when no longer needed: the model has the name
        with enough relations, or it is no actor ("KIJK OOK", "bond"), or
        an artist or athlete without a place in the network (unless the admin forced it); scout
        rounds are scarce. A name the model has with few relations gets its node on the
        target, so the scout adds to it instead of making a second one."""

        coverage = self.coverage()
        minimum = self.settings.entity_research_min_pm_relations
        counts: dict[str, int] = defaultdict(int)
        async with self._write() as session:
            repo = EntityResearchRepository(session)
            for row in await repo.by_status(("wachtrij",)):
                if row.pm_doel_id is None:
                    continue
                kind = row.kind if row.kind in ("person", "org") else None
                info = None
                if coverage and is_writer_row(row.prominence):
                    # a writer: only with a tie to his outlet (Story 14.60)
                    context = (row.prominence or {}).get("context") or {}
                    info = coverage.lookup_writer(row.name, context.get("organisaties") or [])
                elif coverage:
                    names = {row.name, clean_person_name(row.name), key_slug(row.entity_key)}
                    info = coverage.lookup(names, kind)
                    if info is None and kind == "person":
                        context = (row.prominence or {}).get("context") or {}
                        info = coverage.lookup_official(
                            row.name, row.role_label, context.get("organisaties") or []
                        )
                if info is not None and info.degree >= minimum:
                    pm_status, status = "klaar", "niet_nodig"
                    reason = f"Staat al in het propagandamodel met {info.degree} verbanden"
                elif is_non_actor(row.name):
                    pm_status, status = "overgeslagen", "overgeslagen"
                    reason = "Geen actor (zinsdeel, opmaakrest, fotocredit of los woord)"
                elif (
                    kind == "person"
                    and (row.prominence or {}).get("not_in_network")
                    and not (row.prominence or {}).get("forced")
                ):
                    pm_status, status = "overgeslagen", "overgeslagen"
                    reason = f"{row.prominence['not_in_network']} — wordt niet uitgezocht"
                elif (
                    kind is not None
                    and row.last_requested_at is None
                    and not (row.prominence or {}).get("forced")
                    and (row.prominence or {}).get("triage_version") == TRIAGE_VERSION
                    and (row.prominence or {}).get("decision") == prio.ON_REQUEST
                    and (row.prominence or {}).get("on_request_reason") in prio.HELD_REASONS
                ):
                    # queued by itself under older rules; now it only goes on request. It waits
                    # as "nieuw" again: a tap, a second article or a role in the analysis sends it
                    pm_status, status = "overgeslagen", "nieuw"
                    reason = row.prominence["on_request_reason"]
                elif info is not None and row.pm_entity_id != info.id:
                    row.pm_entity_id, row.pm_degree = info.id, info.degree
                    try:
                        await self.pm_client.enqueue(doel_payload(row))
                    except PmApiUnavailableError as exc:
                        logger.warning("entity_research_pm_unavailable", error=str(exc))
                        counts["pm_unavailable"] += 1
                        break
                    except PmApiError as exc:
                        logger.info(
                            "entity_research_link_failed", key=row.entity_key, error=str(exc)
                        )
                        counts["refused"] += 1
                        continue
                    counts["linked"] += 1
                    continue
                else:
                    # queued before the sentences went along: send the target once more, so the
                    # scout reads which "Cultureel Centrum" is meant
                    prominence = row.prominence or {}
                    if prominence.get("sent_version") != TRIAGE_VERSION and (
                        prominence.get("context") or {}
                    ).get("zinnen"):
                        try:
                            await self.pm_client.enqueue(doel_payload(row))
                        except PmApiUnavailableError as exc:
                            logger.warning("entity_research_pm_unavailable", error=str(exc))
                            counts["pm_unavailable"] += 1
                            break
                        except PmApiError as exc:
                            logger.info(
                                "entity_research_context_failed", key=row.entity_key, error=str(exc)
                            )
                            counts["refused"] += 1
                            continue
                        row.prominence = {**prominence, "sent_version": TRIAGE_VERSION}
                        counts["context"] += 1
                    continue
                try:
                    await self.pm_client.withdraw(
                        row.pm_doel_id,
                        pm_status,
                        f"Ingetrokken door de nieuws-app: {reason}.",
                        info.id if pm_status == "klaar" and info is not None else None,
                    )
                except PmApiUnavailableError as exc:
                    logger.warning("entity_research_pm_unavailable", error=str(exc))
                    counts["pm_unavailable"] += 1
                    break
                except PmApiError as exc:  # claimed by the scout in the meantime
                    logger.info(
                        "entity_research_withdraw_refused", key=row.entity_key, error=str(exc)
                    )
                    counts["refused"] += 1
                    continue
                if status == "nieuw":
                    row.status, row.status_reason, row.queued_at = status, None, None
                    counts["op_verzoek"] += 1
                    continue
                row.status, row.status_reason = status, reason
                if pm_status == "klaar" and info is not None:
                    row.pm_entity_id, row.pm_degree = info.id, info.degree
                counts[status] += 1
            await session.commit()
        return dict(counts)

    # ------------------------------------------------------------------ enqueue
    @staticmethod
    def _news_age(row: EntityResearch, now: datetime) -> timedelta | None:
        """How long ago the newest article that names it was published (else when its news item
        last changed, which maintenance and re-analyses move)."""

        prominence = row.prominence or {}
        for field_name in ("newest_article", "last_seen"):
            value = prominence.get(field_name)
            if not value:
                continue
            try:
                moment = _utc(datetime.fromisoformat(str(value)))
            except ValueError:
                continue
            if moment is not None:
                return now - moment
        return None

    @staticmethod
    def _newest_article(row: EntityResearch) -> datetime | None:
        value = (row.prominence or {}).get("newest_article")
        try:
            return _utc(datetime.fromisoformat(str(value))) if value else None
        except ValueError:
            return None

    def _is_fresh(self, row: EntityResearch, now: datetime) -> bool:
        age = self._news_age(row, now)
        return age is not None and age <= FRESH_NEWS

    @staticmethod
    def _writers_in_turn(
        candidates: list[tuple[bool, EntityResearch]], room: int
    ) -> list[tuple[bool, EntityResearch]]:
        """The order with the writers past the day's number at the end (Story 14.60): a writer
        outranks a name of the news (a journalist with an outlet scores 85 to 105, a name 60
        to 65), so without it the writers of the day take every free place. At the end they
        get the places no other name asks for. A tapped writer keeps his turn."""

        in_turn: list[tuple[bool, EntityResearch]] = []
        after: list[tuple[bool, EntityResearch]] = []
        for item in candidates:
            row = item[1]
            if row.last_requested_at is None and is_writer_row(row.prominence):
                if room <= 0:
                    after.append(item)
                    continue
                room -= 1
            in_turn.append(item)
        return [*in_turn, *after]

    @staticmethod
    async def _writers_queued(repo: EntityResearchRepository, since: datetime) -> int:
        """How many writers went to the queue by themselves since a moment."""

        return sum(1 for row in await repo.queued_since(since) if is_writer_row(row.prominence))

    async def enqueue(self, only_key: str | None = None, *, force: bool = False) -> dict[str, Any]:
        """Queue research targets in the propaganda model within the daily budgets."""

        now = self._clock().astimezone(timezone.utc)
        today = self._start_of_day(now)
        cooldown = timedelta(days=self.settings.entity_research_cooldown_days)
        lookback = timedelta(days=self.settings.entity_research_lookback_days)
        queued = 0
        skipped: dict[str, int] = defaultdict(int)
        async with self._write() as session:
            repo = EntityResearchRepository(session)
            # By itself: the queue is topped up to a fixed size every cycle, so the scout always
            # finds the names of the newest news (a day's worth at once went stale in the queue)
            waiting = sum(
                1 for row in await repo.by_status(ACTIVE_STATUSES) if row.last_requested_at is None
            )
            budget_auto = min(
                self.settings.entity_research_daily_targets
                - await repo.count_queued_since(today, requested=False),
                self.settings.entity_research_queue_size - waiting,
            )
            budget_requests = (
                self.settings.entity_research_daily_requests
                - await repo.count_queued_since(today, requested=True)
            )
            if only_key:
                rows = list((await repo.get_many([only_key])).values())
            else:
                rows = await repo.by_status(("nieuw", "klaar", "niets_gevonden", "fout"))
            candidates: list[tuple[bool, EntityResearch]] = []
            for row in rows:
                decision = (row.prominence or {}).get("decision")
                requested = (
                    row.last_requested_at is not None
                    and now - _utc(row.last_requested_at) <= REQUEST_WINDOW
                )
                # a target the news app withdrew itself is opened again when it qualifies later
                again = row.status != "nieuw" or row.pm_doel_id is not None
                if not force:
                    if (row.prominence or {}).get("pending_in_pm"):
                        skipped["pending_in_pm"] += 1
                        continue
                    if row.status in ("klaar", "niets_gevonden"):
                        researched = _utc(row.researched_at)
                        thin = (
                            row.pm_degree is None
                            or row.pm_degree < self.settings.entity_research_min_pm_relations
                        )
                        if is_writer_row(row.prominence):
                            # a writer: only when he wrote again since and a quarter went by
                            # (the agent often finds only his place at the outlet, Story 14.60)
                            if not (
                                thin
                                and ask_writer_again(
                                    researched_at=researched,
                                    newest_article=self._newest_article(row),
                                    now=now,
                                )
                            ):
                                continue
                        elif not (researched and now - researched >= cooldown and thin):
                            continue
                    if row.status == "fout":
                        researched = _utc(row.researched_at)
                        if researched and now - researched < RETRY_FAILED_AFTER:
                            continue
                    if decision == prio.RESEARCH or (requested and decision == prio.ON_REQUEST):
                        pass
                    else:
                        continue
                    if not requested and row.status == "nieuw":
                        # by itself only what the current rules let through, about recent news
                        if int((row.prominence or {}).get("triage_version") or 1) < TRIAGE_VERSION:
                            skipped["old_rules"] += 1
                            continue
                        age = self._news_age(row, now)
                        if age is None or age > lookback:
                            skipped["old_news"] += 1
                            continue
                candidates.append((again, row))
            # tapped names first, then names of today's news, then by priority
            candidates.sort(
                key=lambda item: (
                    item[1].last_requested_at is None,
                    not self._is_fresh(item[1], now),
                    -(item[1].priority or 0.0),
                    item[1].entity_key,
                )
            )
            # the day's writers first, the other writers after every other name
            candidates = self._writers_in_turn(
                candidates,
                self.settings.entity_research_daily_writers
                - await self._writers_queued(repo, today),
            )
            for again, row in candidates:
                requested = row.last_requested_at is not None
                if not force:
                    if requested and budget_requests <= 0:
                        skipped["budget_requests"] += 1
                        continue
                    if not requested and budget_auto <= 0:
                        skipped["budget_auto"] += 1
                        continue
                try:
                    response = await self.pm_client.enqueue(doel_payload(row), again=again or force)
                except PmApiUnavailableError as exc:
                    logger.warning("entity_research_pm_unavailable", error=str(exc))
                    skipped["pm_unavailable"] += 1
                    break
                except PmApiRateLimitError:
                    skipped["rate_limited"] += 1
                    break
                except PmApiError as exc:
                    logger.warning(
                        "entity_research_enqueue_failed", key=row.entity_key, error=str(exc)
                    )
                    skipped["error"] += 1
                    continue
                doel = response.get("doel") or {}
                if response.get("finished"):
                    status, reason = status_from_doel(doel)
                    row.status, row.status_reason = status, reason
                    row.pm_doel_id = doel.get("id") or row.pm_doel_id
                    skipped["already_finished"] += 1
                    continue
                row.status = "wachtrij"
                row.status_reason = None
                row.pm_doel_id = doel.get("id") or row.pm_doel_id
                row.queued_at = now
                row.prominence = {**(row.prominence or {}), "sent_version": TRIAGE_VERSION}
                if force:
                    # the admin's choice: the queue is not tidied of it
                    row.prominence = {**(row.prominence or {}), "forced": now.isoformat()}
                queued += 1
                if requested:
                    budget_requests -= 1
                else:
                    budget_auto -= 1
            await session.commit()
        return {"queued": queued, "skipped": dict(skipped)}

    # ------------------------------------------------------------------ status
    async def sync_status(self) -> dict[str, Any]:
        """Pull the research queue of the propaganda model into entity_research."""

        if not self.db_path.exists():
            return {"skipped": True, "reason": "pm_db_missing"}
        now = self._clock().astimezone(timezone.utc)
        coverage = self.coverage()
        updated = 0
        auto_approved = 0
        async with self._write() as session:
            repo = EntityResearchRepository(session)
            recent_final = [
                row
                for row in await repo.by_status(("klaar",))
                if row.researched_at and now - _utc(row.researched_at) <= timedelta(days=2)
            ]
            rows = [*await repo.by_status(ACTIVE_STATUSES), *recent_final]
            by_sleutel: dict[str, list[EntityResearch]] = defaultdict(list)
            for row in rows:
                by_sleutel[(row.prominence or {}).get("canonical") or row.entity_key].append(row)
            doelen = read_doelen(self.db_path, sleutels=sorted(by_sleutel)) if by_sleutel else []
            if doelen is None:
                return {"skipped": True, "reason": "pm_queue_missing"}
            for doel in doelen:
                for row in by_sleutel.get(str(doel.get("sleutel")), []):
                    status, reason = status_from_doel(doel)
                    changed = status != row.status
                    row.status, row.status_reason = status, reason
                    row.pm_doel_id = doel.get("id") or row.pm_doel_id
                    if status in FINAL_STATUSES:
                        outcome = research_outcome(
                            self.db_path, doel.get("resultaat"), name=row.name, kind=row.kind
                        )
                        previous = int((row.found or {}).get("auto_approved") or 0)
                        row.found = outcome.as_found()
                        auto_approved += max(0, outcome.auto_approved - previous)
                        row.summary = _clip(doel.get("verslag"), SUMMARY_LIMIT)
                        entity_id = outcome.main_entity_id or doel.get("entity_id")
                        if entity_id:
                            row.pm_entity_id = int(entity_id)
                        if changed or row.researched_at is None:
                            row.researched_at = now
                        if coverage and row.pm_entity_id in coverage.entities:
                            row.pm_degree = coverage.entities[row.pm_entity_id].degree
                    updated += 1
            await session.commit()
        if auto_approved:
            await self._trigger_pm_sync()
        return {"updated": updated, "new_auto_approved": auto_approved}

    async def _trigger_pm_sync(self) -> None:
        """Copy newly approved graph elements to Supabase right away (the sync skips when the pm
        database did not change)."""

        try:
            if self._pm_sync is not None:
                result = self._pm_sync()
            else:
                from backend.app.services.propaganda_model_sync import get_propaganda_sync_service

                result = get_propaganda_sync_service().sync(correlation_id="entity-research")
            if asyncio.iscoroutine(result):
                await result
        except Exception as exc:  # the hourly sync job catches up
            logger.warning("entity_research_pm_sync_failed", error=str(exc))

    # ------------------------------------------------------------------ admin
    async def research_key(self, key: str, correlation_id: str | None = None) -> dict[str, Any]:
        """Admin: assess one name now and queue it (bypasses budgets and cooldown)."""

        key = key.strip().lower()
        now = self._clock().astimezone(timezone.utc)
        async with self._lock:
            async with self._write() as session:
                repo = EntityResearchRepository(session)
                row = (await repo.get_many([key])).get(key)
                if row is None:
                    rows = await repo.entity_rows([key])
                    writer = None
                    if not rows and key.startswith("person:"):
                        # the writer of an article (Story 14.60)
                        found = await repo.writer_articles(
                            name_like=name_token(key_slug(key).replace("-", " ")), limit=200
                        )
                        writer = writers_of(found).get(key)
                    if not rows and writer is None and not key.startswith("actor:"):
                        return {"key": key, "found": False, "reason": NOT_IN_NEWS}
                    name = (
                        rows[0].name
                        if rows
                        else writer.name if writer else key_slug(key).replace("-", " ")
                    )
                    await repo.upsert(key, {"name": name, "kind": key_kind(key)})
                    await session.commit()
            async with self._write() as session:
                repo = EntityResearchRepository(session)
                row = (await repo.get_many([key])).get(key)
                if row is not None:
                    row.last_requested_at = now
                    row.requested_count = (row.requested_count or 0) + 1
                    row.triaged_at = None
                    await session.commit()
            triage = await self.triage()
            async with self._write() as session:
                row = (await EntityResearchRepository(session).get_many([key])).get(key)
                blocked = (
                    row is None
                    or row.status in ("niet_nodig",)
                    or (
                        # the admin may force a name without a known role or an artist/athlete
                        # (the agent checks the public role first); private persons stay blocked
                        row.status == "overgeslagen"
                        and row.pm_doel_id is None
                        and row.status_reason != NO_PUBLIC_ROLE
                        and not (row.prominence or {}).get("not_in_network")
                    )
                )
            enqueue = (
                {"queued": 0, "skipped": {"not_eligible": 1}}
                if blocked
                else await self.enqueue(key, force=True)
            )
        async with self._write() as session:
            row = (await EntityResearchRepository(session).get_many([key])).get(key)
        logger.info("entity_research_key", correlation_id=correlation_id, key=key)
        return {
            "key": key,
            "found": row is not None,
            "status": row.status if row else None,
            "status_reason": row.status_reason if row else None,
            "role_category": row.role_category if row else None,
            "priority": row.priority if row else None,
            "triage": triage,
            "enqueue": enqueue,
        }

    async def status(self) -> dict[str, Any]:
        async with self._write() as session:
            repo = EntityResearchRepository(session)
            counts = await repo.counts_by_status()
            now = self._clock().astimezone(timezone.utc)
            today = self._start_of_day(now)
            queued_auto = await repo.count_queued_since(today, requested=False)
            queued_requests = await repo.count_queued_since(today, requested=True)
            queued_writers = await self._writers_queued(repo, today)
        return {
            "enabled": self.enabled,
            "pm_db": str(self.db_path),
            "pm_db_exists": self.db_path.exists(),
            "pm_server": await self.pm_client.health(),
            "pm_token_present": Path(self.settings.pm_agent_token_file).exists(),
            "counts": counts,
            "budget": {
                "auto_today": queued_auto,
                "auto_max": self.settings.entity_research_daily_targets,
                # of the automatic ones: writers, and how many go before the other names
                "writers_today": queued_writers,
                "writers_first": self.settings.entity_research_daily_writers,
                "requests_today": queued_requests,
                "requests_max": self.settings.entity_research_daily_requests,
            },
            "runner": self.runner.status(),
            "linkedin": await self.runner.linkedin_status(),
            "last_runs": dict(self.last_runs),
            "watermark": _iso(self._watermark),
        }


_service: EntityResearchService | None = None


def get_entity_research_service() -> EntityResearchService:
    global _service
    if _service is None:
        _service = EntityResearchService()
    return _service


__all__ = [
    "Candidate",
    "EntityResearchService",
    "aggregate_candidates",
    "authority_slugs",
    "doel_payload",
    "get_entity_research_service",
    "key_kind",
    "key_slug",
    "matching_authorities",
    "mention_contexts",
    "span_matches",
    "status_from_doel",
]
