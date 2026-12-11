"""Buitenlandse krant als bron (Story 14.57): the text of a foreign article, read when it comes in.

Owner 2026-12-10: "als lange termijnoplossing moeten buitenlandse kranten ook als bron worden
behandeld". Until then a foreign article was stored with Google's line of about 100 characters (the
headline with the outlet) and its page was fetched twice (for its time, for the Dutch gist) and its
text thrown away both times; the analysis read the headline.

Now the step that adds a foreign article (International Enrichment, Foreign Feeds) takes the text
from the page it already has, stores it in ``articles.content`` (local only: the publisher sends the
Google line, ``summary``, to Supabase) and leaves the article out when the page gives fewer than
``foreign_min_words`` words (a closed or paid page: 8 of 42 on 2026-12-10). It writes the Dutch
gist right away in the background (``digest_soon``), so a manual run during the pause leaves no
article with only its headline; the job Article Digest stays as the catch-up.

The analysis reads the text as a source while the switch ``foreign_as_source`` in Beheer is on
(off by default until the gate of the story is passed; read on every use).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable
from typing import Any

import trafilatura

from backend.app.core.logging import get_logger

logger = get_logger(__name__)

FOREIGN_SOURCE_KEY = "foreign_as_source"
_HTML_LANG = re.compile(
    r"<html\b[^>]*?\blang\s*=\s*[\"']?([A-Za-z]{2,3})(?:[-_][A-Za-z0-9]+)?", re.I
)
# Keep a reference to every background digest, or the loop may collect it half-way
_TASKS: set[asyncio.Task[Any]] = set()


def extract_text(html: str | None) -> str | None:
    """The main text of an article page (trafilatura, as Article Digest reads it); None when the
    page has none."""

    if not html:
        return None
    try:
        text = trafilatura.extract(
            html, favor_precision=True, include_comments=False, include_tables=False
        )
    except Exception as exc:  # noqa: BLE001 - a broken page has no text, it does not stop a run
        logger.debug("foreign_text_extract_failed", error=type(exc).__name__)
        return None
    return text.strip() if text and text.strip() else None


async def page_text(html: str | None) -> str | None:
    """``extract_text`` off the event loop (a big page takes a moment)."""

    if not html:
        return None
    return await asyncio.to_thread(extract_text, html)


def word_count(text: str | None) -> int:
    return len((text or "").split())


def readable(text: str | None, min_words: int) -> bool:
    """A text the analysis can read as the outlet's piece: at least ``min_words`` words."""

    return word_count(text) >= min_words


def page_language(html: str | None) -> str | None:
    """The language the page gives in ``<html lang="…">`` (two or three letters, lower case)."""

    match = _HTML_LANG.search((html or "")[:5000])
    return match.group(1).lower() if match else None


async def foreign_as_source_on() -> bool:
    from backend.app.services.llm_config_service import get_llm_config_service

    try:
        return await get_llm_config_service().get_bool(FOREIGN_SOURCE_KEY, False)
    except Exception as exc:  # no database (tests, scripts)
        logger.debug("foreign_flag_unavailable", error=str(exc))
        return False


async def _digest_all(article_ids: list[int], correlation_id: str | None) -> None:
    from backend.app.services.article_digest import get_article_digest_service, is_provider_problem

    service = get_article_digest_service()
    done = 0
    for article_id in article_ids:
        try:
            await service.digest_article(article_id, correlation_id=correlation_id)
            done += 1
        except Exception as exc:  # noqa: BLE001 - the job Article Digest catches up
            if is_provider_problem(exc):
                logger.warning(
                    "foreign_digest_stopped", article_id=article_id, error=str(exc)[:200]
                )
                break
            logger.warning("foreign_digest_failed", article_id=article_id, error=str(exc)[:200])
    logger.info("foreign_digests_written", articles=len(article_ids), digested=done)


def digest_soon(article_ids: Iterable[int], *, correlation_id: str | None = None) -> None:
    """Write the Dutch gist of the articles just added, in the background: the step that adds
    them does not wait (the enrichment has 240 s per item). Without a running loop nothing
    happens and the job Article Digest does it."""

    ids = [int(article_id) for article_id in article_ids]
    if not ids:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(_digest_all(ids, correlation_id))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


__all__ = [
    "FOREIGN_SOURCE_KEY",
    "digest_soon",
    "extract_text",
    "foreign_as_source_on",
    "page_language",
    "page_text",
    "readable",
    "word_count",
]
