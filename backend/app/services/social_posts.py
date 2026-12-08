"""Op X, Bluesky en Mastodon (Story 14.50): a post about a news item as a small source of it.

A post is what one person or organisation wrote on X, Bluesky or Mastodon about the news and what
the articles do not have: another view, a voice no outlet lets speak, a fact, an official account
(owner 2026-12-06: "tweets … die de pluriformiteit verbreden"). It is stored as a row of
``event_documents`` (source "x", "bluesky" or "mastodon"), like a press release: the picture
"Wie zegt wat?", the Tijdlijn and the analysis read it, and it is never an article, so it counts
nowhere as an outlet or in a number of articles (owner: "behandel het als bron", "misschien iets
kleinere bron … als de kranten").

The app reads every post itself from its address before it stores it: text, writer and time come
from the platform, never from the search that found the post. X has no free reader with a key;
its embed endpoint (no key, undocumented) gives a post by its number, and of a long post only the
start. The rest of a long post and what the account says about itself come from FxTwitter (a
public mirror, no key), and only when its text starts the way X's own does; without it the post is
stored as clipped. Bluesky's public API gives all of it, and so does a Mastodon server (the one in
the post's address, only when it is a public one; the post is stored under its address on the
writer's own server).

No search here: which post belongs to which news item is decided before (`scripts/add_post.py`,
`POST /admin/trigger/event-post/{event_id}`; the search of the pilot is
`scripts/measure_x_sources.py`). No LLM call.
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx
import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.db.models import Event, EventDocument

logger = structlog.get_logger(__name__)

# event_documents.source of a post, and how the platform is called
POST_SOURCES = ("x", "bluesky", "mastodon")
PLATFORM_NAMES = {"x": "X", "bluesky": "Bluesky", "mastodon": "Mastodon"}
# What a post adds to the articles (the pilot's test): another view, a voice no outlet has, a fact,
# a contradiction with a source, an official account
POST_KINDS = ("invalshoek", "stem", "feit", "weerspreking", "officieel")
# Who found it: a search of the pilot, or the admin gave the address
FOUND_BY = ("grok", "google", "bluesky", "mastodon", "admin")

TITLE_CHARS = 140
TEXT_CHARS = 6000
BIO_CHARS = 300
QUOTED_CHARS = 400
ADDS_CHARS = 400
TIMEOUT_SECONDS = 20.0
# A generic client name: nothing of the project or its owner goes to these services
USER_AGENT = "Mozilla/5.0 (compatible; newsreader/1.0)"

X_POST_URL = "https://cdn.syndication.twimg.com/tweet-result"
FX_POST_URL = "https://api.fxtwitter.com/{handle}/status/{post_id}"
BLUESKY_API = "https://api.bsky.app/xrpc"

_X_ADDRESS = re.compile(
    r"^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status(?:es)?/(\d{5,25})",
    re.IGNORECASE,
)
_BLUESKY_ADDRESS = re.compile(
    r"^https?://bsky\.app/profile/([A-Za-z0-9.:\-]{3,253})/post/([A-Za-z0-9]{6,32})",
    re.IGNORECASE,
)
# A post on a Mastodon server: https://<server>/@<user>/<number>, or a post of another server as
# this server shows it: https://<server>/@<user>@<home>/<number>
_MASTODON_ADDRESS = re.compile(
    r"^https?://([a-z0-9-]+(?:\.[a-z0-9-]+)+)/@([A-Za-z0-9_]{1,30})(?:@([a-z0-9.-]+))?/(\d{6,25})/?$",
    re.IGNORECASE,
)
_ANCHOR = re.compile(r"<a\s[^>]*>", re.IGNORECASE)
_HREF = re.compile(r"""href=["']([^"']+)["']""", re.IGNORECASE)
_CLASS = re.compile(r"""class=["']([^"']*)["']""", re.IGNORECASE)
_SHORT_LINK = re.compile(r"https://t\.co/\w+")
_PAGE = re.compile(r"https?://[^\s<>]+")
# The full text is the same post when it starts with this much of what X itself gave
_SAME_START_CHARS = 120


class PostError(Exception):
    """The address is no post, or the post could not be read (gone, protected, platform down)."""


@dataclass(frozen=True, slots=True)
class PostRef:
    """A post by its address. On Mastodon the handle is user@home server and ``host`` the server
    whose number ``post_id`` is (a server gives its own number to a post of another server)."""

    platform: str
    handle: str
    post_id: str
    host: str = ""

    @property
    def url(self) -> str:
        if self.platform == "x":
            return f"https://x.com/{self.handle}/status/{self.post_id}"
        if self.platform == "mastodon":
            user, _, home = self.handle.partition("@")
            shown = user if home in ("", self.host) else self.handle
            return f"https://{self.host}/@{shown}/{self.post_id}"
        return f"https://bsky.app/profile/{self.handle}/post/{self.post_id}"


@dataclass(slots=True)
class Post:
    """A post as its platform gives it."""

    ref: PostRef
    name: str
    text: str
    published_at: datetime | None
    # What the account says about itself (its profile text)
    bio: str | None = None
    followers: int | None = None
    # The pages the post links to
    links: list[str] = field(default_factory=list)
    # Only the start could be read (a long post on X without the mirror)
    clipped: bool = False
    # An answer to someone else's post
    reply: bool = False
    # The post it quotes and reacts to: {"name", "handle", "text"}
    quoted: dict[str, str] | None = None


def parse_post_url(url: str) -> PostRef | None:
    """The post an address of X (or twitter.com) or Bluesky points to, else None."""

    address = (url or "").strip()
    match = _X_ADDRESS.match(address)
    if match:
        return PostRef("x", match.group(1), match.group(2))
    match = _BLUESKY_ADDRESS.match(address)
    if match:
        return PostRef("bluesky", match.group(1).lower(), match.group(2))
    match = _MASTODON_ADDRESS.match(address)
    if match:
        host = match.group(1).lower()
        home = (match.group(3) or host).lower()
        return PostRef("mastodon", f"{match.group(2)}@{home}", match.group(4), host)
    return None


def _squash(text: str) -> str:
    """One space between words; paragraphs stay."""

    paragraphs = [" ".join(part.split()) for part in re.split(r"[\n  ]+", text or "")]
    return "\n".join(part for part in paragraphs if part)


def _clip(text: str, limit: int) -> str:
    """At most ``limit`` characters, cut at a word, with "…" when something is left out."""

    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    cut = flat[: limit - 1]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:-") + "…"


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _count(value: Any) -> int | None:
    return int(value) if isinstance(value, (int, float)) and value >= 0 else None


def _quoted(name: Any, handle: Any, text: Any) -> dict[str, str] | None:
    """The post another post quotes: who wrote it and its start."""

    if not isinstance(text, str) or not text.strip():
        return None
    who = " ".join(str(name or handle or "").split())
    if not who:
        return None
    return {
        "name": who,
        "handle": str(handle or ""),
        "text": _clip(_SHORT_LINK.sub("", text), QUOTED_CHARS),
    }


# ---------------------------------------------------------------------- X
def x_post_from_payload(ref: PostRef, payload: Mapping[str, Any]) -> Post:
    """A post from the answer of X's embed endpoint.

    Short links (t.co) become the pages they point to; the link to the post's own picture or
    video goes out. A long post ("note tweet") has only its start here: ``clipped``.
    """

    if payload.get("__typename") not in (None, "Tweet") or not isinstance(payload.get("text"), str):
        raise PostError(f"X geeft dit bericht niet: {payload.get('__typename') or 'geen tekst'}")
    user = payload.get("user") if isinstance(payload.get("user"), Mapping) else {}
    handle = str(user.get("screen_name") or ref.handle)
    text = payload["text"]
    entities = payload.get("entities") if isinstance(payload.get("entities"), Mapping) else {}
    links: list[str] = []
    for entry in entities.get("urls") or []:
        if not isinstance(entry, Mapping):
            continue
        short, page = entry.get("url"), entry.get("expanded_url")
        if isinstance(short, str) and isinstance(page, str) and page.startswith("http"):
            text = text.replace(short, page)
            if page not in links:
                links.append(page)
    for entry in entities.get("media") or []:
        if isinstance(entry, Mapping) and isinstance(entry.get("url"), str):
            text = text.replace(entry["url"], "")
    # What is left is the short link to a picture, a video or a quoted post
    text = _SHORT_LINK.sub("", text).rstrip(" \n\U0001f517")
    quoted = payload.get("quoted_tweet") if isinstance(payload.get("quoted_tweet"), Mapping) else {}
    quoted_user = quoted.get("user") if isinstance(quoted.get("user"), Mapping) else {}
    return Post(
        ref=PostRef("x", handle, ref.post_id),
        name=" ".join(str(user.get("name") or handle).split()),
        text=_squash(text),
        published_at=_parse_time(payload.get("created_at")),
        links=links,
        clipped=bool(payload.get("note_tweet")),
        reply=bool(payload.get("in_reply_to_status_id_str")),
        quoted=_quoted(quoted_user.get("name"), quoted_user.get("screen_name"), quoted.get("text")),
    )


def apply_mirror(post: Post, payload: Mapping[str, Any]) -> Post:
    """Add what the mirror knows: the account's own description, its followers and, for a long
    post, the whole text. The text counts only when it starts the way X's own text does."""

    tweet = payload.get("tweet") if isinstance(payload.get("tweet"), Mapping) else None
    if not tweet:
        return post
    author = tweet.get("author") if isinstance(tweet.get("author"), Mapping) else {}
    bio = author.get("description")
    if isinstance(bio, str) and bio.strip():
        post.bio = _clip(bio, BIO_CHARS)
    post.followers = _count(author.get("followers"))
    whole = tweet.get("text")
    if post.clipped and isinstance(whole, str):
        full = _squash(_SHORT_LINK.sub("", whole))
        start = " ".join(post.text.split())[:_SAME_START_CHARS]
        if len(full) > len(post.text) and " ".join(full.split()).startswith(start):
            post.text = full
            post.clipped = False
            # The pages the whole text names
            for page in _PAGE.findall(full):
                page = page.rstrip(".,;:!?)\"'")
                if page not in post.links:
                    post.links.append(page)
    return post


async def read_x_post(ref: PostRef, client: httpx.AsyncClient) -> Post:
    response = await client.get(X_POST_URL, params={"id": ref.post_id, "token": "a"})
    if response.status_code == 404:
        raise PostError("Dit bericht bestaat niet (meer) op X")
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise PostError("X gaf geen leesbaar antwoord") from exc
    if not isinstance(payload, Mapping) or not payload:
        raise PostError("Dit bericht is niet te lezen (weg of afgeschermd)")
    post = x_post_from_payload(ref, payload)
    try:
        mirror = await client.get(
            FX_POST_URL.format(handle=post.ref.handle, post_id=post.ref.post_id)
        )
        if mirror.status_code == 200:
            apply_mirror(post, mirror.json())
    except (httpx.HTTPError, ValueError) as exc:
        logger.info("post_mirror_failed", url=post.ref.url, error=str(exc)[:200])
    return post


# ---------------------------------------------------------------------- Bluesky
def bluesky_post_from_payload(
    ref: PostRef, thread: Mapping[str, Any], profile: Mapping[str, Any] | None = None
) -> Post:
    """A post from Bluesky's ``getPostThread`` (and the writer's ``getProfile``)."""

    node = thread.get("thread") if isinstance(thread.get("thread"), Mapping) else {}
    post = node.get("post") if isinstance(node.get("post"), Mapping) else None
    record = post.get("record") if post and isinstance(post.get("record"), Mapping) else None
    if not post or not record or not isinstance(record.get("text"), str):
        raise PostError("Dit bericht is niet te lezen op Bluesky (weg of afgeschermd)")
    author = post.get("author") if isinstance(post.get("author"), Mapping) else {}
    handle = str(author.get("handle") or ref.handle)
    links: list[str] = []
    for facet in record.get("facets") or []:
        for feature in (facet.get("features") or []) if isinstance(facet, Mapping) else []:
            uri = feature.get("uri") if isinstance(feature, Mapping) else None
            if isinstance(uri, str) and uri.startswith("http") and uri not in links:
                links.append(uri)
    bio = (profile or {}).get("description")
    # A quote post: the post it reacts to (with media: one level deeper)
    embed = post.get("embed") if isinstance(post.get("embed"), Mapping) else {}
    quoted = embed.get("record") if isinstance(embed.get("record"), Mapping) else {}
    if isinstance(quoted.get("record"), Mapping):
        quoted = quoted["record"]
    quoted_author = quoted.get("author") if isinstance(quoted.get("author"), Mapping) else {}
    quoted_value = quoted.get("value") if isinstance(quoted.get("value"), Mapping) else {}
    return Post(
        ref=PostRef("bluesky", handle, ref.post_id),
        name=" ".join(str(author.get("displayName") or handle).split()),
        text=_squash(record["text"]),
        published_at=_parse_time(record.get("createdAt")),
        bio=_clip(bio, BIO_CHARS) if isinstance(bio, str) and bio.strip() else None,
        followers=_count((profile or {}).get("followersCount")),
        links=links,
        reply=bool(record.get("reply")),
        quoted=_quoted(
            quoted_author.get("displayName"), quoted_author.get("handle"), quoted_value.get("text")
        ),
    )


async def read_bluesky_post(ref: PostRef, client: httpx.AsyncClient) -> Post:
    response = await client.get(
        f"{BLUESKY_API}/app.bsky.feed.getPostThread",
        params={
            "uri": f"at://{ref.handle}/app.bsky.feed.post/{ref.post_id}",
            "depth": 0,
            "parentHeight": 0,
        },
    )
    if response.status_code in (400, 404):
        raise PostError("Dit bericht bestaat niet (meer) op Bluesky")
    response.raise_for_status()
    profile: Mapping[str, Any] | None = None
    try:
        answer = await client.get(
            f"{BLUESKY_API}/app.bsky.actor.getProfile", params={"actor": ref.handle}
        )
        if answer.status_code == 200:
            profile = answer.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.info("post_profile_failed", url=ref.url, error=str(exc)[:200])
    return bluesky_post_from_payload(ref, response.json(), profile)


# ---------------------------------------------------------------------- Mastodon
def html_text(fragment: Any) -> str:
    """The text of a Mastodon post or profile (HTML): paragraphs and line breaks stay, the rest of
    the markup goes; a link reads as its address, a hashtag as "#word"."""

    if not isinstance(fragment, str):
        return ""
    text = re.sub(r"(?i)<br\s*/?>", "\n", fragment)
    text = re.sub(r"(?i)</p>\s*<p[^>]*>", "\n", text)
    return _squash(html.unescape(re.sub(r"<[^>]+>", "", text)))


def mastodon_links(content: Any, card: Any = None) -> list[str]:
    """The pages a Mastodon post links to: its links (not mentions or hashtags) and its card."""

    found: list[str] = []
    for anchor in _ANCHOR.findall(content if isinstance(content, str) else ""):
        kind = _CLASS.search(anchor)
        href = _HREF.search(anchor)
        if kind and re.search(r"\b(?:mention|hashtag)\b", kind.group(1)):
            continue
        page = html.unescape(href.group(1)) if href else ""
        if page.startswith("http") and page not in found:
            found.append(page)
    page = card.get("url") if isinstance(card, Mapping) else None
    if isinstance(page, str) and page.startswith("http") and page not in found:
        found.append(page)
    return found


def mastodon_handle(account: Mapping[str, Any], host: str) -> str:
    """user@home server: the account's ``acct`` holds the home server only for another server."""

    acct = str(account.get("acct") or account.get("username") or "")
    return acct if "@" in acct else f"{acct}@{host}"


def mastodon_post_from_payload(ref: PostRef, status: Mapping[str, Any]) -> Post:
    """A post from a Mastodon server's ``/api/v1/statuses/{id}``. Its address becomes the one on
    the writer's own server when the server gives it."""

    if not isinstance(status.get("content"), str):
        raise PostError("Dit bericht is niet te lezen op Mastodon (weg of afgeschermd)")
    account = status.get("account") if isinstance(status.get("account"), Mapping) else {}
    origin = parse_post_url(str(status.get("url") or ""))
    own = origin if origin is not None and origin.platform == "mastodon" else None
    handle = mastodon_handle(account, ref.host)
    bio = html_text(account.get("note"))
    quote = status.get("quote") if isinstance(status.get("quote"), Mapping) else {}
    quoted = quote.get("quoted_status") if isinstance(quote.get("quoted_status"), Mapping) else {}
    quoted_account = quoted.get("account") if isinstance(quoted.get("account"), Mapping) else {}
    return Post(
        ref=PostRef("mastodon", handle, own.post_id, own.host) if own else ref,
        name=" ".join(
            str(account.get("display_name") or account.get("username") or handle).split()
        ),
        text=html_text(status["content"]),
        published_at=_parse_time(status.get("created_at")),
        bio=_clip(bio, BIO_CHARS) if bio else None,
        followers=_count(account.get("followers_count")),
        links=mastodon_links(status["content"], status.get("card")),
        reply=bool(status.get("in_reply_to_id")),
        quoted=_quoted(
            quoted_account.get("display_name"),
            quoted_account.get("acct"),
            html_text(quoted.get("content")),
        ),
    )


async def read_mastodon_post(ref: PostRef, client: httpx.AsyncClient) -> Post:
    """Read a post from the server in its address. The server comes from the address, so only a
    public one is asked and a redirect is not followed."""

    from backend.app.services.source_suggestions import is_public_host

    if not await is_public_host(ref.host):
        raise PostError(f"{ref.host} is geen openbare server")
    response = await client.get(
        f"https://{ref.host}/api/v1/statuses/{ref.post_id}", follow_redirects=False
    )
    if response.status_code in (401, 403, 404, 410):
        raise PostError("Dit bericht is niet (meer) te lezen op Mastodon")
    response.raise_for_status()
    try:
        status = response.json()
    except ValueError as exc:
        raise PostError("De Mastodon-server gaf geen leesbaar antwoord") from exc
    if not isinstance(status, Mapping):
        raise PostError("De Mastodon-server gaf geen bericht")
    return mastodon_post_from_payload(ref, status)


async def read_post(url: str, client: httpx.AsyncClient | None = None) -> Post:
    """Read the post at ``url`` from its platform."""

    ref = parse_post_url(url)
    if ref is None:
        raise PostError("Geen adres van een bericht op X, Bluesky of Mastodon")
    own = client is None
    http = client or httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    )
    readers = {"x": read_x_post, "bluesky": read_bluesky_post, "mastodon": read_mastodon_post}
    try:
        reader = readers[ref.platform]
        post = await reader(ref, http)
    except httpx.HTTPError as exc:
        raise PostError(f"Het bericht is niet op te halen: {str(exc)[:200]}") from exc
    finally:
        if own:
            await http.aclose()
    if not post.text.strip():
        raise PostError("Het bericht heeft geen tekst (alleen een beeld of een link)")
    return post


# ---------------------------------------------------------------------- storing
def post_details(
    post: Post, *, kind: str | None = None, adds: str | None = None, found_by: str = "admin"
) -> dict[str, Any]:
    """``event_documents.details`` of a post: everything the website and the analysis show."""

    if kind is not None and kind not in POST_KINDS:
        raise PostError(f"Onbekende soort: {kind} (kies uit {', '.join(POST_KINDS)})")
    if found_by not in FOUND_BY:
        raise PostError(f"Onbekende vinder: {found_by}")
    body: dict[str, Any] = {
        "platform": post.ref.platform,
        "handle": post.ref.handle,
        "name": post.name,
        "text": post.text[:TEXT_CHARS],
        "found_by": found_by,
    }
    if post.bio:
        body["bio"] = post.bio
    if post.followers is not None:
        body["followers"] = post.followers
    if post.links:
        body["links"] = post.links[:5]
    if post.clipped or len(post.text) > TEXT_CHARS:
        body["clipped"] = True
    if post.reply:
        body["reply"] = True
    if post.quoted:
        body["quoted"] = post.quoted
    if kind:
        body["kind"] = kind
    if adds and adds.strip():
        body["adds"] = _clip(adds, ADDS_CHARS)
    return {"post": body}


def post_row(
    event_id: int,
    post: Post,
    *,
    kind: str | None = None,
    adds: str | None = None,
    found_by: str = "admin",
) -> dict[str, Any]:
    """The ``event_documents`` row of a post."""

    return {
        "event_id": event_id,
        "term": "",
        "source": post.ref.platform,
        "doc_type": f"Bericht op {PLATFORM_NAMES[post.ref.platform]}",
        "title": _clip(post.text, TITLE_CHARS),
        "url": post.ref.url,
        "published_at": post.published_at,
        "location": post.name[:255],
        "details": post_details(post, kind=kind, adds=adds, found_by=found_by),
    }


class SocialPostService:
    """Adds posts to news items and takes them away."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession] | None = None) -> None:
        self._session_factory = session_factory

    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        if self._session_factory is None:
            from backend.app.db.session import get_sessionmaker

            self._session_factory = get_sessionmaker()
        return self._session_factory

    async def add(
        self,
        event_id: int,
        url: str,
        *,
        kind: str | None = None,
        adds: str | None = None,
        found_by: str = "admin",
        client: httpx.AsyncClient | None = None,
    ) -> dict[str, Any]:
        """Read the post and store it with the news item (again: its row is replaced)."""

        post = await read_post(url, client)
        row = post_row(event_id, post, kind=kind, adds=adds, found_by=found_by)
        async with self._sessions()() as session:
            if await session.get(Event, event_id) is None:
                raise PostError(f"Nieuwsitem {event_id} bestaat niet")
            # The same post under its old address (twitter.com, another spelling of the handle)
            existing = (
                (
                    await session.execute(
                        select(EventDocument).where(
                            EventDocument.event_id == event_id,
                            EventDocument.source == post.ref.platform,
                        )
                    )
                )
                .scalars()
                .all()
            )
            same = next(
                (
                    document
                    for document in existing
                    if (ref := parse_post_url(document.url)) and ref.post_id == post.ref.post_id
                ),
                None,
            )
            if same is None:
                session.add(EventDocument(**row))
            else:
                for column, value in row.items():
                    setattr(same, column, value)
            await session.commit()
        logger.info(
            "post_added",
            event_id=event_id,
            url=row["url"],
            platform=post.ref.platform,
            kind=kind,
            clipped=post.clipped,
        )
        return {**row, "published_at": post.published_at.isoformat() if post.published_at else None}

    async def remove(self, event_id: int, url: str) -> int:
        """Take a post away from a news item; returns the number of rows removed."""

        ref = parse_post_url(url)
        if ref is None:
            raise PostError("Geen adres van een bericht op X, Bluesky of Mastodon")
        async with self._sessions()() as session:
            rows = (
                (
                    await session.execute(
                        select(EventDocument).where(
                            EventDocument.event_id == event_id,
                            EventDocument.source == ref.platform,
                        )
                    )
                )
                .scalars()
                .all()
            )
            ids = [
                row.id
                for row in rows
                if (other := parse_post_url(row.url)) and other.post_id == ref.post_id
            ]
            if ids:
                await session.execute(delete(EventDocument).where(EventDocument.id.in_(ids)))
                await session.commit()
        logger.info("post_removed", event_id=event_id, url=ref.url, rows=len(ids))
        return len(ids)

    async def list(self, event_id: int) -> list[dict[str, Any]]:
        """The posts of a news item, oldest first."""

        async with self._sessions()() as session:
            rows = (
                (
                    await session.execute(
                        select(EventDocument)
                        .where(
                            EventDocument.event_id == event_id,
                            EventDocument.source.in_(POST_SOURCES),
                        )
                        .order_by(EventDocument.published_at)
                    )
                )
                .scalars()
                .all()
            )
        return [
            {
                "url": row.url,
                "source": row.source,
                "writer": row.location,
                "published_at": row.published_at.isoformat() if row.published_at else None,
                "title": row.title,
                "details": row.details,
            }
            for row in rows
        ]


_service: SocialPostService | None = None


def get_social_post_service() -> SocialPostService:
    global _service
    if _service is None:
        _service = SocialPostService()
    return _service
