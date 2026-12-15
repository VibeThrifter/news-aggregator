"""Story 14.59: the origin of the factual analysis is kept only when its sentence stands in the article."""

from __future__ import annotations

from backend.app.llm.origin import (
    HOW,
    OriginArticle,
    check_origin,
    find_sentence,
    with_origin_block,
)
from backend.app.llm.schemas import FactualPayload, FactualPayloadNoOrigin

TEXT = (
    "Vijf Europese landen gaan uitgeprocedeerde asielzoekers naar Rwanda sturen. Dat maakten de "
    "regeringen maandag bekend op een persconferentie in Wenen. De minister was er niet bij."
)
ARTICLES = [OriginArticle(url="https://www.nu.nl/politiek/1/rwanda.html", text=TEXT)]


def origin(**overrides):
    raw = {
        "wie": "Vijf Europese regeringen",
        "hoe": "persconferentie",
        "zin": "Dat maakten de regeringen maandag bekend op een persconferentie in Wenen.",
        "article_url": "https://nu.nl/politiek/1/rwanda.html/",
        "eerder_bij": None,
    }
    raw.update(overrides)
    return raw


def test_kept_with_the_articles_own_sentence_and_address() -> None:
    kept, reason = check_origin(
        origin(zin="maakten de regeringen bekend op een persconferentie in Wenen"), ARTICLES
    )
    assert reason is None
    assert kept == {
        "wie": "Vijf Europese regeringen",
        "hoe": "persconferentie",
        "zin": "Dat maakten de regeringen maandag bekend op een persconferentie in Wenen.",
        "article_url": "https://www.nu.nl/politiek/1/rwanda.html",
    }


def test_left_out_with_a_reason() -> None:
    assert check_origin(None, ARTICLES) == (None, "null")
    assert check_origin(origin(hoe="lek"), ARTICLES) == (None, "hoe niet in de lijst")
    assert check_origin(origin(wie=""), ARTICLES) == (None, "wie ontbreekt")
    assert check_origin(origin(article_url="https://nos.nl/x"), ARTICLES) == (
        None,
        "artikel niet in dit nieuws",
    )
    made_up = origin(
        zin="Een woordvoerder van Rwanda bevestigde het deal tegenover de NOS gisteren."
    )
    assert check_origin(made_up, ARTICLES) == (None, "zin staat niet in het artikel")


def test_spelling_of_the_kind_and_earlier_medium() -> None:
    kept, _ = check_origin(origin(hoe="Persconferentie.", eerder_bij="het ANP"), ARTICLES)
    assert kept["hoe"] == "persconferentie"
    assert kept["eerder_bij"] == "het ANP"
    kept, _ = check_origin(origin(eerder_bij="null"), ARTICLES)
    assert "eerder_bij" not in kept


def test_two_sentences_in_a_row() -> None:
    sentence = "landen gaan asielzoekers naar Rwanda sturen, maakten de regeringen maandag bekend"
    assert find_sentence(sentence, TEXT).startswith("Vijf Europese landen")


def test_the_block_and_the_schema() -> None:
    prompt = with_origin_block("PROMPT")
    assert prompt.startswith("PROMPT\n\nOORSPRONG")
    for how in HOW:
        assert how in prompt
    assert "oorsprong" in FactualPayload.model_json_schema()["properties"]
    assert "oorsprong" not in FactualPayloadNoOrigin.model_json_schema()["properties"]
    # Anything but an object is no origin, and never fails the analysis
    payload = FactualPayload.model_validate({"summary": "x" * 120, "oorsprong": "onbekend"})
    assert payload.oorsprong is None
