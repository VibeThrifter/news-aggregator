"""Journalistieke maatstaven (Story 14.44): only findings the article's text carries are kept."""

from __future__ import annotations

from backend.app.llm.schemas import ArticleStandards, CriticalPayload
from backend.app.services.standards import (
    ArticleText,
    check_standards,
    correction_in,
    kind_of,
    stands_in,
)

BODY = (
    "Oud-medewerkers beschuldigen directeur Jan de Vries van intimidatie op de werkvloer. "
    "Volgens hen schreeuwde hij regelmatig tegen stagiairs. "
    "De Vries laat in een reactie weten dat hij de verwijten „volstrekt onjuist” vindt. "
    "Het is een schandalige gang van zaken bij het bedrijf, dat al jaren subsidie krijgt. "
) * 3  # long enough to count as a complete text


def article(**overrides) -> ArticleText:
    values = dict(
        article_id=1,
        url="https://www.example.nl/nieuws/directeur-beschuldigd",
        source_name="Voorbeeldkrant",
        body=BODY,
    )
    values.update(overrides)
    return ArticleText(**values)


def item(**overrides) -> dict:
    values = {
        "article_url": "https://example.nl/nieuws/directeur-beschuldigd/",
        "soort": "nieuws",
        "wederhoor": [],
        "mening_eigen_stem": [],
    }
    values.update(overrides)
    return values


HEARING_YES = {
    "zin": "Oud-medewerkers beschuldigen directeur Jan de Vries van intimidatie",
    "wie": "Jan de Vries",
    "door": "oud-medewerkers",
    "reactie_zin": (
        'De Vries laat in een reactie weten dat hij de verwijten "volstrekt onjuist" vindt'
    ),
    "reactie": "ja",
}


def test_stands_in_normalises_quotes_case_and_spaces():
    assert stands_in(
        'de vries laat in een reactie weten dat hij de verwijten "volstrekt onjuist"', BODY
    )
    assert stands_in("Volgens  hen schreeuwde hij regelmatig", BODY)


def test_stands_in_rejects_invented_or_too_short_sentences():
    assert not stands_in("De Vries ontkent alles en stapt naar de rechter", BODY)
    assert not stands_in("De Vries", BODY)
    assert not stands_in("", BODY)


def test_stands_in_accepts_parts_joined_by_an_ellipsis_in_order():
    assert stands_in(
        "Oud-medewerkers beschuldigen directeur … schreeuwde hij regelmatig tegen stagiairs", BODY
    )
    assert not stands_in(
        "schreeuwde hij regelmatig tegen stagiairs … Oud-medewerkers beschuldigen directeur Jan",
        BODY[:300],
    )


def test_hearing_with_reaction_is_kept_and_url_matches_loosely():
    kept, counts = check_standards([item(wederhoor=[HEARING_YES])], [article()])
    assert len(kept) == 1
    entry = kept[0]
    assert entry["article_id"] == 1
    assert entry["wederhoor"][0]["reactie"] == "ja"
    assert entry["wederhoor"][0]["reactie_zin"].startswith("De Vries laat")
    assert counts["hearings_given"] == 1 and counts["hearings_kept"] == 1


def test_reaction_needs_its_sentence_in_the_text():
    invented = dict(
        HEARING_YES, reactie_zin="De Vries noemt de verwijten laster en stapt naar de rechter"
    )
    kept, counts = check_standards([item(wederhoor=[invented])], [article()])
    assert kept == []
    assert counts["hearings_kept"] == 0


def test_no_reaction_only_when_the_whole_text_was_read():
    no = dict(HEARING_YES, wie="het bedrijf", reactie="nee", reactie_zin="")
    kept, _ = check_standards([item(wederhoor=[no])], [article()])
    assert kept[0]["wederhoor"][0]["reactie"] == "nee"
    for partial in (article(clipped=True), article(reduced=True), article(body=BODY[:400])):
        kept, _ = check_standards([item(wederhoor=[no])], [partial])
        assert kept == []


def test_no_reaction_dropped_when_the_accused_answers_elsewhere_in_the_article():
    no = dict(HEARING_YES, reactie="nee", reactie_zin="")
    kept, _ = check_standards([item(wederhoor=[no, HEARING_YES])], [article()])
    assert [h["reactie"] for h in kept[0]["wederhoor"]] == ["ja"]


def test_refusal_and_not_reachable_are_reactions():
    body = BODY + " Het bedrijf was niet bereikbaar voor commentaar. "
    unreachable = dict(
        HEARING_YES,
        wie="het bedrijf",
        reactie="niet bereikbaar",
        reactie_zin="Het bedrijf was niet bereikbaar voor commentaar",
    )
    kept, _ = check_standards([item(wederhoor=[unreachable])], [article(body=body)])
    assert kept[0]["wederhoor"][0]["reactie"] == "niet_bereikbaar"


def test_opinion_has_no_hearing_and_no_own_voice_finding():
    opinion = {
        "zin": "Het is een schandalige gang van zaken bij het bedrijf",
        "oordeel": "schandalig",
    }
    by_model = item(soort="opinie", wederhoor=[HEARING_YES], mening_eigen_stem=[opinion])
    assert check_standards([by_model], [article()])[0] == []
    # An opinion rubric in the URL wins over the model's "nieuws"
    column = article(url="https://www.ad.nl/commentaar/de-directeur-moet-weg~a1b2c3/")
    by_url = item(article_url=column.url, wederhoor=[HEARING_YES], mening_eigen_stem=[opinion])
    assert check_standards([by_url], [column])[0] == []


def test_report_of_a_meeting_has_no_hearing_but_own_voice_counts():
    opinion = {
        "zin": "Het is een schandalige gang van zaken bij het bedrijf",
        "oordeel": "schandalig",
    }
    kept, _ = check_standards(
        [item(soort="verslag", wederhoor=[HEARING_YES], mening_eigen_stem=[opinion])], [article()]
    )
    assert kept[0]["soort"] == "verslag"
    assert kept[0]["wederhoor"] == []
    assert kept[0]["mening_eigen_stem"][0]["oordeel"] == "schandalig"


def test_foreign_article_and_unknown_url_get_nothing():
    foreign = article(is_international=True)
    assert check_standards([item(wederhoor=[HEARING_YES])], [foreign])[0] == []
    other = item(article_url="https://elders.nl/iets-anders", wederhoor=[HEARING_YES])
    assert check_standards([other], [article()])[0] == []


def test_duplicates_and_caps():
    twice = [HEARING_YES, dict(HEARING_YES)]
    kept, _ = check_standards([item(wederhoor=twice)], [article()])
    assert len(kept[0]["wederhoor"]) == 1


def test_correction_note_without_ai():
    body = (
        BODY
        + "\nIn een eerdere versie van dit artikel stond dat De Vries ontslagen was."
        + " Dat klopt niet."
    )
    assert correction_in(body).startswith("In een eerdere versie van dit artikel")
    assert correction_in("Een rectificatie eisen kan bij de rechter.") is None
    kept, _ = check_standards([], [article(body=body)])
    assert kept[0]["rectificatie"].startswith("In een eerdere versie")
    assert kept[0]["wederhoor"] == []


def test_kind_of_defaults_to_news():
    assert kind_of(article(), "") == "nieuws"
    assert kind_of(article(), "Verslag") == "verslag"
    assert kind_of(article(), "iets") == "nieuws"


def test_schema_accepts_nulls_and_models_as_input():
    payload = CriticalPayload.model_validate(
        {
            "maatstaven": [
                {
                    "article_url": "https://example.nl/nieuws/directeur-beschuldigd",
                    "soort": None,
                    "wederhoor": [dict(HEARING_YES, door=None, reactie_zin=None)],
                    "mening_eigen_stem": None,
                }
            ]
        }
    )
    standards = payload.maatstaven[0]
    assert isinstance(standards, ArticleStandards)
    assert standards.soort == "" and standards.mening_eigen_stem == []
    assert standards.wederhoor[0].door == ""
    assert CriticalPayload.model_validate({"maatstaven": None}).maatstaven == []
    # check_standards takes the pydantic models too
    kept, _ = check_standards(payload.maatstaven, [article()])
    assert kept == []  # reactie "ja" without its sentence (null) is not kept


def test_the_model_does_not_see_maatstaven_while_the_standards_are_off() -> None:
    from backend.app.core.config import Settings
    from backend.app.llm.schemas import CriticalPayload, CriticalPayloadNoStandards

    assert "maatstaven" in CriticalPayload.model_json_schema()["properties"]
    off = CriticalPayloadNoStandards.model_json_schema()["properties"]
    assert "maatstaven" not in off and "authority_analysis" in off
    # an answer that still has them validates, and the field defaults to empty
    assert CriticalPayloadNoStandards.model_validate({}).maatstaven == []
    assert Settings.model_fields["standards_enabled"].default is False
