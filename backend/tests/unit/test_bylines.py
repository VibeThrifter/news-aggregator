# ruff: noqa: S101
"""Wie schreef het? (Story 14.60): the writers of an article, read from its page."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.app.db.models import Base
from backend.app.feeds.base import FeedItem
from backend.app.ingestion.bylines import (
    authors_from_feed,
    clean_name,
    extract_authors,
    nos_name_lines,
    stored_authors,
)
from backend.app.ingestion.parser import ArticleParseResult
from backend.app.repositories.article_repo import ArticleRepository
from backend.app.services.event_coverage import article_form


def ld(data: object, plus: str = "+") -> str:
    return f'<script type="application/ld{plus}json">{json.dumps(data)}</script>'


def page(*parts: str) -> str:
    return "<html><head>" + "".join(parts) + "</head><body><h1>Kop</h1></body></html>"


NRC_URL = "https://www.nrc.nl/nieuws/2026/12/09/de-macht-van-de-emiraten-a4943386"


def test_jsonld_person_list_with_author_pages() -> None:
    html = page(
        ld(
            {
                "@type": "NewsArticle",
                "url": NRC_URL,
                "author": [
                    {"@type": "Person", "name": "Tom Kreling", "url": "/auteur/tom-kreling/"},
                    {
                        "@type": "Person",
                        "name": "Mark Lievisse Adriaanse",
                        "url": "https://www.nrc.nl/auteur/mark-lievisse-adriaanse/",
                    },
                ],
                "publisher": {"@type": "NewsMediaOrganization", "name": "NRC"},
            }
        )
    )
    assert extract_authors(html, url=NRC_URL, source_name="NRC") == [
        {"name": "Tom Kreling", "url": "https://www.nrc.nl/auteur/tom-kreling/"},
        {
            "name": "Mark Lievisse Adriaanse",
            "url": "https://www.nrc.nl/auteur/mark-lievisse-adriaanse/",
        },
    ]


def test_jsonld_job_title_graph_reference_and_escaped_script_type() -> None:
    # NU.nl: a @graph whose article lists types; the Nederlands Dagblad escapes the plus
    nu = page(
        ld(
            {
                "@graph": [
                    {
                        "@type": ["NewsArticle", "WebPage"],
                        "author": {"@id": "https://www.nu.nl/#fenna"},
                    },
                    {
                        "@type": "Person",
                        "@id": "https://www.nu.nl/#fenna",
                        "name": "Fenna van Loenhout",
                        "jobTitle": "Nieuwsredacteur",
                    },
                ]
            }
        )
    )
    assert extract_authors(nu, url="https://www.nu.nl/a/1.html", source_name="NU.nl") == [
        {"name": "Fenna van Loenhout", "role": "Nieuwsredacteur"}
    ]
    nd = page(
        ld(
            {
                "@type": "NewsArticle",
                "author": [
                    {
                        "@type": "Person",
                        "name": "Ilse Brandemann",
                        "jobTitle": "Politiek journalist",
                        "url": "https://www.nd.nl/auteur/ilse-brandemann-44784",
                        "description": "Ilse schrijft over de Haagse politiek en ...",
                    }
                ],
            },
            plus="&#x2B;",
        )
    )
    assert extract_authors(nd, url="https://www.nd.nl/x/1", source_name="Nederlands Dagblad") == [
        {
            "name": "Ilse Brandemann",
            "role": "Politiek journalist",
            "url": "https://www.nd.nl/auteur/ilse-brandemann-44784",
        }
    ]


def nos_page(biographies: list[dict[str, str]]) -> str:
    data = {"props": {"pageProps": {"article": {"biographies": biographies}}}}
    return page(
        ld({"@type": "NewsArticle", "author": {"@type": "Organization", "name": "NOS Nieuws"}}),
        f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>',
    )


def test_nos_name_line_from_the_page_data() -> None:
    html = nos_page(
        [
            {
                "id": "1",
                "name": "Boris van der Spek",
                "description": "correspondent Mexico en " "Midden-Amerika",
            },
            {"id": "2", "name": "Victoria Lamers Bocaranda", "description": "redacteur Online"},
        ]
    )
    assert extract_authors(html, url="https://nos.nl/artikel/2612343", source_name="NOS") == [
        {"name": "Boris van der Spek", "role": "correspondent Mexico en Midden-Amerika"},
        {"name": "Victoria Lamers Bocaranda", "role": "redacteur Online"},
    ]
    # "NOS Nieuws" alone names nobody; the feed's author is not invented either
    assert extract_authors(nos_page([]), url="https://nos.nl/artikel/1", source_name="NOS") == []


def test_nos_name_line_from_the_spans_without_page_data() -> None:
    html = (
        '<h1>Kop</h1><span class="NVndNG_text"><span class="NVndNG_name">Noor de Kort</span>'
        '<span class="NVndNG_description">redacteur Online</span></span>'
    )
    assert extract_authors(html, url="https://nos.nl/artikel/2", source_name="NOS") == [
        {"name": "Noor de Kort", "role": "redacteur Online"}
    ]


def test_nos_name_lines_in_stored_texts() -> None:
    old = "Kop van het artikel\nPomme Rademaker\nredacteur Economie\nDe tekst begint hier.\n"
    assert nos_name_lines(old) == [{"name": "Pomme Rademaker", "role": "redacteur Economie"}]
    glued = "Kop\nJacobien van der Kleijredacteur Online\n-\nDe tekst. Laura van Megen zei iets."
    assert nos_name_lines(glued) == [{"name": "Jacobien van der Kleij", "role": "redacteur Online"}]
    assert nos_name_lines("Kop\nHet kabinet besluit vandaag over de begroting.\n") == []


def test_organisation_desk_outlet_and_agency_are_no_writer() -> None:
    dds = page(
        ld(
            {
                "@type": "NewsArticle",
                "author": {"@type": "Organization", "name": "Redactie Dagelijkse Standaard"},
            }
        )
    )
    assert extract_authors(dds, url="https://www.dagelijksestandaard.nl/x") == []
    parool = page(ld({"@type": "NewsArticle", "author": {"@type": "Person", "name": "Het Parool"}}))
    assert extract_authors(parool, url="https://www.parool.nl/x", source_name="Het Parool") == []
    ad = page('<meta name="author" content="Binnenlandredactie">')
    assert extract_authors(ad, url="https://www.ad.nl/x", source_name="AD") == []
    for feed in (
        "onze Telesportredactie",
        "Onze parlementaire redactie",
        "ANP",
        "Redactie AD",
        "112Redactie",
        "Consumentenbond",
        "Automatisch bericht",
        "Ingezonden Opinie",
        "NineForNews",
        "VK",
    ):
        assert authors_from_feed(feed, "AD") == [], feed
    assert clean_name("Michael van der Galien en de rest van de redactie van deze site") is None


def test_several_writers_in_one_line() -> None:
    assert [w["name"] for w in authors_from_feed("Theo Besteman en Gert van Harskamp")] == [
        "Theo Besteman",
        "Gert van Harskamp",
    ]
    assert [w["name"] for w in authors_from_feed("Peter Hilhorst,Coen Grutters")] == [
        "Peter Hilhorst",
        "Coen Grutters",
    ]
    assert [w["name"] for w in authors_from_feed("door Leon Brandsema en  Mike Muller")] == [
        "Leon Brandsema",
        "Mike Muller",
    ]
    html = page('<meta name="author" content="Hanneke Keultjes, Sander van Mersbergen">')
    assert [w["name"] for w in extract_authors(html, url="https://www.ad.nl/x")] == [
        "Hanneke Keultjes",
        "Sander van Mersbergen",
    ]


def test_a_piece_of_another_paper() -> None:
    html = page(
        ld(
            {
                "@type": "NewsArticle",
                "author": {
                    "@type": "Person",
                    "name": "Remco Meijer / VK",
                    "url": "https://www.nd.nl/auteur/remco-meijer-vk-42841",
                },
            },
            plus="&#x2B;",
        )
    )
    assert extract_authors(html, url="https://www.nd.nl/x", source_name="Nederlands Dagblad") == [
        {"name": "Remco Meijer", "outlet": "de Volkskrant"}
    ]


def test_pen_name_is_kept() -> None:
    html = page(ld({"@type": "NewsArticle", "author": {"@type": "Person", "name": "Zorro"}}))
    assert extract_authors(html, url="https://www.geenstijl.nl/1", source_name="GeenStijl") == [
        {"name": "Zorro"}
    ]


def test_feed_fallback_and_never_raising() -> None:
    assert extract_authors(None, url="https://www.ad.nl/x", feed_author="Tim Hartman") == [
        {"name": "Tim Hartman"}
    ]
    nobody = page(ld({"@type": "NewsArticle", "headline": "Kop"}))
    assert extract_authors(
        nobody, url="https://www.telegraaf.nl/1.html", feed_author="Marcel Vink"
    ) == [{"name": "Marcel Vink"}]
    broken = '<script type="application/ld+json">{"author": [</script><meta name="author">'
    assert extract_authors(broken, url="https://x.nl/1", feed_author=None) == []


def test_outlet_rules_nu_nieuwrechts_and_dpg_live_blog() -> None:
    nu = (
        page(
            ld({"@type": "NewsArticle", "author": {"@id": "https://www.nu.nl/#organization"}}),
            ld({"@type": "NewsMediaOrganization", "@id": "https://www.nu.nl/#organization"}),
        )
        + '<address class="text-block__content author">Door Sabine Krouwels en Ellen Vos</address>'
    )
    assert [w["name"] for w in extract_authors(nu, url="https://www.nu.nl/a/1.html")] == [
        "Sabine Krouwels",
        "Ellen Vos",
    ]
    desk = '<address class="text-block__content author">Door onze nieuwsredactie</address>'
    assert extract_authors(desk, url="https://www.nu.nl/a/2.html") == []
    nieuwrechts = '<span class="item"><i class="far fa-pen-nib"></i> Cees Haverhoek </span>'
    assert extract_authors(nieuwrechts, url="https://nieuwrechts.nl/1") == [
        {"name": "Cees Haverhoek"}
    ]
    live = page(
        ld({"@type": "LiveBlogPosting", "author": {"@type": "Person", "name": "Het Parool"}}),
        '<meta name="author" content="Het Parool">',
        '<meta name="cXenseParse:dpn-content_author" content="Harm Graat, Henk van Gelder">',
    )
    assert [
        w["name"]
        for w in extract_authors(live, url="https://www.parool.nl/x", source_name="Het Parool")
    ] == ["Harm Graat", "Henk van Gelder"]


def test_nrc_readers_rubric_names_nobody() -> None:
    html = page(
        ld({"@type": "OpinionNewsArticle", "author": [{"@type": "Person", "name": "Jan Jansen"}]})
    )
    assert (
        extract_authors(html, url="https://www.nrc.nl/nieuws/2026/12/09/x", source_name="NRC") == []
    )


def test_stored_writers_and_the_coverage_form() -> None:
    stored = {
        "authors": [{"name": "Boris van der Spek", "role": "correspondent Mexico", "x": "y"}],
        "author": "Boris van der Spek",
    }
    assert stored_authors(stored, "NOS") == [
        {"name": "Boris van der Spek", "role": "correspondent Mexico"}
    ]
    form = article_form({"source_name": "NOS", "content": "een twee", "source_metadata": stored})
    assert form["authors"] == [{"name": "Boris van der Spek", "role": "correspondent Mexico"}]
    assert form["author"] == "Boris van der Spek" and form["words"] == 2
    # stored before the writers were read: the feed's author, split and cleaned
    old = article_form(
        {"source_name": "AD", "source_metadata": {"author": "Joost Bosman, Bram Louws"}}
    )
    assert old["authors"] == [{"name": "Joost Bosman"}, {"name": "Bram Louws"}]
    assert old["author"] == "Joost Bosman"
    # a desk stays as it was shown, without writers
    desk = article_form({"source_name": "AD", "source_metadata": {"author": "Sportredactie"}})
    assert "authors" not in desk and desk["author"] == "Sportredactie"
    outlet = article_form({"source_name": "NOS", "source_metadata": {"author": "NOS"}})
    assert "authors" not in outlet and "author" not in outlet


@pytest.mark.asyncio
async def test_the_repository_stores_the_writers() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    def item(guid: str, author: str | None) -> FeedItem:
        meta = {"name": "AD"} if author is None else {"name": "AD", "author": author}
        return FeedItem(
            guid=guid,
            url=f"https://www.ad.nl/binnenland/{guid}",
            title="Kop",
            summary="Samenvatting",
            published_at=datetime.now(timezone.utc) - timedelta(hours=1),
            source_metadata=meta,
        )

    async with factory() as session:
        repo = ArticleRepository(session)
        page_read = await repo.upsert_from_feed_item(
            item("a", "Binnenlandredactie"),
            ArticleParseResult(text="Tekst.", summary="Tekst.", authors=[{"name": "Tim Hartman"}]),
        )
        feed_only = await repo.upsert_from_feed_item(
            item("b", "Hanneke Keultjes, Sander van Mersbergen"),
            ArticleParseResult(text="Tekst.", summary="Tekst."),
        )
        desk = await repo.upsert_from_feed_item(
            item("c", "Sportredactie"), ArticleParseResult(text="Tekst.", summary="Tekst.")
        )
    assert page_read.article.source_metadata["authors"] == [{"name": "Tim Hartman"}]
    assert page_read.article.source_metadata["author"] == "Tim Hartman"
    assert [w["name"] for w in feed_only.article.source_metadata["authors"]] == [
        "Hanneke Keultjes",
        "Sander van Mersbergen",
    ]
    assert feed_only.article.source_metadata["author"] == "Hanneke Keultjes"
    assert "authors" not in desk.article.source_metadata
    assert desk.article.source_metadata["author"] == "Sportredactie"
    await engine.dispose()
