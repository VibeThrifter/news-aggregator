"""Prompt builder for pluriform LLM insights (Story 3.1)."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from importlib import resources
from textwrap import indent, shorten
from typing import Any, Iterable, List, Mapping, Sequence
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import get_logger
from backend.app.db.models import (
    Article,
    DocumentText,
    Event,
    EventArticle,
    EventDocument,
    PressRelease,
)
from backend.app.db.session import get_sessionmaker
from backend.app.services.background_sources import public_body
from backend.app.services.copy_detection import NGRAM, TOKEN
from backend.app.services.document_texts import (
    KAMERVRAGEN_SOURCE,
    STATUS_OK,
    documents_on,
    phase_one_clause,
)
from backend.app.services.event_stories import other_story_news
from backend.app.llm.origin import origin_on, with_origin_block
from backend.app.services.foreign_text import foreign_as_source_on, readable
from backend.app.services.link_reading import links_on, read_links, reading_line
from backend.app.services.outlet_owners import owners_for, owners_on
from backend.app.services.llm_config_service import get_llm_config_service
from backend.app.services.release_flags import (
    RELEASE_MEDIA_TYPE,
    not_release_clause,
    release_as_source_on,
)
from backend.app.services.social_posts import PLATFORM_NAMES, POST_SOURCES
from backend.app.services.talkshow_flags import not_talkshow_clause, reanalyse_on

LOG = get_logger(__name__).bind(component="PromptBuilder")

# Places kept for foreign outlets next to the Dutch ones. The prompt gets only their headline
# (Google News); their balloon on the event page shows the article digest, not the analysis.
FOREIGN_RESERVE = 2
# Story 14.57: with the switch foreign_as_source a foreign paper with its own text is a source;
# then four of the sixteen places are kept for foreign outlets
FOREIGN_RESERVE_SOURCE = 4
# Only the factual analysis reads the foreign text (gate 2026-12-10: with it in the critical
# analysis too, its Dutch findings shrank by a quarter: authorities 85 -> 61, claims 93 -> 75);
# the critical analysis keeps reading a foreign article as its headline
FOREIGN_TEXT_IN_CRITICAL = False
# With the switch on the summary handed to the critical analysis names what foreign papers wrote,
# and without this note the critical analysis judged their speakers on a bare headline (20 of them
# on 12 items, and the Dutch authorities went from 85 to 63)
FOREIGN_CRITICAL_NOTE = (
    'Buitenlandse kranten: een bron met "(INTERNATIONAAL)" staat hier alleen met zijn kop; de '
    "samenvatting hierboven heeft hun tekst gelezen. Deze kritische analyse gaat over de "
    "Nederlandse bronnen: geef geen frames, drogredenen, onbewezen beweringen, autoriteiten of "
    "media-analyse voor een buitenlandse krant of voor iemand die alleen in een buitenlandse krant "
    "aan het woord is. Een buitenlandse krant die iets brengt wat de Nederlandse niet hebben, mag "
    "wel in wat ontbreekt (coverage_gaps)."
)
FOREIGN_SOURCE_NOTE = (
    'Buitenlandse krant als bron: een bron met "(INTERNATIONAAL)" en een tekst is een artikel van '
    "een buitenlands medium over dit nieuws, in zijn eigen taal. Het is een volwaardige bron: lees "
    "de tekst zoals die van een Nederlands artikel, voor de reconstructie, de tijdlijn, de "
    "invalshoeken, wie er aan het woord is en de beweringen. Schrijf alles in het Nederlands. Een "
    'citaat uit zo\'n tekst is jouw vertaling: zet er "(vertaald)" achter en geef het nooit als de '
    "Nederlandse woorden van de spreker. Noem het medium met zijn land als de bron een Land heeft "
    '("het Oekraïense Ukrinform", "de Britse Guardian"), en zeg over het medium niets (staat, '
    "partij, eigenaar, betrouwbaarheid) wat niet in deze gegevens staat. Wat een buitenlands "
    "artikel geeft, ontbreekt niet; en wat in een buitenlands artikel staat dat eerder of later "
    "verscheen dan een Nederlands artikel, ontbreekt niet in dat Nederlandse artikel. Een "
    "buitenlands medium krijgt geen media_analysis (toon, niet gestelde vragen, weggelaten "
    "perspectieven): die is alleen voor de Nederlandse media."
)
# The rules of the factual prompt that keep foreign outlets out of the timeline, the angles and
# the contradictions, and what they become with the switch on (the prompt in llm_config and the
# template are the same; a rule that is not found is logged and the note still says it)
FOREIGN_FACTUAL_RULES: tuple[tuple[str, str], ...] = (
    (
        '"mainstream" | "links" | "rechts" | "alternatief" | "overheid" | "sociale_media"\n',
        '"mainstream" | "links" | "rechts" | "alternatief" | "overheid" | "sociale_media" | '
        '"internationaal" (alleen voor een internationale bron)\n',
    ),
    (
        '- Internationale bronnen (gemarkeerd met "INTERNATIONAAL") krijgen GEEN spectrum\n'
        "- Neem internationale bronnen NIET op in timeline, clusters of contradictions\n"
        "- Internationale bronnen worden ALLEEN besproken in de summary tekst\n",
        '- Internationale bronnen (gemarkeerd met "INTERNATIONAAL") krijgen geen Nederlands '
        'spectrum: geef ze overal "spectrum": "internationaal"\n'
        "- Een internationale bron met een eigen tekst is een volwaardige bron: neem hem op in de "
        "summary, de timeline, de clusters en de contradictions, net als een Nederlandse bron\n"
        "- Een internationale bron met alleen een kop bespreek je alleen in de summary tekst\n",
    ),
    (
        "   - ONLY include items from DUTCH sources (not international)\n",
        "   - Include items from Dutch sources and from international sources with their own text "
        '(an item only an international source gives: "spectrum": "internationaal")\n',
    ),
    (
        "3. **CLUSTERS**: A simple division of the DUTCH articles by standpoint/perspective:",
        "3. **CLUSTERS**: A simple division of the articles (Dutch, and international ones with "
        "their own text) by standpoint/perspective:",
    ),
    (
        "   - ONLY include DUTCH sources (not international) in clusters\n",
        "   - Include Dutch sources and international sources with their own text in clusters: an "
        "international source goes with the sources that stress the same thing, or in its own "
        'cluster when it stresses something else; it gets "spectrum": "internationaal", and so '
        "does a cluster of only international sources\n",
    ),
    (
        "4. **CONTRADICTIONS**: Only real factual differences between DUTCH sources.",
        "4. **CONTRADICTIONS**: Only real factual differences between sources (Dutch, and "
        "international ones with their own text).",
    ),
    (
        "   - ONLY compare DUTCH sources (not international)\n",
        "   - Compare Dutch sources and international sources with their own text\n",
    ),
)
SENTENCE_PATTERN = re.compile(r"(?<=[.!?])\s+")
SPECTRUM_FALLBACK = "onbekend"
DEFAULT_SUMMARY_CHAR_LIMIT = 320
# The analysis reads the article text up to this length (at a sentence end). Until 2026-10-13 it
# read only the first three sentences, so whatever came later (a quote, the precedent) was
# "missing" and Zoek met AI looked for what was already in the news (event 8786).
ARTICLE_TEXT_CHAR_LIMIT = 4000
# The texts of one prompt share the room of the article cap (16 x 4,000 characters). A news item
# with few or short articles gives what it leaves to its long ones, up to this length: one in four
# Dutch articles is longer than 4,000 characters (2.9 % longer than 8,000, 1.1 % than 12,000;
# 3,052 articles, 2026-11-17). Event 11671: of NieuwRechts' 5,366 characters the analysis read
# 4,000, so the chairman of the mosque board (quoted after that) was "niet aan het woord" and the
# 1.6 million the community raised was "missing".
ARTICLE_TEXT_MAX_CHARS = 12000
CLIP_NOTE = (
    'Ingekort: bij "Tekst (ingekort)" staat alleen het begin van een lang artikel, tot […]. Wat '
    "daarna komt, is niet gelezen. Reken wat in dat deel kan staan (een stem die later aan het "
    "woord komt, een cijfer, een bron, achtergrond) bij dat medium niet als ontbrekend."
)
# Zelfde tekst (Story 14.27): an article with the same text as one the analysis reads already brings
# only the sentences that are not in the prompt yet, and takes a place of the cap only with this
# many words of its own. Until 2026-10-19 three ANP copies took three places, and the analysis wrote
# "volgens De Telegraaf" about what all three brought.
OWN_TEXT_MIN_WORDS = 40
# A sentence is in the prompt already when this share of its runs of NGRAM words is there
SEEN_SENTENCE_SHARE = 0.5
COPY_NOTE = (
    'Zelfde tekst: bij "Zelfde tekst als …" brengen meer media één tekst, een persbureaubericht '
    "of één artikel van een uitgever in meer titels. Die tekst staat hieronder één keer, bij het "
    "eerste artikel; bij de andere staat alleen wat dat medium er zelf aan toevoegt. Zo'n tekst "
    "is één bron, geen bevestiging door meer media: schrijf wat erin staat niet toe aan één van "
    'die media, maar aan de tekst die ze samen brengen ("meldt het ANP-bericht dat [media] '
    'brachten"). Wat een medium zelf toevoegt, is van dat medium.'
)
# Story 14.30: the pages an article links to in its text (source_metadata.links), at most this many
# per article, those of public bodies first. Until 2026-11-15 the analysis read the text without
# them and could call a claim unsourced while the article linked the Kamerbrief it came from.
# Since 2026-12-10 with the words each link stands on and the outlet's own earlier articles
# (source_metadata.link_refs): GeenStijl's "decennia oude traditie" linked its own piece, which
# rested on NRC, and the analysis wrote "geen link naar bronnen" (5 → 8 for the own links).
PROMPT_LINKS_PER_ARTICLE = 8
# The selected articles share room for this many links: an item of one GeenStijl piece shows all
# its 18 (with 8, the link under a claim stood among the hidden ones and the analysis wrote "er
# staat geen link bij deze bewering"); every article keeps at least PROMPT_LINKS_PER_ARTICLE
PROMPT_LINKS_TOTAL = 40
# The keyword step (foreign search) reads this many Dutch headlines of the item, oldest first
KEYWORD_HEADLINES = 5
LINK_NOTE = (
    "Links in de tekst: de pagina's waar een artikel in zijn tekst naar linkt, met tussen "
    "aanhalingstekens de woorden waar de link onder staat. Zo noemt het een bron: een Kamerstuk of "
    "rapport waar een bewering vandaan komt, het bericht (op X) waarin iemand iets zegt, of een "
    "eigen eerder stuk van hetzelfde medium. Staat een link onder de woorden van een bewering, dan "
    "is die bewering niet 'zonder bron' en schrijf je nooit dat het artikel geen bron of link "
    "geeft: noem waar het naar linkt (\"linkt naar de Kamerbrief\", \"verwijst naar een eigen "
    "eerder stuk\"). Bij een eigen eerder stuk steunt de bewering op wat het medium zelf eerder "
    "schreef. Of het gelinkte stuk de bewering draagt, is niet gelezen: schrijf dan dat de bron "
    "niet is nagegaan, niet dat er geen is. Staat er \"niet getoond\", dan heeft de tekst meer "
    "links dan hier staan: schrijf dan nooit dat een bewering geen link heeft."
)

# Eén stap doorklikken (2026-12-10, link_reading.py): under a link whose page was read, what
# stands there (a passage chosen without AI). Only with the switch links_in_analysis
LINK_READING_NOTE = (
    "Gelezen: onder sommige links staat wat er op de gelinkte pagina staat: de titel en het stuk "
    "dat de meeste woorden deelt met de zin waar de link in staat (zonder AI gekozen), en waar "
    "dat stuk zelf naar linkt. Ga na of dat stuk de bewering draagt. Zo ja, dan rust de bewering "
    "op die bron: noem haar, en volg de keten (\"verwijst naar een eigen eerder stuk, dat zich "
    "baseert op een rapport van de Rekenkamer\"); zeg ook wat de bron niet draagt (twee "
    "getuigen zijn geen onderzoek naar een hele groep). Zo nee, zeg dan dat de gelinkte pagina "
    "de bewering niet draagt (waar gaat ze wel over?). Een link zonder \"Gelezen\" is niet "
    "nagegaan: de bron is dan onbekend, niet afwezig. Wat op een gelinkte pagina staat, is van "
    "die bron, niet van het artikel."
)

# Stories 14.34/14.39: quotes (and text) of an article that stand word for word in a news release
# of the Rijksoverheid, the OM, the Politie, … (job "Official Sources", event_documents source
# "persbericht")
TALKSHOW_NOTE = (
    'Talkshow: een bron met "Type: talkshow" is geen artikel maar een verslag van een onderwerp uit '
    "een talkshow, door AI geschreven uit de automatische ondertiteling van de video (Story 14.46). "
    "Wat daar staat, is aan tafel gezegd: schrijf het toe aan wie het zei, in die talkshow. Een "
    'spreker zonder naam is "een gast". Zegt het verslag dat iets de aankondiging van het '
    "programma is of dat de presentator een bericht van een ander voorleest, schrijf het dan zo "
    'op ("het programma kondigt het onderwerp aan met …", "de presentator leest een bericht van '
    '… voor"), nooit als uitspraak van een gast; een voorgelezen bericht is van de afzender. '
    "Het is geen eigen verslaggeving van een medium: tel het "
    "niet als bevestiging van een feit, en noem iets niet ontbrekend omdat de talkshow het niet zei."
    " Wat aan tafel over de toedracht wordt verteld (wie belde of appte wie, wanneer, hoe vaak, "
    "welk bedrag) hoort in de reconstructie, als wat in die talkshow werd verteld en met het voorbehoud "
    'dat daar klonk ("zou"); een oordeel van een gast hoort bij de meningen. Namen: de '
    "ondertiteling verstaat namen soms verkeerd. Een naam uit het verslag mag je noemen als hij in "
    'de kop van het verslag staat, bij "Sprekers aan tafel", of in een artikel. Staat een naam '
    "alleen in de tekst van het verslag, schrijf dan niet de naam maar wat die persoon is of deed "
    '("een Kamerlid", "iemand van de VVD"). Deze uitleg is voor jou: schrijf in de '
    "samenvatting niet dat het verslag uit ondertiteling komt of door AI is gemaakt, en schrijf "
    'niet "het verslag" of "Sprekers aan tafel": voor de lezer is het de uitzending '
    '("bij Pauw & De Wit zegt …", "in Buitenhof vertelt …").'
)

PRESS_NOTE = (
    "Uit het persbericht: bij een artikel staan de citaten die letterlijk in een persbericht staan "
    "(van een ministerie, het OM, de politie of een andere afzender). Zo'n citaat komt uit het "
    "persbericht; of de journalist de spreker zelf sprak, staat er niet. Tel het niet als een "
    "gesprek van dat medium, en schrijf wat er staat toe aan het persbericht van die afzender."
)
PRESS_QUOTE_CHARS = 160
# Eigenaar (2026-12-11, services/outlet_owners.py): only when the news is about a media group or
# one of its titles, its titles' articles say who owns them (switch owners_in_analysis)
OWNER_NOTE = (
    "Eigenaar: dit nieuws noemt een mediabedrijf of een van zijn titels. Bij de artikelen van de "
    "titels van dat bedrijf staat wie de eigenaar is (uit het propagandamodel). Gaat het nieuws "
    "over dat bedrijf of een van zijn titels als partij (een overname, ontslagen, een rechtszaak, "
    "een besluit, kritiek op een titel), zeg dan onder \"Wie vindt wat?\" en bij de invalshoeken "
    "welke outlets over hun eigen eigenaar of een zustertitel schrijven, en leg naast elkaar hoe "
    "zij het brengen en hoe outlets van een andere eigenaar het brengen: wat zij melden, weglaten "
    "of anders wegen. Noemt het nieuws het bedrijf of de titel alleen als bron van een bericht "
    '("meldt RTL Nieuws"), gebruik de eigenaar dan niet. Leid uit eigendom geen motief of '
    "beïnvloeding af die niet in de artikelen staat."
)
# Story 14.40: the analysis reads the text of the press releases about the news (event_documents
# source "persbericht", text in the local press_releases): the quoted ones first, then the best
# topic score; at most this many, each up to this length (at a sentence end)
RELEASES_IN_PROMPT = 2
RELEASE_TEXT_CHARS = 3000
RELEASE_NOTE = (
    "Persberichten: onder de artikelen staat de eigen tekst van een afzender over dit nieuws (een "
    "ministerie, het OM, de politie, een rechtbank, het CBS of een andere). Een persbericht is "
    "geen artikel en geen medium: tel het niet mee bij de bronnen of de media, en een afzender "
    "die alleen in zijn persbericht spreekt, komt in de artikelen niet aan het woord. Het is de "
    'versie van de afzender: schrijf wat erin staat toe aan die afzender ("volgens het '
    'persbericht van het OM"), niet als vaststaand feit. Leg het naast de artikelen: wat nemen ze '
    "over, wat laten ze weg, waar wijken ze af. Wat in een persbericht staat dat later verscheen "
    "dan een artikel, ontbreekt niet in dat artikel."
)

# Story 14.56: a press release that stands in the news item as an article of its sender (owner
# 2026-12-09: "Het moet als bron behandeld worden", like a talk show)
RELEASE_SOURCE_NOTE = (
    'Persbericht als bron: een bron met "Type: persbericht" is de eigen tekst van een '
    "afzender (een ministerie, het OM, de politie, een rechtbank, het CBS of een andere), geen "
    "journalistiek. Het is een bron van dit nieuws: neem de afzender op bij de invalshoeken en "
    "bij wie er aan het woord is, met zijn eigen versie. Schrijf alles wat erin staat toe aan de "
    'afzender ("volgens het OM", "meldt de politie in een persbericht"), nooit als vaststaand '
    "feit, en een medium dat het overneemt, bevestigt het niet. Leg het naast de artikelen: wat "
    "nemen ze over, wat laten ze weg, waar wijken ze af. Vraag van een persbericht geen hoor en "
    "wederhoor, en wat in een persbericht staat dat later verscheen dan een artikel, ontbreekt "
    "niet in dat artikel."
)

# Story 14.50: posts on X, Bluesky and Mastodon about the news (event_documents source "x",
# "bluesky" or "mastodon", services/social_posts.py). A small source next to the articles (owner
# 2026-12-06: "iets kleinere bron … als de kranten"): only in the summary, never in the angles, the
# timeline or a count. At most this many, the earliest first, each up to this length
POSTS_IN_PROMPT = 5
POST_TEXT_CHARS = 1500
POST_NOTE = (
    "Berichten op X, Bluesky en Mastodon: onder de artikelen staan berichten die iemand zelf "
    "op X, Bluesky of Mastodon over dit nieuws schreef. Een bericht is geen artikel en geen "
    "medium, en een kleinere bron dan een krant: tel het niet mee bij de bronnen of de media, "
    "zet het niet in de invalshoeken, de tijdlijn of de tegenstrijdigheden, onderzoek het "
    "niet op frames, toon of drogredenen, en wie alleen in zo'n bericht spreekt, komt in de "
    "artikelen niet aan het woord. Een bericht hoort alleen in de samenvatting, met één of "
    'twee zinnen per bericht. Een mening of een andere kijk komt onder "Wie vindt wat?": wie '
    "het schreef, wat die vindt en op welk platform het stond. Een feit dat alleen in een "
    "bericht staat, komt in de reconstructie als wat die schrijver op dat platform meldt, met "
    'voorbehoud ("zou"), nooit als vaststaand feit. Noem de schrijver met de naam van het '
    'account. Wat de schrijver is, weet je alleen uit "Profiel" (wat het account over '
    'zichzelf schrijft): geef het zo weer ("die zich politicoloog noemt") en vul niets in uit '
    'eigen kennis; zegt het profiel het niet, schrijf dan "het account [naam] op X" (met het '
    'platform van het bericht). Staat er "Reageert op", dan is dat het bericht van een ander '
    'waar de schrijver op antwoordt: schrijf dat niet toe aan de schrijver. De woorden "op '
    'X", "op Bluesky" en "op Mastodon" mag je voor deze berichten gebruiken. Wat in een '
    "bericht staat, ontbreekt daardoor niet in een artikel dat eerder verscheen. Schrijf niet "
    "dat een bericht gevonden of gezocht is."
)

# Story 14.51: the texts of government documents tied to the news (services/document_texts.py): a
# document an article links to, or Kamervragen that cite an article. Only with the switch
# documents_in_analysis in Beheer. At most this many, each up to this length (at a sentence end)
DOCUMENTS_IN_PROMPT = 3
DOCUMENT_TEXT_CHARS = 2000
DUTCH_TIME = ZoneInfo("Europe/Amsterdam")
# Sites that publish documents of others: the analysis wrote "het stuk van de Tweede Kamer zelf"
# about a letter of the minister (2026-12-07)
PUBLISHERS_ONLY = frozenset({"Tweede Kamer", "Eerste Kamer", "Wetten.nl"})
# A long document: the pieces of about this size that share the most words with the articles
DOCUMENT_CHUNK_CHARS = 500
PASSAGE_WORD = re.compile(r"[a-z0-9à-ÿ]+")
PASSAGE_STOPWORDS = frozenset(
    """het een van dat die zijn voor met niet aan ook als bij door naar maar dan over wordt worden
    werd werden heeft hebben had hadden kan kunnen zal zullen moet moeten deze dit nog wel uit tot
    wat wie hij zij zich onder meer geen uw mijn haar hun hen ons onze wij jij men waar hier daar
    dus omdat want zoals tegen tussen tijdens sinds zonder alle alles veel ook wel heel zeer naar
    and the for""".split()
)
DOCUMENT_NOTE = (
    "Overheidsstukken: onder de artikelen staat de tekst van stukken van een overheid over dit "
    "nieuws: een stuk waar een artikel naar linkt (een Kamerbrief, een motie, een uitspraak van "
    "een rechter, een wetsartikel, een pagina van een ministerie of toezichthouder) of Kamervragen "
    'die een artikel noemen. "Gepubliceerd door" is de site, niet de schrijver: een brief van de '
    "regering is van de minister, een motie van het Kamerlid dat haar indiende. Een stuk is geen "
    "artikel en geen medium: tel het niet mee bij de bronnen of de media, en wie alleen in een "
    "stuk spreekt, komt in de artikelen niet aan het woord. Schrijf wat erin staat toe aan wie "
    'het schreef ("in de Kamerbrief van 9 november '
    'schrijft de minister", "de rechtbank oordeelt", "een motie van … vraagt"), nooit als '
    "vaststaand feit zonder afzender. Een motie is een verzoek en Kamervragen zijn vragen, geen "
    "besluit; een wetsartikel zegt wat de regel is, niet wat er gebeurde. Een stuk van vóór het "
    "eerste artikel is achtergrond en mag in de reconstructie, met zijn datum en afzender. Een "
    "stuk van na het eerste artikel is een reactie of een latere stap: Kamervragen en moties horen "
    'onder "Wie vindt wat?" (wie, welke partij, wat), een latere brief of uitspraak hoogstens in '
    "één zin met zijn datum. Wat alleen in een stuk staat dat later verscheen dan een artikel, "
    "ontbreekt niet in dat artikel. Leg het stuk naast de artikelen: geeft een artikel het anders "
    'of maar half weer, zeg dat dan en noem het stuk. Bij "Tekst (ingekort)" staan alleen de '
    "delen van het stuk die over dit nieuws gaan, met […] waar iets is weggelaten: wat er niet "
    "staat, is niet gelezen. Schrijf niet dat een stuk gevonden of opgezocht is."
)


def _load_template(filename: str = "pluriform_prompt.txt") -> str:
    """Load a prompt template from package resources."""
    template_path = resources.files("backend.app.llm.templates").joinpath(filename)
    return template_path.read_text(encoding="utf-8")


# File-based templates as fallbacks
_FILE_PROMPT_TEMPLATE = _load_template("pluriform_prompt.txt")
_FILE_FACTUAL_TEMPLATE = _load_template("factual_prompt.txt")
_FILE_CRITICAL_TEMPLATE = _load_template("critical_prompt.txt")
_FILE_KEYWORD_TEMPLATE = _load_template("keyword_extraction_prompt.txt")

# Legacy aliases for backwards compatibility
PROMPT_TEMPLATE = _FILE_PROMPT_TEMPLATE
FACTUAL_TEMPLATE = _FILE_FACTUAL_TEMPLATE
CRITICAL_TEMPLATE = _FILE_CRITICAL_TEMPLATE
KEYWORD_TEMPLATE = _FILE_KEYWORD_TEMPLATE


async def _get_prompt_from_db(key: str, fallback: str) -> str:
    """Load prompt from database, falling back to file-based template."""
    try:
        config_service = get_llm_config_service()
        db_value = await config_service.get_value(f"prompt_{key}")
        if db_value and db_value.strip():
            return db_value
    except Exception as e:
        LOG.warning("prompt_db_load_failed", key=key, error=str(e))
    return fallback


@dataclass(slots=True)
class PromptGenerationResult:
    """Bundle returned by the prompt builder with metadata."""

    prompt: str
    prompt_length: int
    selected_article_ids: List[int]
    selected_count: int
    total_articles: int
    # Story 14.44: articles of which the prompt had only the start, or only the sentences a copy
    # adds (Zelfde tekst); a missing reaction there may stand in the part that was not read
    clipped_article_ids: List[int] = field(default_factory=list)
    reduced_article_ids: List[int] = field(default_factory=list)
    # Story 14.51: the government documents the prompt has the text of
    document_urls: List[str] = field(default_factory=list)
    # Story 14.57: the foreign articles the prompt read with their own text (a later one with a
    # text starts one more analysis)
    foreign_text_ids: List[int] = field(default_factory=list)
    # Story 14.59: the factual prompt asks for the origin (switch origin_in_analysis)
    origin_asked: bool = False


@dataclass(slots=True)
class KeywordPromptResult:
    """Lightweight result for keyword extraction prompt."""

    prompt: str
    prompt_length: int
    event_id: int


class PromptBuilderError(RuntimeError):
    """Raised when building a prompt is not possible."""


@dataclass(slots=True)
class CopyInfo:
    """The text an article shares with articles of other outlets, as copy detection stored it in
    ``event_articles.scoring_breakdown.copy`` (Story 14.27)."""

    group: str
    source: str | None = None
    agency: str | None = None
    likely_agency: str | None = None
    publisher: str | None = None
    # How much of this article's text the others have; little for a liveblog that contains it
    share: float | None = None

    @property
    def kind(self) -> str:
        """What the one text is, like the event page names it."""
        if self.source == "persbureau":
            if self.agency:
                return f"{self.agency}-tekst"
            if self.likely_agency:
                return f"persbureautekst (vermoedelijk {self.likely_agency})"
            return "persbureautekst"
        if self.source == "uitgever":
            if self.publisher:
                return f"één artikel van {self.publisher} in meer titels"
            return "één artikel in meer titels"
        # Titles of one owner: they take agency copy too
        if self.publisher:
            return f"persbureautekst of een artikel van {self.publisher}"
        return "herkomst onbekend"


@dataclass(slots=True)
class ArticleCapsule:
    """Normalized article slice used inside the LLM prompt."""

    article_id: int
    title: str
    url: str
    spectrum: str
    source_name: str
    source_type: str
    published_at: datetime | None
    fetched_at: datetime
    summary: str
    text: str
    entities: List[str]
    # International perspectives (Epic 9)
    is_international: bool = False
    source_country: str | None = None
    # Story 14.57: a foreign article read with its own text as a source (switch foreign_as_source)
    foreign_text: bool = False
    language: str | None = None
    # Zelfde tekst (Story 14.27): the group, and what the selection made of it. The first article
    # of a group in the prompt shows the shared text once, the others only their own sentences
    copy: CopyInfo | None = None
    copy_lead: ArticleCapsule | None = None
    copy_members: list[ArticleCapsule] = field(default_factory=list)
    shared_text: str = ""
    own_text: str = ""
    # Its sentences in the prompt already are left out (the rest is own_text)
    reduced: bool = False
    # The whole text: what the prompt reads of it is clipped, a shared passage may come later
    body: str = ""
    # Pages the text links to (Story 14.30), those of public bodies first: as the prompt shows
    # them, and the links themselves ({"url", "text", "own"?}; link_refs in parser.py)
    links: list[str] = field(default_factory=list)
    link_refs: list[dict] = field(default_factory=list)
    # Links of the text beyond those shown (the prompt says how many), and all of them
    links_hidden: int = 0
    all_link_refs: list[dict] = field(default_factory=list)
    # What stands on a linked page, by url (link_reading.py, switch links_in_analysis)
    link_readings: dict[str, str] = field(default_factory=dict)
    # What of the text stands word for word in a press release (Stories 14.34/14.39)
    press: list[str] = field(default_factory=list)
    # Story 14.46: the named speakers of a talk show piece (checked against the video when the
    # piece was written); another name in its text may be a caption error
    speakers: list[str] = field(default_factory=list)
    # The prompt has only the start of the text (see CLIP_NOTE)
    clipped: bool = False
    # The stored text is only the article's introduction (De Correspondent: members only; the
    # reader sets source_metadata.text_is_intro), so it counts as clipped
    intro_only: bool = False
    # The media group that owns the outlet, only when the news is about that group (OWNER_NOTE)
    owner: str | None = None

    @property
    def reference_time(self) -> datetime:
        return self.published_at or self.fetched_at


class PromptBuilder:
    """Construct LLM prompts that expose pluriform viewpoints for an event."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        settings: Settings | None = None,
        foreign_as_source: bool | None = None,
        foreign_in_critical: bool = FOREIGN_TEXT_IN_CRITICAL,
    ) -> None:
        self._session_factory = session_factory
        self.settings = settings or get_settings()
        self.template = PROMPT_TEMPLATE
        # Story 14.57: None = the switch in Beheer (read per prompt); a measurement sets it
        self._foreign_as_source = foreign_as_source
        self._foreign_in_critical = foreign_in_critical

    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._session_factory or get_sessionmaker()

    async def _foreign_on(self) -> bool:
        if self._foreign_as_source is not None:
            return self._foreign_as_source
        return await foreign_as_source_on()

    async def build_prompt(self, event_id: int, *, max_articles: int | None = None) -> str:
        """Compose a deterministic prompt string for the provided event identifier."""

        package = await self.build_prompt_package(event_id, max_articles=max_articles)
        return package.prompt

    async def build_prompt_package(
        self,
        event_id: int,
        *,
        max_articles: int | None = None,
    ) -> PromptGenerationResult:
        """Compose a prompt plus metadata for the provided event identifier."""

        limit = max_articles or self.settings.llm_prompt_article_cap
        if limit <= 0:
            raise PromptBuilderError("Article cap must be positive")

        async with self._sessions()() as session:
            event = await self._fetch_event(session, event_id)
            articles = await self._fetch_articles(session, event_id)
            copies = await self._fetch_copies(session, event_id)
            press = await self._fetch_press(session, event_id)

        if not articles:
            raise PromptBuilderError(
                f"Event {event_id} has no linked articles; rerun enrichment pipeline first"
            )

        capsules = self._build_capsules(articles, copies)
        _attach_press(capsules, press)
        selected = self._select_balanced_subset(capsules, limit=limit)
        if not selected:
            raise PromptBuilderError(
                f"Unable to build prompt for event {event_id}: selection yielded no articles"
            )

        context_block = self._format_event_context(event, selected, total=len(capsules))
        capsule_block = self._format_article_capsules(selected)

        # Load template from database, fallback to file-based
        template = await _get_prompt_from_db("pluriform", self.template)
        prompt = template
        prompt = prompt.replace("{event_context}", context_block)
        prompt = prompt.replace("{article_capsules}", capsule_block)

        prompt_length = len(prompt)
        max_chars = self.settings.llm_prompt_max_characters

        # Iteratively reduce article count if prompt is still too long after trimming
        while prompt_length > max_chars and len(selected) > 1:
            if prompt_length > max_chars:
                trimmed_block, trimmed_capsules = self._trim_prompt(selected, context_block)
                prompt = self.template
                prompt = prompt.replace("{event_context}", context_block)
                prompt = prompt.replace("{article_capsules}", trimmed_block)
                selected = trimmed_capsules
                prompt_length = len(prompt)

            # If still too long, reduce article count and rebuild
            if prompt_length > max_chars and len(selected) > 1:
                # Reduce by one article and try again
                selected = selected[:-1]
                capsule_block = self._format_article_capsules(selected)
                prompt = self.template
                prompt = prompt.replace("{event_context}", context_block)
                prompt = prompt.replace("{article_capsules}", capsule_block)
                prompt_length = len(prompt)
                LOG.debug(
                    "prompt_too_long_reducing",
                    event_id=event_id,
                    reduced_to=len(selected),
                    prompt_length=prompt_length,
                    max_chars=max_chars,
                )

        # Final check - if still too long with just 1 article, we have a problem
        if prompt_length > max_chars:
            raise PromptBuilderError(
                f"Prompt length ({prompt_length}) exceeds maximum ({max_chars}) even with minimum articles; "
                "check template size or increase llm_prompt_max_characters"
            )

        LOG.info(
            "prompt_built",
            event_id=event_id,
            article_count=len(capsules),
            selected_count=len(selected),
            prompt_length=prompt_length,
            limit=max_chars,
        )
        return PromptGenerationResult(
            prompt=prompt,
            prompt_length=prompt_length,
            selected_article_ids=[capsule.article_id for capsule in selected],
            selected_count=len(selected),
            total_articles=len(capsules),
        )

    async def _fetch_event(self, session: AsyncSession, event_id: int) -> Event:
        event = await session.get(Event, event_id)
        if event is None or event.archived_at is not None:
            raise PromptBuilderError(f"Event {event_id} bestaat niet of is gearchiveerd")
        return event

    async def _dutch_headlines(
        self, session: AsyncSession, event_id: int, limit: int = KEYWORD_HEADLINES
    ) -> list[str]:
        """The headlines of the item's Dutch articles, oldest first, each once (no foreign
        article, no talk show piece: its headline is the table's strongest statement)."""

        stmt = (
            select(
                Article.title,
                Article.published_at,
                Article.fetched_at,
                Article.is_international,
                Article.source_metadata,
            )
            .join(EventArticle, EventArticle.article_id == Article.id)
            .where(EventArticle.event_id == event_id)
        )
        rows = []
        for row in (await session.execute(stmt)).all():
            metadata = row.source_metadata if isinstance(row.source_metadata, dict) else {}
            title = " ".join((row.title or "").split())
            if (
                row.is_international
                or metadata.get("talkshow")
                or metadata.get("media_type") == RELEASE_MEDIA_TYPE
                or not title
            ):
                continue
            moment = row.published_at or row.fetched_at
            if moment is not None and moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
            rows.append((moment, title))
        far = datetime.max.replace(tzinfo=timezone.utc)
        rows.sort(key=lambda pair: pair[0] or far)
        headlines: list[str] = []
        for _moment, title in rows:
            if title not in headlines:
                headlines.append(title)
        return headlines[:limit]

    async def _fetch_articles(self, session: AsyncSession, event_id: int) -> List[Article]:
        stmt = (
            select(Article)
            .join(EventArticle, EventArticle.article_id == Article.id)
            .where(EventArticle.event_id == event_id)
            .order_by(Article.published_at.desc(), Article.fetched_at.desc())
        )
        # Talk show pieces (Story 14.46) only when the switch in Beheer lets the analysis read them
        if not await reanalyse_on():
            stmt = stmt.where(not_talkshow_clause())
        # A press release as a source (Story 14.56) only with its switch in Beheer
        if not await release_as_source_on():
            stmt = stmt.where(not_release_clause())
        result = await session.execute(stmt)
        articles = list(result.scalars().all())
        return articles

    async def _fetch_copies(self, session: AsyncSession, event_id: int) -> dict[int, CopyInfo]:
        """Zelfde tekst (Story 14.27): per article the text it shares with articles of other
        outlets, as copy detection stored it on the link."""
        stmt = select(EventArticle.article_id, EventArticle.scoring_breakdown).where(
            EventArticle.event_id == event_id
        )
        copies: dict[int, CopyInfo] = {}
        for article_id, breakdown in await session.execute(stmt):
            copy = breakdown.get("copy") if isinstance(breakdown, Mapping) else None
            if not isinstance(copy, Mapping) or copy.get("group") is None:
                continue
            copies[article_id] = CopyInfo(
                group=str(copy["group"]),
                source=copy.get("source"),
                agency=copy.get("agency"),
                likely_agency=copy.get("likely_agency"),
                publisher=copy.get("publisher"),
                share=copy.get("share"),
            )
        return copies

    async def _fetch_press(self, session: AsyncSession, event_id: int) -> dict[int, list[str]]:
        """Citaat uit het persbericht (Story 14.34): per article what stands in a release."""
        stmt = select(EventDocument.title, EventDocument.location, EventDocument.details).where(
            EventDocument.event_id == event_id, EventDocument.source == "persbericht"
        )
        press: dict[int, list[str]] = defaultdict(list)
        for title, location, details in await session.execute(stmt):
            entries = details.get("quoted_by") if isinstance(details, Mapping) else None
            for entry in entries or []:
                if not isinstance(entry, Mapping) or not isinstance(entry.get("article_id"), int):
                    continue
                press[entry["article_id"]].append(_press_line(title, location, entry))
        return dict(press)

    async def _fetch_posts(self, session: AsyncSession, event_id: int) -> list[PostCapsule]:
        """Berichten op X en Bluesky over dit nieuws (Story 14.50), the earliest first."""
        stmt = (
            select(
                EventDocument.source,
                EventDocument.location,
                EventDocument.url,
                EventDocument.published_at,
                EventDocument.details,
            )
            .where(EventDocument.event_id == event_id, EventDocument.source.in_(POST_SOURCES))
            .order_by(EventDocument.published_at, EventDocument.id)
        )
        return _pick_posts(
            _post_capsule(source, location, url, published_at, details)
            for source, location, url, published_at, details in await session.execute(stmt)
        )

    async def _fetch_releases(self, session: AsyncSession, event_id: int) -> list[ReleaseCapsule]:
        """Persberichten over dit nieuws (Story 14.40): the texts of the releases of the news."""
        stmt = (
            select(
                EventDocument.title,
                EventDocument.location,
                EventDocument.url,
                EventDocument.published_at,
                EventDocument.details,
                PressRelease.text,
            )
            .join(PressRelease, PressRelease.url == EventDocument.url)
            .where(EventDocument.event_id == event_id, EventDocument.source == "persbericht")
        )
        # A release that is an article of this news (Story 14.56) is read there, not twice
        sources: set[str] = set()
        if await release_as_source_on():
            sources = {
                url
                for (url,) in await session.execute(
                    select(Article.source_metadata["press_release"]["url"].as_string())
                    .join(EventArticle, EventArticle.article_id == Article.id)
                    .where(EventArticle.event_id == event_id, ~not_release_clause())
                )
                if url
            }
        rows = [row for row in await session.execute(stmt) if row[2] not in sources]
        return _pick_releases(
            ReleaseCapsule(
                title=title,
                sender=location,
                url=url,
                published_at=published_at,
                text=body,
                quoted=bool(details.get("quoted_by")) if isinstance(details, Mapping) else False,
                topic=_float(details.get("topic")) if isinstance(details, Mapping) else 0.0,
            )
            for title, location, url, published_at, details, body in rows
        )

    async def _fetch_documents(
        self, session: AsyncSession, event_id: int, articles: Sequence[Article]
    ) -> list[DocumentCapsule]:
        """Overheidsstukken (Story 14.51): the read texts of the documents tied to this news, the
        one most outlets link to first. (A press release of the news is never one of them: an
        address stands once per news item in event_documents.)"""
        stmt = (
            select(
                EventDocument.source,
                EventDocument.doc_type,
                EventDocument.title,
                EventDocument.location,
                EventDocument.url,
                EventDocument.published_at,
                EventDocument.details,
                DocumentText.text,
                DocumentText.kind,
                DocumentText.sender,
            )
            .join(DocumentText, DocumentText.url == EventDocument.url)
            .where(
                EventDocument.event_id == event_id,
                phase_one_clause(),
                DocumentText.status == STATUS_OK,
            )
        )
        linked: dict[str, set[str]] = defaultdict(set)
        for article in articles:
            metadata = article.source_metadata
            for link in (metadata.get("links") if isinstance(metadata, Mapping) else None) or []:
                if isinstance(link, str) and article.source_name:
                    linked[link].add(article.source_name)
        rows = await session.execute(stmt)
        return _with_passages(
            _pick_documents(_document_capsule(row, linked) for row in rows), articles
        )

    def _build_capsules(
        self,
        articles: Sequence[Article],
        copies: Mapping[int, CopyInfo] | None = None,
        *,
        foreign_on: bool = False,
    ) -> List[ArticleCapsule]:
        """One capsule per article with text. A find of Zoek met AI has no text, only its digest;
        an article without either is left out instead of stopping the analysis of the whole news
        (event 8786 stayed at 5 of 17 articles from 2026-10-08)."""

        capsules: List[ArticleCapsule] = []
        for article in articles:
            # Story 14.57: a foreign article with its text is read as a source when the switch is on
            foreign_text = bool(
                foreign_on
                and article.is_international
                and readable(article.content, self.settings.foreign_min_words)
            )
            body = _article_text(article, foreign_text=foreign_text)
            if not body:
                LOG.warning("prompt_article_without_text", article_id=article.id)
                continue

            spectrum = _coerce_spectrum(article.source_metadata)
            source_type = _coerce_source_type(article.source_metadata)
            summary = _derive_summary(article, body)
            entities = _extract_entities(article)

            capsules.append(
                ArticleCapsule(
                    article_id=article.id,
                    title=article.title,
                    url=article.url,
                    spectrum=spectrum,
                    source_name=article.source_name or "onbekend",
                    source_type=source_type,
                    published_at=article.published_at,
                    fetched_at=article.fetched_at,
                    summary=summary,
                    text=_clip_text(body),
                    body=body,
                    entities=entities,
                    is_international=article.is_international,
                    source_country=article.source_country,
                    foreign_text=foreign_text,
                    language=_metadata_language(article) if foreign_text else None,
                    copy=(copies or {}).get(article.id),
                    links=[_link_line(ref) for ref in _article_link_refs(article)],
                    link_refs=_article_link_refs(article),
                    links_hidden=max(0, len(_all_link_refs(article)) - PROMPT_LINKS_PER_ARTICLE),
                    all_link_refs=_all_link_refs(article),
                    speakers=_table_speakers(article.source_metadata),
                    intro_only=bool((article.source_metadata or {}).get("text_is_intro")),
                )
            )
        if articles and not capsules:
            raise PromptBuilderError(
                "Geen artikel met tekst; voer de verrijkingsstap opnieuw uit voordat je een prompt bouwt"
            )
        return capsules

    def _select_balanced_subset(
        self,
        capsules: Sequence[ArticleCapsule],
        *,
        limit: int,
        foreign_reserve: int = FOREIGN_RESERVE,
    ) -> List[ArticleCapsule]:
        """The articles the LLM reads, at most `limit`, in this order:

        1. the newest article of every Dutch outlet, spread over the spectrum, keeping a few places
           for foreign outlets: an outlet outside the analysis gets no stance, sentence or speakers
           on the event page;
        2. the newest article of every foreign outlet (the prompt gets only its headline);
        3. the other Dutch articles, spread over the spectrum;
        4. the other foreign articles.

        Until 2026-10-06 all foreign articles came first, so eight Google News headlines could push
        every Dutch article out of the prompt. Of one text at more outlets the first is read whole
        and the others bring only their own sentences (``_read_copies_once``).
        """
        newest_first = sorted(capsules, key=lambda c: c.reference_time, reverse=True)
        dutch_firsts, dutch_rest = _split_first_per_source(
            [c for c in newest_first if not c.is_international]
        )
        foreign_firsts, foreign_rest = _split_first_per_source(
            [c for c in newest_first if c.is_international]
        )
        # A foreign outlet with its own text before one with only a headline (Story 14.57)
        foreign_firsts.sort(key=lambda c: not c.foreign_text)
        dutch_firsts = _spread_over_spectrum(dutch_firsts)
        dutch_rest = _spread_over_spectrum(dutch_rest)

        room = max(limit - min(foreign_reserve, len(foreign_firsts)), 1)
        ordered = (
            dutch_firsts[:room] + foreign_firsts + dutch_firsts[room:] + dutch_rest + foreign_rest
        )
        # The longest texts that can take the places: whichever articles do, they fit the room
        longest = sorted((len(c.body) for c in ordered), reverse=True)[:limit]
        level = _text_level(longest, budget=limit * ARTICLE_TEXT_CHAR_LIMIT)
        for capsule in ordered:
            if capsule.body:
                capsule.text = _clip_text(capsule.body, level)
                capsule.clipped = len(capsule.body) > level
            if capsule.intro_only and not capsule.clipped:
                # Only the start of the article: what comes after it is not read (CLIP_NOTE)
                capsule.text = f"{(capsule.text or capsule.body).rstrip()} […]"
                capsule.clipped = True
        selection = _read_copies_once(ordered, limit)

        selection.sort(key=lambda item: item.reference_time, reverse=True)
        LOG.info(
            "article_selection",
            selected=[
                {
                    "article_id": item.article_id,
                    "spectrum": item.spectrum,
                    "is_international": item.is_international,
                    "source_country": item.source_country,
                    "published_at": item.reference_time.isoformat(),
                }
                for item in selection
            ],
            international_count=len([s for s in selection if s.is_international]),
            dutch_count=len([s for s in selection if not s.is_international]),
            same_text=[s.article_id for s in selection if s.copy_lead is not None],
        )
        return selection

    def _format_event_context(
        self,
        event: Event,
        capsules: Sequence[ArticleCapsule],
        *,
        total: int,
    ) -> str:
        times = [capsule.reference_time for capsule in capsules]
        earliest = dutch_clock(min(times)) if times else "onbekend"
        latest = dutch_clock(max(times)) if times else "onbekend"
        distribution = _assemble_distribution(event, capsules)

        # Count international sources
        international_capsules = [c for c in capsules if c.is_international]
        dutch_count = len(capsules) - len(international_capsules)
        international_count = len(international_capsules)
        international_countries = sorted(
            set(c.source_country for c in international_capsules if c.source_country)
        )

        lines = [
            f"- Event ID: {event.id}",
            f"- Titel: {event.title or 'onbekend'}",
            f"- Omschrijving: {event.description or 'n.v.t.'}",
            f"- Periode: {earliest} t/m {latest}",
            f"- Totaal aantal gekoppelde artikelen: {total}",
            f"- Nederlandse bronnen: {dutch_count}",
            f"- Internationale bronnen: {international_count}",
        ]
        if international_countries:
            lines.append(f"- Landen internationale bronnen: {', '.join(international_countries)}")
        for kind, outlets in _copy_groups(capsules):
            lines.append(f"- Zelfde tekst bij {_join_names(outlets)}: {kind}")
        lines.append("- Spectrumverdeling (geselecteerde subset):")
        for spectrum, count in distribution.items():
            lines.append(f"  * {spectrum}: {count}")
        if event.tags:
            tags = ", ".join(event.tags)
            lines.append(f"- Labels: {tags}")
        return "\n".join(lines)

    def _format_article_capsules(self, capsules: Sequence[ArticleCapsule]) -> str:
        numbers = {capsule.article_id: idx for idx, capsule in enumerate(capsules, start=1)}
        blocks: List[str] = []
        for idx, capsule in enumerate(capsules, start=1):
            timeframe = dutch_clock(capsule.reference_time)
            entity_block = ", ".join(capsule.entities[:5]) or "geen expliciete entiteiten"
            # Build source line with optional country for international sources
            source_line = f"   Bron: {capsule.source_name} | Spectrum: {capsule.spectrum} | Type: {capsule.source_type}"
            if capsule.is_international and capsule.source_country:
                source_line += f" | Land: {capsule.source_country} (INTERNATIONAAL)"
            elif capsule.foreign_text:
                source_line += " (INTERNATIONAAL)"
            if capsule.language:
                source_line += f" | Taal: {capsule.language}"
            if capsule.owner:
                source_line += f" | Eigenaar: {capsule.owner}"
            copy_line, text_block = _text_lines(capsule, numbers)
            links_line = _links_block(capsule)
            press_line = "".join(f"   Uit het persbericht: {line}\n" for line in capsule.press)
            speakers = "; ".join(capsule.speakers)
            speakers_line = f"   Sprekers aan tafel: {speakers}\n" if speakers else ""
            block = (
                f"{idx}. {capsule.title}\n"
                f"{source_line}\n"
                f"   Gepubliceerd: {timeframe}\n"
                f"{copy_line}"
                f"   Samenvatting: {capsule.summary}\n"
                f"{text_block}"
                f"{links_line}"
                f"{press_line}"
                f"{speakers_line}"
                f"   Entiteiten: {entity_block}\n"
                f"   URL: {capsule.url}"
            )
            blocks.append(block)
        notes = [
            note
            for note, present in (
                (COPY_NOTE, any(_copy_others(capsule, numbers) for capsule in capsules)),
                (CLIP_NOTE, any(capsule.clipped for capsule in capsules)),
                (LINK_NOTE, any(capsule.links for capsule in capsules)),
                (LINK_READING_NOTE, any(capsule.link_readings for capsule in capsules)),
                (PRESS_NOTE, any(capsule.press for capsule in capsules)),
                (OWNER_NOTE, any(capsule.owner for capsule in capsules)),
                (TALKSHOW_NOTE, any(capsule.source_type == "talkshow" for capsule in capsules)),
                (
                    RELEASE_SOURCE_NOTE,
                    any(capsule.source_type == RELEASE_MEDIA_TYPE for capsule in capsules),
                ),
                (FOREIGN_SOURCE_NOTE, any(capsule.foreign_text for capsule in capsules)),
            )
            if present
        ]
        return "\n\n".join([*notes, *blocks])

    def _trim_prompt(
        self,
        capsules: Sequence[ArticleCapsule],
        context: str,
    ) -> tuple[str, List[ArticleCapsule]]:
        """Trim article capsules until prompt roughly fits the character budget."""

        max_chars = self.settings.llm_prompt_max_characters
        trimmed_capsules = list(capsules)
        blocks = self._format_article_capsules(trimmed_capsules)
        prompt = self.template.replace("{event_context}", context).replace(
            "{article_capsules}", blocks
        )
        if len(prompt) <= max_chars:
            return blocks, trimmed_capsules

        while len(trimmed_capsules) > 1:
            trimmed_capsules.pop()
            blocks = self._format_article_capsules(trimmed_capsules)
            prompt = self.template.replace("{event_context}", context).replace(
                "{article_capsules}", blocks
            )
            if len(prompt) <= max_chars:
                return blocks, trimmed_capsules

        return blocks, trimmed_capsules

    async def _attach_owners(self, capsules: Sequence[ArticleCapsule]) -> None:
        """Eigenaar (services/outlet_owners.py): the owner of each title, when the news is about it."""

        async with self._sessions()() as session:
            owners = await owners_for(session, capsules)
        for capsule in capsules:
            if not capsule.is_international:
                capsule.owner = owners.get(capsule.source_name)

    async def build_factual_prompt_package(
        self,
        event_id: int,
        *,
        max_articles: int | None = None,
    ) -> PromptGenerationResult:
        """Build prompt for phase 1: factual analysis (summary, timeline, clusters, contradictions)."""
        limit = max_articles or self.settings.llm_prompt_article_cap
        if limit <= 0:
            raise PromptBuilderError("Article cap must be positive")
        with_documents = await documents_on()
        foreign_on = await self._foreign_on()

        async with self._sessions()() as session:
            event = await self._fetch_event(session, event_id)
            articles = await self._fetch_articles(session, event_id)
            copies = await self._fetch_copies(session, event_id)
            press = await self._fetch_press(session, event_id)
            releases = await self._fetch_releases(session, event_id)
            posts = await self._fetch_posts(session, event_id)
            documents = (
                await self._fetch_documents(session, event_id, articles) if with_documents else []
            )

        if not articles:
            raise PromptBuilderError(
                f"Event {event_id} has no linked articles; rerun enrichment pipeline first"
            )

        capsules = self._build_capsules(articles, copies, foreign_on=foreign_on)
        _attach_press(capsules, press)
        selected = self._select_balanced_subset(
            capsules,
            limit=limit,
            foreign_reserve=FOREIGN_RESERVE_SOURCE if foreign_on else FOREIGN_RESERVE,
        )
        if not selected:
            raise PromptBuilderError(
                f"Unable to build prompt for event {event_id}: selection yielded no articles"
            )
        _share_link_room(selected)
        links_read = (
            await _attach_link_readings(selected, with_documents=with_documents)
            if await links_on()
            else 0
        )
        if await owners_on():
            await self._attach_owners(selected)

        context_block = self._format_event_context(event, selected, total=len(capsules))
        capsule_block = _with_posts(
            _with_documents(
                _with_releases(self._format_article_capsules(selected), releases),
                documents,
                _first_dutch(articles),
            ),
            posts,
        )

        # Load template from database, fallback to file-based
        template = await _get_prompt_from_db("factual", _FILE_FACTUAL_TEMPLATE)
        if any(capsule.foreign_text for capsule in selected):
            template = with_foreign_rules(template)
        prompt = template
        prompt = prompt.replace("{event_context}", context_block)
        prompt = prompt.replace("{article_capsules}", capsule_block)
        # Story 14.59: how the news came out, one field more (the prompt in the database stays)
        origin_asked = await origin_on()
        if origin_asked:
            prompt = with_origin_block(prompt)

        LOG.info(
            "factual_prompt_built",
            event_id=event_id,
            selected_count=len(selected),
            prompt_length=len(prompt),
            documents=len(documents),
            links_read=links_read,
            foreign_texts=sum(1 for c in selected if c.foreign_text),
        )
        return PromptGenerationResult(
            prompt=prompt,
            prompt_length=len(prompt),
            selected_article_ids=[c.article_id for c in selected],
            selected_count=len(selected),
            total_articles=len(capsules),
            document_urls=[document.url for document in documents],
            foreign_text_ids=[c.article_id for c in selected if c.foreign_text],
            origin_asked=origin_asked,
        )

    async def build_critical_prompt_package(
        self,
        event_id: int,
        factual_summary: str,
        *,
        max_articles: int | None = None,
    ) -> PromptGenerationResult:
        """Build prompt for phase 2: critical analysis (frames, fallacies, authority, media)."""
        limit = max_articles or self.settings.llm_prompt_article_cap
        if limit <= 0:
            raise PromptBuilderError("Article cap must be positive")
        with_documents = await documents_on()
        foreign_on = self._foreign_in_critical and await self._foreign_on()

        async with self._sessions()() as session:
            event = await self._fetch_event(session, event_id)
            articles = await self._fetch_articles(session, event_id)
            copies = await self._fetch_copies(session, event_id)
            press = await self._fetch_press(session, event_id)
            releases = await self._fetch_releases(session, event_id)
            posts = await self._fetch_posts(session, event_id)
            documents = (
                await self._fetch_documents(session, event_id, articles) if with_documents else []
            )

        if not articles:
            raise PromptBuilderError(
                f"Event {event_id} has no linked articles; rerun enrichment pipeline first"
            )

        capsules = self._build_capsules(articles, copies, foreign_on=foreign_on)
        _attach_press(capsules, press)
        selected = self._select_balanced_subset(
            capsules,
            limit=limit,
            foreign_reserve=FOREIGN_RESERVE_SOURCE if foreign_on else FOREIGN_RESERVE,
        )
        if not selected:
            raise PromptBuilderError(
                f"Unable to build prompt for event {event_id}: selection yielded no articles"
            )
        _share_link_room(selected)
        links_read = (
            await _attach_link_readings(selected, with_documents=with_documents)
            if await links_on()
            else 0
        )
        if await owners_on():
            await self._attach_owners(selected)

        context_block = self._format_event_context(event, selected, total=len(capsules))
        capsule_block = _with_posts(
            _with_documents(
                _with_releases(self._format_article_capsules(selected), releases),
                documents,
                _first_dutch(articles),
            ),
            posts,
        )
        if (
            not foreign_on
            and any(capsule.is_international for capsule in selected)
            and await self._foreign_on()
        ):
            capsule_block = f"{FOREIGN_CRITICAL_NOTE}\n\n{capsule_block}"

        # Load template from database, fallback to file-based
        template = await _get_prompt_from_db("critical", _FILE_CRITICAL_TEMPLATE)
        prompt = template
        prompt = prompt.replace("{event_context}", context_block)
        prompt = prompt.replace("{factual_summary}", factual_summary)
        prompt = prompt.replace("{article_capsules}", capsule_block)

        LOG.info(
            "critical_prompt_built",
            event_id=event_id,
            selected_count=len(selected),
            prompt_length=len(prompt),
            links_read=links_read,
        )
        return PromptGenerationResult(
            prompt=prompt,
            prompt_length=len(prompt),
            selected_article_ids=[c.article_id for c in selected],
            selected_count=len(selected),
            total_articles=len(capsules),
            clipped_article_ids=[c.article_id for c in selected if c.clipped],
            reduced_article_ids=[c.article_id for c in selected if c.reduced],
            document_urls=[document.url for document in documents],
        )

    async def build_keyword_extraction_prompt(
        self,
        event_id: int,
    ) -> KeywordPromptResult:
        """Build a lightweight prompt for keyword extraction (pre-international enrichment).

        This prompt only includes event context (title, entities, description) without
        full article content, making it much cheaper to run. Used to extract search
        keywords before fetching international articles.
        """
        async with self._sessions()() as session:
            event = await self._fetch_event(session, event_id)
            headlines = await self._dutch_headlines(session, event_id)
            story = await other_story_news(session, event)

        # Build minimal context for keyword extraction
        context_lines = [
            f"- Event ID: {event.id}",
            f"- Title: {event.title or 'unknown'}",
        ]
        # The headlines say what happened in this item, and the other items of its story what the
        # queries must not find (Story 14.54: with the title and the entities alone, the queries
        # for "Rusland beschuldigt Nederland" searched the company's claim of the day before)
        if headlines:
            quoted = "; ".join(f"'{headline}'" for headline in headlines)
            context_lines.append(f"- Dutch headlines, oldest first: {quoted}")
        if story:
            others = "; ".join(
                (f"{item.first_seen_at:%Y-%m-%d} " if item.first_seen_at else "") + f"'{item.title}'"
                for item in story
            )
            context_lines.append(
                "- Other news items of the same story (other news, each with its own item): "
                + others
            )

        if event.description:
            context_lines.append(f"- Description: {event.description}")

        # Add key entities if available
        if event.centroid_entities:
            entity_strings = []
            for entity in event.centroid_entities[:10]:
                text = entity.get("text", "")
                label = entity.get("label", "")
                if text:
                    entity_strings.append(f"{text} ({label})" if label else text)
            if entity_strings:
                context_lines.append(f"- Key entities: {', '.join(entity_strings)}")

        # Add tags if available
        if event.tags:
            context_lines.append(f"- Tags: {', '.join(event.tags)}")

        context_block = "\n".join(context_lines)

        # Load template from database, fallback to file-based
        template = await _get_prompt_from_db("keyword_extraction", _FILE_KEYWORD_TEMPLATE)
        prompt = template.replace("{event_context}", context_block)

        LOG.info(
            "keyword_extraction_prompt_built",
            event_id=event_id,
            prompt_length=len(prompt),
        )
        return KeywordPromptResult(
            prompt=prompt,
            prompt_length=len(prompt),
            event_id=event_id,
        )


def _metadata_language(article: Article) -> str | None:
    """The language of a foreign article (``source_metadata.language``: its page or its feed)."""

    metadata = article.source_metadata if isinstance(article.source_metadata, Mapping) else {}
    language = metadata.get("language")
    return str(language).strip().lower()[:8] or None if language else None


def with_foreign_rules(template: str) -> str:
    """Story 14.57: the factual prompt with foreign outlets that have their own text in the
    timeline, the angles and the contradictions (``FOREIGN_FACTUAL_RULES``)."""

    missing = []
    for old, new in FOREIGN_FACTUAL_RULES:
        if old in template:
            template = template.replace(old, new)
        else:
            missing.append(old[:60])
    if missing:
        LOG.warning("foreign_rules_not_found", missing=missing)
    return template


def _coerce_spectrum(metadata: Mapping[str, object] | None) -> str:
    spectrum = None
    if metadata and isinstance(metadata, Mapping):
        spectrum = metadata.get("spectrum") or metadata.get("political_spectrum")
    if not spectrum:
        return SPECTRUM_FALLBACK
    return str(spectrum).lower()


def _table_speakers(metadata: Mapping[str, object] | None) -> list[str]:
    """The named speakers of a talk show piece, each once with their role: "Naam (rol)"."""

    piece = metadata.get("talkshow") if isinstance(metadata, Mapping) else None
    quotes = piece.get("quotes") if isinstance(piece, Mapping) else None
    speakers: dict[str, str] = {}
    for quote in quotes if isinstance(quotes, list) else []:
        if not isinstance(quote, Mapping):
            continue
        name = str(quote.get("speaker") or "").strip()
        if not name or name in speakers:
            continue
        role = str(quote.get("role") or "").strip()
        speakers[name] = f"{name} ({role})" if role else name
    return list(speakers.values())


def _coerce_source_type(metadata: Mapping[str, object] | None) -> str:
    if metadata and isinstance(metadata, Mapping):
        source_type = metadata.get("media_type") or metadata.get("type")
        if source_type:
            return str(source_type)
    return "onbekend"


def _article_text(article: Article, *, foreign_text: bool = False) -> str:
    """The article text; for a find of Zoek met AI (stored without text) its Dutch digest.

    Of a foreign article the stored text (Story 14.57) only when it is read as a source
    (``foreign_text``); else what the analysis read before: Google's line or the feed's intro."""

    content = (article.content or "").strip()
    if article.is_international and not foreign_text:
        content = (article.summary or "").strip()
    if content:
        return content
    metadata = article.source_metadata if isinstance(article.source_metadata, Mapping) else {}
    digest = metadata.get("digest")
    if isinstance(digest, Mapping):
        return str(digest.get("nl") or "").strip()
    return ""


def _article_link_refs(article: Article) -> list[dict]:
    """The links the analysis sees of an article: the pages it links to in its text, those of
    public bodies first, at most PROMPT_LINKS_PER_ARTICLE, with the words each stands on."""

    return _all_link_refs(article)[:PROMPT_LINKS_PER_ARTICLE]


def _all_link_refs(article: Article) -> list[dict]:
    """Every link of the article's text, those of public bodies first."""

    metadata = article.source_metadata if isinstance(article.source_metadata, Mapping) else {}
    refs = [
        dict(ref)
        for ref in metadata.get("link_refs") or []
        if isinstance(ref, Mapping) and isinstance(ref.get("url"), str)
    ]
    if not refs:  # stored before 2026-12-10: the pages of other sites only, without words
        refs = [{"url": link} for link in metadata.get("links") or [] if isinstance(link, str)]
    # Stable: within each group the order of the text
    refs.sort(key=lambda ref: public_body(ref["url"]) is None)
    return refs


def _share_link_room(capsules: Sequence[ArticleCapsule]) -> Sequence[ArticleCapsule]:
    """The links each selected article shows: PROMPT_LINKS_TOTAL shared, at least
    PROMPT_LINKS_PER_ARTICLE each."""

    if not capsules:
        return capsules
    cap = max(PROMPT_LINKS_PER_ARTICLE, PROMPT_LINKS_TOTAL // len(capsules))
    for capsule in capsules:
        if not capsule.all_link_refs:
            continue
        capsule.link_refs = capsule.all_link_refs[:cap]
        capsule.links = [_link_line(ref) for ref in capsule.link_refs]
        capsule.links_hidden = max(0, len(capsule.all_link_refs) - cap)
    return capsules


def _links_block(capsule: ArticleCapsule) -> str:
    """'Links in de tekst:' with one line per link and, under a link whose page was read, what
    stands there."""

    if not capsule.links:
        return ""
    lines = ["   Links in de tekst:\n"]
    for index, link in enumerate(capsule.links):
        lines.append(f"    - {link}\n")
        url = capsule.link_refs[index]["url"] if index < len(capsule.link_refs) else None
        reading = capsule.link_readings.get(url) if url else None
        if reading:
            lines.append(f"      ↳ Gelezen: {reading}\n")
    if capsule.links_hidden:
        more = capsule.links_hidden
        lines.append(f"    - (en nog {more} link{'s' if more > 1 else ''} in de tekst, niet getoond)\n")
    return "".join(lines)


async def _attach_link_readings(
    capsules: Sequence[ArticleCapsule], *, with_documents: bool
) -> int:
    """Eén stap doorklikken (link_reading.py): what stands on a few linked pages, under the
    link of the first capsule that has it. Returns how many pages were read."""

    readings = await read_links(
        [(capsule.body, capsule.link_refs) for capsule in capsules if not capsule.is_international],
        with_documents=with_documents,
    )
    placed: set[str] = set()
    for capsule in capsules:
        for ref in capsule.link_refs:
            url = ref["url"]
            if url in readings and url not in placed:
                capsule.link_readings[url] = reading_line(readings[url])
                placed.add(url)
    return len(placed)


def _link_line(ref: Mapping[str, Any]) -> str:
    words = " ".join(str(ref.get("text") or "").split())
    line = f'"{words}" → {ref["url"]}' if words else str(ref["url"])
    return f"{line} (eigen eerder stuk)" if ref.get("own") else line


def _press_line(title: str | None, location: str | None, entry: Mapping[str, Any]) -> str:
    """'persbericht van Ministerie van OCW, "Titel": citaten “…”; 47 % van de eigen tekst'."""

    who = f"persbericht van {location}" if location else "persbericht van de Rijksoverheid"
    head = f'{who}, "{" ".join((title or "").split())[:120]}"'
    parts: list[str] = []
    quotes = [q for q in entry.get("quotes") or [] if isinstance(q, str) and q.strip()]
    if quotes:
        parts.append("citaten " + "; ".join(f"“{q[:PRESS_QUOTE_CHARS]}”" for q in quotes))
    share = entry.get("share")
    if isinstance(share, (int, float)) and share >= 0.05:
        parts.append(f"{round(share * 100)} % van de eigen tekst")
    return f"{head}: {'; '.join(parts)}" if parts else head


@dataclass(slots=True)
class ReleaseCapsule:
    """A press release about the news (Story 14.40)."""

    title: str
    sender: str | None
    url: str
    published_at: datetime | None
    text: str
    # An article of the news quotes it (14.34) / its tf-idf score with the news (14.40)
    quoted: bool = False
    topic: float = 0.0


def _float(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) else 0.0


def _pick_releases(releases: Iterable[ReleaseCapsule]) -> list[ReleaseCapsule]:
    """The quoted ones first, then the best topic score, then the earliest; one per text."""
    far = datetime.max.replace(tzinfo=None)
    ordered = sorted(
        (release for release in releases if release.text.strip()),
        key=lambda r: (
            not r.quoted,
            -r.topic,
            r.published_at.replace(tzinfo=None) if r.published_at else far,
        ),
    )
    picked: list[ReleaseCapsule] = []
    for release in ordered:
        # The same release on rijksoverheid.nl and on the site of the body (NVWA, Defensie)
        if any(release.text[:300] == other.text[:300] for other in picked):
            continue
        picked.append(release)
        if len(picked) == RELEASES_IN_PROMPT:
            break
    return picked


def _format_releases(releases: Sequence[ReleaseCapsule]) -> str:
    """The note and per release its sender, time, title and text (up to RELEASE_TEXT_CHARS)."""
    if not releases:
        return ""
    blocks = [RELEASE_NOTE]
    for release in releases:
        sender = release.sender or "de afzender"
        title = " ".join(release.title.split())
        when = dutch_clock(release.published_at)
        body = _clip_text(" ".join(release.text.split()), RELEASE_TEXT_CHARS)
        blocks.append(
            f'Persbericht van {sender}: "{title}"\n'
            f"   Gepubliceerd: {when}\n"
            f"   Tekst:\n{indent(body, '    ')}\n"
            f"   URL: {release.url}"
        )
    return "\n\n".join(blocks)


def _with_releases(capsule_block: str, releases: Sequence[ReleaseCapsule]) -> str:
    block = _format_releases(releases)
    return f"{capsule_block}\n\n{block}" if block else capsule_block


@dataclass(slots=True)
class DocumentCapsule:
    """A government document tied to the news (Story 14.51)."""

    kind: str
    title: str
    sender: str | None
    url: str
    published_at: datetime | None
    text: str
    # The outlets whose articles link to it / Kamervragen: the outlets whose article it cites
    linked_by: list[str] = field(default_factory=list)
    cites: list[str] = field(default_factory=list)
    # Only the passages about the news stand in ``text`` (a long document)
    clipped: bool = False
    # The site that publishes it, when that is not who wrote it (a letter of a minister on the
    # site of the Tweede Kamer)
    publisher: str | None = None


def _passage_words(text: str) -> set[str]:
    return {
        word
        for word in PASSAGE_WORD.findall(text.lower())
        if len(word) >= 3 and word not in PASSAGE_STOPWORDS and not word.isdigit()
    }


def _name_words(text: str) -> set[str]:
    """The words written with a capital inside a sentence: names, parties, bodies (NPO, COA)."""

    capitals: list[str] = []
    for sentence in re.split(r"(?<=[.!?:])\s+", text):
        capitals.extend(word for word in sentence.split()[1:] if word[:1].isupper())
    return _passage_words(" ".join(capitals))


def news_terms(articles: Sequence[Article]) -> Counter[str]:
    """The words of the news: a word of a headline counts three per Dutch article, a name in its
    text one. Every word of the texts made the common ones win ("schrijft", "zorgen", "komt"),
    and the Ster's revenue stood before the overhead the news was about (2026-12-07)."""

    terms: Counter[str] = Counter()
    for article in articles:
        if article.is_international:
            continue
        terms.update({word: 3 for word in _passage_words(article.title or "")})
        terms.update(_name_words(_article_text(article) or ""))
    return terms


def _passage_chunks(text: str) -> list[str]:
    """The text in pieces of about DOCUMENT_CHUNK_CHARS, without the lines that repeat (the
    letterhead and footer of every page of a letter)."""

    lines = [" ".join(line.split()) for line in text.split("\n")]
    counts = Counter(lines)
    units: list[str] = []
    for line in lines:
        if not line or (counts[line] > 1 and len(line) < 200):
            continue
        if len(line) <= DOCUMENT_CHUNK_CHARS:
            units.append(line)
        else:
            units.extend(s for s in re.split(r"(?<=[.!?;])\s+", line) if s)
    chunks: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + len(unit) + 1 > DOCUMENT_CHUNK_CHARS:
            chunks.append(current)
            current = unit
        else:
            current = f"{current} {unit}" if current else unit
    if current:
        chunks.append(current)
    return [_clip_text(chunk, DOCUMENT_TEXT_CHARS // 2) for chunk in chunks]


def document_passage(
    text: str, terms: Mapping[str, int], limit: int = DOCUMENT_TEXT_CHARS
) -> tuple[str, bool]:
    """The text of a document as the analysis reads it, and whether it is cut. A long document
    gives the pieces that share the most words with the articles, a word that is rare in the
    document weighing more, in the document's order with […] where something is left out; its
    start when no piece shares a word. The start of a Kamerbrief is its letterhead and the plan of
    the letter: the overhead the news was about stood at character 16,383 (2026-12-07)."""

    whole = " ".join(text.split())
    if len(whole) <= limit:
        return whole, False
    chunks = _passage_chunks(text)
    words = [_passage_words(chunk) for chunk in chunks]
    spread = Counter(word for chunk_words in words for word in chunk_words)
    count = len(chunks)
    scores = [
        sum(terms[word] * math.log(count / spread[word]) for word in chunk_words if word in terms)
        for chunk_words in words
    ]
    chosen: set[int] = set()
    used = 0
    for index in sorted(range(count), key=lambda i: -scores[i]):
        if scores[index] <= 0:
            break
        size = len(chunks[index]) + 4
        if used + size <= limit:
            chosen.add(index)
            used += size
    if not chosen:
        return _clip_text(whole, limit), True
    parts: list[str] = []
    previous = -1
    for index in sorted(chosen):
        if index != previous + 1:
            parts.append("[…]")
        parts.append(chunks[index])
        previous = index
    if previous != count - 1:
        parts.append("[…]")
    return " ".join(parts), True


def _with_passages(
    documents: Sequence[DocumentCapsule], articles: Sequence[Article]
) -> list[DocumentCapsule]:
    terms = news_terms(articles)
    for document in documents:
        if document.kind == "Wetsartikel":
            continue  # the article the link names, whole up to the limit
        document.text, document.clipped = document_passage(document.text, terms)
    return list(documents)


def _document_capsule(row: Any, linked: Mapping[str, set[str]]) -> DocumentCapsule:
    details = row.details if isinstance(row.details, Mapping) else {}
    kamervragen = row.source == KAMERVRAGEN_SOURCE
    askers = str(details.get("askers") or "").strip() if kamervragen else ""
    cites = (
        sorted(
            {
                str(cite["outlet"])
                for cite in details.get("cites") or []
                if isinstance(cite, Mapping) and cite.get("outlet")
            }
        )
        if kamervragen
        else []
    )
    writer = row.location if row.location not in PUBLISHERS_ONLY else None
    sender = row.sender or askers or writer
    return DocumentCapsule(
        kind=row.doc_type or row.kind or ("Kamervragen" if kamervragen else "Stuk"),
        title=" ".join((row.title or "").split()),
        sender=sender,
        publisher=None if sender else row.location,
        url=row.url,
        published_at=row.published_at,
        text=row.text or "",
        linked_by=sorted(linked.get(row.url, ())),
        cites=cites,
    )


def _pick_documents(documents: Iterable[DocumentCapsule]) -> list[DocumentCapsule]:
    """The one most outlets link to first, then Kamervragen, then the newest; one per text."""

    def order(document: DocumentCapsule) -> tuple[int, bool, float]:
        stamp = document.published_at.timestamp() if document.published_at else 0.0
        return (-len(document.linked_by), document.kind != "Kamervragen", -stamp)

    picked: list[DocumentCapsule] = []
    for document in sorted((d for d in documents if d.text.strip()), key=order):
        if any(document.text[:300] == other.text[:300] for other in picked):
            continue
        picked.append(document)
        if len(picked) == DOCUMENTS_IN_PROMPT:
            break
    return picked


def _first_dutch(articles: Sequence[Article]) -> datetime | None:
    """When the first Dutch article of the news came out."""
    times = [a.published_at for a in articles if a.published_at and not a.is_international]
    return min(times, key=lambda t: t.replace(tzinfo=None)) if times else None


def dutch_clock(moment: datetime | None) -> str:
    """A time as the reader's clock gives it, with its offset ("2026-11-16T16:06+01:00").

    The database stores UTC and ``isoformat()`` wrote it so: the analysis then named a press release
    of 16:06 "om 15:06" (Story 14.59, item 11682). A naive time is taken as UTC.
    """

    if moment is None:
        return "onbekend"
    aware = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    return aware.astimezone(DUTCH_TIME).isoformat(timespec="minutes")


def _dutch_day(moment: datetime) -> date:
    """The day in the Netherlands: a Kamerbrief of 16 November is stored as 15 November 23:00
    UTC, and the analysis wrote that the Kamer dated it a day before the article said
    (2026-12-07)."""

    aware = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    return aware.astimezone(DUTCH_TIME).date()


def _day_side(published_at: datetime, first: datetime | None) -> str:
    if first is None:
        return ""
    day, first_day = _dutch_day(published_at), _dutch_day(first)
    if day < first_day:
        return " (vóór het eerste artikel)"
    if day > first_day:
        return " (na het eerste artikel)"
    return " (op de dag van het eerste artikel)"


def _format_documents(documents: Sequence[DocumentCapsule], first: datetime | None) -> str:
    """The note and per document what it is, who wrote it, its date, who links to it, its text."""
    if not documents:
        return ""
    blocks = [DOCUMENT_NOTE]
    for document in documents:
        if document.kind == "Wetsartikel":
            head = f'Wetsartikel uit "{document.title}"'
        elif document.sender:
            head = f'{document.kind} van {document.sender}: "{document.title}"'
        else:
            head = f'{document.kind}: "{document.title}"'
        when = (
            _dutch_day(document.published_at).isoformat() + _day_side(document.published_at, first)
            if document.published_at
            else "onbekend"
        )
        lines = [head, f"   Datum: {when}"]
        if document.publisher and document.kind != "Wetsartikel":
            lines.append(f"   Gepubliceerd door: {document.publisher}")
        if document.linked_by:
            lines.append(f"   Gelinkt door: {', '.join(document.linked_by)}")
        if document.cites:
            lines.append(f"   Noemt het artikel van: {', '.join(document.cites)}")
        text = " ".join(document.text.split())
        body = _clip_text(text, DOCUMENT_TEXT_CHARS)
        clipped = document.clipped or body != text
        lines.append(f"   Tekst{' (ingekort)' if clipped else ''}:\n{indent(body, '    ')}")
        lines.append(f"   URL: {document.url}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _with_documents(
    capsule_block: str, documents: Sequence[DocumentCapsule], first: datetime | None
) -> str:
    block = _format_documents(documents, first)
    return f"{capsule_block}\n\n{block}" if block else capsule_block


@dataclass(slots=True)
class PostCapsule:
    """A post on X or Bluesky about the news (Story 14.50)."""

    platform: str
    name: str
    handle: str
    url: str
    published_at: datetime | None
    text: str
    bio: str | None = None
    clipped: bool = False
    # The post it reacts to: (writer, text)
    quoted: tuple[str, str] | None = None


def _post_capsule(
    source: str, location: str | None, url: str, published_at: datetime | None, details: Any
) -> PostCapsule:
    body = details.get("post") if isinstance(details, Mapping) else None
    body = body if isinstance(body, Mapping) else {}
    quoted = body.get("quoted") if isinstance(body.get("quoted"), Mapping) else None
    return PostCapsule(
        platform=PLATFORM_NAMES.get(source, source),
        name=str(body.get("name") or location or "").strip(),
        handle=str(body.get("handle") or "").strip(),
        url=url,
        published_at=published_at,
        text=str(body.get("text") or "").strip(),
        bio=str(body.get("bio")).strip() if body.get("bio") else None,
        clipped=bool(body.get("clipped")),
        quoted=(
            (str(quoted.get("name") or ""), str(quoted.get("text") or ""))
            if quoted and quoted.get("text")
            else None
        ),
    )


def _pick_posts(posts: Iterable[PostCapsule]) -> list[PostCapsule]:
    """Posts with a text and a writer, at most POSTS_IN_PROMPT."""
    return [post for post in posts if post.text and post.name][:POSTS_IN_PROMPT]


def _format_posts(posts: Sequence[PostCapsule]) -> str:
    """The note and per post its writer, what the account says of itself, time and text."""
    if not posts:
        return ""
    blocks = [POST_NOTE]
    for post in posts:
        who = f"{post.name} (@{post.handle})" if post.handle else post.name
        when = dutch_clock(post.published_at)
        body = _clip_text(post.text, POST_TEXT_CHARS)
        cut = post.clipped or len(body) < len(post.text)
        lines = [f"Bericht op {post.platform} van {who}"]
        if post.bio:
            lines.append(f'   Profiel: "{" ".join(post.bio.split())}"')
        lines.append(f"   Geplaatst: {when}")
        if post.quoted:
            lines.append(f'   Reageert op {post.quoted[0] or "een ander"}: "{post.quoted[1]}"')
        lines.append(f"   Tekst{' (ingekort)' if cut else ''}:\n{indent(body, '    ')}")
        lines.append(f"   URL: {post.url}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _with_posts(capsule_block: str, posts: Sequence[PostCapsule]) -> str:
    block = _format_posts(posts)
    return f"{capsule_block}\n\n{block}" if block else capsule_block


def _attach_press(capsules: Sequence[ArticleCapsule], press: Mapping[int, list[str]]) -> None:
    for capsule in capsules:
        capsule.press = list(press.get(capsule.article_id, []))


def _text_level(
    lengths: Sequence[int],
    *,
    budget: int,
    floor: int = ARTICLE_TEXT_CHAR_LIMIT,
    ceiling: int = ARTICLE_TEXT_MAX_CHARS,
) -> int:
    """How long a text may be so that texts of these lengths fit ``budget`` together.

    Short texts take what they need, the long ones share the rest equally: three articles of
    1,500, 3,300 and 5,400 characters are read whole, sixteen long ones 4,000 each. Never under
    ``floor`` (what every article gets) or over ``ceiling``.
    """
    remaining = budget
    for position, length in enumerate(sorted(lengths)):
        share = remaining // (len(lengths) - position)
        if length > share:
            return max(floor, min(ceiling, share))
        remaining -= length
    return ceiling


def _clip_text(text: str, limit: int = ARTICLE_TEXT_CHAR_LIMIT) -> str:
    """At most ``limit`` characters, ending at a sentence or paragraph end when one is near."""

    if len(text) <= limit:
        return text
    head = text[:limit]
    end = max(head.rfind(". "), head.rfind("! "), head.rfind("? "), head.rfind("\n"))
    if end >= limit // 2:
        head = head[: end + 1]
    return head.rstrip() + " […]"


def _derive_summary(article: Article, body: str) -> str:
    summary = article.summary or ""
    if summary:
        return shorten(summary.strip(), width=DEFAULT_SUMMARY_CHAR_LIMIT, placeholder="...")
    sentences = _split_sentences(body)
    if not sentences:
        return shorten(body, width=DEFAULT_SUMMARY_CHAR_LIMIT, placeholder="...")
    return shorten(sentences[0], width=DEFAULT_SUMMARY_CHAR_LIMIT, placeholder="...")


def _extract_entities(article: Article) -> List[str]:
    raw = article.entities or []
    entities: List[str] = []
    for entity in raw:
        if not isinstance(entity, Mapping):
            continue
        text = str(entity.get("text") or entity.get("name") or "").strip()
        label = str(entity.get("label") or entity.get("type") or "").strip()
        if not text:
            continue
        descriptor = text if not label else f"{text} ({label})"
        if descriptor not in entities:
            entities.append(descriptor)
    return entities


def _split_sentences(text: str) -> List[str]:
    clean = text.strip()
    if not clean:
        return []
    parts = SENTENCE_PATTERN.split(clean)
    sentences = [part.strip() for part in parts if part.strip()]
    if not sentences:
        sentences = [clean]
    return sentences


def _sentences(text: str) -> list[str]:
    """The sentences of a text that have words (not the "[…]" of a clipped text)."""
    return [sentence for sentence in _split_sentences(text) if TOKEN.search(sentence.lower())]


def _words(text: str) -> int:
    return len(TOKEN.findall(text.lower()))


class _Seen:
    """Text in the prompt, to tell whether a sentence of another article is in it already: most of
    its runs of NGRAM words, or the whole of a shorter sentence."""

    __slots__ = ("grams", "words")

    def __init__(self, text: str = "") -> None:
        self.grams: set[str] = set()
        self.words = " "
        self.add(text)

    def add(self, text: str) -> None:
        tokens = TOKEN.findall(text.lower())
        self.grams.update(" ".join(tokens[i : i + NGRAM]) for i in range(len(tokens) - NGRAM + 1))
        self.words += " ".join(tokens) + " "

    def has(self, sentence: str) -> bool:
        tokens = TOKEN.findall(sentence.lower())
        if len(tokens) < NGRAM:
            return f" {' '.join(tokens)} " in self.words
        grams = [" ".join(tokens[i : i + NGRAM]) for i in range(len(tokens) - NGRAM + 1)]
        return sum(gram in self.grams for gram in grams) >= SEEN_SENTENCE_SHARE * len(grams)


def _read_copies_once(ordered: Sequence[ArticleCapsule], limit: int) -> list[ArticleCapsule]:
    """The articles the analysis reads, in the given order, on at most ``limit`` places.

    Zelfde tekst (Story 14.27): of a text that more outlets bring, the first article in the order
    is read whole. One after it brings only its sentences that are not in the prompt yet (from its
    whole text), and takes a place only with ``OWN_TEXT_MIN_WORDS`` of them: an ANP copy without
    anything of its own is one line, and the places go to other voices. The first article then
    shows which of its sentences the others have (the shared text) and which are its own. A copy
    never takes a place that another article had without this: the first is where it was.
    """
    selection: list[ArticleCapsule] = []
    places = 0
    leads: dict[str, ArticleCapsule] = {}
    seen: dict[str, _Seen] = {}
    for capsule in ordered:
        group = capsule.copy.group if capsule.copy else None
        lead = leads.get(group) if group is not None else None
        if lead is None:
            if places < limit:
                selection.append(capsule)
                places += 1
                if group is not None:
                    leads[group] = capsule
                    seen[group] = _Seen(capsule.text)
            continue
        sentences = _sentences(capsule.body or capsule.text)
        own = [s for s in sentences if not seen[group].has(s)]
        # Nothing in the prompt yet (a passage after the clipped text of the first): read it whole
        reduced = len(own) < len(sentences)
        own_text = _clip_text(" ".join(own)) if reduced else capsule.text
        if not reduced or _words(own_text) >= OWN_TEXT_MIN_WORDS:
            if places >= limit:
                continue
            places += 1
        capsule.copy_lead = lead
        capsule.reduced = reduced
        capsule.own_text = own_text if reduced else ""
        seen[group].add(own_text)
        lead.copy_members.append(capsule)
        selection.append(capsule)
    for lead in leads.values():
        if not lead.copy_members:
            continue
        others = _Seen(" ".join(member.body or member.text for member in lead.copy_members))
        sentences = _sentences(lead.text)
        lead.shared_text = " ".join(s for s in sentences if others.has(s))
        lead.own_text = " ".join(s for s in sentences if not others.has(s))
    return selection


def _copy_others(capsule: ArticleCapsule, numbers: Mapping[int, int]) -> list[ArticleCapsule]:
    """The articles in the prompt with the same text as this one (none when it is alone there)."""
    lead = capsule.copy_lead or capsule
    present = [c for c in (lead, *lead.copy_members) if c.article_id in numbers]
    if lead.article_id not in numbers or len(present) < 2:
        return []
    return [c for c in present if c is not capsule]


def _text_lines(capsule: ArticleCapsule, numbers: Mapping[int, int]) -> tuple[str, str]:
    """The "Zelfde tekst als" line and the text of an article: the shared text at the first article
    of a group, else only what the outlet adds; a plain text for one alone in the prompt."""
    head = "Tekst (ingekort)" if capsule.clipped else "Tekst"
    plain = f"   {head}:\n{indent(capsule.text or capsule.summary, '    ')}\n"
    others = _copy_others(capsule, numbers)
    if not others or capsule.copy is None:
        return "", plain
    names = _join_names([f"{c.source_name} (artikel {numbers[c.article_id]})" for c in others])
    # A liveblog has the text among much of its own (the event page: "bevat deze tekst")
    within = capsule.copy.share is not None and capsule.copy.share < 0.25
    line = (
        f"   Zelfde tekst als {names}: {capsule.copy.kind}"
        f"{', die dit artikel naast veel eigen tekst bevat' if within else ''}\n"
    )
    if capsule.copy_lead is None:
        if not capsule.shared_text:
            return line, plain
        outlets = _join_names(_unique(c.source_name for c in others))
        text = f"   Tekst die ook bij {outlets} staat:\n{indent(capsule.shared_text, '    ')}\n"
        if capsule.own_text:
            own = indent(capsule.own_text, "    ")
            text += f"   Eigen tekst van {capsule.source_name}:\n{own}\n"
        return line, text
    lead = numbers[capsule.copy_lead.article_id]
    if not capsule.reduced:
        return line, plain
    if capsule.own_text:
        return line, (
            f"   Eigen tekst van {capsule.source_name} (de rest staat bij artikel {lead}):\n"
            f"{indent(capsule.own_text, '    ')}\n"
        )
    return line, f"   Tekst: dezelfde als bij artikel {lead}, zonder eigen zinnen\n"


def _copy_groups(capsules: Sequence[ArticleCapsule]) -> list[tuple[str, list[str]]]:
    """Per text that more outlets in the selection bring: what it is, and those outlets."""
    numbers = {capsule.article_id: idx for idx, capsule in enumerate(capsules, start=1)}
    groups: list[tuple[str, list[str]]] = []
    for capsule in capsules:
        if capsule.copy is None or capsule.copy_lead is not None or not capsule.copy_members:
            continue
        outlets = _unique(c.source_name for c in (capsule, *_copy_others(capsule, numbers)))
        if len(outlets) >= 2:
            groups.append((capsule.copy.kind, outlets))
    return groups


def _unique(names: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(names))


def _join_names(names: Sequence[str]) -> str:
    """Names in a sentence: A; A en B; A, B en C."""
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} en {names[-1]}"


def _split_first_per_source(
    capsules: Sequence[ArticleCapsule],
) -> tuple[List[ArticleCapsule], List[ArticleCapsule]]:
    """The first article of every source and the others, both in the given order."""
    seen: set[str] = set()
    firsts: List[ArticleCapsule] = []
    rest: List[ArticleCapsule] = []
    for capsule in capsules:
        if capsule.source_name in seen:
            rest.append(capsule)
        else:
            seen.add(capsule.source_name)
            firsts.append(capsule)
    return firsts, rest


def _spread_over_spectrum(capsules: Sequence[ArticleCapsule]) -> List[ArticleCapsule]:
    """Round robin over the spectra, newest first within each: no side fills the prompt alone."""
    grouped = dict(_group_by_spectrum(capsules))
    ordered: List[ArticleCapsule] = []
    while grouped:
        for spectrum in _order_spectra(grouped):
            queue = grouped[spectrum]
            ordered.append(queue.popleft())
            if not queue:
                del grouped[spectrum]
    return ordered


def _group_by_spectrum(capsules: Sequence[ArticleCapsule]) -> Mapping[str, deque[ArticleCapsule]]:
    grouped: dict[str, deque[ArticleCapsule]] = defaultdict(deque)
    for capsule in capsules:
        grouped[capsule.spectrum].append(capsule)
    for queue in grouped.values():
        ordered = sorted(queue, key=lambda item: item.reference_time, reverse=True)
        queue.clear()
        queue.extend(ordered)
    return grouped


def _order_spectra(grouped: Mapping[str, deque[ArticleCapsule]]) -> List[str]:
    if not grouped:
        return []
    ordering = sorted(
        grouped.keys(),
        key=lambda spectrum: (
            grouped[spectrum][0].reference_time if grouped[spectrum] else datetime.min
        ),
        reverse=True,
    )
    return ordering


def _assemble_distribution(event: Event, capsules: Sequence[ArticleCapsule]) -> Mapping[str, int]:
    distribution: dict[str, int] = {}
    if event.spectrum_distribution and isinstance(event.spectrum_distribution, Mapping):
        distribution.update({str(k): int(v) for k, v in event.spectrum_distribution.items()})
    for capsule in capsules:
        distribution[capsule.spectrum] = distribution.get(capsule.spectrum, 0) + 1
    return distribution


__all__ = ["KeywordPromptResult", "PromptBuilder", "PromptBuilderError", "PromptGenerationResult"]
