"""Eén bronnenlijst (INFRA-4): the sources that are no outlet, as the files give them."""

from __future__ import annotations

from backend.app.services.source_list import known_other_sources


def test_every_sender_show_and_platform_has_a_row() -> None:
    rows = {row["source_key"]: row for row in known_other_sources()}
    assert rows["persbericht:politie"]["display_name"] == "Politie"
    assert rows["persbericht:om"]["kind"] == "persbericht"
    assert {"platform:x", "platform:bluesky", "platform:mastodon"} <= rows.keys()
    assert any(key.startswith("talkshow:") for key in rows)
    # A club's match pages are rarely news
    assert rows["persbericht:ajax"]["counts_loose"] is False
    assert rows["persbericht:politie"]["counts_loose"] is True


def test_a_talkshow_the_yaml_switches_off_starts_off() -> None:
    from backend.app.feeds.talkshows import load_talkshows

    shows = {show.id: show.enabled for show in load_talkshows()}
    rows = {row["source_key"]: row for row in known_other_sources() if row["kind"] == "talkshow"}
    assert {key.split(":", 1)[1]: row["enabled"] for key, row in rows.items()} == shows
