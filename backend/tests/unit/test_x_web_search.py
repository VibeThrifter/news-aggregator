"""The free search for posts on X through Google (Story 14.50): queries, links, window."""

from datetime import datetime, timezone

from backend.app.services.x_web_search import (
    in_window,
    post_time,
    queries_for,
    status_links,
    title_words,
)

FIRST = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)


def test_post_time_comes_from_the_number() -> None:
    assert post_time("2123426540016808092").strftime("%Y-%m-%d %H:%M") == "2026-11-19 14:41"


def test_title_words_put_names_first_and_split_compounds() -> None:
    words = title_words("Vijf EU-landen kondigen terugkeerhub in Rwanda aan")
    assert words[:2] == ["Rwanda", "EU"]
    assert "terugkeerhub" in words and "in" not in words and "Vijf" not in words


def test_queries_ask_x_with_and_without_dates() -> None:
    queries = queries_for("FvD royeert zes leden na neonazi-documentaire", FIRST)
    assert queries[0] == "site:x.com FvD documentaire royeert after:2026-11-18 before:2026-11-24"
    assert all(query.startswith("site:x.com FvD") for query in queries)
    assert any("after:" not in query for query in queries)
    assert queries_for("de het een", FIRST) == []


def test_status_links_reads_each_post_once() -> None:
    text = (
        "https://x.com/ZEMBLA/status/2125912204742410241 "
        "https%3A%2F%2Ftwitter.com%2FZEMBLA%2Fstatus%2F2125912204742410241 "
        "https://x.com/SGPnieuws https://x.com/i/status/2125912204742410999"
    )
    assert status_links(text) == [("ZEMBLA", "2125912204742410241")]


def test_window_is_a_day_before_to_four_days_after() -> None:
    assert in_window("2123426540016808092", FIRST)
    assert not in_window("2125912204742410241", FIRST)
    assert not in_window("2122055721319838199", FIRST)
