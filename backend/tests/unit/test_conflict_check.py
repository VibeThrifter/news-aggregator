"""Conflicten (Story 14.61): the prompt of the conflict check and the check of its answer."""

from __future__ import annotations

from backend.app.llm.conflict_check import (
    CheckItem,
    ConflictCheck,
    ItemVerdict,
    checked,
    conflict_prompt,
)
from backend.app.services.conflict_register import load_register


def _answer(*verdicts):
    return ConflictCheck(oordeel=[ItemVerdict(nr=n, hoort=h, soort=s) for n, h, s in verdicts])


def test_prompt_names_the_conflict_and_numbers_the_items():
    conflict = load_register()["oekraine"]
    prompt = conflict_prompt(
        conflict,
        ["Drones op Kyiv"],
        [CheckItem("Poetin spreekt", ("Poetin spreekt", "Kremlin reageert")), CheckItem("Ander")],
    )
    assert "Conflict: Oorlog in Oekraïne" in prompt
    assert "Waar: Oekraïne" in prompt and "Rusland" in prompt
    assert "- Drones op Kyiv" in prompt
    assert "1. Poetin spreekt\n   - Kremlin reageert" in prompt
    assert "2. Ander" in prompt
    assert "\\n" not in prompt  # line breaks are described in words, never written as \n
    assert "soort" not in prompt.split("Antwoord alleen")[1].split("Berichten")[0]


def test_prompt_with_facets_lists_the_kinds():
    prompt = conflict_prompt(load_register()["haiti"], [], [CheckItem("A")], facets=True)
    assert "- gevechten:" in prompt and '"soort": "gevechten"' in prompt


def test_headlines_are_capped_and_not_repeated():
    item = CheckItem("Titel", ("Titel", "Een", "Twee", "Drie", "Vier"))
    prompt = conflict_prompt(load_register()["haiti"], [], [item])
    assert prompt.count("   - ") == 3 and "Vier" not in prompt


def test_checked_takes_a_full_answer():
    good = checked(_answer((1, True, None), (2, False, None)), 2)
    assert good == {1: (True, None), 2: (False, None)}


def test_checked_refuses_a_missing_double_or_outside_number():
    assert checked(_answer((1, True, None)), 2) is None
    assert checked(_answer((1, True, None), (1, False, None)), 2) is None
    assert checked(_answer((1, True, None), (3, False, None)), 2) is None


def test_checked_facets():
    good = checked(_answer((1, True, "Gevechten"), (2, False, None)), 2, facets=True)
    assert good == {1: (True, "gevechten"), 2: (False, None)}
    assert checked(_answer((1, True, "oorlog"), (2, False, None)), 2, facets=True) is None
    assert checked(_answer((1, True, None), (2, False, None)), 2, facets=True) is None
    # without facets a kind is ignored
    assert checked(_answer((1, True, "oorlog")), 1) == {1: (True, None)}
