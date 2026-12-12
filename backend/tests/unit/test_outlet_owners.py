"""Eigenaar in de analyse (2026-12-11): the owner of a title only when the news is about its group."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from backend.app.llm.prompt_builder import OWNER_NOTE, ArticleCapsule, PromptBuilder
from backend.app.services.outlet_owners import Holdings, groups_in_news, name_forms


@dataclass
class _Piece:
    title: str
    source_name: str = "NOS"
    entities: list[str] = field(default_factory=list)
    is_international: bool = False


def _dpg() -> Holdings:
    group = Holdings("DPG Media")
    group.companies |= name_forms("DPG Media") | name_forms("Sanoma Nederland")
    for title in ("AD (Algemeen Dagblad)", "de Volkskrant", "Trouw", "De Morgen", "RTL Nieuws"):
        group.titles |= name_forms(title)
    return group


def test_name_forms_split_the_models_names_as_a_headline_writes_them() -> None:
    assert name_forms("AD (Algemeen Dagblad)") == {"AD", "Algemeen Dagblad"}
    assert name_forms("de Volkskrant") == {"de Volkskrant", "Volkskrant"}
    assert "DPG" in name_forms("DPG Media")
    # "Morgen ..." starts many headlines; De Morgen keeps its article
    assert name_forms("De Morgen") == {"De Morgen"}


def test_news_about_the_group_or_its_title_counts() -> None:
    holdings = {"DPG Media": _dpg()}
    assert groups_in_news([_Piece("DPG Media schrapt 200 banen")], holdings) == {
        "DPG Media": ["DPG Media"]
    }
    assert groups_in_news([_Piece("Ophef over column in de Volkskrant")], holdings) == {
        "DPG Media": ["de Volkskrant"]
    }
    # A company in the entities of a text counts, a title there does not ("meldt RTL Nieuws")
    assert groups_in_news([_Piece("Overname", entities=["Sanoma Nederland"])], holdings)
    assert groups_in_news([_Piece("Kabinet valt", entities=["RTL Nieuws", "AD"])], holdings) == {}
    assert groups_in_news([_Piece("Hoofdredacteur Trouw stapt op")], holdings)
    assert groups_in_news([_Piece("Rechter: column in de Volkskrant was smadelijk")], holdings)


def test_a_title_cited_as_the_source_or_inside_a_name_does_not_count() -> None:
    """Live headlines of 2026-10/11: "Volkskrant: 'Kabinet-Jetten stabieler …'", "Café Parool over
    dakloosheid" (a podcast)."""

    holdings = {"DPG Media": _dpg()}
    for headline in (
        "Volkskrant: 'Kabinet-Jetten stabieler dan voorgangers'",
        "Kabinet wil btw omhoog, meldt RTL Nieuws",
        "Kabinet wil btw omhoog, volgens het AD",
        "Café Trouw over dakloosheid",
    ):
        assert groups_in_news([_Piece(headline)], holdings) == {}, headline


def test_ordinary_news_and_ordinary_words_do_not_count() -> None:
    holdings = {"DPG Media": _dpg()}
    assert groups_in_news([_Piece("Kabinet wil btw omhoog")], holdings) == {}
    # Case and whole words: the word "trouw", "trouwen", a lower-case "ad"
    assert groups_in_news([_Piece("Kamerleden trouw aan de partij")], holdings) == {}
    assert groups_in_news([_Piece("Stel gaat trouwen in Den Haag")], holdings) == {}
    assert groups_in_news([_Piece("Morgen begint de staking")], holdings) == {}
    # A foreign headline is not read
    assert groups_in_news([_Piece("DPG Media buys", is_international=True)], holdings) == {}


def test_a_title_of_the_group_says_its_owner_and_the_prompt_explains_it() -> None:
    def capsule(article_id: int, source: str, owner: str | None) -> ArticleCapsule:
        moment = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
        return ArticleCapsule(
            article_id=article_id, title="DPG Media schrapt banen", url=f"https://x.nl/{article_id}",
            spectrum="center", source_name=source, source_type="private_media",
            published_at=moment, fetched_at=moment, summary="", text="Tekst.", entities=[],
            owner=owner,
        )

    builder = PromptBuilder.__new__(PromptBuilder)
    block = builder._format_article_capsules([capsule(1, "AD", "DPG Media"), capsule(2, "NOS", None)])
    assert "Bron: AD | Spectrum: center | Type: private_media | Eigenaar: DPG Media" in block
    assert block.count("Eigenaar: ") == 2  # the note and the AD's line, not the NOS's
    assert OWNER_NOTE in block

    plain = builder._format_article_capsules([capsule(1, "AD", None)])
    assert OWNER_NOTE not in plain and "Eigenaar" not in plain
