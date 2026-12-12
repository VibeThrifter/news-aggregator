"""Eigenaar in de analyse: news about an outlet's own owner (2026-12-11).

Owner 2026-12-11, after hearing that DPG Media owns the AD, de Volkskrant, Trouw, Het Parool, NU.nl
and RTL Nieuws and Mediahuis De Telegraaf, NRC, GeenStijl and Metro: "ook interessant om dat in
het propagandamodel te hebben maar ook dit soort dingen in de analyse … als het van toepassing
is". The propaganda model holds the ownership already (``eigendom``, shown under "Wie zit
erachter?"); this module gives it to the analysis only when it applies: when the news is about the
media group itself or one of its titles (a takeover, lay-offs, a court case, a column that causes
a row). Then every article of a title of that group says ``Eigenaar: <group>`` and the prompt
asks how the group's own titles bring news about their owner, compared with outlets of another
owner (``OWNER_NOTE`` in prompt_builder.py).

When it applies, without AI:
- a headline of the news item names the group, a company it owns (TMG, NRC Media, RTL Nederland)
  or one of its titles, as a proper noun (case and whole words: "Trouw", never "trouw");
- or an article's entities name the group or one of its companies. A title in the text does not
  count: "meldt RTL Nieuws" stands in many articles about other news.
Ordinary news gets no owners: six DPG titles with the same text are agency copy, which Copy
Detection marks already, and the owner would invite a suggestion that is not in the articles.

Only with the switch ``owners_in_analysis`` in Beheer (off by default; measure first:
``scripts/measure_outlet_owners.py``). No LLM call, one query per analysis.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from collections.abc import Iterable, Mapping, Sequence
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.logging import get_logger
from backend.app.services.copy_detection import PUBLISHERS_SQL

logger = get_logger(__name__)

SWITCH_KEY = "owners_in_analysis"

# What a media group owns, now: its companies and titles along current eigendom relations
HOLDINGS_SQL = """
with recursive down as (
    select e.id as owner, e.id as entity_id, 0 as depth, array[e.id] as path
    from pm_entities e where e.name = any(:owners)
    union all
    select d.owner, r.target_id, d.depth + 1, d.path || r.target_id
    from down d
    join pm_relations r on r.source_id = d.entity_id and r.relation_type = 'eigendom'
    where d.depth < 4 and not r.target_id = any(d.path)
      and (coalesce(r.active_until, '') = '' or r.active_until > to_char(now(), 'YYYY-MM-DD'))
)
select distinct o.name as owner, e.name, e.type
from down d
join pm_entities o on o.id = d.owner
join pm_entities e on e.id = d.entity_id
"""

# Entity types of a company: matched in the headlines and in the entities of the texts
COMPANY_TYPES = frozenset({"bedrijf"})
# A short form people write for a group or company ("DPG" for DPG Media)
SHORT_FORMS = {"DPG Media": ("DPG",)}
# Leading articles a title's name may carry in the model and not in a headline
_ARTICLES = re.compile(r"^(?:de|het|De|Het)\s+")
# A name without its article that is an ordinary word at the start of a headline ("Morgen ...")
NOT_A_NAME = frozenset({"Morgen", "Stem"})
# An outlet of the app under another name in the model (its alias is a longer slug)
OUTLET_NAMES = {"Tubantia": "de Twentsche Courant Tubantia"}


async def owners_on() -> bool:
    """The switch in Beheer: the analysis gets the owner of each title when the news is about it."""

    from backend.app.services.llm_config_service import get_llm_config_service

    try:
        return await get_llm_config_service().get_bool(SWITCH_KEY, False)
    except Exception as exc:  # no database (tests, scripts)
        logger.debug("owners_switch_unavailable", error=str(exc))
        return False


class Piece(Protocol):
    """What this module reads of an article of the prompt (prompt_builder's ArticleCapsule)."""

    title: str
    source_name: str
    entities: list[str]
    is_international: bool


@dataclass
class Holdings:
    """A media group with the names its companies and titles go by."""

    owner: str
    companies: set[str] = field(default_factory=set)
    titles: set[str] = field(default_factory=set)


def name_forms(name: str) -> set[str]:
    """How a name of the model stands in a headline: "AD (Algemeen Dagblad)" is "AD" and
    "Algemeen Dagblad", "de Volkskrant" also "Volkskrant", "TMG (Telegraaf Media Groep)" "TMG"."""

    forms: set[str] = set()
    match = re.fullmatch(r"\s*(.+?)\s*\((.+?)\)\s*", name)
    parts = [match.group(1), match.group(2)] if match else [name]
    for part in parts:
        part = part.strip().rstrip(".")
        if len(part) < 2:
            continue
        forms.add(part)
        bare = _ARTICLES.sub("", part)
        if len(bare) >= 2 and bare not in NOT_A_NAME:
            forms.add(bare)
    for short in SHORT_FORMS.get(name, ()):
        forms.add(short)
    return forms


def _pattern(forms: Iterable[str]) -> re.Pattern[str] | None:
    words = sorted({form for form in forms if form}, key=len, reverse=True)
    if not words:
        return None
    # Whole words, case as written: a proper noun ("Trouw", "Metro"), not the word
    return re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(w) for w in words) + r")(?![\w-])")


# A title as the source of a report, not as a party: "Volkskrant: kabinet stabiel", "meldt RTL
# Nieuws", "volgens het AD"
_SOURCE_BEFORE = re.compile(
    r"(?:\b(?:meldt|melden|volgens|aldus|zegt|schrijft|schrijven|bericht|bronnen\s+van)"
    r"(?:\s+(?:de|het))?\s*)$",
    re.IGNORECASE,
)
# A title inside the name of a programme or podcast of the title ("Café Parool"): the news is
# what the programme says, not the title
_NAME_BEFORE = re.compile(r"(?:^|\s)(?:Café|Podcast|Studio)\s+$")


def _as_party(headline: str, match: re.Match[str], companies: set[str]) -> bool:
    """A name in a headline that makes the media group a party of the news. A company always
    (nobody cites "DPG Media" as a source); a title not when the headline only cites it or when it
    is part of a longer name."""

    if match.group(0) in companies:
        return True
    after = headline[match.end() :].lstrip()
    before = headline[: match.start()]
    if after.startswith(":") or _SOURCE_BEFORE.search(before) or _NAME_BEFORE.search(before):
        return False
    return True


def groups_in_news(
    pieces: Sequence[Piece], holdings: Mapping[str, Holdings]
) -> dict[str, list[str]]:
    """The groups this news is about, each with the names that show it (for the log and tests)."""

    found: dict[str, list[str]] = {}
    headlines = [p.title or "" for p in pieces if not p.is_international]
    entities = {e.strip() for p in pieces if not p.is_international for e in p.entities if e}
    for owner, group in holdings.items():
        names: list[str] = []
        pattern = _pattern(group.companies | group.titles)
        if pattern:
            for headline in headlines:
                names.extend(
                    m.group(0)
                    for m in pattern.finditer(headline)
                    if _as_party(headline, m, group.companies)
                )
        names.extend(sorted(entities & group.companies))
        if names:
            found[owner] = sorted(set(names))
    return found


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


async def outlet_owners(session: AsyncSession, outlets: Iterable[str]) -> dict[str, str]:
    """The media group of each outlet (its display name), as Copy Detection finds it: the nearest
    owner of type mediaorganisatie in the propaganda model. An outlet without one is left out."""

    keys: dict[str, str] = {}
    for outlet in outlets:
        if outlet:
            for name in (outlet, OUTLET_NAMES.get(outlet, outlet)):
                keys.setdefault(name.lower(), outlet)
                keys.setdefault(_slug(name), outlet)
    if not keys:
        return {}
    rows = (await session.execute(text(PUBLISHERS_SQL), {"names": sorted(keys)})).mappings()
    owners: dict[str, str] = {}
    for row in rows:
        outlet = keys.get(row["name"])
        if outlet and row["publisher"]:
            owners.setdefault(outlet, row["publisher"])
    return owners


async def holdings_of(
    session: AsyncSession, owners: Iterable[str], outlet_owner: Mapping[str, str]
) -> dict[str, Holdings]:
    """Per group the names of its companies and titles; the outlets of the app it owns count as
    titles under their own display name ("Tubantia", "PZC")."""

    wanted = sorted(set(owners))
    if not wanted:
        return {}
    rows = (await session.execute(text(HOLDINGS_SQL), {"owners": wanted})).mappings()
    holdings = {owner: Holdings(owner) for owner in wanted}
    for row in rows:
        group = holdings[row["owner"]]
        forms = name_forms(row["name"])
        if row["name"] == row["owner"] or row["type"] in COMPANY_TYPES:
            group.companies |= forms
        else:
            group.titles |= forms
    for outlet, owner in outlet_owner.items():
        if owner in holdings:
            holdings[owner].titles |= name_forms(outlet)
    return holdings


async def owners_for(session: AsyncSession, pieces: Sequence[Piece]) -> dict[str, str]:
    """Per outlet of the prompt the group that owns it, only for groups the news is about."""

    dutch = [p for p in pieces if not p.is_international]
    try:
        outlet_owner = await outlet_owners(session, {p.source_name for p in dutch})
        holdings = await holdings_of(session, outlet_owner.values(), outlet_owner)
    except Exception as exc:  # no propaganda model tables: owners unknown
        await session.rollback()
        logger.warning("outlet_owners_unavailable", error=str(exc)[:200])
        return {}
    about = groups_in_news(dutch, holdings)
    if about:
        logger.info("outlet_owners_in_news", groups=about)
    return {outlet: owner for outlet, owner in outlet_owner.items() if owner in about}
