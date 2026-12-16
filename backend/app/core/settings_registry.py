"""Every setting of Beheer in one register (INFRA-4).

One line per setting: its key, group, kind, default and what it costs. The admin page is drawn
from this list (``GET /admin/settings``), so a new switch is one ``Setting`` here and nothing in
the frontend. Values live in ``llm_config`` (the backend reads them every round, no restart);
a setting with ``source="env"`` is shown read-only (it needs ``.env`` and a restart).

A key ``job_<id>`` switches a scheduled job on or off while the backend runs
(``NewsAggregatorScheduler.apply_job_switches``); a job that ``.env`` leaves out stays out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Kind = Literal["switch", "number", "choice", "value"]
Cost = Literal["gratis", "tokens", "geld"]
Source = Literal["llm_config", "env"]

JOB_PREFIX = "job_"
RESEARCH_LEVELS = ("uit", "zuinig", "normaal", "diep")


@dataclass(frozen=True)
class Group:
    key: str
    title: str
    subtitle: str


@dataclass(frozen=True)
class Setting:
    key: str
    group: str
    label: str
    description: str = ""
    kind: Kind = "switch"
    default: Any = False
    cost: Cost = "gratis"
    source: Source = "llm_config"
    # number
    minimum: float | None = None
    maximum: float | None = None
    integer: bool = True
    # choice
    choices: tuple[str, ...] = ()
    # Under "Geavanceerd" in its group
    advanced: bool = False
    # source="env": the field of Settings that holds it
    env_field: str | None = None
    # The config_type of a new llm_config row
    config_type: str = "parameter"
    also_in: tuple[str, ...] = field(default_factory=tuple)

    @property
    def job_id(self) -> str | None:
        return self.key[len(JOB_PREFIX) :] if self.key.startswith(JOB_PREFIX) else None


GROUPS: tuple[Group, ...] = (
    Group(
        "nieuws", "Nieuws ophalen", "Wat de backend vanzelf leest: feeds, talkshows, het buitenland"
    ),
    Group("items", "Nieuwsitems", "Wanneer artikelen één item zijn, en nieuws zonder hoofdbron"),
    Group("doorzoeken", "Doorzoeken", "Hoeveel er per nieuwsitem wordt nagezocht, in rondes"),
    Group("analyse", "Analyse", "Wat de analyse leest en welk model elke stap doet"),
    Group("rond", "Rond het nieuws", "Stukken, persberichten, zelfde tekst, kaart"),
    Group("lezers", "Voor lezers", "Wat een lezer of beheerder met een knop start"),
    Group("netwerk", "Propagandamodel", "Onderzoek naar namen en verbanden"),
    Group(
        "geld",
        "Wat geld kost",
        "Diensten die per gebruik geld kosten; alles staat uit tot je het aanzet",
    ),
)


def _job(job_id: str, group: str, label: str, description: str, cost: Cost = "gratis") -> Setting:
    return Setting(
        key=f"{JOB_PREFIX}{job_id}",
        group=group,
        label=label,
        description=description,
        default=True,
        cost=cost,
    )


def _provider(step: str, label: str, group: str = "analyse") -> Setting:
    return Setting(
        key=f"provider_{step}",
        group=group,
        label=label,
        kind="value",
        default="claude-code:haiku",
        cost="tokens",
        advanced=True,
        config_type="provider",
        description="mistral, deepseek, gemini, gemini-fast[:model] of claude-code[:haiku|sonnet|opus]",
    )


SETTINGS: tuple[Setting, ...] = (
    # --- Nieuws ophalen -------------------------------------------------------------------------
    _job(
        "international_enrichment",
        "nieuws",
        "Buitenlandse artikelen via Google News",
        "Elke 2 uur zoekt de backend bij een nieuwsitem wat het buitenland schrijft.",
        "tokens",
    ),
    _job(
        "article_digest",
        "nieuws",
        "Kern van buitenlandse artikelen",
        "Twee zinnen Nederlands per buitenlands artikel (“Wat schreef …?”).",
        "tokens",
    ),
    _job(
        "foreign_feeds",
        "nieuws",
        "Buitenlandse outlets via hun feed",
        "Al Jazeera en andere feeds; een kop sluit aan bij een Nederlands item.",
        "tokens",
    ),
    _job(
        "talkshows",
        "nieuws",
        "Talkshows lezen",
        "Nieuwe video's van de talkshows, per onderwerp een stuk bij het nieuws.",
        "tokens",
    ),
    Setting(
        "talkshow_start_items",
        "nieuws",
        "Talkshow mag een eigen item beginnen",
        "Een onderwerp zonder nieuwsitem dat zelf nieuws is, begint een eigen item. Kost meer "
        "AI-aanroepen: elke nieuwe video krijgt er een, ook zonder kandidaat.",
        default=True,
        cost="tokens",
    ),
    _job(
        "bias_analysis",
        "nieuws",
        "Gekleurde zinnen voor elk artikel",
        "Eén AI-aanroep per artikel, elke 6 uur. Lezers met een code starten het per item.",
        "tokens",
    ),
    # --- Nieuwsitems ----------------------------------------------------------------------------
    Setting(
        "loose_items",
        "items",
        "Nog niet in de krant",
        "Nieuws waar geen krant of nieuwssite over schrijft en twee onafhankelijke andere "
        "bronnen wel (een talkshow, een persbericht, een bericht op X) krijgt een eigen blok "
        "op de voorpagina en een filter. Uit: zulke items blijven van de voorpagina.",
        default=False,
    ),
    Setting(
        "loose_wait_hours",
        "items",
        "Wachttijd voor Nog niet in de krant (uren)",
        "Zo lang krijgen de kranten de tijd om het zelf te brengen.",
        kind="number",
        default=24,
        minimum=1,
        maximum=72,
        advanced=True,
    ),
    Setting(
        "atlas",
        "items",
        "Onderwerpen (atlas van het nieuws)",
        "Nieuws over dezelfde zaak (een oorlog, een crisis, een affaire) wordt een onderwerp op "
        "de kaart Onderwerpen. Een klein AI-model (Haiku) keurt elk onderwerp, geeft het een naam "
        "en zegt welk nieuw item erbij hoort: één aanroep per onderwerp, een paar per dag. Uit: "
        "de kaart blijft zoals hij is en er komt niets bij.",
        default=False,
        cost="tokens",
    ),
    Setting(
        "conflicts",
        "items",
        "Conflicten (elk conflict een label)",
        "Nieuws over een conflict uit het register (de oorlog in Oekraïne, de bendeoorlog in "
        "Haïti) krijgt dat conflict als label en staat op /conflicten. Kandidaten komen zonder AI "
        "uit woorden; een klein AI-model (Haiku) zegt welke erbij horen, elk bericht één keer per "
        "conflict. Uit: er wordt niets gevraagd en wat er staat blijft staan.",
        default=False,
        cost="tokens",
    ),
    Setting(
        "conflicts_daily_calls",
        "items",
        "Conflicten: aanroepen per dag",
        "Zoveel keuringen mag de dagelijkse ronde en de ronde na een analyse samen doen.",
        kind="number",
        default=60,
        minimum=0,
        maximum=500,
        advanced=True,
    ),
    _job(
        "conflict_sources",
        "items",
        "Conflicten: Wikipedia en UCDP",
        "Eens per week: de klasse van elk conflict van de lijst op Wikipedia en de doden per "
        "maand van UCDP (Uppsala). Zonder AI; een nieuw of verdwenen conflict staat hieronder.",
    ),
    _job(
        "event_second_look",
        "items",
        "Tweede blik op nieuwsitems",
        "Elke 30 minuten: een item van een paar uur oud met hoogstens drie krantenartikelen wordt "
        "nog één keer naast het andere nieuws gelegd. Staat hetzelfde nieuws er al, dan gaan de "
        "artikelen daarheen.",
        "tokens",
    ),
    # The event service reads these four from .env (``self.settings``), not from llm_config: shown
    # read-only. The number of candidates is a measured choice (Story 14.54, 2 -> 4): measure
    # again (scripts/measure_event_assignment.py) before changing it in .env
    Setting(
        "event_llm_enabled",
        "items",
        "AI beslist of artikelen hetzelfde nieuws zijn",
        "Uit: alleen de score beslist.",
        default=True,
        cost="tokens",
        advanced=True,
        source="env",
        env_field="event_llm_enabled",
    ),
    Setting(
        "event_llm_top_n",
        "items",
        "Kandidaten die de AI ziet",
        kind="number",
        default=4,
        minimum=1,
        maximum=6,
        cost="tokens",
        advanced=True,
        source="env",
        env_field="event_llm_top_n",
    ),
    Setting(
        "event_score_threshold",
        "items",
        "Drempel van de score",
        kind="number",
        default=0.60,
        minimum=0.0,
        maximum=1.0,
        integer=False,
        advanced=True,
        source="env",
        env_field="event_score_threshold",
    ),
    Setting(
        "event_llm_min_score",
        "items",
        "Laagste score waarbij de AI nog kijkt",
        kind="number",
        default=0.55,
        minimum=0.0,
        maximum=1.0,
        integer=False,
        advanced=True,
        source="env",
        env_field="event_llm_min_score",
    ),
    # --- Doorzoeken (Story 14.53) ---------------------------------------------------------------
    _job(
        "research_rounds",
        "doorzoeken",
        "Doorzoeken in rondes",
        "Zoekt na wat een analyse openlaat: een partij die niet spreekt, een bewering zonder"
        " onderbouwing. Elke 5 minuten één nieuwsitem.",
        "tokens",
    ),
    _job(
        "research_requests",
        "doorzoeken",
        "Zoek verder (knop)",
        "Een code met rol admin of pro vraagt bij een nieuwsitem één ronde extra.",
        "tokens",
    ),
    Setting(
        "research_level_lead",
        "doorzoeken",
        "Topverhalen",
        "Het topverhaal en de twee erna.",
        kind="choice",
        default="normaal",
        choices=RESEARCH_LEVELS,
        cost="tokens",
    ),
    Setting(
        "research_level_loose",
        "doorzoeken",
        "Nog niet in de krant",
        "Nieuws waar geen krant over schrijft, met twee onafhankelijke andere bronnen.",
        kind="choice",
        default="normaal",
        choices=RESEARCH_LEVELS,
        cost="tokens",
    ),
    Setting(
        "research_level_default",
        "doorzoeken",
        "Al het andere nieuws",
        kind="choice",
        default="uit",
        choices=RESEARCH_LEVELS,
        cost="tokens",
    ),
    Setting(
        "research_daily_analyses",
        "doorzoeken",
        "Analyses per dag door het doorzoeken",
        "De duurste stap: een nieuwe analyse nadat een ronde iets vond.",
        kind="number",
        default=10,
        minimum=0,
        maximum=100,
        cost="tokens",
        advanced=True,
    ),
    Setting(
        "research_daily_rounds",
        "doorzoeken",
        "Rondes per dag",
        kind="number",
        default=40,
        minimum=0,
        maximum=500,
        advanced=True,
    ),
    Setting(
        "research_max_age_hours",
        "doorzoeken",
        "Nieuws ouder dan dit wordt niet doorzocht (uren)",
        kind="number",
        default=72,
        minimum=6,
        maximum=336,
        advanced=True,
    ),
    Setting(
        "research_route_own",
        "doorzoeken",
        "Zoeken in eigen artikelen en persberichten",
        "Geen AI.",
        default=True,
        advanced=True,
    ),
    Setting(
        "research_route_documents",
        "doorzoeken",
        "Zoeken in overheidsstukken",
        "Bron en officielebekendmakingen.nl, geen AI.",
        default=True,
        advanced=True,
    ),
    Setting(
        "research_route_posts",
        "doorzoeken",
        "Zoeken op Bluesky, Mastodon en X (gratis)",
        "Google in de eigen browser en de open API's.",
        default=True,
        advanced=True,
    ),
    Setting(
        "research_route_gemini",
        "doorzoeken",
        "Zoeken met Gemini en Google",
        "Gratis laag: 20 verzoeken per dag per model.",
        default=True,
        advanced=True,
    ),
    Setting(
        "research_paid",
        "doorzoeken",
        "Betaald zoeken bij niveau Diep",
        "Alleen niveau Diep, en alleen met deze schakelaar aan. Hoogstens $1 per dag.",
        default=False,
        cost="geld",
        also_in=("geld",),
    ),
    # --- Analyse --------------------------------------------------------------------------------
    Setting(
        "talkshow_reanalyse",
        "analyse",
        "Analyse opnieuw met de talkshow",
        "De analyse leest het talkshowstuk en een nieuw stuk start een nieuwe analyse. Uit: de "
        "talkshow staat tussen de bronnen met alleen zijn kop en sprekers.",
        default=True,
        cost="tokens",
    ),
    Setting(
        "release_as_source",
        "analyse",
        "Persbericht als bron",
        "Een persbericht dat bij een nieuwsitem hoort (geciteerd, of erover met een hoge score), "
        "staat als bron van de afzender tussen de media en de analyse leest het. Uit: het staat "
        "alleen in de Tijdlijn en onder de bronnen.",
        default=True,
        cost="tokens",
    ),
    Setting(
        "foreign_as_source",
        "analyse",
        "Buitenlandse krant als bron",
        "De feitenanalyse leest de tekst van een buitenlandse krant als bron van het nieuws: in de "
        "reconstructie, de tijdlijn, de invalshoeken en de tegenstrijdigheden. De kritische analyse "
        "blijft over de Nederlandse bronnen gaan. Uit: alleen de kop en een korte Nederlandse kern.",
        default=False,
        cost="tokens",
    ),
    Setting(
        "foreign_reanalyse_daily",
        "analyse",
        "Nieuwe analyses per dag voor een latere buitenlandse krant",
        "Komt er na de analyse een buitenlandse krant met tekst bij, dan wordt het item nog één keer "
        "geanalyseerd (binnen 72 uur, met de schakelaar hierboven aan).",
        kind="number",
        default=10,
        minimum=0,
        maximum=50,
        cost="tokens",
    ),
    Setting(
        "documents_in_analysis",
        "analyse",
        "Overheidsstukken in de analyse",
        "De analyse leest hoogstens 3 stukken waar een artikel naar linkt, en Kamervragen die "
        "een artikel aanhalen. Een item krijgt daarna één nieuwe analyse.",
        default=False,
        cost="tokens",
    ),
    Setting(
        "links_in_analysis",
        "analyse",
        "Gelinkte pagina's lezen",
        "Staat een link onder een bewering, dan leest de analyse wat er op die pagina staat "
        "(zonder AI gekozen, hoogstens 3 pagina's per item) en volgt de keten één stap verder. "
        "Uit: de analyse ziet alleen de link en de woorden waar hij onder staat.",
        default=False,
        cost="tokens",
    ),
    Setting(
        "origin_in_analysis",
        "analyse",
        "Oorsprong van het nieuws",
        "De feitenanalyse zegt ook hoe het nieuws naar buiten kwam (een aankondiging, een "
        "persconferentie, een rechtszaak, onderzoek van een medium), met de zin uit het artikel "
        "die het zegt. Zonder AI gecontroleerd: staat de zin niet in dat artikel, dan geen "
        "oorsprong. Staat onder de titel en in Van bron tot krant.",
        default=False,
        cost="tokens",
    ),
    Setting(
        "owners_in_analysis",
        "analyse",
        "Eigenaar bij nieuws over een mediabedrijf",
        "Gaat het nieuws over een mediabedrijf of een van zijn titels (een overname, ontslagen, "
        "een rechtszaak), dan krijgt de analyse bij elk artikel van een titel van dat bedrijf de "
        "eigenaar uit het propagandamodel, en vergelijkt hoe die titels over hun eigen eigenaar "
        "schrijven. Bij ander nieuws verandert er niets. Zonder AI gekozen.",
        default=False,
        cost="gratis",
    ),
    Setting(
        "findings_memory",
        "analyse",
        "Geheugen van de analyse",
        "Een nieuwe analyse noemt maar de helft van de beweringen zonder onderbouwing die de "
        "vorige vond. Aan: een eerdere bewering blijft staan zolang haar artikel en zin er nog "
        "zijn en geen nieuwe bron erover gaat (zonder AI, hoogstens 6). Blind gemeten: 58 % van "
        "de meegenomen beweringen klopt, tegen 80 % van de eigen beweringen; niet aanzetten "
        "zonder nieuwe meting (Story 14.58). Uit: alleen wat de nieuwste analyse vond.",
        default=False,
        cost="gratis",
    ),
    Setting(
        "standards_enabled",
        "analyse",
        "Journalistieke maatstaven",
        "Story 14.44.",
        source="env",
        env_field="standards_enabled",
        cost="tokens",
    ),
    _provider("event_assignment", "Model: hetzelfde nieuws?", "items"),
    _provider("classification", "Model: soort nieuws", "items"),
    _provider("atlas_check", "Model: onderwerpen keuren en benoemen", "items"),
    _provider("conflict_check", "Model: conflicten keuren", "items"),
    _provider("factual", "Model: feitenanalyse"),
    _provider("critical", "Model: kritische analyse"),
    _provider("digest", "Model: kern van buitenlandse artikelen"),
    _provider("talkshow", "Model: talkshow in onderwerpen"),
    _provider("talkshow_match", "Model: talkshow bij een item"),
    _provider("voice_search", "Model: controle van een vondst"),
    # --- Rond het nieuws ------------------------------------------------------------------------
    _job(
        "background_documents",
        "rond",
        "Achtergrondstukken",
        "Bron, Kamerstukken en stukken waar artikelen naar linken, in de Tijdlijn. Geen AI.",
    ),
    _job(
        "official_sources",
        "rond",
        "Persberichten en Kamervragen",
        "17 afzenders (Politie, OM, Rijksoverheid, …), Kamervragen en stemmingen. Geen AI.",
    ),
    Setting(
        "press_releases_politie_enabled",
        "rond",
        "Politieberichten lezen",
        "Via de eigen browser.",
        source="env",
        env_field="press_releases_politie_enabled",
    ),
    _job(
        "copy_detection",
        "rond",
        "Zelfde tekst",
        "Vindt artikelen die dezelfde tekst zijn (persbureau, uitgever). Geen AI.",
    ),
    Setting(
        "event_places_enabled",
        "rond",
        "Kaart",
        "Plekken per nieuwsitem. Geen AI.",
        source="env",
        env_field="event_places_enabled",
    ),
    Setting(
        "event_coverage_enabled",
        "rond",
        "Wie spreekt waar",
        "Beoordelingskader. Geen AI.",
        source="env",
        env_field="event_coverage_enabled",
    ),
    # --- Voor lezers ----------------------------------------------------------------------------
    _job(
        "voice_search",
        "lezers",
        "Zoek met AI",
        "Zoekt een ontbrekende stem als de beheerder daarom vraagt.",
        "tokens",
    ),
    _job(
        "bias_requests",
        "lezers",
        "Gekleurde zinnen op verzoek",
        "Een code met rol admin of pro start het per nieuwsitem.",
        "tokens",
    ),
    _job(
        "post_searches",
        "lezers",
        "Vind meer op X",
        "Een code met rol admin of pro zoekt berichten bij een nieuwsitem.",
        "tokens",
    ),
    _job(
        "source_suggestions",
        "lezers",
        "Bron voorstellen",
        "Controleert sites die lezers voorstellen. Geen AI.",
    ),
    # --- Propagandamodel ------------------------------------------------------------------------
    _job(
        "propagandamodel_sync",
        "netwerk",
        "Propagandamodel overnemen",
        "Elk uur, alleen als het model veranderd is.",
    ),
    _job(
        "entity_research",
        "netwerk",
        "Wie is dit?",
        "Namen uit het nieuws gaan als onderzoeksdoel naar het propagandamodel.",
        "tokens",
    ),
    _job(
        "evidence_research",
        "netwerk",
        "Dun bewijs",
        "Verbanden met dun bewijs gaan als onderzoeksdoel naar het propagandamodel.",
        "tokens",
    ),
    # --- Wat geld kost --------------------------------------------------------------------------
    Setting(
        "x_search_paid",
        "geld",
        "Betaald zoeken op X",
        "Grok doorzoekt X als het gratis zoeken minder dan vier berichten vond. Ongeveer "
        "$0,10 per nieuwsitem, hoogstens $1 per dag.",
        default=False,
        cost="geld",
    ),
)

BY_KEY: dict[str, Setting] = {setting.key: setting for setting in SETTINGS}
JOB_SWITCHES: dict[str, str] = {s.job_id: s.key for s in SETTINGS if s.job_id}


class SettingError(ValueError):
    """A value that does not fit its setting."""


def encode(setting: Setting, value: Any) -> str:
    """The text stored in llm_config for ``value``; raises SettingError when it does not fit."""

    if setting.source != "llm_config":
        raise SettingError(f"{setting.key} staat in .env en vraagt een herstart")
    if setting.kind == "switch":
        if isinstance(value, bool):
            return "true" if value else "false"
        text = str(value).strip().lower()
        if text in ("true", "false"):
            return text
        raise SettingError(f"{setting.key} is aan of uit")
    if setting.kind == "number":
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise SettingError(f"{setting.key} is een getal") from exc
        if isinstance(value, bool) or number != number:  # noqa: PLR0124 - NaN
            raise SettingError(f"{setting.key} is een getal")
        if setting.integer and number != int(number):
            raise SettingError(f"{setting.key} is een heel getal")
        if setting.minimum is not None and number < setting.minimum:
            raise SettingError(f"{setting.key} is minstens {setting.minimum:g}")
        if setting.maximum is not None and number > setting.maximum:
            raise SettingError(f"{setting.key} is hoogstens {setting.maximum:g}")
        return str(int(number)) if setting.integer else f"{number:g}"
    text = str(value).strip()
    if setting.kind == "choice":
        if text.lower() not in setting.choices:
            raise SettingError(f"{setting.key} is een van: {', '.join(setting.choices)}")
        return text.lower()
    if not text or len(text) > 200 or "\n" in text:
        raise SettingError(f"{setting.key} is één regel van hoogstens 200 tekens")
    return text


def decode(setting: Setting, stored: str | None) -> Any:
    """The value of a setting from its stored text; the default when there is none or it is
    unreadable."""

    if stored is None:
        return setting.default
    text = stored.strip()
    if setting.kind == "switch":
        return text.lower() in ("true", "1", "yes", "on")
    if setting.kind == "number":
        try:
            number = float(text)
        except ValueError:
            return setting.default
        return int(number) if setting.integer else number
    if setting.kind == "choice":
        return text.lower() if text.lower() in setting.choices else setting.default
    return text or setting.default


def stored_default(setting: Setting) -> str:
    if setting.kind == "switch":
        return "true" if setting.default else "false"
    return str(setting.default)


async def read(key: str) -> Any:
    """The current value of one setting (the default without a database: tests, scripts)."""

    setting = BY_KEY[key]
    if setting.source == "env":
        from backend.app.core.config import get_settings

        return getattr(get_settings(), setting.env_field or setting.key, setting.default)
    from backend.app.services.llm_config_service import get_llm_config_service

    try:
        stored = await get_llm_config_service().get_value(key)
    except Exception:  # noqa: BLE001 - no database
        return setting.default
    return decode(setting, stored)


async def read_all() -> dict[str, Any]:
    """Every setting's current value."""

    from backend.app.core.config import get_settings
    from backend.app.services.llm_config_service import get_llm_config_service

    try:
        stored = await get_llm_config_service().get_all_config()
    except Exception:  # noqa: BLE001 - no database
        stored = {}
    env = get_settings()
    values: dict[str, Any] = {}
    for setting in SETTINGS:
        if setting.source == "env":
            values[setting.key] = getattr(env, setting.env_field or setting.key, setting.default)
        else:
            values[setting.key] = decode(setting, stored.get(setting.key))
    return values


async def write(key: str, value: Any) -> Any:
    """Store one setting (creating its row when it is new) and return the value as read back."""

    from backend.app.db.session import get_sessionmaker
    from backend.app.repositories.llm_config_repo import LlmConfigRepository
    from backend.app.services.llm_config_service import get_llm_config_service

    setting = BY_KEY.get(key)
    if setting is None:
        raise KeyError(key)
    text = encode(setting, value)
    async with get_sessionmaker()() as session:
        repo = LlmConfigRepository(session)
        if await repo.update_value(key, text) is None:
            await repo.upsert(
                key=key, value=text, config_type=setting.config_type, description=setting.label
            )
        await session.commit()
    get_llm_config_service().invalidate_cache()
    return decode(setting, text)


def describe(values: dict[str, Any], jobs: dict[str, bool] | None = None) -> dict[str, Any]:
    """What ``GET /admin/settings`` returns: the groups with their settings and current values.
    ``jobs``: job id -> whether the running scheduler has it (None: the scheduler does not run)."""

    groups = []
    for group in GROUPS:
        items = []
        for setting in SETTINGS:
            if setting.group != group.key and group.key not in setting.also_in:
                continue
            item: dict[str, Any] = {
                "key": setting.key,
                "label": setting.label,
                "description": setting.description,
                "kind": setting.kind,
                "cost": setting.cost,
                "value": values.get(setting.key, setting.default),
                "default": setting.default,
                "editable": setting.source == "llm_config",
                "advanced": setting.advanced,
            }
            if setting.kind == "number":
                item.update(
                    minimum=setting.minimum, maximum=setting.maximum, integer=setting.integer
                )
            if setting.kind == "choice":
                item["choices"] = list(setting.choices)
            if setting.source == "env":
                item["note"] = "Staat in .env; wijzigen vraagt een herstart."
            if setting.job_id and jobs is not None and not jobs.get(setting.job_id, False):
                item["editable"] = False
                item["value"] = False
                item["note"] = "Staat uit in .env; aanzetten vraagt een herstart."
            items.append(item)
        groups.append(
            {"key": group.key, "title": group.title, "subtitle": group.subtitle, "settings": items}
        )
    return {"groups": groups}
