"""Het beoordelingskader zonder AI (Story 14.49): what the article texts themselves show.

Per news item, from its Dutch articles (``docs/beoordelingskader.md`` names the questions):
- ``voices``: who speaks at which outlet and who is only named there (``nlp/voices.py``), with the
  verb the outlet uses ("zegt", "beweert", "erkent") and the place in the text;
- ``details``: the numbers an outlet gives and the outlets that tell the news without them
  (``nlp/details.py``);
- ``articles``: per article its length, its kind (opinie, column, analyse, liveblog …, from the
  address, the feed's sections or the headline) and its writers (``authors``: name, function,
  author page; Story 14.60), ``author`` the first of them;
- ``silent``: main sources ("Hoofdbron") without an article in a news item that at least
  ``SILENT_MIN_MAIN_SOURCES`` main sources bring. An outlet counts as silent only when it published
  in those days and none of its headlines shares the item's distinctive words: an article that was
  not put in the item must not look like silence (it is kept as ``elsewhere``). OFF
  (``EVENT_COVERAGE_SILENT_ENABLED``): checked by hand on 2026-12-06, the feeds carry only part of
  what an outlet publishes (AD about 15 articles a day), so "no article in our database" is not
  "the outlet does not bring it"; and one of four checked cells was an article the title words
  missed. Never show it as silence without a source that has every article of an outlet.

``EventCoverageService`` stores the result in ``event_coverage`` (one row per news item, published
to Supabase; no article text in it) and the pattern per outlet over the last
``PATTERN_DAYS`` days in ``outlet_patterns``. It runs in the exploration refresh, after the places.
A talk show is left out of the text reading: its speakers are checked in its own step.
"""

from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import get_logger
from backend.app.db.models import (
    Article,
    Event,
    EventArticle,
    EventCoverage,
    LLMInsight,
    NewsSource,
    OutletPattern,
)
from backend.app.ingestion.bylines import stored_authors
from backend.app.nlp.details import event_details
from backend.app.nlp.sourcing import item_sourcing
from backend.app.nlp.voices import VERB_COLOUR, VoiceArticle, event_voices, fold

logger = get_logger(__name__).bind(component="EventCoverageService")

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]


SILENT_MIN_MAIN_SOURCES = 3
SILENT_WINDOW_HOURS = 36
PATTERN_DAYS = 30
BATCH_SIZE = 50


def _default_session_factory() -> AbstractAsyncContextManager[AsyncSession]:
    from backend.app.db.session import get_sessionmaker

    return get_sessionmaker()()


def _entities(raw: Any) -> list[tuple[str, str]]:
    if not isinstance(raw, list):
        return []
    return [
        (str(item.get("text", "")).strip(), str(item.get("label", "")))
        for item in raw
        if isinstance(item, dict) and item.get("text")
    ]


EXTRA_MEDIA = [
    "ANP", "Reuters", "AFP", "AP", "DPA", "Belga", "Bloomberg", "BBC", "CNN", "X", "Twitter", "VRT",
    "NPO", "Nieuwsuur", "EenVandaag", "WNL", "BNR", "RTL", "ANP/AFP", "Telegraaf", "Volkskrant",
    "Parool", "NRC", "FD", "Financieele Dagblad", "Algemeen Dagblad", "Politico", "Guardian",
]  # fmt: skip


def is_talkshow(article: dict[str, Any]) -> bool:
    meta = article.get("source_metadata")
    # A press release that became a source (Story 14.56) is no written article of an outlet either
    return isinstance(meta, dict) and (
        bool(meta.get("talkshow")) or meta.get("media_type") == "persbericht"
    )


# --- Vorm: what kind of piece, how long, by whom --------------------------------------------------

_KIND_IN_URL: tuple[tuple[str, str], ...] = (
    ("liveblog", r"/live(blog)?s?[/-]|liveblog"),
    ("column", r"/columns?[/-]|/columnisten/|-column-"),
    (
        "opinie",
        r"/opinie[/-]|/opinion/|/commentaar/|/ingezonden|/lezersbrieven|/brieven/|/wat-u-zegt/",
    ),
    ("analyse", r"/analyse[/-]|/nieuwsanalyse|/duiding/"),
    ("interview", r"/interview[/-]"),
    ("achtergrond", r"/achtergrond[/-]|/reportage[/-]|/longread"),
    ("recensie", r"/recensies?[/-]"),
    ("podcast", r"/podcasts?[/-]"),
)
_KIND_IN_TITLE: tuple[tuple[str, str], ...] = (
    ("liveblog", r"^(liveblog|live)\b[ :|]"),
    ("column", r"^column\b[ :|]"),
    ("opinie", r"^(opinie|commentaar|ingezonden)\b[ :|]"),
    ("analyse", r"^(analyse|nieuwsanalyse)\b[ :|]"),
    ("interview", r"^interview\b[ :|]"),
)
_KIND_IN_SECTION = {
    "column": "column", "columns": "column", "opinie": "opinie", "commentaar": "opinie",
    "opinie & debat": "opinie", "lezersbrieven": "opinie", "analyse": "analyse",
    "liveblog": "liveblog",
    "interview": "interview", "achtergrond": "achtergrond", "recensie": "recensie",
    "satire": "satire",
}  # fmt: skip


def article_kind(url: str | None, title: str | None, sections: Iterable[str] = ()) -> str | None:
    """What kind of piece this is when the outlet says so itself; None for plain news."""

    for section in sections:
        kind = _KIND_IN_SECTION.get(str(section).strip().lower())
        if kind:
            return kind
    low_title = (title or "").strip().lower()
    for kind, pattern in _KIND_IN_TITLE:
        if re.search(pattern, low_title):
            return kind
    low_url = (url or "").lower()
    for kind, pattern in _KIND_IN_URL:
        if re.search(pattern, low_url):
            return kind
    return None


def article_sections(meta: Any) -> list[str]:
    """The sections an article stands in: the feed's categories and the page's own section."""

    meta = meta if isinstance(meta, dict) else {}
    sections = (
        [str(c) for c in meta.get("categories") or [] if c]
        if isinstance(meta.get("categories"), list)
        else []
    )
    if meta.get("page_section"):
        sections.append(str(meta["page_section"]))
    return sections


# Owner 2026-12-12: "Columns en dat soort dingen hoeven niet als hoofdbron". A column, an opinion
# piece (also a commentary or readers' letters) or a review of a newspaper joins news that is there,
# like a magazine, and never starts a news item or makes one news of a main source
OPINION_KINDS = frozenset({"column", "opinie", "recensie"})


def opinion_kind(url: str | None, title: str | None, meta: Any) -> str | None:
    """The kind of an opinion piece (column, opinie, recensie), or None for news."""

    kind = article_kind(url, title, article_sections(meta))
    return kind if kind in OPINION_KINDS else None


def article_form(article: dict[str, Any]) -> dict[str, Any]:
    meta = (
        article.get("source_metadata") if isinstance(article.get("source_metadata"), dict) else {}
    )
    sections = article_sections(meta)
    author = str(meta.get("author") or "").strip()
    form: dict[str, Any] = {"words": len(str(article.get("content") or "").split())}
    kind = article_kind(article.get("url"), article.get("title"), sections)
    if kind:
        form["kind"] = kind
    # Wie schreef het? (Story 14.60): every writer with his function and author page; an article
    # stored before the writers were read gets the feed's author, cleaned
    writers = stored_authors(meta, article.get("source_name"))
    if writers:
        form["authors"] = writers
        form["author"] = writers[0]["name"]
    # A feed that names the outlet as the author names nobody
    elif (
        author and fold(author) != fold(str(article.get("source_name") or "")) and len(author) <= 80
    ):
        form["author"] = author
    return form


# --- Zwijgende media -------------------------------------------------------------------------------

_STOP = {
    "voor", "naar", "over", "door", "tegen", "zonder", "tijdens", "onder", "tussen", "rond", "sinds",
    "niet", "geen", "meer", "minder", "veel", "weer", "toch", "nog", "ook", "maar", "want", "omdat",
    "deze", "dit", "die", "dat", "haar", "zijn", "hun", "onze", "wordt", "worden", "werd", "heeft",
    "hebben", "gaat", "gaan", "komt", "komen", "moet", "moeten", "kan", "kunnen", "wil", "willen",
    "zegt", "zeggen", "nieuwe", "nieuw", "eerste", "laatste", "grote", "groot", "jaar", "jaren",
    "dagen", "week", "nederland", "nederlandse", "live", "liveblog", "video", "column", "opinie",
    "waarom", "hoe", "wat", "wie", "waar", "zo", "dan", "als", "bij", "met", "van", "het", "een",
    "de", "en", "of", "op", "in", "te", "is", "na", "om", "uit", "aan", "er", "al", "nu", "tot",
}  # fmt: skip


def title_words(title: str | None) -> set[str]:
    """The words of a headline that say what it is about (folded, no little words)."""

    return {
        word for word in re.findall(r"[^\W\d_][\w\-]{3,}", fold(title or "")) if word not in _STOP
    }


def distinctive_words(titles: Sequence[str | None], analysis_title: str | None) -> set[str]:
    """Words that at least two headlines of the item share, or that its analysis title has."""

    counts = Counter[str]()
    for title in titles:
        counts.update(title_words(title))
    words = {word for word, count in counts.items() if count >= 2}
    return words | title_words(analysis_title)


def is_same_news(headline: str | None, distinctive: set[str], *, shared: int = 2) -> bool:
    return len(title_words(headline) & distinctive) >= shared


# --- One news item ---------------------------------------------------------------------------------


def build_coverage(articles: Sequence[dict[str, Any]], media: Sequence[str]) -> dict[str, Any]:
    """Pure: voices, details and form of one news item from its Dutch articles."""

    written = [a for a in articles if not is_talkshow(a) and (a.get("content") or "").strip()]
    voices = event_voices(
        (
            VoiceArticle(
                article_id=int(a["id"]),
                outlet=str(a.get("source_name") or "Onbekend"),
                text=str(a["content"]),
                entities=_entities(a.get("entities")),
            )
            for a in written
        ),
        media_names=media,
    )
    outlets = {str(a.get("source_name") or "Onbekend") for a in written}
    return {
        "voices": [
            {
                "key": voice.key,
                "name": voice.name,
                "kind": voice.kind,
                "outlets": [
                    {
                        "outlet": o.outlet,
                        "speaks": o.speaks,
                        **({"verb": o.verb} if o.verb else {}),
                        **({"position": o.position} if o.position is not None else {}),
                        "article_ids": o.article_ids,
                    }
                    for o in voice.outlets
                ],
            }
            for voice in voices
        ],
        # A number is a difference only with something to compare
        "details": (
            event_details(
                (str(a.get("source_name") or "Onbekend"), str(a["content"])) for a in written
            )
            if len(outlets) >= 2
            else []
        ),
        "articles": _with_sourcing(
            {str(int(a["id"])): article_form(a) for a in articles if not is_talkshow(a)},
            item_sourcing(written, media),
        ),
    }


def _with_sourcing(
    forms: dict[str, dict[str, Any]], sourcing: dict[int, list[dict[str, Any]]]
) -> dict[str, dict[str, Any]]:
    """Story 14.59: per article what it names as its source (``via``), next to its form."""

    for article_id, readings in sourcing.items():
        form = forms.get(str(article_id))
        if form is not None and readings:
            form["via"] = readings
    return forms


def evidence(articles: Sequence[dict[str, Any]], media: Sequence[str]) -> list[dict[str, Any]]:
    """For measuring: every "speaks" cell with the sentence that made it one."""

    written = [a for a in articles if not is_talkshow(a) and (a.get("content") or "").strip()]
    voices = event_voices(
        (
            VoiceArticle(
                int(a["id"]),
                str(a.get("source_name") or "Onbekend"),
                str(a["content"]),
                _entities(a.get("entities")),
            )
            for a in written
        ),
        media_names=media,
    )
    return [
        {
            "name": voice.name,
            "kind": voice.kind,
            "outlet": o.outlet,
            "verb": o.verb,
            "sentence": o.sentence,
        }
        for voice in voices
        for o in voice.outlets
        if o.speaks
    ]


class EventCoverageService:
    def __init__(
        self, *, settings: Settings | None = None, session_factory: SessionFactory | None = None
    ) -> None:
        self.settings = settings or get_settings()
        self._session = session_factory or _default_session_factory
        self._media: list[str] | None = None
        self._main: list[str] | None = None
        self.last_run: dict[str, Any] | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.settings.event_coverage_enabled)

    async def _sources(self, session: AsyncSession) -> tuple[list[str], list[str]]:
        if self._media is None or self._main is None:
            rows = (
                await session.execute(
                    select(NewsSource.display_name, NewsSource.is_main_source, NewsSource.enabled)
                )
            ).all()
            self._media = [str(name) for name, _main, _on in rows if name] + EXTRA_MEDIA
            self._main = [str(name) for name, main, on in rows if name and main and on]
        return self._media, self._main

    async def load_articles(self, session: AsyncSession, event_id: int) -> list[dict[str, Any]]:
        rows = await session.execute(
            select(
                Article.id,
                Article.source_name,
                Article.title,
                Article.content,
                Article.entities,
                Article.source_metadata,
                Article.url,
                Article.published_at,
            )
            .join(EventArticle, EventArticle.article_id == Article.id)
            .where(
                EventArticle.event_id == event_id,
                or_(Article.is_international.is_(False), Article.is_international.is_(None)),
            )
            .order_by(Article.id)
        )
        return [dict(row._mapping) for row in rows.all()]

    async def silent_outlets(
        self,
        session: AsyncSession,
        event_id: int,
        articles: Sequence[dict[str, Any]],
        main: Sequence[str],
        analysis_title: str | None,
    ) -> dict[str, Any] | None:
        """Main sources that do not bring this news; None when too few main sources bring it."""

        present = {str(a.get("source_name")) for a in articles}
        have = [name for name in main if name in present]
        absent = [name for name in main if name not in present]
        if len(have) < SILENT_MIN_MAIN_SOURCES or not absent:
            return None
        times = [a["published_at"] for a in articles if a.get("published_at")]
        if not times:
            return None
        window = timedelta(hours=SILENT_WINDOW_HOURS)
        start, end = min(times) - window, max(times) + window
        distinctive = distinctive_words([a.get("title") for a in articles], analysis_title)
        rows = (
            await session.execute(
                select(Article.id, Article.source_name, Article.title, EventArticle.event_id)
                .outerjoin(EventArticle, EventArticle.article_id == Article.id)
                .where(
                    Article.source_name.in_(absent),
                    Article.published_at >= start,
                    Article.published_at <= end,
                )
            )
        ).all()
        published = Counter[str]()
        elsewhere: dict[str, dict[str, Any]] = {}
        for article_id, source, title, other_event in rows:
            published[str(source)] += 1
            if str(source) not in elsewhere and is_same_news(title, distinctive):
                elsewhere[str(source)] = {
                    "outlet": str(source),
                    "article_id": int(article_id),
                    **(
                        {"event_id": int(other_event)}
                        if other_event and other_event != event_id
                        else {}
                    ),
                }
        return {
            "have": have,
            # Published in those days, and no headline about this news
            "silent": [name for name in absent if published[name] and name not in elsewhere],
            "elsewhere": list(elsewhere.values()),
        }

    async def compute(self, event_id: int, *, with_evidence: bool = False) -> dict[str, Any] | None:
        async with self._session() as session:
            articles = await self.load_articles(session, event_id)
            if not articles:
                return None
            media, main = await self._sources(session)
            title = (
                await session.execute(
                    select(LLMInsight.summary)
                    .where(LLMInsight.event_id == event_id)
                    .order_by(LLMInsight.generated_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            analysis_title = (title or "").strip().split("\n", 1)[0] or None
            silent = (
                await self.silent_outlets(session, event_id, articles, main, analysis_title)
                if self.settings.event_coverage_silent_enabled
                else None
            )
        coverage = build_coverage(articles, media)
        coverage["silent"] = silent
        if with_evidence:
            coverage["evidence"] = evidence(articles, media)
        return coverage

    async def refresh_events(
        self, event_ids: Iterable[int], *, dry_run: bool = False
    ) -> dict[str, int]:
        """Recompute the coverage of ``event_ids``; a row is written only when it changed."""

        ids = list(dict.fromkeys(int(event_id) for event_id in event_ids))
        result = {"requested": len(ids), "written": 0, "unchanged": 0, "deleted": 0}
        for event_id in ids:
            coverage = await self.compute(event_id)
            async with self._session() as session:
                current = await session.get(EventCoverage, event_id)
                if coverage is None:
                    if current is not None:
                        result["deleted"] += 1
                        if not dry_run:
                            await session.execute(
                                delete(EventCoverage).where(EventCoverage.event_id == event_id)
                            )
                            await session.commit()
                    continue
                values = {
                    "voices": coverage["voices"],
                    "details": coverage["details"],
                    "articles": coverage["articles"],
                    "silent": coverage["silent"],
                }
                if current is not None and all(getattr(current, k) == v for k, v in values.items()):
                    result["unchanged"] += 1
                    continue
                result["written"] += 1
                if dry_run:
                    continue
                if current is None:
                    session.add(EventCoverage(event_id=event_id, **values))
                else:
                    for column, value in values.items():
                        setattr(current, column, value)
                    current.computed_at = datetime.now(timezone.utc)
                await session.commit()
        return result

    async def refresh_recent(self, days: int = 45, *, dry_run: bool = False) -> dict[str, Any]:
        """Backfill: every news item that started in the last ``days`` days, then the patterns."""

        started, started_at = time.monotonic(), datetime.now(timezone.utc)
        since = started_at - timedelta(days=days)
        async with self._session() as session:
            ids = [
                int(i)
                for i in (
                    await session.execute(
                        select(Event.id).where(Event.first_seen_at >= since).order_by(Event.id)
                    )
                ).scalars()
            ]
        result = await self.refresh_events(ids, dry_run=dry_run)
        patterns = 0 if dry_run else await self.refresh_patterns()
        self.last_run = {
            "started_at": started_at.isoformat(),
            "duration_seconds": round(time.monotonic() - started, 1),
            "days": days,
            "dry_run": dry_run,
            "outlet_patterns": patterns,
            **result,
        }
        return self.last_run

    # --- The pattern per outlet over time ----------------------------------------------------------

    async def refresh_patterns(self, days: int = PATTERN_DAYS) -> int:
        """Per outlet what the news items of the last ``days`` days add up to (rows written)."""

        since = datetime.now(timezone.utc) - timedelta(days=days)
        async with self._session() as session:
            rows = (
                await session.execute(
                    select(
                        EventCoverage.event_id,
                        EventCoverage.voices,
                        EventCoverage.articles,
                        EventCoverage.silent,
                    )
                    .join(Event, Event.id == EventCoverage.event_id)
                    .where(Event.first_seen_at >= since)
                )
            ).all()
            outlet_of = {
                int(article_id): str(source)
                for article_id, source in (
                    await session.execute(
                        select(Article.id, Article.source_name)
                        .join(EventArticle, EventArticle.article_id == Article.id)
                        .join(Event, Event.id == EventArticle.event_id)
                        .where(Event.first_seen_at >= since)
                    )
                ).all()
                if source
            }
            tones = (
                await session.execute(
                    select(LLMInsight.event_id, LLMInsight.media_analysis, LLMInsight.generated_at)
                    .join(Event, Event.id == LLMInsight.event_id)
                    .where(Event.first_seen_at >= since)
                    .order_by(LLMInsight.event_id, LLMInsight.generated_at.desc())
                )
            ).all()
        patterns = build_patterns(
            [(int(e), v or [], a or {}, s) for e, v, a, s in rows],
            outlet_of,
            _latest_tones(tones),
            days,
        )
        async with self._session() as session:
            stored = {
                row.outlet: row for row in (await session.execute(select(OutletPattern))).scalars()
            }
            written = 0
            for outlet, data in patterns.items():
                current = stored.pop(outlet, None)
                if current is None:
                    session.add(OutletPattern(outlet=outlet, days=days, data=data))
                    written += 1
                elif current.data != data or current.days != days:
                    current.data, current.days = data, days
                    current.computed_at = datetime.now(timezone.utc)
                    written += 1
            for outlet in stored:
                await session.execute(delete(OutletPattern).where(OutletPattern.outlet == outlet))
                written += 1
            await session.commit()
        return written


def _latest_tones(rows: Sequence[Any]) -> dict[int, list[tuple[str, str]]]:
    """Event -> (outlet name, tone) of its newest analysis."""

    latest: dict[int, list[tuple[str, str]]] = {}
    for event_id, media_analysis, _generated in rows:
        if int(event_id) in latest:
            continue
        pairs: list[tuple[str, str]] = []
        for item in media_analysis if isinstance(media_analysis, list) else []:
            if isinstance(item, dict) and item.get("source") and item.get("tone"):
                pairs.append((str(item["source"]).strip(), str(item["tone"]).strip().lower()))
        latest[int(event_id)] = pairs
    return latest


_TONES = {"feitelijk", "kritisch", "sensationeel", "alarmerend", "geruststellend", "activistisch"}


def build_patterns(
    coverage: Sequence[tuple[int, list[dict[str, Any]], dict[str, Any], dict[str, Any] | None]],
    outlet_of: dict[int, str],
    tones: dict[int, list[tuple[str, str]]],
    days: int,
) -> dict[str, dict[str, Any]]:
    """Pure: per outlet the counts over its news items.

    ``items``: news items with an article of the outlet. ``speakers``: who it lets speak most
    (in how many items). ``verbs``: how often it brings a statement with a verb that colours
    ("beweert", "erkent", "hekelt") against a plain one. ``kinds``: articles per kind.
    ``words``: the median length of an article. ``silent`` / ``could``: news items at least three
    main sources brought, without this one / in all. ``tones``: the tone of the analysis per item.
    """

    items: dict[str, set[int]] = defaultdict(set)
    speakers: dict[str, Counter[str]] = defaultdict(Counter)
    kinds: dict[str, Counter[str]] = defaultdict(Counter)
    lengths: dict[str, list[int]] = defaultdict(list)
    coloured: dict[str, Counter[str]] = defaultdict(Counter)
    plain: Counter[str] = Counter()
    silent: Counter[str] = Counter()
    could: Counter[str] = Counter()
    tone_counts: dict[str, Counter[str]] = defaultdict(Counter)
    names: dict[str, str] = {}
    for event_id, voices, articles, quiet in coverage:
        for article_id, form in articles.items():
            outlet = outlet_of.get(int(article_id))
            if not outlet or not isinstance(form, dict):
                continue
            items[outlet].add(event_id)
            kinds[outlet][str(form.get("kind") or "nieuws")] += 1
            if int(form.get("words") or 0) >= 50:
                lengths[outlet].append(int(form["words"]))
        for voice in voices:
            names.setdefault(voice["key"], voice["name"])
            for cell in voice.get("outlets", []):
                if not cell.get("speaks"):
                    continue
                speakers[cell["outlet"]][voice["key"]] += 1
                colour = VERB_COLOUR.get(str(cell.get("verb")))
                if colour:
                    coloured[cell["outlet"]][colour] += 1
                else:
                    plain[cell["outlet"]] += 1
        if quiet:
            for outlet in quiet.get("have", []):
                could[outlet] += 1
            for outlet in quiet.get("silent", []):
                could[outlet] += 1
                silent[outlet] += 1
            for entry in quiet.get("elsewhere", []):
                could[entry["outlet"]] += 1
        for source, tone in tones.get(event_id, []):
            if tone in _TONES:
                tone_counts[source][tone] += 1
    result: dict[str, dict[str, Any]] = {}
    for outlet, events in items.items():
        if len(events) < 5:
            continue
        result[outlet] = {
            "items": len(events),
            "speakers": [
                {"key": key, "name": names.get(key, key), "items": count}
                for key, count in speakers[outlet].most_common(8)
                if count >= 2
            ],
            "verbs": {"plain": plain[outlet], **dict(coloured[outlet])},
            "kinds": dict(kinds[outlet]),
            "words": int(median(lengths[outlet])) if lengths[outlet] else None,
            "silent": silent[outlet],
            "could": could[outlet],
            "tones": dict(tone_counts[outlet]),
        }
    return result


_service: EventCoverageService | None = None


def get_event_coverage_service() -> EventCoverageService:
    global _service
    if _service is None:
        _service = EventCoverageService()
    return _service
