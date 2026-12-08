"""Posts on Mastodon (Story 14.50): their address, reading one, and the free hashtag search."""

from datetime import datetime, timezone

import httpx
import pytest

from backend.app.services import social_posts
from backend.app.services.mastodon_search import (
    MastodonSearchError,
    hashtags_for,
    number_at,
    search_mastodon_posts,
)
from backend.app.services.social_posts import (
    PostError,
    PostRef,
    html_text,
    mastodon_links,
    mastodon_post_from_payload,
    parse_post_url,
    post_row,
    read_post,
)

FIRST = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
# Post numbers in the tests: small offsets on a real one
BASE = 117638706608235000
TITLE = "Vijf EU-landen kondigen terugkeerhub in Rwanda aan"
LONG = " en dat is een slecht plan voor iedereen die er naartoe moet, vind ik echt."
CONTENT = (
    '<p>De <a href="https://mastodon.social/tags/terugkeerhub" class="mention hashtag" '
    'rel="tag">#<span>terugkeerhub</span></a> in Rwanda kost veel.<br />Lees '
    '<a href="https://www.migreat.nl/rwanda" rel="nofollow"><span class="invisible">https://www.'
    '</span><span>migreat.nl/rwanda</span></a></p><p>Groet aan <span class="h-card">'
    '<a href="https://todon.nl/@AFA" class="u-url mention">@<span>AFA</span></a></span></p>'
)


def status(number: int, text: str, **fields: object) -> dict:
    body = {
        "id": str(number),
        "url": f"https://todon.nl/@AFA/{BASE + number}",
        "created_at": "2026-11-20T15:00:00.000Z",
        "language": "nl",
        "visibility": "public",
        "content": f"<p>{text}</p>",
        "account": {"acct": "AFA@todon.nl", "username": "AFA", "display_name": "AFA Nederland"},
        "favourites_count": 0,
        "reblogs_count": 0,
    }
    body.update(fields)
    return body


# ---------------------------------------------------------------------- address and reading
def test_a_mastodon_address_is_a_post_with_its_server() -> None:
    ref = parse_post_url("https://mastodon.nl/@paulvermast/117630356256000480")
    assert ref == PostRef(
        "mastodon", "paulvermast@mastodon.nl", "117630356256000480", "mastodon.nl"
    )
    assert ref.url == "https://mastodon.nl/@paulvermast/117630356256000480"
    shown = parse_post_url("https://mastodon.social/@AFA@todon.nl/117638706608235447")
    assert shown.handle == "AFA@todon.nl" and shown.host == "mastodon.social"
    assert shown.url == "https://mastodon.social/@AFA@todon.nl/117638706608235447"
    assert parse_post_url("https://x.com/SGPnieuws/status/2122972135354253411").platform == "x"
    assert parse_post_url("https://medium.com/@iemand/een-verhaal-1a2b3c") is None


def test_html_text_and_links_of_a_post() -> None:
    assert html_text(CONTENT) == (
        "De #terugkeerhub in Rwanda kost veel.\nLees https://www.migreat.nl/rwanda\nGroet aan @AFA"
    )
    assert mastodon_links(CONTENT, {"url": "https://www.migreat.nl/rwanda"}) == [
        "https://www.migreat.nl/rwanda"
    ]


def test_a_post_is_stored_under_its_address_on_the_writers_server() -> None:
    seen_on = parse_post_url("https://mastodon.social/@AFA@todon.nl/999999999")
    payload = status(
        447,
        "x",
        content=CONTENT,
        in_reply_to_id="5",
        account={
            "acct": "AFA@todon.nl",
            "display_name": "AFA  Nederland",
            "note": "<p>Antifascistische actie</p>",
            "followers_count": 1200,
        },
    )
    post = mastodon_post_from_payload(seen_on, payload)
    assert post.ref.url == "https://todon.nl/@AFA/117638706608235447"
    assert post.name == "AFA Nederland" and post.bio == "Antifascistische actie"
    assert post.followers == 1200 and post.reply is True
    row = post_row(11682, post, found_by="mastodon")
    assert row["source"] == "mastodon" and row["doc_type"] == "Bericht op Mastodon"
    assert row["details"]["post"]["handle"] == "AFA@todon.nl"


async def test_read_post_asks_the_server_in_the_address(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    async def public(host: str) -> bool:
        return host != "intern.lan"

    monkeypatch.setattr("backend.app.services.source_suggestions.is_public_host", public)

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if request.url.path.endswith("/404"):
            return httpx.Response(404)
        return httpx.Response(200, json=status(447, "De terugkeerhub" + LONG))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        post = await read_post("https://todon.nl/@AFA/117638706608235447", client)
        assert post.text.startswith("De terugkeerhub") and post.ref.platform == "mastodon"
        with pytest.raises(PostError):
            await read_post("https://todon.nl/@AFA/404", client)
        with pytest.raises(PostError):
            await read_post("https://intern.lan/@AFA/117638706608235447", client)
    assert asked[0] == "https://todon.nl/api/v1/statuses/117638706608235447"
    assert all("intern.lan" not in url for url in asked)


def test_mastodon_is_a_post_source() -> None:
    assert "mastodon" in social_posts.POST_SOURCES and "mastodon" in social_posts.FOUND_BY


# ---------------------------------------------------------------------- search
@pytest.fixture
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.app.services.mastodon_search.PAUSE_SECONDS", 0)


def test_hashtags_are_the_most_distinctive_headline_words() -> None:
    assert hashtags_for(TITLE) == ["rwanda", "eu", "terugkeerhub"]
    assert hashtags_for("Kabinet-Jetten gaat door met hulp van Buma") == [
        "kabinet",
        "jetten",
        "buma",
    ]
    assert hashtags_for("de het een") == []


def test_number_at_holds_the_time() -> None:
    assert int(number_at(FIRST)) >> 16 == int(FIRST.timestamp() * 1000)


async def test_search_keeps_dutch_posts_with_two_headline_words(no_pause: None) -> None:
    rwanda = [
        status(
            1, "De terugkeerhub in Rwanda kost de EU honderden miljoenen" + LONG, favourites_count=4
        ),
        status(2, "Rwanda en de terugkeerhub, in het Engels" + LONG, language="en"),
        status(3, "Een antwoord over Rwanda en de terugkeerhub" + LONG, in_reply_to_id="9"),
        status(4, "Nieuwsbot: terugkeerhub Rwanda" + LONG, account={"acct": "bot", "bot": True}),
        status(5, "Alleen Rwanda, verder niets over het plan" + LONG),
        status(
            6, "Rwanda terugkeerhub, maar een week later" + LONG, created_at="2026-11-27T10:00:00Z"
        ),
        status(7, "Rwanda terugkeerhub via Misskey" + LONG, url="https://misskey.io/notes/9abc"),
        status(8, "Rwanda en de terugkeerhub: te kort"),
    ]
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(f"{request.url.host}{request.url.path}")
        if request.url.path.endswith("/rwanda"):
            return httpx.Response(200, json=rwanda if "max_id" in request.url.params else [])
        if request.url.path.endswith("/terugkeerhub") and request.url.host == "mastodon.nl":
            # The same post through the Dutch server, and an older one that ends the timeline
            return httpx.Response(
                200,
                json=[
                    status(1, "De terugkeerhub in Rwanda kost de EU honderden miljoenen" + LONG),
                    status(10, "Te oud" + LONG, created_at="2026-11-10T10:00:00Z"),
                ],
            )
        return httpx.Response(200, json=[])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await search_mastodon_posts(TITLE, FIRST, client=client)
    assert [post.url for post in found] == ["https://todon.nl/@AFA/117638706608235001"]
    assert found[0].handle == "AFA@todon.nl" and found[0].query == "#rwanda"
    assert found[0].matched == 3 and found[0].likes == 4
    assert "mastodon.social/api/v1/timelines/tag/rwanda" in asked
    assert "mastodon.nl/api/v1/timelines/tag/terugkeerhub" in asked


async def test_search_fails_loudly_only_when_no_server_answers(no_pause: None) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(down)) as client:
        with pytest.raises(MastodonSearchError):
            await search_mastodon_posts(TITLE, FIRST, client=client)

    def half(request: httpx.Request) -> httpx.Response:
        if request.url.host == "mastodon.nl":
            return httpx.Response(503)
        return httpx.Response(200, json=[status(1, "Terugkeerhub in Rwanda" + LONG)])

    async with httpx.AsyncClient(transport=httpx.MockTransport(half)) as client:
        found = await search_mastodon_posts(TITLE, FIRST, client=client)
    assert [post.url for post in found] == ["https://todon.nl/@AFA/117638706608235001"]
