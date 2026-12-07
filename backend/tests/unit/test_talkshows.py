# ruff: noqa: S101, E501
"""Aan tafel (Story 14.46): talk show captions per topic, with the news item each is about."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from backend.app.db.models import Article, Event, EventArticle, TalkshowVideo
from backend.app.feeds.base import FeedItem
from backend.app.feeds.talkshows import (
    SHOWS_FILE,
    CaptionLine,
    Talkshow,
    TalkshowFeedReader,
    TranscriptBlockedError,
    TranscriptUnavailableError,
    clock,
    duration_of,
    load_talkshows,
    marked_text,
    parse_clock,
    sections,
    video_url,
)
from backend.app.services import talkshows as module
from backend.app.services.talkshows import (
    TalkshowService,
    TalkshowSplit,
    allowed_speaker,
    build_parts,
    join_at_cuts,
    quote_in_captions,
    split_prompt,
)
from backend.app.services.vector_index import VectorCandidate
from backend.tests.unit._exploration_fixtures import make_session_factory, make_settings

NOW = datetime.now(timezone.utc)
SHOW = Talkshow(
    id="buitenhof", name="Buitenhof", channel_id="UCxNAO8eeqqFB-AECp4GHR0A", broadcaster="VPRO"
)
TITLE = "Over het VVD-congres | Wilma Borgman | Buitenhof"
DESCRIPTION = (
    "Wat zijn de gevolgen voor de VVD na het congres? Wilma Borgman volgt de partij al jaren."
)


def captions(seconds: int = 600) -> list[CaptionLine]:
    """Ten minutes of talk: the VVD congress first, then the cell shortage."""

    lines = [
        CaptionLine(0, 4, "Dilan Yeşilgöz blijft VVD-leider."),
        CaptionLine(5, 4, "Wilma, hartelijk welkom."),
        CaptionLine(10, 5, "De leden hebben haar weer in het zadel gehesen op het congres"),
        CaptionLine(16, 5, "maar de kritiek is nog niet gaan liggen in de fractie"),
    ]
    t = 30.0
    while t < seconds / 2:
        lines.append(CaptionLine(t, 5, "zij moet nu laten zien dat ze echt gaat veranderen"))
        t += 10
    lines.append(CaptionLine(t, 5, "dan het cellentekort: gevangenen gaan eerder vrij"))
    while t < seconds - 10:
        t += 10
        lines.append(CaptionLine(t, 5, "de staatssecretaris zegt dat er geen andere keuze is"))
    return lines


def topic(**overrides) -> dict:
    base = {
        "van": "0:00",
        "tot": "4:50",
        "onderwerp": "Het VVD-congres in Den Bosch en de positie van Yeşilgöz.",
        "nieuws": True,
        "kop": "Borgman bij Buitenhof: kritiek in VVD is nog niet gaan liggen",
        "tekst": "Politiek verslaggever Wilma Borgman zegt dat de leden Yeşilgöz steunen.\\n\\nMaar de fractie twijfelt.",
        "uitspraken": [
            {
                "spreker": "Wilma Borgman",
                "rol": "politiek verslaggever NOS",
                "kern": "De kritiek in de fractie is nog niet gaan liggen.",
                "citaat": "de kritiek is nog niet gaan liggen in de fractie",
                "tijd": "0:16",
            }
        ],
    }
    base.update(overrides)
    return base


def split(*topics: dict) -> TalkshowSplit:
    return TalkshowSplit.model_validate({"onderwerpen": list(topics) or [topic()]})


def feed_item(video_id: str = "BCWCOQnq2K0", *, hours: float = 2, title: str = TITLE) -> FeedItem:
    return FeedItem(
        guid=f"youtube-{video_id}",
        url=video_url(video_id),
        title=title,
        summary=DESCRIPTION,
        published_at=NOW - timedelta(hours=hours),
        source_metadata={"video_id": video_id, "media_type": "talkshow"},
    )


# --- programmes, feed and captions ------------------------------------------------------------


def test_the_shipped_list_holds_the_five_programmes() -> None:
    shows = {show.id: show for show in load_talkshows(SHOWS_FILE)}
    assert {show_id for show_id, show in shows.items() if show.enabled} == {
        "pauwendewit",
        "buitenhof",
        "nieuwsvandedag",
        "vandaaginside",
        "nporadio1",
    }
    # The alternative tables of 2026-12-06 are off until they are measured
    assert {show_id for show_id, show in shows.items() if not show.enabled} == {
        "lighthousetv",
        "blckbx",
        "ongehoordnederland",
        "leftlaser",
        "eva",
        "denieuwewereld",
        "cafeweltschmerz",
    }
    dnw = shows["denieuwewereld"]
    assert dnw.max_seconds(30, "De ontkenning van Nederland | DNW Politiek #2443", None) == 110 * 60
    assert dnw.max_seconds(30, "Ruimtetijd en Zwarte Gaten | Erik Verlinde #2432", None) == 30 * 60
    assert dnw.news_window == timedelta(days=7)
    blckbx = shows["blckbx"]
    assert (
        blckbx.max_seconds(30, "Zembla en de framing van FvD", "Vandaag in blcbkx Today met …")
        == 110 * 60
    )
    assert not blckbx.skips("Zembla en de framing van FvD, Soul Session blikt terug")
    assert blckbx.skips("Waarom mensen in verhalen geloven | Maarten Oversier in Soul Session")
    assert shows["buitenhof"].news_window == timedelta(hours=72)
    assert shows["pauwendewit"].skips(
        "Vergoeding kosten in zaak Marco Borsato | Belleman & Van Dop"
    )
    assert not shows["pauwendewit"].skips("Femicide in Houten | Pauw & De Wit")
    assert shows["nporadio1"].skips("Vrees voor einde democratieën Europa? | de Jortcast #145")


def test_a_programme_looks_back_a_week_at_most(tmp_path: Path) -> None:
    path = tmp_path / "shows.yaml"
    path.write_text(
        "shows:\n  x:\n    name: X\n    channel_id: UCxNAO8eeqqFB-AECp4GHR0A\n    news_days: 8\n"
    )
    with pytest.raises(ValueError):
        load_talkshows(path)
    path.write_text(
        "shows:\n  x:\n    name: X\n    channel_id: UCxNAO8eeqqFB-AECp4GHR0A\n    long_match: '(a'\n"
    )
    with pytest.raises(ValueError):
        load_talkshows(path)
    # Without its own length a programme keeps the setting, whatever long_match says
    assert SHOW.max_seconds(30, "Weekoverzicht", None) == 30 * 60


def test_a_channel_id_must_look_like_one(tmp_path: Path) -> None:
    path = tmp_path / "shows.yaml"
    path.write_text("shows:\n  x:\n    name: X\n    channel_id: not-a-channel\n")
    with pytest.raises(ValueError):
        load_talkshows(path)


ATOM = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
<title>Pauw &amp; De Wit</title>
<entry><yt:videoId>f7S9NnWlbVk</yt:videoId><title>Femicide in Houten | Pauw &amp; De Wit</title>
<link rel="alternate" href="https://www.youtube.com/watch?v=f7S9NnWlbVk"/>
<published>{NOW:%Y-%m-%dT%H:%M:%S}+00:00</published>
<media:group><media:description>Houten werd opgeschrikt.</media:description></media:group></entry>
<entry><yt:videoId>SXLQZoU7lHY</yt:videoId><title>Vergoeding kosten | Belleman &amp; Van Dop</title>
<link rel="alternate" href="https://www.youtube.com/watch?v=SXLQZoU7lHY"/>
<published>{NOW:%Y-%m-%dT%H:%M:%S}+00:00</published></entry>
</feed>"""


def test_reader_gives_the_videos_and_skips_by_title() -> None:
    show = Talkshow(
        id="pauwendewit",
        name="Pauw & De Wit",
        channel_id="UCW1ZDlaCn-UlvZ5kQOzd1rA",
        skip_titles=("Belleman & Van Dop",),
    )
    items = TalkshowFeedReader(show).parse(ATOM)
    assert [i.source_metadata["video_id"] for i in items] == ["f7S9NnWlbVk"]
    only = items[0]
    assert only.url == "https://www.youtube.com/watch?v=f7S9NnWlbVk"
    assert only.summary == "Houten werd opgeschrikt."
    assert only.source_metadata["media_type"] == "talkshow"


def test_times() -> None:
    assert clock(750) == "12:30" and clock(3725) == "1:02:05"
    assert parse_clock("12:30") == 750 and parse_clock("[1:02:05]") == 3725
    assert parse_clock(75) == 75 and parse_clock("75") == 75
    assert parse_clock("later") is None and parse_clock(None) is None
    assert video_url("abc", 0).endswith("v=abc") and video_url("abc", 95).endswith("&t=95s")


def test_marked_text_puts_a_time_mark_every_half_minute() -> None:
    lines = [CaptionLine(t, 4, f"zin {t}") for t in range(0, 70, 5)]
    text = marked_text(lines)
    assert text.startswith("[0:00] zin 0 zin 5")
    assert "[0:30] zin 30" in text and "[1:00] zin 60" in text
    assert text.count("[") == 3


# --- the name and quote rules -----------------------------------------------------------------


def test_a_name_from_the_title_or_an_address_may_speak() -> None:
    lines = captions()
    assert allowed_speaker("Wilma Borgman", title=TITLE, description=None, lines=lines, at=16)
    # Yeşilgöz is who the talk is about: not in title or description, not addressed
    assert not allowed_speaker(
        "Dilan Yeşilgöz", title=TITLE, description=DESCRIPTION, lines=lines, at=200
    )
    # The host says "Wilma, hartelijk welkom" just before
    assert allowed_speaker(
        "Wilma de Vries", title="Over het congres", description=None, lines=lines, at=20
    )
    assert not allowed_speaker(None, title=TITLE, description=None, lines=lines, at=0)


def test_a_quote_must_stand_in_the_captions_around_its_time() -> None:
    lines = captions()
    assert quote_in_captions("de kritiek is nog niet gaan liggen in de fractie", lines, 16)
    assert not quote_in_captions("Yeşilgöz moet aftreden, dat is duidelijk", lines, 16)
    # Said, but ten minutes later
    assert not quote_in_captions("de staatssecretaris zegt dat er geen andere keuze is", lines, 16)


def test_build_parts_applies_the_rules() -> None:
    lines = captions()
    invented = topic(
        van="0:00",
        tot="99:00",
        uitspraken=[
            {
                "spreker": "Dilan Yeşilgöz",
                "rol": None,
                "kern": "Ze gaat veranderen.",
                "citaat": "ik ga absoluut veranderen beloof ik jullie",
                "tijd": "0:40",
            },
            {
                "spreker": "Wilma Borgman",
                "rol": "verslaggever",
                "kern": "Kritiek blijft.",
                "citaat": "de kritiek is nog niet gaan liggen in de fractie",
                "tijd": "0:16",
            },
        ],
    )
    parts = build_parts(
        split(invented), show=SHOW, title=TITLE, description=DESCRIPTION, lines=lines, duration=600
    )
    assert len(parts) == 1
    part = parts[0]
    assert part.end == 600  # clamped to the video
    assert part.text == (
        "Politiek verslaggever Wilma Borgman zegt dat de leden Yeşilgöz steunen.\n\nMaar de fractie twijfelt."
    )
    first, second = part.quotes
    assert first["speaker"] is None and first["role"] == "een gast" and first["quote"] is None
    assert second["speaker"] == "Wilma Borgman" and second["quote"] and second["t"] == 16


def test_split_prompt_holds_the_captions_and_the_name_rule() -> None:
    prompt = split_prompt(
        show=SHOW, title=TITLE, description=DESCRIPTION, published_at=NOW, lines=captions()
    )
    assert "[0:05] Wilma, hartelijk welkom." in prompt or "Wilma, hartelijk welkom." in prompt
    assert "NAME RULE" in prompt and "Someone the talk is ABOUT is no speaker" in prompt
    assert "\\n" not in prompt  # no escaped line break in the JSON example (prompt-json-escapes)


# --- the run ----------------------------------------------------------------------------------


class FakeIndex:
    """Candidates per embedded text: the text decides which items are near."""

    def __init__(self, near: dict[str, dict[int, float]]) -> None:
        self.near = near
        self.assignment_lock = asyncio.Lock()
        self.last_text = ""

    async def ensure_ready(self, session) -> None:
        return None

    async def query_candidates(self, embedding, *, top_k=None, now=None):
        assert self.assignment_lock.locked()
        found: dict[int, float] = {}
        for word, events in self.near.items():
            if word.casefold() in self.last_text.casefold():
                found.update(events)
        return [
            VectorCandidate(event_id=e, similarity=s, distance=1 - s, last_updated_at=NOW)
            for e, s in found.items()
        ]


class FakeEmbedder:
    def __init__(self, index: FakeIndex) -> None:
        self.index = index

    async def embed(self, text: str) -> list[float]:
        self.index.last_text = text
        return [1.0, 0.0]


class FakeSplitLLM:
    def __init__(self, answer: TalkshowSplit | None = None, *, fail: bool = False) -> None:
        self.answer = answer or split()
        self.fail = fail
        self.calls = 0

    async def resolved(self) -> str:
        return "claude-code:haiku"

    async def generate_json(self, prompt, schema):
        self.calls += 1
        if self.fail:
            raise RuntimeError("session limit")
        return SimpleNamespace(payload=self.answer)


class FakeMatchLLM:
    def __init__(self, answers: list[str] | None = None, *, fail: bool = False) -> None:
        self.answers = list(answers or ["REASON: same congress.\nVERDICT: ITEM_1"])
        self.fail = fail
        self.prompts: list[str] = []

    async def generate_text(self, prompt: str, **kwargs):
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("session limit")
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return SimpleNamespace(content=answer)


class FakeReader:
    def __init__(self, items: list[FeedItem]) -> None:
        self.items = items

    def __call__(self, show: Talkshow) -> FakeReader:
        return self

    async def fetch(self) -> list[FeedItem]:
        return self.items


class FakeNER:
    def extract(self, text: str) -> list[dict]:
        return (
            [{"text": "Wilma Borgman", "label": "PERSON", "start": 0, "end": 13}]
            if "Borgman" in text
            else []
        )


class Transcripts:
    def __init__(
        self, lines: list[CaptionLine] | None = None, error: Exception | None = None
    ) -> None:
        self.lines = lines if lines is not None else captions()
        self.error = error
        self.asked: list[str] = []

    def __call__(self, video_id: str) -> list[CaptionLine]:
        self.asked.append(video_id)
        if self.error:
            raise self.error
        return self.lines


async def seed(factory, *, title: str, hours: float = 3) -> int:
    async with factory() as session:
        event = Event(
            title=title,
            event_type="politics",
            article_count=1,
            first_seen_at=NOW - timedelta(hours=hours),
            last_updated_at=NOW - timedelta(hours=hours),
        )
        session.add(event)
        await session.flush()
        article = Article(
            guid=f"g-{title}",
            url=f"https://nos.nl/{event.id}",
            title=title,
            content="Tekst",
            source_name="NOS",
            published_at=NOW - timedelta(hours=hours),
        )
        session.add(article)
        await session.flush()
        session.add(EventArticle(event_id=event.id, article_id=article.id))
        await session.commit()
        return event.id


def make_service(
    factory,
    *,
    near,
    items,
    split_llm=None,
    match_llm=None,
    transcripts=None,
    start_items=False,
    show: Talkshow = SHOW,
    **settings,
) -> TalkshowService:
    index = FakeIndex(near)

    async def flag() -> bool:
        return start_items

    return TalkshowService(
        shows=[show],
        session_factory=factory,
        vector_index=index,
        embedder=FakeEmbedder(index),
        split_client=split_llm or FakeSplitLLM(),
        match_client=match_llm or FakeMatchLLM(),
        settings=make_settings(**settings),
        transcript_fetcher=transcripts or Transcripts(),
        reader_factory=FakeReader(items),
        entity_extractor=FakeNER(),
        start_items=flag,
        pause_seconds=0,
        refresh_entities=False,
    )


async def _event(factory, event_id: int) -> Event:
    async with factory() as session:
        return await session.get(Event, event_id)


async def _talkshow_articles(factory) -> list[Article]:
    async with factory() as session:
        return list(
            (
                await session.execute(select(Article).where(Article.source_name == "Buitenhof"))
            ).scalars()
        )


@pytest.mark.asyncio
async def test_a_topic_joins_its_item_without_touching_the_clustering() -> None:
    factory, engine = await make_session_factory()
    try:
        event_id = await seed(factory, title="Yeşilgöz blijft VVD-leider na congres")
        before = await _event(factory, event_id)
        match = FakeMatchLLM()
        service = make_service(
            factory, near={"VVD": {event_id: 0.71}}, items=[feed_item()], match_llm=match
        )

        result = await service.run_cycle()

        assert result["split"] == 1 and result["parts_linked"] == 1
        (article,) = await _talkshow_articles(factory)
        meta = article.source_metadata
        assert meta["media_type"] == "talkshow"
        assert meta["talkshow"]["video_id"] == "BCWCOQnq2K0" and meta["talkshow"]["ai"] is True
        assert meta["talkshow"]["model"] == "claude-code:haiku"
        assert meta["talkshow"]["quotes"][0]["speaker"] == "Wilma Borgman"
        assert article.title.startswith("Borgman bij Buitenhof")
        assert article.summary == article.content and "\n\nMaar de fractie" in article.summary
        assert article.embedding is None and article.enriched_at is not None
        assert article.event_type == "politics" and article.is_international is False
        assert article.entities and article.entities[0]["text"] == "Wilma Borgman"
        async with factory() as session:
            link = (
                await session.execute(
                    select(EventArticle).where(EventArticle.article_id == article.id)
                )
            ).scalar_one()
            video = await session.get(TalkshowVideo, "BCWCOQnq2K0")
        assert link.event_id == event_id and link.scoring_breakdown["source"] == "talkshow"
        after = await _event(factory, event_id)
        assert after.article_count == before.article_count + 1
        assert after.last_updated_at == before.last_updated_at
        assert after.centroid_embedding == before.centroid_embedding
        assert video.status == "split" and video.parts[0]["article_id"] == article.id
        assert video.transcript  # kept for a while (measurement, re-split)

        again = await service.run_cycle()
        assert again["known"] == 1 and len(match.prompts) == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a_video_with_two_topics_gives_two_pieces() -> None:
    factory, engine = await make_session_factory()
    try:
        vvd = await seed(factory, title="Yeşilgöz blijft VVD-leider na congres")
        cells = await seed(factory, title="Gevangenen eerder vrij door cellentekort")
        second = topic(
            van="5:00",
            tot="10:00",
            onderwerp="Het cellentekort: gevangenen gaan eerder vrij.",
            kop="Gast bij Buitenhof: geen andere keuze bij cellentekort",
            tekst="Een gast zegt dat de staatssecretaris geen andere keuze heeft.",
            uitspraken=[
                {
                    "spreker": None,
                    "rol": "gast",
                    "kern": "Er is geen andere keuze.",
                    "citaat": None,
                    "tijd": "5:20",
                }
            ],
        )
        match = FakeMatchLLM(["VERDICT: ITEM_1", "VERDICT: ITEM_1"])
        service = make_service(
            factory,
            near={"VVD": {vvd: 0.7}, "cellentekort": {cells: 0.66}},
            items=[feed_item()],
            split_llm=FakeSplitLLM(split(topic(), second)),
            match_llm=match,
        )

        result = await service.run_cycle()

        assert result["parts_linked"] == 2
        articles = sorted(await _talkshow_articles(factory), key=lambda a: a.id)
        assert [a.url for a in articles] == [
            "https://www.youtube.com/watch?v=BCWCOQnq2K0",
            "https://www.youtube.com/watch?v=BCWCOQnq2K0&t=300s",
        ]
        async with factory() as session:
            events = {
                link.article_id: link.event_id
                for link in (await session.execute(select(EventArticle))).scalars()
            }
        assert events[articles[0].id] == vvd and events[articles[1].id] == cells
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_without_the_switch_a_video_without_items_costs_nothing() -> None:
    factory, engine = await make_session_factory()
    try:
        transcripts = Transcripts()
        split_llm = FakeSplitLLM()
        service = make_service(
            factory, near={}, items=[feed_item()], transcripts=transcripts, split_llm=split_llm
        )

        result = await service.run_cycle()

        assert result["no_candidates"] == 1
        assert transcripts.asked == [] and split_llm.calls == 0
        assert await _talkshow_articles(factory) == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_without_an_item_a_topic_waits_and_joins_when_one_comes_near() -> None:
    factory, engine = await make_session_factory()
    try:
        other = await seed(factory, title="Iets anders over de VVD")
        match = FakeMatchLLM(["REASON: another matter.\nVERDICT: NONE"])
        service = make_service(
            factory, near={"VVD": {other: 0.6}}, items=[feed_item()], match_llm=match
        )
        first = await service.run_cycle()
        assert first["parts_waiting"] == 1 and await _talkshow_articles(factory) == []

        # Nothing new near it: not asked again
        await service.run_cycle()
        assert len(match.prompts) == 1

        # The newspapers bring the congress the next morning
        congress = await seed(factory, title="Yeşilgöz blijft VVD-leider na congres", hours=1)
        service.vector_index.near = {"VVD": {other: 0.6, congress: 0.72}}
        match.answers = ["REASON: the congress.\nVERDICT: ITEM_1"]  # nearest first
        again = await service.run_cycle()

        assert again["rejudged_linked"] == 1
        (article,) = await _talkshow_articles(factory)
        async with factory() as session:
            link = (
                await session.execute(
                    select(EventArticle).where(EventArticle.article_id == article.id)
                )
            ).scalar_one()
        assert link.event_id == congress
    finally:
        await engine.dispose()


class FakeEnrichment:
    def __init__(self) -> None:
        self.ids: list[int] = []

    async def enrich_by_ids(self, ids):
        self.ids.extend(ids)
        return {"processed": len(ids)}


class FakeEventService:
    def __init__(self, event_id: int | None = 99) -> None:
        self.event_id = event_id
        self.assigned: list[int] = []

    async def assign_article(self, article_id: int, **kwargs):
        self.assigned.append(article_id)
        return SimpleNamespace(event_id=self.event_id, created=True)


@pytest.mark.asyncio
async def test_with_the_switch_news_without_an_item_goes_the_normal_way() -> None:
    factory, engine = await make_session_factory()
    try:
        not_news = topic(
            van="5:00",
            tot="10:00",
            nieuws=False,
            onderwerp="Een anekdote.",
            kop="Gast bij Buitenhof: een anekdote",
            tekst="Een anekdote.",
            uitspraken=[],
        )
        service = make_service(
            factory,
            near={},
            items=[feed_item()],
            start_items=True,
            split_llm=FakeSplitLLM(split(topic(), not_news)),
        )
        service._enrichment = FakeEnrichment()
        service._event_service = FakeEventService()

        result = await service.run_cycle()

        assert result["parts_started"] == 1 and result["parts_not_news"] == 1
        (article,) = await _talkshow_articles(factory)
        assert service._enrichment.ids == [article.id] and service._event_service.assigned == [
            article.id
        ]
        # The normal route: enrichment gives it its embedding, nothing set here
        assert article.enriched_at is None and article.source_metadata["media_type"] == "talkshow"
        async with factory() as session:
            video = await session.get(TalkshowVideo, "BCWCOQnq2K0")
        assert [p["status"] for p in video.parts] == ["started", "not_news"]
        assert video.parts[0]["event_id"] == 99
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_no_verdict_means_waiting_never_a_new_item() -> None:
    factory, engine = await make_session_factory()
    try:
        event_id = await seed(factory, title="Yeşilgöz blijft VVD-leider na congres")
        service = make_service(
            factory,
            near={"VVD": {event_id: 0.7}},
            items=[feed_item()],
            start_items=True,
            match_llm=FakeMatchLLM(fail=True),
        )
        service._event_service = FakeEventService()
        service._enrichment = FakeEnrichment()

        result = await service.run_cycle()

        assert result["parts_waiting"] == 1 and service._event_service.assigned == []
        assert await _talkshow_articles(factory) == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a_refusal_of_youtube_stops_the_round_and_stores_nothing() -> None:
    factory, engine = await make_session_factory()
    try:
        transcripts = Transcripts(error=TranscriptBlockedError("429"))
        items = [feed_item("aaaaaaaaaaa", hours=1), feed_item("bbbbbbbbbbb", hours=2)]
        service = make_service(
            factory, near={}, items=items, transcripts=transcripts, start_items=True
        )

        result = await service.run_cycle()

        assert result["blocked"] == 1 and result["waiting"] == 1
        assert transcripts.asked == ["aaaaaaaaaaa"]
        async with factory() as session:
            assert (await session.execute(select(TalkshowVideo))).first() is None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_missing_captions_are_tried_again_after_an_hour() -> None:
    factory, engine = await make_session_factory()
    try:
        transcripts = Transcripts(error=TranscriptUnavailableError("NoTranscriptFound"))
        service = make_service(
            factory, near={}, items=[feed_item()], transcripts=transcripts, start_items=True
        )
        assert (await service.run_cycle())["no_captions"] == 1
        assert (await service.run_cycle())["known"] == 1
        async with factory() as session:
            video = await session.get(TalkshowVideo, "BCWCOQnq2K0")
            video.updated_at = NOW - timedelta(hours=2)
            await session.commit()
        transcripts.error = None
        result = await service.run_cycle()
        assert result["split"] == 1 and len(transcripts.asked) == 2
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a_short_clip_and_a_whole_episode_get_no_call() -> None:
    factory, engine = await make_session_factory()
    try:
        split_llm = FakeSplitLLM()
        short = make_service(
            factory,
            near={},
            items=[feed_item("ccccccccccc")],
            start_items=True,
            transcripts=Transcripts(captions()[:3]),
            split_llm=split_llm,
        )
        assert (await short.run_cycle())["too_short"] == 1
        long = make_service(
            factory,
            near={},
            items=[feed_item("ddddddddddd")],
            start_items=True,
            transcripts=Transcripts(captions(4000)),
            split_llm=split_llm,
        )
        assert (await long.run_cycle())["too_long"] == 1
        assert split_llm.calls == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_old_videos_and_the_dry_run() -> None:
    factory, engine = await make_session_factory()
    try:
        event_id = await seed(factory, title="Yeşilgöz blijft VVD-leider na congres")
        service = make_service(
            factory,
            near={"VVD": {event_id: 0.7}},
            items=[feed_item("eeeeeeeeeee", hours=30), feed_item()],
        )
        result = await service.run_cycle(dry_run=True)
        assert result["current"] == 1
        (video,) = result["videos_read"]
        assert video["parts"][0]["status"] == "linked" and video["parts"][0]["event_id"] == event_id
        assert await _talkshow_articles(factory) == []
        async with factory() as session:
            assert (await session.execute(select(TalkshowVideo))).first() is None
    finally:
        await engine.dispose()


# --- the rest of the backend leaves talk show pieces alone unless the switch says so ----------


@pytest.mark.asyncio
async def test_the_analysis_reads_talk_show_pieces_only_with_the_switch(monkeypatch) -> None:
    from backend.app.llm import prompt_builder

    factory, engine = await make_session_factory()
    try:
        event_id = await seed(factory, title="Yeşilgöz blijft VVD-leider na congres")
        service = make_service(factory, near={"VVD": {event_id: 0.7}}, items=[feed_item()])
        await service.run_cycle()
        builder = prompt_builder.PromptBuilder(session_factory=factory, settings=make_settings())

        async def off() -> bool:
            return False

        async def on() -> bool:
            return True

        monkeypatch.setattr(prompt_builder, "reanalyse_on", off)
        async with factory() as session:
            names = [a.source_name for a in await builder._fetch_articles(session, event_id)]
        assert names == ["NOS"]
        monkeypatch.setattr(prompt_builder, "reanalyse_on", on)
        async with factory() as session:
            names = sorted(a.source_name for a in await builder._fetch_articles(session, event_id))
        assert names == ["Buitenhof", "NOS"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_an_item_with_only_a_talk_show_piece_waits_for_a_newspaper(monkeypatch) -> None:
    from backend.app.services import insight_service

    factory, engine = await make_session_factory()
    try:
        async with factory() as session:
            event = Event(
                title="Alleen aan tafel", article_count=1, first_seen_at=NOW, last_updated_at=NOW
            )
            session.add(event)
            await session.flush()
            article = Article(
                guid="talkshow:x:0",
                url="https://www.youtube.com/watch?v=x",
                title="Gast bij Buitenhof",
                content="Tekst",
                source_name="Buitenhof",
                published_at=NOW,
                source_metadata={"media_type": "talkshow"},
            )
            session.add(article)
            await session.flush()
            session.add(EventArticle(event_id=event.id, article_id=article.id))
            await session.commit()
            only_talk = event.id
        newspaper = await seed(factory, title="Een krant schreef het")

        service = insight_service.InsightService.__new__(insight_service.InsightService)
        service.session_factory = factory
        service.settings = make_settings()
        analysed: list[int] = []

        async def generate(event_id, **kwargs):
            analysed.append(event_id)

        async def none(**kwargs):
            return []

        service.generate_for_event = generate
        service._events_missing_dutch_outlets = none

        async def off() -> bool:
            return False

        async def on() -> bool:
            return True

        monkeypatch.setattr(insight_service, "reanalyse_on", off)
        await service.backfill_missing_insights(limit=10)
        assert analysed == [newspaper]

        analysed.clear()
        monkeypatch.setattr(insight_service, "reanalyse_on", on)
        await service.backfill_missing_insights(limit=10)
        assert sorted(analysed) == sorted([newspaper, only_talk])
    finally:
        await engine.dispose()


def test_flags_recognise_a_piece() -> None:
    from backend.app.services.talkshow_flags import is_talkshow_article

    assert is_talkshow_article(Article(source_metadata={"media_type": "talkshow"}))
    assert not is_talkshow_article(Article(source_metadata={"media_type": "social_commentary"}))
    assert not is_talkshow_article(Article(source_metadata=None))


def test_module_constants_match_the_plan() -> None:
    # Story 14.46: at most 3 items for the verdict, candidates from 0.50, a topic waits 72 h
    assert module.LLM_TOP_N == 3 and module.MIN_SIMILARITY == 0.50
    assert module.REJUDGE_WINDOW == timedelta(hours=72)


def test_a_headline_names_only_who_the_video_gives() -> None:
    from backend.app.services.talkshows import _checked_headline

    show = Talkshow(id="pauwendewit", name="Pauw & De Wit", channel_id="UCW1ZDlaCn-UlvZ5kQOzd1rA")
    title = "ZEMBLA onthult Nederlands NEONAZI-NETWERK | Pauw & De Wit"
    # A clip of a politician shown at the table: not a guest
    assert (
        _checked_headline(
            "Thierry Baudet bij Pauw & De Wit: niemand steunt dat",
            show=show,
            title=title,
            description=None,
            speakers=["Roelof Bosma"],
        )
        == "Pauw & De Wit: niemand steunt dat"
    )
    for kept in ("Roelof Bosma bij Pauw & De Wit: clubs trainen", "Gast bij Pauw & De Wit: x"):
        assert (
            _checked_headline(
                kept, show=show, title=title, description=None, speakers=["Roelof Bosma"]
            )
            == kept
        )


@pytest.mark.asyncio
async def test_an_item_with_the_same_headline_words_is_a_candidate_too() -> None:
    """A table giving its opinion lies far from the article that reports the occurrence: the
    item comes in on the words its newspaper headline shares with the topic."""

    factory, engine = await make_session_factory()
    try:
        other = await seed(factory, title="Kabinet praat verder over de begroting")
        row = await seed(factory, title="Van Baarle snauwt 'Wegwezen!' naar Keijzer in debat")
        opinion = topic(
            onderwerp="De uitval van Van Baarle naar Keijzer in het debat van gisteren.",
            kop="Gast bij Buitenhof: 'wegwezen' roepen in de Kamer is niet parlementair",
            tekst="Een gast vindt dat de voorzitter had moeten ingrijpen.",
            uitspraken=[],
        )
        match = FakeMatchLLM(["REASON: the same outburst.\nVERDICT: ITEM_2"])
        service = make_service(
            factory,
            near={"debat": {other: 0.6}},  # the embeddings only bring up another item
            items=[feed_item(title="Het debat van gisteren | Buitenhof")],
            split_llm=FakeSplitLLM(split(opinion)),
            match_llm=match,
        )

        result = await service.run_cycle()

        assert result["parts_linked"] == 1
        assert "ITEM 2:" in match.prompts[0] and "Wegwezen" in match.prompts[0]
        assert '"ITEM_2" or "NONE"' in match.prompts[0]
        async with factory() as session:
            link = (
                (await session.execute(select(EventArticle).order_by(EventArticle.id.desc())))
                .scalars()
                .first()
            )
        assert link.event_id == row
    finally:
        await engine.dispose()


def test_search_words_leave_out_who_speaks_where() -> None:
    from backend.app.services.talkshows import search_words

    words = search_words(
        "Wierd Duk bij Vandaag Inside: Van Baarle is een hufter", "De uitval naar Keijzer."
    )
    assert {"baarle", "hufter", "uitval", "keijzer"} <= words
    assert not {"wierd", "vandaag", "inside"} & words


def test_a_video_of_another_programme_on_the_channel_gets_its_name() -> None:
    inside = next(s for s in load_talkshows() if s.id == "vandaaginside")
    sunday = inside.for_video(
        "Victor Vlam: 'Jetten moet geen premier meer zijn'",
        "Victor Vlam is te gast bij De Oranjezondag en reageert op de kabinetscrisis.",
    )
    assert sunday.name == "De Oranjezondag" and sunday.id == "vandaaginside"
    assert (
        inside.for_video("Wierd Duk over Van Baarle", "bij Vandaag Inside").name == "Vandaag Inside"
    )


# --- whole episodes in sections and the news of the week (vervolg 2026-12-06) -----------------

WEEKLY = Talkshow(
    id="weektafel",
    name="Buitenhof",
    channel_id="UCxNAO8eeqqFB-AECp4GHR0A",
    max_minutes=110,
    news_days=7,
)


def test_sections_cut_where_the_captions_are_silent() -> None:
    lines = [CaptionLine(float(s), 4.0, f"zin {s}") for s in range(0, 3600, 5)]
    # A pause of 12 seconds a minute before the middle: the cut falls there, not on the minute
    pause = next(i for i, line in enumerate(lines) if line.start == 1740)
    lines = [
        *lines[:pause],
        *(CaptionLine(line.start + 12, line.duration, line.text) for line in lines[pause:]),
    ]
    parts = sections(lines, length=1800, look=90)
    assert len(parts) == 3  # 60 min + 12 s: three sections of about 20 minutes
    assert [line for part in parts for line in part] == lines  # nothing lost, nothing twice
    assert all(duration_of(part) - part[0].start <= 1800 + 90 for part in parts)
    two = sections(lines, length=1900, look=90)
    assert len(two) == 2 and two[1][0].start == 1752
    assert sections(lines[:100]) == [lines[:100]]


def test_a_section_prompt_says_which_part_with_the_times_of_the_whole_video() -> None:
    lines = captions(4000)
    second = sections(lines)[1]
    prompt = split_prompt(
        show=WEEKLY,
        title=TITLE,
        description=DESCRIPTION,
        published_at=NOW,
        lines=second,
        section=(2, 3, duration_of(lines)),
    )
    assert "you read part 2 of 3" in prompt and "Split this part (2 of 3)" in prompt
    assert f"[{clock(second[0].start)}]" in prompt and "[0:00]" not in prompt
    whole = split_prompt(
        show=SHOW, title=TITLE, description=DESCRIPTION, published_at=NOW, lines=captions()
    )
    assert "Most videos have ONE topic" in whole and "part 1" not in whole


class SectionLLM:
    """One answer per section, in order."""

    def __init__(self, answers: list[TalkshowSplit]) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    async def resolved(self) -> str:
        return "claude-code:haiku"

    async def generate_json(self, prompt, schema):
        self.prompts.append(prompt)
        return SimpleNamespace(payload=self.answers.pop(0))


def _episode_answers() -> list[TalkshowSplit]:
    vvd = {"onderwerp": "Het VVD-congres en de positie van Yeşilgöz.", "uitspraken": []}
    cells = {
        "onderwerp": "Het cellentekort: gevangenen gaan eerder vrij.",
        "kop": "Buitenhof: cellentekort dwingt tot vervroegde vrijlating",
        "tekst": "De tafel bespreekt het cellentekort.",
        "uitspraken": [],
    }
    return [
        split(topic(**vvd, van="0:00", tot="22:10", tekst="Eerste helft over de VVD.")),
        split(
            topic(**vvd, van="22:20", tot="30:00", tekst="Tweede helft over de VVD."),
            topic(**cells, van="30:00", tot="44:00"),
        ),
        split(
            topic(
                van="44:30",
                tot="66:00",
                onderwerp="Boeken van het jaar.",
                nieuws=False,
                kop="Buitenhof: de boeken van het jaar",
                tekst="Een gesprek over boeken.",
                uitspraken=[],
            )
        ),
    ]


@pytest.mark.asyncio
async def test_a_whole_episode_is_read_in_sections_and_one_topic_over_a_cut_is_one_piece() -> None:
    factory, engine = await make_session_factory()
    try:
        vvd = await seed(factory, title="Yeşilgöz blijft VVD-leider na congres")
        cells = await seed(factory, title="Gevangenen eerder vrij door cellentekort")
        llm = SectionLLM(_episode_answers())
        service = make_service(
            factory,
            near={"VVD": {vvd: 0.7}, "cellentekort": {cells: 0.7}},
            items=[feed_item()],
            split_llm=llm,
            transcripts=Transcripts(captions(4000)),
            show=WEEKLY,
        )
        result = await service.run_cycle()
        assert result["split"] == 1
        assert len(llm.prompts) == 3 and "part 3 of 3" in llm.prompts[2]
        async with factory() as session:
            video = await session.get(TalkshowVideo, "BCWCOQnq2K0")
        first, second, third = video.parts
        assert first["event_id"] == vvd and first["start"] == 0 and first["end"] == 1800
        assert "Eerste helft" in first["text"] and "Tweede helft" in first["text"]
        assert second["event_id"] == cells and second["status"] == "linked"
        assert third["status"] == "not_news"
        pieces = await _talkshow_articles(factory)
        assert sorted(a.source_metadata["talkshow"]["start"] for a in pieces) == [0, 1800]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a_long_video_outside_long_match_or_the_setting_gets_no_call() -> None:
    factory, engine = await make_session_factory()
    try:
        llm = FakeSplitLLM()
        only_weekly = Talkshow(
            id="weektafel",
            name="Buitenhof",
            channel_id="UCxNAO8eeqqFB-AECp4GHR0A",
            max_minutes=110,
            long_match="Weekoverzicht",
        )
        service = make_service(
            factory,
            near={},
            items=[feed_item()],
            start_items=True,
            split_llm=llm,
            transcripts=Transcripts(captions(4000)),
            show=only_weekly,
        )
        assert (await service.run_cycle())["too_long"] == 1
        assert llm.calls == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_an_episode_without_room_waits_with_its_captions_for_the_next_round() -> None:
    factory, engine = await make_session_factory()
    try:
        vvd = await seed(factory, title="Yeşilgöz blijft VVD-leider na congres")
        llm = SectionLLM(_episode_answers())
        transcripts = Transcripts(captions(4000))
        service = make_service(
            factory,
            near={"VVD": {vvd: 0.7}},
            items=[feed_item()],
            split_llm=llm,
            transcripts=transcripts,
            show=WEEKLY,
        )
        assert (await service.run_cycle(max_asks=2))["waiting_budget"] == 1
        assert llm.prompts == []
        async with factory() as session:
            video = await session.get(TalkshowVideo, "BCWCOQnq2K0")
            assert video.status == "waiting_budget" and video.transcript
        assert (await service.run_cycle())["split"] == 1
        assert len(llm.prompts) == 3
        assert transcripts.asked == ["BCWCOQnq2K0"]  # the kept captions, not YouTube again
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a_weekly_table_finds_the_news_of_the_week() -> None:
    factory, engine = await make_session_factory()
    try:
        older = await seed(factory, title="Yeşilgöz blijft VVD-leider na congres", hours=5 * 24)
        service = make_service(factory, near={"VVD": {older: 0.7}}, items=[])
        text = "Het VVD-congres en Yeşilgöz"
        assert await service.candidates(text, now=NOW) == []
        found = await service.candidates(text, now=NOW, window=WEEKLY.news_window)
        assert [c.event.id for c in found] == [older]
    finally:
        await engine.dispose()


def test_join_at_cuts_only_joins_the_same_item_over_a_cut() -> None:
    def part(index: int, event_id: int | None, status: str = "linked"):
        return module.Part(
            index=index,
            start=index * 100,
            end=index * 100 + 90,
            topic="t",
            news=True,
            headline=f"kop {index}",
            text=f"tekst {index}",
            event_id=event_id,
            status=status,
        )

    joined = join_at_cuts(
        [part(0, 7), part(1, 7), part(2, 8), part(3, 8, "waiting"), part(4, 9)], {1, 3}
    )
    # 0+1: same item over a cut; 1 and 2 not (other item); 3 waits; 4 opens no section
    assert [(p.index, p.event_id, p.end) for p in joined] == [
        (0, 7, 190),
        (1, 8, 290),
        (2, 8, 390),
        (3, 9, 490),
    ]
    assert joined[0].text == "tekst 0\n\ntekst 1"
