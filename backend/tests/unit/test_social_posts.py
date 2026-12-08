"""Op X en Bluesky (Story 14.50): a post as a small source of a news item."""

from datetime import datetime, timezone

import httpx
import pytest

from backend.app.llm.prompt_builder import (
    POST_NOTE,
    POST_TEXT_CHARS,
    POSTS_IN_PROMPT,
    PostCapsule,
    _format_posts,
    _pick_posts,
    _post_capsule,
    _with_posts,
)
from backend.app.services.background_documents import OTHER_JOB_SOURCES
from backend.app.services.social_posts import (
    POST_SOURCES,
    TITLE_CHARS,
    Post,
    PostError,
    PostRef,
    apply_mirror,
    bluesky_post_from_payload,
    parse_post_url,
    post_details,
    post_row,
    read_post,
    x_post_from_payload,
)

X_URL = "https://x.com/SGPnieuws/status/2122972135354253411"
X_PAYLOAD = {
    "__typename": "Tweet",
    "text": 'Te veel eigen inschattingen…\n\n"Kabinet, ga de oppositie nu niet wéér vertellen '
    'hoe het moet!"\n\nAldus @chris_stoffer. Lees https://t.co/abc123 🔗 https://t.co/QZC63jQgae',
    "created_at": "2026-11-18T08:36:14.000Z",
    "user": {"name": "SGP", "screen_name": "SGPnieuws"},
    "entities": {
        "urls": [
            {"url": "https://t.co/abc123", "expanded_url": "https://sgp.nl/actueel/lijmpoging"}
        ],
        "media": [{"url": "https://t.co/QZC63jQgae"}],
    },
}
BLUESKY_URL = "https://bsky.app/profile/merijnoudenampsen.org/post/3n2g7dieqvc2t"
BLUESKY_THREAD = {
    "thread": {
        "post": {
            "author": {"handle": "merijnoudenampsen.org", "displayName": "Merijn Oudenampsen"},
            "record": {
                "text": "Ik weet niet hoor. D66 zit ongeveer in hetzelfde schuitje.",
                "createdAt": "2026-11-16T09:22:59.115Z",
                "facets": [
                    {
                        "features": [
                            {"$type": "app.bsky.richtext.facet#link", "uri": "https://peil.nl/x"}
                        ]
                    }
                ],
            },
            "embed": {
                "$type": "app.bsky.embed.record#view",
                "record": {
                    "author": {"handle": "kajleers.eurosky.social", "displayName": "Kaj Leers"},
                    "value": {"text": "Vergis je niet, dit alles is voor de #VVD existentieel."},
                },
            },
        }
    }
}
BLUESKY_PROFILE = {
    "description": "Politicoloog at UvA.\nColumns @DeGroene.",
    "followersCount": 6873,
}


def test_addresses_of_x_twitter_and_bluesky():
    assert parse_post_url(X_URL) == PostRef("x", "SGPnieuws", "2122972135354253411")
    old = parse_post_url("https://twitter.com/SGPnieuws/status/2122972135354253411?s=20")
    assert old is not None and old.url == X_URL
    assert parse_post_url(BLUESKY_URL) == PostRef(
        "bluesky", "merijnoudenampsen.org", "3n2g7dieqvc2t"
    )
    assert parse_post_url("https://x.com/SGPnieuws") is None
    assert parse_post_url("https://nos.nl/artikel/1") is None


def test_an_x_post_with_its_links_written_out():
    post = x_post_from_payload(parse_post_url(X_URL), X_PAYLOAD)
    assert post.name == "SGP" and post.ref.handle == "SGPnieuws"
    assert post.published_at == datetime(2026, 11, 18, 8, 36, 14, tzinfo=timezone.utc)
    # The short link is the page it points to; the link to the post's own video is gone
    assert "https://sgp.nl/actueel/lijmpoging" in post.text
    assert "t.co" not in post.text and not post.text.endswith("🔗")
    assert post.links == ["https://sgp.nl/actueel/lijmpoging"]
    assert not post.clipped and not post.reply and post.quoted is None


def test_a_post_x_does_not_give_is_refused():
    with pytest.raises(PostError):
        x_post_from_payload(parse_post_url(X_URL), {"__typename": "TweetTombstone"})


def test_a_long_post_gets_its_whole_text_from_the_mirror_only_when_it_is_the_same_post():
    start = "Ik heb de NPO-code voor journalistiek handelen er eens bij gepakt. " * 3
    payload = {**X_PAYLOAD, "text": start.strip(), "entities": {}, "note_tweet": {"id": "n"}}
    post = x_post_from_payload(parse_post_url(X_URL), payload)
    assert post.clipped
    whole = start + "En dan volgt de rest van het lange bericht, zie https://npo.nl/code."
    apply_mirror(
        post, {"tweet": {"text": whole, "author": {"description": "Opinie", "followers": 87438}}}
    )
    assert not post.clipped and post.text.endswith("https://npo.nl/code.")
    assert post.bio == "Opinie" and post.followers == 87438
    assert post.links == ["https://npo.nl/code"]

    other = x_post_from_payload(parse_post_url(X_URL), payload)
    apply_mirror(other, {"tweet": {"text": "Een heel ander bericht. " * 20, "author": {}}})
    assert other.clipped and other.text == start.strip()


def test_a_bluesky_post_with_profile_and_the_post_it_reacts_to():
    post = bluesky_post_from_payload(parse_post_url(BLUESKY_URL), BLUESKY_THREAD, BLUESKY_PROFILE)
    assert post.name == "Merijn Oudenampsen"
    assert post.bio == "Politicoloog at UvA. Columns @DeGroene."
    assert post.followers == 6873 and post.links == ["https://peil.nl/x"]
    assert post.quoted == {
        "name": "Kaj Leers",
        "handle": "kajleers.eurosky.social",
        "text": "Vergis je niet, dit alles is voor de #VVD existentieel.",
    }
    with pytest.raises(PostError):
        bluesky_post_from_payload(parse_post_url(BLUESKY_URL), {"thread": {"notFound": True}})


def test_the_row_is_a_document_of_the_news_item_never_an_article():
    post = bluesky_post_from_payload(parse_post_url(BLUESKY_URL), BLUESKY_THREAD, BLUESKY_PROFILE)
    row = post_row(11353, post, kind="invalshoek", adds="D66 verliest ook, maar reageert anders.")
    assert row["source"] == "bluesky" and row["source"] in POST_SOURCES
    assert row["doc_type"] == "Bericht op Bluesky" and row["term"] == ""
    assert row["location"] == "Merijn Oudenampsen" and row["url"] == BLUESKY_URL
    assert len(row["title"]) <= TITLE_CHARS
    body = row["details"]["post"]
    assert body["kind"] == "invalshoek" and body["adds"].startswith("D66 verliest")
    assert body["quoted"]["name"] == "Kaj Leers" and body["found_by"] == "admin"
    with pytest.raises(PostError):
        post_details(post, kind="roddel")


def test_the_job_for_background_documents_leaves_posts_alone():
    assert set(POST_SOURCES) <= set(OTHER_JOB_SOURCES)


@pytest.mark.asyncio
async def test_read_post_asks_the_platform_and_the_mirror():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.host == "cdn.syndication.twimg.com":
            assert request.url.params["id"] == "2122972135354253411"
            return httpx.Response(200, json=X_PAYLOAD)
        return httpx.Response(
            200, json={"tweet": {"author": {"description": "Politiek bij een open Bijbel."}}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        post = await read_post(X_URL, client)
    assert seen == ["cdn.syndication.twimg.com", "api.fxtwitter.com"]
    assert post.bio == "Politiek bij een open Bijbel."

    with pytest.raises(PostError):
        await read_post("https://nos.nl/artikel/1")


@pytest.mark.asyncio
async def test_a_post_that_is_gone_is_an_error_and_a_mirror_that_fails_is_not():
    def gone(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(gone)) as client:
        with pytest.raises(PostError):
            await read_post(X_URL, client)

    def no_mirror(request: httpx.Request) -> httpx.Response:
        if request.url.host == "cdn.syndication.twimg.com":
            return httpx.Response(200, json=X_PAYLOAD)
        raise httpx.ConnectError("down")

    async with httpx.AsyncClient(transport=httpx.MockTransport(no_mirror)) as client:
        post = await read_post(X_URL, client)
    assert post.name == "SGP" and post.bio is None


# ---------------------------------------------------------------------- the analysis
def _capsule(name="SGP", text="Kabinet, ga de oppositie niet vertellen hoe het moet.", **extra):
    return PostCapsule(
        platform="X",
        name=name,
        handle="SGPnieuws",
        url=X_URL,
        published_at=datetime(2026, 11, 18, 8, 36, tzinfo=timezone.utc),
        text=text,
        **extra,
    )


def test_the_block_names_writer_profile_time_and_text_after_the_note():
    block = _format_posts([_capsule(bio="Politiek bij een open Bijbel.")])
    assert block.startswith(POST_NOTE)
    assert "Bericht op X van SGP (@SGPnieuws)" in block
    assert 'Profiel: "Politiek bij een open Bijbel."' in block
    assert "Geplaatst: 2026-11-18T08:36:00+00:00" in block
    assert "   Tekst:\n    Kabinet, ga de oppositie" in block
    assert block.rstrip().endswith(f"URL: {X_URL}")


def test_a_long_or_clipped_post_says_so_and_the_quoted_post_is_not_the_writers():
    long = _format_posts([_capsule(text="Dit is een zin over de zaak. " * 200)])
    body = long.split("Tekst (ingekort):\n", 1)[1].split("\n   URL:", 1)[0]
    assert len(body) < POST_TEXT_CHARS + 200
    assert "Tekst (ingekort):" in _format_posts([_capsule(clipped=True)])
    quoted = _format_posts([_capsule(quoted=("Kaj Leers", "Dit is voor de VVD existentieel."))])
    assert 'Reageert op Kaj Leers: "Dit is voor de VVD existentieel."' in quoted


def test_at_most_five_posts_and_none_without_text_or_writer():
    posts = [_capsule(name=f"Schrijver {i}") for i in range(8)] + [_capsule(text="")]
    assert len(_pick_posts(posts)) == POSTS_IN_PROMPT
    assert _pick_posts([_capsule(text=""), _capsule(name="")]) == []


def test_a_stored_row_becomes_a_capsule():
    post = Post(
        ref=PostRef("bluesky", "merijnoudenampsen.org", "3n2g7dieqvc2t"),
        name="Merijn Oudenampsen",
        text="D66 zit in hetzelfde schuitje.",
        published_at=None,
        bio="Politicoloog at UvA.",
        quoted={"name": "Kaj Leers", "handle": "kajleers.eurosky.social", "text": "Existentieel."},
    )
    row = post_row(11353, post)
    capsule = _post_capsule(row["source"], row["location"], row["url"], None, row["details"])
    assert capsule.platform == "Bluesky" and capsule.name == "Merijn Oudenampsen"
    assert capsule.bio == "Politicoloog at UvA." and capsule.quoted == (
        "Kaj Leers",
        "Existentieel.",
    )
    # A row without details (never written by this code) gives no post
    assert _pick_posts([_post_capsule("x", None, X_URL, None, None)]) == []


def test_no_posts_leaves_the_articles_as_they_are():
    assert _with_posts("1. Artikel", []) == "1. Artikel"
    assert _with_posts("1. Artikel", [_capsule()]).startswith(
        "1. Artikel\n\nBerichten op X, Bluesky en Mastodon:"
    )


# ---------------------------------------------------------------------- the angle of a post
def _cluster(label):
    from backend.app.llm.schemas import InsightCluster

    return InsightCluster(
        label=label,
        spectrum="mainstream",
        summary=f"{label}.",
        sources=[{"title": "Kop", "url": "https://nos.nl/artikel/1", "spectrum": "mainstream"}],
    )


def test_the_prompt_gives_the_angles_with_their_sources_and_the_posts():
    from backend.app.llm.post_angles import PostForAngle, post_angles_prompt

    prompt = post_angles_prompt(
        [_cluster("Nadruk op de kabinetscrisis")],
        [
            PostForAngle(
                "Merijn Oudenampsen",
                "Bluesky",
                "D66 zit in hetzelfde schuitje.",
                "Kaj Leers",
                "VVD.",
            )
        ],
    )
    assert "1. Nadruk op de kabinetscrisis | Nadruk op de kabinetscrisis." in prompt
    assert "   - nos.nl:" in prompt
    assert "1. Merijn Oudenampsen (op Bluesky): D66 zit in hetzelfde schuitje." in prompt
    assert '(reageert op Kaj Leers: "VVD.")' in prompt
    assert "from 1 to 1" in prompt


def test_each_post_gets_a_known_angle_or_a_name_of_its_own_view():
    from backend.app.llm.post_angles import PostAngleAnswer, PostAngles, apply_post_angles

    clusters = [_cluster("Nadruk op de crisis"), _cluster("Nadruk op de oppositie")]
    answer = PostAngles(
        posts=[
            PostAngleAnswer(post=1, angle=2),
            PostAngleAnswer(post=2, angle=0, label="risico voor omwonenden van de fabriek"),
            PostAngleAnswer(post=3, angle=0, label="Kritiek op X"),
            PostAngleAnswer(post=4, angle=7),
            PostAngleAnswer(post=5, angle=0, label="Wat op Bluesky staat"),
            PostAngleAnswer(post=6, angle=1),
            PostAngleAnswer(post=6, angle=2),
            PostAngleAnswer(post=8, angle=0, label="een " + "heel " * 12 + "lange naam"),
        ]
    )
    assert apply_post_angles(clusters, 8, answer) == [
        {"label": "Nadruk op de oppositie", "own": False},
        {"label": "Risico voor omwonenden van de fabriek", "own": True},
        None,  # names the platform
        None,  # no such angle
        None,  # names the platform
        None,  # given twice
        None,  # missing
        None,  # too long
    ]
