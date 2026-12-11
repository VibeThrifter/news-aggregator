# ruff: noqa: S101
"""Foreign press in its own language and the world press (Story 14.54 D): queries with dates, the
cheap filters before a link is decoded, one article per outlet, the world-press list, the dry run,
the queries the keyword step hands on, the LLM check per item (a fake client) and the time of the
article's own page. No network, no live LLM."""

from __future__ import annotations

import asyncio
import dataclasses
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import func, select

from backend.app.db.models import Article, Event, EventArticle, LLMInsight
from backend.app.feeds.google_news import GoogleNewsArticle, GoogleNewsEntry, GoogleNewsReaderError
from backend.app.llm.schemas import FactualPayload, InvolvedCountry, KeywordExtractionPayload
from backend.app.services import international_enrichment as enrichment
from backend.app.services.country_detector import get_country_from_url, get_country_mapper
from backend.app.services.international_enrichment import (
    CHECK_MAX,
    DutchArticle,
    InternationalEnrichmentService,
    SearchHit,
    WorldPressOutlet,
    _host,
    build_check_prompt,
    dated_query,
    fetch_page_html,
    has_known_hour,
    headline_hits,
    headline_matches,
    is_platform,
    load_world_press,
    nearest_first,
    needed_hits,
    newest_search_queries,
    one_per_outlet,
    page_published_time,
    page_time_window,
    parse_check,
    parse_page_time,
    pick_world_press,
    screen_entries,
    select_check_candidates,
    world_press_outlet,
)
from backend.tests.unit._exploration_fixtures import (
    make_session_factory,
    make_settings,
    real_module,
)

FIRST_SEEN = datetime(2026, 11, 17, 1, 8, tzinfo=timezone.utc)
UA_QUERY = "Кримський міст атака"
RU_QUERY = "Крымский мост атака"
WORLD = {"en": "Kerch bridge attack", "de": "Krim-Brücke Angriff", "fr": "pont de Crimée attaque"}
MAPPER = get_country_mapper()
UKRAINE = MAPPER.get_country_by_code("UA")


def entry(
    title: str,
    source_url: str | None,
    *,
    name: str | None = None,
    hours: float = 2,
) -> GoogleNewsEntry:
    name = name or (_host(source_url) or "Unknown")
    return GoogleNewsEntry(
        title=title,
        feed_title=f"{title} - {name}",
        source_name=name,
        source_url=source_url,
        published_at=FIRST_SEEN + timedelta(hours=hours),
        google_url=f"https://news.google.com/rss/articles/{abs(hash((title, source_url, hours)))}",
    )


# --- The query ---------------------------------------------------------------------------------


def test_the_query_gets_the_day_before_to_three_days_after() -> None:
    assert dated_query(UA_QUERY, FIRST_SEEN) == f"{UA_QUERY} after:2026-11-16 before:2026-11-20"
    # SQLite gives naive datetimes back: they count as UTC
    assert dated_query("Kerch bridge", FIRST_SEEN.replace(tzinfo=None)).endswith(
        "after:2026-11-16 before:2026-11-20"
    )
    assert dated_query("Kerch bridge", None) == "Kerch bridge"


# --- The headline rule -------------------------------------------------------------------------


def test_the_headline_shares_stems_with_the_query() -> None:
    assert headline_matches("Атака на Кримський міст: що відомо", UA_QUERY)
    # Russian keeps its stem when it inflects: "Крымского моста" shares крым and мост
    assert headline_hits("Пролёт Крымского моста обрушился", RU_QUERY) == 2
    assert headline_matches("Пролёт Крымского моста обрушился", RU_QUERY)
    # Ukrainian changes a vowel inside "міст" -> "мосту": only "крим" counts, a three-word query
    # needs two, so this headline is dropped (a known miss of the four-letter rule)
    assert headline_hits("Удар по Кримському мосту", UA_QUERY) == 1
    assert not headline_matches("Удар по Кримському мосту", UA_QUERY)
    # ... unless the headline also has the other word in some form
    assert headline_matches("Кримського мосту знову атакували", UA_QUERY)
    # Hyphens split words; accents stay part of the stem
    assert headline_matches("Ukraine greift Krim-Brücke erneut an", WORLD["de"])
    assert headline_matches("L'Ukraine frappe à nouveau le pont de Crimée", WORLD["fr"])
    assert not headline_matches("Ukraine strikes Crimean bridge again", WORLD["en"])


def test_date_operators_and_short_words_are_no_words() -> None:
    assert needed_hits("Kerch bridge after:2026-11-16 before:2026-11-20") == 1
    assert needed_hits(f"{UA_QUERY} after:2026-11-16 before:2026-11-20") == 2
    # Nothing to compare: nothing passes
    assert needed_hits("EU G7") == 0
    assert not headline_matches("EU G7 meet", "EU G7")


def test_scripts_without_spaces_count_a_word_anywhere_in_the_headline() -> None:
    assert headline_hits("乌克兰再次袭击克里米亚大桥", "克里米亚大桥 袭击") == 2
    assert headline_matches("乌克兰再次袭击克里米亚大桥", "克里米亚大桥 袭击")
    assert not headline_matches("中国经济增长放缓", "克里米亚大桥 袭击")


# --- The reader: entries cheaply, decoding apart -----------------------------------------------

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Google News</title>
<item>
  <title>Атака на Кримський міст - Українська правда</title>
  <link>https://news.google.com/rss/articles/CBMiAAA</link>
  <pubDate>Tue, 17 Nov 2026 08:00:00 GMT</pubDate>
  <description>&lt;a href="x"&gt;Атака&lt;/a&gt;</description>
  <source url="https://www.pravda.com.ua">Українська правда</source>
</item>
<item>
  <title>No date, no source</title>
  <link>https://news.google.com/rss/articles/CBMiBBB</link>
</item>
<item><title>No link</title></item>
</channel></rss>"""


@pytest.mark.asyncio
async def test_the_reader_gives_entries_without_decoding_and_decodes_one_on_request() -> None:
    from unittest.mock import AsyncMock, MagicMock, patch

    from backend.app.feeds.google_news import GoogleNewsReader

    reader = GoogleNewsReader(UKRAINE, use_native_lang=True)
    response = MagicMock(content=RSS.encode(), raise_for_status=MagicMock())
    with patch("httpx.AsyncClient") as client_class:
        client = AsyncMock()
        client.get.return_value = response
        client.__aenter__.return_value = client
        client.__aexit__.return_value = None
        client_class.return_value = client
        with patch.object(reader, "_decode_url_sync") as decode:
            entries = await reader.search_entries(f"{UA_QUERY} after:2026-11-16")
            assert not decode.called
    assert "hl=uk" in client.get.call_args.args[0]
    assert [e.title for e in entries] == ["Атака на Кримський міст", "No date, no source"]
    first, second = entries
    assert first.feed_title == "Атака на Кримський міст - Українська правда"
    assert first.source_url == "https://www.pravda.com.ua"
    assert first.published_at == datetime(2026, 11, 17, 8, 0, tzinfo=timezone.utc)
    assert first.summary == "Атака"
    assert second.published_at is None and second.source_url is None

    with patch.object(
        reader, "_decode_url_sync", return_value="https://www.pravda.com.ua/news/2026/11/17/1/"
    ):
        article = await reader.decode_entry(first)
    assert article.url == "https://www.pravda.com.ua/news/2026/11/17/1/"
    assert article.source_country == "UA"
    assert article.title == first.feed_title  # stored as before: with the outlet's tail
    assert article.google_url == "https://news.google.com/rss/articles/CBMiAAA"


# --- The cheap filters -------------------------------------------------------------------------


def test_social_and_video_platforms_are_no_outlets() -> None:
    for url in (
        "https://m.facebook.com/page",
        "https://www.youtube.com",
        "https://t.me/channel",
        "https://telegram.org",
        "https://x.com/someone",
        "https://www.vk.com",
        "https://ok.ru",
    ):
        assert is_platform(url), url
    for url in ("https://box.com", "https://www.kyivpost.com", None):
        assert not is_platform(url), url

    entries = [
        entry("Атака на Кримський міст", "https://www.youtube.com"),
        entry("Атака на Кримський міст", "https://www.pravda.com.ua"),
    ]
    hits, dropped = screen_entries(
        entries, country=UKRAINE, query=UA_QUERY, reference=FIRST_SEEN, days=7
    )
    assert [hit.domain for hit in hits] == ["pravda.com.ua"]
    assert dropped["platform"] == 1


def test_the_filters_drop_old_unrelated_and_western_results() -> None:
    entries = [
        entry("Кримський міст атака: подробиці", "https://www.pravda.com.ua", hours=-24 * 30),
        entry("Погода у Києві", "https://www.pravda.com.ua"),
        entry("Атака на Кримський міст", "https://www.bbc.com", name="BBC"),
        entry("Атака на Кримський міст", "https://www.unian.ua"),
    ]
    hits, dropped = screen_entries(
        entries,
        country=UKRAINE,
        query=UA_QUERY,
        reference=FIRST_SEEN,
        days=7,
        filter_western=True,
    )
    assert [hit.domain for hit in hits] == ["unian.ua"]
    assert dropped == {"date": 1, "platform": 0, "headline": 1, "western": 1, "not_listed": 0}


def test_one_article_per_outlet_and_none_the_item_has() -> None:
    entries = [
        entry("Атака на Кримський міст", "https://www.pravda.com.ua"),
        entry("Кримський міст: нова атака", "https://www.pravda.com.ua"),
        entry("Атака на Кримський міст", "https://www.unian.ua"),
        entry("Атака на Кримський міст", "https://www.kyivpost.com"),
        entry("Атака на Кримський міст", "https://suspilne.media"),
    ]
    hits, _ = screen_entries(entries, country=UKRAINE, query=UA_QUERY, reference=FIRST_SEEN, days=7)
    seen = {"d:unian.ua"}  # the item has an article of UNIAN already
    kept = one_per_outlet(hits, seen, 2)
    assert [hit.domain for hit in kept] == ["pravda.com.ua", "kyivpost.com"]
    assert {"d:pravda.com.ua", "d:kyivpost.com"} <= seen


# --- The world press ---------------------------------------------------------------------------


def test_the_shipped_world_press_list() -> None:
    outlets = load_world_press()
    assert 30 <= len(outlets) <= 40
    assert {outlet.language for outlet in outlets} == {"en", "de", "fr"}
    assert len({outlet.domain for outlet in outlets}) == len(outlets)
    assert world_press_outlet("https://edition.cnn.com/2026/11/17/x").name == "CNN"
    assert world_press_outlet("https://amp.theguardian.com/world").country == "GB"
    assert world_press_outlet("https://www.bbc.co.uk/news").name == "BBC"
    assert world_press_outlet("https://www.nzz.ch/international").country == "CH"
    assert world_press_outlet("https://notthenytimes.com/x") is None
    assert world_press_outlet(None) is None


def _world_hit(
    url: str, title: str = "Kerch bridge attack", *, language: str | None = None
) -> SearchHit:
    outlet = world_press_outlet(url)
    assert outlet is not None
    return SearchHit(
        entry=entry(title, url, name=outlet.name),
        country=MAPPER.get_country_by_code("US"),
        query=WORLD["en"],
        domain=_host(url),
        hits=2,
        world_press=outlet,
        language=language,
    )


def test_the_language_of_the_query_counts_not_the_outlets() -> None:
    # DW in the US edition (English query) wrote in English: it is a second English article
    hits = [
        _world_hit("https://www.theguardian.com", language="en"),
        _world_hit("https://www.dw.com", language="en"),
        _world_hit("https://www.zeit.de", language="de"),
    ]
    picked = pick_world_press(hits, set(), 2)
    assert [hit.world_press.name for hit in picked] == ["The Guardian", "ZEIT ONLINE"]


def test_the_items_own_day_comes_first_then_the_nearest() -> None:
    entries = [
        entry("Атака на Кримський міст", "https://a.ua", hours=48),  # 19 November
        entry("Атака на Кримський міст", "https://b.ua", hours=2),  # 17 November, the item's day
        entry("Атака на Кримський міст", "https://c.ua", hours=-20),  # 16 November
        entry("Атака на Кримський міст", "https://d.ua", hours=5),  # 17 November
    ]
    hits, _ = screen_entries(entries, country=UKRAINE, query=UA_QUERY, reference=FIRST_SEEN, days=7)
    ordered = nearest_first(hits, FIRST_SEEN)
    assert [hit.domain for hit in ordered] == ["b.ua", "d.ua", "c.ua", "a.ua"]
    assert nearest_first(hits, None) == hits


def test_one_per_language_before_a_second_of_the_same_language() -> None:
    hits = [
        _world_hit("https://www.nytimes.com"),
        _world_hit("https://www.theguardian.com"),
        _world_hit("https://www.spiegel.de"),
        _world_hit("https://www.lemonde.fr"),
    ]
    picked = pick_world_press(hits, set(), 3)
    names = [hit.world_press.name for hit in picked]
    assert names == ["The New York Times", "DER SPIEGEL", "Le Monde"]

    # No French: the second English outlet takes the third place
    picked = pick_world_press(hits[:3], set(), 3)
    assert [hit.world_press.name for hit in picked] == [
        "The New York Times",
        "DER SPIEGEL",
        "The Guardian",
    ]


def test_bbc_on_two_domains_is_one_outlet_and_the_items_outlets_are_skipped() -> None:
    hits = [
        _world_hit("https://www.bbc.com"),
        _world_hit("https://www.bbc.co.uk"),
        _world_hit("https://www.reuters.com"),
        _world_hit("https://www.cnn.com"),
    ]
    seen = {"n:reuters"}  # the item has Reuters already
    picked = pick_world_press(hits, seen, 3)
    assert [hit.world_press.name for hit in picked] == ["BBC", "CNN"]
    assert "n:bbc" in seen and "n:cnn" in seen


def test_the_world_press_takes_only_listed_outlets_and_skips_the_western_filter() -> None:
    entries = [
        entry("Ukraine hits Kerch bridge in new attack", "https://www.bbc.com", name="BBC"),
        entry("Kerch bridge attack: what we know", "https://www.kyivindependent.com"),
    ]
    hits, dropped = screen_entries(
        entries,
        country=MAPPER.get_country_by_code("GB"),
        query=WORLD["en"],
        reference=FIRST_SEEN,
        days=7,
        world_press=load_world_press(),
    )
    assert [hit.world_press.name for hit in hits] == ["BBC"]
    assert dropped["not_listed"] == 1


# --- The service, end to end with a fake Google News -------------------------------------------


class FakeReader:
    """Google News without the network: results per edition, every call noted."""

    def __init__(self, country, results: dict, calls: list) -> None:
        self.country = country
        self.results = results
        self.calls = calls

    async def search_entries(self, query: str) -> list[GoogleNewsEntry]:
        self.calls.append(("search", self.country.iso_code, query))
        outcome = self.results.get(self.country.iso_code, [])
        if isinstance(outcome, Exception):
            raise outcome
        return list(outcome)

    async def decode_entry(self, item: GoogleNewsEntry) -> GoogleNewsArticle:
        self.calls.append(("decode", self.country.iso_code, item.title))
        url = f"{item.source_url}/{abs(hash(item.title))}"
        return GoogleNewsArticle(
            url=url,
            title=item.feed_title,
            published_at=item.published_at,
            source_name=item.source_name,
            source_country=get_country_from_url(url),
            google_url=item.google_url,
        )


RESULTS = {
    "UA": [
        entry("Атака на Кримський міст", "https://www.pravda.com.ua", name="Українська правда"),
        entry("Кримський міст: нова атака", "https://www.pravda.com.ua", name="Українська правда"),
        entry("Атака на Кримський міст", "https://www.youtube.com", name="YouTube"),
    ],
    "RU": [entry("Атака на Крымский мост", "https://ria.ru", name="РИА Новости")],
    "US": [
        entry(
            "Ukraine hits Kerch bridge in new attack",
            "https://www.nytimes.com",
            name="The New York Times",
        ),
        entry("Kerch bridge attack", "https://www.kyivindependent.com", name="Kyiv Independent"),
    ],
    "GB": [
        entry(
            "Kerch bridge attack: what we know",
            "https://www.theguardian.com",
            name="The Guardian",
        )
    ],
    "DE": [
        entry("Ukraine greift Krim-Brücke erneut an", "https://www.spiegel.de", name="DER SPIEGEL")
    ],
    "FR": [entry("L'Ukraine frappe le pont de Crimée", "https://www.lemonde.fr", name="Le Monde")],
}


async def seed_item(factory, *, dutch: tuple[str, ...] = ("NOS", "RTL Nieuws")) -> int:
    async with factory() as session:
        event = Event(
            slug="krimbrug",
            title="Oekraïne valt Krimbrug voor tweede dag op rij aan",
            first_seen_at=FIRST_SEEN,
            last_updated_at=FIRST_SEEN,
            detected_countries=["UA", "RU"],
            article_count=len(dutch) + 1,
        )
        session.add(event)
        await session.flush()
        rows = [
            Article(
                guid=f"nl-{i}",
                url=f"https://{name.split()[0].lower()}.nl/{i}",
                title="Krimbrug aangevallen",
                content="Tekst",
                source_name=name,
            )
            for i, name in enumerate(dutch)
        ]
        # A talk show piece is no Dutch outlet for the world-press rule
        rows.append(
            Article(
                guid="talk-1",
                url="https://www.youtube.com/watch?v=abc",
                title="Gast bij Lighthouse TV: Krimbrug",
                content="Stuk",
                source_name="Lighthouse TV",
                source_metadata={"talkshow": {"programme": "Lighthouse TV"}},
            )
        )
        session.add_all(rows)
        await session.flush()
        for row in rows:
            session.add(EventArticle(event_id=event.id, article_id=row.id))
        await session.commit()
        return event.id


def headline_numbers(prompt: str) -> list[int]:
    """The numbers of the headlines the check prompt lists."""

    block = prompt.split("HEADLINES FOUND ABROAD", 1)[1].split("DECISION RULES", 1)[0]
    return [int(n) for n in re.findall(r"(?m)^(\d+)\. ", block)]


class FakeLLM:
    """The check without a model: ``answer`` is a text or a function of the prompt; every prompt
    is noted."""

    def __init__(self, answer=None, error: Exception | None = None) -> None:
        self.answer = answer
        self.error = error
        self.prompts: list[str] = []

    async def generate_text(self, prompt: str, **_: object) -> SimpleNamespace:
        self.prompts.append(prompt)
        if self.error is not None:
            raise self.error
        if self.answer is None:
            text = "\n".join(f"{n}. the attack -> SAME" for n in headline_numbers(prompt))
        else:
            text = self.answer(prompt) if callable(self.answer) else self.answer
        return SimpleNamespace(content=text)


# An article's own text, enough words to be a source (Story 14.57: ``foreign_min_words``)
ARTICLE_BODY = "<article><h1>Kop</h1>" + "".join(
    f"<p>Alinea {n} over de aanval op de Krimbrug: de brug werd in de nacht geraakt, het verkeer "
    "lag urenlang stil en de autoriteiten spraken van schade aan de pijlers en het spoor.</p>"
    for n in range(8)
) + "</article>"
ARTICLE_PAGE = f'<html lang="uk"><body>{ARTICLE_BODY}</body></html>'


def with_text(head: str) -> str:
    """A page with ``head`` (its time) and the article's text."""

    return f"<html><head>{head}</head><body>{ARTICLE_BODY}</body></html>"


class FakePages:
    """Article pages without the network: host → HTML (None: the page did not answer). Every
    other page is an article with text and no time."""

    def __init__(
        self, pages: dict[str, str | None] | None = None, default: str | None = ARTICLE_PAGE
    ):
        self.pages = pages or {}
        self.default = default
        self.calls: list[str] = []

    async def __call__(self, url: str) -> str | None:
        self.calls.append(url)
        return self.pages.get(_host(url) or "", self.default)


def make_service(
    factory, results=RESULTS, *, llm: FakeLLM | None = None, pages: FakePages | None = None,
    **settings,
) -> tuple[InternationalEnrichmentService, list]:
    calls: list = []
    service = InternationalEnrichmentService(
        session_factory=factory,
        country_mapper=MAPPER,
        settings=make_settings(**settings),
        reader_factory=lambda country: FakeReader(country, results, calls),
        llm_client=llm or FakeLLM(),
        page_fetcher=pages or FakePages(),
    )
    service.RATE_LIMIT_BETWEEN_COUNTRIES = 0
    service.DECODE_DELAY = 0
    return service, calls


async def article_count(factory) -> int:
    async with factory() as session:
        return (await session.execute(select(func.count(Article.id)))).scalar_one()


@pytest.mark.asyncio
async def test_a_dry_run_lists_what_it_would_add_and_writes_nothing() -> None:
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory)
    service, calls = make_service(factory)
    before = await article_count(factory)

    result = await service.enrich_event(
        event_id,
        country_queries={"UA": UA_QUERY, "RU": RU_QUERY},
        world_queries=WORLD,
        dry_run=True,
    )

    assert await article_count(factory) == before
    async with factory() as session:
        event = await session.get(Event, event_id)
        assert event.international_enriched_at is None
        assert event.article_count == 3
    # Nothing decoded in a dry run: the outlet and its domain come from the feed
    assert not [call for call in calls if call[0] == "decode"]
    assert result.queries["UA"] == f"{UA_QUERY} after:2026-11-16 before:2026-11-20"
    assert result.queries["world:DE"].startswith(WORLD["de"])
    titles = [(a.domain, a.world_press) for a in result.additions]
    assert titles == [
        ("pravda.com.ua", False),
        ("ria.ru", False),
        ("nytimes.com", True),
        ("spiegel.de", True),
        ("lemonde.fr", True),
    ]
    assert result.articles_added == 5 and result.world_press_added == 3
    assert {a.country for a in result.additions if a.world_press} == {"US", "DE", "FR"}
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_real_run_stores_the_world_press_with_its_country_and_only_once() -> None:
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory)
    service, calls = make_service(factory)

    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY, "RU": RU_QUERY}, world_queries=WORLD
    )

    assert result.articles_added == 5 and result.world_press_added == 3
    assert len([call for call in calls if call[0] == "decode"]) == 5
    async with factory() as session:
        rows = (
            await session.execute(select(Article).where(Article.is_international.is_(True)))
        ).scalars().all()
        world = [row for row in rows if (row.source_metadata or {}).get("world_press")]
        assert {row.source_name: row.source_country for row in world} == {
            "The New York Times": "US",
            "DER SPIEGEL": "DE",
            "Le Monde": "FR",
        }
        assert all(row.source_metadata["search_query"] for row in rows)
        event = await session.get(Event, event_id)
        assert event.international_enriched_at is not None
        assert event.article_count == 3 + 5

    # The next analysis: the countries are among the sources, the world press is there
    calls.clear()
    again = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY, "RU": RU_QUERY}, world_queries=WORLD
    )
    assert again.articles_added == 0
    assert again.world_press_skipped == "has world press already"
    assert not calls
    await engine.dispose()


@pytest.mark.asyncio
async def test_an_added_article_keeps_its_text_and_an_unreadable_page_is_left_out(
    _no_background_digests,
) -> None:
    """Story 14.57: the page read for the time also gives the text, stored as the content (the
    Google line stays the summary); a page with too few words is no source; the gists start."""

    factory, engine = await make_session_factory()
    event_id = await seed_item(factory)
    # The New York Times: a paid page that shows only its start
    pages = FakePages({"nytimes.com": "<html><body><p>Subscribe to read.</p></body></html>"})
    service, _ = make_service(factory, pages=pages)

    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY, "RU": RU_QUERY}, world_queries=WORLD
    )

    # Its place among the world press goes to the next outlet of the editions
    assert result.articles_added == 5 and result.no_text == 1
    assert [(u.outlet, u.reason) for u in result.unreadable] == [
        ("The New York Times", "page gives too few words of text")
    ]
    async with factory() as session:
        rows = (
            await session.execute(select(Article).where(Article.is_international.is_(True)))
        ).scalars().all()
    names = {row.source_name for row in rows}
    assert len(rows) == 5 and "The New York Times" not in names and "The Guardian" in names
    assert all("Krimbrug" in row.content and len(row.content.split()) >= 150 for row in rows)
    assert all(row.summary != row.content for row in rows)
    assert all(row.source_metadata.get("language") == "uk" for row in rows)
    await asyncio.sleep(0)
    assert sorted(_no_background_digests[0]) == sorted(row.id for row in rows)

    # The rule is a setting: 0 words keeps every page that answers
    factory2, engine2 = await make_session_factory()
    event_id = await seed_item(factory2)
    service, _ = make_service(factory2, pages=pages, foreign_min_words=0)
    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY, "RU": RU_QUERY}, world_queries=WORLD
    )
    assert result.no_text == 0
    assert "The New York Times" in {a.outlet for a in result.additions}
    await engine.dispose()
    await engine2.dispose()


@pytest.mark.asyncio
async def test_the_world_press_waits_for_two_dutch_outlets() -> None:
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory, dutch=("NOS",))  # plus a talk show, which does not count
    service, calls = make_service(factory)

    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY}, world_queries=WORLD, dry_run=True
    )

    assert result.world_press_added == 0
    assert result.world_press_skipped == "1 Dutch outlet(s), needs 2"
    assert {call[1] for call in calls if call[0] == "search"} == {"UA", "RU"}

    # Lowered (the measuring script's --min-outlets), the editions are searched
    service, calls = make_service(factory, international_world_press_min_outlets=1)
    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY}, world_queries=WORLD, dry_run=True
    )
    assert result.world_press_added == 3
    searched = {call[1] for call in calls if call[0] == "search"}
    assert searched == {"UA", "RU", "US", "GB", "DE", "FR"}
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_country_without_its_own_query_gets_two_english_keywords() -> None:
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory)
    service, calls = make_service(factory, international_world_press_enabled=False)

    result = await service.enrich_event(
        event_id,
        search_keywords=["Crimean Bridge", "Ukraine strike", "Destinus missiles"],
        country_queries={"UA": UA_QUERY},
        world_queries={},
        dry_run=True,
    )

    assert result.queries["RU"].startswith("Crimean Bridge Ukraine strike after:")
    assert result.world_press_skipped == "disabled"
    await engine.dispose()


@pytest.mark.asyncio
async def test_a_failing_world_press_never_stops_the_countries() -> None:
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory)
    broken = dict(RESULTS, US=RuntimeError("boom"))
    service, _ = make_service(factory, results=broken)

    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY, "RU": RU_QUERY}, world_queries=WORLD
    )

    assert result.articles_added == 2 and result.world_press_added == 0
    assert result.world_press_skipped == "failed"
    assert any(error.startswith("world press:") for error in result.errors)
    assert await article_count(factory) == 3 + 2

    # A refused edition (Google's own error) only skips that edition
    refused = dict(RESULTS, US=GoogleNewsReaderError("HTTP 503"))
    factory2, engine2 = await make_session_factory()
    event_id = await seed_item(factory2)
    service, _ = make_service(factory2, results=refused)
    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY, "RU": RU_QUERY}, world_queries=WORLD
    )
    assert result.world_press_added == 3  # Guardian, Spiegel, Le Monde
    await engine.dispose()
    await engine2.dispose()


@pytest.mark.asyncio
async def test_saved_queries_come_from_the_newest_analysis() -> None:
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory)
    async with factory() as session:
        session.add_all(
            [
                LLMInsight(
                    event_id=event_id,
                    provider="mistral",
                    model="m",
                    prompt_metadata={"search_queries": {"UA": "старий запит"}},
                    generated_at=FIRST_SEEN,
                ),
                LLMInsight(
                    event_id=event_id,
                    provider="claude-code",
                    model="haiku",
                    prompt_metadata={
                        "search_keywords": ["Crimean Bridge"],
                        "search_queries": {"ua": UA_QUERY, "XYZ": "kapot"},
                        "world_queries": {"en": WORLD["en"], "es": "puente"},
                    },
                    generated_at=FIRST_SEEN + timedelta(hours=5),
                ),
            ]
        )
        await session.commit()
        countries, world = await newest_search_queries(session, event_id)
    assert countries == {"UA": UA_QUERY}
    assert world == {"en": WORLD["en"]}

    # The 2-hourly job calls enrich_event without queries: it reads them there
    service, calls = make_service(factory, international_world_press_enabled=False)
    result = await service.enrich_event(event_id, dry_run=True)
    assert result.queries["UA"].startswith(UA_QUERY)
    assert result.queries["RU"].startswith("Crimean Bridge after:")
    await engine.dispose()


@pytest.mark.asyncio
async def test_the_analysis_keeps_the_queries_or_carries_the_earlier_ones() -> None:
    module = real_module("backend.app.services.insight_service")
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory)
    service = module.InsightService(
        session_factory=factory,
        prompt_builder=object(),
        client=object(),
        settings=make_settings(mistral_api_key="test"),
    )

    metadata: dict = {}
    await service._keep_search_queries(
        event_id, metadata, {"search_queries": {"UA": UA_QUERY}, "world_queries": WORLD}
    )
    assert metadata == {"search_queries": {"UA": UA_QUERY}, "world_queries": WORLD}

    # The keyword step answered "purely Dutch": nothing is kept, nothing carried
    metadata = {}
    empty: dict = {"search_queries": {}, "world_queries": {}}
    await service._keep_search_queries(event_id, metadata, empty)
    assert metadata == {}

    # No keyword step (skipped or failed): the newest analysis's queries stay
    async with factory() as session:
        session.add(
            LLMInsight(
                event_id=event_id,
                provider="claude-code",
                model="haiku",
                prompt_metadata={"search_queries": {"RU": RU_QUERY}, "world_queries": WORLD},
            )
        )
        await session.commit()
    metadata = {}
    await service._keep_search_queries(event_id, metadata, {})
    assert metadata == {"search_queries": {"RU": RU_QUERY}, "world_queries": WORLD}
    await engine.dispose()


# --- The keyword step's payload ----------------------------------------------------------------


def test_world_queries_keep_en_de_fr_stripped_and_short() -> None:
    payload = KeywordExtractionPayload.model_validate(
        {
            "search_keywords": ["Crimean Bridge"],
            "involved_countries": [
                {
                    "iso_code": "UA",
                    "name": "Ukraine",
                    "relevance": "attacker",
                    "search_query": "  Кримський   міст атака ",
                }
            ],
            "world_queries": {
                "EN": " Kerch bridge attack ",
                "de": "",
                "es": "ataque puente de Crimea",
                "fr": "pont de Crimée attaque " + "très longue explication " * 4,
            },
        }
    )
    assert payload.involved_countries[0].search_query == UA_QUERY
    assert set(payload.world_queries) == {"en", "fr"}
    assert payload.world_queries["en"] == "Kerch bridge attack"
    assert len(payload.world_queries["fr"]) <= 60
    assert payload.world_queries["fr"].startswith("pont de Crimée attaque")
    assert not payload.world_queries["fr"].endswith(" ")
    # Cut after a whole word
    assert payload.world_queries["fr"].split()[-1] in {"très", "longue", "explication"}

    assert KeywordExtractionPayload.model_validate({"world_queries": None}).world_queries == {}
    assert KeywordExtractionPayload.model_validate({"world_queries": ["en"]}).world_queries == {}
    assert KeywordExtractionPayload().world_queries == {}


def test_the_factual_payload_needs_no_search_query() -> None:
    country = InvolvedCountry(iso_code="RU", name="Rusland", relevance="doelwit")
    assert country.search_query is None
    blank = InvolvedCountry(iso_code="RU", name="R", relevance="r", search_query="  ")
    assert blank.search_query is None
    payload = FactualPayload.model_validate(
        {
            "summary": "x" * 120,
            "involved_countries": [
                {"iso_code": "UA", "name": "Oekraïne", "relevance": "aanvaller"}
            ],
        }
    )
    assert payload.involved_countries[0].search_query is None


def test_an_outlet_matches_its_subdomains_only() -> None:
    outlet = WorldPressOutlet(domain="zeit.de", name="ZEIT ONLINE", country="DE", language="de")
    assert outlet.matches("https://www.zeit.de/politik")
    assert outlet.matches("https://blog.zeit.de/x")
    assert not outlet.matches("https://diezeit.de/x")


# --- The check: one LLM call per item -----------------------------------------------------------


def test_the_check_reads_the_reason_first_and_the_last_verdict_of_a_line() -> None:
    answer = """Here are my verdicts:
1. the second attack on the bridge, same night -> SAME
3. **the third attack, two days later** -> **OTHER**
2. a preview of the other attack -> other
5. the company that says its missiles were used — SAME
7. something else -> SAME
"""
    verdicts = parse_check(answer, 6)
    assert set(verdicts) == {1, 2, 3, 4, 5, 6}
    assert verdicts[1].same
    assert verdicts[1].reason == "the second attack on the bridge, same night"
    assert not verdicts[3].same and verdicts[3].reason == "the third attack, two days later"
    assert not verdicts[2].same and verdicts[2].reason == "a preview of the other attack"
    assert verdicts[5].same
    # A headline without a line is other news; a number that was not asked (7) counts for nothing
    assert not verdicts[4].same and verdicts[4].reason == "no answer for this headline"
    assert not verdicts[6].same

    # A later line for the same number wins; markdown around the number is no problem
    again = parse_check("**1.** the third attack -> OTHER\n1. no: the same attack -> SAME", 1)
    assert again[1].same and again[1].reason == "no: the same attack"


def test_an_answer_without_a_verdict_cannot_be_read() -> None:
    assert parse_check("I cannot judge these headlines.", 3) is None
    assert parse_check("", 3) is None
    assert parse_check("1. the attack on the bridge\n2. the arrest", 3) is None
    assert parse_check("12. the attack -> SAME", 3) is None  # only numbers that were asked


def test_the_check_prompt_shows_the_item_and_numbers_the_headlines() -> None:
    dutch = [
        DutchArticle(
            outlet=f"Krant {i}",
            title=f"Kop {i}",
            published_at=FIRST_SEEN + timedelta(hours=i),
            text="Woord  van\nde tekst " * 40,
        )
        for i in range(8)
    ]
    hit = SearchHit(
        entry=entry("Атака на Кримський міст", "https://pravda.com.ua", name="Українська правда"),
        country=UKRAINE,
        query=UA_QUERY,
        domain="pravda.com.ua",
        hits=2,
    )
    prompt = build_check_prompt(
        title="Oekraïne valt Krimbrug aan", first_dutch=FIRST_SEEN, dutch=dutch, hits=[hit]
    )
    assert "Title: Oekraïne valt Krimbrug aan" in prompt
    assert "First Dutch article: 2026-11-17 01:08 UTC" in prompt
    assert "- Krant 0, 2026-11-17 01:08: 'Kop 0' (Woord van de tekst" in prompt
    assert "Krant 5" in prompt and "Krant 6" not in prompt  # at most six
    snippet = prompt.split("'Kop 0' (", 1)[1].split("...)", 1)[0]
    assert len(snippet) <= 200
    # Google gives the day only
    assert "1. 2026-11-17, Українська правда: Атака на Кримський міст" in prompt
    assert "-> SAME" in prompt and "-> OTHER" in prompt
    # What led to the occurrence is other news (12478, 2026-12-09: the company's claim)
    assert "what led to this occurrence" in prompt
    assert "\\n" not in prompt


def _country_hits(code: str, count: int, prefix: str) -> list[SearchHit]:
    country = MAPPER.get_country_by_code(code)
    return [
        SearchHit(
            entry=entry(f"{prefix} {i}", f"https://{prefix}{i}.example.com"),
            country=country,
            query="q",
            domain=f"{prefix}{i}.example.com",
            hits=1,
        )
        for i in range(count)
    ]


def test_the_check_gets_ten_per_country_four_per_language_and_forty_at_most() -> None:
    ua = _country_hits("UA", 14, "ua")
    ru = _country_hits("RU", 3, "ru") + [ua[0]]  # an outlet that is a UA candidate already
    seen = {"d:ua1.example.com"}  # the item has this outlet
    world = [
        _world_hit(url, language="en")
        for url in (
            "https://www.nytimes.com",
            "https://www.theguardian.com",
            "https://www.bbc.com",
            "https://www.bbc.co.uk",  # BBC again: one outlet
            "https://www.ft.com",
            "https://www.cnn.com",
        )
    ] + [_world_hit("https://www.spiegel.de", language="de")]

    picked = select_check_candidates([ua, ru], world, seen)
    assert len([hit for hit in picked if hit.country.iso_code == "UA"]) == 10
    assert ua[1] not in picked
    assert [hit for hit in picked if hit.country.iso_code == "RU"] == ru[:3]
    names = [hit.world_press.name for hit in picked if hit.world_press]
    assert names == ["The New York Times", "The Guardian", "BBC", "Financial Times", "DER SPIEGEL"]
    assert seen == {"d:ua1.example.com"}  # not changed

    # Five countries of ten and three languages of four: 62, cut to 40 in turn per group
    many = [_country_hits(code, 12, code.lower()) for code in ("UA", "RU", "IL", "SY", "TR")]
    world = [
        _world_hit(url, language=language)
        for url, language in (
            ("https://www.nytimes.com", "en"),
            ("https://www.theguardian.com", "en"),
            ("https://www.spiegel.de", "de"),
            ("https://www.zeit.de", "de"),
            ("https://www.lemonde.fr", "fr"),
        )
    ]
    picked = select_check_candidates(many, world, set())
    assert len(picked) == CHECK_MAX
    per_country = {code: 0 for code in ("UA", "RU", "IL", "SY", "TR")}
    for hit in picked:
        if hit.world_press is None:
            per_country[hit.country.iso_code] += 1
    assert sorted(per_country.values()) == [7, 7, 7, 7, 7]
    assert len([hit for hit in picked if hit.world_press]) == 5


def _verdicts(other_when) -> FakeLLM:
    """A check that calls a headline other news when ``other_when(line)`` holds."""

    def answer(prompt: str) -> str:
        block = prompt.split("HEADLINES FOUND ABROAD", 1)[1].split("DECISION RULES", 1)[0]
        lines = []
        for line in block.splitlines():
            found = re.match(r"(\d+)\. (.*)", line)
            if found:
                verdict = "OTHER" if other_when(found.group(2)) else "SAME"
                lines.append(f"{found.group(1)}. what it reports -> {verdict}")
        return "\n".join(lines)

    return FakeLLM(answer)


UA_FIVE = [
    entry(
        f"Атака на Кримський міст {i}",
        f"https://outlet{i}.com.ua",
        name=f"Outlet {i}",
        hours=2 + i,
    )
    for i in range(5)
]


@pytest.mark.asyncio
async def test_the_quotas_are_filled_from_what_the_check_calls_the_same_news() -> None:
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory)
    llm = _verdicts(lambda line: "Outlet 0" in line or "Outlet 2" in line)
    service, calls = make_service(
        factory, results={"UA": UA_FIVE}, llm=llm, international_world_press_enabled=False
    )

    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY}, countries=["UA"]
    )

    assert len(llm.prompts) == 1 and result.checked == 5
    assert [a.outlet for a in result.additions] == ["Outlet 1", "Outlet 3", "Outlet 4"]
    assert [r.outlet for r in result.rejected] == ["Outlet 0", "Outlet 2"]
    assert result.rejected[0].reason == "what it reports"
    assert all(a.check_reason == "what it reports" for a in result.additions)
    # Only what is kept is decoded
    assert len([call for call in calls if call[0] == "decode"]) == 3
    assert await article_count(factory) == 3 + 3
    async with factory() as session:
        assert (await session.get(Event, event_id)).international_enriched_at is not None

    # All the same news: three per country (international_max_per_country), nearest first
    factory2, engine2 = await make_session_factory()
    event_id = await seed_item(factory2)
    service, _ = make_service(
        factory2, results={"UA": UA_FIVE}, international_world_press_enabled=False
    )
    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY}, countries=["UA"], dry_run=True
    )
    assert [a.outlet for a in result.additions] == ["Outlet 0", "Outlet 1", "Outlet 2"]
    assert not result.rejected
    await engine.dispose()
    await engine2.dispose()


@pytest.mark.asyncio
async def test_the_world_press_is_filled_from_the_same_news_too() -> None:
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory)
    llm = _verdicts(lambda line: "New York Times" in line)
    service, _ = make_service(factory, llm=llm)

    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY, "RU": RU_QUERY}, world_queries=WORLD,
        dry_run=True,
    )

    world = [a.outlet for a in result.additions if a.world_press]
    assert world == ["The Guardian", "DER SPIEGEL", "Le Monde"]
    assert [(r.outlet, r.world_press) for r in result.rejected] == [("The New York Times", True)]
    await engine.dispose()


@pytest.mark.asyncio
async def test_without_a_verdict_nothing_is_added_and_the_item_waits() -> None:
    for llm in (
        FakeLLM(error=RuntimeError("session limit")),
        FakeLLM("I cannot judge these headlines."),
    ):
        factory, engine = await make_session_factory()
        event_id = await seed_item(factory)
        service, calls = make_service(factory, llm=llm)

        result = await service.enrich_event(
            event_id, country_queries={"UA": UA_QUERY, "RU": RU_QUERY}, world_queries=WORLD
        )

        assert len(llm.prompts) == 1
        assert "check_unavailable" in result.errors
        assert result.articles_added == 0 and not result.additions
        assert not [call for call in calls if call[0] == "decode"]
        assert await article_count(factory) == 3
        async with factory() as session:
            event = await session.get(Event, event_id)
            assert event.international_enriched_at is None
            assert event.article_count == 3
        await engine.dispose()


@pytest.mark.asyncio
async def test_the_check_can_be_left_out_or_switched_off() -> None:
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory)
    llm = FakeLLM(error=AssertionError("asked"))
    queries = {"UA": UA_QUERY, "RU": RU_QUERY}

    service, _ = make_service(factory, llm=llm)
    result = await service.enrich_event(
        event_id, country_queries=queries, world_queries=WORLD, dry_run=True, check=False
    )
    assert not llm.prompts and result.checked == 0 and result.articles_added == 5

    service, _ = make_service(factory, llm=llm, international_check_enabled=False)
    result = await service.enrich_event(
        event_id, country_queries=queries, world_queries=WORLD, dry_run=True
    )
    assert not llm.prompts and result.articles_added == 5
    await engine.dispose()


@pytest.mark.asyncio
async def test_the_check_sees_the_dutch_articles_oldest_first_without_talk_shows() -> None:
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory, dutch=("NOS", "RTL Nieuws", "AD"))
    async with factory() as session:
        hours = {"NOS": 3, "RTL Nieuws": 0, "AD": 1}
        for row in (await session.execute(select(Article))).scalars().all():
            if row.source_name in hours:
                row.published_at = FIRST_SEEN + timedelta(hours=hours[row.source_name])
        foreign = Article(
            guid="int-1",
            url="https://ria.ru/1",
            title="Иностранная статья",
            content="x",
            source_name="РИА Новости",
            is_international=True,
        )
        session.add(foreign)
        await session.flush()
        session.add(EventArticle(event_id=event_id, article_id=foreign.id))
        await session.commit()
    llm = FakeLLM()
    service, _ = make_service(factory, llm=llm, international_world_press_enabled=False)

    await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY}, countries=["UA"], dry_run=True
    )

    prompt = llm.prompts[0]
    block = prompt.split("Dutch articles, oldest first:", 1)[1].split("HEADLINES", 1)[0]
    outlets = [line.split(",")[0] for line in block.strip().splitlines()]
    assert outlets == ["- RTL Nieuws", "- AD", "- NOS"]
    assert "Lighthouse TV" not in prompt and "РИА" not in block
    assert "First Dutch article: 2026-11-17 01:08 UTC" in prompt
    assert "Title: Oekraïne valt Krimbrug voor tweede dag op rij aan" in prompt
    await engine.dispose()


# --- Real times: the article's own page ---------------------------------------------------------

GOOGLE_DAY = datetime(2026, 11, 17, 8, 0, tzinfo=timezone.utc)


def test_googles_day_is_no_hour() -> None:
    dated = dated_query(UA_QUERY, FIRST_SEEN)
    assert not has_known_hour(GOOGLE_DAY, dated)
    assert not has_known_hour(None, dated)
    assert has_known_hour(GOOGLE_DAY + timedelta(seconds=1), dated)
    assert has_known_hour(GOOGLE_DAY, UA_QUERY)  # without date operators Google gives the hour
    # The query's days (16-19 November) and a day on each side
    assert page_time_window(FIRST_SEEN) == (
        datetime(2026, 11, 15, tzinfo=timezone.utc),
        datetime(2026, 11, 21, tzinfo=timezone.utc),
    )
    assert page_time_window(None) is None


def test_the_page_names_its_time_in_meta_json_ld_or_a_time_element() -> None:
    utc = timezone.utc
    meta = (
        '<head><meta property="article:published_time" content="2026-11-17T09:45:00+02:00">'
        '<meta name="date" content="2026-11-18T10:00:00Z"></head>'
    )
    assert page_published_time(meta) == datetime(2026, 11, 17, 7, 45, tzinfo=utc)
    og = '<meta property="og:published_time" content="2026-11-17T14:32:00.000Z">'
    assert page_published_time(og) == datetime(2026, 11, 17, 14, 32, tzinfo=utc)
    itemprop = '<span itemprop="datePublished" content="2026-11-17T06:05:00+03:00"></span>'
    assert page_published_time(itemprop) == datetime(2026, 11, 17, 3, 5, tzinfo=utc)
    # A date alone gives no hour: the next place that has one counts
    json_ld = (
        '<meta name="pubdate" content="2026-11-17">'
        '<script type="application/ld+json">{"@context": "https://schema.org", "@graph": ['
        '{"@type": "WebPage"}, {"@type": "NewsArticle", "datePublished": '
        '"2026-11-17T11:20:00+01:00"}]}</script>'
    )
    assert page_published_time(json_ld) == datetime(2026, 11, 17, 10, 20, tzinfo=utc)
    element = '<article><time datetime="2026-11-17T16:00:00+00:00">17 nov</time></article>'
    assert page_published_time(element) == datetime(2026, 11, 17, 16, 0, tzinfo=utc)
    # The meta tag wins over a time element of another piece further down
    both = (
        '<meta property="article:published_time" content="2026-11-17T09:00:00Z">'
        '<aside><time datetime="2026-11-10T09:00:00Z"></time></aside>'
    )
    assert page_published_time(both) == datetime(2026, 11, 17, 9, 0, tzinfo=utc)
    assert parse_page_time("Tue, 17 Nov 2026 14:32:00 +0300") == datetime(
        2026, 11, 17, 11, 32, tzinfo=utc
    )

    # No zone (off by hours), midnight (a date written as a time), a date alone, broken JSON
    no_zone = '<meta property="article:published_time" content="2026-11-17T09:45:00">'
    midnight = '<meta property="article:published_time" content="2026-11-17T00:00:00+03:00">'
    for html in (
        no_zone,
        midnight,
        '<meta name="date" content="2026-11-17">',
        '<script type="application/ld+json">{broken</script>',
        "<html><body>Geen tijd</body></html>",
        "",
    ):
        assert page_published_time(html) is None, html


def day_entry(title: str, url: str, name: str) -> GoogleNewsEntry:
    return dataclasses.replace(entry(title, url, name=name), published_at=GOOGLE_DAY)


UA_DAY = [
    day_entry(f"Атака на Кримський міст {i}", f"https://{letter}.com.ua", letter.upper())
    for i, letter in enumerate("abcde")
]
PAGES = {
    "a.com.ua": with_text(
        '<meta property="article:published_time" content="2026-11-17T09:45:00+02:00">'
    ),
    "b.com.ua": "<html><body>Geen tijd</body></html>",
    # A week later: outside the query's days, not this article's time
    "c.com.ua": with_text(
        '<script type="application/ld+json">{"datePublished": "2026-11-25T10:00:00Z"}</script>'
    ),
    "d.com.ua": with_text('<time datetime="2026-11-17T12:30:00+00:00"></time>'),
    "e.com.ua": with_text('<meta itemprop="datePublished" content="2026-11-16T22:10:00+00:00">'),
}


@pytest.mark.asyncio
async def test_a_kept_article_gets_the_time_of_its_page_or_is_left_out() -> None:
    factory, engine = await make_session_factory()
    event_id = await seed_item(factory)
    pages = FakePages(PAGES)
    service, calls = make_service(
        factory, results={"UA": UA_DAY}, pages=pages, international_world_press_enabled=False
    )

    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY}, countries=["UA"]
    )

    # b has no time and c's lies outside the days: their places go to d and e
    assert [a.outlet for a in result.additions] == ["A", "D", "E"]
    assert result.no_time == 2 and result.page_times == 3
    assert [(u.outlet, u.reason) for u in result.untimed] == [
        ("B", "page names no time with an hour and a zone"),
        ("C", "page time 2026-11-25 10:00 UTC lies outside the days searched"),
    ]
    assert all(a.time_source == "page" for a in result.additions)
    assert [a.published_at for a in result.additions] == [
        datetime(2026, 11, 17, 7, 45, tzinfo=timezone.utc),
        datetime(2026, 11, 17, 12, 30, tzinfo=timezone.utc),
        datetime(2026, 11, 16, 22, 10, tzinfo=timezone.utc),
    ]
    async with factory() as session:
        stored = (
            await session.execute(select(Article).where(Article.url.like("https://a.com.ua/%")))
        ).scalar_one()
        assert stored.published_at.replace(tzinfo=None) == datetime(2026, 11, 17, 7, 45)
        assert (
            await session.execute(select(Article).where(Article.url.like("https://b.com.ua/%")))
        ).scalar_one_or_none() is None

    # A dry run that does not decode reads no page: the times are not checked
    factory2, engine2 = await make_session_factory()
    event_id = await seed_item(factory2)
    pages = FakePages(PAGES)
    service, _ = make_service(
        factory2, results={"UA": UA_DAY}, pages=pages, international_world_press_enabled=False
    )
    result = await service.enrich_event(
        event_id, country_queries={"UA": UA_QUERY}, countries=["UA"], dry_run=True
    )
    assert not pages.calls
    assert [a.time_source for a in result.additions] == ["unchecked"] * 3
    assert result.no_time == 0 and result.page_times == 0
    await engine.dispose()
    await engine2.dispose()


@pytest.mark.asyncio
async def test_the_page_comes_only_from_public_hosts_and_at_most_a_megabyte(monkeypatch) -> None:
    # Refused before any request
    assert await fetch_page_html("ftp://example.com/x") is None
    assert await fetch_page_html("http://127.0.0.1/x") is None
    assert await fetch_page_html("http://localhost:8000/admin") is None

    public = {"news.example.com", "big.example.com", "pdf.example.com"}

    async def fake_public(host: str) -> bool:
        return host in public

    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.host)
        if request.url.host == "news.example.com":
            return httpx.Response(302, headers={"location": "http://intranet.example.com/x"})
        if request.url.host == "big.example.com":
            html = b"<html>" + b"a" * 2_500_000
            return httpx.Response(200, headers={"content-type": "text/html"}, content=html)
        if request.url.host == "pdf.example.com":
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"secret")

    real_client = httpx.AsyncClient
    monkeypatch.setattr(enrichment, "is_public_host", fake_public)
    monkeypatch.setattr(
        enrichment.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    # A redirect to a host that is not public is not followed
    assert await fetch_page_html("https://news.example.com/a") is None
    assert asked == ["news.example.com"]
    body = await fetch_page_html("https://big.example.com/a")
    assert body is not None and len(body) <= 1_000_000
    assert await fetch_page_html("https://pdf.example.com/a") is None


# --- The other news items of the item's story (2026-12-09) -------------------------------------


async def _story(session, story: int, items: list[tuple[str, int, dict]]) -> dict[str, Event]:
    """Items of one story: (title, hours after FIRST_SEEN, extra columns)."""

    events = {}
    for number, (title, hours, extra) in enumerate(items):
        event = Event(
            slug=f"verhaal-{story}-{number}",
            title=title,
            first_seen_at=FIRST_SEEN + timedelta(hours=hours),
            last_updated_at=FIRST_SEEN + timedelta(hours=hours),
            article_count=1,
            **extra,
        )
        session.add(event)
        events[title] = event
    await session.flush()
    first = next(iter(events.values()))
    for event in events.values():
        event.story_id = first.id
    await session.commit()
    return events


def test_a_long_story_shows_the_items_nearest_in_time_oldest_first() -> None:
    from backend.app.services.event_stories import StoryNews, nearest_story_news

    items = [
        StoryNews(event_id=number, title=f"Stap {number}", first_seen_at=FIRST_SEEN + timedelta(days=number))
        for number in range(8)
    ]
    shown = nearest_story_news(reversed(items), FIRST_SEEN + timedelta(days=5), limit=3)
    assert [item.event_id for item in shown] == [4, 5, 6]
    assert nearest_story_news(items, None, limit=0) == []
    # An item without a moment does not break the order
    undated = StoryNews(event_id=99, title="Zonder moment", first_seen_at=None)
    assert [item.event_id for item in nearest_story_news([undated, items[1]], FIRST_SEEN)] == [99, 1]


async def test_the_other_news_of_a_story_leaves_out_the_item_itself_and_merged_items() -> None:
    from backend.app.services.event_stories import other_story_news

    factory, engine = await make_session_factory()
    async with factory() as session:
        events = await _story(
            session,
            1,
            [
                ("Oekraïne valt Krimbrug aan", 0, {}),
                ("Hengelo-bedrijf leverde raketten", 15, {}),
                ("Rusland beschuldigt Nederland", 34, {}),
                ("Dubbel bericht over de beschuldiging", 35, {}),
                ("Krimbrug voor derde keer aangevallen", 52, {"archived_at": FIRST_SEEN + timedelta(days=9)}),
            ],
        )
        events["Dubbel bericht over de beschuldiging"].merged_into_event_id = events["Rusland beschuldigt Nederland"].id
        loose = Event(slug="los", title="Ander nieuws", first_seen_at=FIRST_SEEN, last_updated_at=FIRST_SEEN, article_count=1)
        session.add(loose)
        await session.commit()

        others = await other_story_news(session, events["Rusland beschuldigt Nederland"])
        # Oldest first; an archived item is still other news; the merged one stands in this item
        assert [item.title for item in others] == [
            "Oekraïne valt Krimbrug aan",
            "Hengelo-bedrijf leverde raketten",
            "Krimbrug voor derde keer aangevallen",
        ]
        assert await other_story_news(session, loose) == []
        nearest = await other_story_news(session, events["Rusland beschuldigt Nederland"], limit=1)
        assert [item.title for item in nearest] == ["Krimbrug voor derde keer aangevallen"]
    await engine.dispose()


def test_the_check_prompt_names_the_other_news_of_the_story() -> None:
    """Story 14.54 (2026-12-09): with the titles alone, pieces about the damage of the second
    attack still came with the item about the first (22 judged the same, 10 wrongly); with a
    letter and the items' headlines to set each headline against, 11 and none."""
    from backend.app.services.event_stories import StoryNews

    hit = SearchHit(
        entry=entry("Destinus розкрила подробиці", "https://ukrmedia.news", name="UkrMedia"),
        country=UKRAINE,
        query=UA_QUERY,
        domain="ukrmedia.news",
        hits=2,
    )
    story = [
        StoryNews(
            event_id=12088,
            title="Oekraïne valt Krimbrug voor tweede dag op rij aan",
            first_seen_at=FIRST_SEEN,
            headlines=("Krimbrug voor tweede dag aangevallen", "Krimbrug deels ingestort"),
        ),
        StoryNews(event_id=13113, title="Krimbrug voor derde keer aangevallen", first_seen_at=None),
    ]
    prompt = build_check_prompt(
        title="Krimbrug doelwit van aanval", first_dutch=FIRST_SEEN, dutch=[], hits=[hit], story=story
    )
    assert "THE NEWS ITEM (A):" in prompt
    assert "OTHER NEWS ITEMS OF THE SAME STORY" in prompt
    assert "B. started 2026-11-17: Oekraïne valt Krimbrug voor tweede dag op rij aan" in prompt
    assert (
        "   Dutch headlines: 'Krimbrug voor tweede dag aangevallen'; 'Krimbrug deels ingestort'"
        in prompt
    )
    # No moment, no headlines: the letter and the title
    assert "C. Krimbrug voor derde keer aangevallen\n" in prompt
    assert "what one of the other news items of the same story reports" in prompt
    assert "the item it fits best" in prompt and "SAME only with A" in prompt
    assert prompt.index("OTHER NEWS ITEMS") < prompt.index("HEADLINES FOUND ABROAD")
    assert "\\n" not in prompt

    # An item without a story gets neither the block nor the rule, and the plain answer format
    alone = build_check_prompt(
        title="Journalist doodgeschoten", first_dutch=FIRST_SEEN, dutch=[], hits=[hit]
    )
    assert "OTHER NEWS ITEMS" not in alone and "same story reports" not in alone
    assert "THE NEWS ITEM:" in alone and "fits best" not in alone
    assert "3. the attack on the bridge, the same night -> SAME" in alone

    # More items than letters: the first six get one
    many = [
        StoryNews(event_id=number, title=f"Stap {number}", first_seen_at=None)
        for number in range(len(enrichment.STORY_LETTERS) + 2)
    ]
    long_story = build_check_prompt(
        title="Krimbrug", first_dutch=FIRST_SEEN, dutch=[], hits=[hit], story=many
    )
    assert "G. Stap 5" in long_story and "Stap 6" not in long_story


def test_a_headline_that_fits_another_item_of_the_story_is_other_news() -> None:
    answer = """1. the attack on the bridge, the same night, A -> SAME
2. the damage after the next attack a day later, B -> SAME
3. is the bridge beyond repair, item C -> SAME
4. the war in general, none -> OTHER
5. the first attack (A) -> SAME
"""
    verdicts = parse_check(answer, 5, letters="BC")
    assert [verdicts[number].same for number in range(1, 6)] == [True, False, False, False, True]
    assert verdicts[2].reason == "the damage after the next attack a day later, B"
    # Without a story a capital at the end of the reason means nothing
    plain = parse_check("1. the visit to plant B -> SAME", 1)
    assert plain[1].same
    # A letter that names no item of this story does not count either
    assert parse_check("1. the visit to plant F -> SAME", 1, letters="BC")[1].same


async def test_the_other_news_of_a_story_can_bring_its_dutch_headlines() -> None:
    from backend.app.services.event_stories import other_story_news

    factory, engine = await make_session_factory()
    async with factory() as session:
        events = await _story(
            session,
            1,
            [("Krimbrug aangevallen", 0, {}), ("Krimbrug voor tweede dag aangevallen", 18, {})],
        )
        second = events["Krimbrug voor tweede dag aangevallen"]
        articles = [
            ("Krimbrug deels ingestort", 3, {}),
            ("Rusland: Krimbrug voor tweede dag aangevallen", 1, {}),
            ("Rusland: Krimbrug  voor tweede dag aangevallen", 2, {}),  # the same headline once
            ("Crimea bridge partly collapses", 0, {"is_international": True}),
            ("Tafel over de brug", 0, {"source_metadata": {"media_type": "talkshow"}}),
            ("Beelden van de verwoeste brug", 4, {}),
        ]
        for number, (title, hours, extra) in enumerate(articles):
            article = Article(
                guid=f"st-{number}",
                url=f"https://example.com/st-{number}",
                title=title,
                content="Tekst.",
                source_name=f"Krant {number}",
                published_at=FIRST_SEEN + timedelta(hours=18 + hours),
                fetched_at=FIRST_SEEN + timedelta(hours=18 + hours),
                **extra,
            )
            session.add(article)
            await session.flush()
            session.add(
                EventArticle(
                    event_id=second.id,
                    article_id=article.id,
                    similarity_score=1.0,
                    linked_at=FIRST_SEEN,
                )
            )
        await session.commit()

        first = events["Krimbrug aangevallen"]
        (other,) = await other_story_news(session, first, headlines=2)
        assert other.headlines == (
            "Rusland: Krimbrug voor tweede dag aangevallen",
            "Krimbrug deels ingestort",
        )
        # Not asked for: no headlines (the keyword step shows the titles alone)
        assert (await other_story_news(session, first))[0].headlines == ()
        # An item without articles has none
        assert (await other_story_news(session, second, headlines=2))[0].headlines == ()
    await engine.dispose()


async def test_the_keyword_step_reads_the_headlines_and_the_other_news_of_the_story(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """12478 (2026-12-09): with the title, a stale description and the entities alone, the
    queries named the company's claim of the day before."""
    from backend.app.llm import prompt_builder
    from backend.app.llm.prompt_builder import KEYWORD_HEADLINES, PromptBuilder

    async def only_context(key: str, fallback: str) -> str:
        assert key == "keyword_extraction"
        return "{event_context}"

    monkeypatch.setattr(prompt_builder, "_get_prompt_from_db", only_context)
    factory, engine = await make_session_factory()
    async with factory() as session:
        events = await _story(
            session,
            1,
            [("Hengelo-bedrijf leverde raketten", 0, {}), ("Rusland beschuldigt Nederland", 19, {})],
        )
        item = events["Rusland beschuldigt Nederland"]
        headlines = [
            ("Rusland: mengt Nederland zich in oorlog?", 2, {}),
            ("Russische ambassade reageert op Krimbrugaanval", 1, {}),
            ("Russische ambassade reageert op Krimbrugaanval", 3, {}),  # the same headline once
            ("Russia asks if Netherlands joined", 0, {"is_international": True}),
            ("Tafel over Rusland", 0, {"source_metadata": {"talkshow": {"programme": "Pauw"}}}),
            *[(f"Latere kop {number}", 4 + number, {}) for number in range(KEYWORD_HEADLINES)],
        ]
        for number, (title, hours, extra) in enumerate(headlines):
            article = Article(
                guid=f"kw-{number}",
                url=f"https://example.com/kw-{number}",
                title=title,
                content="Tekst.",
                source_name=f"Krant {number}",
                published_at=FIRST_SEEN + timedelta(hours=20 + hours),
                fetched_at=FIRST_SEEN + timedelta(hours=20 + hours),
                **extra,
            )
            session.add(article)
            await session.flush()
            session.add(EventArticle(event_id=item.id, article_id=article.id, similarity_score=1.0, linked_at=FIRST_SEEN))
        await session.commit()
        item_id, first_id = item.id, events["Hengelo-bedrijf leverde raketten"].id

    builder = PromptBuilder(session_factory=factory, settings=make_settings())
    context = (await builder.build_keyword_extraction_prompt(item_id)).prompt
    assert (
        "- Dutch headlines, oldest first: 'Russische ambassade reageert op Krimbrugaanval'; "
        "'Rusland: mengt Nederland zich in oorlog?'; 'Latere kop 0'; 'Latere kop 1'; 'Latere kop 2'"
    ) in context
    assert "Russia asks" not in context and "Tafel over Rusland" not in context
    assert (
        "- Other news items of the same story (other news, each with its own item): "
        "2026-11-17 'Hengelo-bedrijf leverde raketten'"
    ) in context

    # The story's first item sees the later one; an item without a story has no such line
    first = (await builder.build_keyword_extraction_prompt(first_id)).prompt
    assert "2026-11-17 'Rusland beschuldigt Nederland'" in first
    assert "Dutch headlines" not in first  # it has no articles here
    await engine.dispose()


def test_the_keyword_template_asks_for_this_items_own_step() -> None:
    from backend.app.llm.prompt_builder import _FILE_KEYWORD_TEMPLATE

    assert "other news items of the same story" in _FILE_KEYWORD_TEMPLATE
    assert "{event_context}" in _FILE_KEYWORD_TEMPLATE
    assert "\\n" not in _FILE_KEYWORD_TEMPLATE
