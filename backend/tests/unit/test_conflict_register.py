"""Conflicten (Story 14.61): the register, the list on Wikipedia, candidates and labels."""

from __future__ import annotations

import pytest

from backend.app.services.conflict_register import (
    RegisterError,
    candidates,
    compare,
    fold,
    item_text,
    labels,
    load_register,
    parse_register,
    read_list,
)


def _entry(**over):
    base = {
        "id": "x",
        "label": "Oorlog in X",
        "soort": "oorlog",
        "klasse": 1,
        "werelddeel": "Europa",
        "landen": ["UA"],
        "betrokken": [],
        "wikipedia": "X war",
        "rij": "X war",
        "fronten": [],
        "woorden": r"\bxland\b",
    }
    base.update(over)
    return base


def test_the_register_in_git_holds_up():
    register = load_register()
    assert len(register) >= 50
    assert "oekraine" in register and "haiti" in register
    assert register["haiti"].label == "Bendeoorlog in Haïti"
    hand = [c for c in register if c.source == "hand"]
    assert {c.id for c in hand} == {"taiwan", "korea", "kosovo"}
    assert all(c.intensity is None for c in hand)
    assert register["afghanistan-pakistan"].goes_before == ("afghanistan", "pakistan")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"soort": "ruzie"}, "onbekende soort"),
        ({"klasse": 7}, "klasse moet"),
        ({"werelddeel": "Atlantis"}, "onbekend werelddeel"),
        ({"landen": ["Oekraine"]}, "onbekende landcode"),
        ({"woorden": "(oekr"}, "compileren niet"),
        ({"woorden": ".*"}, "lege tekst"),
        ({"gaat_voor": ["nergens"]}, "gaat_voor"),
        ({"id": "Hoofd Letters"}, "id moet"),
        ({"klasse": None}, "heeft een klasse"),
    ],
)
def test_a_bad_entry_is_refused(change, message):
    with pytest.raises(RegisterError, match=message):
        parse_register({"conflicten": [_entry(**change)]})


def test_a_duplicate_id_is_refused():
    with pytest.raises(RegisterError, match="twee keer"):
        parse_register({"conflicten": [_entry(), _entry(label="Ander")]})


def test_a_hand_addition_needs_no_class():
    register = parse_register({"conflicten": [_entry(klasse=None, bron="hand")]})
    assert register["x"].intensity is None


def test_fold_takes_accents_off():
    assert fold("Oekraïne en Haïti") == "oekraine en haiti"


def test_candidates_use_word_boundaries():
    register = load_register()
    niger = candidates(item_text("Staatsgreep in Niger: junta sluit grens"), register)
    nigeria = candidates(item_text("Ontvoering van scholieren in Nigeria"), register)
    assert "sahel" in niger and "nigeria" not in niger
    assert "nigeria" in nigeria and "sahel" not in nigeria


def test_candidates_read_headlines_and_names():
    register = load_register()
    text = item_text("Bendes nemen hoofdstad in", None, ["Chaos in Port-au-Prince"], [])
    assert candidates(text, register) == ["haiti"]
    assert "oekraine" in candidates(item_text("Top in Genève", None, [], ["Zelensky"]), register)
    assert candidates(item_text("Kabinet valt over stikstof"), register) == []


def test_labels_specific_first_and_at_most_two():
    register = load_register()
    assert labels(["afghanistan", "afghanistan-pakistan", "pakistan"], register) == [
        "afghanistan-pakistan"
    ]
    size = {"oekraine": 500, "gaza": 300, "iran": 200}
    assert labels(["iran", "gaza", "oekraine"], register, size) == ["oekraine", "gaza"]
    assert labels(["iran-opstanden", "iran", "gaza"], register, size) == ["iran-opstanden", "gaza"]
    assert labels(["onbekend"], register) == []


_WIKITEXT = """== Major wars ==
{| class="wikitable sortable"
|-
! Start !! Conflict !! Continent !! Location
|-
| 2014
| [[Russo-Ukrainian war]]
* [[Russian invasion of Ukraine|Invasion]]
| [[Europe]]
| {{flag|Ukraine}}<br>{{flag|Russia}}
|-
| 2026
| [[Nieuw conflict]]
| [[Africa]]
| {{flag|Chad}}
|}
"""


def test_read_list_and_compare():
    rows = read_list({3: _WIKITEXT})
    assert [r.page for r in rows] == ["Russo-Ukrainian war", "Nieuw conflict"]
    assert rows[0].intensity == 1 and rows[0].start == 2014
    assert rows[0].countries == ["Ukraine", "Russia"]
    assert "Russian invasion of Ukraine" in rows[0].pages
    register = parse_register(
        {
            "conflicten": [
                _entry(
                    id="oekraine",
                    wikipedia="Russo-Ukrainian war",
                    rij="Russo-Ukrainian war",
                    klasse=2,
                ),
                _entry(id="weg", wikipedia="Old war", rij="Old war"),
                _entry(id="voorbij", wikipedia="Ended war", rij="Ended war", tot=2020),
                _entry(id="hand", wikipedia=None, rij=None, klasse=None, bron="hand"),
            ]
        }
    )
    report = compare(rows, register)
    assert [n["rij"] for n in report["new"]] == ["Nieuw conflict"]
    assert [g["id"] for g in report["gone"]] == ["weg"]
    assert report["class"] == [{"id": "oekraine", "label": "Oorlog in X", "was": 2, "nu": 1}]
