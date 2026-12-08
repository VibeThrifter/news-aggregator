"""Overheidsstukken in de analyse (Story 14.51): the text of the documents the analysis reads.

The analysis read the press releases of the news (Story 14.40), but of the other documents in
``event_documents`` only the Tijdlijn showed the title. This module reads, once, the text of the
documents that are tied to the news for sure:

- a document an article of the news links to (``source`` "link", or "officielebekendmakingen" with
  an empty ``term``): the journalist pointed to it (2026-12-07: 6 of 6 about the news);
- Kamervragen that cite an article of the news (``source`` "kamervragen", Story 14.33).

Documents found with a search term of the analysis are left out: about half were about the news
(10 of 19 on 2026-12-07), so they stay in the Tijdlijn until a check of their own passes.

Per kind:

- officielebekendmakingen.nl (Kamerstuk, Kamerbrief, motion, Kamervragen, answer, Staatsblad): the
  publication's XML, without its head, the dossier line and the notes;
- a document number of the Tweede Kamer: the same publication on officielebekendmakingen.nl when the
  Kamer's open data gives its dossier and number (a motion, a letter), else the Kamer's own pdf (an
  attachment, or a letter that is not on officielebekendmakingen.nl yet: on 2026-12-07 letters of
  16 November were not); the Kamer gives that file as a pdf or a Word file (.docx);
- a pdf or Word file of a public body: the text of a pdf's first ``PDF_PAGES`` pages (pypdf), the
  paragraphs of a Word file;
- a ruling (an ECLI on rechtspraak.nl): the open data of the Rechtspraak, its summary
  (inhoudsindicatie) and its decision (beslissing);
- wetten.overheid.nl: only the article the link points to; a link to a whole law gives no text;
- another page of a public body (``PUBLIC_SITES``): its text, read with trafilatura like articles.

Only hosts of ``PUBLIC_SITES`` and the open data services are fetched, also after a redirect. No
LLM. The table ``document_texts`` is local (migration 031). The switch ``documents_in_analysis`` in
Beheer decides whether the analysis reads them (``prompt_builder``); the texts are read either way.
"""

from __future__ import annotations

import asyncio
import html as html_lib
import io
import logging
import re
import time
import xml.etree.ElementTree as ET  # noqa: S405 - expat >= 2.4 resists entity expansion
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx
import structlog
import trafilatura
from pypdf import PdfReader
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import DocumentText, Event, EventDocument
from ..db.session import get_sessionmaker
from .background_sources import (
    OB_IDENTIFIER,
    OB_SOURCE,
    SOURCE_LINK,
    TK_ODATA_URL,
    host_of,
    public_body,
    tk_document_number,
)

logger = structlog.get_logger(__name__)
# pypdf warns about every odd object in a pdf
logging.getLogger("pypdf").setLevel(logging.ERROR)

SWITCH_KEY = "documents_in_analysis"
KAMERVRAGEN_SOURCE = "kamervragen"
USER_AGENT = "News360/0.1 (overheidsstukken bij nieuws)"

OB_XML_URL = "https://zoek.officielebekendmakingen.nl/{identifier}.xml"
TK_RESOURCE_URL = TK_ODATA_URL + "({id})/resource"
RECHTSPRAAK_URL = "https://data.rechtspraak.nl/uitspraken/content"
# The open data services this module asks itself (next to the PUBLIC_SITES of linked pages)
API_HOSTS = frozenset(
    {"zoek.officielebekendmakingen.nl", "data.rechtspraak.nl", "gegevensmagazijn.tweedekamer.nl"}
)

STATUS_OK = "ok"
STATUS_NONE = "none"
STATUS_FAILED = "failed"

# What is stored of a text; the prompt reads the passages about the news (document_passage in
# prompt_builder). The passage of a Mediabegrotingsbrief stood after 20,000 characters
STORED_TEXT_CHARS = 150_000
# A page with less text than this is a menu, a cookie wall or a page about a pdf
MIN_PAGE_TEXT = 200
# A cover letter: short, and it only offers what is attached
COVER_LETTER = re.compile(r"\bHierbij (?:bied|zend|stuur)\b", re.IGNORECASE)
COVER_LETTER_CHARS = 600
# A site that did not answer is asked again after a while, a few times
MAX_ATTEMPTS = 3
RETRY_AFTER = timedelta(hours=6)
READ_BATCH = 20
PAUSE_SECONDS = 0.5
# A pdf: only its first pages; no file that is very large
PDF_PAGES = 60
MAX_FILE_BYTES = 15_000_000
PDF_HYPHEN = re.compile(r"(\w)-\n(\w)")
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# ECLI:NL:RBDHA:2026:31915
ECLI = re.compile(r"ECLI:[A-Z]{2}:[A-Z0-9]{1,7}:\d{4}:[A-Z0-9.]{1,25}", re.IGNORECASE)
# A link to one article of a law: jci…&artikel=660, …/Artikel660, #…_Artikel660
LAW_ARTICLE = re.compile(r"(?:[&?]artikel=|/artikel|_artikel|#artikel)", re.IGNORECASE)
LAW_ACTIONS = re.compile(r'<ul role="list" aria-label="Lijst met mogelijke acties.*?</ul>', re.S)
HTML_TAG = re.compile(r"<[^>]+>")
HTML_BLOCK = re.compile(r"</?(?:p|li|ul|ol|h[1-6]|div|br|tr|table)\b[^>]*>", re.IGNORECASE)

# Parts of a publication that are no text of its own: the head, the dossier line, notes
OB_SKIP = frozenset(
    {"metadata", "kamerstukkop", "kamervraagkop", "kamervraagnummer", "dossier", "stuknr", "noot"}
)
OB_BLOCK = frozenset(
    {
        "al",
        "nr",
        "titel",
        "tussenkop",
        "kop",
        "li",
        "lid",
        "kamervraagomschrijving",
        "vraag",
        "antwoord",
        "datumtekst",
        "ondertekening",
        "considerans",
        "dictum",
        "tekstregel",
    }
)
RULING_BLOCK = frozenset({"para", "title", "listitem", "bridgehead", "paragroup"})


@dataclass(frozen=True)
class ReadText:
    """What reading a document gave."""

    status: str
    text: str = ""
    kind: str | None = None
    sender: str | None = None


def phase_one_clause() -> Any:
    """SQL: a document tied to the news for sure (linked by an article, Kamervragen citing one)."""

    return or_(
        EventDocument.source.in_((SOURCE_LINK, KAMERVRAGEN_SOURCE)),
        and_(EventDocument.source == OB_SOURCE, EventDocument.term == ""),
    )


async def documents_on() -> bool:
    """The switch in Beheer: the analysis reads the documents (and redoes itself once for one)."""

    from backend.app.services.llm_config_service import get_llm_config_service

    try:
        return await get_llm_config_service().get_bool(SWITCH_KEY, False)
    except Exception as exc:  # no database (tests, scripts)
        logger.debug("documents_switch_unavailable", error=str(exc))
        return False


# ---------------------------------------------------------------------------------------------
# Text of a document


def _local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


WHITESPACE = re.compile(r"\s+")


def _collect(
    element: ET.Element, parts: list[str], skip: frozenset[str], block: frozenset[str]
) -> None:
    """The text of an element: a line break only after a block (one in the XML is a space)."""
    if _local(element.tag) in skip:
        return
    if element.text:
        parts.append(WHITESPACE.sub(" ", element.text))
    for child in element:
        _collect(child, parts, skip, block)
        if child.tail:
            parts.append(WHITESPACE.sub(" ", child.tail))
    if _local(element.tag) in block:
        parts.append("\n")


def _tidy(text: str) -> str:
    """One space between words, one line per paragraph, no empty lines."""
    lines = (" ".join(line.split()) for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def _plain(element: ET.Element, skip: frozenset[str], block: frozenset[str]) -> str:
    parts: list[str] = []
    _collect(element, parts, skip, block)
    return _tidy("".join(parts))


def ob_identifier_of(url: str) -> str | None:
    """The officielebekendmakingen.nl identifier in a link, in its own case (kst-36800-XV-23)."""

    if not host_of(url).endswith("officielebekendmakingen.nl"):
        return None
    match = OB_IDENTIFIER.search(urlsplit(url).path)
    return match.group(1) if match else None


def ob_text(xml: bytes | str) -> str:
    """The text of a publication of officielebekendmakingen.nl (its XML)."""

    root = ET.fromstring(xml)  # noqa: S314 - see the import
    return _plain(root, OB_SKIP, OB_BLOCK)


def ruling_text(xml: bytes | str) -> ReadText:
    """Summary and decision of a ruling in the open data of the Rechtspraak, and the court."""

    root = ET.fromstring(xml)  # noqa: S314 - see the import
    summary = next((el for el in root.iter() if _local(el.tag) == "inhoudsindicatie"), None)
    body = next((el for el in root.iter() if _local(el.tag) in ("uitspraak", "conclusie")), None)
    court = next(
        (el.text.strip() for el in root.iter() if _local(el.tag) == "creator" and el.text), None
    )
    decision = None
    if body is not None:
        decision = next(
            (
                el
                for el in body.iter()
                if _local(el.tag) == "section" and el.get("role") == "beslissing"
            ),
            None,
        )
    parts: list[str] = []
    if summary is not None and (text := _plain(summary, frozenset(), RULING_BLOCK)):
        parts.append(f"Inhoudsindicatie: {text}")
    if decision is not None and (text := _plain(decision, frozenset(), RULING_BLOCK)):
        parts.append(f"Beslissing: {text}")
    elif body is not None and (text := _plain(body, frozenset(), RULING_BLOCK)):
        parts.append(text)
    kind = "Conclusie" if body is not None and _local(body.tag) == "conclusie" else "Uitspraak"
    text = "\n".join(parts)
    return ReadText(STATUS_OK if text else STATUS_NONE, text, kind=kind, sender=court)


def ecli_of(url: str) -> str | None:
    match = ECLI.search(unquote(url))
    return match.group(0).upper() if match else None


def law_article_text(page: str, fragment: str) -> str:
    """The text of one article of a law page of wetten.overheid.nl (the id in its link)."""

    if not fragment:
        return ""
    start = page.find(f'<div class="artikel" id="{fragment}"')
    if start < 0:
        return ""
    end = page.find('<div class="artikel" id="', start + 1)
    chunk = page[start : end if end > 0 else start + 60_000]
    chunk = HTML_BLOCK.sub("\n", LAW_ACTIONS.sub(" ", chunk))
    return _tidy(html_lib.unescape(HTML_TAG.sub(" ", chunk)))


def page_text(html: str) -> str:
    """The text of a page of a public body; empty when it has too little of its own."""

    text = trafilatura.extract(
        html, favor_precision=True, include_comments=False, include_tables=False
    )
    text = _tidy(text or "")
    return text if len(text) >= MIN_PAGE_TEXT else ""


def allowed(url: str) -> bool:
    return host_of(url) in API_HOSTS or public_body(url) is not None


def _stored(text: str) -> str:
    return text[:STORED_TEXT_CHARS]


async def _get(client: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
    response = await client.get(url, follow_redirects=True, **kwargs)
    response.raise_for_status()
    if not allowed(str(response.url)):
        raise ValueError(f"redirected outside the public sites: {response.url}")
    return response


def pdf_text(data: bytes) -> str:
    """The text of the first PDF_PAGES pages of a pdf (a letter of the Tweede Kamer, a report)."""

    try:
        reader = PdfReader(io.BytesIO(data))
        parts: list[str] = []
        for page in reader.pages[:PDF_PAGES]:
            parts.append(page.extract_text() or "")
            if sum(len(part) for part in parts) > STORED_TEXT_CHARS:
                break
    except Exception as exc:  # a broken or encrypted pdf has no text for us
        logger.debug("document_pdf_unreadable", error=str(exc)[:200])
        return ""
    # "ge-\nvolg": a word broken over two lines
    return _tidy(PDF_HYPHEN.sub(r"\1\2", "\n".join(parts)))


def docx_text(data: bytes) -> str:
    """The paragraphs of a Word file (the Tweede Kamer gives many letters as .docx)."""

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MAX_FILE_BYTES * 4:
                return ""
            root = ET.fromstring(archive.read(info))  # noqa: S314 - see the import
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        logger.debug("document_docx_unreadable", error=str(exc)[:200])
        return ""
    paragraphs = (
        "".join(node.text or "" for node in paragraph.iter(f"{WORD_NS}t"))
        for paragraph in root.iter(f"{WORD_NS}p")
    )
    return _tidy("\n".join(paragraphs))


def file_text(data: bytes) -> str:
    """The text of a pdf or a Word file, by what the file itself starts with."""

    if len(data) > MAX_FILE_BYTES:
        return ""
    if data.startswith(b"%PDF"):
        return pdf_text(data)
    if data.startswith(b"PK"):
        return docx_text(data)
    return ""


async def _read_file(client: httpx.AsyncClient, url: str) -> ReadText:
    response = await _get(client, url)
    text = file_text(response.content)
    return ReadText(STATUS_OK, _stored(text)) if text else ReadText(STATUS_NONE)


async def _read_ob(client: httpx.AsyncClient, identifier: str) -> ReadText:
    response = await _get(client, OB_XML_URL.format(identifier=identifier))
    text = ob_text(response.content)
    return ReadText(STATUS_OK, _stored(text)) if text else ReadText(STATUS_NONE)


def _not_found(exc: httpx.HTTPError) -> bool:
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404


@dataclass(frozen=True)
class KamerDocument:
    """A document of the Tweede Kamer in its open data."""

    # Its id there (its file: a pdf) and its publication on officielebekendmakingen.nl, if any
    document_id: str | None
    publication: str | None


async def _tk_document(client: httpx.AsyncClient, number: str) -> KamerDocument | None:
    """A Kamer document by its number (2026D40804), with its publication (kst-36800-XV-23)."""

    response = await _get(
        client,
        TK_ODATA_URL,
        params={
            "$filter": f"DocumentNummer eq '{number}'",
            "$select": "Id,DocumentNummer,Volgnummer",
            "$expand": "Kamerstukdossier($select=Nummer,Toevoeging)",
        },
    )
    for doc in (response.json() or {}).get("value") or []:
        sequence = doc.get("Volgnummer")
        dossier = (doc.get("Kamerstukdossier") or [None])[0] or {}
        publication = None
        if isinstance(sequence, int) and sequence > 0 and dossier.get("Nummer"):
            extra = f"-{dossier['Toevoeging']}" if dossier.get("Toevoeging") else ""
            publication = f"kst-{dossier['Nummer']}{extra}-{sequence}"
        return KamerDocument(document_id=doc.get("Id"), publication=publication)
    return None


async def _read_tk(client: httpx.AsyncClient, number: str) -> ReadText:
    """The publication on officielebekendmakingen.nl; else (an attachment, a letter that is not
    published there yet) the Kamer's own pdf."""

    document = await _tk_document(client, number)
    if document is None:
        return ReadText(STATUS_NONE)
    if document.publication:
        try:
            result = await _read_ob(client, document.publication)
            if result.status == STATUS_OK:
                return result
        except httpx.HTTPError as exc:
            if not _not_found(exc):
                raise
    if document.document_id:
        return await _read_file(client, TK_RESOURCE_URL.format(id=document.document_id))
    return ReadText(STATUS_NONE)


async def _read_ruling(client: httpx.AsyncClient, ecli: str) -> ReadText:
    response = await _get(client, RECHTSPRAAK_URL, params={"id": ecli})
    result = ruling_text(response.content)
    return ReadText(result.status, _stored(result.text), kind=result.kind, sender=result.sender)


async def _read_law_article(client: httpx.AsyncClient, url: str) -> ReadText:
    if not LAW_ARTICLE.search(url):
        return ReadText(STATUS_NONE)  # the whole law: no text of its own for the news
    response = await _get(client, url)
    fragment = urlsplit(str(response.url)).fragment or urlsplit(url).fragment
    text = law_article_text(response.text, unquote(fragment))
    if not text:
        return ReadText(STATUS_NONE)
    return ReadText(STATUS_OK, _stored(text), kind="Wetsartikel")


async def _read_page(client: httpx.AsyncClient, url: str) -> ReadText:
    response = await _get(client, url)
    if "html" in response.headers.get("content-type", ""):
        text = page_text(response.text)
    else:
        text = file_text(response.content)  # a pdf or a Word file
    return ReadText(STATUS_OK, _stored(text)) if text else ReadText(STATUS_NONE)


async def read_document(client: httpx.AsyncClient, url: str) -> ReadText:
    """The text of one document; ``failed`` when a site did not answer (tried again later)."""

    result = await _read_document(client, url)
    if (
        result.status == STATUS_OK
        and len(result.text) < COVER_LETTER_CHARS
        and COVER_LETTER.search(result.text)
    ):
        # "Hierbij bied ik u … aan": the letter only offers its attachment (the annotated agenda
        # of a European Council), which has a link of its own
        return ReadText(STATUS_NONE)
    return result


async def _read_document(client: httpx.AsyncClient, url: str) -> ReadText:
    try:
        if identifier := ob_identifier_of(url):
            try:
                return await _read_ob(client, identifier)
            except httpx.HTTPError as exc:
                # An attachment (blg-…) has no XML, only the pdf the article linked
                if _not_found(exc) and urlsplit(url).path.lower().endswith(".pdf"):
                    return await _read_file(client, url)
                raise
        if number := tk_document_number(url):
            return await _read_tk(client, number)
        host = host_of(url)
        if host.endswith("rechtspraak.nl") and (ecli := ecli_of(url)):
            return await _read_ruling(client, ecli)
        if host == "wetten.overheid.nl":
            return await _read_law_article(client, url)
        if public_body(url):
            return await _read_page(client, url)
        return ReadText(STATUS_NONE)
    except (httpx.HTTPError, ET.ParseError, ValueError) as exc:
        logger.debug("document_text_failed", url=url, error=str(exc)[:200])
        return ReadText(STATUS_FAILED)


# ---------------------------------------------------------------------------------------------
# The job


class DocumentTextService:
    """Reads the texts of the documents tied to the news that have none yet."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._client = client
        self.last_run: dict[str, Any] | None = None

    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._session_factory or get_sessionmaker()

    async def pending(self, limit: int, event_ids: Sequence[int] | None = None) -> list[str]:
        """Documents of news items that are not archived without a text yet, newest first; a
        failed one again after RETRY_AFTER, at most MAX_ATTEMPTS times."""

        now = datetime.now(timezone.utc)
        stmt = (
            select(EventDocument.url, EventDocument.created_at)
            .join(Event, Event.id == EventDocument.event_id)
            .where(Event.archived_at.is_(None), phase_one_clause())
            .order_by(EventDocument.created_at.desc(), EventDocument.id.desc())
        )
        if event_ids:
            stmt = stmt.where(EventDocument.event_id.in_(list(event_ids)))
        async with self._sessions()() as session:
            urls = list(dict.fromkeys(row.url for row in (await session.execute(stmt)).all()))
            known = (
                {
                    row.url: row
                    for row in (
                        await session.execute(
                            select(
                                DocumentText.url,
                                DocumentText.status,
                                DocumentText.attempts,
                                DocumentText.read_at,
                            ).where(DocumentText.url.in_(urls))
                        )
                    ).all()
                }
                if urls
                else {}
            )
        todo: list[str] = []
        for url in urls:
            row = known.get(url)
            if row is None:
                todo.append(url)
            elif (
                row.status == STATUS_FAILED
                and row.attempts < MAX_ATTEMPTS
                and _as_utc(row.read_at) <= now - RETRY_AFTER
            ):
                todo.append(url)
        return todo[:limit]

    async def _store(self, url: str, result: ReadText) -> None:
        now = datetime.now(timezone.utc)
        async with self._sessions()() as session:
            row = await session.get(DocumentText, url)
            if row is None:
                session.add(
                    DocumentText(
                        url=url,
                        status=result.status,
                        text=result.text,
                        kind=result.kind,
                        sender=result.sender,
                        attempts=1,
                        read_at=now,
                    )
                )
            else:
                row.status = result.status
                row.text = result.text
                row.kind = result.kind
                row.sender = result.sender
                row.attempts = (row.attempts or 0) + 1
                row.read_at = now
            await session.commit()

    async def run(
        self, *, limit: int = READ_BATCH, event_ids: Sequence[int] | None = None
    ) -> dict[str, Any]:
        """Read the texts of at most ``limit`` documents (``event_ids``: only of these items)."""

        started = time.monotonic()
        todo = await self.pending(limit, event_ids)
        stats: dict[str, Any] = {"read": 0, STATUS_OK: 0, STATUS_NONE: 0, STATUS_FAILED: 0}
        if not todo:
            return stats
        client = self._client or httpx.AsyncClient(timeout=30.0, headers={"User-Agent": USER_AGENT})
        try:
            for i, url in enumerate(todo):
                if i:
                    await asyncio.sleep(PAUSE_SECONDS)
                result = await read_document(client, url)
                await self._store(url, result)
                stats["read"] += 1
                stats[result.status] += 1
        finally:
            if self._client is None:
                await client.aclose()
        stats["seconds"] = round(time.monotonic() - started, 2)
        self.last_run = {"at": datetime.now(timezone.utc).isoformat(), **stats}
        logger.info("document_texts_run", **stats)
        return stats


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


_service: DocumentTextService | None = None


def get_document_text_service() -> DocumentTextService:
    global _service
    if _service is None:
        _service = DocumentTextService()
    return _service


__all__ = [
    "DocumentTextService",
    "KAMERVRAGEN_SOURCE",
    "ReadText",
    "STATUS_FAILED",
    "STATUS_NONE",
    "STATUS_OK",
    "SWITCH_KEY",
    "documents_on",
    "ecli_of",
    "get_document_text_service",
    "law_article_text",
    "ob_identifier_of",
    "ob_text",
    "page_text",
    "phase_one_clause",
    "read_document",
    "ruling_text",
]
