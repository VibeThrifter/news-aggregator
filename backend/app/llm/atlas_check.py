"""Atlas van het nieuws (Story 14.55): the LLM checks a topic and names it (step ``atlas_check``).

Without AI the topics did not pass the blind gate (2026-12-09: 43 % and, with the strict graph,
62 % of the items belonged to their topic; groups grow into mixtures through chains of look-alike
items, and year reviews join anything). Which titles are about one matter is a judgment about
meaning, so a small model makes it: once per topic when it is made, and once per topic for the
new items that want to join it. Off by default (switch ``atlas_ai`` in Beheer, cost tokens).

What comes back is checked here: numbers must be titles of the list, a name must be short. An
answer that fails the check is not used (the topic stays as it is, the new items stay loose).
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, Field

MAX_TITLES = 60
MIN_KEPT = 5
NAME_MAX_WORDS = 7

_RULE = (
    "Een onderwerp is één zaak die een lezer weken of maanden volgt: één oorlog met alles "
    "eromheen (aanvallen, onderhandelingen, sancties, steun), één crisis, één affaire, één "
    "rechtszaak, één ramp met de nasleep, één kabinetscrisis, één wet die door de Kamer gaat, één "
    "toernooi. Titels horen er alleen bij als ze over die zaak gaan. Hetzelfde land, dezelfde "
    "persoon, dezelfde partij of dezelfde soort nieuws is niet genoeg: een andere zaak met "
    "dezelfde persoon of hetzelfde land hoort er niet bij. Een jaaroverzicht, lezersreacties, "
    "een beurs- of nieuwsoverzicht en een column over iets anders horen er niet bij."
)


class TopicCheck(BaseModel):
    """The model's verdict on one topic."""

    reden: str = Field(default="")
    onderwerp: str = Field(default="")
    hoort_niet: list[int] = Field(default_factory=list)
    geen_onderwerp: bool = False


class JoinCheck(BaseModel):
    """The model's verdict on new titles that want to join a topic."""

    hoort_erbij: list[int] = Field(default_factory=list)


def _numbered(titles: Sequence[str]) -> str:
    return "\n".join(f"{n}. {t}" for n, t in enumerate(titles, start=1))


def topic_prompt(titles: Sequence[str]) -> str:
    """Ask which titles are not about the matter most of them are about, and a name for it."""

    titles = list(titles)[:MAX_TITLES]
    return (
        "Hieronder staan koppen van Nederlandse nieuwsberichten die een computer bij elkaar heeft "
        "gezet als één onderwerp.\n\n"
        f"{_RULE}\n\n"
        "1. Zeg in één zin over welke zaak de meeste koppen gaan (`reden`).\n"
        "2. Geef die zaak een naam van twee tot vijf woorden zoals een krant een dossier noemt, "
        'bijvoorbeeld "Oorlog in Oekraïne", "Brand in Crans-Montana", "Kabinetscrisis '
        'Jetten" (`onderwerp`).\n'
        "3. Geef de nummers van de koppen die niet over die zaak gaan (`hoort_niet`).\n"
        "4. Gaan minder dan vijf koppen over één zaak, zet dan `geen_onderwerp` op true. Gaan er "
        "vijf of meer over één zaak, dan is dat het onderwerp, ook als de rest over iets anders "
        "gaat: geef die rest bij `hoort_niet`.\n\n"
        'Antwoord alleen met JSON: {"reden": "...", "onderwerp": "...", '
        '"hoort_niet": [nummers], "geen_onderwerp": false}\n\n'
        f"Koppen:\n{_numbered(titles)}"
    )


def join_prompt(topic: str, topic_titles: Sequence[str], new_titles: Sequence[str]) -> str:
    """Ask which new titles are about the topic's matter."""

    return (
        f"Onderwerp: {topic}\nKoppen die er al bij horen:\n"
        + "\n".join(f"- {t}" for t in list(topic_titles)[:12])
        + f"\n\n{_RULE}\n\n"
        "Welke van deze nieuwe koppen gaan over dezelfde zaak? Antwoord alleen met JSON: "
        '{"hoort_erbij": [nummers]}\n\n'
        f"Nieuwe koppen:\n{_numbered(new_titles)}"
    )


def checked_topic(answer: TopicCheck, count: int) -> TopicCheck | None:
    """The answer when it holds up: numbers within the list, a short name, half left."""

    count = min(count, MAX_TITLES)
    if answer.geen_onderwerp:
        return answer
    name = " ".join(answer.onderwerp.split())
    if not name or len(name.split()) > NAME_MAX_WORDS:
        return None
    out = sorted({n for n in answer.hoort_niet if isinstance(n, int)})
    if any(n < 1 or n > count for n in out):
        return None
    if count - len(out) < MIN_KEPT:
        return TopicCheck(reden=answer.reden, onderwerp=name, hoort_niet=out, geen_onderwerp=True)
    return TopicCheck(reden=answer.reden, onderwerp=name, hoort_niet=out)


def checked_join(answer: JoinCheck, count: int) -> list[int] | None:
    numbers = sorted({n for n in answer.hoort_erbij if isinstance(n, int)})
    if any(n < 1 or n > count for n in numbers):
        return None
    return numbers
