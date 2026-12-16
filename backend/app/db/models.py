"""SQLAlchemy models for persistent storage."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import (
    JSON,
    REAL,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base declarative class."""


def utcnow() -> datetime:
    """Timezone-aware UTC timestamp for default values."""
    return datetime.now(timezone.utc)


# JSONB on PostgreSQL, plain JSON elsewhere (SQLite tests / local cache).
JSONBType = JSON().with_variant(JSONB(), "postgresql")
# TEXT[] on PostgreSQL (GIN-indexable, same type as migration 004), JSON list elsewhere.
AliasArrayType = JSON().with_variant(ARRAY(Text), "postgresql")
# INTEGER[] on PostgreSQL (event_entities.article_ids, migration 004), JSON list elsewhere.
ArticleIdArrayType = JSON().with_variant(ARRAY(Integer), "postgresql")


class Article(Base):
    """Persisted article content fetched from feeds."""

    __tablename__ = "articles"
    __table_args__ = (
        UniqueConstraint("url", name="uq_articles_url"),
        UniqueConstraint("guid", name="uq_articles_guid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guid: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_metadata: Mapped[Dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    normalized_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_tokens: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    tfidf_vector: Mapped[Dict[str, float] | None] = mapped_column(JSON, nullable=True)
    entities: Mapped[list[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    # Enhanced entity extraction for better clustering
    extracted_dates: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    extracted_locations: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    event_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    enriched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # International perspectives (Epic 9)
    is_international: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_country: Mapped[str | None] = mapped_column(String(2), nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<Article id={self.id} url={self.url!r}>"


class Event(Base):
    """Persisted event clusters built from related articles."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    centroid_embedding: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    centroid_tfidf: Mapped[Dict[str, float] | None] = mapped_column(JSON, nullable=True)
    centroid_entities: Mapped[list[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    event_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    last_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    article_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    spectrum_distribution: Mapped[Dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    tags: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # International perspectives (Epic 9)
    detected_countries: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    international_enriched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The story above the items (Story 14.54, migration 033). No foreign keys: the publish sweep
    # removes old items from Supabase, and a story key must outlive its first item there.
    # story_id: the id of the story's first item; follows_event_id: the item this one follows (the
    # FOLLOWS line of the event assignment); merged_into_event_id: where the articles of an item
    # that lost them all went (its page redirects there)
    story_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    follows_event_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    merged_into_event_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    # Nog niet in de krant (Story 14.52, migration 034): since when the item counts as news no
    # main source brings (two independent sources, see services/loose_items.py) and who brings it
    loose_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    loose_sources: Mapped[list[str] | None] = mapped_column(JSONBType, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<Event id={self.id} title={self.title!r}>"


class EventArticle(Base):
    """Link table between events and articles with scoring metadata."""

    __tablename__ = "event_articles"
    __table_args__ = (
        UniqueConstraint("event_id", "article_id", name="uq_event_articles_event_article"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE"),
        nullable=False,
    )
    article_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
    )
    similarity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    scoring_breakdown: Mapped[Dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<EventArticle event_id={self.event_id} article_id={self.article_id}>"


class EventSecondLook(Base):
    """A news item the job "Event Second Look" judged again (Story 14.54, migration 033).

    Local working database only (not in PUBLISHED_TABLES): one row per item, so each item is
    judged once. ``outcome``: kept (the LLM kept it apart), kept_unchanged (nothing new to show
    the LLM, not asked), merged (all its newspaper articles moved), partly (some moved), skipped
    (readers' content). ``details``: per article the item it went to, what it follows, the calls.
    """

    __tablename__ = "event_second_looks"
    __table_args__ = (Index("idx_event_second_looks_at", "looked_at"),)

    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE"),
        primary_key=True,
        autoincrement=False,
    )
    looked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    details: Mapped[Dict[str, Any] | None] = mapped_column(JSONBType, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<EventSecondLook event_id={self.event_id} outcome={self.outcome!r}>"


class LLMInsight(Base):
    """LLM-generated insights attached to an event."""

    __tablename__ = "llm_insights"
    __table_args__ = (
        UniqueConstraint("event_id", "provider", name="uq_llm_insights_event_provider"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_metadata: Mapped[Dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    timeline: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    clusters: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    contradictions: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    # International perspectives (Epic 9)
    involved_countries: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    fallacies: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    frames: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    coverage_gaps: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    # Kritische analyse velden
    unsubstantiated_claims: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    authority_analysis: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    media_analysis: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    statistical_issues: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    timing_analysis: Mapped[Dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    scientific_plurality: Mapped[Dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # Journalistieke maatstaven per artikel (Story 14.44, migration 028), checked against the texts
    maatstaven: Mapped[List[Dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    # How the news came out, as an article says it (Story 14.59, migration 042), checked against
    # that article's text (llm/origin.py); null when no article says it or the switch is off
    origin: Mapped[Dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<LLMInsight event_id={self.event_id} provider={self.provider!r}>"


class LLMInsightHistory(Base):
    """An analysis that a newer one overwrote (Story 14.58, migration 040; local only).

    ``findings`` holds every list and block of the overwritten ``llm_insights`` row by its column
    name (claims, authorities, timeline, …), never the raw response. Event Maintenance removes rows
    older than ``INSIGHT_HISTORY_DAYS``.
    """

    __tablename__ = "llm_insight_history"
    __table_args__ = (
        Index("idx_llm_insight_history_event", "event_id", "generated_at"),
        Index("idx_llm_insight_history_replaced", "replaced_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    replaced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    prompt_metadata: Mapped[Dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    findings: Mapped[Dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class NewsSource(Base):
    """Configuration for news sources with enabled/main source flags."""

    __tablename__ = "news_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    feed_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    spectrum: Mapped[str | None] = mapped_column(String(32), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_main_source: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Counts as a source for "Nog niet in de krant" (Story 14.52, migration 035)
    counts_loose: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<NewsSource source_id={self.source_id!r} enabled={self.enabled} is_main={self.is_main_source}>"


class ArticleBiasAnalysis(Base):
    """Per-sentence bias analysis results for individual articles (Epic 10)."""

    __tablename__ = "article_bias_analyses"
    __table_args__ = (
        UniqueConstraint("article_id", "provider", name="uq_article_bias_article_provider"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    article_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)

    # Sentence counts
    total_sentences: Mapped[int] = mapped_column(Integer, nullable=False)
    journalist_bias_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quote_bias_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Summary statistics (only for journalist biases - quotes don't count)
    journalist_bias_percentage: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    most_frequent_bias: Mapped[str | None] = mapped_column(String(64), nullable=True)
    most_frequent_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    average_bias_strength: Mapped[float | None] = mapped_column(Float, nullable=True)
    overall_rating: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    # Detailed results - separate arrays for journalist vs quote biases
    journalist_biases: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, nullable=False)
    quote_biases: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    analyzed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<ArticleBiasAnalysis article_id={self.article_id} provider={self.provider!r} rating={self.overall_rating:.2f}>"


class LlmConfig(Base):
    """Configuration for LLM prompts and parameters, editable via admin dashboard."""

    __tablename__ = "llm_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    config_type: Mapped[str] = mapped_column(String(32), nullable=False)  # prompt, parameter, scoring
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<LlmConfig key={self.key!r} type={self.config_type!r}>"


class LlmUsage(Base):
    """One LLM call: provider, model, pipeline step and tokens ("AI-gebruik" in Beheer).

    Local only (the admin page asks the backend). ``rate_limit``: the subscription's limits Claude
    Code reported with the call (5-hour window, week). ``cost_usd``: Claude Code's API list price.
    """

    __tablename__ = "llm_usage"
    __table_args__ = (Index("idx_llm_usage_created_at", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    step: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # None is SQL NULL (not JSON null): "the newest limits" asks for rate_limit IS NOT NULL
    rate_limit: Mapped[Dict[str, Any] | None] = mapped_column(
        JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql"),
        nullable=True,
    )


class EventEntity(Base):
    """Canonical entities per event with counts (Epic 11, Story 11.8).

    Derived data: recomputed by the exploration service, never dual-written to the SQLite
    cache. Display fields (``event_*``) are denormalised so the frontend never has to embed
    ``events``; ``event_title`` is always the LLM title (copyright rule).
    """

    __tablename__ = "event_entities"
    __table_args__ = (
        UniqueConstraint("event_id", "entity_key", name="uq_event_entities_event_key"),
        CheckConstraint(
            "kind IN ('person','org','place','country','group','event')",
            name="ck_event_entities_kind",
        ),
        Index("idx_event_entities_event_id", "event_id"),
        Index("idx_event_entities_entity_key", "entity_key"),
        Index("idx_event_entities_aliases", "aliases", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE", name="fk_event_entities_event"),
        nullable=False,
    )
    entity_key: Mapped[str] = mapped_column(String(160), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    iso_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    aliases: Mapped[list[str]] = mapped_column(AliasArrayType, nullable=False, default=list)
    mention_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    article_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    outlet_counts: Mapped[dict[str, int]] = mapped_column(JSONBType, nullable=False, default=dict)
    # Ids of the event's (non-international) articles mentioning the entity: ascending, max 200.
    article_ids: Mapped[list[int]] = mapped_column(ArticleIdArrayType, nullable=False, default=list)
    salience: Mapped[float] = mapped_column(REAL, nullable=False, default=0.0)
    event_slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
    event_title: Mapped[str] = mapped_column(String(512), nullable=False)
    event_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    event_last_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<EventEntity event_id={self.event_id} key={self.entity_key!r}>"


Index(
    "idx_event_entities_recent",
    EventEntity.__table__.c.event_last_updated_at.desc(),
)


class EventPlace(Base):
    """Where a news item takes place (Epic 14, Story 14.38, migration 026).

    Derived without AI (``services/event_places.py``): places the headline or the start of the
    Dutch articles names, looked up in the GeoNames place list. Display fields (``event_*``) are
    denormalised like ``event_entities``; ``event_title`` is always the LLM title. Published.
    """

    __tablename__ = "event_places"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('country','city','region','place','municipality')",
            name="ck_event_places_kind",
        ),
        Index("idx_event_places_first_seen", "event_first_seen_at"),
    )

    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE", name="fk_event_places_event"),
        primary_key=True,
    )
    # place:<geonameid>, place:x-<id> (hand list) or country:<iso>
    place_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    iso_code: Mapped[str] = mapped_column(String(2), nullable=False)
    region: Mapped[str | None] = mapped_column(String(255), nullable=True)
    lat: Mapped[float | None] = mapped_column(REAL, nullable=True)
    lon: Mapped[float | None] = mapped_column(REAL, nullable=True)
    article_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    in_title: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The Dutch outlets of the news item (the website keeps news of a main source)
    outlets: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    event_slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
    event_title: Mapped[str] = mapped_column(String(512), nullable=False)
    event_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    event_first_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AtlasTopic(Base):
    """A topic (level 2) or an area (level 1) of the Atlas van het nieuws (Story 14.55, mig. 038).

    Made once, checked and named by the LLM (step ``atlas_check``) and kept: the id never
    changes (``services/event_atlas.py``). Published.
    """

    __tablename__ = "atlas_topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    level: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)
    parent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str | None] = mapped_column(Text, nullable=True)
    names: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    x: Mapped[float | None] = mapped_column(REAL, nullable=True)
    y: Mapped[float | None] = mapped_column(REAL, nullable=True)
    near: Mapped[list[dict[str, Any]]] = mapped_column(JSONBType, nullable=False, default=list)
    stats: Mapped[dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class EventAtlas(Base):
    """A news item on the map of the Atlas van het nieuws (Story 14.55, migration 038).

    Its place (x, y in 0..1, fixed once given), its topic and area (empty = loose news) and the
    display fields the map needs. No foreign key: the map keeps older news that left the website
    (title, day, outlets). ``title`` is always the LLM title. Published.
    """

    __tablename__ = "event_atlas"
    __table_args__ = (Index("idx_event_atlas_topic", "topic_id"),)

    event_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    topic_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    area_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    x: Mapped[float] = mapped_column(REAL, nullable=False)
    y: Mapped[float] = mapped_column(REAL, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    title_fold: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    outlets: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    outlet_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    event_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    follows_event_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class Conflict(Base):
    """A conflict of the register (Story 14.61, migration 043; ``backend/app/data/conflicts.yaml``)
    with what its pages show. The id is the address and never changes. Published."""

    __tablename__ = "conflicts"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    intensity: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    intensity_of_row: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    since_year: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    current_since: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    until_year: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    region: Mapped[str | None] = mapped_column(Text, nullable=True)
    countries: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    involved: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    fronts: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    source: Mapped[str] = mapped_column(Text, nullable=False, default="wikipedia")
    source_page: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_row: Mapped[str | None] = mapped_column(Text, nullable=True)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    recent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_item_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_item_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_item_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_item_slug: Mapped[str | None] = mapped_column(Text, nullable=True)
    weeks: Mapped[dict[str, int]] = mapped_column(JSONBType, nullable=False, default=dict)
    facets: Mapped[dict[str, int]] = mapped_column(JSONBType, nullable=False, default=dict)
    topics: Mapped[list[dict[str, Any]]] = mapped_column(JSONBType, nullable=False, default=list)
    # Deaths per month from UCDP (migration 045, ``conflict_sources.py``)
    deaths: Mapped[dict[str, int]] = mapped_column(JSONBType, nullable=False, default=dict)
    deaths_names: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    deaths_until: Mapped[str | None] = mapped_column(Text, nullable=True)
    deaths_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class EventConflict(Base):
    """A news item under a conflict (Story 14.61, migration 043): at most two per item. No
    foreign key: the conflict's page also lists older news (title, day, outlets). Published."""

    __tablename__ = "event_conflicts"
    __table_args__ = (Index("idx_event_conflicts_conflict", "conflict_id", "first_seen_at"),)

    event_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    conflict_id: Mapped[str] = mapped_column(Text, primary_key=True)
    facet: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str] = mapped_column(Text, nullable=False, default="llm")
    title: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    outlets: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    outlet_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class EventConflictCheck(Base):
    """Every (news item, conflict) pair the model was asked (Story 14.61, migration 043), so
    nothing is asked twice. ``provider`` 'hand' = set by hand. Local only."""

    __tablename__ = "event_conflict_checks"

    event_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    conflict_id: Mapped[str] = mapped_column(Text, primary_key=True)
    belongs: Mapped[bool] = mapped_column(Boolean, nullable=False)
    facet: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    asked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class EventCoverage(Base):
    """What the article texts of a news item show, without AI (Story 14.49, migration 030).

    One row per news item (``services/event_coverage.py``): who speaks at which outlet, the
    numbers per outlet, the form of every article and the main sources that do not bring it.
    No article text. Published.
    """

    __tablename__ = "event_coverage"

    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE", name="fk_event_coverage_event"),
        primary_key=True,
    )
    voices: Mapped[list[Dict[str, Any]]] = mapped_column(JSONBType, nullable=False, default=list)
    details: Mapped[list[Dict[str, Any]]] = mapped_column(JSONBType, nullable=False, default=list)
    articles: Mapped[Dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)
    silent: Mapped[Dict[str, Any] | None] = mapped_column(JSONBType, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class OutletPattern(Base):
    """What the news items of the last ``days`` days add up to per outlet (Story 14.49). Published."""

    __tablename__ = "outlet_patterns"

    outlet: Mapped[str] = mapped_column(String(255), primary_key=True)
    days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    data: Mapped[Dict[str, Any]] = mapped_column(JSONBType, nullable=False, default=dict)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class EventRelation(Base):
    """Precomputed related events with reasons (Epic 11, Story 11.8).

    Rows are directional (``event_id`` -> ``related_event_id``) and stored for both
    directions. ``related_*`` display fields are denormalised; ``related_title`` is always the
    LLM title of the related event (copyright rule).
    """

    __tablename__ = "event_relations"
    __table_args__ = (
        UniqueConstraint("event_id", "related_event_id", name="uq_event_relations_pair"),
        CheckConstraint("event_id <> related_event_id", name="ck_event_relations_not_self"),
        CheckConstraint("score >= 0 AND score <= 1", name="ck_event_relations_score"),
        Index("idx_event_relations_related", "related_event_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE", name="fk_event_relations_event"),
        nullable=False,
    )
    related_event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE", name="fk_event_relations_related"),
        nullable=False,
    )
    score: Mapped[float] = mapped_column(REAL, nullable=False)
    embedding_similarity: Mapped[float | None] = mapped_column(REAL, nullable=True)
    entity_overlap: Mapped[float | None] = mapped_column(REAL, nullable=True)
    country_overlap: Mapped[float | None] = mapped_column(REAL, nullable=True)
    reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSONBType, nullable=False, default=list)
    related_slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
    related_title: Mapped[str] = mapped_column(String(512), nullable=False)
    related_event_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    related_article_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    related_first_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    related_last_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return (
            f"<EventRelation event_id={self.event_id} related_event_id={self.related_event_id}"
            f" score={self.score:.2f}>"
        )


Index(
    "idx_event_relations_event_score",
    EventRelation.__table__.c.event_id,
    EventRelation.__table__.c.score.desc(),
)


# --------------------------------------------------------------------------------------
# Propagandamodel-koppeling (Epic 11, Story 11.17)
#
# A read-only copy of the approved propaganda-model graph, written by the sync service
# (full refresh). On Supabase these tables have RLS enabled WITHOUT policies and no grants for
# anon/authenticated: the frontend reaches them only through the SECURITY DEFINER RPC functions
# of migration 005 (one neighbourhood / search result / detail at a time).
# --------------------------------------------------------------------------------------

# TEXT[] on PostgreSQL (pm_relations.filters, migration 005), JSON list elsewhere.
PmTextArrayType = JSON().with_variant(ARRAY(Text), "postgresql")


class PmEntity(Base):
    """Approved propaganda-model entity (pm id as primary key)."""

    __tablename__ = "pm_entities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str | None] = mapped_column(Text, nullable=True)
    primary_filter: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    active_from: Mapped[str | None] = mapped_column(Text, nullable=True)
    active_until: Mapped[str | None] = mapped_column(Text, nullable=True)
    degree: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # Approved automatically (pm accounts nieuws-autokeur and merge-service, Epic 12 / 15)
    auto_approved: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Uitbreiding C (Epic 15, migration 016): government layer of an organisation
    # (eu/rijk/provincie/gemeente/waterschap/caribisch/regio) and its Wikidata id (Q…)
    bestuurslaag: Mapped[str | None] = mapped_column(Text, nullable=True)
    wikidata: Mapped[str | None] = mapped_column(Text, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<PmEntity id={self.id} name={self.name!r}>"


class PmRelation(Base):
    """Approved propaganda-model relation (both endpoints are exported entities)."""

    __tablename__ = "pm_relations"
    __table_args__ = (
        Index("idx_pm_relations_source_id", "source_id"),
        Index("idx_pm_relations_target_id", "target_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    source_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("pm_entities.id", ondelete="CASCADE", name="fk_pm_relations_source"),
        nullable=False,
    )
    target_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("pm_entities.id", ondelete="CASCADE", name="fk_pm_relations_target"),
        nullable=False,
    )
    relation_type: Mapped[str] = mapped_column(Text, nullable=False)
    mechanism: Mapped[str | None] = mapped_column(Text, nullable=True)
    filter: Mapped[str | None] = mapped_column(Text, nullable=True)  # primary (edge colour)
    # primary filter UNION the mechanism's pm mechanism_filters tags; [] = none
    filters: Mapped[list[str]] = mapped_column(PmTextArrayType, nullable=False, default=list)
    aard: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    certainty_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    active_from: Mapped[str | None] = mapped_column(Text, nullable=True)
    active_until: Mapped[str | None] = mapped_column(Text, nullable=True)
    bidirectional: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    source_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Office or function as the register gives it, e.g. "Secretaris-generaal" (Epic 15, mig. 016)
    functie: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Approved by the automatic news pipeline (pm account nieuws-autokeur, Epic 12)
    auto_approved: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Where it comes from: opzet | register | eigenaar | assistent | agent (Story 14.23, mig. 017)
    origin: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Date it was added to the model (YYYY-MM-DD)
    added_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<PmRelation id={self.id} {self.source_id}->{self.target_id}>"


class PmSource(Base):
    """Source supporting the existence of an exported entity or relation."""

    __tablename__ = "pm_sources"
    __table_args__ = (
        CheckConstraint("owner_kind IN ('entity','relation')", name="ck_pm_sources_owner_kind"),
        Index("idx_pm_sources_owner", "owner_kind", "owner_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_kind: Mapped[str] = mapped_column(Text, nullable=False)
    owner_id: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    publisher: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # Evidence of an automatically approved element that no human has merged yet (Epic 12)
    unreviewed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<PmSource {self.owner_kind}:{self.owner_id} #{self.position}>"


class PmArgument(Base):
    """Argument for, against or nuancing an exported relation, with up to 3 sources (migration 010).

    ``aspect`` is what it is about (NULL = whether the relation exists), ``status`` its review
    status in the propaganda model (geverifieerd, ongecontroleerd, bronvermelding_nodig, betwist,
    verouderd; voorgesteld only for the unreviewed evidence of automatically approved relations).
    Replies point at their parent (``parent_id``).
    """

    __tablename__ = "pm_arguments"
    __table_args__ = (
        CheckConstraint("owner_kind IN ('entity','relation')", name="ck_pm_arguments_owner_kind"),
        CheckConstraint(
            "stance IN ('supporting','contradicting','contextual')", name="ck_pm_arguments_stance"
        ),
        Index("idx_pm_arguments_owner", "owner_kind", "owner_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    owner_kind: Mapped[str] = mapped_column(Text, nullable=False)
    owner_id: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    aspect: Mapped[str | None] = mapped_column(Text, nullable=True)
    stance: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    # [{"title","url","publisher","published_at","kind","quote"}]
    sources: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONBType, nullable=False, default=list, server_default=text("'[]'")
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<PmArgument {self.id} {self.owner_kind}:{self.owner_id} {self.stance}>"


class PmMechanism(Base):
    """What a mechanism means, by its display name (= ``pm_relations.mechanism``, migration 010)."""

    __tablename__ = "pm_mechanisms"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    filter: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    effect: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<PmMechanism {self.name!r}>"


class PmAlias(Base):
    """Slug alias (shared ``slugify``) -> propaganda-model entity."""

    __tablename__ = "pm_aliases"
    __table_args__ = (Index("idx_pm_aliases_entity_id", "entity_id"),)

    alias: Mapped[str] = mapped_column(Text, primary_key=True)
    entity_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("pm_entities.id", ondelete="CASCADE", name="fk_pm_aliases_entity"),
        primary_key=True,
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<PmAlias {self.alias!r}->{self.entity_id}>"


class PmMeta(Base):
    """Key/value metadata of the last propaganda-model sync (version, synced_at, db_mtime, ...)."""

    __tablename__ = "pm_meta"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<PmMeta {self.key}={self.value!r}>"


# --------------------------------------------------------------------------------------
# Wie is dit? (Epic 12): research status per named entity
#
# One row per canonical key (person:<slug> | org:<slug> | actor:<slug>). Written by the local
# backend (triage, queue, status of the propaganda-model research agent) and by the RPC
# request_entity_research (a tap in the app). No direct anon access (RLS without policies,
# migration 006); the frontend reads through entity_research_status().
# --------------------------------------------------------------------------------------

ENTITY_RESEARCH_STATUSES: tuple[str, ...] = (
    "nieuw",
    "niet_nodig",
    "overgeslagen",
    "wachtrij",
    "bezig",
    "klaar",
    "niets_gevonden",
    "twijfel",
    "fout",
)
ENTITY_RESEARCH_ROLES: tuple[str, ...] = (
    "politicus",
    "journalist",
    "woordvoerder",
    "bestuurder",
    "organisatie",
    "expert",
    "overig",
    "prive",
    "onbekend",
)


class EntityResearch(Base):
    """Research status of a named entity against the propaganda model (Epic 12)."""

    __tablename__ = "entity_research"
    __table_args__ = (
        CheckConstraint("kind IN ('person','org','unknown')", name="ck_entity_research_kind"),
        CheckConstraint(
            "status IN (" + ",".join(f"'{s}'" for s in ENTITY_RESEARCH_STATUSES) + ")",
            name="ck_entity_research_status",
        ),
        CheckConstraint(
            "role_category IS NULL OR role_category IN ("
            + ",".join(f"'{r}'" for r in ENTITY_RESEARCH_ROLES)
            + ")",
            name="ck_entity_research_role",
        ),
        Index("idx_entity_research_status", "status", "priority"),
        Index("idx_entity_research_requested", "last_requested_at"),
    )

    entity_key: Mapped[str] = mapped_column(String(170), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="unknown", server_default="unknown"
    )
    role_category: Mapped[str | None] = mapped_column(String(20), nullable=True)
    role_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_foreign: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    priority: Mapped[float] = mapped_column(REAL, nullable=False, default=0.0, server_default="0")
    # {"articles": n, "outlets": n, "events": n, "mentions": n, "last_seen": iso}
    prominence: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict, server_default=text("'{}'")
    )
    pm_entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pm_degree: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pm_doel_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="nieuw", server_default="nieuw"
    )
    status_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Short report of the research agent (not exposed to the frontend)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # {"entities": n, "relations": n, "auto_approved": n, "pending": n}
    found: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict, server_default=text("'{}'")
    )
    request_event_slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requested_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    last_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    triaged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    researched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<EntityResearch key={self.entity_key!r} status={self.status!r}>"


# --------------------------------------------------------------------------------------
# Dun bewijs (Epic 14, Story 14.13): evidence research for propaganda-model relations
# that readers see under "Wie zit erachter?" and that rest on thin evidence. One row per
# pm relation; demand comes from request_relation_research() (the event page), the local
# backend queues the relation in the propaganda model (nieuws_doelen, soort 'relatie') and
# pulls the outcome of its agent nieuws-bewijs. No direct anon access (RLS without
# policies, migration 011); the frontend reads through the functions of that migration.
# --------------------------------------------------------------------------------------

RELATION_RESEARCH_STATUSES: tuple[str, ...] = (
    "nieuw",
    "niet_nodig",
    "wachtrij",
    "bezig",
    "klaar",
    "niets_gevonden",
    "overgeslagen",
    "twijfel",
    "fout",
)


class RelationResearch(Base):
    """Evidence research status of one propaganda-model relation (Story 14.13)."""

    __tablename__ = "relation_research"
    __table_args__ = (
        CheckConstraint(
            "status IN (" + ",".join(f"'{s}'" for s in RELATION_RESEARCH_STATUSES) + ")",
            name="ck_relation_research_status",
        ),
        Index("idx_relation_research_status", "status", "priority"),
        Index("idx_relation_research_requested", "last_requested_at"),
    )

    relation_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="nieuw", server_default="nieuw"
    )
    status_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[float] = mapped_column(REAL, nullable=False, default=0.0, server_default="0")
    # Event slugs the demand came from, newest first (at most 5)
    request_events: Mapped[list[str]] = mapped_column(
        JSONBType, nullable=False, default=list, server_default=text("'[]'")
    )
    requested_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    last_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    pm_doel_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # {"arguments": n, "sources": n, "pending": n, "merged": n, "rejected": n}
    found: Mapped[dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict, server_default=text("'{}'")
    )
    # Report of the research agent for the reviewer (never exposed to the frontend)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    researched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<RelationResearch relation={self.relation_id} status={self.status!r}>"


class EventDocument(Base):
    """A government or party document about a news item (Story 14.29, 14.31).

    Found by the job "Achtergrondstukken" with the search terms of the factual analysis
    (``llm_insights.prompt_metadata.zoektermen``) in Bron or officielebekendmakingen.nl (only
    documents with the term in their title, migration 021), or linked by an article of the news
    (``source`` "link", or "officielebekendmakingen" with an empty ``term``). Published to Supabase:
    the Tijdlijn shows them at their date.
    """

    __tablename__ = "event_documents"
    __table_args__ = (
        UniqueConstraint("event_id", "url", name="uq_event_documents_event_url"),
        Index("idx_event_documents_event", "event_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE", name="fk_event_documents_event"),
        nullable=False,
    )
    term: Mapped[str] = mapped_column(String(120), nullable=False)
    # Bron's collection: openbesluitvorming, poliflw, woogle, oor, cvdr or obk
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    # Bron's document type ("Brief", "Bericht", "Rapport", ...)
    doc_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The municipality, province, ministry or party branch it comes from
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # What it says about the news (migration 024): the articles Kamervragen cite and who asked,
    # how the Kamer voted on a motion, the articles that quote a press release (Stories 14.33/14.34)
    details: Mapped[Dict[str, Any] | None] = mapped_column(JSONBType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<EventDocument event_id={self.event_id} source={self.source!r} title={self.title[:40]!r}>"


class EventDocumentSearch(Base):
    """Which search terms of a news item were searched in Bron, and when (Story 14.29).

    Local working database only (migration 022): a news item is searched again only when the
    analysis gives other terms, also when the first search found nothing.
    """

    __tablename__ = "event_document_searches"

    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE", name="fk_event_document_searches_event"),
        primary_key=True,
        autoincrement=False,
    )
    terms: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    # The articles' links to public bodies that were read (Story 14.31, migration 023); NULL for a
    # news item searched before, which is searched once more for the Kamerstukken
    links: Mapped[list[str] | None] = mapped_column(JSONBType, nullable=True)
    found: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    searched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class ParliamentQuestionRead(Base):
    """A set of Kamervragen the job "Official Sources" read (Story 14.33, migration 025).

    Local working database only. Read once; its links are matched against the articles again
    when new articles come in.
    """

    __tablename__ = "parliament_questions_read"
    __table_args__ = (Index("idx_parliament_questions_read_published", "published_at"),)

    identifier: Mapped[str] = mapped_column(String(80), primary_key=True)
    doc_type: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    askers: Mapped[str | None] = mapped_column(String(500), nullable=True)
    links: Mapped[list[str]] = mapped_column(JSONBType, nullable=False, default=list)
    read_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class DocumentText(Base):
    """The text of a government document the analysis reads (Story 14.51, migration 031).

    A document an article of the news links to, or Kamervragen that cite an article
    (``event_documents``), read once by the job "Achtergrondstukken". Local working database
    only: the website shows the documents through ``event_documents``.
    """

    __tablename__ = "document_texts"

    url: Mapped[str] = mapped_column(String(2048), primary_key=True)
    # ok (text), none (nothing to read: a pdf, a whole law), failed (tried again later)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    # "Uitspraak", "Wetsartikel": when event_documents has no doc_type
    kind: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # "Rechtbank Den Haag": when the document names its sender better than event_documents
    sender: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    read_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class DocumentReanalysis(Base):
    """A news item that got its one extra analysis for a document (Story 14.51, migration 031)."""

    __tablename__ = "document_reanalyses"
    __table_args__ = (Index("idx_document_reanalyses_at", "reanalysed_at"),)

    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE", name="fk_document_reanalyses_event"),
        primary_key=True,
    )
    reanalysed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class ForeignReanalysis(Base):
    """A news item that got its one extra analysis for a foreign paper with a text that joined
    after its analysis (Story 14.57, migration 041; local only)."""

    __tablename__ = "foreign_reanalyses"
    __table_args__ = (Index("idx_foreign_reanalyses_at", "reanalysed_at"),)

    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="CASCADE", name="fk_foreign_reanalyses_event"),
        primary_key=True,
    )
    reanalysed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class PressRelease(Base):
    """A news release of the Rijksoverheid with its text (Story 14.34, migration 025).

    Local working database only: compared word for word with the articles; what the website shows
    goes to ``event_documents``.
    """

    __tablename__ = "press_releases"
    __table_args__ = (Index("idx_press_releases_published", "published_at"),)

    url: Mapped[str] = mapped_column(String(2048), primary_key=True)
    publisher: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    organisation: Mapped[str | None] = mapped_column(String(255), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    read_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )


class TalkshowVideo(Base):
    """A talk show video the talk show service read (Story 14.46, migration 029).

    Local working database only. ``parts`` holds the topics the LLM found with their piece and
    where each went (``article_id``, or the items it was judged against); ``transcript`` the
    captions as ``[start, duration, text]`` rows, cleared after a while (the storage rule). What
    the website shows is the article of each linked topic.
    """

    __tablename__ = "talkshow_videos"
    __table_args__ = (Index("idx_talkshow_videos_published", "published_at"),)

    video_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    show: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # split | too_short | too_long | no_captions | no_topics | failed | repeat
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    transcript: Mapped[list[Any] | None] = mapped_column(JSONBType, nullable=True)
    parts: Mapped[list[Any] | None] = mapped_column(JSONBType, nullable=True)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    read_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow,
        server_default=func.now()
    )


class OtherSource(Base):
    """A source that is no outlet with a feed: a sender of press releases, a talk show, a platform
    (INFRA-4, migration 035). Local working database only; Beheer lists them with the outlets.

    ``source_key`` is ``<kind>:<id>`` (``persbericht:politie``, ``talkshow:buitenhof``,
    ``platform:x``). ``enabled`` off: the backend does not read it. ``counts_loose``: it counts as
    a source for "Nog niet in de krant" (Story 14.52).
    """

    __tablename__ = "other_sources"

    source_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    counts_loose: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow,
        server_default=func.now()
    )


class EventQuestion(Base):
    """A question the analysis of a news item leaves open, and what searching it gave
    (Story 14.53, migration 036). Published: the event page says what was looked up.

    ``kind``: stem (a party that does not speak), bewering (a claim without support), context
    (context no article gives), tegenspraak (outlets contradict each other). ``key`` makes the
    same question of a later analysis the same row. ``status``: open, gevonden, niets (searched,
    nothing found), beantwoord (a later analysis no longer has it). ``routes``: what was tried,
    ``found``: what it brought (address, title, source).
    """

    __tablename__ = "event_questions"
    __table_args__ = (
        UniqueConstraint("event_id", "key", name="uq_event_questions_event_key"),
        Index("idx_event_questions_event", "event_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[Dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict, server_default=text("'{}'")
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, default="open", server_default="open"
    )
    round: Mapped[int | None] = mapped_column(Integer, nullable=True)
    routes: Mapped[list[Dict[str, Any]]] = mapped_column(
        JSONBType, nullable=False, default=list, server_default=text("'[]'")
    )
    found: Mapped[list[Dict[str, Any]]] = mapped_column(
        JSONBType, nullable=False, default=list, server_default=text("'[]'")
    )
    searched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow,
        server_default=func.now()
    )


class EventResearchRun(Base):
    """One round of looking up a news item's open questions (Story 14.53, migration 036). Local
    only: what it cost and why it stopped."""

    __tablename__ = "event_research_runs"
    __table_args__ = (Index("idx_event_research_runs_event", "event_id", "started_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    round: Mapped[int] = mapped_column(Integer, nullable=False)
    level: Mapped[str] = mapped_column(String(12), nullable=False)
    # item kind that gave the level: lead | loose | default | request
    reason: Mapped[str] = mapped_column(String(12), nullable=False)
    questions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reanalysed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Why no further round follows: max_rounds | nothing_found | no_new_questions | budget |
    # too_old | level_off; empty while another round may follow
    stopped: Mapped[str | None] = mapped_column(String(24), nullable=True)
    cost: Mapped[Dict[str, Any]] = mapped_column(
        JSONBType, nullable=False, default=dict, server_default=text("'{}'")
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
