# ruff: noqa: S101
"""Story 14.51: the analysis reads the government documents tied to the news, and redoes itself
once when such a document comes after it."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backend.app.core.config import Settings
from backend.app.db.models import (
    Article,
    DocumentReanalysis,
    DocumentText,
    Event,
    EventArticle,
    EventDocument,
    LLMInsight,
)
from backend.app.llm import prompt_builder
from backend.app.llm.prompt_builder import (
    DOCUMENT_NOTE,
    DOCUMENTS_IN_PROMPT,
    DocumentCapsule,
    PromptBuilder,
    _format_documents,
    _pick_documents,
)
from backend.tests.unit._exploration_fixtures import (
    make_session_factory,
    make_settings,
    real_module,
)

NOW = datetime.now(timezone.utc)
LETTER = "https://zoek.officielebekendmakingen.nl/kst-32317-1023.pdf"
QUESTIONS = "https://zoek.officielebekendmakingen.nl/kv-tk-2026Z1.html"
SEARCHED = "https://zoek.officielebekendmakingen.nl/kst-9-9.html"
RELEASE = "https://www.rijksoverheid.nl/actueel/nieuws/2026/11/10/brief"


def doc(kind: str, *, linked: int = 0, days: int = 0, text: str | None = None) -> DocumentCapsule:
    return DocumentCapsule(
        kind=kind,
        title=f"{kind} {linked} {days}",
        sender="Tweede Kamer",
        url=f"https://example.org/{kind}/{linked}/{days}",
        published_at=NOW - timedelta(days=days),
        text=text or f"Tekst van {kind} {linked} {days}.",
        linked_by=[f"Outlet {i}" for i in range(linked)],
    )


def test_pick_most_linked_then_kamervragen_then_newest() -> None:
    picked = _pick_documents(
        [
            doc("Motie", days=1),
            doc("Kamervragen", days=5),
            doc("Kamerbrief", linked=2, days=9),
            doc("Motie", days=0),
            doc("Uitspraak", days=0, text="  "),
        ]
    )

    assert [(d.kind, d.published_at.date()) for d in picked] == [
        ("Kamerbrief", (NOW - timedelta(days=9)).date()),
        ("Kamervragen", (NOW - timedelta(days=5)).date()),
        ("Motie", NOW.date()),
    ]
    assert len(picked) == DOCUMENTS_IN_PROMPT


def test_pick_one_document_per_text() -> None:
    same = "Dezelfde brief, op twee adressen gepubliceerd. " * 10
    picked = _pick_documents([doc("Kamerbrief", linked=1, text=same), doc("Stuk", text=same)])
    assert len(picked) == 1


def test_format_names_kind_sender_day_and_who_links() -> None:
    first = NOW - timedelta(days=2)
    law = DocumentCapsule(
        kind="Wetsartikel",
        title="Burgerlijk Wetboek Boek 7",
        sender="Wetten.nl",
        url="https://wetten.overheid.nl/jci1.3:c:BWBR0005290&artikel=660",
        published_at=None,
        text="Artikel 660 De werknemer is verplicht zich te houden aan de voorschriften.",
        linked_by=["NU.nl"],
    )
    questions = DocumentCapsule(
        kind="Kamervragen",
        title="Vragen over voedselhulp in Gaza",
        sender="Teunissen (PvdD)",
        url=QUESTIONS,
        published_at=NOW,
        text="Vraag 1 Bent u bekend met het bericht? " * 80,
        cites=["AD"],
    )
    letter = DocumentCapsule(
        kind="Kamerbrief",
        title="Verslag JBZ-Raad",
        sender=None,
        publisher="Tweede Kamer",
        url=LETTER,
        published_at=NOW - timedelta(days=30),
        text="De minister schrijft dat de Raad akkoord ging.",
        linked_by=["AD", "NOS"],
    )

    block = _format_documents([letter, questions, law], first)

    assert block.startswith(DOCUMENT_NOTE)
    # The Kamer publishes the letter; it did not write it
    assert 'Kamerbrief: "Verslag JBZ-Raad"' in block
    assert "   Gepubliceerd door: Tweede Kamer" in block
    assert "(vóór het eerste artikel)" in block and "(na het eerste artikel)" in block
    assert "   Gelinkt door: AD, NOS" in block
    assert 'Kamervragen van Teunissen (PvdD): "Vragen over voedselhulp in Gaza"' in block
    assert "   Noemt het artikel van: AD" in block
    assert "   Tekst (ingekort):" in block and "[…]" in block
    assert 'Wetsartikel uit "Burgerlijk Wetboek Boek 7"' in block
    assert "   Datum: onbekend" in block
    assert _format_documents([], first) == ""


async def _seed_event(
    factory, slug: str = "jbz", *, first_seen_ago: timedelta = timedelta(hours=10)
) -> int:
    async with factory() as session:
        event = Event(
            slug=slug,
            title="JBZ-Raad",
            first_seen_at=NOW - first_seen_ago,
            last_updated_at=NOW,
            article_count=2,
        )
        session.add(event)
        await session.flush()
        for idx, outlet in enumerate(("AD", "NOS"), start=1):
            article = Article(
                guid=f"{slug}-{idx}",
                url=f"https://example.com/{slug}-{idx}",
                title=f"Akkoord in Brussel {idx}",
                content="De ministers van Justitie bereikten een akkoord over asiel.",
                source_name=outlet,
                source_metadata={"spectrum": "mainstream", "links": [LETTER]},
                published_at=NOW - timedelta(hours=idx),
                fetched_at=NOW - timedelta(hours=idx),
            )
            session.add(article)
            await session.flush()
            session.add(
                EventArticle(event_id=event.id, article_id=article.id, similarity_score=0.9)
            )
        for source, term, url, doc_type in (
            ("officielebekendmakingen", "", LETTER, "Kamerbrief"),
            ("kamervragen", "", QUESTIONS, "Kamervragen"),
            ("officielebekendmakingen", "asiel", SEARCHED, "Motie"),
            ("link", "", RELEASE, None),
        ):
            session.add(
                EventDocument(
                    event_id=event.id,
                    term=term,
                    source=source,
                    doc_type=doc_type,
                    title=f"Titel {url[-12:]}",
                    url=url,
                    published_at=NOW - timedelta(days=3),
                    location="Tweede Kamer",
                    details=(
                        {"askers": "Teunissen (PvdD)", "cites": [{"outlet": "AD", "article_id": 1}]}
                        if source == "kamervragen"
                        else None
                    ),
                )
            )
        for url in (LETTER, QUESTIONS, SEARCHED, RELEASE):
            if await session.get(DocumentText, url) is None:
                session.add(DocumentText(url=url, status="ok", text=f"De tekst van {url}."))
        await session.commit()
        return event.id


async def _file_template(key: str, fallback: str) -> str:
    return fallback


@pytest.mark.asyncio
async def test_the_analysis_reads_the_documents_only_with_the_switch(monkeypatch) -> None:
    factory, engine = await make_session_factory()
    event_id = await _seed_event(factory)
    monkeypatch.setattr(prompt_builder, "_get_prompt_from_db", _file_template)
    builder = PromptBuilder(session_factory=factory, settings=Settings())

    async def off() -> bool:
        return False

    async def on() -> bool:
        return True

    monkeypatch.setattr(prompt_builder, "documents_on", off)
    without = await builder.build_factual_prompt_package(event_id)
    monkeypatch.setattr(prompt_builder, "documents_on", on)
    factual = await builder.build_factual_prompt_package(event_id)
    critical = await builder.build_critical_prompt_package(event_id, "Samenvatting.")

    assert DOCUMENT_NOTE not in without.prompt and without.document_urls == []
    for package in (factual, critical):
        assert DOCUMENT_NOTE in package.prompt
        # The letter both outlets link to first, then the Kamervragen, then the other linked page;
        # never a document found with a search term
        assert package.document_urls == [LETTER, QUESTIONS, RELEASE]
        assert f"De tekst van {SEARCHED}" not in package.prompt
        assert "   Gelinkt door: AD, NOS" in package.prompt
        assert "   Gepubliceerd door: Tweede Kamer" in package.prompt
        assert "van Tweede Kamer:" not in package.prompt
        assert 'Kamervragen van Teunissen (PvdD): "Titel' in package.prompt
    await engine.dispose()


def make_service(factory, **settings):
    module = real_module("backend.app.services.insight_service")
    return module, module.InsightService(
        session_factory=factory,
        prompt_builder=SimpleNamespace(),
        client=SimpleNamespace(provider="stub"),
        settings=make_settings(mistral_api_key="test", **settings),
    )


async def _analyse(factory, event_id: int, *, ago: timedelta, read: list[str]) -> None:
    async with factory() as session:
        session.add(
            LLMInsight(
                event_id=event_id,
                provider="claude-code",
                model="claude-code:haiku",
                prompt_metadata={"selected_article_ids": [], "document_urls": read},
                timeline=[],
                clusters=[],
                contradictions=[],
                fallacies=[],
                raw_response="{}",
                generated_at=NOW - ago,
            )
        )
        await session.commit()


async def _switch(module, monkeypatch, value: bool) -> None:
    async def flag() -> bool:
        return value

    monkeypatch.setattr(module, "documents_on", flag)


@pytest.mark.asyncio
async def test_an_unread_document_starts_one_more_analysis(monkeypatch) -> None:
    factory, engine = await make_session_factory()
    event_id = await _seed_event(factory)
    await _analyse(factory, event_id, ago=timedelta(hours=1), read=[LETTER])
    module, service = make_service(factory)

    await _switch(module, monkeypatch, False)
    assert await service._events_with_unread_documents(limit=10) == []
    await _switch(module, monkeypatch, True)
    assert await service._events_with_unread_documents(limit=10) == [event_id]

    # Once per item
    await service._mark_document_reanalysis(event_id)
    assert await service._events_with_unread_documents(limit=10) == []
    await engine.dispose()


@pytest.mark.asyncio
async def test_no_extra_analysis_when_read_young_old_or_over_the_day(monkeypatch) -> None:
    factory, engine = await make_session_factory()
    read_all = await _seed_event(factory)
    await _analyse(factory, read_all, ago=timedelta(hours=1), read=[LETTER, QUESTIONS, RELEASE])
    fresh = await _seed_event(factory, "fresh")
    await _analyse(factory, fresh, ago=timedelta(minutes=10), read=[])
    old_news = await _seed_event(factory, "old", first_seen_ago=timedelta(hours=80))
    await _analyse(factory, old_news, ago=timedelta(hours=1), read=[])
    module, service = make_service(factory)
    await _switch(module, monkeypatch, True)

    assert await service._events_with_unread_documents(limit=10) == []

    waiting = await _seed_event(factory, "waiting")
    await _analyse(factory, waiting, ago=timedelta(hours=1), read=[])
    module, capped = make_service(factory, document_reanalyse_daily=1)
    async with factory() as session:
        session.add(DocumentReanalysis(event_id=read_all, reanalysed_at=NOW - timedelta(hours=2)))
        await session.commit()
    assert await capped._events_with_unread_documents(limit=10) == []
    assert await service._events_with_unread_documents(limit=10) == [waiting]
    await engine.dispose()


@pytest.mark.asyncio
async def test_backfill_marks_the_extra_analysis(monkeypatch) -> None:
    factory, engine = await make_session_factory()
    event_id = await _seed_event(factory)
    await _analyse(factory, event_id, ago=timedelta(hours=1), read=[])
    module, service = make_service(factory)
    await _switch(module, monkeypatch, True)
    done: list[int] = []

    async def generate(event_id: int, **kwargs) -> None:
        done.append(event_id)

    async def none(**kwargs) -> list[int]:
        return []

    service.generate_for_event = generate
    service._events_missing_dutch_outlets = none

    stats = await service.backfill_missing_insights(limit=5)

    assert done == [event_id] and stats["events_documents"] == 1
    async with factory() as session:
        assert await session.get(DocumentReanalysis, event_id) is not None
    assert await service._events_with_unread_documents(limit=5) == []
    await engine.dispose()


LETTERHEAD = "Rijnstraat 50 Den Haag Postbus 16375 www.rijksoverheid.nl"


def _long_letter() -> str:
    """A Kamerbrief whose passage about the news stands far from its start."""
    filler = [
        f"Hoofdstuk {n} gaat over de regionale omroepen, de lokale omroepen en de journalistieke "
        f"fondsen, en over mediawijsheid in het onderwijs en de veiligheid van journalisten."
        for n in range(1, 30)
    ]
    news = (
        "Over de motie van het lid Van der Plas over een overheadnorm: ik kies bewust voor een "
        "benchmark en geen harde bovengrens voor de overhead van de NPO."
    )
    lines = ["De voorzitter van de Tweede Kamer", LETTERHEAD]
    for index, line in enumerate(filler):
        lines.append(line)
        if index % 8 == 0:
            lines.append(LETTERHEAD)  # every page
        if index == 22:
            lines.append(news)
    return "\n".join(lines)


def _article(title: str, content: str) -> Article:
    return Article(title=title, content=content, source_name="NieuwRechts", is_international=False)


def test_a_long_document_gives_the_passage_about_the_news() -> None:
    text = _long_letter()
    terms = prompt_builder.news_terms(
        [
            _article(
                "Letschert weigert koppeling NPO-overhead aan bezuiniging",
                "De minister kiest voor een benchmark en niet voor een overheadnorm.",
            )
        ]
    )

    passage, clipped = prompt_builder.document_passage(text, terms)

    assert clipped and len(passage) <= prompt_builder.DOCUMENT_TEXT_CHARS
    assert "ik kies bewust voor een benchmark" in passage
    assert LETTERHEAD not in passage
    assert passage.startswith("[…]")


def test_a_short_document_stays_whole_and_without_shared_words_its_start() -> None:
    motion = "MOTIE VAN HET LID WILDERS\nDe Kamer,\nzegt het vertrouwen in het kabinet op."
    assert prompt_builder.document_passage(motion, {}) == (" ".join(motion.split()), False)

    passage, clipped = prompt_builder.document_passage(_long_letter(), {"kernenergie": 3})
    assert clipped and passage.startswith("De voorzitter van de Tweede Kamer")
    assert passage.endswith("[…]")


def test_a_document_has_its_dutch_date() -> None:
    """The Tweede Kamer stores a letter of 16 November as 15 November 23:00 UTC."""
    letter = DocumentCapsule(
        kind="Brief regering",
        title="Voortgang aanpak overlastgevende asielzoekers",
        sender="Tweede Kamer",
        url=LETTER,
        published_at=datetime(2026, 11, 15, 23, 0, tzinfo=timezone.utc),
        text="De motie van het lid Van der Plas verzoekt te onderzoeken of COA-terreinen ...",
    )
    first_article = datetime(2026, 11, 16, 8, 0, tzinfo=timezone.utc)

    block = _format_documents([letter], first_article)

    assert "   Datum: 2026-11-16 (op de dag van het eerste artikel)" in block
