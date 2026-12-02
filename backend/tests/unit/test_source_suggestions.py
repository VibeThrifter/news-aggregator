"""Story 14.42: what the backend finds on a site a reader asked for.

The pages are stubbed: these tests cover which addresses may be asked at all, where the feed is
looked for and what is noted. The SQL of migration 027 is checked against PostgreSQL by hand.
"""

from __future__ import annotations

import pytest

from backend.app.services import source_suggestions as ss
from backend.app.services.source_suggestions import (
    Page,
    SiteCheck,
    SourceSuggestionService,
    check_site,
    feed_entries,
    feed_links,
    fetch_public,
    is_public_address,
    is_public_host,
)

FRONT = """<html><head>
<link rel="stylesheet" href="/site.css">
<link rel="alternate" type="application/rss+xml" href="/nieuws/rss">
</head><body>Voorpagina</body></html>"""

FEED = """<?xml version="1.0"?><rss version="2.0"><channel><title>Krant</title>
<item><title>Een</title><link>https://krant.nl/een</link></item>
<item><title>Twee</title><link>https://krant.nl/twee</link></item>
<item><title>Geen adres</title></item>
</channel></rss>"""

ARTICLE = (
    "<html><body><article><h1>Een</h1>"
    + "<p>De gemeenteraad stemde gisteren over het plan voor de polder.</p>" * 30
    + "</article></body></html>"
)


def site(pages: dict[str, str]):
    asked: list[str] = []

    async def fetch(url: str) -> Page | None:
        asked.append(url)
        return Page(url=url, body=pages[url]) if url in pages else None

    return fetch, asked


@pytest.mark.parametrize(
    "address, public",
    [
        ("93.184.216.34", True),
        ("2606:2800:220:1:248:1893:25c8:1946", True),
        ("127.0.0.1", False),
        ("10.0.0.5", False),
        ("192.168.1.10", False),
        ("169.254.169.254", False),
        ("::1", False),
        ("fd00::1", False),
        ("0.0.0.0", False),
        ("geen adres", False),
    ],
)
def test_only_addresses_on_the_internet(address: str, public: bool) -> None:
    assert is_public_address(address) is public


@pytest.mark.asyncio
async def test_a_name_that_points_inside_is_not_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    class Loop:
        def __init__(self, addresses: list[str]) -> None:
            self.addresses = addresses

        async def getaddrinfo(self, *_args, **_kwargs):
            return [(None, None, None, "", (address, 0)) for address in self.addresses]

    monkeypatch.setattr(ss.asyncio, "get_running_loop", lambda: Loop(["93.184.216.34"]))
    assert await is_public_host("krant.nl")
    # One address inside is enough to refuse
    monkeypatch.setattr(
        ss.asyncio, "get_running_loop", lambda: Loop(["93.184.216.34", "127.0.0.1"])
    )
    assert not await is_public_host("krant.nl")
    monkeypatch.setattr(ss.asyncio, "get_running_loop", lambda: Loop([]))
    assert not await is_public_host("krant.nl")
    # Never a bare address or a name without a dot
    assert not await is_public_host("127.0.0.1")
    assert not await is_public_host("localhost")


@pytest.mark.asyncio
async def test_other_schemes_and_ports_are_not_fetched() -> None:
    assert await fetch_public("file:///etc/passwd") is None
    assert await fetch_public("ftp://krant.nl/") is None
    assert await fetch_public("http://krant.nl:8000/admin") is None
    assert await fetch_public("http://127.0.0.1/") is None


def test_feed_links_named_by_the_page_come_first() -> None:
    links = feed_links(Page(url="https://krant.nl/", body=FRONT))
    assert links[0] == "https://krant.nl/nieuws/rss"
    assert "https://krant.nl/feed/" in links
    assert len(links) == len(set(links)) <= ss.MAX_FEED_TRIES


def test_feed_entries_are_the_articles_with_an_address() -> None:
    assert feed_entries(FEED) == ["https://krant.nl/een", "https://krant.nl/twee"]
    assert feed_entries("<html><body>Geen feed</body></html>") == []


@pytest.mark.asyncio
async def test_a_site_with_a_feed_and_a_readable_article() -> None:
    fetch, asked = site(
        {
            "https://krant.nl/": FRONT,
            "https://krant.nl/nieuws/rss": FEED,
            "https://krant.nl/een": ARTICLE,
        }
    )
    check = await check_site("krant.nl", fetch)
    assert check.reachable and check.feed_url == "https://krant.nl/nieuws/rss"
    assert check.feed_items == 2
    assert check.text_words and check.text_words > 200
    assert asked == ["https://krant.nl/", "https://krant.nl/nieuws/rss", "https://krant.nl/een"]


@pytest.mark.asyncio
async def test_a_site_without_a_feed_is_reachable() -> None:
    fetch, asked = site({"https://www.krant.nl/": "<html><body>Voorpagina</body></html>"})
    check = await check_site("krant.nl", fetch)
    assert check == SiteCheck(reachable=True, note="geen feed gevonden")
    # The site only answers with www; the usual places were tried
    assert asked[:2] == ["https://krant.nl/", "https://www.krant.nl/"]
    assert "https://www.krant.nl/rss.xml" in asked


@pytest.mark.asyncio
async def test_a_site_that_does_not_answer() -> None:
    fetch, _ = site({})
    assert (await check_site("bestaatniet.nl", fetch)).reachable is False
    assert (await check_site("geen adres", fetch)).note == "geen webadres"


@pytest.mark.asyncio
async def test_run_pending_notes_every_site_also_one_that_breaks() -> None:
    fetch, _ = site({"https://krant.nl/": FRONT, "https://krant.nl/nieuws/rss": FEED})

    async def breaking(url: str) -> Page | None:
        if "kapot" in url:
            raise RuntimeError("stuk")
        return await fetch(url)

    noted: dict[str, SiteCheck] = {}

    class Service(SourceSuggestionService):
        async def table_ready(self) -> bool:
            return True

        async def unchecked(self, limit: int) -> list[str]:
            return ["krant.nl", "kapot.nl"][:limit]

        async def note(self, domain: str, check: SiteCheck) -> None:
            noted[domain] = check

    stats = await Service(fetch=breaking).run_pending(limit=5)
    assert stats == {"checked": 2, "reachable": 1, "with_feed": 1}
    assert noted["krant.nl"].note == "het nieuwste artikel antwoordt niet"
    assert noted["kapot.nl"] == SiteCheck(reachable=False, note="stuk")


@pytest.mark.asyncio
async def test_run_pending_waits_for_the_migration() -> None:
    class Service(SourceSuggestionService):
        async def table_ready(self) -> bool:
            return False

    assert (await Service().run_pending())["skipped"]
