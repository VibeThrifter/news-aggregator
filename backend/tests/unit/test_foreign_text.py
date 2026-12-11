"""Buitenlandse krant als bron (Story 14.57): the text of a foreign article and its gist."""

from __future__ import annotations

import asyncio

import pytest

from backend.app.services import foreign_text
from backend.app.services.foreign_text import (
    digest_soon,
    extract_text,
    page_language,
    readable,
    word_count,
)
from backend.app.services.publish_service import PUBLISHED_TABLES, _row_json

PAGE = (
    '<html lang="de-DE"><head><title>T</title></head><body><nav>Menü Startseite Politik</nav>'
    "<article><h1>Angriff auf das Stromnetz</h1>"
    + "".join(
        f"<p>Absatz {n}: In der Nacht griff Russland erneut die Energieversorgung der Ukraine "
        "an, Hunderttausende Haushalte waren ohne Strom.</p>"
        for n in range(6)
    )
    + "</article><footer>Impressum</footer></body></html>"
)


def test_the_text_of_a_page_without_its_menu() -> None:
    text = extract_text(PAGE)
    assert text is not None and "Hunderttausende Haushalte" in text
    assert "Impressum" not in text and "Menü" not in text
    assert word_count(text) > 80
    assert extract_text("") is None and extract_text(None) is None
    assert extract_text("<html><body></body></html>") is None


def test_a_source_needs_enough_words() -> None:
    assert readable("een twee drie", 3) and not readable("een twee", 3)
    assert not readable(None, 1) and readable(None, 0)


def test_the_language_of_a_page() -> None:
    assert page_language(PAGE) == "de"
    assert page_language('<html class="x" lang=uk>') == "uk"
    assert page_language("<html><body>") is None


@pytest.mark.asyncio
async def test_the_gists_start_in_the_background(_no_background_digests) -> None:
    digest_soon([3, 4])
    digest_soon([])  # nothing added, nothing started
    await asyncio.sleep(0)
    assert _no_background_digests == [[3, 4]]
    await asyncio.sleep(0)  # the done callback runs one turn later
    assert not foreign_text._TASKS  # done tasks are let go


def test_without_a_loop_nothing_starts(_no_background_digests) -> None:
    digest_soon([5])
    assert _no_background_digests == []


def test_the_foreign_text_stays_local() -> None:
    articles = next(table for table in PUBLISHED_TABLES if table.name == "articles")
    sql = _row_json(articles)
    # Supabase gets the summary (Google's line, the feed's intro) as the content of a foreign row
    assert "CASE WHEN t.is_international THEN jsonb_build_object('content', " in sql
    assert "coalesce(t.summary, '')" in sql
    events = next(table for table in PUBLISHED_TABLES if table.name == "events")
    assert _row_json(events) == "(to_jsonb(t) - CAST(:left_out AS text[]))::text"
