"""Doorzoeken in rondes (Story 14.53): the questions of an analysis and the round's rules."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from backend.app.services.event_questions import (
    PRIORITY_NAMED_CLAIM,
    PRIORITY_REST,
    PRIORITY_VOICE,
    plan_sync,
    questions_of,
    same_question,
)
from backend.app.services.research_rounds import (
    LEVELS,
    ROUND_GAP,
    lead_ids,
    mentions,
    next_step,
    same_voice,
    voice_names,
)

NOW = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)

INSIGHT = {
    "coverage_gaps": [
        {
            "kind": "stem",
            "perspective": "Openbaar Ministerie",
            "description": "Het OM spreekt niet.",
        },
        {"kind": "context", "perspective": "Wanneer de verdachte naar Marokko vluchtte"},
        {"kind": "stem", "perspective": "Het Openbaar Ministerie (woordvoerder)"},
        {"perspective": ""},
    ],
    "unsubstantiated_claims": [
        {
            "claim": "De brug is onherstelbaar beschadigd",
            "source_in_article": "Minister Tom Berendsen",
        },
        {"claim": "Topman werkt aan terugkeer", "source_in_article": "RTL Nieuws (kop)"},
    ],
    "contradictions": [
        {
            "topic": "Aantal gewonden",
            "claim_a": {"summary": "Vijf."},
            "claim_b": {"summary": "Zeven."},
        }
    ],
}


def test_an_analysis_gives_its_open_questions_once_each() -> None:
    questions = questions_of(INSIGHT)
    assert [(q.kind, q.priority) for q in questions] == [
        ("stem", PRIORITY_VOICE),
        ("context", PRIORITY_REST),
        # A claim of someone with a name goes first; an outlet's own headline is no person
        ("bewering", PRIORITY_NAMED_CLAIM),
        ("bewering", PRIORITY_REST),
        ("tegenspraak", 20),
    ]
    assert questions[0].details["description"] == "Het OM spreekt niet."
    assert len({q.key for q in questions}) == len(questions)


def test_another_wording_is_the_same_question() -> None:
    assert same_question("Openbaar Ministerie", "Het Openbaar Ministerie (woordvoerder)")
    assert not same_question("Openbaar Ministerie", "Advocaat van de verdachte")


def test_a_new_analysis_adds_answers_and_drops() -> None:
    existing = [
        SimpleNamespace(kind="stem", question="Openbaar Ministerie", status="niets"),
        SimpleNamespace(kind="stem", question="Burgemeester van Rotterdam", status="gevonden"),
        SimpleNamespace(kind="context", question="De kosten van de operatie", status="open"),
        SimpleNamespace(kind="stem", question="Vakbond FNV", status="niets"),
    ]
    new, answered, dropped = plan_sync(existing, questions_of(INSIGHT))
    # The OM is still asked: the same row, not a new question
    assert "Openbaar Ministerie" not in [q.question for q in new]
    assert [row.question for row in answered] == ["Burgemeester van Rotterdam"]
    assert [row.question for row in dropped] == ["De kosten van de operatie"]
    # Searched and nothing found stays as it is, also when the analysis no longer asks
    assert existing[3] not in answered + dropped


def test_a_party_counts_only_when_it_speaks_or_wrote_the_text() -> None:
    assert voice_names("Politie en Openbaar Ministerie (woordvoerders)") == [
        "politie en openbaar ministerie",
        "politie",
        "openbaar ministerie",
    ]
    speaks = "Het Openbaar Ministerie laat weten dat het de uitzending gaat bekijken."
    named = "De verdachte is door het Openbaar Ministerie gedagvaard voor de zitting van morgen."
    assert (mentions("stem", "Politie en Openbaar Ministerie", {}, speaks) or "").startswith(
        "aan het woord"
    )
    assert mentions("stem", "Politie en Openbaar Ministerie", {}, named) is None
    # Its own press release or post
    assert mentions(
        "stem", "Openbaar Ministerie", {}, "Het OM eist twaalf jaar.", author="Openbaar Ministerie"
    )
    # Someone else with the same surname, or a ministry instead of "the Russian authorities"
    assert not same_voice("coleen rooney", "rooney")
    assert not same_voice("russische autoriteiten", "tom berendsen van buitenlandse zaken")


def test_a_claim_needs_most_of_its_subject_words_and_common_words_do_not_count() -> None:
    claim = "Rwanda heeft niet altijd het beste trackrecord bij mensenrechten"
    text = "Volgens het Kamerlid heeft Rwanda geen goed trackrecord als het om mensenrechten gaat."
    assert mentions("bewering", claim, {}, text) == "noemt rwanda, trackrecord, mensenrechten"
    assert mentions("bewering", claim, {}, text, common={"rwanda", "mensenrechten"}) is None
    assert mentions("bewering", claim, {}, "De Kamer debatteerde over Rwanda.") is None


def test_levels_grow_and_only_the_deepest_may_pay() -> None:
    assert [LEVELS[name].rounds for name in ("zuinig", "normaal", "diep")] == [1, 2, 3]
    assert LEVELS["zuinig"].analyses == 0 and LEVELS["zuinig"].routes == ("own", "documents")
    assert [name for name, level in LEVELS.items() if level.paid] == ["diep"]


def test_when_an_item_gets_another_round() -> None:
    level = LEVELS["normaal"]
    done = SimpleNamespace(stopped=None, finished_at=NOW - ROUND_GAP - timedelta(minutes=1))
    assert next_step(level, [], NOW) == (True, "")
    assert next_step(level, [done], NOW) == (True, "")
    fresh = SimpleNamespace(stopped=None, finished_at=NOW - timedelta(minutes=5))
    assert next_step(level, [fresh], NOW) == (False, "wacht")
    assert next_step(level, [done, done], NOW) == (False, "max_rounds")
    stopped = SimpleNamespace(stopped="nothing_found", finished_at=NOW - timedelta(hours=3))
    assert next_step(level, [stopped], NOW) == (False, "gestopt")
    # A round asked for with "Zoek verder" is extra: it ends nothing and counts for nothing
    asked = SimpleNamespace(
        stopped="nothing_found", finished_at=NOW - timedelta(hours=3), reason="request"
    )
    assert next_step(level, [asked], NOW) == (True, "")
    assert next_step(level, [done, asked], NOW) == (True, "")
    assert next_step(level, [done, done, asked], NOW) == (False, "max_rounds")


def test_top_stories_are_the_last_day_with_most_outlets() -> None:
    def row(event_id: int, outlets: int, hours: float, main: bool = True) -> SimpleNamespace:
        return SimpleNamespace(
            id=event_id, outlets=outlets, main=main, first_seen_at=NOW - timedelta(hours=hours)
        )

    rows = [
        row(1, 9, 3),
        row(2, 12, 30),
        row(3, 7, 5),
        row(4, 8, 2, main=False),
        row(5, 6, 1),
        row(6, 2, 1),
    ]
    assert lead_ids(rows, NOW) == {1, 3, 5}


def test_the_record_of_the_debate_supports_no_claim() -> None:
    from backend.app.services.research_rounds import debate_record

    assert debate_record(
        "https://www.tweedekamer.nl/kamerstukken/plenaire_verslagen/detail/2026-2027/26",
        "Plenaire verslagen",
    )
    assert debate_record("https://zoek.officielebekendmakingen.nl/h-tk-20262027-26-3.html", None)
    assert not debate_record(
        "https://zoek.officielebekendmakingen.nl/kst-36800-12.html", "Brief van de minister"
    )
