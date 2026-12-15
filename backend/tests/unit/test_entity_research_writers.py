# ruff: noqa: S101
"""Wie schreef het? (Story 14.60): the writers of the news as candidates of "Wie is dit?"."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select

from backend.app.db.models import Article, EntityResearch, Event, EventArticle, EventEntity
from backend.app.nlp.entity_keys import slugify
from backend.app.services.entity_research import priority as prio
from backend.app.services.entity_research.pm_coverage import PmCoverageIndex
from backend.app.services.entity_research.service import (
    NOT_IN_NEWS,
    EntityResearchService,
    doel_payload,
)
from backend.app.services.entity_research.writers import (
    Writer,
    WrittenArticle,
    ask_again,
    name_token,
    own_name_line,
    writers_of,
)
from backend.tests.unit.test_entity_research_service import NOW, UPDATED, make_env, request, rows

NOS_ROLE = "correspondent Mexico en Midden-Amerika"


async def written(
    factory,
    *,
    guid: str,
    source: str,
    title: str,
    authors: list[dict[str, str]] | None = None,
    author: str | None = None,
    fetched_at: datetime = UPDATED,
    opinion: str | None = None,
    event_type: str | None = "politics",
    url: str | None = None,
) -> int:
    """One article with its writers in a news item of its own."""

    async with factory() as session:
        event = Event(
            slug=f"nieuws-{guid}",
            title=f"Nieuws {guid}",
            event_type=event_type,
            article_count=1,
            first_seen_at=fetched_at,
            last_updated_at=fetched_at,
        )
        session.add(event)
        await session.flush()
        meta: dict[str, Any] = {"name": source}
        if authors is not None:
            meta["authors"] = authors
            meta["author"] = authors[0]["name"] if authors else None
        if author is not None:
            meta["author"] = author
        if opinion:
            meta["opinion"] = opinion
        article = Article(
            guid=guid,
            url=url or f"https://example.nl/{guid}",
            title=title,
            content="Tekst.",
            source_name=source,
            source_metadata=meta,
            published_at=fetched_at,
            fetched_at=fetched_at,
        )
        session.add(article)
        await session.flush()
        session.add(EventArticle(event_id=event.id, article_id=article.id))
        await session.commit()
        return article.id


def add_pm_people(path: str) -> None:
    """A journalist of the NOS, his namesake without a tie, and a journalist without one."""

    connection = sqlite3.connect(path)
    try:
        connection.execute("INSERT INTO roles VALUES (26, 'journalist', 'sourcing', 0)")
        connection.executemany(
            "INSERT INTO entities (id, name, type, primary_role_id, status, vervangen) "
            "VALUES (?,?,?,?,'goedgekeurd',0)",
            [
                (40, "Boris van der Spek", "persoon", 26),
                (41, "Jan de Vries", "persoon", None),
                (42, "Ilse Brandemann", "persoon", 26),
            ],
        )
        connection.execute(
            "INSERT INTO relations (id, source_id, target_id, relation_type, status, vervangen) "
            "VALUES (900, 11, 40, 'dienstverband', 'goedgekeurd', 0)"
        )
        connection.commit()
    finally:
        connection.close()


def test_writer_keys_match_the_website() -> None:
    # The website builds "person:<slug>" with its own slugify (frontend/lib/explore/normalize.ts):
    # NFKD without marks, lowercase, no apostrophes, other signs a space, a leading article out
    names = {
        "Boris van der Spek": "boris-van-der-spek",
        "Victoria Lamers Bocaranda": "victoria-lamers-bocaranda",
        "Daniël Kooij-de Vries": "daniel-kooij-de-vries",
        "Chloë O'Brien": "chloe-obrien",
    }
    found = writers_of(
        [
            {
                "id": index,
                "source_name": "NOS",
                "title": "Kop",
                "authors": [{"name": name}],
                "event_id": 1,
            }
            for index, name in enumerate(names, start=1)
        ]
    )
    assert sorted(found) == sorted(f"person:{slug}" for slug in names.values())
    assert all(slugify(name) == slug for name, slug in names.items())
    assert name_token("Daniël Kooij-de Vries") == "Kooij" and name_token("Chloë O'Brien") == "Brien"


def test_ask_a_writer_again_only_after_a_quarter_and_new_work() -> None:
    researched = NOW - timedelta(days=100)
    assert ask_again(researched_at=researched, newest_article=NOW - timedelta(days=2), now=NOW)
    assert not ask_again(
        researched_at=researched, newest_article=researched - timedelta(days=1), now=NOW
    )
    assert not ask_again(
        researched_at=NOW - timedelta(days=40), newest_article=NOW - timedelta(days=2), now=NOW
    )
    assert not ask_again(researched_at=None, newest_article=NOW, now=NOW)


@pytest.mark.asyncio
async def test_writers_become_candidates_with_the_byline_as_role(tmp_path: Path) -> None:
    env = await make_env(tmp_path)
    factory = env["factory"]
    await written(
        factory,
        guid="nos1",
        source="NOS",
        title="Mexico kiest een nieuwe president",
        authors=[
            {"name": "Boris van der Spek", "role": NOS_ROLE},
            {"name": "Victoria Lamers Bocaranda", "role": "redacteur Online"},
        ],
    )
    await written(
        factory,
        guid="ad1",
        source="AD",
        title="Brand in Rotterdam",
        author="Tim Hartman",  # stored before the writers were read: the feed's author
    )
    result = await env["service"].triage()
    assert result["assessed"] >= 3
    found = await rows(factory)

    boris = found["person:boris-van-der-spek"]
    assert boris.role_category == "journalist"
    assert boris.role_label == f"{NOS_ROLE} (NOS)"
    assert boris.prominence["decision"] == prio.RESEARCH
    context = boris.prominence["context"]
    assert context["organisaties"] == ["NOS"]
    assert context["schrijver"] == {
        "medium": "NOS",
        "functie": NOS_ROLE,
        "auteurspagina": None,
        "artikelen": 1,
        "opinie": False,
    }
    assert context["rolzinnen"] == [
        f"Boris van der Spek, {NOS_ROLE}: schrijver van 'Mexico kiest een nieuwe president' "
        "(NOS, 2026-09-29)"
    ]
    assert context["artikelen"][0]["titel"] == "Mexico kiest een nieuwe president"
    assert context["zinnen"] == []
    assert found["person:tim-hartman"].role_label == "schrijft voor AD"
    # never an entity of the news item
    async with factory() as session:
        keys = set((await session.execute(select(EventEntity.entity_key))).scalars())
    assert "person:boris-van-der-spek" not in keys

    payload = doel_payload(boris)
    assert payload["context"]["schrijver"]["medium"] == "NOS"
    assert payload["rol_hint"] == f"{NOS_ROLE} (NOS)" and payload["soort"] == "persoon"

    # unchanged since: not assessed again; a new article makes it change
    again = await env["service"].triage()
    assert again["assessed"] == 0
    await written(
        factory,
        guid="nos2",
        source="NOS",
        title="Tweede stuk",
        authors=[{"name": "Boris van der Spek", "role": NOS_ROLE}],
        fetched_at=NOW + timedelta(minutes=5),  # fetched after the last assessment
    )
    assert (await env["service"].triage())["assessed"] == 1


@pytest.mark.asyncio
async def test_opinion_piece_column_and_sport(tmp_path: Path) -> None:
    env = await make_env(tmp_path)
    factory = env["factory"]
    await written(
        factory,
        guid="op1",
        source="Trouw",
        title="Laat de boeren met rust",
        authors=[{"name": "Karin de Wit"}],
        opinion="opinie",
    )
    await written(
        factory,
        guid="col1",
        source="de Volkskrant",
        title="Kerst",
        authors=[{"name": "Aaf Brandt Corstius"}],
        opinion="column",
    )
    # the outlet's own commentary (by its editor-in-chief) is no guest piece
    await written(
        factory,
        guid="com1",
        source="AD",
        title="Trap er niet in",
        authors=[{"name": "Hans Nijenhuis"}],
        url="https://www.ad.nl/commentaar/trap-er-niet-in~a1/",
    )
    await written(
        factory,
        guid="sp1",
        source="NOS",
        title="Ajax wint",
        authors=[{"name": "Jan Sportman", "role": "verslaggever"}],
        event_type="sports",
    )
    await env["service"].triage()
    found = await rows(factory)
    guest = found["person:karin-de-wit"]
    assert guest.role_category == "onbekend"
    assert guest.role_label == "schrijver van een opiniestuk in Trouw"
    # a guest writer is no journalist of the outlet, but has a public voice: on request
    assert guest.prominence["decision"] == prio.ON_REQUEST
    assert guest.prominence["context"]["schrijver"]["opinie"] is True
    assert guest.prominence["context"]["rolzinnen"][0].startswith(
        "Karin de Wit: schrijver van het opiniestuk 'Laat de boeren met rust' (Trouw"
    )
    column = found["person:aaf-brandt-corstius"]
    assert column.role_category == "journalist"
    assert column.role_label == "columnist (de Volkskrant)"
    commentary = found["person:hans-nijenhuis"]
    assert commentary.role_category == "journalist"
    assert commentary.role_label == "commentator (AD)"
    assert commentary.prominence["context"]["schrijver"]["opinie"] is False
    sport = found["person:jan-sportman"]
    assert sport.prominence["decision"] == prio.ON_REQUEST
    assert sport.prominence["on_request_reason"] == prio.ONLY_SPORT


@pytest.mark.asyncio
async def test_a_writer_the_news_also_names_keeps_the_mention_role(tmp_path: Path) -> None:
    env = await make_env(tmp_path)
    factory = env["factory"]
    # "Anouk Verbeek" is the wethouder of the seeded news; a namesake writes for the AD
    await written(
        factory,
        guid="ad2",
        source="AD",
        title="Verkeer vast op de A20",
        authors=[{"name": "Anouk Verbeek"}],
    )
    await env["service"].triage()
    row = (await rows(factory))["person:anouk-verbeek"]
    assert row.role_category == "politicus"
    assert "schrijver" not in row.prominence["context"]
    assert row.prominence["context"]["rolzinnen"][-1] == (
        "Iemand met deze naam schrijft ook voor AD ('Verkeer vast op de A20', 2026-09-29)"
    )


async def named_in(factory, article_id: int, name: str, outlet: str) -> None:
    """The entities of the article's news item name ``name`` (read from the article's text)."""

    async with factory() as session:
        link = (
            await session.execute(select(EventArticle).where(EventArticle.article_id == article_id))
        ).scalar_one()
        event = await session.get(Event, link.event_id)
        session.add(
            EventEntity(
                event_id=event.id,
                entity_key=f"person:{slugify(name)}",
                name=name,
                kind="person",
                aliases=[slugify(name)],
                mention_count=1,
                article_count=1,
                outlet_counts={outlet: 1},
                article_ids=[article_id],
                salience=0.05,
                event_slug=event.slug,
                event_title=event.title,
                event_type=event.event_type,
                event_last_updated_at=UPDATED,
            )
        )
        await session.commit()


@pytest.mark.asyncio
async def test_a_writer_named_only_by_his_own_name_line_is_the_writer(tmp_path: Path) -> None:
    env = await make_env(tmp_path)
    factory = env["factory"]
    # the paper's line under the piece ("Jeroen Visser is verslaggever van de Volkskrant") is
    # read as a name in the news: no role, so he waited instead of going to the agent
    article_id = await written(
        factory,
        guid="vk1",
        source="de Volkskrant",
        title="Amsterdamse iepen op proef",
        authors=[{"name": "Jeroen Visser"}],
    )
    await named_in(factory, article_id, "Jeroen Visser", "de Volkskrant")
    await env["service"].triage()
    row = (await rows(factory))["person:jeroen-visser"]
    assert row.role_category == "journalist"
    assert row.role_label == "schrijft voor de Volkskrant"
    assert row.prominence["decision"] == prio.RESEARCH
    assert row.prominence["context"]["schrijver"]["medium"] == "de Volkskrant"
    assert doel_payload(row)["context"]["schrijver"]["medium"] == "de Volkskrant"


def test_own_name_line_is_his_own_outlet_and_no_other_role() -> None:
    def piece(article_id: int, outlet: str) -> WrittenArticle:
        return WrittenArticle(
            article_id=article_id,
            outlet=outlet,
            title="Kop",
            url=None,
            published_at=UPDATED,
            fetched_at=UPDATED,
            role=None,
            author_page=None,
            opinion=None,
            event_id=1,
            event_slug=None,
            event_title=None,
            event_type=None,
            event_last_updated_at=UPDATED,
        )

    writer = Writer(key="person:jan-de-vries", name="Jan de Vries", articles=[piece(7, "Trouw")])

    def own(outlets: set[str], category: str, has_role: bool) -> bool:
        return own_name_line(writer, outlets=outlets, category=category, has_role=has_role)

    assert own({"Trouw"}, "onbekend", False)
    assert own({"Trouw"}, "journalist", True)  # "Trouw-verslaggever Jan de Vries"
    assert not own({"Trouw", "AD"}, "onbekend", False)  # another paper names a Jan de Vries
    assert not own({"Trouw"}, "politicus", True)  # a role of his own: that role stays
    assert not own({"Trouw"}, "onbekend", True)  # an artist or athlete without a place
    assert not own(set(), "onbekend", False)


@pytest.mark.asyncio
async def test_writer_is_linked_only_with_a_tie_to_his_outlet(tmp_path: Path) -> None:
    env = await make_env(tmp_path)
    add_pm_people(env["settings"].propaganda_db_path)
    index = PmCoverageIndex.load(env["settings"].propaganda_db_path)
    assert index.lookup_writer("Boris van der Spek", ["NOS"]).id == 40
    # a namesake: no tie with the outlet and no journalist's role
    assert index.lookup_writer("Jan de Vries", ["NOS"]) is None
    # the exact full name and a journalist's role, without a tie
    assert index.lookup_writer("Ilse Brandemann", ["Nederlands Dagblad"]).id == 42
    assert index.lookup_writer("Brandemann", ["Nederlands Dagblad"]) is None
    assert index.outlet_ids("AD") == {3}

    factory = env["factory"]
    await written(
        factory,
        guid="nos3",
        source="NOS",
        title="Kop",
        authors=[{"name": "Boris van der Spek", "role": NOS_ROLE}],
    )
    await written(factory, guid="ad3", source="AD", title="Kop", authors=[{"name": "Jan de Vries"}])
    await env["service"].triage()
    found = await rows(factory)
    assert found["person:boris-van-der-spek"].pm_entity_id == 40
    assert found["person:jan-de-vries"].pm_entity_id is None


@pytest.mark.asyncio
async def test_a_tapped_writer_of_older_news_is_assessed(tmp_path: Path) -> None:
    env = await make_env(tmp_path)
    factory = env["factory"]
    await written(
        factory,
        guid="old1",
        source="NOS",
        title="Oud stuk",
        authors=[{"name": "Daniël Kooij-de Vries", "role": "redacteur Binnenland"}],
        fetched_at=NOW - timedelta(days=60),
    )
    await env["service"].triage()
    assert "person:daniel-kooij-de-vries" not in await rows(factory)  # outside the window

    await request(factory, "person:daniel-kooij-de-vries", "Daniël Kooij-de Vries")
    await env["service"].triage()
    row = (await rows(factory))["person:daniel-kooij-de-vries"]
    assert row.status_reason != NOT_IN_NEWS
    assert row.status == "nieuw"
    assert row.role_label == "redacteur Binnenland (NOS)"

    # the admin's trigger finds a writer too
    result = await env["service"].research_key("person:daniel-kooij-de-vries")
    assert result["found"] and result["enqueue"]["queued"] == 1
    sent = env["client"].calls[-1][0]
    assert sent["context"]["schrijver"]["medium"] == "NOS"


@pytest.mark.asyncio
async def test_a_researched_writer_is_asked_again_after_a_quarter(tmp_path: Path) -> None:
    env = await make_env(tmp_path)
    factory = env["factory"]
    await written(
        factory,
        guid="nos4",
        source="NOS",
        title="Kop",
        authors=[{"name": "Boris van der Spek", "role": NOS_ROLE}],
    )
    await env["service"].triage()
    async with factory() as session:
        row = await session.get(EntityResearch, "person:boris-van-der-spek")
        row.status, row.pm_degree = "klaar", 1
        row.researched_at = NOW - timedelta(days=40)  # past the cooldown of other names
        await session.commit()
    await env["service"].enqueue("person:boris-van-der-spek")
    assert not [c for c in env["client"].calls if c[0]["sleutel"] == "person:boris-van-der-spek"]

    async with factory() as session:
        row = await session.get(EntityResearch, "person:boris-van-der-spek")
        row.researched_at = NOW - timedelta(days=100)  # a quarter, and he wrote since
        await session.commit()
    await env["service"].enqueue("person:boris-van-der-spek")
    calls = [c for c in env["client"].calls if c[0]["sleutel"] == "person:boris-van-der-spek"]
    assert calls and calls[-1][1] is True  # asked again


@pytest.mark.asyncio
async def test_pen_names_desks_and_talk_shows_are_no_target(tmp_path: Path) -> None:
    env = await make_env(tmp_path)
    factory = env["factory"]
    await written(factory, guid="gs1", source="GeenStijl", title="Kop", authors=[{"name": "Zorro"}])
    await written(factory, guid="ad5", source="AD", title="Kop", author="Sportredactie")
    async with factory() as session:
        talk = (await session.execute(select(Article).where(Article.guid == "ad5"))).scalar_one()
        talk.source_metadata = {**talk.source_metadata, "media_type": "talkshow", "author": "X Y"}
        await session.commit()
    await env["service"].triage()
    found = await rows(factory)
    assert found["person:zorro"].status == "overgeslagen"  # one word: never researched
    assert "person:x-y" not in found and "person:sportredactie" not in found


async def test_writers_past_the_days_number_wait_for_the_other_names(tmp_path: Path) -> None:
    """A writer outranks a name of the news, so only the day's number of writers goes in turn;
    the others come after every other name and take the places that are left."""

    env = await make_env(tmp_path)
    service, factory, client = env["service"], env["factory"], env["client"]
    service.settings.entity_research_daily_targets = 50
    service.settings.entity_research_queue_size = 4
    service.settings.entity_research_daily_writers = 1
    for number, name in enumerate(["Boris van der Spek", "Tim Hartman", "Noor de Kort"]):
        await written(
            factory,
            guid=f"nos{number}",
            source="NOS",
            title=f"Stuk {number}",
            authors=[{"name": name, "role": "redacteur Online"}],
        )
    await service.triage()

    result = await service.enqueue()
    # by priority alone Boris and Noor went before Pomme, and NordVind stayed out
    assert [doel["sleutel"] for doel, _again in client.calls] == [
        "person:anouk-verbeek",
        "person:boris-van-der-spek",
        "person:pomme-rademaker",
        "org:nordvind",
    ]
    assert result["queued"] == 4 and result["skipped"] == {"budget_auto": 2}
    budget = (await service.status())["budget"]
    assert budget["writers_today"] == 1 and budget["writers_first"] == 1

    # a place no other name asks for goes to a writer
    service.settings.entity_research_queue_size = 5
    client.calls.clear()
    assert (await service.enqueue())["queued"] == 1
    assert client.calls[0][0]["sleutel"] == "person:noor-de-kort"


def test_a_tapped_writer_keeps_his_turn() -> None:
    def row(key: str, *, writer: bool, tapped: bool = False) -> Any:
        return SimpleNamespace(
            entity_key=key,
            last_requested_at=NOW if tapped else None,
            prominence={"context": {"schrijver": {"medium": "NOS"}}} if writer else {},
        )

    order = [
        row("tapped", writer=True, tapped=True),
        row("first", writer=True),
        row("second", writer=True),
        row("name", writer=False),
    ]
    in_turn = EntityResearchService._writers_in_turn([(False, item) for item in order], 1)
    assert [item.entity_key for _again, item in in_turn] == ["tapped", "first", "name", "second"]
    none = EntityResearchService._writers_in_turn([(False, item) for item in order], 0)
    assert [item.entity_key for _again, item in none] == ["tapped", "name", "first", "second"]
