# ruff: noqa: S101
"""Foreign outlets through their own feed (Story 9.8): config, feed, candidates, verdict, link."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from backend.app.db.models import Article, Event, EventArticle
from backend.app.feeds.base import FeedItem
from backend.app.feeds.foreign import (
    FEEDS_FILE,
    ForeignFeed,
    ForeignRssReader,
    canonical_url,
    load_foreign_feeds,
)
from backend.app.services.foreign_feeds import (
    ForeignFeedService,
    build_prompt,
    parse_verdict,
)
from backend.app.services.vector_index import VectorCandidate
from backend.tests.unit._exploration_fixtures import make_session_factory, make_settings

NOW = datetime.now(timezone.utc)
FEED = ForeignFeed(
    id="aljazeera",
    name="Al Jazeera",
    feed_url="https://www.aljazeera.com/xml/rss/all.xml",
    country="QA",
    skip_urls=("/video/",),
)

RSS = f"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Al Jazeera</title>
<item><title>Ecuadorian fishermen sue Trump administration over drone strike</title>
<link>https://www.aljazeera.com/news/2026/11/18/ecuador-fishermen?traffic_source=rss</link>
<description>Crew say their boat was attacked by drones &amp; set on fire.</description>
<pubDate>{NOW:%a, %d %b %Y %H:%M:%S} +0000</pubDate></item>
<item><title>Bahrain says Iranian attack hits industrial facility</title>
<link>https://www.aljazeera.com/video/newsfeed/2026/11/21/bahrain?traffic_source=rss</link>
<description>Bahrain says Iranian attack hits industrial facility</description>
<pubDate>{NOW:%a, %d %b %Y %H:%M:%S} +0000</pubDate></item>
<item><title>No date here</title><link>https://www.aljazeera.com/news/no-date</link></item>
</channel></rss>"""


def item(
    title: str = "Ecuadorian fishermen sue Trump administration over drone strike",
    *,
    url: str | None = None,
    hours: float = 1,
) -> FeedItem:
    return FeedItem(
        guid=url or f"https://www.aljazeera.com/news/{abs(hash(title))}",
        url=url or f"https://www.aljazeera.com/news/{abs(hash(title))}",
        title=title,
        summary="Crew say their boat was attacked by drones launched from US vessels.",
        published_at=NOW - timedelta(hours=hours),
        source_metadata={},
    )


# --- config and feed ---------------------------------------------------------------------------


def test_the_shipped_list_holds_al_jazeera() -> None:
    feeds = {feed.id: feed for feed in load_foreign_feeds(FEEDS_FILE)}
    assert feeds["aljazeera"].name == "Al Jazeera"
    assert feeds["aljazeera"].country == "QA"
    assert feeds["aljazeera"].skips("https://www.aljazeera.com/video/newsfeed/2026/11/21/x")


def test_one_block_adds_an_outlet(tmp_path: Path) -> None:
    path = tmp_path / "feeds.yaml"
    path.write_text(
        "feeds:\n"
        "  bbc:\n    name: BBC News\n"
        "    feed_url: https://feeds.bbci.co.uk/news/world/rss.xml\n    country: gb\n"
        "  dw:\n    name: DW\n"
        "    feed_url: https://rss.dw.com/rdf/rss-en-all\n    country: DE\n    enabled: false\n"
    )
    feeds = load_foreign_feeds(path)
    assert [(f.id, f.name, f.country, f.enabled) for f in feeds] == [
        ("bbc", "BBC News", "GB", True),
        ("dw", "DW", "DE", False),
    ]


def test_two_outlets_with_one_name_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "feeds.yaml"
    block = "    name: BBC\n    feed_url: https://example.org/rss\n    country: GB\n"
    path.write_text(f"feeds:\n  a:\n{block}  b:\n{block}")
    with pytest.raises(ValueError):
        load_foreign_feeds(path)


def test_canonical_url_drops_tracking_only() -> None:
    assert (
        canonical_url("https://www.aljazeera.com/news/x?traffic_source=rss&utm_source=a&page=2#top")
        == "https://www.aljazeera.com/news/x?page=2"
    )


def test_reader_keeps_dated_articles_and_skips_videos() -> None:
    items = ForeignRssReader(FEED).parse(RSS)
    assert len(items) == 1
    only = items[0]
    assert only.url == "https://www.aljazeera.com/news/2026/11/18/ecuador-fishermen"
    assert only.summary == "Crew say their boat was attacked by drones & set on fire."
    assert only.published_at.tzinfo is not None


# --- verdict ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "choice"),
    [
        ("REASON: Item 2 reports another strike.\nVERDICT: ITEM_1", 1),
        ('REASON: it is about the lawsuit, item 1 too.\nVERDICT: "ITEM_2"', 2),
        ("REASON: none of the items is about the lawsuit (ITEM_1 is a strike).\nVERDICT: NONE", 0),
        ("ITEM 3", 3),
        ("I cannot tell", None),
        ("VERDICT: ITEM_0", None),
    ],
)
def test_parse_verdict(answer: str, choice: int | None) -> None:
    assert parse_verdict(answer) == choice


def test_prompt_shows_the_dutch_articles_and_the_rules() -> None:
    event = Event(id=7, title="Ecuadoraanse vissers klagen VS aan om drone-aanval")
    dutch = Article(
        title="Vissers uit Ecuador slepen VS voor de rechter",
        source_name="NOS",
        content="Vijf vissers uit Ecuador hebben een rechtszaak aangespannen.",
        published_at=NOW,
    )
    from backend.app.services.foreign_feeds import Candidate

    prompt = build_prompt(
        feed=FEED, item=item(), text="Full text.", candidates=[Candidate(event, 0.68, [dutch])]
    )
    assert "FOREIGN ARTICLE (Al Jazeera" in prompt
    assert "ITEM 1:" in prompt and "NOS: 'Vissers uit Ecuador slepen VS voor de rechter'" in prompt
    assert "Text: Full text." in prompt
    assert "NONE = other news" in prompt and 'VERDICT: "ITEM_1"' in prompt


# --- the run ---------------------------------------------------------------------------------


class FakeIndex:
    def __init__(self, found: dict[int, float]) -> None:
        self.found = found
        self.assignment_lock = asyncio.Lock()

    async def ensure_ready(self, session) -> None:
        return None

    async def query_candidates(self, embedding, *, top_k=None, now=None):
        assert self.assignment_lock.locked()
        return [
            VectorCandidate(
                event_id=event_id, similarity=sim, distance=1 - sim, last_updated_at=NOW
            )
            for event_id, sim in self.found.items()
        ]


class FakeEmbedder:
    async def embed(self, text: str) -> list[float]:
        return [1.0, 0.0]


class FakeLLM:
    def __init__(
        self, answer: str = "REASON: same lawsuit.\nVERDICT: ITEM_1", *, fail: bool = False
    ) -> None:
        self.answer = answer
        self.fail = fail
        self.prompts: list[str] = []

    async def generate_text(self, prompt: str, **kwargs):
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("session limit")
        return SimpleNamespace(content=self.answer)


class FakeReader:
    def __init__(self, items: list[FeedItem]) -> None:
        self.items = items

    def __call__(self, feed: ForeignFeed) -> FakeReader:
        return self

    async def fetch(self) -> list[FeedItem]:
        return self.items


async def seed(
    factory, *, title: str, dutch_hours: float = 2, archived: bool = False, foreign: bool = False
) -> int:
    async with factory() as session:
        event = Event(
            title=title,
            article_count=1,
            first_seen_at=NOW - timedelta(hours=dutch_hours),
            last_updated_at=NOW - timedelta(hours=dutch_hours),
            archived_at=NOW if archived else None,
        )
        session.add(event)
        await session.flush()
        article = Article(
            guid=f"g-{title}-{dutch_hours}",
            url=f"https://nos.nl/{event.id}",
            title=title,
            content="Tekst",
            source_name="NOS" if not foreign else "BBC",
            published_at=NOW - timedelta(hours=dutch_hours),
            is_international=foreign,
        )
        session.add(article)
        await session.flush()
        session.add(EventArticle(event_id=event.id, article_id=article.id))
        await session.commit()
        return event.id


# The page's own text (Story 14.57): enough words to be a source
PAGE_TEXT = " ".join(
    f"Paragraph {n}: Ecuadorian fishermen sued the United States over a strike on their boat, "
    "saying the crew had nothing to do with drug smuggling." for n in range(10)
)


async def make_service(
    tmp_path, factory, *, found, items, llm, max_asks: int = 30, text: str | None = PAGE_TEXT
):
    return ForeignFeedService(
        feeds=[FEED],
        session_factory=factory,
        vector_index=FakeIndex(found),
        embedder=FakeEmbedder(),
        llm_client=llm,
        settings=make_settings(foreign_feeds_max_asks=max_asks),
        state_path=tmp_path / "state.json",
        text_fetcher=lambda url: _text(text),
        reader_factory=FakeReader(items),
    )


async def _none():
    return None


async def _text(value: str | None) -> str | None:
    return value


@pytest.mark.asyncio
async def test_same_news_joins_the_item_without_starting_anything(
    tmp_path, _no_background_digests
) -> None:
    factory, engine = await make_session_factory()
    try:
        event_id = await seed(factory, title="Ecuadoraanse vissers klagen VS aan")
        before = await _event(factory, event_id)
        llm = FakeLLM()
        service = await make_service(
            tmp_path, factory, found={event_id: 0.68}, items=[item()], llm=llm
        )

        result = await service.run_cycle()

        assert result["linked"] == 1 and result["same_news"] == 1
        async with factory() as session:
            article = (
                await session.execute(select(Article).where(Article.source_name == "Al Jazeera"))
            ).scalar_one()
            link = (
                await session.execute(
                    select(EventArticle).where(EventArticle.article_id == article.id)
                )
            ).scalar_one()
            events = (await session.execute(select(Event))).scalars().all()
        assert article.is_international and article.source_country == "QA"
        # The page's text is the content (local only), the feed's intro the summary
        assert article.embedding is None and article.content == PAGE_TEXT
        assert article.summary.startswith("Crew say")
        assert article.source_metadata == {"feed": "aljazeera", "language": "en"}
        assert link.event_id == event_id and link.scoring_breakdown["source"] == "foreign_feed"
        assert link.scoring_breakdown["reason"] == "same lawsuit."
        assert len(events) == 1  # no item of its own
        after = await _event(factory, event_id)
        assert after.article_count == before.article_count + 1
        assert after.last_updated_at == before.last_updated_at  # no new development
        # Its Dutch gist is written right away, in the background
        await asyncio.sleep(0)
        assert _no_background_digests == [[article.id]]

        # The next run knows the article: no second question
        again = await service.run_cycle()
        assert again["known"] == 1 and len(llm.prompts) == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_same_news_without_a_readable_page_is_no_source(tmp_path) -> None:
    factory, engine = await make_session_factory()
    try:
        event_id = await seed(factory, title="Ecuadoraanse vissers klagen VS aan")
        llm = FakeLLM()
        service = await make_service(
            tmp_path, factory, found={event_id: 0.68}, items=[item()], llm=llm, text="Subscribe"
        )

        result = await service.run_cycle()

        assert result["no_text"] == 1 and "linked" not in result
        async with factory() as session:
            assert (
                await session.execute(select(Article).where(Article.source_name == "Al Jazeera"))
            ).first() is None
        # Not remembered as a no: a later run reads the page again
        assert not service._read_state(datetime.now(timezone.utc))
    finally:
        await engine.dispose()


async def _event(factory, event_id: int) -> Event:
    async with factory() as session:
        return await session.get(Event, event_id)


@pytest.mark.asyncio
async def test_only_current_dutch_news_near_enough_is_a_candidate(tmp_path) -> None:
    factory, engine = await make_session_factory()
    try:
        current = await seed(factory, title="Vissers klagen VS aan")
        old = await seed(factory, title="Oude zaak", dutch_hours=60)
        archived = await seed(factory, title="Gearchiveerd", archived=True)
        foreign_only = await seed(factory, title="Only BBC", foreign=True)
        far = await seed(factory, title="Ver weg")
        llm = FakeLLM()
        service = await make_service(
            tmp_path,
            factory,
            found={old: 0.9, archived: 0.9, foreign_only: 0.9, far: 0.45, current: 0.6},
            items=[item()],
            llm=llm,
        )

        result = await service.run_cycle(dry_run=True)

        (judgement,) = result["judgements"]
        assert [c["event_id"] for c in judgement["candidates"]] == [current]
        assert "linked" not in result  # a dry run writes nothing
        async with factory() as session:
            assert (
                await session.execute(select(Article).where(Article.source_name == "Al Jazeera"))
            ).first() is None
        assert not (tmp_path / "state.json").exists()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_no_candidate_costs_no_question_and_old_items_are_skipped(tmp_path) -> None:
    factory, engine = await make_session_factory()
    try:
        llm = FakeLLM()
        service = await make_service(
            tmp_path, factory, found={}, items=[item(), item("Yesterday's news", hours=30)], llm=llm
        )
        result = await service.run_cycle()
        assert result["current"] == 1 and result["no_candidates"] == 1
        assert llm.prompts == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a_no_is_asked_again_only_for_a_new_item(tmp_path) -> None:
    factory, engine = await make_session_factory()
    try:
        first = await seed(factory, title="Andere zaak")
        llm = FakeLLM("REASON: another strike.\nVERDICT: NONE")
        index = FakeIndex({first: 0.6})
        service = await make_service(tmp_path, factory, found={}, items=[item()], llm=llm)
        service._vector_index = index

        assert (await service.run_cycle())["other_news"] == 1
        assert (await service.run_cycle())["judged_before"] == 1
        assert len(llm.prompts) == 1

        # A Dutch outlet reports the lawsuit hours later: a new item comes near
        second = await seed(factory, title="Vissers klagen VS aan")
        index.found = {first: 0.6, second: 0.7}
        llm.answer = "REASON: the lawsuit.\nVERDICT: ITEM_1"
        result = await service.run_cycle()
        assert result["linked"] == 1 and len(llm.prompts) == 2
        assert "ITEM 2:" in llm.prompts[-1]  # the old candidate is shown too
        state = json.loads((tmp_path / "state.json").read_text())
        assert state["judged"] == {}
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a_failed_call_is_no_verdict_and_the_cap_holds(tmp_path) -> None:
    factory, engine = await make_session_factory()
    try:
        event_id = await seed(factory, title="Vissers klagen VS aan")
        llm = FakeLLM(fail=True)
        items = [item(), item("Second headline")]
        service = await make_service(
            tmp_path, factory, found={event_id: 0.7}, items=items, llm=llm, max_asks=1
        )

        result = await service.run_cycle()

        assert result["failed"] == 1 and result["waiting"] == 1 and result["asks_left"] == 0
        state = json.loads((tmp_path / "state.json").read_text())
        assert state["judged"] == {}  # asked again next run
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a_judgement_older_than_two_days_is_forgotten(tmp_path) -> None:
    factory, engine = await make_session_factory()
    try:
        url = "https://www.aljazeera.com/news/x"
        (tmp_path / "state.json").write_text(
            json.dumps(
                {
                    "judged": {
                        url: {"at": (NOW - timedelta(hours=50)).isoformat(), "judged": [1]},
                        "https://keep": {"at": NOW.isoformat(), "judged": [2]},
                    }
                }
            )
        )
        service = await make_service(tmp_path, factory, found={}, items=[], llm=FakeLLM())
        await service.run_cycle()
        state = json.loads((tmp_path / "state.json").read_text())
        assert list(state["judged"]) == ["https://keep"]
    finally:
        await engine.dispose()
