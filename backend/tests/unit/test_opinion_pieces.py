"""Columns en dat soort dingen hoeven niet als hoofdbron (owner 2026-12-12): a column, opinion
piece or review joins news that is there and never starts a news item (``supplementary``)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.db.models import Article, Base
from backend.app.feeds.base import FeedItem
from backend.app.ingestion.parser import ArticleParseResult, page_section
from backend.app.repositories.article_repo import ArticleRepository
from backend.app.services.event_coverage import opinion_kind


def test_page_section_reads_the_pages_own_section():
    html = (
        '<script type="application/ld+json">{"@type": "NewsArticle", '
        '"articleSection": "opinie", "keywords": ["x"]}</script>'
    )
    assert page_section(html) == "opinie"
    assert page_section('<meta property="article:section" content="Column">') == "Column"
    assert (
        page_section(
            '<script type="application/ld+json">{"articleSection": ["", "Binnenland"]}</script>'
        )
        == "Binnenland"
    )
    assert page_section("<p>geen</p>") is None


@pytest.mark.parametrize(
    "url, title, meta, kind",
    [
        (
            "https://www.nrc.nl/nieuws/2026/12/08/de-techbros-a1",
            "De techbro's",
            {"page_section": "opinie"},
            "opinie",
        ),
        ("https://www.volkskrant.nl/columns-opinie/stikstof~b1/", "Stikstof", {}, "column"),
        ("https://www.trouw.nl/opinie/lees-ayn-rand~b2/", "Lees Ayn Rand", {}, "opinie"),
        (
            "https://www.telegraaf.nl/wat-u-zegt/lezers-vuurwerk/1.html",
            "Lezers: vuurwerk",
            {},
            "opinie",
        ),
        ("https://www.ad.nl/commentaar/x~a1/", "Een commentaar", {}, "opinie"),
        ("https://www.nd.nl/opinie/columns/1341897/celine", "Céline Dion", {}, "column"),
        ("https://www.trouw.nl/recensies/film~b3/", "Een film", {}, "recensie"),
        (
            "https://www.nrc.nl/nieuws/2026/12/08/ombudsman-a2",
            "Ombudsman",
            {"page_section": "Binnenland"},
            None,
        ),
        (
            "https://www.telegraaf.nl/binnenland/stemfraude/2.html",
            "Stemfraude",
            {"categories": ["Binnenland"]},
            None,
        ),
        ("https://www.ad.nl/binnenland/live-x~a3/", "LIVE | Storm", {}, None),
    ],
)
def test_opinion_kind(url, title, meta, kind):
    assert opinion_kind(url, title, meta) == kind


@pytest.fixture
def session_factory():
    import asyncio

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    async def setup():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        return async_sessionmaker(engine, expire_on_commit=False)

    loop = asyncio.new_event_loop()
    try:
        yield loop.run_until_complete(setup())
    finally:
        loop.run_until_complete(engine.dispose())
        loop.close()


def _item(guid: str, url: str) -> FeedItem:
    return FeedItem(
        guid=guid,
        url=url,
        title="Een kop",
        summary="Samenvatting",
        published_at=datetime.now(timezone.utc) - timedelta(hours=1),
        source_metadata={"name": "NRC"},
    )


@pytest.mark.asyncio
async def test_an_opinion_piece_is_stored_as_supplementary(
    session_factory: async_sessionmaker[AsyncSession],
):
    async with session_factory() as session:
        repo = ArticleRepository(session)
        await repo.upsert_from_feed_item(
            _item("a", "https://www.nrc.nl/nieuws/2026/12/08/een-column-a1"),
            ArticleParseResult(text="Tekst.", summary="Tekst.", section="opinie"),
        )
        await repo.upsert_from_feed_item(
            _item("b", "https://www.nrc.nl/nieuws/2026/12/08/nieuws-a2"),
            ArticleParseResult(text="Tekst.", summary="Tekst.", section="Binnenland"),
        )
        await session.commit()
    async with session_factory() as session:
        rows = {a.guid: a for a in (await session.execute(Article.__table__.select())).all()}
    assert rows["a"].source_metadata["supplementary"] is True
    assert rows["a"].source_metadata["opinion"] == "opinie"
    assert rows["a"].source_metadata["page_section"] == "opinie"
    assert "supplementary" not in rows["b"].source_metadata
    assert rows["b"].source_metadata["page_section"] == "Binnenland"
