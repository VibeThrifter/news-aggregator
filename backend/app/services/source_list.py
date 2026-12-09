"""One list of everything that is a source (INFRA-4).

Outlets with a feed are rows of ``news_sources``. The sources that are no outlet (the senders of
press releases, the talk shows, the platforms) are rows of ``other_sources`` (local, migration
035), with the same switches: ``enabled`` (the backend reads it) and ``counts_loose`` (it counts
as a source for "Nog niet in de krant", Story 14.52). The files stay the place for the address
and the rules of a source (``release_sites.py``, ``talkshows.yaml``); this list is on or off.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.logging import get_logger
from backend.app.db.models import NewsSource, OtherSource
from backend.app.db.session import get_sessionmaker

logger = get_logger(__name__)

KIND_LABELS = {
    "outlet": "Outlet",
    "persbericht": "Persberichten",
    "talkshow": "Talkshow",
    "platform": "Platform",
}
# Senders whose releases are rarely news (a club's match pages)
NOT_LOOSE = frozenset({"persbericht:ajax"})


def other_key(kind: str, source_id: str) -> str:
    return f"{kind}:{source_id}"


def known_other_sources() -> list[dict[str, Any]]:
    """Every source that is no outlet, as the files give it: key, kind, name and whether it is on
    there (a talk show that the yaml switches off starts off)."""

    from backend.app.feeds.talkshows import load_talkshows
    from backend.app.services.release_sites import SITES
    from backend.app.services.social_posts import PLATFORM_NAMES, POST_SOURCES

    rows: list[dict[str, Any]] = []
    for site in SITES:
        key = other_key("persbericht", site.key)
        rows.append(
            {
                "source_key": key,
                "kind": "persbericht",
                "display_name": site.name,
                "enabled": True,
                "counts_loose": key not in NOT_LOOSE,
            }
        )
    try:
        shows = load_talkshows()
    except Exception as exc:  # noqa: BLE001 - a broken yaml must not empty the list
        logger.warning("source_list_talkshows_unreadable", error=str(exc)[:200])
        shows = []
    for show in shows:
        rows.append(
            {
                "source_key": other_key("talkshow", show.id),
                "kind": "talkshow",
                "display_name": show.name,
                "enabled": show.enabled,
                "counts_loose": True,
            }
        )
    for source in POST_SOURCES:
        rows.append(
            {
                "source_key": other_key("platform", source),
                "kind": "platform",
                "display_name": PLATFORM_NAMES.get(source, source),
                "enabled": True,
                "counts_loose": True,
            }
        )
    return rows


class SourceListService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession] | None = None) -> None:
        self._session_factory = session_factory

    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._session_factory or get_sessionmaker()

    async def sync(self) -> int:
        """Add a row for every known source that has none yet; rows that are there keep their
        switches. Returns how many were added."""

        rows = known_other_sources()
        if not rows:
            return 0
        async with self._sessions()() as session:
            result = await session.execute(
                insert(OtherSource)
                .values(rows)
                .on_conflict_do_nothing(index_elements=[OtherSource.source_key])
                .returning(OtherSource.source_key)
            )
            added = len(result.all())
            await session.commit()
        return added

    async def switches(self, kind: str) -> dict[str, dict[str, bool]]:
        """Source id (without the kind) -> its switches, of one kind. Empty without the table."""

        try:
            async with self._sessions()() as session:
                rows = (
                    await session.execute(select(OtherSource).where(OtherSource.kind == kind))
                ).scalars()
                return {
                    row.source_key.split(":", 1)[1]: {
                        "enabled": row.enabled,
                        "counts_loose": row.counts_loose,
                    }
                    for row in rows
                }
        except Exception as exc:  # noqa: BLE001 - before migration 035, in tests without a database
            logger.debug("source_list_unavailable", error=str(exc)[:200])
            return {}

    async def enabled(self, kind: str, source_id: str, default: bool = True) -> bool:
        return (await self.switches(kind)).get(source_id, {}).get("enabled", default)

    async def off(self, kind: str) -> set[str]:
        """The source ids of ``kind`` that Beheer switched off."""

        return {key for key, row in (await self.switches(kind)).items() if not row["enabled"]}

    async def list_all(self) -> list[dict[str, Any]]:
        """Every source for Beheer: the outlets first, then the other kinds."""

        await self.sync()
        async with self._sessions()() as session:
            outlets = (
                (await session.execute(select(NewsSource).order_by(NewsSource.display_name)))
                .scalars()
                .all()
            )
            others = (
                (
                    await session.execute(
                        select(OtherSource).order_by(OtherSource.kind, OtherSource.display_name)
                    )
                )
                .scalars()
                .all()
            )
        result = [
            {
                "key": f"outlet:{row.source_id}",
                "kind": "outlet",
                "kind_label": KIND_LABELS["outlet"],
                "name": row.display_name,
                "enabled": row.enabled,
                "is_main_source": row.is_main_source,
                "counts_loose": row.counts_loose,
                "spectrum": row.spectrum,
                "feed_url": row.feed_url,
            }
            for row in outlets
        ]
        result.extend(
            {
                "key": row.source_key,
                "kind": row.kind,
                "kind_label": KIND_LABELS.get(row.kind, row.kind),
                "name": row.display_name,
                "enabled": row.enabled,
                "is_main_source": None,
                "counts_loose": row.counts_loose,
                "spectrum": None,
                "feed_url": None,
            }
            for row in others
        )
        return result

    async def update(
        self,
        key: str,
        *,
        enabled: bool | None = None,
        is_main_source: bool | None = None,
        counts_loose: bool | None = None,
    ) -> dict[str, Any] | None:
        """Change the switches of one source; None when the key is unknown. ``is_main_source``
        only exists for an outlet (ValueError otherwise)."""

        kind, _, source_id = key.partition(":")
        async with self._sessions()() as session:
            if kind == "outlet":
                row = (
                    await session.execute(
                        select(NewsSource).where(NewsSource.source_id == source_id)
                    )
                ).scalar_one_or_none()
            else:
                if is_main_source is not None:
                    raise ValueError("Alleen een outlet kan hoofdbron zijn")
                row = await session.get(OtherSource, key)
            if row is None:
                return None
            if enabled is not None:
                row.enabled = enabled
            if counts_loose is not None:
                row.counts_loose = counts_loose
            if is_main_source is not None:
                row.is_main_source = is_main_source
            await session.commit()
        return next((item for item in await self.list_all() if item["key"] == key), None)


_service: SourceListService | None = None


def get_source_list_service() -> SourceListService:
    global _service
    if _service is None:
        _service = SourceListService()
    return _service
