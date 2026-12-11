"""Persbericht als bron (Story 14.56): what the rest of the backend needs to know about a press
release that stands in a news item as an article of its sender.

Owner 2026-12-09, about the OM release on the vote fraud in Gorinchem: "Het moet als bron behandeld
worden", like a talk show. The job Official Sources (``press_releases.py``) writes, per release, one
article in the one news item it belongs to best (quoted by an article there, or about it with a
topic score of ``SOURCE_TOPIC_MIN``), with ``source_metadata.media_type`` ``persbericht``, no
embedding and no tf-idf: the item's centroid, clustering and ``last_updated_at`` stay. It never
starts an item.

It is the sender's own text, not journalism: it is no newspaper for the second look, the copy
detection, the map, the coverage numbers, the bias or "Nog niet in de krant" (where the release
already counts as a government source), and its headline is no headline of the news. The analysis
reads it as a source while the switch ``release_as_source`` in Beheer is on (on by default, read
on every use); off, no article is written and the ones there are taken away at the next match.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import func

from backend.app.core.logging import get_logger
from backend.app.db.models import Article

logger = get_logger(__name__)

RELEASE_MEDIA_TYPE = "persbericht"
RELEASE_SOURCE_KEY = "release_as_source"
# SQL on articles aliased ``a``: the article is no press release
NOT_RELEASE_SQL = f"coalesce(a.source_metadata->>'media_type', '') <> '{RELEASE_MEDIA_TYPE}'"


def is_release_article(article: Any) -> bool:
    metadata = getattr(article, "source_metadata", None)
    return is_release_metadata(metadata)


def is_release_metadata(metadata: Any) -> bool:
    return isinstance(metadata, Mapping) and metadata.get("media_type") == RELEASE_MEDIA_TYPE


def not_release_clause() -> Any:
    """SQLAlchemy: the article is no press release."""

    return (
        func.coalesce(Article.source_metadata["media_type"].as_string(), "") != RELEASE_MEDIA_TYPE
    )


async def release_as_source_on() -> bool:
    from backend.app.services.llm_config_service import get_llm_config_service

    try:
        return await get_llm_config_service().get_bool(RELEASE_SOURCE_KEY, True)
    except Exception as exc:  # no database (tests, scripts)
        logger.debug("release_flag_unavailable", error=str(exc))
        return True


__all__ = [
    "NOT_RELEASE_SQL",
    "RELEASE_MEDIA_TYPE",
    "RELEASE_SOURCE_KEY",
    "is_release_article",
    "is_release_metadata",
    "not_release_clause",
    "release_as_source_on",
]
