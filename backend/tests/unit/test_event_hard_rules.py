"""The hard rules of the event assignment that keep candidates from the LLM (2026-12-09)."""

import pytest

from backend.app.services.event_service import _detect_sport_category, _sports_rule_applies


@pytest.mark.parametrize(
    "text",
    [
        "De prijs van het bewijs",  # "ijs"
        "Een partij in het parlement",  # "par"
        "Een reset van de dataset",  # "set"
        "Het retourtje en de sticker",  # "tour", "stick"
        "De klantenservice van de potentiële koper",  # "service", "pot"
    ],
)
def test_a_sports_word_inside_another_word_is_no_sport(text: str) -> None:
    assert _detect_sport_category(text) == set()


def test_whole_sports_words_still_count() -> None:
    assert _detect_sport_category("Schaatsen op het ijs in Thialf") == {"schaatsen"}
    assert _detect_sport_category("Verstappen wint de Grand Prix") == {"formule 1"}
    assert "tennis" in _detect_sport_category("Zege op Wimbledon na een tiebreak")


@pytest.mark.parametrize(
    ("article_type", "event_type", "applies"),
    [
        ("sports", "sports", True),
        ("sports", None, True),
        (None, "sports", True),
        ("sports", "", True),
        ("legal", "legal", False),
        ("politics", "sports", False),
        ("international", None, False),
        (None, None, False),
    ],
)
def test_the_sports_rule_is_for_sports_news(article_type, event_type, applies: bool) -> None:
    assert _sports_rule_applies(article_type, event_type) is applies
