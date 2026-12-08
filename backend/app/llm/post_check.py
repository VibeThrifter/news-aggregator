"""Which found posts add something to a news item (Story 14.50).

A search (Google, Bluesky, Grok) brings posts about a news item; most of them repeat what the
articles have, forward an article or only give an opinion of one line. The model reads the
summary of the news and the posts and says per post, first in one sentence what it says and then
what it adds: a view no article has, a voice no outlet lets speak, a fact, a contradiction, an
official account, or nothing. The answer is checked here per post: a post that is missing, given
twice or given an unknown kind adds nothing. When in doubt: nothing.

The rules under "Altijd niets" come from the pilot (2026-12-06, 8 of 13 kept rightly): a news
bot, a later development as a "fact", a retelling by an anonymous account, and a writer or a
country the model guessed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, Field

KINDS = ("invalshoek", "stem", "feit", "weerspreking", "officieel")
SUMMARY_CHARS = 9000
POST_CHARS = 1500
ADDS_CHARS = 400
# Posts per call: more and the model starts to skip numbers
BATCH = 12

PROMPT = """Je beoordeelt berichten van sociale media bij één nieuwsfeit. Het doel is een zo pluriform mogelijk beeld
van het nieuws: wat ontbreekt er in de artikelen dat dit bericht wel geeft?

Het nieuws: {title}

Wat de artikelen samen melden, met onder "Wie vindt wat?" de meningen die er al in staan:
{summary}

De berichten:
{posts}

Geef per bericht eerst in één zin wat het bericht zegt, dan het oordeel. Soorten:
- invalshoek: een kijk op dit nieuws die in de samenvatting bij niemand staat (een ander belang, een andere
  groep, een ander land, een andere uitleg of kritiek), met een argument of reden erbij. Dezelfde mening als
  iemand in de samenvatting, in andere woorden, is geen nieuwe invalshoek;
- stem: een betrokkene, ooggetuige, deskundige of organisatie die in de samenvatting niet aan het woord komt
  en zelf iets over het nieuws zegt;
- feit: een document, beeld, cijfer of detail van het verloop dat niet in de samenvatting staat;
- weerspreking: spreekt met onderbouwing iets tegen dat in de samenvatting als feit staat;
- officieel: een officiële instantie meldt zelf iets dat niet in de samenvatting staat;
- niets: ander nieuws, staat al in de samenvatting, een mening zonder argument, schelden, spot, een
  doorgestuurd artikel, een navertelling van wat iemand elders zei.

Altijd "niets":
- een account dat koppen of nieuws doorgeeft (een nieuwsbot, een nieuwssite, een krant, een omroep, een
  verzamelaar), ook als het bericht zelf klopt;
- wat pas na dit nieuws gebeurde (een latere ontwikkeling, een uitslag, een vervolg): dat is ander nieuws;
- een navertelling van wat er gebeurde of van wat iemand elders zei, met alleen een oordeel erbij;
- een vermoeden of beschuldiging over een persoon zonder dat het bericht zegt waar het op steunt;
- een bewering van een account zonder herkenbare naam die je niet uit het bericht zelf kunt nagaan;
- een bericht dat je alleen kunt plaatsen door te raden over welk land, welke partij of welke persoon het gaat;
- een bericht waarvan je het begin hebt en de rest niet ("ingekort"), als het oordeel van de rest afhangt.

Raad niet wie de schrijver is. Je weet alleen de naam, het account en wat het account over zichzelf schrijft:
schrijf geen functie, partij of land toe die daar niet staat, ook niet als de naam je bekend voorkomt. Gaat het
bericht over een ander land dan Nederland, zeg dat dan in "voegt_toe".

Bij twijfel "niets". Een schrijver die in de samenvatting al aan het woord komt is "niets", behalve als het
bericht iets geeft dat de samenvatting van hem niet heeft.

Antwoord alleen met JSON:
{{"posts": [{{"nr": 1, "zegt": "...", "zelfde_nieuws": true, "soort": "invalshoek", "voegt_toe": "één zin: wat dit toevoegt aan het beeld, of leeg"}}]}}
Elk nummer van 1 tot {count} staat er precies één keer in."""


class PostVerdict(BaseModel):
    """The model's answer for one post."""

    nr: int = 0
    zegt: str = ""
    zelfde_nieuws: bool = False
    soort: str = "niets"
    voegt_toe: str = Field(default="")


class PostVerdicts(BaseModel):
    """The model's answer for all posts of one call."""

    posts: list[PostVerdict] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PostToCheck:
    """What the model reads of a post."""

    platform: str
    name: str
    handle: str
    text: str
    at: datetime | None = None
    bio: str | None = None
    reply: bool = False
    clipped: bool = False
    quoted_name: str | None = None
    quoted_text: str | None = None


def _flat(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rsplit(" ", 1)[0] + "…"


def post_check_prompt(title: str, summary: str, posts: Sequence[PostToCheck]) -> str:
    """Ask the model what each post adds to the news item."""

    items: list[str] = []
    for number, post in enumerate(posts, start=1):
        head = f"[{number}] {post.platform}, {post.name} (@{post.handle})"
        if post.at is not None:
            head += f", {post.at:%Y-%m-%d %H:%M}"
        if post.reply:
            head += ", een antwoord op een ander bericht"
        if post.clipped:
            head += ", ingekort"
        lines = [head + ":"]
        if post.bio:
            lines.append(f"(het account over zichzelf: {_flat(post.bio, 300)})")
        lines.append(_flat(post.text, POST_CHARS))
        if post.quoted_text:
            lines.append(
                f'(reageert op {post.quoted_name or "een ander"}: "{_flat(post.quoted_text, 300)}")'
            )
        items.append("\n".join(lines))
    return PROMPT.format(
        title=title,
        summary=summary[:SUMMARY_CHARS],
        posts="\n\n".join(items),
        count=len(posts),
    )


def apply_post_check(count: int, answer: PostVerdicts) -> list[dict[str, str] | None]:
    """Per post what it adds (``{"kind", "adds", "says"}``), or None when it adds nothing.

    None also for a post whose number is missing or given twice, another news, an unknown
    kind, or a kept post without a sentence on what it adds.
    """

    given: dict[int, list[PostVerdict]] = {}
    for entry in answer.posts:
        given.setdefault(entry.nr, []).append(entry)
    result: list[dict[str, str] | None] = []
    for number in range(1, count + 1):
        entries = given.get(number, [])
        if len(entries) != 1:
            result.append(None)
            continue
        entry = entries[0]
        kind = entry.soort.strip().lower()
        adds = " ".join(entry.voegt_toe.split())
        if not entry.zelfde_nieuws or kind not in KINDS or not adds:
            result.append(None)
            continue
        result.append({"kind": kind, "adds": adds[:ADDS_CHARS], "says": " ".join(entry.zegt.split())})
    return result


__all__ = [
    "BATCH",
    "KINDS",
    "PostToCheck",
    "PostVerdict",
    "PostVerdicts",
    "apply_post_check",
    "post_check_prompt",
]
