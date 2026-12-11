"""The story above the news items (Story 14.54).

A news item is one occurrence; a new occurrence in the same story (the next attack, the reply, a
decision) is a new item that follows the one before. Three columns on ``events`` (migration 033)
hold the story:

- ``story_id``: the story's key, the id of its first item. A plain grouping key, no foreign key:
  the publish sweep removes old items from Supabase and the key must outlive that.
- ``follows_event_id``: the item this one follows (where the link came from: the FOLLOWS line of
  the event assignment verdict, ``event_service._decide``).
- ``merged_into_event_id``: set when an item lost all its articles to another item; its page
  redirects there.

The decisions are pure functions on snapshots (ids in, updates out), so the tests need no
database; ``link_follows`` and ``mark_merged`` apply them to the ORM objects of a session and leave
the commit to the caller (the same transaction as the assignment or the move).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.db.models import Article, Event, EventArticle
from backend.app.services.release_flags import not_release_clause
from backend.app.services.talkshow_flags import not_talkshow_clause

# An item merged into an item that was merged in turn: follow at most this many steps to the item
# that holds the articles now (a longer chain is a loop or a mistake: then no link)
MAX_MERGE_HOPS = 3

STORY_COLUMNS = ("story_id", "follows_event_id", "merged_into_event_id")

# The other items of a story a prompt shows (the foreign search: what a query must not find and what
# a found headline must not be about)
STORY_NEWS_LIMIT = 6

# Per item id the story columns to set
Updates = dict[int, dict[str, int | None]]


@dataclass(frozen=True)
class StoryItem:
    """What the story decisions read of an item."""

    id: int
    story_id: int | None = None
    follows_event_id: int | None = None
    merged_into_event_id: int | None = None
    archived: bool = False


def live_item(chain: Sequence[StoryItem]) -> StoryItem | None:
    """The item the merges of ``chain[0]`` end in, or None.

    ``chain`` starts with an item; each next one is the item the one before was merged into. None
    when the chain is broken (a missing item) or still merged after ``MAX_MERGE_HOPS`` steps.
    """

    for hops, item in enumerate(chain):
        if hops > 0 and chain[hops - 1].merged_into_event_id != item.id:
            return None
        if item.merged_into_event_id is None:
            return item
        if hops >= MAX_MERGE_HOPS:
            return None
    return None


def plan_follow(
    event: StoryItem, chain: Sequence[StoryItem], *, active_only: bool = False
) -> Updates:
    """The updates that let ``event`` follow ``chain[0]`` (through its merges, see ``live_item``).

    The followed item becomes the story's first item when it had no story. A wrong verdict thus
    only misplaces ``event`` (and what later follows it). Nothing when ``event`` already has a
    story (no relinking), when the link would point to ``event`` itself, or, with ``active_only``,
    when the followed item is archived.
    """

    if event.story_id is not None:
        return {}
    live = live_item(chain)
    if live is None or live.id == event.id:
        return {}
    if active_only and live.archived:
        return {}
    root = live.story_id or live.id
    updates: Updates = {event.id: {"follows_event_id": live.id, "story_id": root}}
    if live.story_id is None:
        updates[live.id] = {"story_id": root}
    return updates


def plan_merge(source: StoryItem, target: StoryItem, related: Iterable[StoryItem]) -> Updates:
    """The updates when ``source`` lost all its articles to ``target``.

    ``related``: the items that follow ``source`` and the items of ``source``'s story (more do no
    harm). ``source`` points to ``target``; what followed ``source`` follows ``target`` (when
    ``target`` itself followed ``source``, it takes over what ``source`` followed). When only
    ``source`` had a story, ``target`` joins it (and takes over what ``source`` followed when it
    follows nothing itself); when both had another story, ``source``'s story joins ``target``'s.
    """

    if source.id == target.id:
        return {}
    updates: Updates = {}

    def put(item_id: int, **values: int | None) -> None:
        updates.setdefault(item_id, {}).update(values)

    put(source.id, merged_into_event_id=target.id)
    items = {item.id: item for item in related if item.id != source.id}
    items[target.id] = target

    for item in items.values():
        if item.follows_event_id != source.id:
            continue
        if item.id == target.id:
            inherited = source.follows_event_id
            put(target.id, follows_event_id=None if inherited == target.id else inherited)
        else:
            put(item.id, follows_event_id=target.id)

    if source.story_id is not None:
        if target.story_id is None:
            put(target.id, story_id=source.story_id)
            inherited = source.follows_event_id
            if (
                target.follows_event_id is None
                and "follows_event_id" not in updates.get(target.id, {})
                and inherited not in (None, target.id)
            ):
                put(target.id, follows_event_id=inherited)
        elif target.story_id != source.story_id:
            for item in [source, *items.values()]:
                if item.story_id == source.story_id:
                    put(item.id, story_id=target.story_id)
    return updates


def snapshot(event: Event) -> StoryItem:
    return StoryItem(
        id=event.id,
        story_id=event.story_id,
        follows_event_id=event.follows_event_id,
        merged_into_event_id=event.merged_into_event_id,
        archived=event.archived_at is not None,
    )


def apply_updates(events: Mapping[int, Event], updates: Updates) -> None:
    """Set the planned story columns on the session's objects."""

    for event_id, values in updates.items():
        event = events.get(event_id)
        if event is None:
            continue
        for column, value in values.items():
            if column in STORY_COLUMNS:
                setattr(event, column, value)


async def link_follows(
    session: AsyncSession, event: Event, earlier: Event, *, active_only: bool = False
) -> int | None:
    """Let ``event`` follow ``earlier`` (or the item ``earlier`` was merged into) in its story.

    Returns the story id when it linked, None when not (see ``plan_follow``). Does not commit.
    """

    chain = [earlier]
    while chain[-1].merged_into_event_id is not None and len(chain) <= MAX_MERGE_HOPS:
        following = await session.get(Event, chain[-1].merged_into_event_id)
        if following is None:
            break
        chain.append(following)
    updates = plan_follow(
        snapshot(event), [snapshot(item) for item in chain], active_only=active_only
    )
    if not updates:
        return None
    apply_updates({item.id: item for item in [event, *chain]}, updates)
    return event.story_id


async def mark_merged(session: AsyncSession, source: Event, target: Event) -> None:
    """``source`` lost all its articles to ``target``: point it there and carry its story over
    (see ``plan_merge``). Does not commit."""

    if source.id == target.id:
        return
    condition = Event.follows_event_id == source.id
    if (
        source.story_id is not None
        and target.story_id is not None
        and source.story_id != target.story_id
    ):
        condition = or_(condition, Event.story_id == source.story_id)
    related = list((await session.execute(select(Event).where(condition))).scalars().all())
    events = {item.id: item for item in related}
    events.update({source.id: source, target.id: target})
    updates = plan_merge(
        snapshot(source), snapshot(target), [snapshot(item) for item in events.values()]
    )
    apply_updates(events, updates)


@dataclass(frozen=True)
class StoryNews:
    """Another news item of a story, as a prompt shows it. ``headlines``: its first Dutch
    headlines, when asked for (the item's title is one line; what its articles report says more,
    "deels ingestort" under "voor tweede dag op rij aangevallen")."""

    event_id: int
    title: str
    first_seen_at: datetime | None
    headlines: tuple[str, ...] = ()


def _moment(value: datetime | None) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def nearest_story_news(
    items: Iterable[StoryNews], moment: datetime | None, limit: int = STORY_NEWS_LIMIT
) -> list[StoryNews]:
    """At most ``limit`` items, the ones nearest to ``moment`` in time, oldest first."""

    reference = _moment(moment)

    def distance(item: StoryNews) -> tuple[float, int]:
        return abs((_moment(item.first_seen_at) - reference).total_seconds()), item.event_id

    nearest = sorted(items, key=distance)[: max(limit, 0)]
    return sorted(nearest, key=lambda item: (_moment(item.first_seen_at), item.event_id))


async def other_story_news(
    session: AsyncSession, event: Event, *, limit: int = STORY_NEWS_LIMIT, headlines: int = 0
) -> list[StoryNews]:
    """The other news items of ``event``'s story: each its own occurrence (the attack before, the
    claim after), so other news for a search or a check of this item. Items emptied by a merge
    are left out (their news stands in the item they point to); an archived item still counts.
    Oldest first; of a long story the ``limit`` nearest in time. Empty without a story.
    ``headlines``: also give each item this many of its Dutch headlines, oldest first."""

    if event.story_id is None:
        return []
    rows = (
        await session.execute(
            select(Event.id, Event.title, Event.first_seen_at).where(
                Event.story_id == event.story_id,
                Event.id != event.id,
                Event.merged_into_event_id.is_(None),
            )
        )
    ).all()
    items = [
        StoryNews(event_id=row.id, title=row.title.strip(), first_seen_at=row.first_seen_at)
        for row in rows
        if row.title and row.title.strip()
    ]
    nearest = nearest_story_news(items, event.first_seen_at, limit)
    if headlines <= 0 or not nearest:
        return nearest
    theirs = await _dutch_headlines(session, [item.event_id for item in nearest], headlines)
    return [replace(item, headlines=tuple(theirs.get(item.event_id, ()))) for item in nearest]


async def _dutch_headlines(
    session: AsyncSession, event_ids: Sequence[int], limit: int
) -> dict[int, list[str]]:
    """Per item its first ``limit`` Dutch headlines, oldest first, each once (no foreign article,
    no talk show piece)."""

    rows = (
        await session.execute(
            select(EventArticle.event_id, Article.title)
            .join(Article, Article.id == EventArticle.article_id)
            .where(
                EventArticle.event_id.in_(list(event_ids)),
                Article.is_international.is_(False),
                not_talkshow_clause(),
                not_release_clause(),
            )
            .order_by(Article.published_at.asc().nulls_last(), Article.id.asc())
        )
    ).all()
    found: dict[int, list[str]] = {}
    for row in rows:
        title = " ".join((row.title or "").split())
        kept = found.setdefault(row.event_id, [])
        if title and title not in kept and len(kept) < limit:
            kept.append(title)
    return found


__all__ = [
    "MAX_MERGE_HOPS",
    "STORY_NEWS_LIMIT",
    "StoryItem",
    "StoryNews",
    "nearest_story_news",
    "other_story_news",
    "link_follows",
    "live_item",
    "mark_merged",
    "plan_follow",
    "plan_merge",
]
