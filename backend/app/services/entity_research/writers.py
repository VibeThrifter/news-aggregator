"""Wie schreef het? (Story 14.60): the writers of the news as candidates of "Wie is dit?".

Owner 2026-12-15: the writers of the articles go to the propaganda model through the agent that
researches the other names of the news, with the outlet in the target ("bij zoeken kan je de krant
erbij vermelden", "dit is geen wikipedia zoeking maar een propaganda model zoeking").

A writer comes from the byline (``source_metadata.authors``, ``ingestion/bylines.py``), never from
the text, so his role is a fact: a journalist of the outlet, "<functie> (<outlet>)" or "schrijft
voor <outlet>". Whoever wrote only opinion pieces ("opinie": a guest piece) is "schrijver van een
opiniestuk in <outlet>" with an unknown role: a guest writer is no journalist of the outlet. A
column or a review is a place at the outlet (the scout's brief says so for columnists).

Writers are never put in ``event_entities``: a shared writer would tie news items together
(related events, "Dichtbij dit nieuws", the topics) and the network of a news item shows every
entity as a party of the news.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from backend.app.ingestion.bylines import stored_authors
from backend.app.nlp.entity_keys import slugify
from backend.app.services.entity_research.roles import JOURNALIST, ONBEKEND, RoleAssessment
from backend.app.services.event_coverage import opinion_kind

# A writer the scout researched is asked again only when he wrote again since and at least this
# long went by (newsrooms change; the redactieleiding targets use a quarter too)
WRITER_RECHECK = timedelta(days=90)
# Lines per writer that go along with the target: one per article, the newest first
MAX_WRITER_LINES = 5
# Lines from the text of his own outlet that go along with them (``own_name_line``)
MAX_NAMED_LINES = 2
OPINION_GUEST = "opinie"  # a guest piece; a column and a review are a place at the outlet
# The outlet's own opinion (AD's "commentaar" by its editor-in-chief): ``opinion_kind`` calls it
# "opinie" like a guest piece, the address or the section tells them apart
COMMENTARY = "commentaar"
_COMMENTARY = re.compile(r"/commentaar/|^commentaar\b", re.IGNORECASE)
KIND_FUNCTION = {"column": "columnist", "recensie": "recensent", COMMENTARY: "commentator"}
# Articles that are no piece of a writer: a talk show's statements, a press release
NO_BYLINE_MEDIA = frozenset({"talkshow", "persbericht"})
AMSTERDAM = ZoneInfo("Europe/Amsterdam")


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


@dataclass(slots=True)
class WrittenArticle:
    """One article a writer wrote, with his name line on it."""

    article_id: int
    outlet: str  # his outlet: another paper's for a piece this one carries ("/ VK")
    title: str
    url: str | None
    published_at: datetime | None
    fetched_at: datetime | None
    role: str | None
    author_page: str | None
    opinion: str | None
    event_id: int
    event_slug: str | None
    event_title: str | None
    event_type: str | None
    event_last_updated_at: datetime | None

    @property
    def day(self) -> str | None:
        moment = _utc(self.published_at or self.fetched_at)
        return moment.astimezone(AMSTERDAM).date().isoformat() if moment else None


@dataclass(slots=True)
class Writer:
    """Everything one person wrote in the window, newest first."""

    key: str
    name: str
    articles: list[WrittenArticle] = field(default_factory=list)

    @property
    def newest_fetched(self) -> datetime | None:
        moments = [_utc(article.fetched_at) for article in self.articles if article.fetched_at]
        return max(moments) if moments else None

    @property
    def newest_published(self) -> datetime | None:
        moments = [
            moment
            for article in self.articles
            if (moment := _utc(article.published_at or article.fetched_at)) is not None
        ]
        return max(moments) if moments else None

    @property
    def guest_only(self) -> bool:
        """Every piece is a guest opinion piece: no journalist of the outlet."""

        return bool(self.articles) and all(a.opinion == OPINION_GUEST for a in self.articles)

    @property
    def outlets(self) -> list[str]:
        """His outlets, the one he wrote most for first (guest pieces count only without news)."""

        pieces = [a for a in self.articles if a.opinion != OPINION_GUEST] or self.articles
        counts = Counter(article.outlet for article in pieces)
        order = sorted(counts, key=lambda outlet: (-counts[outlet], outlet))
        rest = sorted({a.outlet for a in self.articles} - set(order))
        return [*order, *rest]

    @property
    def medium(self) -> str:
        return self.outlets[0] if self.outlets else ""

    @property
    def function(self) -> str | None:
        """The function the outlet gives him (the newest name line that has one); a column or a
        review without one says columnist or recensent."""

        at_medium = [a for a in self.articles if a.outlet == self.medium]
        for article in at_medium:
            if article.role:
                return article.role
        for article in at_medium:
            if article.opinion in KIND_FUNCTION:
                return KIND_FUNCTION[article.opinion]
        return None

    @property
    def author_page(self) -> str | None:
        return next((a.author_page for a in self.articles if a.author_page), None)

    @property
    def label(self) -> str:
        if self.guest_only:
            return f"schrijver van een opiniestuk in {self.medium}"
        if self.function:
            return f"{self.function} ({self.medium})"
        return f"schrijft voor {self.medium}"

    @property
    def category(self) -> str:
        return ONBEKEND if self.guest_only else JOURNALIST

    def line(self, article: WrittenArticle) -> str:
        """ "<naam>, <functie>: schrijver van '<kop>' (<outlet>, <datum>)"."""

        who = f"{self.name}, {article.role}" if article.role else self.name
        where = ", ".join(part for part in (article.outlet, article.day) if part)
        kind = (
            "schrijver van het opiniestuk" if article.opinion == OPINION_GUEST else "schrijver van"
        )
        return f"{who}: {kind} '{article.title}' ({where})"

    def also_writes(self) -> str:
        """The line for a name the news mentions that is also a writer's (a journalist in the
        news, or a namesake: the agent tells them apart)."""

        article = self.articles[0]
        where = ", ".join(
            part for part in (article.title and f"'{article.title}'", article.day) if part
        )
        return f"Iemand met deze naam schrijft ook voor {self.medium} ({where})"

    def context(self) -> dict[str, Any]:
        """``context.schrijver`` of the research target."""

        return {
            "medium": self.medium,
            "functie": self.function,
            "auteurspagina": self.author_page,
            "artikelen": len(self.articles),
            "opinie": self.guest_only,
        }

    def assessment(self, named: RoleAssessment | None = None) -> RoleAssessment:
        """His role as the bylines give it: no guess from the text. ``named`` is what his own
        outlet's text says of him (``own_name_line``): its lines go first, and its function counts
        when the name line gives none ("AD-verslaggever" for "schrijft voor AD")."""

        lines = [self.line(article) for article in self.articles[:MAX_WRITER_LINES]]
        label = self.label
        outlets = self.outlets
        if named is not None:
            lines = [*named.evidence[:MAX_NAMED_LINES], *lines]
            if named.label and not self.function and not self.guest_only:
                label = named.label
            outlets = [*outlets, *(o for o in named.organisations if o not in outlets)]
        return RoleAssessment(
            category=self.category,
            label=label,
            evidence=lines,
            is_foreign=False,
            confidence=1.0,
            organisations=outlets,
        )

    def article_refs(self) -> list[dict[str, Any]]:
        """``context.artikelen``: the articles he wrote, at most five, newest first."""

        return [
            {
                "url": article.url,
                "bron": article.outlet,
                "datum": (
                    _utc(article.published_at).isoformat()
                    if article.published_at is not None
                    else None
                ),
                "titel": article.title,
            }
            for article in self.articles[:MAX_WRITER_LINES]
            if article.url
        ]


def _opinion(row: Mapping[str, Any]) -> str | None:
    meta = {key: row.get(key) for key in ("page_section", "categories") if row.get(key)}
    kind = (
        str(row["opinion"])
        if row.get("opinion")
        else opinion_kind(row.get("url"), row.get("title"), meta)
    )
    if kind == OPINION_GUEST and any(
        _COMMENTARY.search(str(value or ""))
        for value in (row.get("url"), row.get("page_section"), row.get("title"))
    ):
        return COMMENTARY
    return kind


def writers_of(rows: Iterable[Mapping[str, Any]]) -> dict[str, Writer]:
    """Group the articles (``EntityResearchRepository.writer_articles``, newest first) per writer
    key (``person:<slug>``)."""

    writers: dict[str, Writer] = {}
    seen: set[tuple[str, int]] = set()
    for row in rows:
        if row.get("media_type") in NO_BYLINE_MEDIA:
            continue
        source = str(row.get("source_name") or "")
        meta = {"authors": row.get("authors"), "author": row.get("author")}
        if not isinstance(meta["authors"], list):
            meta.pop("authors")
        opinion = None
        for writer in stored_authors(meta, source):
            slug = slugify(writer["name"])
            if not slug:
                continue
            key = f"person:{slug}"
            if (key, int(row["id"])) in seen:
                continue
            seen.add((key, int(row["id"])))
            if opinion is None:
                opinion = _opinion(row) or ""
            entry = writers.setdefault(key, Writer(key=key, name=writer["name"]))
            entry.articles.append(
                WrittenArticle(
                    article_id=int(row["id"]),
                    outlet=writer.get("outlet") or source,
                    title=str(row.get("title") or ""),
                    url=row.get("url"),
                    published_at=row.get("published_at"),
                    fetched_at=row.get("fetched_at"),
                    role=writer.get("role"),
                    author_page=writer.get("url"),
                    opinion=opinion or None,
                    event_id=int(row["event_id"]),
                    event_slug=row.get("event_slug"),
                    event_title=row.get("event_title"),
                    event_type=row.get("event_type"),
                    event_last_updated_at=row.get("event_last_updated_at"),
                )
            )
    for writer in writers.values():
        writer.articles.sort(
            key=lambda a: (
                _utc(a.published_at or a.fetched_at) or datetime.min.replace(tzinfo=timezone.utc)
            ),
            reverse=True,
        )
    return writers


def changed(writer: Writer, triaged_at: datetime | None) -> bool:
    """New since its last assessment: no assessment yet, or an article fetched after it."""

    if triaged_at is None:
        return True
    newest = writer.newest_fetched
    return newest is not None and newest > _utc(triaged_at)


def ask_again(
    *,
    researched_at: datetime | None,
    newest_article: datetime | None,
    now: datetime,
) -> bool:
    """A writer the scout researched is asked again only when he wrote again since the research
    and at least ``WRITER_RECHECK`` went by (instead of the cooldown of other names: the agent
    often finds only his place at the outlet, fewer ties than the minimum)."""

    researched = _utc(researched_at)
    newest = _utc(newest_article)
    if researched is None or newest is None:
        return False
    return newest > researched and now - researched >= WRITER_RECHECK


def own_name_line(writer: Writer, *, outlets: Iterable[str], category: str, has_role: bool) -> bool:
    """The name the news gives is the writer himself: only outlets he writes for name him, as
    their journalist ("AD-verslaggever Sebastiaan Quekel") or without a role. The text keeps the
    line a paper puts under a piece ("Jeroen Visser is verslaggever van de Volkskrant"), the
    signature under a live blog update and "onze verslaggever …", and the entities read them as a
    name in the news; without a role such a writer waited instead of going to the agent. Measured
    2026-12-15 on 45 days: 132 writers are named only by their own outlet, 94 of them outside a
    piece with their stored name line (a colleague's piece, a live blog, a podcast line), and
    every one read was the writer himself. A namesake in the news stands in another outlet or has
    another role: his role stays."""

    named_by = set(outlets)
    if not named_by or not named_by <= set(writer.outlets):
        return False
    return category == JOURNALIST or (category == ONBEKEND and not has_role)


def is_writer_row(prominence: Mapping[str, Any] | None) -> bool:
    """The target is a writer's (it carries ``context.schrijver``)."""

    context = (prominence or {}).get("context") or {}
    return isinstance(context, Mapping) and bool(context.get("schrijver"))


def name_token(name: str) -> str:
    """The longest plain-letter part of a name, to find its articles with a LIKE ("Daniël de
    Liever" -> "Liever"): the stored JSON writes "ë" as an escape ("\\u00eb")."""

    runs = re.findall(r"[A-Za-z]{3,}", name)
    return max(runs, key=len) if runs else name


def newest(writers: Sequence[Writer]) -> list[Writer]:
    floor = datetime.min.replace(tzinfo=timezone.utc)
    return sorted(writers, key=lambda w: (w.newest_fetched or floor, w.key), reverse=True)


__all__ = [
    "MAX_WRITER_LINES",
    "WRITER_RECHECK",
    "WrittenArticle",
    "Writer",
    "ask_again",
    "changed",
    "is_writer_row",
    "name_token",
    "newest",
    "own_name_line",
    "writers_of",
]
