"""What the rest of the backend needs to know about talk show pieces (Story 14.46, "Aan tafel").

A talk show piece is an article whose ``source_metadata.media_type`` is ``talkshow``: written by
the LLM from the automatic captions of one topic of a talk show video. Two switches in Beheer
(``llm_config``, read on every use, no restart) decide how far it reaches:

- ``talkshow_start_items``: a topic that is news but has no news item starts its own item through
  the normal assignment (else it only joins an item that exists).
- ``talkshow_reanalyse``: the analysis reads the talk show pieces, a talk show counts as an outlet
  that joined later, and an item that only has a talk show piece gets an analysis. Off, the piece
  only stands under "Aan tafel" and an item gets its analysis when a newspaper joins.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import func

from backend.app.core.logging import get_logger
from backend.app.db.models import Article

logger = get_logger(__name__)

TALKSHOW_MEDIA_TYPE = "talkshow"
START_ITEMS_KEY = "talkshow_start_items"
REANALYSE_KEY = "talkshow_reanalyse"


def is_talkshow_article(article: Any) -> bool:
    metadata = getattr(article, "source_metadata", None)
    return isinstance(metadata, Mapping) and metadata.get("media_type") == TALKSHOW_MEDIA_TYPE


def not_talkshow_clause() -> Any:
    """SQL: the article is no talk show piece."""

    return (
        func.coalesce(Article.source_metadata["media_type"].as_string(), "") != TALKSHOW_MEDIA_TYPE
    )


async def _flag(key: str, default: bool) -> bool:
    from backend.app.services.llm_config_service import get_llm_config_service

    try:
        return await get_llm_config_service().get_bool(key, default)
    except Exception as exc:  # no database (tests, scripts)
        logger.debug("talkshow_flag_unavailable", key=key, error=str(exc))
        return default


async def start_items_on() -> bool:
    return await _flag(START_ITEMS_KEY, False)


async def reanalyse_on() -> bool:
    return await _flag(REANALYSE_KEY, False)


__all__ = [
    "REANALYSE_KEY",
    "START_ITEMS_KEY",
    "TALKSHOW_MEDIA_TYPE",
    "is_talkshow_article",
    "not_talkshow_clause",
    "reanalyse_on",
    "start_items_on",
]
