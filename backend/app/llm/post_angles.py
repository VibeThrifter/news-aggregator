"""Which angle a post on X or Bluesky shares (Story 14.50).

The picture "Wie zegt wat?" groups the Dutch outlets by angle (invalshoek). A post is a smaller
source next to them; it stands in the angle whose view it shares, or, when it brings a view none of
the outlets has, in a group of its own named after that view (owner 2026-12-07: "'op x' is geen
viewpoint"). Which view a post shares is a judgment about meaning, so the model of the factual
step makes it, in one small call after the analysis, like the simple division of the angles
(`angle_groups.py`). What comes back is checked here per post: a known angle, or a short name of
its own that is no platform. A post whose answer fails the check gets no angle and stands under
"Nog niet ingedeeld".
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from backend.app.llm.schemas import InsightCluster

# A name of its own for a view: as short as the angle labels
LABEL_MAX_WORDS = 10
LABEL_MAX_CHARS = 90
POST_TEXT_CHARS = 700
# The platform is no view: a name with it is refused
_PLATFORM = re.compile(
    r"\b(?:X|Bluesky|Mastodon|Twitter|tweets?|tweet|toots?)\b|\bop x\b", re.IGNORECASE
)
_LONE_X = re.compile(r"(?<![\w-])X(?![\w-])")


class PostAngleAnswer(BaseModel):
    """The model's answer for one post: the number of the angle it shares, or 0 and a name."""

    post: int = 0
    angle: int = 0
    label: str = Field(default="")


class PostAngles(BaseModel):
    """The model's answer for all posts."""

    posts: list[PostAngleAnswer] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PostForAngle:
    """What the model reads of a post."""

    name: str
    platform: str
    text: str
    quoted_name: str | None = None
    quoted_text: str | None = None


def _outlet(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _short(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rsplit(" ", 1)[0] + "…"


def post_angles_prompt(clusters: Sequence[InsightCluster], posts: Sequence[PostForAngle]) -> str:
    """Ask the model which angle each post shares, or what its own view is."""

    lines: list[str] = []
    for number, cluster in enumerate(clusters, start=1):
        lines.append(f"{number}. {cluster.label} | {cluster.summary}")
        for source in cluster.sources:
            lines.append(f"   - {_outlet(str(source.url))}: {source.stance or source.title}")
    angles = "\n".join(lines)
    items: list[str] = []
    for number, post in enumerate(posts, start=1):
        item = f"{number}. {post.name} (op {post.platform}): {_short(post.text, POST_TEXT_CHARS)}"
        if post.quoted_text:
            item += (
                f'\n   (reageert op {post.quoted_name or "een ander"}: '
                f'"{_short(post.quoted_text, 240)}")'
            )
        items.append(item)
    written = "\n".join(items)
    return (
        "An analysis divided the Dutch coverage of one news item into angles (invalshoeken). "
        "Below them are posts on X, Bluesky or Mastodon about the same news, by people or "
        "organisations "
        "that speak in no article.\n\n"
        "For each post, say which angle it shares.\n"
        "- A post shares an angle when it stresses the same thing as that angle's sources or "
        "gives the same side the weight.\n"
        "- A post that only repeats facts of an angle, without its emphasis, does not share it.\n"
        "- When a post brings a view that none of the angles has, answer 0 and name that view "
        f"in Dutch, in the style of the angle labels, in at most {LABEL_MAX_WORDS - 2} words: "
        "what the post stresses. Never the name of the writer, never the platform (not "
        '"Op X", not "Bluesky", not "tweet").\n'
        "- What a post reacts to is someone else's post: judge what the writer says.\n\n"
        f"The angles, each with its sources and what they stress:\n{angles}\n\n"
        f"The posts:\n{written}\n\n"
        "Answer with JSON only:\n"
        '{"posts": [{"post": 1, "angle": 2, "label": ""}, '
        '{"post": 2, "angle": 0, "label": "Dutch name of its own view"}]}\n'
        f'Every post number from 1 to {len(posts)} stands exactly once. "label" is empty '
        'when "angle" is not 0.'
    )


def _own_label(label: str) -> str | None:
    name = " ".join(label.split()).strip(" .:;\"'")
    if not name or len(name) > LABEL_MAX_CHARS or len(name.split()) > LABEL_MAX_WORDS:
        return None
    if _PLATFORM.search(name) or _LONE_X.search(name):
        return None
    return name[0].upper() + name[1:]


def apply_post_angles(
    clusters: Sequence[InsightCluster], count: int, answer: PostAngles
) -> list[dict[str, object] | None]:
    """Per post its angle as stored with the post, or None when its answer fails the check.

    An angle the analysis has: ``{"label": <its label>, "own": False}``; a view of its own:
    ``{"label": <the name>, "own": True}``. A post that is missing, given twice, given an angle
    that does not exist, or a name that is too long or names the platform, gets None.
    """

    given: dict[int, list[PostAngleAnswer]] = {}
    for entry in answer.posts:
        given.setdefault(entry.post, []).append(entry)
    result: list[dict[str, object] | None] = []
    for number in range(1, count + 1):
        entries = given.get(number, [])
        if len(entries) != 1:
            result.append(None)
            continue
        entry = entries[0]
        if 1 <= entry.angle <= len(clusters):
            result.append({"label": clusters[entry.angle - 1].label, "own": False})
        elif entry.angle == 0 and (name := _own_label(entry.label)):
            result.append({"label": name, "own": True})
        else:
            result.append(None)
    return result


__all__ = [
    "PostAngleAnswer",
    "PostAngles",
    "PostForAngle",
    "apply_post_angles",
    "post_angles_prompt",
]
