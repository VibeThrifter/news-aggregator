"""Service for hybrid scoring and event assignment."""

from __future__ import annotations

from array import array
import asyncio
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import and_, exists, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.config import get_settings
from backend.app.core.logging import get_logger
from backend.app.db.models import (
    Article,
    Event,
    EventArticle,
    EventDocument,
    EventSecondLook,
    NewsSource,
)
from backend.app.db.session import get_sessionmaker
from backend.app.db.supabase import get_frontend_sessionmaker
from backend.app.events.scoring import (
    ArticleFeatures,
    EventFeatures,
    ScoreBreakdown,
    ScoreParameters,
    compute_hybrid_score,
)
from backend.app.events.maintenance import first_moment, refresh_centroid, refresh_seed_text
from backend.app.repositories import EventRepository, InsightRepository
from backend.app.services.event_stories import link_follows, mark_merged
from backend.app.services.insight_service import INSIGHT_REFRESH_TTL, InsightService
from backend.app.services.talkshow_flags import (
    TALKSHOW_MEDIA_TYPE,
    is_talkshow_article,
    reanalyse_on,
)
from backend.app.llm.client import BaseLLMClient, LLMResponse
from backend.app.llm.providers import NEWS_PIPELINE_PRIORITY, StepLLMClient

if TYPE_CHECKING:
    from backend.app.services.vector_index import VectorCandidate, VectorIndexService

logger = get_logger(__name__)

# The LLM judges every candidate that may be the same news, not only those with a high score.
# Measured on 2026-10-08 (230 pairs of articles of different outlets in different events, 30 hours):
# the hybrid score of articles on the same news ranged from 0.14 to 0.78, mostly under the 0.55 at
# which the LLM was asked, because outlets name different people and places (the entity penalty).
# Shared words (tf-idf) separate them best: the same news shares at least about 0.2, short texts
# that merely look alike (teasers, cartoons, columns) less than 0.15
LLM_ASK_MIN_EMBEDDING = 0.70
LLM_ASK_MIN_TFIDF = 0.20
# ... or the same people and places with some shared words (an article with a short text)
LLM_ASK_ENTITY_EMBEDDING = 0.60
LLM_ASK_MIN_ENTITIES = 0.20
LLM_ASK_ENTITY_TFIDF = 0.10
# ... or titles that share two distinctive words ("BAM koopt bouwbedrijf ..." and "Bouwbedrijf BAM
# koopt ..."): of the pairs above, those with two shared title words were the same news but for one,
# also where outlets' boilerplate ("Luister ook naar onze podcast", a cookie notice) kept the
# shared words of the text low
LLM_ASK_TITLE_EMBEDDING = 0.55
LLM_ASK_MIN_TITLE_WORDS = 2
# ... or titles that share three distinctive words, whatever the embeddings say. An article whose
# text is short (RTL often stores only its lead, about 200 characters) or wrong (page furniture of
# NU.nl) lies far from the full articles on the same news: on 2026-11-18 the embeddings of "KNVB-
# directeur De Jong vindt optreden Oranje 'onacceptabel'" (RTL, 193 characters) and of the Telegraaf
# article on it were 0.5 apart from every item, so nobody asked. In three days 391 pairs of articles
# of different outlets, published within a day of each other, shared three title words and stood in
# different items: the 84 with five or more were nearly all the same news, those with three or
# four the same news and look-alikes both. The LLM decides
LLM_ASK_TITLE_WORDS_ALONE = 3
# An item that holds such an article of the last two days is a candidate, also when it is not among
# the nearest items by embedding (a week with fifteen items on Oranje-Duitsland fills those)
# A supplementary source (the magazines, backend/app/feeds/magazines.py, 2026-12-07; since
# 2026-12-12 also a column, opinion piece or review of any outlet, ``opinion_kind``) joins news
# that is there and never starts a news item: on its own it would be an item without a main
# source, which the front page never shows but which still costs an analysis. Without news to
# join, the catch-up asks again after this many hours (a scoop the newspapers take over later),
# while the article is current news; not every 15 minutes, which would ask the LLM each time
SUPPLEMENTARY_RETRY_HOURS = 6


def is_supplementary(article: Article) -> bool:
    """True for an article of a source that only joins news (its reader sets ``supplementary``)."""
    return bool((article.source_metadata or {}).get("supplementary"))


def joins_main_only(article: Article) -> bool:
    """True for an article that joins only an item holding a main source's article (the regional
    outlets, owner 2026-12-11: "als ze te maken hebben met de hoofdbronnen")."""
    return bool((article.source_metadata or {}).get("joins_main_only"))


TITLE_CANDIDATE_WINDOW = timedelta(hours=48)
TITLE_CANDIDATE_LIMIT = 5
TITLE_STOPWORDS = frozenset(
    """voor naar door over zijn deze niet meer weer toch maar want omdat zoals tegen onder tussen
    tijdens sinds zonder bijna veel heel alle alles iets niets moet moeten kunnen wordt worden werd
    werden heeft hebben hadden gaat gaan komt komen zegt zeggen eerste nieuwe nieuw grote groot hier
    daar waar wanneer waarom welke zich zelf onze jouw""".split()
)
# Without the LLM's verdict an article waits for the next round instead of starting an event of
# its own, but only while its news is younger than this. The catch-up only looks at news of the
# last 24 hours (ingest_service.CURRENT_NEWS_HOURS), so it decides on scores in the hours between,
# instead of leaving the article without an event for good
DEFER_MAX_AGE = timedelta(hours=20)


@dataclass(frozen=True)
class LLMEventDecision:
    """What the LLM said about an article: an existing event, a new event, or nothing usable."""

    event_id: int | None = None
    new_event: bool = False
    # On a new event: the candidate whose story it continues with a new occurrence (FOLLOWS)
    follows_event_id: int | None = None

    @property
    def decided(self) -> bool:
        return self.event_id is not None or self.new_event


@dataclass(frozen=True)
class _Scored:
    """A candidate event with the article's scores against it."""

    event: Event
    breakdown: ScoreBreakdown
    score: float  # The final score plus the location, date and source affinity boosts
    requires_llm: bool  # Entity overlap so low that only the LLM may join them
    affinity: float  # Source affinity boost (Een Blik op de NOS)
    location_boost: float
    date_boost: float
    type_mismatch: bool
    # Most distinctive words the article's title shares with the title of the event or one of its articles
    shared_title_words: int = 0
    # Crime news whose places differ: only the LLM may join them, never the scores alone
    place_mismatch: bool = False


@dataclass(frozen=True)
class _Decision:
    """Where an article goes: an existing event, a new one, or later (``defer``)."""

    event: Event | None = None
    breakdown: ScoreBreakdown | None = None
    score: float = 0.0
    location_boost: float = 0.0
    date_boost: float = 0.0
    # The LLM's verdict decided (a join, or a new event)
    by_llm: bool = False
    defer: bool = False
    threshold: float = 0.0
    # A new event that continues the story of this item (the LLM's FOLLOWS, Story 14.54)
    follows_event_id: int | None = None
    # The candidates the LLM was shown, per item its id and number of articles; empty when the
    # LLM was not asked. A new item keeps it on its seed link, so the second look only asks again
    # when there is something new to show (Story 14.54)
    asked: list[dict] = field(default_factory=list)

    @classmethod
    def join(
        cls,
        candidate: _Scored,
        *,
        threshold: float,
        by_llm: bool,
        asked: list[dict] | None = None,
    ) -> "_Decision":
        return cls(
            event=candidate.event,
            breakdown=candidate.breakdown,
            score=candidate.score,
            location_boost=candidate.location_boost,
            date_boost=candidate.date_boost,
            by_llm=by_llm,
            threshold=threshold,
            asked=list(asked or []),
        )

    def asked_note(self, llm_enabled: bool) -> list[dict] | None:
        """What a new item notes of its candidates: those the LLM was shown when its verdict
        started the item, none ([]) when nothing was worth showing, and no note (None) when the
        LLM was asked and gave no verdict (it judged nothing) or there is no LLM."""

        if self.by_llm:
            return list(self.asked)
        if not self.asked and llm_enabled:
            return []
        return None


@dataclass(frozen=True)
class _Candidates:
    """An article's candidate items before the LLM's verdict (``EventService._candidates``)."""

    scored: list[_Scored]
    # Those the LLM should judge (see LLM_ASK_*), and the ones it is shown (EVENT_LLM_TOP_N)
    worth_asking: list[_Scored]
    shortlist: list[_Scored]
    event_articles_map: dict[int, list[Article]]

    def shown(self) -> list[dict]:
        return [
            {"event_id": c.event.id, "articles": len(self.event_articles_map.get(c.event.id, []))}
            for c in self.shortlist
        ]

    def nothing_new_since(self, note: Sequence[Mapping]) -> bool:
        """Whether every candidate worth asking now was shown then (``note``, see
        ``_Decision.asked``) and has no more articles than then: the LLM would see what it saw."""

        seen: dict[int, int] = {}
        for entry in note:
            if isinstance(entry, Mapping) and entry.get("event_id") is not None:
                seen[int(entry["event_id"])] = int(entry.get("articles") or 0)
        for candidate in self.worth_asking:
            event_id = candidate.event.id
            if event_id not in seen:
                return False
            if len(self.event_articles_map.get(event_id, [])) > seen[event_id]:
                return False
        return True


@dataclass(frozen=True)
class EventAssignmentResult:
    """Outcome of an event assignment decision."""

    article_id: int
    event_id: int
    created: bool
    score: float
    threshold: float
    breakdown: Dict[str, float]


# --- The second look (Story 14.54) ---------------------------------------------------------------


def _newspaper(international: bool | None, metadata: Mapping | None) -> bool:
    metadata = metadata if isinstance(metadata, Mapping) else {}
    talkshow = metadata.get("media_type") == TALKSHOW_MEDIA_TYPE or bool(metadata.get("talkshow"))
    # A press release (Story 14.56) is the sender's own text, never a newspaper
    release = metadata.get("media_type") == "persbericht"
    return not international and not talkshow and not release and not metadata.get("supplementary")


def is_newspaper_article(article: Article) -> bool:
    """A Dutch article of a newspaper, broadcaster or site: no foreign article, no talk show
    piece, no supplementary source. The second look counts and judges these; the others move
    along with them."""

    return _newspaper(article.is_international, article.source_metadata)


def second_look_moment(value: str | None) -> datetime | None:
    """A moment given to the second look (admin route, CLI): a date (its midnight) or an ISO
    time; without a zone, Amsterdam's (the news's days). Raises ValueError."""

    if value is None or not value.strip():
        return None
    moment = datetime.fromisoformat(value.strip())
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=PROMPT_TIMEZONE)
    return moment.astimezone(timezone.utc)


@dataclass(frozen=True)
class _LookItem:
    """An item the second look may judge."""

    event_id: int
    title: str | None
    first_seen_at: datetime


@dataclass
class _LookPlan:
    """What the second look decided about one item (``EventService._second_look_plan``)."""

    outcome: str | None = None  # None: not judged now (gone meanwhile, or the round stops)
    stop: str | None = None  # why the round stops (llm_unavailable, max_asks)
    reason: str | None = None  # why kept_unchanged or skipped
    calls: int = 0  # LLM calls
    # Per newspaper article (earliest first) the item its verdict puts it in, None: it stays
    verdicts: list[tuple[int, int | None]] = field(default_factory=list)
    rest: list[int] = field(default_factory=list)  # the other articles of the item
    follows: int | None = None  # the item a kept item now follows in its story
    lines: dict[int, dict] = field(default_factory=dict)  # per article what the report shows
    targets: dict[int, dict] = field(default_factory=dict)  # per target item what it shows
    report: dict = field(default_factory=dict)

    @property
    def main_target(self) -> int | None:
        """When every newspaper article leaves: the item that got the most (on a tie the
        earliest article's), which gets the rest too. None when one stays."""

        chosen = [target_id for _, target_id in self.verdicts]
        if not chosen or any(target_id is None for target_id in chosen):
            return None
        counts = Counter(chosen)
        return max(counts, key=lambda target_id: (counts[target_id], -chosen.index(target_id)))

    def move(self, from_event: int, article_id: int, target_id: int) -> dict:
        line = self.lines.get(article_id, {})
        return {
            "article_id": article_id,
            "source": line.get("source"),
            "title": line.get("title"),
            "from_event": from_event,
            "to_event": target_id,
            "to_title": self.targets.get(target_id, {}).get("title"),
        }

    def moves(self, from_event: int) -> list[dict]:
        """The moves of the plan (what a dry run lists)."""

        planned = [
            self.move(from_event, article_id, target_id)
            for article_id, target_id in self.verdicts
            if target_id is not None
        ]
        main = self.main_target
        if main is not None:
            planned += [self.move(from_event, article_id, main) for article_id in self.rest]
        return planned


def _article_line(article: Article) -> dict:
    return {
        "article_id": article.id,
        "source": article.source_name,
        "title": article.title,
        "published_at": _article_moment(article).isoformat(),
        "to": "stays",
    }


def _look_target(decision: _Decision) -> Event | None:
    """The item a verdict of the second look puts an article in: an active one, never archived
    (the candidates of Een Blik op de NOS may be)."""

    event = decision.event
    if event is None or decision.breakdown is None or event.archived_at is not None:
        return None
    return event


def _deserialize_embedding(payload: bytes | memoryview | None) -> List[float]:
    if not payload:
        return []
    buffer = array("f")
    if isinstance(payload, memoryview):
        buffer.frombytes(payload.tobytes())
    else:
        buffer.frombytes(payload)
    return list(buffer)


def _sanitize_tfidf(raw: Mapping[str, float] | None) -> Dict[str, float]:
    if not raw:
        return {}
    return {str(token): float(value) for token, value in raw.items() if value != 0}


def _extract_entities(raw: Iterable[dict] | None) -> tuple[set[str], set[str], set[str], List[Dict[str, Optional[str]]]]:
    """
    Extract entities with type-specific separation.

    Returns:
        - all_texts: set of all entity texts (lowercase)
        - person_texts: set of PERSON entity texts (lowercase)
        - location_texts: set of GPE/LOC entity texts (lowercase)
        - payload: list of entity dicts with text and label
    """
    all_texts: set[str] = set()
    person_texts: set[str] = set()
    location_texts: set[str] = set()
    payload: List[Dict[str, Optional[str]]] = []

    for entity in raw or []:
        if not isinstance(entity, dict):
            continue
        text = str(entity.get("text") or entity.get("name") or "").strip()
        if not text:
            continue
        label_value = entity.get("label") or entity.get("type")
        label = str(label_value).strip().upper() if label_value else None

        text_lower = text.lower()
        all_texts.add(text_lower)

        # Categorize by entity type
        if label == "PERSON":
            person_texts.add(text_lower)
        elif label in ("GPE", "LOC"):  # Geo-political entity or location
            location_texts.add(text_lower)

        payload.append({"text": text, "label": label})

    return all_texts, person_texts, location_texts, payload


# Sport-specific keywords for distinguishing different sports
# Each tuple contains keywords that belong to the SAME sport category
SPORT_CATEGORIES = {
    "voetbal": {"voetbal", "wk voetbal", "ek voetbal", "eredivisie", "champions league",
                "elftal", "oranje", "ajax", "feyenoord", "psv", "goal", "penalty",
                "fifa", "uefa", "trainer", "opstelling"},
    "schaatsen": {"schaatsen", "schaats", "ijs", "ijsbaan", "world cup", "heerenveen",
                  "thialf", "500 meter", "1000 meter", "1500 meter", "5000 meter",
                  "10000 meter", "sprint", "allround", "knsb", "isu"},
    "wielrennen": {"wielrennen", "fiets", "etappe", "peloton", "tour", "giro", "vuelta",
                   "klassieker", "sprint", "bergrit", "tijdrit"},
    "tennis": {"tennis", "wimbledon", "roland garros", "us open", "australian open",
               "atp", "wta", "set", "game", "tiebreak"},
    "formule 1": {"formule 1", "f1", "grand prix", "verstappen", "red bull", "pit stop",
                  "pole position", "circuit", "race"},
    "zwemmen": {"zwemmen", "zwem", "baantjes", "crawl", "schoolslag", "vlinder",
                "estafette", "medley"},
    "atletiek": {"atletiek", "marathon", "sprint", "hoogspringen", "verspringen",
                 "kogelstoten", "speerwerpen"},
    "hockey": {"hockey", "stick", "shootout", "drag", "strafcorner"},
    "volleybal": {"volleybal", "smash", "block", "service", "set"},
    "basketbal": {"basketbal", "nba", "dunk", "rebound", "three-pointer"},
    "darts": {"darts", "pdc", "bdo", "checkout", "dubbel", "triple"},
    "snooker": {"snooker", "biljart", "pot", "cue", "century"},
    "golf": {"golf", "hole", "birdie", "par", "bogey", "putt"},
}


# A keyword counts as a whole word only. Until 2026-12-09 it counted anywhere in the text, so "ijs"
# in "prijs" or "bewijs" was skating, "par" in "partij" golf and "set" tennis, nearly every article
# had a sport and two articles on the same news were "different sports": Stichting Lira against
# Meta (NOS and NRC) never reached the LLM, nor 3 of the 123 pairs on the same news among the
# labelled cases of Story 14.54 (Krimbrug pairs among them)
_SPORT_PATTERNS = {
    sport: [re.compile(rf"(?<!\w){re.escape(keyword)}(?!\w)") for keyword in keywords]
    for sport, keywords in SPORT_CATEGORIES.items()
}


def _detect_sport_category(text: str) -> set[str]:
    """The sports whose keywords stand in ``text`` as whole words."""
    text_lower = text.lower()
    return {
        sport
        for sport, patterns in _SPORT_PATTERNS.items()
        if any(pattern.search(text_lower) for pattern in patterns)
    }


def _sports_rule_applies(article_type: str | None, event_type: str | None) -> bool:
    """The sports rule is for sports news: one side classified as sports and the other as sports
    or not classified (a failed classification). Other news uses the keywords too ("tour",
    "race", "circuit", "trainer", "Oranje"), and the LLM judges those candidates."""

    types = {article_type or None, event_type or None}
    return "sports" in types and types <= {"sports", None}


def _assignment_text(article: Article) -> str:
    """The text the assignment reads of an item's article. Of a foreign article Google's line or
    the feed's intro, as before its page's text was stored (Story 14.57): the rules and the
    measured prompt were made with that."""

    # getattr: the measure script passes stand-ins with only a title and a text
    if getattr(article, "is_international", False):
        return getattr(article, "summary", None) or ""
    return getattr(article, "content", None) or ""


def _are_different_sports(
    article: Article, event_articles: List[Article], event_type: str | None = None
) -> bool:
    """
    Check if article and event articles are about different sports.

    Returns True if we can definitively determine they are different sports,
    False otherwise (including when we can't determine, and for news that is not sports).
    """
    if not event_articles or not _sports_rule_applies(article.event_type, event_type):
        return False

    # Extract text from article
    article_text = f"{article.title or ''} {_assignment_text(article)}"
    article_sports = _detect_sport_category(article_text)

    if not article_sports:
        return False  # Can't determine sport for article

    # Extract text from all event articles
    event_sports: set[str] = set()
    for event_article in event_articles:
        event_text = f"{event_article.title or ''} {_assignment_text(event_article)}"
        event_sports.update(_detect_sport_category(event_text))

    if not event_sports:
        return False  # Can't determine sport for event

    # If there's no overlap in detected sports, they're different
    if not article_sports.intersection(event_sports):
        return True

    return False


# The answer the LLM gives on an event assignment: first what it sees, then its verdict. Asked for
# the verdict alone ("Respond with ONLY ..."), Haiku on medium effort said NEW_EVENT about articles
# with the same headline and the same ANP text ("OM eist twee maanden cel tegen Maurice de Hond
# voor smaad", three times out of three; with one sentence of reason first: the same event).
# Measured 2026-11-18 on 81 pairs of articles labelled by hand (50 on the same news, picked from
# pairs that stood in different items, and 31 look-alikes: other news in the same story):
# - the verdict alone joined 24 of the 50;
# - the reason first joined all 50, but with the rules of then ("direct continuation of the same
#   story" is the same event) also 12 of the 31 look-alikes (a king who welcomes the new James
#   Bond, the viewing figures of a match);
# - the reason first with the rules in the prompt below (an event is one piece of news; a later
#   development or someone else's statement on another day is other news): 49 of 50, and 3 of 31.
# Measure again before changing the prompt or the model
# 2026-12-08 (Story 14.54): rules v3 (ASSIGNMENT_RULES below) with a third line, FOLLOWS. The rule
# "a later development is other news" split one meeting of an hour (Trump, Xi and Poetin on 19
# November) into its start, its end, its images and an analysis of it; the owner's unit is one
# occurrence with everything the outlets publish about it in the day or two around it, and a new
# occurrence in the same story is a new item that follows the one before. Measured with
# scripts/measure_event_assignment.py; the prompt of Een Blik op de NOS keeps the two lines
VERDICT_FORMAT = (
    "Answer in exactly two lines:\n"
    "REASON: one short sentence: what the new article reports, and whether a candidate event "
    "reports that same news.\n"
    'VERDICT: "EVENT_1" or "EVENT_2" or "EVENT_3" or "NEW_EVENT"'
)
VERDICT_FORMAT_FOLLOWS = (
    "Answer in exactly three lines:\n"
    "REASON: one short sentence: what the new article is about, and whether a candidate event is "
    "about that same occurrence.\n"
    'VERDICT: "EVENT_1" or "EVENT_2" or "EVENT_3" or "EVENT_4" or "NEW_EVENT"\n'
    'FOLLOWS: only when the verdict is NEW_EVENT: the candidate ("EVENT_1" ...) whose story this '
    "article continues with a new occurrence (the next attack, the reply, the sequel in the same "
    'case, about the same people and matter), else "NONE". A shared theme, country, war or kind '
    "of occurrence is not the same story."
)
_VERDICT = r"NEW[_ ]EVENT|EVENT[_ ](\d+)"
# The FOLLOWS label: at the start of a line or followed by a colon. Not the word in the reason
# ("this article follows event 1 ..."), which says nothing about the label
_FOLLOWS_LABEL = r"(?:^[^\w\n]*FOLLOWS\b|FOLLOWS[\s*]*:)"


def _parse_verdict(answer: str) -> int | None:
    """The verdict in an (upper-cased) answer: 0 for a new event, else the candidate's number.

    The verdict after "VERDICT:" counts (the reason before it names the candidates). An answer
    without that word is a bare verdict, perhaps with an explanation after it that names the other
    candidates ("NEW_EVENT ... EVENT 1 is about ..."): there the first one counts, before a
    FOLLOWS line (which names a candidate too).
    """

    labelled = re.findall(r"VERDICT\W{0,6}(" + _VERDICT + ")", answer)
    if labelled:
        found = re.search(_VERDICT, labelled[-1][0])
    else:
        head = re.split(_FOLLOWS_LABEL, answer, maxsplit=1, flags=re.MULTILINE)[0]
        found = re.search(_VERDICT, head)
    if found is None:
        return None
    if found.group(1) is None:
        return 0
    return int(found.group(1)) or None  # "EVENT_0" is no candidate


def _parse_follows(answer: str) -> int | None:
    """The candidate a new event follows in an (upper-cased) answer: the number after the last
    FOLLOWS label; None for NONE, for an answer without that line and for "EVENT_0"."""

    found = re.findall(
        _FOLLOWS_LABEL + r"[^\w\n]{0,6}(NONE|EVENT[_ ](\d+))", answer, flags=re.MULTILINE
    )
    if not found or not found[-1][1]:
        return None
    return int(found[-1][1]) or None


def parse_assignment(answer: str, n_candidates: int) -> tuple[int | None, int | None]:
    """Verdict and FOLLOWS of an answer about ``n_candidates`` candidates.

    The verdict is 0 for a new event, k for candidate k, None when the answer is unclear or names
    a candidate that was not shown. FOLLOWS is k only on a new event and only for a candidate that
    was shown: on a join it means nothing.
    """

    upper = answer.upper()
    verdict = _parse_verdict(upper)
    if verdict is not None and verdict > n_candidates:
        verdict = None
    follows = _parse_follows(upper) if verdict == 0 else None
    if follows is not None and not 1 <= follows <= n_candidates:
        follows = None
    return verdict, follows


def _title_words(title: str | None) -> set[str]:
    """The distinctive words of a title: four letters or more, no common words."""

    # A quote mark that closes a word is no part of it: RTL writes 'onacceptabel', the Telegraaf
    # ’Onacceptabel’
    found = re.findall(r"[0-9a-zà-ÿ][0-9a-zà-ÿ'-]+", (title or "").lower())
    words = (word.strip("'-") for word in found)
    return {word for word in words if len(word) >= 4 and word not in TITLE_STOPWORDS}


def _sample_articles(
    article: Article, event_articles: Sequence[Article], limit: int = 3
) -> list[Article]:
    """The articles of an item the LLM sees next to a new article: those whose titles share most
    words with it first, then the newest. An item that runs for days holds more than three, and
    the first three were its oldest: not the ones this article is about."""

    words = _title_words(article.title)

    def order(candidate: Article) -> tuple[int, float]:
        moment = candidate.published_at or candidate.fetched_at
        shared = len(words & _title_words(candidate.title))
        return (-shared, -(moment.timestamp() if moment else 0.0))

    return sorted(event_articles, key=order)[:limit]


@dataclass(frozen=True)
class AssignmentRules:
    """One version of the text of the event assignment prompt, so that the measure script
    (scripts/measure_event_assignment.py) can compare versions on the same cases."""

    name: str
    intro: str
    rules: str  # From "DECISION RULES:" to the last remark, before the answer format
    answer_format: str
    # The article's time, the span of each candidate's articles and the time and outlet of each
    # sample article (v3); without: the article's date and the candidate's last update (v1)
    show_times: bool


# The rules of 2026-11-18 to 2026-12-08 (see VERDICT_FORMAT)
RULES_V1 = AssignmentRules(
    name="v1",
    intro=(
        "You cluster Dutch news articles into events. An event is ONE piece of news that several "
        "outlets report. Decide: does this article report the news of an existing event, or is it "
        "NEW_EVENT?"
    ),
    rules="""DECISION RULES:

SAME EVENT = the same news:
• Another outlet on the same occurrence: the same statement, decision, verdict, match, accident, study or announcement (often the same press agency text under another headline)
• The same occurrence from another angle or with more details (a plan and the criticism it gets that day; a higher toll; a live blog)

NEW_EVENT = other news, also inside the same larger story:
• A new occurrence in that story: a later development, a side story, or a new statement of someone else on another day (the crash ≠ the minister's visit a day later; the election result ≠ a column about it)
• Different people/victims (even if same crime type)
• Different cities (even if same topic)
• Different sport (voetbal ≠ schaatsen ≠ wielrennen ≠ F1 ≠ tennis)
• Different competition or match (WK voetbal ≠ World Cup schaatsen)
• Same topic but separate incidents

EXAMPLES:
• "Rechter legt X taakstraf op" vs "Taakstraf voor X na mishandeling" → SAME EVENT (the same verdict)
• "WK voetbal loting" vs "World Cup schaatsen Heerenveen" → NEW_EVENT (different sports!)
• "Ajax wint van PSV" vs "Feyenoord verliest" → NEW_EVENT (different matches)
• "Steekpartij Amsterdam" vs "Steekpartij Rotterdam" → NEW_EVENT (different cities)

WARNING: "World Cup" / "WK" appears in MANY different sports. Always check WHICH sport by reading the article content snippets!

IMPORTANT: Read the sample article content snippets carefully - they reveal the actual topic (e.g., "schaatsen", "voetbal", "wielrennen").""",
    answer_format=VERDICT_FORMAT,
    show_times=False,
)

# Story 14.54 (2026-12-08/09): an event is one occurrence with everything published about it in the
# day or two around it; a new occurrence in the same story is a new event that FOLLOWS it. Measured
# on 220 hand-labelled cases with four candidates in view (scripts/measure_event_assignment.py; the
# numbers per version are in the story file): v1 joined 77.5 % of the articles whose news had an
# item, these rules 93.1 % and 96.1 % (two passes); kept apart what is other news: 96.6 % against
# 95.8 % and 94.1 %. Two more versions were measured and not kept, no better within the difference
# between two passes: v2 (without the run-up to an occurrence and the dates to compare; it split a
# match from its preview) and v4 (the next day of a conference or tournament is a new item).
# Measure again before changing the rules, the number of candidates or the model
RULES_V3 = AssignmentRules(
    name="v3",
    intro=(
        "You cluster Dutch news articles into events. An event is ONE occurrence, with everything "
        "the outlets publish about it in the day or two around it. Decide: is this article about "
        "the occurrence of an existing event, or is it NEW_EVENT?"
    ),
    rules="""DECISION RULES:

SAME EVENT = the article is about the same occurrence as the event:
• Another outlet on it: the same attack, meeting, verdict, statement, decision, match, accident, study or announcement (often the same press agency text under another headline)
• Another moment or side of that occurrence: the run-up to it (the preview of a match, the reviews before a release, the day before a verdict or a summit), how it started, went on, ended or turned out; a higher toll; the images of it; a live blog
• An explainer, analysis, column, profile or background piece about that occurrence, and what people say about it in the day or two after (the criticism a plan gets, the reactions to a verdict or an attack)

NEW_EVENT = the article's news is another occurrence, also when it belongs to the same larger story:
• Something new that happened or came out: a new attack, a new decision or step, a new revelation or claim that changes the story (the attack on a bridge ≠ the next attack two days later ≠ the company that says its missiles were used)
• The same kind of occurrence with other people or in another place (different cities, victims, clubs, matches, sports, competitions)
• A look back, a sequel or a late reaction more than two days after the event's newest article (compare the dates)

EXAMPLES:
• "Rechter legt X taakstraf op" vs "Taakstraf voor X na mishandeling" → SAME EVENT (the same verdict)
• "Top van A en B begonnen" vs "Top voorbij: dit spraken A en B af" vs "De lichaamstaal op de top" → SAME EVENT (one meeting: its start, its end, an analysis of it)
• "Brug deels ingestort na aanval" vs "Beelden van de verwoeste brug" vs "Uitleg: waarom deze brug telt" → SAME EVENT
• "Brug aangevallen" (Monday) vs "Brug opnieuw aangevallen" (Wednesday) → NEW_EVENT (a new attack)
• "Ajax wint van PSV" vs "Feyenoord verliest" → NEW_EVENT (different matches)
• "Steekpartij Amsterdam" vs "Steekpartij Rotterdam" → NEW_EVENT (different cities)
• "WK voetbal loting" vs "World Cup schaatsen Heerenveen" → NEW_EVENT (different sports!)

WARNING: "World Cup" / "WK" appears in MANY different sports. Always check WHICH sport by reading the article content snippets!

IMPORTANT: Read the sample article content snippets carefully - they reveal the actual topic (e.g., "schaatsen", "voetbal", "wielrennen").""",
    answer_format=VERDICT_FORMAT_FOLLOWS,
    show_times=True,
)

ASSIGNMENT_RULES = RULES_V3
RULES_BY_NAME = {"v1": RULES_V1, "v3": RULES_V3}

# The time the LLM sees is the reader's: Dutch news happens on Dutch days
PROMPT_TIMEZONE = ZoneInfo("Europe/Amsterdam")


def _as_utc(moment: datetime) -> datetime:
    """A stored time with its zone; a naive one is UTC (as the feeds' times are stored)."""

    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _article_moment(article: Article) -> datetime:
    """When an article came out (published, else fetched), with its zone."""

    moment = article.published_at or article.fetched_at
    return _as_utc(moment) if moment is not None else datetime.min.replace(tzinfo=timezone.utc)


def _prompt_time(moment: datetime | None) -> str:
    """``YYYY-MM-DD HH:MM`` in Amsterdam, or "unknown"."""

    if moment is None:
        return "unknown"
    return _as_utc(moment).astimezone(PROMPT_TIMEZONE).strftime("%Y-%m-%d %H:%M")


def _prompt_article_text(article: Article) -> str:
    return f"{article.title}\n\n{article.content[:1200] if article.content else ''}"


def _prompt_candidates(
    article: Article,
    candidates: Sequence[tuple[Event, float]],
    event_articles_map: Mapping[int, Sequence[Article]] | None,
    *,
    show_times: bool,
) -> str:
    """The block of candidate events: title, summary, type, sample articles and their time."""

    event_articles_map = event_articles_map or {}
    blocks = []
    for idx, (event, score) in enumerate(candidates, 1):
        block = f"EVENT {idx} (score={score:.2f}):\n"
        block += f"  Title: {event.title}\n"
        if event.description:
            block += f"  Summary: {event.description[:200]}\n"
        block += f"  Type: {event.event_type or 'unknown'}\n"

        # Sample article titles AND content snippets: they tell similar topics apart
        event_articles = event_articles_map.get(event.id, [])
        samples = []
        for sample in _sample_articles(article, event_articles):
            if not sample.title:
                continue
            snippet = ""
            sample_text = _assignment_text(sample)
            if sample_text:
                snippet = sample_text[:150].replace("\n", " ").strip()
                if len(sample_text) > 150:
                    snippet += "..."
            line = f"'{sample.title}'" + (f" ({snippet})" if snippet else "")
            if show_times:
                moment = _prompt_time(sample.published_at or sample.fetched_at)
                line = f"{moment} {sample.source_name or 'unknown'}: {line}"
            samples.append(line)
        if samples:
            block += "  Sample articles:\n"
            block += "".join(f"    - {sample}\n" for sample in samples)

        if show_times:
            # When the item's news came out: a meeting of an hour ago, or an attack of two days ago
            moments = [
                _as_utc(moment)
                for moment in (a.published_at or a.fetched_at for a in event_articles)
                if moment is not None
            ]
            if moments:
                first, last = _prompt_time(min(moments)), _prompt_time(max(moments))
                block += f"  Articles from {first} to {last}\n"
        else:
            updated = (
                event.last_updated_at.strftime("%Y-%m-%d") if event.last_updated_at else "unknown"
            )
            block += f"  Last updated: {updated}\n"
        blocks.append(block)
    return "\n".join(blocks)


def assignment_prompt(
    article: Article,
    candidates: Sequence[tuple[Event, float]],
    event_articles_map: Mapping[int, Sequence[Article]] | None,
    *,
    rules: AssignmentRules = ASSIGNMENT_RULES,
) -> str:
    """The prompt that asks whether ``article`` reports the news of one of ``candidates`` (event
    and score) or is a new event.

    Pure: it reads only the attributes it prints, so the measure script can pass stand-ins for
    the events of a frozen case. ``event_articles_map`` holds each candidate's articles by id.
    """

    if rules.show_times:
        moment = f"Published: {_prompt_time(article.published_at or article.fetched_at)}"
    else:
        moment = "Date: " + (
            article.published_at.strftime("%Y-%m-%d") if article.published_at else "unknown"
        )
    locations = ", ".join(article.extracted_locations or ["unknown"])
    candidates_text = _prompt_candidates(
        article, candidates, event_articles_map, show_times=rules.show_times
    )
    return (
        f"{rules.intro}\n\n"
        "NEW ARTICLE:\n"
        f"Type: {article.event_type or 'unknown'}\n"
        f"Location: {locations}\n"
        f"{moment}\n"
        f"Text: {_prompt_article_text(article)}\n\n"
        "CANDIDATE EVENTS:\n"
        f"{candidates_text}\n\n"
        f"{rules.rules}\n\n"
        f"{rules.answer_format}"
    )


def _article_to_features(article: Article) -> tuple[ArticleFeatures, List[Dict[str, Optional[str]]]]:
    embedding = _deserialize_embedding(article.embedding)
    tfidf_vector = _sanitize_tfidf(article.tfidf_vector)
    entity_texts, person_texts, location_texts, entity_payload = _extract_entities(article.entities)
    reference_time = article.published_at or article.fetched_at
    return (
        ArticleFeatures(
            embedding=embedding,
            tfidf=tfidf_vector,
            entity_texts=entity_texts,
            published_at=reference_time,
            person_entities=person_texts if person_texts else None,
            location_entities=location_texts if location_texts else None,
        ),
        entity_payload,
    )


def _event_to_features(event: Event) -> EventFeatures:
    entity_texts, person_texts, location_texts, _ = _extract_entities(event.centroid_entities)
    return EventFeatures(
        centroid_embedding=event.centroid_embedding,
        centroid_tfidf=event.centroid_tfidf,
        entity_texts=entity_texts,
        last_updated_at=event.last_updated_at,
        first_seen_at=event.first_seen_at,
        person_entities=person_texts if person_texts else None,
        location_entities=location_texts if location_texts else None,
    )


def _default_seed_breakdown(has_entities: bool) -> ScoreBreakdown:
    entity_score = 1.0 if has_entities else 0.0
    return ScoreBreakdown(
        embedding=1.0,
        tfidf=1.0,
        entities=entity_score,
        time_decay=1.0,
        combined=1.0,
        final=1.0,
    )


# Maximum concurrent insight generation tasks to prevent pool exhaustion
MAX_CONCURRENT_INSIGHT_TASKS = 3


class EventService:
    """Coordinate candidate scoring and event persistence."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        vector_index: "VectorIndexService" | None = None,
        insight_service: InsightService | None = None,
        auto_generate_insights: bool = True,
        insight_refresh_ttl: timedelta | None = None,
        llm_client: BaseLLMClient | None = None,
    ) -> None:
        self.settings = get_settings()
        self.session_factory = session_factory or get_sessionmaker()
        if vector_index is None:
            from backend.app.services.vector_index import shared_vector_index

            vector_index = shared_vector_index()
        self.vector_index = vector_index
        self.log = logger.bind(component="EventService")
        self.auto_generate_insights = auto_generate_insights
        self.insight_service = insight_service or (InsightService() if auto_generate_insights else None)
        self.insight_refresh_ttl = insight_refresh_ttl or INSIGHT_REFRESH_TTL
        self._pending_insight_events: set[int] = set()
        self._insight_tasks: dict[int, asyncio.Task[None]] = {}
        self._insight_semaphore = asyncio.Semaphore(MAX_CONCURRENT_INSIGHT_TASKS)
        # One article at a time, also when two event services are alive (the poll's, one that a
        # timed-out poll left working, an admin trigger): they share the index and its lock
        shared_lock = getattr(self.vector_index, "assignment_lock", None)
        self._assignment_lock = (
            shared_lock if isinstance(shared_lock, asyncio.Lock) else asyncio.Lock()
        )
        # The provider comes from llm_config (provider_event_assignment, else that of the factual analysis)
        self.llm_client = llm_client or (
            StepLLMClient(
                "provider_event_assignment",
                fallback_keys=("provider_factual",),
                settings=self.settings,
                priority=NEWS_PIPELINE_PRIORITY,
            )
            if self.settings.event_llm_enabled
            else None
        )

    async def assign_orphaned_articles(
        self,
        *,
        limit: int | None = 100,
        max_age_hours: float | None = None,
        correlation_id: str | None = None,
    ) -> Dict[str, int]:
        """Assign enriched Dutch articles that are in no event yet.

        They are left behind when a poll cycle times out between enrichment and assignment, or
        when a provider fails; re-polls see them as duplicates and never retry them. Foreign
        articles are skipped: international enrichment attaches those to an event itself.
        ``max_age_hours`` counts from publication (only the current news).
        """

        stmt = (
            select(Article.id)
            .where(Article.enriched_at.is_not(None))
            .where(Article.is_international.is_(False))
            .where(~exists().where(EventArticle.article_id == Article.id))
            .order_by(Article.published_at.asc().nulls_last(), Article.id.asc())
        )
        if max_age_hours is not None:
            cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
            stmt = stmt.where(func.coalesce(Article.published_at, Article.fetched_at) >= cutoff)
        # A supplementary article that found no news to join waits SUPPLEMENTARY_RETRY_HOURS
        checked = Article.source_metadata["supplementary_checked_at"].as_string()
        retry_after = datetime.now(timezone.utc) - timedelta(hours=SUPPLEMENTARY_RETRY_HOURS)
        stmt = stmt.where(~and_(checked.is_not(None), checked >= retry_after.isoformat()))
        if limit is not None:
            stmt = stmt.limit(limit)
        async with self.session_factory() as session:
            article_ids = list((await session.execute(stmt)).scalars().all())

        stats = {"orphans": len(article_ids), "events_created": 0, "events_linked": 0, "events_skipped": 0, "failed": 0}
        for article_id in article_ids:
            try:
                result = await self.assign_article(article_id, correlation_id=correlation_id)
            except Exception as exc:  # one bad article must not stop the rest
                stats["failed"] += 1
                self.log.warning("orphan_assignment_failed", article_id=article_id, error=str(exc))
                continue
            if result is None:
                stats["events_skipped"] += 1
            elif result.created:
                stats["events_created"] += 1
            else:
                stats["events_linked"] += 1
        self.log.info("orphan_assignment_done", correlation_id=correlation_id, **stats)
        return stats

    async def assign_article(
        self,
        article_id: int,
        *,
        correlation_id: str | None = None,
    ) -> EventAssignmentResult | None:
        """Assign an enriched article to an existing event or create a new one.

        Returns None when the article cannot be assigned now: it is missing, has no embedding, or
        the LLM had to judge it and could not (it is tried again later, as an orphan). Articles are
        assigned one at a time: the feed readers run side by side, and two outlets' articles on the
        same news, decided at the same moment, did not see each other's new event.
        """

        async with self._assignment_lock:
            return await self._assign_article(article_id, correlation_id=correlation_id)

    async def _assign_article(
        self,
        article_id: int,
        *,
        correlation_id: str | None,
    ) -> EventAssignmentResult | None:
        correlation_log = self.log.bind(correlation_id=correlation_id, article_id=article_id)
        async with self.session_factory() as session:
            article = await session.get(Article, article_id)
            if article is None:
                correlation_log.warning("event_assignment_article_missing")
                return None

            # A catch-up and a poll can hold the same article (an admin catch-up runs beside the
            # polls): the second one leaves it where the first one put it
            assigned = await session.scalar(
                select(EventArticle.event_id).where(EventArticle.article_id == article_id).limit(1)
            )
            if assigned is not None:
                correlation_log.info("event_assignment_already_assigned", event_id=assigned)
                return None

            features, entity_payload = _article_to_features(article)
            if not features.embedding:
                correlation_log.warning("event_assignment_missing_embedding")
                return None

            await self.vector_index.ensure_ready(session)

            repo = EventRepository(session)
            now = datetime.now(timezone.utc)
            # A talk show piece (Story 14.46) starts an analysis only when the switch in Beheer
            # lets the analysis read talk shows; else the item waits for a newspaper
            schedule_insights = not is_talkshow_article(article) or await reanalyse_on()
            decision = await self._decide(
                session=session,
                article=article,
                features=features,
                now=now,
                correlation_log=correlation_log,
                correlation_id=correlation_id,
            )

            if decision.event is not None and decision.breakdown is not None:
                result = await self._append_to_existing_event(
                    session=session,
                    repo=repo,
                    event=decision.event,
                    article=article,
                    features=features,
                    entity_payload=entity_payload,
                    breakdown=decision.breakdown,
                    location_boost=decision.location_boost,
                    date_boost=decision.date_boost,
                    timestamp=now,
                    correlation_id=correlation_id,
                    schedule_insights=schedule_insights,
                )
                correlation_log.info(
                    "event_assignment_linked",
                    event_id=result.event_id,
                    score=result.score,
                    location_boost=decision.location_boost,
                    date_boost=decision.date_boost,
                    threshold=decision.threshold,
                    by_llm=decision.by_llm,
                )
                return result

            if decision.defer:
                correlation_log.info("event_assignment_deferred", reason="llm_unavailable")
                return None

            if is_supplementary(article):
                # Joins news, never starts it; the catch-up asks again (SUPPLEMENTARY_RETRY_HOURS)
                article.source_metadata = {
                    **(article.source_metadata or {}),
                    "supplementary_checked_at": now.isoformat(),
                }
                await session.commit()
                correlation_log.info(
                    "event_assignment_supplementary_waits", source=article.source_name
                )
                return None

            result = await self._seed_new_event(
                session=session,
                repo=repo,
                article=article,
                features=features,
                entity_payload=entity_payload,
                timestamp=now,
                correlation_id=correlation_id,
                schedule_insights=schedule_insights,
                asked=decision.asked_note(self.llm_client is not None),
                follows_event_id=decision.follows_event_id,
            )
            correlation_log.info(
                "event_assignment_created",
                event_id=result.event_id,
                score=result.score,
                threshold=decision.threshold,
            )
            return result

    async def _candidates(
        self,
        *,
        session: AsyncSession,
        article: Article,
        features: ArticleFeatures,
        now: datetime,
        correlation_log,
        exclude_event_ids: frozenset[int] = frozenset(),
        as_of: datetime | None = None,
    ) -> _Candidates:
        """The candidate items of an article with its scores against them, and those the LLM
        should judge and is shown; nothing is asked or written (the first step of ``_decide``,
        apart so that the second look can see what the LLM would be shown).

        exclude_event_ids: events that are no candidate (the article's own, when it is decided
        again).
        as_of: judge as at that moment (a backfill of the second look): items first seen after it
        are no candidates and their articles after it are left out. ``now`` is that moment then.
        """

        repo = EventRepository(session)
        params = self._score_parameters()

        if as_of is None:
            candidates = await self.vector_index.query_candidates(features.embedding)
        else:
            candidates = await self._nearest_as_of(session, features, as_of)
        candidates.extend(
            await self._title_candidates(
                session,
                article,
                known={candidate.event_id for candidate in candidates},
                now=now,
                as_of=as_of,
            )
        )

        # ENTITY-BASED CANDIDATE EXPANSION for @eenblikopdenos media commentary
        # Add NOS events that share entities with the tweet (may not appear in embedding candidates)
        from sqlalchemy import select as sa_select

        if article.source_name == "Een Blik op de NOS" and article.entities:
            # ENTITY CANDIDATE EXPANSION: Find NOS events sharing distinctive entities
            # Distinctive entities are:
            # - PERSON names (full names ≥10 chars)
            # - WORK_OF_ART, FAC (facility), EVENT - inherently distinctive
            # Note: spaCy labels can be inconsistent between articles, so we:
            # 1. Collect tweet entities with distinctive labels
            # 2. Also collect ALL tweet entity texts (for cross-matching with NOS PERSON entities)
            MIN_PERSON_NAME_LENGTH = 10
            DISTINCTIVE_LABELS = {"WORK_OF_ART", "FAC", "EVENT"}

            # Get distinctive entities from tweet
            article_distinctive = set()
            article_all_texts = set()  # All entity texts for cross-matching
            for ent in article.entities:
                text = ent.get("text", "")
                label = ent.get("label")
                if text and len(text) >= 4:  # Minimum length for any entity
                    article_all_texts.add(text.lower())
                    if (label == "PERSON" and len(text) >= MIN_PERSON_NAME_LENGTH) or label in DISTINCTIVE_LABELS:
                        article_distinctive.add(text.lower())

            if article_distinctive:
                # Find NOS events WITH MATCHING TITLE ENTITIES
                # Query all NOS articles with their event IDs, titles, and entities
                nos_articles_stmt = (
                    sa_select(EventArticle.event_id, Article.title, Article.entities)
                    .join(Article, Article.id == EventArticle.article_id)
                    .where(Article.source_name == "NOS")
                    .where(Article.entities.isnot(None))
                )
                nos_articles_result = await session.execute(nos_articles_stmt)

                # Find events where NOS article TITLES share entities with the tweet
                candidate_event_ids = {c.event_id for c in candidates}
                matching_event_ids = set()

                for event_id, nos_title, nos_entities in nos_articles_result.fetchall():
                    if event_id in candidate_event_ids or event_id in matching_event_ids:
                        continue

                    # Extract entities that appear in NOS article TITLE only
                    # This prevents matching on entities mentioned in passing in body
                    nos_title_entities = set()
                    title_lower = (nos_title or "").lower()
                    if nos_entities and title_lower:
                        for ent in nos_entities:
                            text = ent.get("text", "")
                            # Only include entities that appear in the TITLE
                            if text and len(text) >= 4 and text.lower() in title_lower:
                                nos_title_entities.add(text.lower())

                    # Match: tweet distinctive entity must appear in NOS TITLE
                    shared = article_distinctive.intersection(nos_title_entities)

                    if shared:
                        matching_event_ids.add(event_id)
                        correlation_log.debug(
                            "entity_match_found",
                            event_id=event_id,
                            shared_entities=list(shared)[:3],
                        )

                # Add matching events as candidates
                # For @eenblikopdenos: include ARCHIVED events too (commentary on older news)
                # These will be unarchived if selected
                from backend.app.services.vector_index import VectorCandidate
                if matching_event_ids:
                    # Include all matching events (including archived for media commentary)
                    all_events_stmt = (
                        sa_select(Event.id, Event.archived_at)
                        .where(Event.id.in_(matching_event_ids))
                    )
                    all_events_result = await session.execute(all_events_stmt)
                    all_matching = [(row[0], row[1] is not None) for row in all_events_result.fetchall()]

                    archived_candidate_ids = set()
                    for event_id, is_archived in all_matching[:10]:  # Limit to 10
                        candidates.append(VectorCandidate(
                            event_id=event_id,
                            similarity=0.15,  # Low base, will be boosted by source affinity
                            distance=0.85,
                            last_updated_at=now,
                        ))
                        if is_archived:
                            archived_candidate_ids.add(event_id)

                    correlation_log.info(
                        "entity_candidate_expansion",
                        total_matches=len(matching_event_ids),
                        added_candidates=len(all_matching[:10]),
                        archived_candidates=len(archived_candidate_ids),
                        article_distinctive=list(article_distinctive)[:5],
                        matching_events=[m[0] for m in all_matching[:5]],
                    )

        # For @eenblikopdenos: include archived events (commentary on older news)
        include_archived = article.source_name == "Een Blik op de NOS"
        existing_events = await repo.get_events_by_ids(
            [candidate.event_id for candidate in candidates if candidate.event_id not in exclude_event_ids],
            include_archived=include_archived,
        )
        if as_of is not None:
            existing_events = [e for e in existing_events if _as_utc(e.first_seen_at) <= as_of]
        event_map = {event.id: event for event in existing_events}

        event_ids = [e.id for e in existing_events]
        if event_ids:
            event_articles_stmt = (
                sa_select(EventArticle.event_id, Article)
                .join(Article, Article.id == EventArticle.article_id)
                .where(EventArticle.event_id.in_(event_ids))
            )
            event_articles_result = await session.execute(event_articles_stmt)
            event_articles_map: Dict[int, List[Article]] = {}
            for event_id, event_article in event_articles_result.all():
                if as_of is not None and _article_moment(event_article) > as_of:
                    continue
                if event_id not in event_articles_map:
                    event_articles_map[event_id] = []
                event_articles_map[event_id].append(event_article)
        else:
            event_articles_map = {}

        # A regional article joins only news of the main sources: items without a Dutch article
        # of an enabled main source are no candidate (no scores, no LLM call)
        main_names: set[str] = set()
        if joins_main_only(article) and event_map:
            main_names = set(
                (
                    await session.execute(
                        sa_select(NewsSource.display_name).where(
                            NewsSource.is_main_source.is_(True), NewsSource.enabled.is_(True)
                        )
                    )
                ).scalars()
            )

        scored: List[_Scored] = []
        article_title_words = _title_words(article.title)

        for candidate in candidates:
            event = event_map.get(candidate.event_id)
            if event is None:
                continue

            # a column of a main source does not make news of the main sources (2026-12-12)
            if joins_main_only(article) and not any(
                ea.source_name in main_names
                and not ea.is_international
                and not is_supplementary(ea)
                for ea in event_articles_map.get(event.id, [])
            ):
                continue

            # For @eenblikopdenos: only consider events that have NOS articles
            # (don't match to empty events or tweet-only events)
            event_articles_list_early = event_articles_map.get(event.id, [])
            if article.source_name == "Een Blik op de NOS":
                has_nos = any(ea.source_name == "NOS" for ea in event_articles_list_early)
                if not has_nos:
                    correlation_log.debug(
                        "eenblikopdenos_skip_non_nos_event",
                        article_id=article.id,
                        event_id=event.id,
                        event_article_count=len(event_articles_list_early),
                    )
                    continue

            # Different types: the LLM sees both and may still join them, the scores alone only
            # above 0.70 (see _join_on_scores). An unknown type (a failed classification) differs
            # from nothing
            has_type_mismatch = bool(
                article.event_type and event.event_type and article.event_type != event.event_type
            )

            if has_type_mismatch:
                correlation_log.debug(
                    "event_type_mismatch_flagged",
                    article_type=article.event_type,
                    event_type=event.event_type,
                    event_id=event.id,
                    note="Will evaluate score before deciding",
                )

            # SPORTS HARD CONSTRAINT: Different sports = different events, for sports news only
            # (see _sports_rule_applies; an unclassified side still counts)
            event_articles_list = event_articles_map.get(event.id, [])
            is_different_sport = _are_different_sports(
                article, event_articles_list, event.event_type
            )
            if is_different_sport:
                correlation_log.debug(
                    "sports_type_mismatch",
                    article_id=article.id,
                    event_id=event.id,
                    note="Different sports detected, skipping candidate",
                )
                continue

            # CRIME/ACCIDENT CONSTRAINTS: Different locations or dates = different events
            place_mismatch = False
            if article.event_type in ('crime',) and event.event_type in ('crime',):
                event_articles_list = event_articles_map.get(event.id, [])
                if event_articles_list:
                    # Check location constraint: crime at different cities = different events
                    article_locs = set(loc.lower() for loc in (article.extracted_locations or []))

                    # Get all locations from event articles
                    event_locs = set()
                    for event_art in event_articles_list:
                        event_locs.update(loc.lower() for loc in (event_art.extracted_locations or []))

                    # Places that differ keep the scores from joining them, and the LLM judges.
                    # Until 2026-12-09 they dropped the candidate, but the NER writes one place in
                    # many ways ("Zuid-Hollandse Gorinchem", "gemeente Gorinchem", "Turks-
                    # Gorinchemse gemeenschap", or "Turkse gemeenschap" as a place), so the vote
                    # fraud in Gorinchem stood in five items, each with articles of other outlets
                    if article_locs and event_locs and not article_locs.intersection(event_locs):
                        correlation_log.debug(
                            "crime_location_mismatch",
                            article_id=article.id,
                            event_id=event.id,
                            article_locations=list(article_locs),
                            event_locations=list(event_locs),
                            note="only the LLM may join them",
                        )
                        place_mismatch = True

                    # A side without places is no reason to skip (until 2026-12-09 it asked for
                    # half of all names in common, which two outlets hardly ever have: NOS and
                    # NRC on the arrests for vote fraud in Gorinchem, 0.85 apart, never reached
                    # the LLM because the NER found no place in the NOS article). The candidate
                    # goes on to the scores and, when worth asking, the LLM

                    # Check time constraint: crimes more than 2 days apart = likely different events
                    if article.published_at and event.last_updated_at:
                        days_diff = abs((article.published_at - event.last_updated_at).days)
                        if days_diff > 2:
                            correlation_log.debug(
                                "crime_time_mismatch",
                                article_id=article.id,
                                event_id=event.id,
                                days_diff=days_diff,
                            )
                            continue

            breakdown = compute_hybrid_score(
                features,
                _event_to_features(event),
                params,
                now=now,
            )

            # Apply location/date boost if entities match
            location_boost = 0.0
            date_boost = 0.0
            source_affinity_boost = 0.0
            event_articles_list = event_articles_map.get(event.id, [])

            # SOURCE AFFINITY: Boost @eenblikopdenos tweets to cluster with NOS events
            # ONLY if they share PERSON entities (specific people = specific story match)
            # Without entity match, tweets create separate events (general commentary)
            if article.source_name == "Een Blik op de NOS":
                # Check if candidate event has NOS articles
                nos_articles = [ea for ea in event_articles_list if ea.source_name == "NOS"]
                if nos_articles:
                    # ENTITY MATCHING: Cluster if tweet shares distinctive entities with NOS articles
                    # Distinctive entities are:
                    # - PERSON names (full names ≥10 chars)
                    # - WORK_OF_ART, FAC (facility), EVENT - inherently distinctive
                    # Cross-matching: entity matches if distinctive in EITHER source
                    # This handles spaCy labeling inconsistencies
                    MIN_PERSON_NAME_LENGTH = 10
                    DISTINCTIVE_LABELS = {"WORK_OF_ART", "FAC", "EVENT"}

                    article_distinctive = set()
                    article_all_texts = set()
                    if article.entities:
                        for ent in article.entities:
                            text = ent.get("text", "")
                            label = ent.get("label")
                            if text and len(text) >= 4:
                                article_all_texts.add(text.lower())
                                if (label == "PERSON" and len(text) >= MIN_PERSON_NAME_LENGTH) or label in DISTINCTIVE_LABELS:
                                    article_distinctive.add(text.lower())

                    # Get entities from NOS article TITLES only (not body)
                    # This prevents matching on entities mentioned in passing
                    # e.g., "Pim Fortuyn" mentioned as example in Lale Gül article
                    nos_title_entities = set()
                    for nos_art in nos_articles:
                        title_lower = (nos_art.title or "").lower()
                        if nos_art.entities and title_lower:
                            for ent in nos_art.entities:
                                text = ent.get("text", "")
                                label = ent.get("label")
                                # Only include entities that appear in the TITLE
                                if text and len(text) >= 4 and text.lower() in title_lower:
                                    nos_title_entities.add(text.lower())

                    # Match: tweet distinctive entity must appear in NOS TITLE
                    # This ensures we only cluster when the tweet's main subject
                    # matches what the NOS article is actually about
                    shared_entities = article_distinctive.intersection(nos_title_entities)
                    if shared_entities:
                        # Strong boost when PERSON entities match (same specific story)
                        source_affinity_boost = 0.20 + min(0.30, len(shared_entities) * 0.10)
                        correlation_log.debug(
                            "source_affinity_entity_match",
                            article_id=article.id,
                            event_id=event.id,
                            shared_entities=list(shared_entities)[:5],
                            boost=source_affinity_boost,
                        )
                    else:
                        # No title entity match = no boost = won't cluster
                        correlation_log.debug(
                            "source_affinity_no_title_match",
                            article_id=article.id,
                            event_id=event.id,
                            tweet_distinctive=list(article_distinctive)[:5],
                            nos_title_entities=list(nos_title_entities)[:5],
                        )

            if event_articles_list and (article.extracted_locations or article.extracted_dates):
                # Check if any article in the event shares locations
                article_locs = set(loc.lower() for loc in (article.extracted_locations or []))
                if article_locs:
                    for event_art in event_articles_list:
                        event_art_locs = set(loc.lower() for loc in (event_art.extracted_locations or []))
                        if article_locs.intersection(event_art_locs):
                            location_boost = 0.10
                            break

                # Check if any article in the event shares dates
                article_dates = set(date.lower() for date in (article.extracted_dates or []))
                if article_dates:
                    for event_art in event_articles_list:
                        event_art_dates = set(date.lower() for date in (event_art.extracted_dates or []))
                        if article_dates.intersection(event_art_dates):
                            date_boost = 0.05
                            break

            boosted_score = breakdown.final + location_boost + date_boost + source_affinity_boost

            if location_boost > 0 or date_boost > 0 or source_affinity_boost > 0:
                correlation_log.debug(
                    "score_boost_applied",
                    event_id=event.id,
                    base_score=breakdown.final,
                    location_boost=location_boost,
                    date_boost=date_boost,
                    source_affinity_boost=source_affinity_boost,
                    boosted_score=boosted_score,
                )

            # Entity overlap check: very low overlap suggests different topics
            # Mark candidates with low entity overlap for special handling
            requires_llm_verification = breakdown.entities < self.settings.event_low_entity_llm_threshold

            event_titles = [event.title] + [event_art.title for event_art in event_articles_list]
            shared_title_words = max(
                (len(article_title_words & _title_words(title)) for title in event_titles),
                default=0,
            )

            scored.append(
                _Scored(
                    event=event,
                    breakdown=breakdown,
                    score=boosted_score,
                    requires_llm=requires_llm_verification,
                    affinity=source_affinity_boost,
                    location_boost=location_boost,
                    date_boost=date_boost,
                    type_mismatch=has_type_mismatch,
                    shared_title_words=shared_title_words,
                    place_mismatch=place_mismatch,
                )
            )

        # Sort candidates by boosted score (highest first)
        scored.sort(key=lambda candidate: candidate.score, reverse=True)

        # The LLM judges every candidate that may be the same news, and its verdict decides
        worth_asking = [c for c in scored if self._worth_asking(c)]
        return _Candidates(
            scored=scored,
            worth_asking=worth_asking,
            shortlist=self._shortlist(worth_asking),
            event_articles_map=event_articles_map,
        )

    async def _decide(
        self,
        *,
        session: AsyncSession,
        article: Article,
        features: ArticleFeatures,
        now: datetime,
        correlation_log,
        correlation_id: str | None,
        exclude_event_ids: frozenset[int] = frozenset(),
        llm_only: bool = False,
        as_of: datetime | None = None,
        found: _Candidates | None = None,
    ) -> _Decision:
        """Decide which event the article belongs to (none: a new one), without writing anything.

        exclude_event_ids: events that are no candidate (the article's own, when it is decided
        again).
        llm_only: join an event only on the LLM's verdict, never on the scores alone.
        as_of: judge as at that moment (see ``_candidates``).
        found: the candidates when the caller looked them up already (same arguments).
        """

        if found is None:
            found = await self._candidates(
                session=session,
                article=article,
                features=features,
                now=now,
                correlation_log=correlation_log,
                exclude_event_ids=exclude_event_ids,
                as_of=as_of,
            )
        scored = found.scored
        worth_asking = found.worth_asking
        llm_candidates = found.shortlist
        event_articles_map = found.event_articles_map
        threshold = self.settings.event_score_threshold

        decision = LLMEventDecision()
        asked: list[dict] = []
        if self.llm_client is not None and llm_candidates:
            asked = found.shown()
            correlation_log.debug("using_llm_for_decision", candidates_count=len(llm_candidates))
            if len(worth_asking) > len(llm_candidates):
                # The LLM sees EVENT_LLM_TOP_N items (4 since 2026-12-08, Story 14.54: with 2,
                # candidates stayed out of view in 50 of 221 verdicts). On 2026-11-19 the item with
                # the same news was the third of three (the AD on a stock market debut, RTL's item
                # left out): count how often an item with the same headline is left out before
                # raising it further
                shown = {c.event.id for c in llm_candidates}
                correlation_log.info(
                    "llm_candidates_left_out",
                    article_id=article.id,
                    shown=sorted(shown),
                    left_out=[
                        {"event_id": c.event.id, "title_words": c.shared_title_words}
                        for c in worth_asking
                        if c.event.id not in shown
                    ],
                )
            decision = await self._llm_select_best_event(
                article=article,
                candidates=[(c.event, c.score) for c in llm_candidates],
                correlation_id=correlation_id,
                event_articles_map=event_articles_map,
            )

            if decision.event_id is not None:
                chosen = next((c for c in llm_candidates if c.event.id == decision.event_id), None)
                if chosen is not None:
                    correlation_log.info(
                        "llm_selected_event",
                        event_id=chosen.event.id,
                        score=chosen.score,
                    )
                    return _Decision.join(chosen, threshold=threshold, by_llm=True, asked=asked)
            elif decision.new_event:
                # LLM was called and decided NEW_EVENT - respect this decision
                correlation_log.info(
                    "llm_decided_new_event",
                    article_id=article.id,
                    candidates_count=len(llm_candidates),
                )
                return _Decision(
                    threshold=threshold,
                    by_llm=True,
                    follows_event_id=decision.follows_event_id,
                    asked=asked,
                )
            else:
                # The call failed or the answer was unclear: that is no verdict, so the
                # scores decide (a provider outage must not split every story)
                correlation_log.info(
                    "llm_decision_unavailable_using_scores",
                    article_id=article.id,
                    candidates_count=len(llm_candidates),
                )

        llm_failed = self.llm_client is not None and bool(llm_candidates) and not decision.decided
        if llm_only:
            return _Decision(threshold=threshold, defer=llm_failed, asked=asked)

        chosen = self._join_on_scores(article, scored, correlation_log)
        if chosen is not None:
            # Use lower threshold for entity-matched source affinity candidates
            chosen_threshold = 0.35 if chosen.affinity > 0.25 else threshold
            if chosen.score >= chosen_threshold:
                return _Decision.join(
                    chosen, threshold=chosen_threshold, by_llm=False, asked=asked
                )

        # The LLM had to judge this article and could not: rather wait for the next round than
        # start an event of its own (on 2026-10-07 the session limit split 285 stories that way)
        news_time = article.published_at or article.fetched_at
        if news_time is not None and news_time.tzinfo is None:
            news_time = news_time.replace(tzinfo=timezone.utc)
        young = news_time is None or now - news_time <= DEFER_MAX_AGE
        return _Decision(threshold=threshold, defer=llm_failed and young, asked=asked)

    def _score_parameters(self) -> ScoreParameters:
        return ScoreParameters(
            weight_embedding=self.settings.event_score_weight_embedding,
            weight_tfidf=self.settings.event_score_weight_tfidf,
            weight_entities=self.settings.event_score_weight_entities,
            time_decay_half_life_hours=self.settings.event_score_time_decay_half_life_hours,
            time_decay_floor=self.settings.event_score_time_decay_floor,
        )

    def _worth_asking(self, candidate: _Scored) -> bool:
        """Whether the LLM should judge if the article belongs to this candidate (see LLM_ASK_*)."""

        if candidate.affinity > 0.25:  # Entity-confirmed affinity (Een Blik op de NOS)
            return True
        if candidate.score >= self.settings.event_llm_min_score:
            return True
        breakdown = candidate.breakdown
        if breakdown.embedding >= LLM_ASK_MIN_EMBEDDING and breakdown.tfidf >= LLM_ASK_MIN_TFIDF:
            return True
        if (
            breakdown.embedding >= LLM_ASK_ENTITY_EMBEDDING
            and breakdown.entities >= LLM_ASK_MIN_ENTITIES
            and breakdown.tfidf >= LLM_ASK_ENTITY_TFIDF
        ):
            return True
        if candidate.shared_title_words >= LLM_ASK_TITLE_WORDS_ALONE:
            return True
        return (
            breakdown.embedding >= LLM_ASK_TITLE_EMBEDDING
            and candidate.shared_title_words >= LLM_ASK_MIN_TITLE_WORDS
        )

    def _shortlist(self, asked: list[_Scored]) -> list[_Scored]:
        """The candidates the LLM sees, of those worth asking (highest score first).

        The best score goes first, then the candidates whose titles say the same (most shared
        words first), then the rest by score: in a busy story the nearest items are look-alikes,
        and the item with the same headline came last.
        """

        limit = self.settings.event_llm_top_n
        if len(asked) <= limit:
            return asked
        same_title = sorted(
            (c for c in asked[1:] if c.shared_title_words >= LLM_ASK_TITLE_WORDS_ALONE),
            key=lambda c: (-c.shared_title_words, -c.score),
        )
        others = [c for c in asked[1:] if c.shared_title_words < LLM_ASK_TITLE_WORDS_ALONE]
        return ([asked[0]] + same_title + others)[:limit]

    async def _title_candidates(
        self,
        session: AsyncSession,
        article: Article,
        *,
        known: set[int],
        now: datetime,
        as_of: datetime | None = None,
    ) -> list[VectorCandidate]:
        """Items that hold a recent article whose title shares words with this one's (see
        LLM_ASK_TITLE_WORDS_ALONE), and that the embeddings did not bring up. ``as_of``: only
        items and articles that were there at that moment (see ``_candidates``)."""

        from backend.app.services.vector_index import VectorCandidate

        words = _title_words(article.title)
        if len(words) < LLM_ASK_TITLE_WORDS_ALONE:
            return []
        news_time = article.published_at or article.fetched_at or now
        if news_time.tzinfo is None:
            news_time = news_time.replace(tzinfo=timezone.utc)
        published = func.coalesce(Article.published_at, Article.fetched_at)
        statement = (
            select(EventArticle.event_id, Article.title, Event.last_updated_at)
            .join(Article, Article.id == EventArticle.article_id)
            .join(Event, Event.id == EventArticle.event_id)
            .where(Event.archived_at.is_(None))
            .where(Article.id != article.id)
            .where(published >= min(news_time, now) - TITLE_CANDIDATE_WINDOW)
        )
        if as_of is not None:
            statement = statement.where(published <= as_of).where(Event.first_seen_at <= as_of)
        rows = await session.execute(statement)
        best: dict[int, tuple[int, datetime]] = {}
        for event_id, title, last_updated_at in rows:
            if event_id in known:
                continue
            shared = len(words & _title_words(title))
            if shared >= LLM_ASK_TITLE_WORDS_ALONE and shared > best.get(event_id, (0, now))[0]:
                best[event_id] = (shared, last_updated_at or now)
        ranked = sorted(best.items(), key=lambda item: -item[1][0])[:TITLE_CANDIDATE_LIMIT]
        return [
            VectorCandidate(
                event_id=event_id, similarity=0.0, distance=1.0, last_updated_at=updated
            )
            for event_id, (_, updated) in ranked
        ]

    async def _nearest_as_of(
        self, session: AsyncSession, features: ArticleFeatures, as_of: datetime
    ) -> list[VectorCandidate]:
        """The nearest items as the index would have given them at ``as_of`` (a backfill of the
        second look): items first seen later took places among the nearest, so look three times
        as far and keep the nearest that were there. The centroids are today's."""

        top_k = self.vector_index.default_top_k
        found = await self.vector_index.query_candidates(
            features.embedding, top_k=top_k * 3, now=as_of
        )
        if not found:
            return []
        there = set(
            (
                await session.execute(
                    select(Event.id)
                    .where(Event.id.in_([candidate.event_id for candidate in found]))
                    .where(Event.first_seen_at <= as_of)
                )
            ).scalars()
        )
        return [candidate for candidate in found if candidate.event_id in there][:top_k]

    def _join_on_scores(
        self,
        article: Article,
        scored: List[_Scored],
        correlation_log,
    ) -> _Scored | None:
        """The candidate to join without an LLM verdict, or None (the caller checks the
        threshold)."""

        # Type-based filtering: if types differ, only a very high score (> 0.70) joins on scores
        # alone. EXCEPTION: source affinity bypasses type mismatch for media commentary sources
        pool: List[_Scored] = []
        for candidate in scored:
            if candidate.place_mismatch:
                # Crime news at places that differ joins on the LLM's verdict only
                correlation_log.debug(
                    "crime_place_mismatch_needs_llm",
                    event_id=candidate.event.id,
                    score=candidate.score,
                )
                continue
            if candidate.type_mismatch:
                # Confirm affinity if:
                # 1. Entity match added extra boost (> 0.20 base), OR
                # 2. Embedding similarity is strong (> 0.45) indicating semantic relevance
                embedding_match = candidate.breakdown.embedding >= 0.45
                entity_match_confirmed = candidate.affinity > 0.25 or (
                    candidate.affinity > 0 and embedding_match
                )
                affinity_threshold = (
                    0.35 if entity_match_confirmed else self.settings.event_score_threshold
                )
                if candidate.affinity > 0 and candidate.score >= affinity_threshold:
                    correlation_log.debug(
                        "source_affinity_type_bypass",
                        event_id=candidate.event.id,
                        score=candidate.score,
                        source_affinity_boost=candidate.affinity,
                        note="Media commentary bypasses type mismatch",
                    )
                elif candidate.score < 0.70:
                    correlation_log.debug(
                        "low_confidence_cross_type_skip",
                        event_id=candidate.event.id,
                        score=candidate.score,
                    )
                    continue
            pool.append(candidate)

        if not pool:
            return None

        # PRIORITY 1: Source affinity candidates with confirmed relevance (media commentary)
        # Confirmed if: entity boost added (a > 0.25) OR embedding similarity strong (>= 0.45)
        affinity_candidates = [
            c
            for c in pool
            if c.affinity > 0.25 or (c.affinity > 0 and c.breakdown.embedding >= 0.45)
        ]
        if affinity_candidates:
            best = max(affinity_candidates, key=lambda c: c.score)
            correlation_log.info(
                "using_affinity_based_decision",
                event_id=best.event.id,
                score=best.score,
                source_affinity=best.affinity,
            )
            return best

        # For @eenblikopdenos tweets: if no entity-matched NOS events found,
        # don't fall back to regular clustering - create separate event instead
        # This prevents false positives where meta-commentary clusters with unrelated NOS content
        if article.source_name == "Een Blik op de NOS":
            correlation_log.info(
                "eenblikopdenos_no_entity_match",
                article_id=article.id,
                note="No entity-matched NOS events found, creating separate event",
            )
            return None

        # PRIORITY 2: Regular score-based selection (for non-eenblikopdenos sources)
        top = pool[0]

        # If top candidate has very low entity overlap (<0.05), skip automatic assignment
        # This protects against clustering unrelated articles from same source
        if top.breakdown.entities < self.settings.event_min_entity_overlap:
            correlation_log.info(
                "skipping_low_entity_overlap_candidate",
                event_id=top.event.id,
                score=top.score,
                entity_overlap=top.breakdown.entities,
                min_required=self.settings.event_min_entity_overlap,
            )
            return None
        if top.requires_llm and self.settings.event_llm_enabled:
            # LLM was supposed to verify but said NEW_EVENT or failed
            correlation_log.debug(
                "llm_rejected_low_entity_candidate",
                event_id=top.event.id,
                score=top.score,
                entity_overlap=top.breakdown.entities,
            )
            return None
        correlation_log.debug(
            "using_score_based_decision",
            event_id=top.event.id,
            score=top.score,
        )
        return top

    async def merge_split_events(
        self,
        *,
        hours: float = 72,
        older_than_hours: float = 0,
        limit: int = 100,
        dry_run: bool = True,
        correlation_id: str | None = None,
    ) -> Dict[str, object]:
        """Merge news items of one Dutch article into the item that has the same news.

        Until 2026-10-08 an article only reached the LLM above a score that most articles on the
        same news never got, a verdict below the threshold was overruled, a failed classification
        kept articles apart, and while the LLM could not judge (the Claude Code session limit)
        every article started an item of its own. Each item of one Dutch article published in the
        last ``hours`` is decided again, without itself; when the LLM puts the article with another
        item, the article moves there and the empty item is archived. Newest first, so an article
        joins the item that was there before it. ``older_than_hours`` leaves out the newest items
        (decided by an earlier run). ``dry_run`` only reports the moves.
        """

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=hours)
        single = (
            select(EventArticle.event_id)
            .group_by(EventArticle.event_id)
            .having(func.count(EventArticle.article_id) == 1)
            .subquery()
        )
        published = func.coalesce(Article.published_at, Article.fetched_at)
        stmt = (
            select(Event.id, Article.id)
            .join(single, single.c.event_id == Event.id)
            .join(EventArticle, EventArticle.event_id == Event.id)
            .join(Article, Article.id == EventArticle.article_id)
            .where(Event.archived_at.is_(None))
            .where(Article.is_international.is_(False))
            .where(published >= cutoff)
            .where(published <= now - timedelta(hours=older_than_hours))
            .order_by(published.desc())
            .limit(limit)
        )
        async with self.session_factory() as session:
            rows = (await session.execute(stmt)).all()

        stats: Dict[str, object] = {
            "checked": 0,
            "merged": 0,
            "kept": 0,
            "skipped": 0,
            "dry_run": dry_run,
        }
        moves: List[Dict[str, object]] = []
        # Items a move already involves are not decided again (in a dry run nothing moved yet)
        involved: set[int] = set()
        for event_id, article_id in rows:
            if event_id in involved:
                stats["skipped"] = int(stats["skipped"]) + 1
                continue
            async with self._assignment_lock:
                outcome, move = await self._merge_split_event(
                    event_id, article_id, dry_run=dry_run, correlation_id=correlation_id
                )
            if outcome == "llm_unavailable":
                stats["stopped"] = "llm_unavailable"
                break
            stats["checked"] = int(stats["checked"]) + 1
            stats[outcome] = int(stats[outcome]) + 1
            if move is not None:
                moves.append(move)
                involved.update({event_id, int(move["to_event"])})
        stats["moves"] = moves
        self.log.info(
            "split_events_merge_done",
            correlation_id=correlation_id,
            **{key: value for key, value in stats.items() if key != "moves"},
        )
        return stats

    async def _merge_split_event(
        self,
        event_id: int,
        article_id: int,
        *,
        dry_run: bool,
        correlation_id: str | None,
    ) -> tuple[str, Dict[str, object] | None]:
        correlation_log = self.log.bind(
            correlation_id=correlation_id, article_id=article_id, event_id=event_id
        )
        if await self._has_reader_content(event_id):
            return "skipped", None

        async with self.session_factory() as session:
            event = await session.get(Event, event_id)
            article = await session.get(Article, article_id)
            if event is None or article is None or event.archived_at is not None:
                return "skipped", None
            links = (
                await session.execute(select(EventArticle).where(EventArticle.event_id == event_id))
            ).scalars().all()
            if len(links) != 1 or links[0].article_id != article_id:
                return "skipped", None
            features, entity_payload = _article_to_features(article)
            if not features.embedding:
                return "skipped", None

            await self.vector_index.ensure_ready(session)
            now = datetime.now(timezone.utc)
            decision = await self._decide(
                session=session,
                article=article,
                features=features,
                now=now,
                correlation_log=correlation_log,
                correlation_id=correlation_id,
                exclude_event_ids=frozenset({event_id}),
                llm_only=True,
            )
            if decision.defer:
                return "llm_unavailable", None
            if decision.event is None or decision.breakdown is None:
                return "kept", None

            target = decision.event
            move: Dict[str, object] = {
                "article_id": article_id,
                "source": article.source_name,
                "title": article.title,
                "from_event": event_id,
                "to_event": target.id,
                "to_title": target.title,
            }
            if dry_run:
                return "merged", move

            await session.delete(links[0])
            await session.flush()
            await self._append_to_existing_event(
                session=session,
                repo=EventRepository(session),
                event=target,
                article=article,
                features=features,
                entity_payload=entity_payload,
                breakdown=decision.breakdown,
                location_boost=decision.location_boost,
                date_boost=decision.date_boost,
                timestamp=now,
                correlation_id=correlation_id,
                # The insight backfill redoes the analysis when a Dutch outlet joined: one at a
                # time, instead of all merged items at once
                schedule_insights=False,
            )
            event.archived_at = now
            event.article_count = 0
            documents = await self._merge_into(session, event, target)
            await session.commit()
            await self.vector_index.remove(event_id)
            correlation_log.info(
                "split_event_merged", to_event=target.id, documents_moved=documents
            )
            return "merged", move

    async def second_look(
        self,
        *,
        limit: int | None = None,
        dry_run: bool = False,
        since: datetime | None = None,
        until: datetime | None = None,
        correlation_id: str | None = None,
    ) -> Dict[str, object]:
        """Judge again the news items of a few Dutch newspaper articles (Story 14.54, "tweede
        blik"): what still got split comes together a few hours later.

        Active items first seen 2 to 30 hours ago (EVENT_SECOND_LOOK_*; ``since``/``until``: that
        window instead, a backfill or the measurement) with 1 to 3 Dutch newspaper articles, each
        once (``event_second_looks``), newest first. The item's earliest newspaper article is
        decided again without the item, on the LLM's verdict only (as ``merge_split_events``):
        - another item: every other newspaper article of the item is asked the same and goes
          where its own verdict puts it (a NEW_EVENT keeps it in the item). When all leave, the
          rest (foreign articles, talk show pieces, supplementary sources) moves along to the
          item that got the most, and ``move_articles`` archives the emptied item and points it
          there;
        - NEW_EVENT: kept; the item joins the story its FOLLOWS names when it has none yet;
        - no verdict (the LLM cannot judge): the round stops, nothing is noted for the item.
        The LLM is only asked again when the item's seed link notes the candidates it saw then
        and there is something new to show (``kept_unchanged`` otherwise), at most
        EVENT_SECOND_LOOK_MAX_ASKS calls a run. Never starts an item (a supplementary article
        never starts one) and never moves into an archived item; an item that got articles in
        this round is judged in a later one. ``dry_run`` writes nothing and lists what would
        happen.

        A backfill judges an item as the live job would have at its first_seen_at plus the
        maximum age (or a later article's own moment): items first seen later are no candidates,
        their articles after that moment are left out, and the windows count from it.
        """

        settings = self.settings
        log = self.log.bind(correlation_id=correlation_id, job="event_second_look")
        now = datetime.now(timezone.utc)
        backfill = since is not None or until is not None
        max_age = timedelta(hours=settings.event_second_look_max_age_hours)
        stats: Dict[str, object] = {
            "dry_run": dry_run,
            "since": since.isoformat() if since else None,
            "until": until.isoformat() if until else None,
            "items_in_window": 0,
            "looked": 0,
            "kept": 0,
            "kept_unchanged": 0,
            "merged": 0,
            "partly": 0,
            "skipped": 0,
            "left_for_later": 0,
            "asked": 0,
            "stopped": None,
            "moves": [],
            "items": [],
        }
        if self.llm_client is None:
            stats["stopped"] = "llm_disabled"
            return stats

        items = await self._second_look_items(now=now, since=since, until=until)
        stats["items_in_window"] = len(items)
        moves: list[dict] = []
        reports: list[dict] = []
        targets: set[int] = set()  # items that got articles in this round
        gone: set[int] = set()  # items emptied in this round (a dry run leaves them there)
        for item in items:
            if limit is not None and int(stats["looked"]) >= limit:
                break
            if item.event_id in targets or item.event_id in gone:
                stats["left_for_later"] = int(stats["left_for_later"]) + 1
                continue
            as_of = None
            if backfill and _as_utc(item.first_seen_at) + max_age < now:
                as_of = _as_utc(item.first_seen_at) + max_age
            async with self._assignment_lock:
                plan = await self._second_look_plan(
                    item,
                    as_of=as_of,
                    exclude=frozenset(gone | {item.event_id}),
                    asks_left=settings.event_second_look_max_asks - int(stats["asked"]),
                    correlation_id=correlation_id,
                )
            stats["asked"] = int(stats["asked"]) + plan.calls
            if plan.stop is not None:
                stats["stopped"] = plan.stop
                break
            if plan.outcome is None:  # archived or emptied meanwhile
                stats["left_for_later"] = int(stats["left_for_later"]) + 1
                continue

            outcome = plan.outcome
            item_moves: list[dict] = []
            if outcome in ("merged", "partly"):
                if dry_run:
                    item_moves = plan.moves(item.event_id)
                else:
                    outcome, item_moves = await self._second_look_moves(
                        item, plan, correlation_id=correlation_id
                    )
                targets.update(int(move["to_event"]) for move in item_moves)
                if outcome == "merged":
                    gone.add(item.event_id)
            if not dry_run:
                await self._record_second_look(item, outcome, plan, correlation_id=correlation_id)
            stats[outcome] = int(stats[outcome]) + 1
            stats["looked"] = int(stats["looked"]) + 1
            moves.extend(item_moves)
            reports.append({"outcome": outcome, **plan.report})
            log.info(
                "event_second_look_item",
                event_id=item.event_id,
                outcome=outcome,
                reason=plan.reason,
                calls=plan.calls,
                moved=[move["article_id"] for move in item_moves],
                follows=plan.follows,
                as_of=as_of.isoformat() if as_of else None,
                dry_run=dry_run,
            )

        stats["moves"] = moves
        stats["items"] = reports
        log.info(
            "event_second_look_done",
            **{key: value for key, value in stats.items() if key not in ("moves", "items")},
            moves_count=len(moves),
        )
        return stats

    async def _second_look_items(
        self, *, now: datetime, since: datetime | None, until: datetime | None
    ) -> list[_LookItem]:
        """The items the second look may judge, newest first (see ``second_look``)."""

        settings = self.settings
        min_age = timedelta(hours=settings.event_second_look_min_age_hours)
        if since is None and until is None:
            lower: datetime | None = now - timedelta(hours=settings.event_second_look_max_age_hours)
            upper = now - min_age
        else:
            lower, upper = since, until or now - min_age
        statement = (
            select(Event.id, Event.title, Event.first_seen_at)
            .where(Event.archived_at.is_(None))
            .where(Event.first_seen_at < upper)
            .where(~exists().where(EventSecondLook.event_id == Event.id))
            .order_by(Event.first_seen_at.desc(), Event.id.desc())
        )
        if lower is not None:
            statement = statement.where(Event.first_seen_at >= lower)
        counts: dict[int, int] = {}
        async with self.session_factory() as session:
            events = (await session.execute(statement)).all()
            ids = [event_id for event_id, _, _ in events]
            for start in range(0, len(ids), 500):
                rows = await session.execute(
                    select(EventArticle.event_id, Article.is_international, Article.source_metadata)
                    .join(Article, Article.id == EventArticle.article_id)
                    .where(EventArticle.event_id.in_(ids[start : start + 500]))
                )
                for event_id, international, metadata in rows:
                    if _newspaper(international, metadata):
                        counts[event_id] = counts.get(event_id, 0) + 1
        most = settings.event_second_look_max_articles
        return [
            _LookItem(event_id=event_id, title=title, first_seen_at=first_seen_at)
            for event_id, title, first_seen_at in events
            if 1 <= counts.get(event_id, 0) <= most
        ]

    async def _second_look_plan(
        self,
        item: _LookItem,
        *,
        as_of: datetime | None,
        exclude: frozenset[int],
        asks_left: int,
        correlation_id: str | None,
    ) -> _LookPlan:
        """Decide where the newspaper articles of ``item`` belong, without writing anything (the
        caller holds the assignment lock). See ``second_look``."""

        log = self.log.bind(correlation_id=correlation_id, event_id=item.event_id)
        plan = _LookPlan(
            report={
                "event_id": item.event_id,
                "title": item.title,
                "first_seen_at": _as_utc(item.first_seen_at).isoformat(),
                "as_of": as_of.isoformat() if as_of else None,
            }
        )
        async with self.session_factory() as session:
            event = await session.get(Event, item.event_id)
            if event is None or event.archived_at is not None:
                return plan
            rows = await session.execute(
                select(Article, EventArticle.scoring_breakdown)
                .join(EventArticle, EventArticle.article_id == Article.id)
                .where(EventArticle.event_id == item.event_id)
            )
            articles: list[Article] = []
            breakdowns: dict[int, Mapping] = {}
            for article, breakdown in rows:
                articles.append(article)
                breakdowns[article.id] = breakdown if isinstance(breakdown, Mapping) else {}
            papers = sorted(
                (a for a in articles if is_newspaper_article(a)),
                key=lambda a: (_article_moment(a), a.id),
            )
            others = [a for a in articles if not is_newspaper_article(a)]
            plan.rest = [a.id for a in others]
            plan.lines = {a.id: _article_line(a) for a in articles}
            plan.report["articles"] = [plan.lines[a.id] for a in papers]
            plan.report["rest"] = [plan.lines[a.id] for a in others]
            plan.report["follows"] = None
            if not papers:
                return plan
            first = papers[0]
            features, _ = _article_to_features(first)
            if not features.embedding:
                plan.outcome, plan.reason = "skipped", "no_embedding"
                return plan

            await self.vector_index.ensure_ready(session)
            found = await self._candidates(
                session=session,
                article=first,
                features=features,
                now=self._look_now(first, as_of),
                correlation_log=log,
                exclude_event_ids=exclude,
                as_of=self._look_as_of(first, as_of),
            )
            seed = breakdowns.get(first.id, {})
            note = seed.get("asked") if seed.get("decision") == "seed" else None
            if not found.worth_asking:
                plan.outcome, plan.reason = "kept_unchanged", "no_candidates"
                return plan
            if isinstance(note, list) and found.nothing_new_since(note):
                plan.outcome, plan.reason = "kept_unchanged", "nothing_new"
                return plan
            if asks_left < len(papers):  # room for every newspaper article of the item
                plan.stop = "max_asks"
                return plan
            if await self._has_reader_content(item.event_id):
                plan.outcome, plan.reason = "skipped", "reader_content"
                return plan

            decision = await self._decide(
                session=session,
                article=first,
                features=features,
                now=self._look_now(first, as_of),
                correlation_log=log,
                correlation_id=correlation_id,
                exclude_event_ids=exclude,
                llm_only=True,
                as_of=self._look_as_of(first, as_of),
                found=found,
            )
            plan.calls += 1 if decision.asked else 0
            if decision.defer:
                plan.stop = "llm_unavailable"
                return plan
            target = _look_target(decision)
            if target is None:
                plan.outcome = "kept"
                plan.verdicts = [(first.id, None)]
                follows = decision.follows_event_id
                if follows is not None and event.story_id is None:
                    plan.follows = follows
                    followed = await session.get(Event, follows)
                    plan.report["follows"] = {
                        "event_id": follows,
                        "title": followed.title if followed is not None else None,
                    }
                return plan

            found_targets = {target.id: target}
            verdicts: list[tuple[int, int | None]] = [(first.id, target.id)]
            for other in papers[1:]:
                other_features, _ = _article_to_features(other)
                if not other_features.embedding:
                    verdicts.append((other.id, None))
                    continue
                other_decision = await self._decide(
                    session=session,
                    article=other,
                    features=other_features,
                    now=self._look_now(other, as_of),
                    correlation_log=log.bind(article_id=other.id),
                    correlation_id=correlation_id,
                    exclude_event_ids=exclude,
                    llm_only=True,
                    as_of=self._look_as_of(other, as_of),
                )
                plan.calls += 1 if other_decision.asked else 0
                if other_decision.defer:
                    plan.stop = "llm_unavailable"
                    return plan
                other_target = _look_target(other_decision)
                if other_target is not None:
                    found_targets[other_target.id] = other_target
                verdicts.append((other.id, other_target.id if other_target else None))

            plan.verdicts = verdicts
            plan.outcome = "merged" if plan.main_target is not None else "partly"
            for target_id, found_target in found_targets.items():
                plan.targets[target_id] = {
                    "event_id": target_id,
                    "title": found_target.title,
                    "headlines": await self._dutch_headlines(session, target_id),
                }
            for article_id, target_id in verdicts:
                if target_id is not None:
                    plan.lines[article_id]["to"] = plan.targets[target_id]
            if plan.main_target is not None:
                for article_id in plan.rest:
                    plan.lines[article_id]["to"] = plan.targets[plan.main_target]
            return plan

    def _look_as_of(self, article: Article, as_of: datetime | None) -> datetime | None:
        """The moment a backfill judges ``article`` at: the item's (see ``second_look``), or the
        article's own when it came later; None (the real now) when that is not past."""

        if as_of is None:
            return None
        moment = max(as_of, _article_moment(article))
        return moment if moment < datetime.now(timezone.utc) else None

    def _look_now(self, article: Article, as_of: datetime | None) -> datetime:
        return self._look_as_of(article, as_of) or datetime.now(timezone.utc)

    async def _dutch_headlines(self, session: AsyncSession, event_id: int) -> list[str]:
        """The first three Dutch headlines of an item (what the dry run shows of a target)."""

        rows = await session.execute(
            select(Article.title)
            .join(EventArticle, EventArticle.article_id == Article.id)
            .where(EventArticle.event_id == event_id)
            .where(Article.is_international.is_(False))
            .order_by(func.coalesce(Article.published_at, Article.fetched_at), Article.id)
            .limit(3)
        )
        return [title for title in rows.scalars() if title]

    async def _second_look_moves(
        self, item: _LookItem, plan: _LookPlan, *, correlation_id: str | None
    ) -> tuple[str, list[dict]]:
        """Move the articles of ``item`` as ``plan`` says, through ``move_articles`` (centroids,
        index, archive, story, new analyses). The item that gets the rest goes last, so the move
        that empties the item points it there. Returns the outcome and the moves."""

        groups: dict[int, list[int]] = {}
        for article_id, target_id in plan.verdicts:
            if target_id is not None:
                groups.setdefault(target_id, []).append(article_id)
        main = plan.main_target
        if main is not None:
            groups[main] = groups[main] + plan.rest
        order = [target_id for target_id in groups if target_id != main]
        if main is not None:
            order.append(main)

        moves: list[dict] = []
        archived = False
        for number, target_id in enumerate(order, 1):
            try:
                result = await self.move_articles(
                    groups[target_id],
                    target_id,
                    correlation_id=correlation_id,
                    # The item is analysed again once, after its last move (none when emptied)
                    analyse_left=number == len(order),
                )
            except ValueError as exc:  # the item went away meanwhile
                self.log.warning(
                    "event_second_look_move_failed", event_id=item.event_id, error=str(exc)
                )
                break
            if item.event_id in result["kept_for_readers"]:
                plan.reason = "reader_content"
                break
            moves.extend(
                plan.move(item.event_id, int(article_id), target_id)
                for article_id in result["moved"]
            )
            archived = archived or item.event_id in result["archived_events"]
        if archived:
            return "merged", moves
        return ("partly" if moves else "skipped"), moves

    async def _record_second_look(
        self, item: _LookItem, outcome: str, plan: _LookPlan, *, correlation_id: str | None
    ) -> None:
        """Note the outcome (the item is judged once) and, for an item kept apart, its story."""

        details = {
            "articles": [
                {"article_id": article_id, "to_event": target_id}
                for article_id, target_id in plan.verdicts
            ],
            "rest_to": plan.main_target if outcome == "merged" else None,
            "follows": plan.follows,
            "asked": plan.calls,
            "as_of": plan.report.get("as_of"),
            "reason": plan.reason,
        }
        story = None
        async with self.session_factory() as session:
            if outcome == "kept" and plan.follows is not None:
                event = await session.get(Event, item.event_id)
                earlier = await session.get(Event, plan.follows)
                if event is not None and earlier is not None:
                    story = await link_follows(session, event, earlier)
            await session.merge(
                EventSecondLook(
                    event_id=item.event_id,
                    looked_at=datetime.now(timezone.utc),
                    outcome=outcome,
                    details=details,
                )
            )
            await session.commit()
        if story is not None:
            self.log.info(
                "event_story_linked",
                event_id=item.event_id,
                follows=plan.follows,
                story=story,
                correlation_id=correlation_id,
                by="second_look",
            )

    async def move_articles(
        self,
        article_ids: Sequence[int],
        to_event_id: int,
        *,
        from_event_id: int | None = None,
        correlation_id: str | None = None,
        analyse_left: bool = True,
    ) -> dict[str, object]:
        """Put articles in another news item (admin): the repair for news that stands in two
        items, or for an article that stands in the wrong one. ``from_event_id`` adds all
        articles of that item.

        An item that loses its last article is archived, unless readers searched or shared
        something on it: then its articles stay where they are. An item that keeps articles gets
        its centroids from those. The item the articles go to and every item that keeps articles
        are analysed again: an analysis describes the articles of its item (``analyse_left``
        False: only the item they go to, when a next move changes the others again). Raises
        ValueError when the item the articles go to does not exist.
        """

        log = self.log.bind(correlation_id=correlation_id, to_event=to_event_id)
        wanted = list(dict.fromkeys(article_ids))
        async with self._assignment_lock:
            async with self.session_factory() as session:
                target = await session.get(Event, to_event_id)
                if target is None:
                    raise ValueError(f"News item {to_event_id} does not exist")
                await self.vector_index.ensure_ready(session)
                repo = EventRepository(session)
                now = datetime.now(timezone.utc)
                if from_event_id is not None:
                    of_event = await session.execute(
                        select(EventArticle.article_id).where(
                            EventArticle.event_id == from_event_id
                        )
                    )
                    wanted = list(dict.fromkeys(wanted + list(of_event.scalars())))
                links = {
                    link.article_id: link
                    for link in (
                        await session.execute(
                            select(EventArticle).where(EventArticle.article_id.in_(wanted))
                        )
                    ).scalars()
                }
                sources = {link.event_id for link in links.values()} - {to_event_id}

                async def remaining(event_id: int) -> list[Article]:
                    rows = await session.execute(
                        select(Article)
                        .join(EventArticle, EventArticle.article_id == Article.id)
                        .where(EventArticle.event_id == event_id)
                    )
                    return list(rows.scalars().all())

                kept_for_readers: set[int] = set()
                for event_id in sources:
                    emptied = all(article.id in wanted for article in await remaining(event_id))
                    if emptied and await self._has_reader_content(event_id):
                        kept_for_readers.add(event_id)

                moved: list[int] = []
                skipped: list[int] = []
                departed: dict[int, list[Article]] = {}  # per item the articles that left it
                for article_id in wanted:
                    article = await session.get(Article, article_id)
                    link = links.get(article_id)
                    stays = link is not None and link.event_id in kept_for_readers | {to_event_id}
                    if article is None or stays:
                        skipped.append(article_id)
                        continue
                    features, entity_payload = _article_to_features(article)
                    if link is not None:
                        departed.setdefault(link.event_id, []).append(article)
                        await session.delete(link)
                        await session.flush()
                    breakdown = compute_hybrid_score(
                        features, _event_to_features(target), self._score_parameters(), now=now
                    )
                    scoring = breakdown.as_dict()
                    scoring["decision"] = "moved"
                    await repo.append_article_to_event(
                        event=target,
                        article=article,
                        embedding=features.embedding,
                        tfidf_vector=features.tfidf,
                        entities=entity_payload,
                        similarity_score=breakdown.final,
                        scoring_breakdown=scoring,
                        timestamp=now,
                    )
                    moved.append(article_id)

                if moved:
                    target.archived_at = None
                    # An item that was merged away and gets articles again stops redirecting
                    # (moving them back would else make two items point to each other)
                    target.merged_into_event_id = None
                    # The news started with its earliest article (the front page sorts on this):
                    # its earliest Dutch one, also when an earlier foreign article left (Story
                    # 14.54, item 12478)
                    refreshed_at = target.last_updated_at
                    of_target = await remaining(to_event_id)
                    refresh_centroid(target, of_target)
                    target.first_seen_at = first_moment(of_target) or target.first_seen_at
                    target.last_updated_at = refreshed_at

                archived: list[int] = []
                left: list[Event] = []
                documents_moved = 0
                for event_id in sorted(sources - kept_for_readers):
                    event = await session.get(Event, event_id)
                    if event is None:
                        continue
                    rest = await remaining(event_id)
                    if rest:
                        refresh_centroid(event, rest)
                        event.first_seen_at = first_moment(rest) or event.first_seen_at
                        # Its summary (and headline title) must not stay that of an article
                        # that left: the assignment shows them with this item as a candidate
                        refresh_seed_text(event, departed.get(event_id, []), rest)
                        left.append(event)
                    else:
                        event.archived_at = now
                        event.article_count = 0
                        archived.append(event_id)
                        # Its page redirects to where its articles went, and what hangs on it
                        # (posts, documents) goes along
                        documents_moved += await self._merge_into(session, event, target)
                await session.commit()

                for event_id in archived:
                    await self.vector_index.remove(event_id)
                for event in left + ([target] if moved else []):
                    if event.centroid_embedding:
                        await self.vector_index.upsert(
                            event.id,
                            event.centroid_embedding,
                            event.last_updated_at,
                            session=session,
                        )
                changed = ([to_event_id] if moved else []) + (
                    [event.id for event in left] if analyse_left else []
                )

        for event_id in changed:
            await self._maybe_schedule_insight_generation(
                event_id, None, correlation_id, changed=True
            )
        log.info(
            "articles_moved",
            moved=moved,
            skipped=skipped,
            archived=archived,
            documents_moved=documents_moved,
        )
        return {
            "to_event": to_event_id,
            "moved": moved,
            "skipped": skipped,
            "archived_events": archived,
            "kept_for_readers": sorted(kept_for_readers),
            # The archived items now point to ``to_event`` (merged_into_event_id, Story 14.54)
            "merged": archived,
            "documents_moved": documents_moved,
        }

    async def _merge_into(self, session: AsyncSession, source: Event, target: Event) -> int:
        """``source`` lost all its articles to ``target``: point it there in its story (its page
        redirects there) and move its documents (posts on X, Bluesky and Mastodon, background
        documents, Kamervragen, press releases) along, except those ``target`` already has (one
        document per item and address, ``uq_event_documents_event_url``). Returns how many moved;
        does not commit."""

        await mark_merged(session, source, target)
        documents = list(
            (
                await session.execute(
                    select(EventDocument).where(EventDocument.event_id == source.id)
                )
            ).scalars()
        )
        if not documents:
            return 0
        there = set(
            (
                await session.execute(
                    select(EventDocument.url).where(EventDocument.event_id == target.id)
                )
            ).scalars()
        )
        moved = 0
        for document in documents:
            if document.url in there:
                continue  # it stays with the archived item
            document.event_id = target.id
            there.add(document.url)
            moved += 1
        if moved:
            await session.flush()
        return moved

    async def _has_reader_content(self, event_id: int) -> bool:
        """Whether readers searched or shared something on this event (then it is never merged)."""

        statement = text(
            "SELECT 1 FROM voice_searches WHERE event_id = :event_id "
            "UNION ALL SELECT 1 FROM shared_entries WHERE event_id = :event_id LIMIT 1"
        )
        # The website writes these tables where it reads (Supabase, Story INFRA-2)
        sessions = get_frontend_sessionmaker() if get_settings().supabase_database_url else self.session_factory
        try:
            async with sessions() as session:
                result = await session.execute(statement, {"event_id": event_id})
                return result.first() is not None
        except SQLAlchemyError:  # Tables of migrations 009/012 missing (tests): no reader content
            return False

    async def _append_to_existing_event(
        self,
        *,
        session: AsyncSession,
        repo: EventRepository,
        event: Event,
        article: Article,
        features: ArticleFeatures,
        entity_payload: List[Dict[str, Optional[str]]],
        breakdown: ScoreBreakdown,
        location_boost: float = 0.0,
        date_boost: float = 0.0,
        timestamp: datetime,
        correlation_id: str | None,
        schedule_insights: bool = True,
    ) -> EventAssignmentResult:
        # Unarchive event if it was archived (for @eenblikopdenos linking to older NOS events)
        if event.archived_at is not None:
            self.log.info(
                "unarchiving_event_for_new_article",
                event_id=event.id,
                article_source=article.source_name,
                was_archived_at=event.archived_at.isoformat(),
            )
            event.archived_at = None

        if article.event_type is None and is_supplementary(article):
            # A supplementary article is not classified (enrich_service): it takes its item's type
            article.event_type = event.event_type

        boosted_score = breakdown.final + location_boost + date_boost
        scoring_dict = breakdown.as_dict()
        scoring_dict["location_boost"] = location_boost
        scoring_dict["date_boost"] = date_boost
        scoring_dict["boosted_final"] = boosted_score

        event_article_link = await repo.append_article_to_event(
            event=event,
            article=article,
            embedding=features.embedding,
            tfidf_vector=features.tfidf,
            entities=entity_payload,
            similarity_score=boosted_score,
            scoring_breakdown=scoring_dict,
            timestamp=timestamp,
        )
        await session.commit()
        if event.centroid_embedding:
            await self.vector_index.upsert(
                event.id,
                event.centroid_embedding,
                event.last_updated_at,
                session=session,
            )
        if schedule_insights:
            await self._maybe_schedule_insight_generation(
                event.id, event.last_updated_at, correlation_id
            )
        return EventAssignmentResult(
            article_id=article.id,
            event_id=event.id,
            created=False,
            score=boosted_score,
            threshold=self.settings.event_score_threshold,
            breakdown=scoring_dict,
        )

    async def _seed_new_event(
        self,
        *,
        session: AsyncSession,
        repo: EventRepository,
        article: Article,
        features: ArticleFeatures,
        entity_payload: List[Dict[str, Optional[str]]],
        timestamp: datetime,
        correlation_id: str | None,
        schedule_insights: bool = True,
        asked: list[dict] | None = None,
        follows_event_id: int | None = None,
    ) -> EventAssignmentResult:
        """Start a news item with this article. ``asked``: the candidates the LLM saw when its
        verdict started the item (``_Decision.asked_note``), kept on the seed link for the second
        look. ``follows_event_id``: the item whose story it continues (the LLM's FOLLOWS), linked
        in the same transaction when that item is still there (Story 14.54)."""

        event = await repo.create_event_skeleton(
            article=article,
            centroid_embedding=features.embedding,
            centroid_tfidf=features.tfidf,
            centroid_entities=entity_payload,
            timestamp=timestamp,
        )
        seed_breakdown = _default_seed_breakdown(bool(features.entity_texts))
        scoring_payload = seed_breakdown.as_dict()
        scoring_payload["decision"] = "seed"
        if asked is not None:
            scoring_payload["asked"] = asked
        event_article_link = await repo.append_article_to_event(
            event=event,
            article=article,
            embedding=features.embedding,
            tfidf_vector=features.tfidf,
            entities=entity_payload,
            similarity_score=seed_breakdown.final,
            scoring_breakdown=scoring_payload,
            timestamp=timestamp,
        )
        if follows_event_id is not None:
            earlier = await session.get(Event, follows_event_id)
            # Only an item that is there: active, or merged into an active one
            story = (
                await link_follows(session, event, earlier, active_only=True)
                if earlier is not None
                else None
            )
            if story is not None:
                self.log.info(
                    "event_story_linked",
                    event_id=event.id,
                    follows=event.follows_event_id,
                    story=story,
                    correlation_id=correlation_id,
                )
        await session.commit()
        if event.centroid_embedding:
            await self.vector_index.upsert(
                event.id,
                event.centroid_embedding,
                event.last_updated_at,
                session=session,
            )
        if schedule_insights:
            await self._maybe_schedule_insight_generation(
                event.id, event.last_updated_at, correlation_id
            )
        return EventAssignmentResult(
            article_id=article.id,
            event_id=event.id,
            created=True,
            score=seed_breakdown.final,
            threshold=self.settings.event_score_threshold,
            breakdown=scoring_payload,
        )

    async def _maybe_schedule_insight_generation(
        self,
        event_id: int,
        last_updated_at: datetime | None,
        correlation_id: str | None,
        *,
        changed: bool = False,
    ) -> None:
        """Start a new analysis when the last one is older than the item's last article.

        ``changed``: the item's articles were changed by hand, so its analysis describes articles
        it no longer has or misses the ones it got: analyse again, however new that analysis is.
        """

        if not self.auto_generate_insights or self.insight_service is None:
            return

        if event_id in self._pending_insight_events:
            return

        if not changed and not await self._insight_needs_refresh(event_id, last_updated_at):
            return

        self._pending_insight_events.add(event_id)

        async def _run() -> None:
            # Use semaphore to limit concurrent insight generations
            # This prevents database connection pool exhaustion
            async with self._insight_semaphore:
                try:
                    await self.insight_service.generate_for_event(event_id, correlation_id=correlation_id)
                except Exception as exc:  # pragma: no cover - defensive logging
                    self.log.warning(
                        "insight_autogen_failed",
                        event_id=event_id,
                        error=str(exc),
                        correlation_id=correlation_id,
                    )
                finally:
                    self._pending_insight_events.discard(event_id)
                    self._insight_tasks.pop(event_id, None)

        task = asyncio.create_task(_run(), name=f"generate-insights-{event_id}")
        self._insight_tasks[event_id] = task

    async def _llm_select_best_event(
        self,
        article: Article,
        candidates: List[tuple[Event, float]],
        correlation_id: str | None = None,
        event_articles_map: dict[int, List[Article]] | None = None,
    ) -> "LLMEventDecision":
        """Ask the LLM which candidate the article belongs to, or whether it is a new event.

        A failed call or an unclear answer is no decision (``decided`` is False): the caller then
        falls back to the scores instead of creating a new event.
        """
        if not self.llm_client or not candidates:
            return LLMEventDecision()

        event_articles_map = event_articles_map or {}
        rules = ASSIGNMENT_RULES

        # Use specialized prompt for Een Blik op de NOS (media commentary: its videos, before 2026-10
        # its tweets)
        if article.source_name == "Een Blik op de NOS":
            rules_name = "een_blik"
            article_text = _prompt_article_text(article)
            candidates_text = _prompt_candidates(
                article, candidates, event_articles_map, show_times=False
            )
            prompt = f"""Je beoordeelt of een bericht van Een Blik op de NOS (kritiek op de NOS) hoort bij een NOS nieuwsbericht.

BERICHT VAN EEN BLIK OP DE NOS:
{article_text}

KANDIDAAT NOS ARTIKELEN:
{candidates_text}

BESLISREGELS:

CLUSTER (kies EVENT_X) ALLEEN als:
• Het bericht SPECIFIEK commentaar geeft op het NOS artikel
• Het bericht het NOS artikel bekritiseert, aanvult of becommentarieert
• De HOOFDPERSOON of het HOOFDONDERWERP van het bericht overeenkomt met het NOS artikel

NIEUW EVENT (NEW_EVENT) als:
• Het bericht over een ANDER onderwerp gaat dan het NOS artikel
• Het bericht alleen toevallig dezelfde persoon noemt in een andere context
• Het bericht algemene mediakritiek is zonder specifieke link naar dit NOS artikel
• De hoofdpersoon in het bericht (bijv. "Pim van Galen") verschilt van de hoofdpersoon in het NOS artikel (bijv. "Lale Gül")

VOORBEELD:
• Bericht over "NOS berichtgeving over Wilders" + NOS artikel "Wilders hervat campagne" → EVENT_X (zelfde onderwerp)
• Bericht over "Pim van Galen gedrag" + NOS artikel "Lale Gül beveiliging" → NEW_EVENT (andere hoofdpersoon!)
• Bericht met algemene NOS kritiek + willekeurig NOS artikel → NEW_EVENT (geen specifieke link)

{VERDICT_FORMAT}"""
        else:
            rules_name = rules.name
            prompt = assignment_prompt(article, candidates, event_articles_map, rules=rules)

        try:
            response: LLMResponse = await self.llm_client.generate_text(
                prompt=prompt,
                temperature=0.1,
                # Room for the reason, the verdict and the FOLLOWS line (Story 14.54)
                max_tokens=260,
            )

            decision = response.content.strip().upper()
            choice, follows = parse_assignment(decision, len(candidates))
            follows_event_id = candidates[follows - 1][0].id if follows else None
            self.log.info(
                "llm_event_decision",
                article_id=article.id,
                decision=(
                    decision[:80] if choice is None else f"EVENT_{choice}" if choice else "NEW_EVENT"
                ),
                reason=response.content.strip()[:200],
                follows=follows_event_id,
                rules=rules_name,
                candidates=[event.id for event, _ in candidates],
                candidates_count=len(candidates),
                correlation_id=correlation_id,
            )

            if choice == 0:
                return LLMEventDecision(new_event=True, follows_event_id=follows_event_id)
            if choice is not None:
                return LLMEventDecision(event_id=candidates[choice - 1][0].id)

            # Default to None if unclear
            self.log.warning(
                "llm_decision_unclear",
                article_id=article.id,
                decision=decision,
                correlation_id=correlation_id,
            )
            return LLMEventDecision()

        except Exception as exc:
            self.log.warning(
                "llm_decision_failed",
                article_id=article.id,
                error=str(exc),
                correlation_id=correlation_id,
            )
            return LLMEventDecision()

    async def _insight_needs_refresh(
        self,
        event_id: int,
        last_updated_at: datetime | None,
    ) -> bool:
        async with self.session_factory() as session:
            repo = InsightRepository(session)
            insight = await repo.get_latest_insight(event_id)

        if insight is None:
            return True

        if insight.generated_at is None:
            return True

        if last_updated_at is None:
            return False

        latest_generated = insight.generated_at if insight.generated_at.tzinfo else insight.generated_at.replace(tzinfo=timezone.utc)
        refreshed_at = last_updated_at if last_updated_at.tzinfo else last_updated_at.replace(tzinfo=timezone.utc)

        if refreshed_at <= latest_generated:
            return False

        return (refreshed_at - latest_generated) >= self.insight_refresh_ttl


__all__ = ["EventService", "EventAssignmentResult"]
