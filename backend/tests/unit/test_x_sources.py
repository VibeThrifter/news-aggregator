"""Vind meer op X (Story 14.50): what goes to the check, the check's answer, the paid switch."""

from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from backend.app.llm.post_check import (
    PostToCheck,
    PostVerdict,
    PostVerdicts,
    apply_post_check,
    post_check_prompt,
)
from backend.app.services import x_sources
from backend.app.services.social_posts import Post, PostRef
from backend.app.services.x_sources import (
    NewsItem,
    PostFinder,
    drop_reason,
    grok_spent_today,
    is_outlet_account,
    note_grok_spent,
)

FIRST = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)


def item(**changes) -> NewsItem:
    base = NewsItem(
        id=1,
        title="FvD royeert zes leden",
        first=FIRST,
        summary="De partij royeert zes leden.",
        news_sites={"nrc.nl"},
        outlet_names={"NRC", "RTL Nieuws", "NU.nl"},
    )
    for key, value in changes.items():
        setattr(base, key, value)
    return base


def post(handle="iemand", name="Iemand", text="Een eigen kijk op het nieuws", **changes) -> Post:
    values = {"published_at": datetime(2026, 11, 19, 15, 0, tzinfo=timezone.utc), **changes}
    return Post(
        ref=PostRef("x", handle, values.pop("post_id", "10")), name=name, text=text, **values
    )


def test_outlet_accounts_are_recognised_by_handle_or_name() -> None:
    outlets = {"NRC", "RTL Nieuws", "NU.nl"}
    assert is_outlet_account("nrc", "NRC", outlets)
    assert is_outlet_account("RTLnieuws", "RTL Nieuws", outlets)
    assert is_outlet_account("NUnl", "NU.nl", outlets)
    assert not is_outlet_account("ChrisAalberts", "Chris Aalberts", outlets)


def test_drop_reasons() -> None:
    assert drop_reason(post(), item()) is None
    assert drop_reason(post(post_id="7"), item(stored={"7"})) == "staat er al bij"
    late = datetime(2026, 11, 30, tzinfo=timezone.utc)
    assert drop_reason(post(published_at=late), item()) == "buiten het venster"
    assert drop_reason(post(text="RT @ander: kijk"), item()) == "retweet"
    assert drop_reason(post(handle="nrc", name="NRC"), item()) == "account van een outlet"
    assert (
        drop_reason(post(links=["https://www.nrc.nl/nieuws/1"]), item())
        == "stuurt een artikel door"
    )


def test_joop_is_a_news_site_though_no_source_of_the_app() -> None:
    """Owner 2026-12-08 "Joop mag erbij": two kept Mastodon posts only quoted a Joop article."""
    from backend.app.services.bluesky_search import is_news_account

    news = item(
        news_sites=x_sources.news_sites_of({"nrc.nl"} | x_sources.OTHER_NEWS_SITES),
        outlet_names={"NRC"} | x_sources.OTHER_OUTLET_NAMES,
    )
    link = "https://www.bnnvara.nl/joop/artikelen/de-laatste-stuiptrekkingen-van-een-dode-politiek"
    assert drop_reason(post(links=[link]), news) == "stuurt een artikel door"
    assert drop_reason(post(handle="joop", name="Joop"), news) == "account van een outlet"
    assert is_news_account("joop.nl", news.news_sites)
    # "staan de anderen er ook bij": a regional newspaper and a Flemish one count too
    for other in ("https://www.dvhn.nl/groningen/1", "https://www.hln.be/binnenland/2"):
        assert drop_reason(post(links=[other]), news) == "stuurt een artikel door"
    assert x_sources.news_sites_of(x_sources.OTHER_NEWS_SITES) == x_sources.OTHER_NEWS_SITES


def test_a_news_site_is_never_a_platform_or_a_government() -> None:
    """A link to xcancel is a post on X (a source reads an X account through it), one to gov.uk or
    the Rijksoverheid gives a source: neither forwards an article."""
    assert x_sources.site("https://www.bbc.co.uk/news/1") == "bbc.co.uk"
    assert x_sources.site("https://feeds.nos.nl/nosnieuwsalgemeen") == "nos.nl"
    assert x_sources.site("https://eenvandaag.avrotros.nl/item/3") == "avrotros.nl"
    found = {"nrc.nl", "bbc.co.uk", "xcancel.com", "gov.uk", "nasa.gov", "umn.edu", ""}
    found |= {"government.nl", "rijksoverheid.nl", "co.uk"}
    assert x_sources.news_sites_of(found) == {"nrc.nl", "bbc.co.uk", "co.uk"}


def test_every_source_of_the_app_is_a_news_site_before_it_polled() -> None:
    """NRC and the magazines had no row in news_sources while the news was paused."""
    assert {"nos.nl", "ad.nl", "geenstijl.nl"} <= x_sources.configured_sites()
    assert "youtube.com" not in x_sources.news_sites_of(x_sources.configured_sites())


def test_check_prompt_gives_bio_and_marks_a_clipped_post() -> None:
    prompt = post_check_prompt(
        "Kop",
        "Samenvatting",
        [PostToCheck("X", "Iemand", "iemand", "Tekst", bio="politicoloog", clipped=True)],
    )
    assert "[1] X, Iemand (@iemand), ingekort:" in prompt
    assert "het account over zichzelf: politicoloog" in prompt
    assert "Elk nummer van 1 tot 1" in prompt


def test_check_answer_keeps_only_what_adds_something() -> None:
    answer = PostVerdicts(
        posts=[
            PostVerdict(
                nr=1, zegt="a", zelfde_nieuws=True, soort="stem", voegt_toe="De partij zelf"
            ),
            PostVerdict(nr=2, zegt="b", zelfde_nieuws=True, soort="niets"),
            PostVerdict(nr=3, zegt="c", zelfde_nieuws=False, soort="feit", voegt_toe="x"),
            PostVerdict(nr=4, zegt="d", zelfde_nieuws=True, soort="feit", voegt_toe=""),
            PostVerdict(nr=5, zegt="e", zelfde_nieuws=True, soort="feit", voegt_toe="x"),
            PostVerdict(nr=5, zegt="e", zelfde_nieuws=True, soort="feit", voegt_toe="x"),
        ]
    )
    result = apply_post_check(6, answer)
    assert result[0] == {"kind": "stem", "adds": "De partij zelf", "says": "a"}
    assert result[1:] == [None, None, None, None, None]


def test_grok_budget_counts_per_day(tmp_path) -> None:
    path = tmp_path / "state.json"
    assert grok_spent_today(path) == 0.0
    note_grok_spent(0.11, path, date(2026, 12, 8))
    assert note_grok_spent(0.10, path, date(2026, 12, 8)) == pytest.approx(0.21)
    assert grok_spent_today(path, date(2026, 12, 9)) == 0.0


class FakeLLM:
    async def generate_json(self, prompt, schema, *, correlation_id=None):
        return SimpleNamespace(
            payload=PostVerdicts(
                posts=[
                    PostVerdict(nr=1, zegt="s", zelfde_nieuws=True, soort="stem", voegt_toe="iets")
                ]
            )
        )


class FakePosts:
    def __init__(self) -> None:
        self.added: list[tuple] = []

    async def add(self, event_id, url, *, kind=None, adds=None, found_by="admin", client=None):
        self.added.append((event_id, url, kind, found_by))
        return {}


async def _finder(monkeypatch, *, paid: bool, found: int):
    async def google(title, first, *, names=(), headlines=()):
        return [
            SimpleNamespace(url=f"https://x.com/iemand{n}/status/{2123426540016808000 + n}")
            for n in range(found)
        ]

    async def bluesky(title, first, *, news_sites=()):
        return []

    async def reader(url, client):
        handle, number = url.split("/")[3], url.rsplit("/", 1)[1]
        return post(handle=handle, name=handle, post_id=number)

    posts = FakePosts()
    finder = PostFinder(
        llm_client=FakeLLM(),
        search_google=google,
        search_bluesky=bluesky,
        search_mastodon=bluesky,
        reader=reader,
        posts=posts,
    )
    asked: list[str] = []

    async def load(event_id):
        return item()

    async def paid_on():
        asked.append("switch")
        return paid

    async def grok(news, key, client):
        asked.append("grok")
        return ["https://x.com/grokvond/status/2123426540016809999"], 0.11

    async def place(event_id, correlation_id):
        return None

    monkeypatch.setattr(finder, "load", load)
    monkeypatch.setattr(finder, "paid_search_on", paid_on)
    monkeypatch.setattr(finder, "_place", place)
    monkeypatch.setattr(x_sources, "grok_search", grok)
    monkeypatch.setattr(x_sources, "grok_spent_today", lambda: 0.0)
    monkeypatch.setattr(x_sources, "note_grok_spent", lambda usd: usd)
    monkeypatch.setattr(
        "backend.app.core.config.get_settings", lambda: SimpleNamespace(xai_api_key="k")
    )
    return finder, posts, asked


@pytest.mark.asyncio
async def test_switch_off_never_asks_grok(monkeypatch) -> None:
    finder, posts, asked = await _finder(monkeypatch, paid=False, found=1)
    result = await finder.find(1)
    assert "grok" not in asked and result["paid"] == "uit"
    assert posts.added == [
        (1, "https://x.com/iemand0/status/2123426540016808000", "stem", "google")
    ]


@pytest.mark.asyncio
async def test_switch_on_asks_grok_only_when_the_free_search_found_little(monkeypatch) -> None:
    finder, _, asked = await _finder(monkeypatch, paid=True, found=1)
    result = await finder.find(1, dry_run=True)
    assert "grok" in asked and result["paid"].startswith("Grok, $0.110")
    assert result["checked"] == 2 and result["stored"] == 0

    finder, _, asked = await _finder(monkeypatch, paid=True, found=6)
    result = await finder.find(1, dry_run=True)
    assert "grok" not in asked and result["paid"] == "niet nodig"
