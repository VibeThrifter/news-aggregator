# ruff: noqa: S101, E501
"""Story 14.51: the texts of the government documents the analysis reads."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

import httpx
import pytest

from backend.app.db.models import DocumentText, Event, EventDocument
from backend.app.services import document_texts as dt
from backend.tests.unit._exploration_fixtures import make_session_factory

NOW = datetime.now(timezone.utc)

KAMERVRAGEN_XML = """﻿<?xml version="1.0" encoding="utf-8"?>
<officiele-publicatie>
  <metadata><meta name="DC.identifier" content="kv-tk-2026Z22687"/></metadata>
  <kamervragen>
    <kamervraagkop><tekstregel inhoud="documenttype">Kamervragen</tekstregel></kamervraagkop>
    <kamervraagnummer>2026Z22687</kamervraagnummer>
    <kamervraagomschrijving type="vraag">Vragen van het lid <naam><achternaam>Teunissen</achternaam></naam>
      (PvdD) over <kamervraagonderwerp>voedselhulp in Gaza</kamervraagonderwerp>.</kamervraagomschrijving>
    <vraag>
      <nr status="officieel">Vraag 1</nr>
      <al>Bent u bekend met het bericht<noot><al>Zie AD, 19 oktober.</al></noot> over de noodhulp?</al>
    </vraag>
    <vraag><nr>Vraag 2</nr><al>Wat doet u om dit te voorkomen?</al></vraag>
  </kamervragen>
</officiele-publicatie>
""".encode()

RULING_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<open-rechtspraak>
  <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:dcterms="http://purl.org/dc/terms/">
    <rdf:Description>
      <dcterms:identifier>ECLI:NL:RBDHA:2026:31915</dcterms:identifier>
      <dcterms:creator>Rechtbank Den Haag</dcterms:creator>
    </rdf:Description>
  </rdf:RDF>
  <inhoudsindicatie xmlns="http://www.rechtspraak.nl/schema/rechtspraak-1.0">
    <para>Vordering wedertewerkstelling in kort geding afgewezen.</para>
  </inhoudsindicatie>
  <uitspraak xmlns="http://www.rechtspraak.nl/schema/rechtspraak-1.0">
    <section role="overwegingen"><para>De kantonrechter overweegt lang en breed.</para></section>
    <section role="beslissing"><title>De beslissing</title><para>De kantonrechter wijst de vorderingen af.</para></section>
  </uitspraak>
</open-rechtspraak>
"""

LAW_PAGE = """<html><body>
<div class="artikel" id="Boek7_Artikel659"><h4>Artikel 659</h4><p>Oud artikel.</p></div>
<div class="artikel" id="Boek7_Artikel660">
  <div class="article__header--law artikel"><h4 id="C1">Artikel 660 </h4>
  <ul role="list" aria-label="Lijst met mogelijke acties voor Artikel 660 ."><li>Toon relaties in LiDO</li></ul></div>
  <p>De werknemer is verplicht zich te houden aan de voorschriften &amp; aanwijzingen.</p>
</div>
<div class="artikel" id="Boek7_Artikel661"><h4>Artikel 661</h4><p>Volgend artikel.</p></div>
</body></html>"""

ARTICLE_PAGE = (
    "<html><head><title>Kabinet grijpt in | Rijksoverheid.nl</title></head><body>"
    "<nav>Menu Home Onderwerpen</nav><main><article><h1>Kabinet grijpt in bij dierenartskosten</h1>"
    + "".join(
        f"<p>Het kabinet neemt maatregel {i} om huisdiereigenaren beter te beschermen tegen hoge "
        "kosten bij de dierenarts, zo schrijft de minister in een brief aan de Kamer.</p>"
        for i in range(6)
    )
    + "</article></main><footer>Contact</footer></body></html>"
)


def test_publication_text_leaves_out_head_number_and_notes() -> None:
    text = dt.ob_text(KAMERVRAGEN_XML)

    assert text.splitlines()[0] == "Vragen van het lid Teunissen (PvdD) over voedselhulp in Gaza."
    assert "Vraag 1\nBent u bekend met het bericht over de noodhulp?" in text
    assert "Vraag 2\nWat doet u om dit te voorkomen?" in text
    assert "Zie AD" not in text and "2026Z22687" not in text and "documenttype" not in text


def test_identifier_keeps_its_case_and_ignores_the_file_type() -> None:
    assert dt.ob_identifier_of("https://zoek.officielebekendmakingen.nl/kst-36800-XV-23.pdf") == (
        "kst-36800-XV-23"
    )
    assert dt.ob_identifier_of("https://zoek.officielebekendmakingen.nl/kv-tk-2026Z22687.html") == (
        "kv-tk-2026Z22687"
    )
    assert dt.ob_identifier_of("https://www.rijksoverheid.nl/kst-36800-23") is None


def test_ruling_gives_summary_decision_and_court() -> None:
    result = dt.ruling_text(RULING_XML)

    assert result.status == dt.STATUS_OK
    assert result.kind == "Uitspraak" and result.sender == "Rechtbank Den Haag"
    assert result.text == (
        "Inhoudsindicatie: Vordering wedertewerkstelling in kort geding afgewezen.\n"
        "Beslissing: De beslissing\nDe kantonrechter wijst de vorderingen af."
    )
    assert "lang en breed" not in result.text


def test_ecli_from_an_encoded_link() -> None:
    url = "https://uitspraken.rechtspraak.nl/details?id=ECLI%3ANL%3ARBDHA%3A2026%3A31915"
    assert dt.ecli_of(url) == "ECLI:NL:RBDHA:2026:31915"
    assert dt.ecli_of("https://www.rechtspraak.nl/Organisatie-en-contact/nieuws") is None


def test_law_article_is_only_the_article_the_link_names() -> None:
    text = dt.law_article_text(LAW_PAGE, "Boek7_Artikel660")

    assert text == (
        "Artikel 660\nDe werknemer is verplicht zich te houden aan de voorschriften & aanwijzingen."
    )
    assert dt.law_article_text(LAW_PAGE, "Boek7_Artikel999") == ""
    assert dt.law_article_text(LAW_PAGE, "") == ""


def test_page_text_needs_text_of_its_own() -> None:
    assert "maatregel 3" in dt.page_text(ARTICLE_PAGE)
    assert dt.page_text("<html><body><p>Cookies accepteren?</p></body></html>") == ""


def _transport(routes: dict[str, httpx.Response]) -> httpx.MockTransport:
    """The first route whose text stands in the (decoded) address answers."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = unquote(str(request.url))
        seen.append(url)
        for needle, response in routes.items():
            if needle in url:
                return response
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    transport.seen = seen  # type: ignore[attr-defined]
    return transport


@pytest.mark.asyncio
async def test_read_document_per_kind() -> None:
    odata = {
        "value": [
            {
                "DocumentNummer": "2026D40804",
                "Volgnummer": 1023,
                "Kamerstukdossier": [{"Nummer": 32317, "Toevoeging": None}],
            }
        ]
    }
    attachment = {
        "value": [{"DocumentNummer": "2026D57880", "Volgnummer": -1, "Kamerstukdossier": []}]
    }
    xml = {"content-type": "text/xml"}
    transport = _transport(
        {
            "officielebekendmakingen.nl/kv-tk-2026Z22687.xml": httpx.Response(
                200, content=KAMERVRAGEN_XML, headers=xml
            ),
            "officielebekendmakingen.nl/kst-32317-1023.xml": httpx.Response(
                200, content=KAMERVRAGEN_XML, headers=xml
            ),
            "'2026D40804'": httpx.Response(200, json=odata),
            "'2026D57880'": httpx.Response(200, json=attachment),
            "data.rechtspraak.nl/uitspraken/content?id=ECLI:NL:RBDHA:2026:31915": httpx.Response(
                200, content=RULING_XML
            ),
            "https://www.rijksoverheid.nl/actueel/nieuws/2026/06/17/kabinet": httpx.Response(
                200, text=ARTICLE_PAGE, headers={"content-type": "text/html"}
            ),
            "https://www.rijksoverheid.nl/documenten/rapport.pdf": httpx.Response(
                200, content=b"%PDF", headers={"content-type": "application/pdf"}
            ),
            "https://www.cbs.nl/kapot": httpx.Response(503),
        }
    )
    async with httpx.AsyncClient(transport=transport) as client:
        kamervragen = await dt.read_document(
            client, "https://zoek.officielebekendmakingen.nl/kv-tk-2026Z22687.html"
        )
        letter = await dt.read_document(
            client, "https://www.tweedekamer.nl/downloads/document?id=2026D40804"
        )
        bijlage = await dt.read_document(
            client, "https://www.tweedekamer.nl/downloads/document?id=2026D57880"
        )
        ruling = await dt.read_document(
            client, "https://uitspraken.rechtspraak.nl/details?id=ECLI%3ANL%3ARBDHA%3A2026%3A31915"
        )
        page = await dt.read_document(
            client, "https://www.rijksoverheid.nl/actueel/nieuws/2026/06/17/kabinet"
        )
        pdf = await dt.read_document(client, "https://www.rijksoverheid.nl/documenten/rapport.pdf")
        whole_law = await dt.read_document(client, "https://wetten.overheid.nl/BWBR0010424")
        elsewhere = await dt.read_document(client, "https://www.nos.nl/artikel/123")
        down = await dt.read_document(client, "https://www.cbs.nl/kapot")

    assert kamervragen.status == dt.STATUS_OK and "Vraag 1" in kamervragen.text
    assert letter.status == dt.STATUS_OK
    assert bijlage.status == dt.STATUS_NONE
    assert ruling.status == dt.STATUS_OK and ruling.sender == "Rechtbank Den Haag"
    assert page.status == dt.STATUS_OK and "dierenartskosten" in page.text
    assert pdf.status == dt.STATUS_NONE
    assert whole_law.status == dt.STATUS_NONE and elsewhere.status == dt.STATUS_NONE
    assert down.status == dt.STATUS_FAILED
    # A whole law and a page outside the public bodies are never fetched
    assert not any("wetten.overheid.nl" in url or "nos.nl" in url for url in transport.seen)


@pytest.mark.asyncio
async def test_a_redirect_outside_the_public_sites_is_not_read() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.rijksoverheid.nl":
            return httpx.Response(302, headers={"location": "https://example.com/elders"})
        return httpx.Response(200, text=ARTICLE_PAGE, headers={"content-type": "text/html"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await dt.read_document(client, "https://www.rijksoverheid.nl/actueel/nieuws/weg")

    assert result.status == dt.STATUS_FAILED


async def _seed(factory) -> int:
    async with factory() as session:
        event = Event(
            slug="dierenarts",
            title="Dierenarts",
            first_seen_at=NOW,
            last_updated_at=NOW,
            article_count=1,
        )
        session.add(event)
        await session.flush()
        rows = [
            ("link", "", "https://www.rijksoverheid.nl/actueel/nieuws/a"),
            ("officielebekendmakingen", "", "https://zoek.officielebekendmakingen.nl/kst-1-2.html"),
            ("kamervragen", "", "https://zoek.officielebekendmakingen.nl/kv-tk-2026Z1.html"),
            # Found with a search term: not tied to the news for sure
            (
                "officielebekendmakingen",
                "dierenarts",
                "https://zoek.officielebekendmakingen.nl/kst-9-9.html",
            ),
            ("openbesluitvorming", "dierenarts", "https://example.com/raad"),
            ("persbericht", "", "https://www.rijksoverheid.nl/actueel/nieuws/b"),
        ]
        for source, term, url in rows:
            session.add(
                EventDocument(
                    event_id=event.id,
                    term=term,
                    source=source,
                    title=url,
                    url=url,
                    published_at=NOW,
                )
            )
        await session.commit()
        return event.id


@pytest.mark.asyncio
async def test_pending_takes_only_documents_tied_to_the_news() -> None:
    factory, engine = await make_session_factory()
    await _seed(factory)

    pending = await dt.DocumentTextService(session_factory=factory).pending(10)

    assert sorted(pending) == [
        "https://www.rijksoverheid.nl/actueel/nieuws/a",
        "https://zoek.officielebekendmakingen.nl/kst-1-2.html",
        "https://zoek.officielebekendmakingen.nl/kv-tk-2026Z1.html",
    ]
    await engine.dispose()


@pytest.mark.asyncio
async def test_failed_reads_are_tried_again_later_a_few_times() -> None:
    factory, engine = await make_session_factory()
    await _seed(factory)
    async with factory() as session:
        session.add_all(
            [
                DocumentText(
                    url="https://www.rijksoverheid.nl/actueel/nieuws/a",
                    status="failed",
                    attempts=1,
                    read_at=NOW - timedelta(hours=7),
                ),
                DocumentText(
                    url="https://zoek.officielebekendmakingen.nl/kst-1-2.html",
                    status="failed",
                    attempts=1,
                    read_at=NOW - timedelta(hours=1),
                ),
                DocumentText(
                    url="https://zoek.officielebekendmakingen.nl/kv-tk-2026Z1.html",
                    status="failed",
                    attempts=dt.MAX_ATTEMPTS,
                    read_at=NOW - timedelta(days=2),
                ),
            ]
        )
        await session.commit()

    pending = await dt.DocumentTextService(session_factory=factory).pending(10)

    assert pending == ["https://www.rijksoverheid.nl/actueel/nieuws/a"]
    await engine.dispose()


@pytest.mark.asyncio
async def test_run_stores_what_it_read(monkeypatch: pytest.MonkeyPatch) -> None:
    factory, engine = await make_session_factory()
    event_id = await _seed(factory)
    monkeypatch.setattr(dt, "PAUSE_SECONDS", 0)

    async def fake_read(client, url):
        if "kv-tk" in url:
            return dt.ReadText(dt.STATUS_OK, "Vraag 1 Bent u bekend met het bericht?")
        if "kst-1-2" in url:
            return dt.ReadText(dt.STATUS_FAILED)
        return dt.ReadText(dt.STATUS_NONE)

    monkeypatch.setattr(dt, "read_document", fake_read)
    async with httpx.AsyncClient() as client:
        stats = await dt.DocumentTextService(session_factory=factory, client=client).run(
            event_ids=[event_id]
        )
        again = await dt.DocumentTextService(session_factory=factory, client=client).run()

    assert stats["read"] == 3 and stats["ok"] == 1 and stats["none"] == 1 and stats["failed"] == 1
    assert again["read"] == 0
    async with factory() as session:
        row = await session.get(
            DocumentText, "https://zoek.officielebekendmakingen.nl/kv-tk-2026Z1.html"
        )
    assert row.status == "ok" and row.text.startswith("Vraag 1")
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_kamer_letter_without_publication_is_read_from_its_pdf(monkeypatch) -> None:
    """Letters of 16 November were not on officielebekendmakingen.nl three weeks later."""
    odata = {
        "value": [
            {
                "Id": "7f1f2486",
                "DocumentNummer": "2026D58131",
                "Volgnummer": 3701,
                "Kamerstukdossier": [{"Nummer": 19637, "Toevoeging": None}],
            }
        ]
    }
    pdf = {"content-type": "application/pdf"}
    transport = _transport(
        {
            "'2026D58131'": httpx.Response(200, json=odata),
            "Document(7f1f2486)/resource": httpx.Response(200, content=b"%PDF-1.7", headers=pdf),
            "dossier/blg-1240015.pdf": httpx.Response(
                200, content=b"%PDF-1.7", headers=pdf
            ),
        }
    )
    monkeypatch.setattr(dt, "pdf_text", lambda data: "BRIEF VAN DE MINISTER VAN ASIEL EN MIGRATIE")
    async with httpx.AsyncClient(transport=transport) as client:
        letter = await dt.read_document(
            client, "https://www.tweedekamer.nl/downloads/document?id=2026D58131"
        )
        attachment = await dt.read_document(
            client, "https://zoek.officielebekendmakingen.nl/dossier/blg-1240015.pdf"
        )

    assert letter.status == dt.STATUS_OK and letter.text.startswith("BRIEF VAN DE MINISTER")
    assert attachment.status == dt.STATUS_OK
    # It asked the publication first, then the pdf
    assert any("kst-19637-3701.xml" in url for url in transport.seen)


def test_pdf_text_of_a_broken_file_is_empty() -> None:
    assert dt.pdf_text(b"not a pdf") == ""


def _docx(*paragraphs: str) -> bytes:
    import io
    import zipfile

    body = "".join(
        f'<w:p><w:r><w:t>{text[:10]}</w:t></w:r><w:r><w:t xml:space="preserve">{text[10:]}</w:t></w:r></w:p>'
        for text in paragraphs
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()


def test_word_file_gives_its_paragraphs() -> None:
    data = _docx("Geachte voorzitter,", "Hierbij informeer ik uw Kamer over de voortgang.")

    assert dt.file_text(data) == (
        "Geachte voorzitter,\nHierbij informeer ik uw Kamer over de voortgang."
    )
    assert dt.file_text(b"PK not a zip") == "" and dt.file_text(b"<html>") == ""


@pytest.mark.asyncio
async def test_a_bare_cover_letter_has_no_text_for_the_analysis(monkeypatch) -> None:
    async def cover(client, url):
        return dt.ReadText(
            dt.STATUS_OK,
            "Geachte voorzitter,\nHierbij bied ik u, mede namens de minister-president, de "
            "geannoteerde agenda aan voor de buitengewone Europese Raad.",
        )

    monkeypatch.setattr(dt, "_read_document", cover)
    assert (await dt.read_document(None, "https://www.tweedekamer.nl/x")).status == dt.STATUS_NONE
