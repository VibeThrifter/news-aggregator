"""Nog niet in de krant (Story 14.52): news no newspaper brings, with two independent sources."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.app.services.loose_items import GOVERNMENT, Piece, article_family, judge

NOW = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
WAIT = timedelta(hours=24)


def _piece(family: str, name: str, hours_ago: float, **kwargs) -> Piece:
    return Piece(family, name, NOW - timedelta(hours=hours_ago), **kwargs)


def test_two_other_sources_count_after_the_wait() -> None:
    pieces = [
        _piece(GOVERNMENT, "Politie", 30),
        _piece("talkshow:vandaag inside", "Vandaag Inside", 26),
    ]
    verdict = judge(pieces, now=NOW, wait=WAIT)
    assert verdict.loose
    assert verdict.sources == ("Politie", "Vandaag Inside")


def test_any_newspaper_makes_it_ordinary_news() -> None:
    # Big or small: an item at De Dagelijkse Standaard is in the papers
    pieces = [
        _piece(GOVERNMENT, "Rijksoverheid", 30),
        _piece("talkshow:buitenhof", "Buitenhof", 28),
        _piece("outlet:dds", "De Dagelijkse Standaard", 26, counts=False, paper=True),
    ]
    assert judge(pieces, now=NOW, wait=WAIT).reason == "in_de_krant"


def test_the_papers_get_time_first_and_old_news_is_gone() -> None:
    fresh = [_piece(GOVERNMENT, "Politie", 5), _piece("talkshow:pauw", "Pauw & De Wit", 3)]
    assert judge(fresh, now=NOW, wait=WAIT).reason == "te_vers"
    old = [
        _piece(GOVERNMENT, "Politie", 24 * 9),
        _piece("talkshow:pauw", "Pauw & De Wit", 24 * 8),
    ]
    assert judge(old, now=NOW, wait=WAIT).reason == "te_oud"


def test_the_same_release_at_two_government_senders_is_one_source() -> None:
    pieces = [_piece(GOVERNMENT, "Openbaar Ministerie", 40), _piece(GOVERNMENT, "Politie", 39)]
    assert judge(pieces, now=NOW, wait=WAIT).reason == "een_bron"
    pieces.append(_piece("talkshow:vandaag inside", "Vandaag Inside", 30))
    verdict = judge(pieces, now=NOW, wait=WAIT)
    assert verdict.loose and verdict.sources == ("Openbaar Ministerie", "Vandaag Inside")


def test_a_source_that_does_not_count_is_no_second_source() -> None:
    pieces = [
        _piece("talkshow:buitenhof", "Buitenhof", 30),
        _piece(GOVERNMENT, "Ajax", 28, counts=False),
    ]
    assert judge(pieces, now=NOW, wait=WAIT).reason == "een_bron"


def test_one_publisher_or_one_text_is_one_family() -> None:
    ad = article_family("AD", talkshow=False, publisher="DPG Media", copy_group=None)
    parool = article_family("Het Parool", talkshow=False, publisher="DPG Media", copy_group=None)
    assert ad == parool
    # The same agency text at two publishers is one text
    one = article_family("NieuwRechts", talkshow=False, publisher=None, copy_group=7)
    two = article_family("De Dagelijkse Standaard", talkshow=False, publisher=None, copy_group=7)
    assert one == two
    assert article_family(
        "Buitenhof", talkshow=True, publisher=None, copy_group=None
    ) != article_family("NieuwRechts", talkshow=False, publisher=None, copy_group=None)


def test_a_paper_with_the_same_news_elsewhere() -> None:
    from backend.app.services.loose_items import _cosine, same_news

    # Alike in words is enough; a little less alike needs the same meaning too
    assert same_news(0.31, 0.0)
    assert same_news(0.20, 0.77)  # the cabinet crisis, a short piece
    assert not same_news(0.20, 0.61)  # a CBS figure next to other figures
    assert not same_news(0.17, 0.85)  # other news about the same subject
    # A piece without an embedding (a talk show) never counts on meaning
    assert _cosine(None, b"\x00\x00\x80?") == 0.0
