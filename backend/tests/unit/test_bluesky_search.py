"""The free search for posts on Bluesky (Story 14.50): queries, what is left out, the order."""

from datetime import datetime, timezone

import httpx
import pytest

from backend.app.services.bluesky_search import (
    SEARCH_URL,
    BlueskySearchError,
    is_news_account,
    matched_words,
    queries_for,
    search_bluesky_posts,
    search_params,
    title_words,
)

FIRST = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
TITLE = "Vijf EU-landen kondigen terugkeerhub in Rwanda aan"
LONG = " en dat is een slecht plan voor iedereen die er naartoe moet, vind ik."


def hit(
    rkey: str,
    text: str,
    *,
    handle: str = "iemand.bsky.social",
    at: str = "2026-11-20T15:00:00Z",
    likes: int = 0,
    **record: object,
) -> dict:
    return {
        "uri": f"at://did:plc:abc/app.bsky.feed.post/{rkey}",
        "author": {"handle": handle, "displayName": f"Naam {rkey}"},
        "record": {"text": text, "createdAt": at, **record},
        "likeCount": likes,
    }


def client_for(answers: dict[str, object], asked: list[dict] | None = None) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith(SEARCH_URL)
        params = dict(request.url.params)
        if asked is not None:
            asked.append(params)
        answer = answers.get(params["q"], [])
        if isinstance(answer, int):
            return httpx.Response(answer, json={"error": "nee"})
        return httpx.Response(200, json={"posts": answer})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.app.services.bluesky_search.PAUSE_SECONDS", 0)


def test_title_words_put_names_first() -> None:
    assert title_words(TITLE) == ["Rwanda", "EU", "terugkeerhub", "kondigen", "landen"]
    assert title_words("de het een") == []


def test_three_queries_of_fewer_words() -> None:
    assert queries_for(TITLE) == ["Rwanda EU terugkeerhub", "Rwanda EU", "Rwanda terugkeerhub"]
    assert queries_for("Thunberg wil kapitalisme") == ["Thunberg kapitalisme", "Thunberg"]
    assert queries_for("de het een") == []


def test_search_asks_dutch_posts_in_the_window() -> None:
    params = search_params("Rwanda terugkeerhub", FIRST)
    assert params["lang"] == "nl" and params["sort"] == "top"
    assert params["since"] == "2026-11-19T12:00:00Z"
    assert params["until"] == "2026-11-24T12:00:00Z"


def test_words_count_at_the_start_of_a_word() -> None:
    words = ["Rwanda", "EU", "terugkeerhub"]
    assert matched_words("De terugkeerhubs in Rwanda", words) == 2
    assert matched_words("Nieuw plan", words) == 0


def test_news_account_is_a_handle_on_a_news_domain() -> None:
    assert is_news_account("trouw.nl", {"trouw.nl"})
    assert is_news_account("nieuws.nos.nl", {"nos.nl"})
    assert not is_news_account("trouwfan.bsky.social", {"trouw.nl"})


async def test_search_leaves_out_what_is_no_candidate_and_orders_the_rest() -> None:
    answers = {
        "Rwanda EU terugkeerhub": [
            hit("a1", "De terugkeerhub in Rwanda kost de EU honderden miljoenen" + LONG, likes=3),
            hit("a2", "Een antwoord over Rwanda en de terugkeerhub" + LONG, reply={"root": {}}),
            hit("a3", "Te kort over Rwanda"),
            hit(
                "a4",
                "Rwanda terugkeerhub, maar een week te laat geschreven" + LONG,
                at="2026-11-27T10:00:00Z",
            ),
            hit(
                "a5",
                "Nederland opent terugkeerhub in Rwanda met vier landen" + LONG,
                handle="fd.nl",
            ),
        ],
        "Rwanda EU": [
            hit("a1", "De terugkeerhub in Rwanda kost de EU honderden miljoenen" + LONG, likes=3),
            hit("b1", "De EU en Rwanda praten over handel" + LONG, likes=50),
        ],
        "Rwanda terugkeerhub": [
            hit(
                "c1",
                "Terugkeerhub Rwanda is een pr-stunt www.nrc.nl/nieuws/x" + LONG,
                likes=9,
                facets=[{"features": [{"uri": "https://www.nrc.nl/nieuws/x"}]}],
            ),
            hit(
                "c2",
                "Terugkeerhub Rwanda is een pr-stunt www.ad.nl/y" + LONG,
                likes=1,
                handle="ander.bsky.social",
            ),
        ],
    }
    asked: list[dict] = []
    async with client_for(answers, asked) as client:
        found = await search_bluesky_posts(TITLE, FIRST, news_sites={"fd.nl"}, client=client)
    assert [p["q"] for p in asked] == ["Rwanda EU terugkeerhub", "Rwanda EU", "Rwanda terugkeerhub"]
    # a1 holds three headline words, c1 two with more likes than its copy c2, b1 two with most likes
    assert [p.post_id for p in found] == ["a1", "b1", "c1"]
    assert found[0].url == "https://bsky.app/profile/iemand.bsky.social/post/a1"
    assert found[0].query == "Rwanda EU terugkeerhub"
    assert found[2].links == ("https://www.nrc.nl/nieuws/x",)


async def test_max_posts_cuts_the_list() -> None:
    answers = {
        "Rwanda EU terugkeerhub": [
            hit(f"p{n}", f"Rwanda terugkeerhub nummer {n}" + LONG) for n in range(5)
        ]
    }
    async with client_for(answers) as client:
        found = await search_bluesky_posts(TITLE, FIRST, max_posts=2, client=client)
    assert len(found) == 2


async def test_a_refused_search_is_no_empty_answer() -> None:
    async with client_for({"Rwanda EU terugkeerhub": 403}) as client:
        with pytest.raises(BlueskySearchError):
            await search_bluesky_posts(TITLE, FIRST, client=client)


async def test_a_later_failure_keeps_what_was_found() -> None:
    answers = {
        "Rwanda EU terugkeerhub": [hit("a1", "De terugkeerhub in Rwanda" + LONG)],
        "Rwanda EU": 502,
    }
    asked: list[dict] = []
    async with client_for(answers, asked) as client:
        found = await search_bluesky_posts(TITLE, FIRST, client=client)
    assert [p.post_id for p in found] == ["a1"]
    assert len(asked) == 2
