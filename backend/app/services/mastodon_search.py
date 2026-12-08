"""Op Mastodon (Story 14.50): find posts on Mastodon about a news item, for free.

Like the searches on X (`x_web_search.py`) and Bluesky (`bluesky_search.py`) this gives candidates,
never a verdict: the same check decides which post adds something to the articles.

Mastodon has no free word search: a server searches posts only for a logged-in account, and only
posts whose writer allowed it (measured 2026-12-08: `/api/v2/search` gives nothing without a key on
mastodon.social, mastodon.nl, mastodon.online and todon.nl). What every server does show without
an account is the timeline of a hashtag, with the posts of other servers it knows. So the three
most distinctive headline words are asked as hashtags ("#Rwanda", "#terugkeerhub") on the biggest
server (mastodon.social, which knows the most other servers) and on the biggest Dutch one
(mastodon.nl). A post number holds its time, so the window (a day before the first article to
four days after it, as on X and Bluesky) is asked directly. A hashtag is one word, so a post
counts only when its text holds at least two headline words; the posts are ordered by how many,
then by favourites and boosts, and the first ``max_posts`` go on.

Left out: posts not in Dutch, answers, boosts, accounts that call themselves a bot (most news
feeds there), texts shorter than ``MIN_CHARS``, an account on a news site's own server, an address
that is not a Mastodon post (it could not be read), and a text another post already has.

social.overheid.nl (the government's server, official accounts only) is not asked: its posts are
statistics, traffic and provincial news, and on 2026-12-08 none of 827 in the windows of six
political news items held two headline words; the press releases of those senders are read by
Official Sources already.

No key, no LLM. A server that fails is logged; when every query failed, the search raises
(`MastodonSearchError`): a failure never reads as "no posts".
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import structlog

from backend.app.services.bluesky_search import is_news_account, matched_words, title_words
from backend.app.services.social_posts import (
    TIMEOUT_SECONDS,
    USER_AGENT,
    html_text,
    mastodon_handle,
    mastodon_links,
    parse_post_url,
)

logger = structlog.get_logger(__name__)

SERVERS = ("mastodon.social", "mastodon.nl")
LANGUAGE = "nl"
TAGS = 3
PAGE_SIZE = 40
PAGES_PER_TAG = 3
MIN_CHARS = 60
MIN_MATCHED = 2
MAX_POSTS = 10
PAUSE_SECONDS = 0.3
WINDOW_BEFORE = timedelta(days=1)
WINDOW_AFTER = timedelta(days=4)
RANK_WORDS = 6
SAME_TEXT_CHARS = 100

_PAGE = re.compile(r"(?:https?://|www\.)\S+")


class MastodonSearchError(Exception):
    """No server answered the search."""


@dataclass(frozen=True)
class FoundMastodonPost:
    """A post a hashtag timeline gave, as the server gives it."""

    url: str
    handle: str
    query: str
    name: str
    text: str
    at: datetime
    likes: int
    links: tuple[str, ...]
    matched: int


def hashtags_for(title: str) -> list[str]:
    """The headline's most distinctive words as hashtags (letters and digits only), each once."""

    tags: list[str] = []
    for word in title_words(title):
        tag = re.sub(r"[^\w]", "", word.lower())
        if tag and tag not in tags:
            tags.append(tag)
        if len(tags) == TAGS:
            break
    return tags


def number_at(moment: datetime) -> str:
    """The post number Mastodon gives at this moment (milliseconds in the upper bits)."""

    return str(int(moment.timestamp() * 1000) << 16)


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def post_from_status(
    status: Mapping[str, Any], server: str, tag: str, words: list[str]
) -> FoundMastodonPost | None:
    """A candidate from one post of a timeline; None for what is left out by the post alone."""

    account = status.get("account") if isinstance(status.get("account"), Mapping) else {}
    content = status.get("content")
    if status.get("reblog") or status.get("in_reply_to_id") or account.get("bot"):
        return None
    if status.get("language") != LANGUAGE or status.get("visibility") not in (None, "public"):
        return None
    ref = parse_post_url(str(status.get("url") or ""))
    if ref is None or ref.platform != "mastodon":
        return None
    text = html_text(content)
    if len(text) < MIN_CHARS:
        return None
    try:
        at = _utc(datetime.fromisoformat(str(status.get("created_at")).replace("Z", "+00:00")))
    except ValueError:
        return None
    likes = sum(
        value
        for value in (status.get("favourites_count"), status.get("reblogs_count"))
        if isinstance(value, int) and value > 0
    )
    return FoundMastodonPost(
        url=ref.url,
        handle=mastodon_handle(account, server),
        query=f"#{tag}",
        name=" ".join(str(account.get("display_name") or account.get("username") or "").split()),
        text=text,
        at=at,
        likes=likes,
        links=tuple(mastodon_links(content, status.get("card"))),
        matched=matched_words(text, words[:RANK_WORDS]),
    )


def choose(
    posts: Iterable[FoundMastodonPost],
    first: datetime,
    *,
    words: int,
    news_sites: Iterable[str] = (),
    max_posts: int = MAX_POSTS,
) -> list[FoundMastodonPost]:
    """The posts that go on: in the window, enough headline words, no news site, each text once."""

    first = _utc(first)
    sites = {site.lower() for site in news_sites}
    need = min(MIN_MATCHED, words)
    seen: set[str] = set()
    chosen: list[FoundMastodonPost] = []
    for post in sorted(posts, key=lambda p: (-p.matched, -p.likes, p.at)):
        if post.matched < need or not first - WINDOW_BEFORE <= post.at <= first + WINDOW_AFTER:
            continue
        if is_news_account(post.handle.partition("@")[2], sites):
            continue
        key = " ".join(_PAGE.sub("", post.text).lower().split())[:SAME_TEXT_CHARS]
        if key in seen:
            continue
        seen.add(key)
        chosen.append(post)
    return chosen[:max_posts]


async def _timeline(
    http: httpx.AsyncClient, server: str, tag: str, first: datetime
) -> list[Mapping[str, Any]]:
    """The posts with this hashtag in the window, newest first, at most PAGES_PER_TAG pages."""

    start = first - WINDOW_BEFORE
    max_id = number_at(first + WINDOW_AFTER)
    found: list[Mapping[str, Any]] = []
    for page in range(PAGES_PER_TAG):
        if page:
            await asyncio.sleep(PAUSE_SECONDS)
        response = await http.get(
            f"https://{server}/api/v1/timelines/tag/{tag}",
            params={"limit": PAGE_SIZE, "max_id": max_id},
        )
        response.raise_for_status()
        statuses = response.json()
        if not isinstance(statuses, list) or not statuses:
            break
        for status in statuses:
            if not isinstance(status, Mapping):
                continue
            try:
                at = _utc(
                    datetime.fromisoformat(str(status.get("created_at")).replace("Z", "+00:00"))
                )
            except ValueError:
                continue
            if at < start:
                return found
            found.append(status)
        max_id = str(statuses[-1].get("id") or "")
        if not max_id:
            break
    return found


async def search_mastodon_posts(
    title: str,
    first: datetime,
    *,
    max_posts: int = MAX_POSTS,
    news_sites: Iterable[str] = (),
    client: httpx.AsyncClient | None = None,
) -> list[FoundMastodonPost]:
    """The posts on Mastodon about this news, written in the days around it, best first."""

    words = title_words(title)
    tags = hashtags_for(title)
    if not tags:
        return []
    first = _utc(first)
    own = client is None
    http = client or httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS, follow_redirects=False, headers={"User-Agent": USER_AGENT}
    )
    found: dict[str, FoundMastodonPost] = {}
    asked = failed = 0
    try:
        for server in SERVERS:
            for tag in tags:
                if asked:
                    await asyncio.sleep(PAUSE_SECONDS)
                asked += 1
                try:
                    statuses = await _timeline(http, server, tag, first)
                except (httpx.HTTPError, ValueError) as exc:
                    failed += 1
                    logger.warning(
                        "mastodon_search_failed", server=server, tag=tag, error=str(exc)[:200]
                    )
                    continue
                for status in statuses:
                    post = post_from_status(status, server, tag, words)
                    # The same post through two servers: one address, the writer's own
                    if post is not None and post.url not in found:
                        found[post.url] = post
                logger.info(
                    "mastodon_search_query",
                    server=server,
                    tag=tag,
                    posts=len(statuses),
                    found=len(found),
                )
    finally:
        if own:
            await http.aclose()
    if failed == asked:
        raise MastodonSearchError(f"geen server antwoordde ({', '.join(SERVERS)})")
    return choose(
        found.values(), first, words=len(words), news_sites=news_sites, max_posts=max_posts
    )
