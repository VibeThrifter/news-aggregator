"""The story above the news items and the second look (Story 14.54), with a stub LLM.

Uses the in-memory world of test_event_assignment.py: a SQLite database, a 3-dimensional vector
index and an event service around a stub LLM.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update

from backend.app.db.models import Article, Event, EventArticle, EventDocument, EventSecondLook
from backend.app.llm.client import LLMRateLimitError, LLMResponse
from backend.tests.integration.test_event_assignment import (
    PROTEST,
    PROTEST_OTHER_WORDS,
    StubLLM,
    _serialize_embedding,
    _split_story,
    _World,
)

SAME = "REASON: Hetzelfde protest.\nVERDICT: EVENT_1"
NEW = "REASON: Een ander protest.\nVERDICT: NEW_EVENT\nFOLLOWS: NONE"
FOLLOWS = "REASON: Een nieuwe actie in hetzelfde verhaal.\nVERDICT: NEW_EVENT\nFOLLOWS: EVENT_1"


class TitleLLM(StubLLM):
    """Answers per new article: the first title (of ``answers``) that the prompt's article has."""

    def __init__(self, answers: dict[str, str], default: str = NEW) -> None:
        super().__init__(answer=default)
        self.answers = answers

    async def generate_text(self, prompt, *, temperature=None, max_tokens=None, correlation_id=None):
        self.calls += 1
        self.prompts.append(prompt)
        article = prompt.split("NEW ARTICLE:", 1)[-1].split("CANDIDATE EVENTS:", 1)[0]
        for title, answer in self.answers.items():
            if f"Text: {title}" in article:
                return LLMResponse(provider="stub", model="stub", content=answer)
        return LLMResponse(provider="stub", model="stub", content=self.answer or "")


async def _article(world: _World, *, guid: str, title: str, source: str, ago: timedelta, **extra) -> int:
    """An article the world's helper cannot make: foreign, a talk show piece, without vectors."""

    async with world.session_factory() as session:
        article = Article(
            guid=guid,
            url=f"https://example.com/{guid}",
            title=title,
            content=f"{title}. Volledige tekst.",
            source_name=source,
            published_at=world.now - ago,
            fetched_at=world.now - ago,
            **extra,
        )
        session.add(article)
        await session.commit()
        return article.id


async def _link(world: _World, event_id: int, *article_ids: int) -> None:
    async with world.session_factory() as session:
        for article_id in article_ids:
            session.add(EventArticle(event_id=event_id, article_id=article_id, similarity_score=1.0, linked_at=world.now))
        event = await session.get(Event, event_id)
        event.article_count += len(article_ids)
        await session.commit()


async def _set(world: _World, event_id: int, **values) -> None:
    async with world.session_factory() as session:
        await session.execute(update(Event).where(Event.id == event_id).values(**values))
        await session.commit()


async def _looks(world: _World) -> dict[int, EventSecondLook]:
    async with world.session_factory() as session:
        return {row.event_id: row for row in (await session.execute(select(EventSecondLook))).scalars()}


async def _events(world: _World) -> dict[int, Event]:
    return {event.id: event for event in await world.events()}


# --- The story link when an item starts --------------------------------------------------------


@pytest.mark.asyncio
async def test_a_new_item_that_follows_gets_the_story_and_notes_what_the_llm_saw(tmp_path: Path) -> None:
    llm = StubLLM(answer=FOLLOWS)
    async with _World(tmp_path, llm) as world:
        first = await world.article(guid="nos-1", title="Protest in Den Haag", source="NOS", fetched_ago=timedelta(hours=5), **PROTEST)
        earlier = await world.event(title="Protest in Den Haag", articles=[first], **PROTEST)
        article_id = await world.article(guid="ad-1", title="Opnieuw protest in Den Haag", source="AD", **PROTEST)
        await world.index()

        result = await world.service.assign_article(article_id)

        assert result is not None and result.created
        events = await _events(world)
        assert events[result.event_id].follows_event_id == earlier
        assert events[result.event_id].story_id == earlier
        assert events[earlier].story_id == earlier
        async with world.session_factory() as session:
            seed = (
                await session.execute(select(EventArticle).where(EventArticle.article_id == article_id))
            ).scalar_one()
        assert seed.scoring_breakdown["decision"] == "seed"
        assert seed.scoring_breakdown["asked"] == [{"event_id": earlier, "articles": 1}]


@pytest.mark.asyncio
async def test_an_item_started_without_the_llms_verdict_notes_nothing(tmp_path: Path) -> None:
    """The LLM failed on news of 30 hours ago: the item started on scores, so the second look
    must ask, whatever was shown then."""
    llm = StubLLM(error=LLMRateLimitError("Claude Code faalde: session limit", provider="claude-code"))
    async with _World(tmp_path, llm) as world:
        await world.event(title="Protest in Den Haag", **PROTEST)
        article_id = await world.article(
            guid="nu-2", title="Politie grijpt in bij protest", source="NU.nl", fetched_ago=timedelta(hours=30), **PROTEST_OTHER_WORDS
        )
        await world.index()

        result = await world.service.assign_article(article_id)

        assert result is not None and result.created
        assert "asked" not in result.breakdown
        assert (await _events(world))[result.event_id].story_id is None


# --- Merges point to where the articles went ---------------------------------------------------


@pytest.mark.asyncio
async def test_an_emptied_item_points_to_its_target_and_its_documents_and_story_go_along(tmp_path: Path) -> None:
    async with _World(tmp_path, StubLLM()) as world:
        nos, nos_event, telegraaf, telegraaf_event = await _split_story(world)
        later = await world.event(title="Nieuw protest", **PROTEST)
        await _set(world, telegraaf_event, story_id=telegraaf_event)
        await _set(world, later, story_id=telegraaf_event, follows_event_id=telegraaf_event)
        async with world.session_factory() as session:
            session.add_all(
                [
                    EventDocument(event_id=telegraaf_event, term="", source="x", title="Een post", url="https://x.com/a/status/1"),
                    EventDocument(event_id=telegraaf_event, term="", source="link", title="Kamerbrief", url="https://www.tweedekamer.nl/1"),
                    EventDocument(event_id=nos_event, term="", source="link", title="Kamerbrief", url="https://www.tweedekamer.nl/1"),
                ]
            )
            await session.commit()

        result = await world.service.move_articles([], nos_event, from_event_id=telegraaf_event)

        assert result["merged"] == [telegraaf_event] and result["documents_moved"] == 1
        assert result["archived_events"] == [telegraaf_event]
        events = await _events(world)
        assert events[telegraaf_event].merged_into_event_id == nos_event
        assert events[nos_event].story_id == telegraaf_event
        assert events[later].follows_event_id == nos_event
        async with world.session_factory() as session:
            documents = (await session.execute(select(EventDocument.event_id, EventDocument.url))).all()
        assert sorted(documents) == sorted(
            [
                (nos_event, "https://x.com/a/status/1"),
                (nos_event, "https://www.tweedekamer.nl/1"),
                # The target had it already: it stays with the archived item
                (telegraaf_event, "https://www.tweedekamer.nl/1"),
            ]
        )


@pytest.mark.asyncio
async def test_an_item_starts_with_its_earliest_dutch_article_after_a_move(tmp_path: Path) -> None:
    """Item 12478 (2026-12-08): its earliest article was a foreign one that belonged elsewhere;
    after it left, the item still started a day early."""
    async with _World(tmp_path, StubLLM()) as world:
        foreign = await _article(
            world, guid="aj-3", title="Bridge attacked", source="Al Jazeera", ago=timedelta(hours=36), is_international=True
        )
        dutch = await world.article(guid="nos-3", title="Protest in Den Haag", source="NOS", fetched_ago=timedelta(hours=4), **PROTEST)
        item = await world.event(title="Protest in Den Haag", articles=[foreign, dutch], **PROTEST)
        await _set(world, item, first_seen_at=world.now - timedelta(hours=36))
        other_dutch = await world.article(guid="ad-3", title="Brug aangevallen", source="AD", fetched_ago=timedelta(hours=2), **PROTEST_OTHER_WORDS)
        other = await world.event(title="Brug aangevallen", articles=[other_dutch], **PROTEST_OTHER_WORDS)
        await world.index()

        await world.service.move_articles([foreign], other)

        events = await _events(world)
        start = lambda event_id: events[event_id].first_seen_at.replace(tzinfo=None)  # noqa: E731
        assert abs(start(item) - (world.now - timedelta(hours=4)).replace(tzinfo=None)) < timedelta(minutes=1)
        # The foreign article does not make the item it joined start earlier either
        assert abs(start(other) - (world.now - timedelta(hours=2)).replace(tzinfo=None)) < timedelta(minutes=1)


@pytest.mark.asyncio
async def test_an_item_takes_its_summary_from_an_article_it_keeps_after_a_move(tmp_path: Path) -> None:
    """Item 12478 (2026-12-09): its first article was about the company's claim of the day before;
    after it left, the item kept its summary (shown with a candidate in the assignment) and the
    foreign search built its queries on it."""
    async with _World(tmp_path, StubLLM()) as world:
        claim = await world.article(guid="rtl-4", title="Bedrijf leverde raketten", source="RTL Nieuws", fetched_ago=timedelta(hours=9), **PROTEST_OTHER_WORDS)
        accusation = await world.article(guid="nos-4", title="Rusland beschuldigt Nederland", source="NOS", fetched_ago=timedelta(hours=4), **PROTEST)
        reply = await world.article(guid="ad-4", title="Minister reageert", source="AD", fetched_ago=timedelta(hours=3), **PROTEST)
        async with world.session_factory() as session:
            for article_id, summary in ((claim, "Het bedrijf bevestigt."), (accusation, "Rusland beschuldigt."), (reply, "De minister.")):
                (await session.get(Article, article_id)).summary = summary
            await session.commit()
        # Started by the claim's article: the item has its headline and its summary
        item = await world.event(title="Bedrijf leverde raketten", articles=[claim, accusation, reply], **PROTEST)
        await _set(world, item, description="Het bedrijf bevestigt.")
        named = await world.event(title="Protest op het Malieveld", articles=[], **PROTEST)
        other_dutch = await world.article(guid="ad-5", title="Hengelo-bedrijf leverde raketten", source="AD", fetched_ago=timedelta(hours=8), **PROTEST_OTHER_WORDS)
        other = await world.event(title="Hengelo-bedrijf leverde raketten", articles=[other_dutch], **PROTEST_OTHER_WORDS)
        await world.index()

        await world.service.move_articles([claim], other)

        events = await _events(world)
        assert events[item].description == "Rusland beschuldigt."
        assert events[item].title == "Rusland beschuldigt Nederland"
        # The item the article joined keeps its own
        assert events[other].title == "Hengelo-bedrijf leverde raketten"
        assert events[named].title == "Protest op het Malieveld"

        # A title an analysis wrote stays (the next analysis writes it again); an article that
        # stays keeps the item's summary
        await _set(world, item, title="Rusland en Nederland botsen over de Krimbrug")
        await world.service.move_articles([reply], other)
        events = await _events(world)
        assert events[item].title == "Rusland en Nederland botsen over de Krimbrug"
        assert events[item].description == "Rusland beschuldigt."


# --- The second look ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_second_look_merges_a_split_item(tmp_path: Path) -> None:
    llm = StubLLM(answer=SAME)
    async with _World(tmp_path, llm) as world:
        nos, nos_event, telegraaf, telegraaf_event = await _split_story(world)

        result = await world.service.second_look()

        # Newest first; the item that got the article is judged in a later round
        assert result["merged"] == 1 and result["left_for_later"] == 1 and result["asked"] == 1
        assert [(move["from_event"], move["to_event"]) for move in result["moves"]] == [(telegraaf_event, nos_event)]
        assert await world.event_of(telegraaf) == nos_event
        events = await _events(world)
        assert events[telegraaf_event].archived_at is not None
        assert events[telegraaf_event].merged_into_event_id == nos_event
        assert telegraaf_event not in world.vector_index.get_indexed_event_ids()
        looks = await _looks(world)
        assert set(looks) == {telegraaf_event}
        assert looks[telegraaf_event].outcome == "merged"
        assert looks[telegraaf_event].details["articles"] == [{"article_id": telegraaf, "to_event": nos_event}]

        # Each item once: the next round judges the item that got the article
        again = await world.service.second_look()
        assert again["looked"] == 1 and set(await _looks(world)) == {telegraaf_event, nos_event}


@pytest.mark.asyncio
async def test_the_second_look_keeps_an_item_on_new_event_and_links_its_story(tmp_path: Path) -> None:
    llm = StubLLM(answer=FOLLOWS)
    async with _World(tmp_path, llm) as world:
        nos, nos_event, telegraaf, telegraaf_event = await _split_story(world)

        result = await world.service.second_look()

        assert result["kept"] == 2 and result["asked"] == 2 and result["moves"] == []
        assert len(await world.events()) == 2  # never starts an item
        events = await _events(world)
        assert events[telegraaf_event].follows_event_id == nos_event
        assert events[telegraaf_event].story_id == nos_event
        # The item it follows starts the story, and keeps it (no relinking on its own verdict)
        assert events[nos_event].story_id == nos_event and events[nos_event].follows_event_id is None
        looks = await _looks(world)
        assert looks[telegraaf_event].outcome == "kept" and looks[telegraaf_event].details["follows"] == nos_event
        assert looks[nos_event].details["follows"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("more_articles", [False, True], ids=["nothing-new", "candidate-grew"])
async def test_the_second_look_asks_again_only_when_there_is_something_new(tmp_path: Path, more_articles: bool) -> None:
    llm = StubLLM(answer=NEW)
    async with _World(tmp_path, llm) as world:
        first = await world.article(guid="nos-5", title="Protest in Den Haag", source="NOS", fetched_ago=timedelta(hours=6), **PROTEST)
        earlier = await world.event(title="Protest in Den Haag", articles=[first], **PROTEST)
        article_id = await world.article(
            guid="ad-5", title="Protest in Den Haag loopt uit", source="AD", fetched_ago=timedelta(hours=3), **PROTEST
        )
        await world.index()
        created = await world.service.assign_article(article_id)
        assert created is not None and created.created and llm.calls == 1
        if more_articles:
            joined = await world.article(guid="tel-5", title="Protest Den Haag", source="De Telegraaf", fetched_ago=timedelta(hours=1), **PROTEST)
            await _link(world, earlier, joined)

        result = await world.service.second_look(limit=1)

        [item] = result["items"]
        assert item["event_id"] == created.event_id
        if more_articles:
            assert item["outcome"] == "kept" and llm.calls == 2 and result["asked"] == 1
        else:
            assert item["outcome"] == "kept_unchanged" and llm.calls == 1 and result["asked"] == 0
            assert (await _looks(world))[created.event_id].details["reason"] == "nothing_new"


@pytest.mark.asyncio
async def test_the_second_look_stops_when_the_llm_cannot_judge(tmp_path: Path) -> None:
    llm = StubLLM(error=LLMRateLimitError("Claude Code faalde: session limit", provider="claude-code"))
    async with _World(tmp_path, llm) as world:
        _, nos_event, telegraaf, telegraaf_event = await _split_story(world)

        result = await world.service.second_look()

        assert result["stopped"] == "llm_unavailable" and result["looked"] == 0 and result["asked"] == 1
        assert await _looks(world) == {}
        assert await world.event_of(telegraaf) == telegraaf_event
        assert all(event.archived_at is None for event in await world.events())


@pytest.mark.asyncio
async def test_the_rest_of_an_item_moves_along_when_all_its_newspaper_articles_leave(tmp_path: Path) -> None:
    """A talk show piece, a foreign article and a magazine never start or keep an item of their
    own: they go where the newspaper article went."""
    async with _World(tmp_path, StubLLM(answer=SAME)) as world:
        nos, nos_event, telegraaf, telegraaf_event = await _split_story(world)
        talkshow = await _article(
            world, guid="pauw-6", title="Pauw over het protest", source="Pauw & De Wit", ago=timedelta(hours=1),
            source_metadata={"media_type": "talkshow", "talkshow": {"programme": "Pauw & De Wit"}},
            embedding=_serialize_embedding([0.8, 0.6, 0.0]),
        )
        foreign = await _article(world, guid="bbc-6", title="Protest in The Hague", source="BBC", ago=timedelta(hours=1), is_international=True)
        column = await _article(
            world, guid="ew-6", title="Column over het protest", source="EW", ago=timedelta(hours=1),
            source_metadata={"supplementary": True}, embedding=_serialize_embedding([0.8, 0.6, 0.0]),
        )
        await _link(world, telegraaf_event, talkshow, foreign, column)

        result = await world.service.second_look(limit=1)

        assert result["merged"] == 1
        assert {await world.event_of(article) for article in (telegraaf, talkshow, foreign, column)} == {nos_event}
        events = await _events(world)
        assert len(events) == 2
        assert events[telegraaf_event].archived_at is not None and events[telegraaf_event].merged_into_event_id == nos_event
        assert events[nos_event].article_count == 5
        [item] = result["items"]
        assert {line["article_id"] for line in item["rest"]} == {talkshow, foreign, column}
        assert all(line["to"]["event_id"] == nos_event for line in item["rest"])


@pytest.mark.asyncio
async def test_an_article_whose_verdict_is_new_stays_in_the_item(tmp_path: Path) -> None:
    llm = TitleLLM({"Politie grijpt in bij protest": SAME})
    async with _World(tmp_path, llm) as world:
        nos, nos_event, telegraaf, telegraaf_event = await _split_story(world)
        alderman = await world.article(
            guid="ad-7", title="Wethouder treedt af", source="AD", embedding=[0.8, 0.6, 0.0],
            # As late as the Telegraaf article, which goes first (the earliest, then the lowest id)
            tfidf={"wethouder": 1.0}, entities=[{"text": "Utrecht", "label": "GPE"}],
        )
        await _link(world, telegraaf_event, alderman)

        result = await world.service.second_look(limit=1)

        assert result["partly"] == 1
        assert await world.event_of(telegraaf) == nos_event
        assert await world.event_of(alderman) == telegraaf_event
        events = await _events(world)
        assert events[telegraaf_event].archived_at is None and events[telegraaf_event].merged_into_event_id is None
        assert len(events) == 2


@pytest.mark.asyncio
async def test_a_dry_run_writes_nothing_and_says_what_would_happen(tmp_path: Path) -> None:
    async with _World(tmp_path, StubLLM(answer=SAME)) as world:
        nos, nos_event, telegraaf, telegraaf_event = await _split_story(world)

        result = await world.service.second_look(dry_run=True)

        assert result["dry_run"] is True and result["merged"] == 1 and result["left_for_later"] == 1
        [item] = result["items"]
        assert item["event_id"] == telegraaf_event and item["outcome"] == "merged"
        [line] = item["articles"]
        assert (line["article_id"], line["source"]) == (telegraaf, "De Telegraaf")
        assert line["to"] == {"event_id": nos_event, "title": "Protest in Den Haag", "headlines": ["Protest in Den Haag"]}
        assert result["moves"][0]["to_event"] == nos_event
        assert await _looks(world) == {}
        assert await world.event_of(telegraaf) == telegraaf_event
        events = await _events(world)
        assert all(event.archived_at is None and event.merged_into_event_id is None for event in events.values())
        assert telegraaf_event in world.vector_index.get_indexed_event_ids()


@pytest.mark.asyncio
async def test_the_second_look_respects_its_budget_of_llm_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    llm = StubLLM(answer=NEW)
    async with _World(tmp_path, llm) as world:
        monkeypatch.setattr(world.service.settings, "event_second_look_max_asks", 2)
        for number in range(3):
            article = await world.article(
                guid=f"nos-8{number}", title=f"Protest in Den Haag {number}", source="NOS", fetched_ago=timedelta(hours=3), **PROTEST
            )
            await world.event(title=f"Protest in Den Haag {number}", articles=[article], **PROTEST)
        await world.index()

        result = await world.service.second_look()

        assert result["stopped"] == "max_asks"
        assert result["asked"] == 2 and llm.calls == 2 and result["kept"] == 2
        assert len(await _looks(world)) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(("other_ago", "asked"), [(24, False), (50, True)], ids=["came-later", "was-there"])
async def test_a_backfill_judges_as_the_job_would_have_then(tmp_path: Path, other_ago: int, asked: bool) -> None:
    """An item first seen 72 hours ago is judged as at 42 hours ago (first seen + 30 hours): an
    item that came after that moment is no candidate."""
    llm = StubLLM(answer=NEW)
    async with _World(tmp_path, llm) as world:
        old = await world.article(guid="nos-9", title="Protest in Den Haag", source="NOS", fetched_ago=timedelta(hours=72), **PROTEST)
        old_event = await world.event(title="Protest in Den Haag", articles=[old], **PROTEST)
        await _set(world, old_event, first_seen_at=world.now - timedelta(hours=72))
        other = await world.article(
            guid="tel-9", title="Politie grijpt in bij protest", source="De Telegraaf", fetched_ago=timedelta(hours=other_ago), **PROTEST_OTHER_WORDS
        )
        other_event = await world.event(title="Politie grijpt in bij protest", articles=[other], **PROTEST_OTHER_WORDS)
        await _set(world, other_event, first_seen_at=world.now - timedelta(hours=other_ago))
        await world.index()

        result = await world.service.second_look(
            since=world.now - timedelta(hours=80), until=world.now - timedelta(hours=60), dry_run=True
        )

        [item] = result["items"]
        assert item["event_id"] == old_event
        assert item["as_of"] == (world.now - timedelta(hours=42)).isoformat()
        assert (llm.calls == 1) is asked
        assert item["outcome"] == ("kept" if asked else "kept_unchanged")
