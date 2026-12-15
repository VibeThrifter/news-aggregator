"""Pydantic schemas for LLM insight payloads."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

# "internationaal": a foreign outlet read as a source (Story 14.57); it has no Dutch spectrum
SpectrumLabel = Literal[
    "mainstream", "links", "rechts", "alternatief", "overheid", "sociale_media", "internationaal"
]
ClaimPresentation = Literal["feit", "advies", "mening", "voorspelling"]

# The LLM sometimes escapes its JSON twice: the summary then holds a backslash + n and a
# backslash + quote instead of a line break and a quote, so title, headings and text run
# together (Claude Code, since 2026-10-05)
_LITERAL_ESCAPE = re.compile(r'\\([nrt"])')
_LITERAL_ESCAPE_VALUES = {"n": "\n", "r": "", "t": " ", '"': '"'}


def unescape_literal_escapes(text: str) -> str:
    """Turn literal escape sequences (backslash + n, r, t or quote) back into the characters."""
    return _LITERAL_ESCAPE.sub(lambda m: _LITERAL_ESCAPE_VALUES[m.group(1)], text)


# A Google News query of the keyword step (Story 14.54 D, 2026-12-08): a few words, never a
# sentence. All English keywords in one query found nothing for the Crimean bridge in Ukraine or
# Russia; "Кримський міст атака" found 100
SEARCH_QUERY_MAX_CHARS = 60
WORLD_QUERY_LANGUAGES = ("en", "de", "fr")


def short_search_query(value: object) -> str | None:
    """Single spaces, at most ``SEARCH_QUERY_MAX_CHARS`` characters (cut after a whole word);
    empty or not a string = None."""

    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if len(text) > SEARCH_QUERY_MAX_CHARS:
        cut = text[: SEARCH_QUERY_MAX_CHARS + 1]
        text = cut.rsplit(" ", 1)[0] if " " in cut else text[:SEARCH_QUERY_MAX_CHARS]
    return text.strip() or None


def clean_world_queries(value: object) -> dict[str, str]:
    """Language → query for the world press: only en, de and fr, short, empty ones dropped."""

    if not isinstance(value, dict):
        return {}
    kept: dict[str, str] = {}
    for key, query in value.items():
        language = str(key).strip().lower()
        text = short_search_query(query)
        if language in WORLD_QUERY_LANGUAGES and text:
            kept[language] = text
    return kept


class InvolvedCountry(BaseModel):
    """A country involved in the news event, detected by LLM analysis."""

    iso_code: str = Field(
        ...,
        min_length=2,
        max_length=2,
        description="ISO 3166-1 alpha-2 country code (e.g., 'US', 'IL', 'RU')"
    )
    name: str = Field(..., min_length=1, description="Full country name in English")
    relevance: str = Field(
        ...,
        min_length=1,
        description="Brief explanation of how this country is involved"
    )
    # Only the keyword step asks for it (Story 14.54 D); the factual payload leaves it out
    search_query: str | None = Field(
        default=None,
        description="2-4 words in the main language and script of that country, as its media "
        "name this news",
    )

    @field_validator("search_query", mode="before")
    @classmethod
    def tidy_search_query(cls, value: object) -> str | None:
        return short_search_query(value)


class InsightTimelineItem(BaseModel):
    time: str = Field(..., description="Event moment: year (1934), date (2025-12-28), or ISO-8601 datetime")
    headline: str = Field(..., min_length=1)
    sources: list[HttpUrl] = Field(default_factory=list)
    spectrum: SpectrumLabel


class InsightClusterSource(BaseModel):
    title: str = Field(..., min_length=1)
    url: HttpUrl
    spectrum: str = Field(..., min_length=1)
    stance: str = Field(default="", description="Short stance description")


class InsightCluster(BaseModel):
    label: str = Field(..., min_length=1)
    spectrum: SpectrumLabel
    source_types: list[str] = Field(default_factory=list)
    summary: str = Field(..., min_length=1)
    characteristics: list[str] = Field(default_factory=list)
    sources: list[InsightClusterSource] = Field(default_factory=list)


class InsightContradictionClaim(BaseModel):
    summary: str = Field(..., min_length=1)
    sources: list[HttpUrl] = Field(default_factory=list)
    spectrum: str = Field(..., min_length=1)


class InsightContradiction(BaseModel):
    topic: str = Field(..., min_length=1)
    claim_a: InsightContradictionClaim
    claim_b: InsightContradictionClaim
    verification: Literal["onbevestigd", "bevestigd", "tegengesproken"]


class InsightFallacy(BaseModel):
    type: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    sources: list[HttpUrl] = Field(default_factory=list)
    spectrum: str = Field(..., min_length=1)


FrameAttribution = Literal["eigen_framing", "geciteerd"]


class InsightFrame(BaseModel):
    """Represents a framing technique used in news coverage (academic/NLP frames)."""

    frame_type: str = Field(
        ...,
        min_length=1,
        description="Frame type from: conflict, human_interest, economisch, moraliteit, verantwoordelijkheid, veiligheid, metafoor, eufemisme, hyperbool, strategisch"
    )
    technique: str = Field(
        default="",
        description="Specific technique used (e.g., the exact metaphor, euphemism, or strategic word choice)"
    )
    description: str = Field(..., min_length=1, description="How this frame/technique is applied and its effect on the reader")
    sources: list[HttpUrl] = Field(default_factory=list, description="Articles using this frame - ONLY sources that use this framing themselves, not sources that quote others using it")
    spectrum: str = Field(..., min_length=1, description="Media spectrum of sources using this frame")
    attribution: FrameAttribution | None = Field(
        default=None,
        description="eigen_framing = media outlet uses this framing itself; geciteerd = media is reporting what others say"
    )


class CoverageGap(BaseModel):
    """Represents an underrepresented perspective or missing context in news coverage."""

    perspective: str = Field(..., min_length=1, description="Name/label of the missing perspective")
    description: str = Field(..., min_length=1, description="Explanation of what viewpoint or context is missing")
    relevance: str = Field(..., min_length=1, description="Why this perspective matters for understanding the event")
    potential_sources: list[str] = Field(default_factory=list, description="Types of sources that might provide this perspective")
    kind: Literal["stem", "context"] | None = Field(
        default=None,
        description="stem = a voice that does not get the word; context = facts or background that are missing",
    )

    @field_validator("kind", mode="before")
    @classmethod
    def _normalize_kind(cls, value: object) -> str | None:
        """Anything but a clear stem or context leaves the kind open (the app then reads the label)."""
        text = str(value or "").strip().lower()
        if text.startswith(("stem", "voice")):
            return "stem"
        if text.startswith("context"):
            return "context"
        return None


# === NIEUWE KRITISCHE ANALYSE SECTIES ===


class UnsubstantiatedClaim(BaseModel):
    """Een claim die als feit wordt gepresenteerd zonder adequate onderbouwing."""

    claim: str = Field(..., min_length=1, description="De letterlijke claim uit het artikel")
    presented_as: str = Field(..., description="Hoe de claim wordt gepresenteerd: feit, advies, mening, voorspelling")
    source_in_article: str = Field(..., min_length=1, description="Wie maakt deze claim in het artikel")
    article_url: HttpUrl | None = Field(default=None, description="URL van het artikel waarin deze claim voorkomt")
    evidence_provided: str = Field(..., description="Welk bewijs wordt aangedragen (of 'geen')")
    missing_context: list[str] = Field(default_factory=list, description="Welke context ontbreekt")
    critical_questions: list[str] = Field(default_factory=list, description="Vragen die een kritische journalist zou stellen")


class AuthorityAnalysis(BaseModel):
    """Kritische analyse van een geciteerde autoriteit."""

    authority: str = Field(..., min_length=1, description="Naam van de autoriteit/organisatie")
    authority_type: str = Field(..., description="Beschrijf accuraat - vermijd generieke labels")
    article_url: HttpUrl | None = Field(default=None, description="URL van het artikel waarin deze autoriteit wordt geciteerd")
    speaks: str = Field(
        default="",
        description="ja: het artikel laat haar zelf aan het woord (citaat, of wat zij zegt of "
        "bevestigt); nee: zij wordt alleen genoemd of besproken. Leeg voor 2026-11-17",
    )
    claimed_expertise: str = Field(..., min_length=1, description="Op welk terrein claimen zij expertise")
    actual_role: str = Field(default="", description="Wat doen/zijn ze daadwerkelijk")
    scope_creep: str = Field(default="", description="Adviseert buiten mandaat? Bijv. gezondheidsexpert over economie")
    composition_question: str = Field(default="", description="Voor adviesorganen: wie benoemt leden? Welke achtergronden en standpunten zijn vertegenwoordigd? Is er ideologische diversiteit?")
    funding_sources: str = Field(default="", description="Wie financiert dit instituut/deze expert?")
    track_record: str = Field(default="", description="Eerdere uitspraken/adviezen en hoe die uitpakten")
    potential_interests: list[str] = Field(default_factory=list, description="Financiële, politieke, reputationele belangen")
    independence_check: str = Field(default="", description="Onafhankelijk van wie? Gefinancierd door wie?")
    critical_questions: list[str] = Field(default_factory=list, description="Sceptische vragen bij deze autoriteit")

    @model_validator(mode="before")
    @classmethod
    def convert_nulls_to_empty_strings(cls, data: dict) -> dict:
        """Convert null values to empty strings for optional string fields."""
        if isinstance(data, dict):
            nullable_fields = [
                "actual_role", "scope_creep", "composition_question",
                "funding_sources", "track_record", "independence_check", "speaks"
            ]
            for field in nullable_fields:
                if field in data and data[field] is None:
                    data[field] = ""
            # "ja: Trouw citeert hem uitgebreid" -> "ja" (the model adds its reason)
            speaks = str(data.get("speaks") or "").strip().lower()
            data["speaks"] = "nee" if speaks.startswith("nee") else "ja" if speaks.startswith("ja") else ""
        return data


class MediaAnalysis(BaseModel):
    """Kritische analyse van de berichtgeving zelf."""

    source: str = Field(..., min_length=1, description="Naam van het medium")
    article_url: HttpUrl | None = Field(default=None, description="URL van het specifieke artikel dat wordt geanalyseerd")
    tone: str = Field(..., min_length=1, description="Toon: feitelijk, kritisch, sensationeel, alarmerend, geruststellend, activistisch")
    sourcing_pattern: str = Field(default="", description="Wie citeren ze? Wie niet?")
    questions_not_asked: list[str] = Field(default_factory=list, description="Belangrijke vragen die de journalist niet stelde")
    perspectives_omitted: list[str] = Field(default_factory=list, description="Weggelaten perspectieven")
    framing_by_omission: str = Field(default="", description="Hoe weglating de framing beïnvloedt")
    copy_paste_score: str = Field(default="", description="Mate van kopie van persberichten/andere media (hoog/middel/laag)")
    anonymous_source_count: int = Field(default=0, description="Aantal anonieme bronnen in dit artikel")
    narrative_alignment: str = Field(default="", description="Past dit bij een bepaald narratief of agenda?")
    what_if_wrong: str = Field(default="", description="Wat zijn de gevolgen als hun framing fout is?")

    @model_validator(mode="before")
    @classmethod
    def convert_nulls_to_empty_strings(cls, data: dict) -> dict:
        """Convert null values to empty strings for optional string fields."""
        if isinstance(data, dict):
            nullable_fields = [
                "sourcing_pattern", "framing_by_omission", "copy_paste_score",
                "narrative_alignment", "what_if_wrong"
            ]
            for field in nullable_fields:
                if field in data and data[field] is None:
                    data[field] = ""
            # Handle anonymous_source_count being null
            if "anonymous_source_count" in data and data["anonymous_source_count"] is None:
                data["anonymous_source_count"] = 0
        return data


def _blank_strings(data: object, fields: tuple[str, ...]) -> object:
    """null -> "" and strip, for the string fields of a maatstaven item."""
    if isinstance(data, dict):
        for name in fields:
            value = data.get(name)
            data[name] = "" if value is None else str(value).strip()
    return data


class StandardsHearing(BaseModel):
    """Wederhoor (Leidraad B.3, Story 14.44): an accusation against a named party and whether the
    article lets that party answer. The sentences come first, the verdict last (reason before
    verdict: with the verdict alone Haiku judged 24 of 50 same-news pairs right, reason first 49)."""

    zin: str = Field(default="", description="De zin uit het artikel met de beschuldiging, letterlijk")
    wie: str = Field(default="", description="Wie wordt beschuldigd")
    door: str = Field(default="", description="Wie beschuldigt")
    reactie_zin: str = Field(default="", description="De zin met de reactie, weigering of 'niet bereikbaar', letterlijk; leeg als die er niet is")
    reactie: str = Field(default="", description="ja|weigert|niet_bereikbaar|nee")

    @model_validator(mode="before")
    @classmethod
    def blank_nulls(cls, data: object) -> object:
        return _blank_strings(data, ("zin", "wie", "door", "reactie_zin", "reactie"))


class StandardsOpinion(BaseModel):
    """Feit en mening (Leidraad C, Story 14.44): a judgement in the journalist's own voice."""

    zin: str = Field(default="", description="De zin uit het artikel, letterlijk")
    oordeel: str = Field(default="", description="Het oordelende woord of de oordelende woorden")

    @model_validator(mode="before")
    @classmethod
    def blank_nulls(cls, data: object) -> object:
        return _blank_strings(data, ("zin", "oordeel"))


class ArticleStandards(BaseModel):
    """Journalistieke maatstaven of one article (Story 14.44): what its text shows against the
    Leidraad of the Raad voor de Journalistiek. Only articles with something to say; the backend
    keeps only findings whose sentences stand in the article (``services/standards.py``)."""

    article_url: str = Field(default="", description="Exacte URL van het artikel")
    soort: str = Field(default="nieuws", description="nieuws|opinie|verslag")
    wederhoor: list[StandardsHearing] = Field(default_factory=list)
    mening_eigen_stem: list[StandardsOpinion] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def blank_nulls(cls, data: object) -> object:
        if isinstance(data, dict):
            data = _blank_strings(data, ("article_url", "soort"))
            for name in ("wederhoor", "mening_eigen_stem"):
                if not isinstance(data.get(name), list):
                    data[name] = []
        return data


class ScientificPlurality(BaseModel):
    """Analyse van wetenschappelijke pluraliteit bij claims met wetenschappelijke onderbouwing."""

    topic: str = Field(..., min_length=1, description="Het wetenschappelijke onderwerp")
    presented_view: str = Field(..., min_length=1, description="De gepresenteerde wetenschappelijke visie")
    alternative_views_mentioned: bool = Field(..., description="Worden alternatieve visies genoemd?")
    known_debates: list[str] = Field(default_factory=list, description="Bekende wetenschappelijke debatten over dit onderwerp")
    notable_dissenters: str = Field(default="", description="Bekende wetenschappers met afwijkende mening")
    assessment: str = Field(..., min_length=1, description="Beoordeling van de pluraliteit in de berichtgeving")

    @model_validator(mode="before")
    @classmethod
    def convert_nulls(cls, data: dict) -> dict:
        """Convert null values to appropriate defaults."""
        if isinstance(data, dict):
            if "notable_dissenters" in data and data["notable_dissenters"] is None:
                data["notable_dissenters"] = ""
        return data


class StatisticalIssue(BaseModel):
    """Een misleidende of onjuist gepresenteerde statistiek."""

    claim: str = Field(..., min_length=1, description="De statistische claim uit het artikel")
    article_url: HttpUrl | None = Field(default=None, description="URL van het artikel met deze statistiek")
    issue: str = Field(..., min_length=1, description="Wat er misleidend aan is")
    better_framing: str = Field(default="", description="Hoe het beter gepresenteerd zou kunnen worden")

    @model_validator(mode="before")
    @classmethod
    def convert_nulls(cls, data: dict) -> dict:
        """Convert null values to appropriate defaults."""
        if isinstance(data, dict):
            if "better_framing" in data and data["better_framing"] is None:
                data["better_framing"] = ""
        return data


class TimingAnalysis(BaseModel):
    """Analyse van de timing van het nieuwsbericht."""

    why_now: str = Field(..., min_length=1, description="Waarom is dit nu nieuws?")
    cui_bono: str = Field(default="", description="Wie profiteert van deze timing?")
    upcoming_events: str = Field(default="", description="Relevante aankomende beslissingen of gebeurtenissen")

    @model_validator(mode="before")
    @classmethod
    def convert_nulls(cls, data: dict) -> dict:
        """Convert null values to appropriate defaults."""
        if isinstance(data, dict):
            nullable_fields = ["cui_bono", "upcoming_events"]
            for field in nullable_fields:
                if field in data and data[field] is None:
                    data[field] = ""
        return data


# === BIAS DETECTION SCHEMAS (Epic 10) ===

BiasSource = Literal["journalist", "framing", "quote_selection", "quote"]


class SentenceBias(BaseModel):
    """A single sentence with detected bias."""

    sentence_index: int = Field(..., ge=0, description="0-based index of the sentence in the article")
    sentence_text: str = Field(..., min_length=1, description="The exact sentence text from the article")
    bias_type: str = Field(..., min_length=1, description="One of the 26 bias types")
    bias_source: BiasSource = Field(
        ...,
        description="journalist/framing/quote_selection count toward score; quote is informational only"
    )
    speaker: str | None = Field(
        default=None,
        description="Name of the speaker if bias_source='quote'"
    )
    score: float = Field(..., ge=0.0, le=1.0, description="Severity of the bias (0-1)")
    explanation: str = Field(..., min_length=1, description="Dutch explanation of why this is biased")


class BiasAnalysisSummary(BaseModel):
    """Summary statistics for an article's bias analysis."""

    total_sentences: int = Field(..., ge=0)
    journalist_bias_count: int = Field(..., ge=0)
    quote_bias_count: int = Field(..., ge=0)
    journalist_bias_percentage: float = Field(..., ge=0.0, le=100.0)
    most_frequent_journalist_bias: str | None = Field(default=None)
    average_journalist_bias_strength: float = Field(default=0.0, ge=0.0, le=1.0)
    overall_journalist_rating: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Combined rating (0-1, lower = more objective)"
    )


class BiasAnalysisPayload(BaseModel):
    """Complete bias analysis result from LLM."""

    total_sentences: int = Field(..., ge=0)
    journalist_biases: list[SentenceBias] = Field(
        default_factory=list,
        description="Biases in journalist's own words/framing/selection (count toward score)"
    )
    quote_biases: list[SentenceBias] = Field(
        default_factory=list,
        description="Biases in quoted content (informational only, don't count)"
    )

    @field_validator("journalist_biases", "quote_biases", mode="before")
    @classmethod
    def coerce_biases(cls, v: list | None) -> list:
        """Convert null to empty list."""
        return v if v is not None else []


class ArticleDigestPayload(BaseModel):
    """Dutch gist of one foreign article, in the model's own words ("Wat schreef …?")."""

    kern: str = Field(
        ...,
        min_length=1,
        max_length=600,
        description="Hoogstens twee Nederlandse zinnen: wat het artikel meldt",
    )

    @field_validator("kern", mode="before")
    @classmethod
    def collapse_whitespace(cls, value: object) -> str:
        """Single spaces, no surrounding whitespace."""
        return " ".join(str(value or "").split())


class KeywordExtractionPayload(BaseModel):
    """Lightweight payload for keyword extraction phase (pre-enrichment)."""

    search_keywords: list[str] = Field(
        default_factory=list,
        max_length=5,
        description="3-5 English keywords for searching international news about this event"
    )
    involved_countries: list[InvolvedCountry] = Field(
        default_factory=list,
        description="Countries involved in this news event (excluding NL/BE)"
    )
    # The world press (Story 14.54 D): the US/British editions read "en", the German "de", the
    # French "fr"; any other key is dropped
    world_queries: dict[str, str] = Field(
        default_factory=dict,
        description="2-4 words per language (en, de, fr): name or place plus what happened",
    )

    @field_validator("world_queries", mode="before")
    @classmethod
    def keep_world_languages(cls, value: object) -> dict[str, str]:
        return clean_world_queries(value)


class FactualPayload(BaseModel):
    """Phase 1: Factual analysis only."""

    summary: str = Field(..., min_length=100, description="Comprehensive narrative summary combining all articles")
    timeline: list[InsightTimelineItem] = Field(default_factory=list)
    clusters: list[InsightCluster] = Field(default_factory=list)
    contradictions: list[InsightContradiction] = Field(default_factory=list)
    involved_countries: list[InvolvedCountry] = Field(
        default_factory=list,
        description="Countries involved in this news event (excluding NL/BE)"
    )
    search_keywords: list[str] = Field(
        default_factory=list,
        max_length=5,
        description="3-5 English keywords for searching international news about this event (e.g., names, places, key terms)"
    )
    zoektermen: list[str] = Field(
        default_factory=list,
        description="At most two words a Dutch government document about this news would use "
        "(a law, project, place or ship); empty for foreign news, sport and entertainment (Story 14.29)"
    )

    @field_validator("summary", mode="before")
    @classmethod
    def unescape_summary(cls, v: object) -> object:
        """A twice-escaped summary gets its line breaks and quotes back."""
        return unescape_literal_escapes(v) if isinstance(v, str) else v

    oorsprong: dict[str, Any] | None = Field(
        default=None,
        description="How the news came out, as an article says it: wie, hoe, zin, article_url, "
        "eerder_bij; null when no article says it (Story 14.59)",
    )

    @field_validator("oorsprong", mode="before")
    @classmethod
    def coerce_oorsprong(cls, v: object) -> dict | None:
        """Anything but an object is no origin (never fail the analysis); the backend checks it."""
        return v if isinstance(v, dict) else None

    @field_validator("zoektermen", mode="before")
    @classmethod
    def coerce_zoektermen(cls, v: object) -> list:
        """Null or one string to a list; more than two: the first two (never fail the analysis)."""
        if v is None:
            return []
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, list):
            return []
        return [str(item).strip() for item in v if str(item).strip()][:2]


def _drop_origin(schema: dict[str, Any]) -> None:
    schema.get("properties", {}).pop("oorsprong", None)


class FactualPayloadNoOrigin(FactualPayload):
    """Phase 1 while the switch origin_in_analysis is off (Story 14.59): the model does not see
    the field oorsprong."""

    model_config = ConfigDict(json_schema_extra=_drop_origin)


class CriticalPayload(BaseModel):
    """Phase 2: Critical analysis only."""

    fallacies: list[InsightFallacy] = Field(default_factory=list)
    frames: list[InsightFrame] = Field(default_factory=list, description="Framing perspectives used in news coverage")
    coverage_gaps: list[CoverageGap] = Field(default_factory=list, description="Underrepresented perspectives or missing contexts")
    unsubstantiated_claims: list[UnsubstantiatedClaim] = Field(default_factory=list, description="Claims zonder adequate onderbouwing")
    authority_analysis: list[AuthorityAnalysis] = Field(default_factory=list, description="Kritische analyse van geciteerde autoriteiten")
    media_analysis: list[MediaAnalysis] = Field(default_factory=list, description="Kritische analyse van de berichtgeving zelf")
    statistical_issues: list[StatisticalIssue] = Field(default_factory=list, description="Misleidende statistieken")
    timing_analysis: TimingAnalysis | None = Field(default=None, description="Analyse van de timing van het nieuwsbericht")
    scientific_plurality: ScientificPlurality | None = Field(default=None, description="Analyse van wetenschappelijke pluraliteit")
    maatstaven: list[ArticleStandards] = Field(default_factory=list, description="Journalistieke maatstaven per artikel (Story 14.44)")

    @field_validator("statistical_issues", "maatstaven", mode="before")
    @classmethod
    def coerce_statistical_issues(cls, v: list | None) -> list:
        """Convert null to empty list for statistical_issues and maatstaven."""
        return v if v is not None else []


def _drop_standards(schema: dict[str, Any]) -> None:
    schema.get("properties", {}).pop("maatstaven", None)


class CriticalPayloadNoStandards(CriticalPayload):
    """Phase 2 while the journalistic standards are off (STANDARDS_ENABLED, Story 14.44): the model
    does not see the field maatstaven. Asked inside the critical analysis, the rest of the analysis
    shrank by a third (2026-11-24)."""

    model_config = ConfigDict(json_schema_extra=_drop_standards)


class InsightsPayload(BaseModel):
    summary: str = Field(..., min_length=100, description="Comprehensive narrative summary combining all articles")
    timeline: list[InsightTimelineItem] = Field(default_factory=list)
    clusters: list[InsightCluster] = Field(default_factory=list)
    contradictions: list[InsightContradiction] = Field(default_factory=list)
    involved_countries: list[InvolvedCountry] = Field(
        default_factory=list,
        description="Countries involved in this news event (excluding NL/BE)"
    )
    search_keywords: list[str] = Field(
        default_factory=list,
        description="English keywords for international news search"
    )
    zoektermen: list[str] = Field(
        default_factory=list,
        description="Search terms for government documents about this news (Story 14.29)"
    )
    fallacies: list[InsightFallacy] = Field(default_factory=list)
    frames: list[InsightFrame] = Field(default_factory=list, description="Framing perspectives used in news coverage")
    coverage_gaps: list[CoverageGap] = Field(default_factory=list, description="Underrepresented perspectives or missing contexts")
    # Kritische analyse secties
    unsubstantiated_claims: list[UnsubstantiatedClaim] = Field(default_factory=list, description="Claims zonder adequate onderbouwing")
    authority_analysis: list[AuthorityAnalysis] = Field(default_factory=list, description="Kritische analyse van geciteerde autoriteiten")
    media_analysis: list[MediaAnalysis] = Field(default_factory=list, description="Kritische analyse van de berichtgeving zelf")
    statistical_issues: list[StatisticalIssue] = Field(default_factory=list, description="Misleidende statistieken")
    timing_analysis: TimingAnalysis | None = Field(default=None, description="Analyse van de timing van het nieuwsbericht")
    scientific_plurality: ScientificPlurality | None = Field(default=None, description="Analyse van wetenschappelijke pluraliteit")
    maatstaven: list[ArticleStandards] = Field(default_factory=list, description="Journalistieke maatstaven per artikel (Story 14.44)")

    @field_validator("summary", mode="before")
    @classmethod
    def unescape_summary(cls, v: object) -> object:
        """A twice-escaped summary gets its line breaks and quotes back."""
        return unescape_literal_escapes(v) if isinstance(v, str) else v

    @classmethod
    def from_phases(cls, factual: FactualPayload, critical: CriticalPayload) -> InsightsPayload:
        """Merge factual and critical payloads into a complete InsightsPayload."""
        return cls(
            summary=factual.summary,
            timeline=factual.timeline,
            clusters=factual.clusters,
            contradictions=factual.contradictions,
            involved_countries=factual.involved_countries,
            search_keywords=factual.search_keywords,
            zoektermen=factual.zoektermen,
            fallacies=critical.fallacies,
            frames=critical.frames,
            coverage_gaps=critical.coverage_gaps,
            unsubstantiated_claims=critical.unsubstantiated_claims,
            authority_analysis=critical.authority_analysis,
            media_analysis=critical.media_analysis,
            statistical_issues=critical.statistical_issues,
            timing_analysis=critical.timing_analysis,
            scientific_plurality=critical.scientific_plurality,
            maatstaven=critical.maatstaven,
        )


__all__ = [
    "ArticleDigestPayload",
    "ArticleStandards",
    "AuthorityAnalysis",
    "BiasAnalysisPayload",
    "BiasAnalysisSummary",
    "BiasSource",
    "ClaimPresentation",
    "CoverageGap",
    "CriticalPayload",
    "CriticalPayloadNoStandards",
    "FactualPayload",
    "FactualPayloadNoOrigin",
    "FrameAttribution",
    "InsightCluster",
    "InsightClusterSource",
    "InsightContradiction",
    "InsightContradictionClaim",
    "InsightFallacy",
    "InsightFrame",
    "InsightTimelineItem",
    "InsightsPayload",
    "InvolvedCountry",
    "KeywordExtractionPayload",
    "MediaAnalysis",
    "ScientificPlurality",
    "SentenceBias",
    "SpectrumLabel",
    "StandardsHearing",
    "StandardsOpinion",
    "StatisticalIssue",
    "TimingAnalysis",
    "UnsubstantiatedClaim",
]
