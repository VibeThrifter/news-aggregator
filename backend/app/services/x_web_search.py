"""Op X (Story 14.50): find posts on X about a news item for free, through Google.

X has no free search, and Grok's `x_search` costs about $0.11 a news item. Google does index
posts on X and shows them to a browser that is not logged in (`site:x.com <words>`), so this
module asks Google in the Playwright browser and returns the addresses of the posts it lists.
Plain HTTP gets a captcha at every search engine (measured 2026-12-07: DuckDuckGo, Bing, Brave,
Startpage, Yandex, Mojeek; the Nitter mirrors are closed), a browser does not.

Only addresses come from here. Text, writer and time are read by the app itself from the post's
address (`social_posts.read_post`), never from Google's snippet. A post's number holds its time,
so posts outside the window fall away before anything is read.

Google answers a script that asks too much with a captcha: the search stops there
(`SearchBlockedError`), and `PAUSE_SECONDS` lies between two queries. No key, no LLM.
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus, unquote

import structlog

logger = structlog.get_logger(__name__)

GOOGLE_URL = "https://www.google.com/search?hl=nl&num=20&q={query}"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
PAUSE_SECONDS = 4.0
RESOLVE_POLLS = 40
RESOLVE_TABS = 3
NAME_QUERIES = 2
MAX_QUERIES = 6
MAX_POSTS = 40
WINDOW_BEFORE = timedelta(days=1)
WINDOW_AFTER = timedelta(days=4)
# X's post numbers count milliseconds from this moment (the upper bits of the number).
X_EPOCH_MS = 1288834974657

_STATUS = re.compile(
    r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/(\d{6,20})"
)
_X_HOST = re.compile(r"^https?://([a-z]+\.)?(x|twitter)\.com/")
_GOOGLE_HOST = re.compile(r"^https?://([a-z]+\.)?google\.[a-z.]+/")
_WORD = re.compile(r"[\w']+")
_STOP = frozenset(
    "de het een en van in op te voor met na bij uit over aan om als is zijn nog niet ook door naar "
    "tot gaat wordt worden heeft hebben alsnog vijf vier twee drie tijdens steeds meer weer wil "
    "tegen zegt volgens dat die dit deze maar wel geen".split()
)


class SearchBlockedError(Exception):
    """Google asked for a captcha: stop searching for now."""


@dataclass(frozen=True)
class FoundPost:
    """A post Google listed: its address, and the query that brought it up."""

    handle: str
    post_id: str
    query: str

    @property
    def url(self) -> str:
        return f"https://x.com/{self.handle}/status/{self.post_id}"

    @property
    def at(self) -> datetime:
        return post_time(self.post_id)


def post_time(post_id: str) -> datetime:
    """When a post was written, read from its number."""

    return datetime.fromtimestamp(((int(post_id) >> 22) + X_EPOCH_MS) / 1000, tz=timezone.utc)


def title_words(title: str) -> list[str]:
    """The words of a headline that set it apart: names first, then the longest."""

    words: list[str] = []
    for word in _WORD.findall(title):
        named = word.isupper() and len(word) > 1
        known = {w.lower() for w in words} | _STOP
        if (len(word) > 2 or named) and word.lower() not in known:
            words.append(word)
    words.sort(key=lambda w: (not w[0].isupper(), -len(w)))
    return words


def queries_for(
    title: str,
    first: datetime,
    *,
    names: Sequence[str] = (),
    headlines: Sequence[str] = (),
) -> list[str]:
    """Google queries for one news item, the ones that find most first.

    The headline's most distinctive words (three, two), the people and organisations of the news
    each with the headline's first word, the words the outlets' headlines share, and the headline
    once without dates. Measured 2026-12-08 on three items: every kind brought accounts the
    others did not; `site:twitter.com` and one word alone brought nothing.
    """

    words = title_words(title)
    if not words:
        return []
    after = (first - WINDOW_BEFORE).strftime("%Y-%m-%d")
    before = (first + WINDOW_AFTER + timedelta(days=1)).strftime("%Y-%m-%d")
    dated = f" after:{after} before:{before}"
    queries = [f"site:x.com {' '.join(words[:count])}{dated}" for count in (3, 2)]
    for name in [n for n in names if _WORD.search(n) and len(n) > 2][:NAME_QUERIES]:
        other = next((w for w in words if w.lower() not in name.lower()), "")
        queries.append(f'site:x.com "{name}" {other}'.rstrip() + dated)
    shared = shared_words(headlines, skip=words[:3])
    if shared:
        queries.append(f"site:x.com {' '.join([words[0], *shared[:2]])}{dated}")
    queries.append(f"site:x.com {' '.join(words[:4])}")
    unique: list[str] = []
    for query in queries:
        if query not in unique:
            unique.append(query)
    return unique[:MAX_QUERIES]


def shared_words(headlines: Sequence[str], *, skip: Sequence[str] = ()) -> list[str]:
    """Words that stand in most of the outlets' headlines, the most shared first."""

    counts: Counter[str] = Counter()
    for headline in headlines:
        counts.update({word.lower() for word in title_words(headline)})
    left_out = {word.lower() for word in skip}
    return [word for word, count in counts.most_common(8) if count > 1 and word not in left_out]


def status_links(text: str) -> list[tuple[str, str]]:
    """Every post address in a text, as (account, number), in order, each number once."""

    seen: set[str] = set()
    found = []
    for handle, post_id in _STATUS.findall(unquote(text)):
        if post_id not in seen and handle.lower() != "i":
            seen.add(post_id)
            found.append((handle, post_id))
    return found


def in_window(post_id: str, first: datetime) -> bool:
    if first.tzinfo is None:
        first = first.replace(tzinfo=timezone.utc)
    return first - WINDOW_BEFORE <= post_time(post_id) <= first + WINDOW_AFTER


async def _result_links(page) -> list[str]:  # type: ignore[no-untyped-def]
    return await page.eval_on_selector_all(
        "a[href]", "els => els.filter(e => e.querySelector('h3')).map(e => e.href)"
    )


async def _resolve(side, href: str) -> str:  # type: ignore[no-untyped-def]
    """Where a result of Google goes. Google hides the address behind its own redirect and lets
    only a browser through (a plain request gets "Je verzoek wordt geverifieerd" after two)."""

    try:
        await side.goto(href, wait_until="commit", timeout=15000)
    except Exception as exc:  # noqa: BLE001 - X's own page may fail to load: the address is enough
        logger.debug("x_web_search_link_unresolved", error=str(exc))
    # After two results Google first shows "Je verzoek wordt geverifieerd" and goes on by itself.
    for _ in range(RESOLVE_POLLS):
        if not _GOOGLE_HOST.match(side.url):
            break
        await side.wait_for_timeout(250)
    return str(side.url)


async def _blank(route) -> None:  # type: ignore[no-untyped-def]
    """X's page is never loaded: only its address is read."""

    if route.request.resource_type == "document":
        await route.fulfill(status=200, content_type="text/html", body="")
    else:
        await route.abort()


async def _google(context, page, query: str) -> list[tuple[str, str]]:  # type: ignore[no-untyped-def]
    address = GOOGLE_URL.format(query=quote_plus(query))
    await page.goto(address, wait_until="domcontentloaded", timeout=30000)
    await page.wait_for_timeout(1500)
    refuse = page.get_by_role("button", name="Alles afwijzen")
    if await refuse.count():
        await refuse.first.click()
        await page.wait_for_timeout(3000)
    if "/sorry/" in page.url:
        raise SearchBlockedError(query)
    tabs = asyncio.Semaphore(RESOLVE_TABS)

    async def address_of(href: str) -> list[tuple[str, str]]:
        direct = status_links(href)
        if direct or "google." not in href:
            return direct
        async with tabs:
            side = await context.new_page()
            try:
                await side.route(_X_HOST, _blank)
                return status_links(await _resolve(side, href))
            finally:
                await side.close()

    found = await asyncio.gather(*[address_of(href) for href in await _result_links(page)])
    return [link for links in found for link in links]


async def search_x_posts(
    title: str,
    first: datetime,
    *,
    names: Sequence[str] = (),
    headlines: Sequence[str] = (),
    max_posts: int = MAX_POSTS,
) -> list[FoundPost]:
    """The posts on X Google lists for this news, written in the days around it."""

    from playwright.async_api import async_playwright

    queries = queries_for(title, first, names=names, headlines=headlines)
    found: dict[str, FoundPost] = {}
    if not queries:
        return []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=True, args=["--disable-blink-features=AutomationControlled"]
        )
        try:
            context = await browser.new_context(user_agent=USER_AGENT, locale="nl-NL")
            await context.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"
            )
            page = await context.new_page()
            for number, query in enumerate(queries):
                if number:
                    await asyncio.sleep(PAUSE_SECONDS)
                try:
                    links = await _google(context, page, query)
                except SearchBlockedError:
                    logger.warning("x_web_search_blocked", query=query)
                    if not found:
                        raise
                    break
                for handle, post_id in links:
                    if post_id not in found and in_window(post_id, first):
                        found[post_id] = FoundPost(handle, post_id, query)
                logger.info("x_web_search_query", query=query, links=len(links), kept=len(found))
                if len(found) >= max_posts:
                    break
        finally:
            await browser.close()
    return list(found.values())[:max_posts]
