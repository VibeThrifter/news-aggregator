"""
Configuration module for News Aggregator backend.

This module provides the Settings class that loads and validates environment variables
according to the Story 0.3 requirements. It uses Pydantic BaseSettings for type validation
and default value handling.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

from pydantic import Field, ValidationError, ConfigDict, field_validator
from pydantic_settings import BaseSettings

# Repository root (backend/app/core/config.py -> parents[3]).
REPO_ROOT = Path(__file__).resolve().parents[3]
# Story 11.17: the propaganda-model project lives next to this repository.
DEFAULT_PROPAGANDA_DB_PATH = REPO_ROOT.parent / "propaganda-model" / "data" / "propaganda_model.db"


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables.

    This class follows the Architecture.md patterns for configuration management
    and provides type-safe access to all required application settings.
    """

    # RSS Feed Configuration
    rss_nos_url: str = Field(
        default="https://feeds.nos.nl/nosnieuwsalgemeen",
        description="RSS feed URL for NOS news"
    )
    rss_nunl_url: str = Field(
        default="https://www.nu.nl/rss/Algemeen",
        description="RSS feed URL for NU.nl news"
    )
    rss_ad_url: str = Field(
        default="https://www.ad.nl/home/rss.xml",
        description="RSS feed URL for AD.nl news"
    )
    rss_rtl_url: str = Field(
        default="https://www.rtl.nl/rss.xml",
        description="RSS feed URL for RTL Nieuws"
    )
    rss_telegraaf_url: str = Field(
        default="https://www.telegraaf.nl/rss",
        description="RSS feed URL for De Telegraaf"
    )
    rss_volkskrant_url: str = Field(
        default="https://www.volkskrant.nl/voorpagina/rss.xml",
        description="RSS feed URL for de Volkskrant"
    )
    rss_parool_url: str = Field(
        default="https://www.parool.nl/voorpagina/rss.xml",
        description="RSS feed URL for Het Parool"
    )
    rss_anderekrant_url: str = Field(
        default="https://deanderekrant.nl/feed/",
        description="RSS feed URL for De Andere Krant"
    )
    rss_trouw_url: str = Field(
        default="https://www.trouw.nl/voorpagina/rss.xml",
        description="RSS feed URL for Trouw"
    )
    rss_geenstijl_url: str = Field(
        default="https://www.geenstijl.nl/feeds/recent.atom",
        description="Atom feed URL for GeenStijl"
    )
    rss_nieuwrechts_url: str = Field(
        default="https://nieuwrechts.nl/rss",
        description="RSS feed URL for NieuwRechts"
    )
    rss_dagelijksestandaard_url: str = Field(
        # /feed/ answers 308 to /feed, which is a 404; the homepage links this RSS 2.0 feed
        default="https://www.dagelijksestandaard.nl/sitemap/news.xml",
        description="RSS feed URL for De Dagelijkse Standaard"
    )
    rss_indepen_url: str = Field(
        default="https://indepen.eu/feed/",
        description="RSS feed URL for INDEPEN (the full text is in the feed)"
    )
    rss_ninefornews_url: str = Field(
        default="https://www.ninefornews.nl/feed/",
        description="RSS feed URL for NineForNews"
    )
    rss_eenblikopdenos_url: str = Field(
        default="https://www.youtube.com/feeds/videos.xml?channel_id=UCpsU4OfNLGVyTmKs4Ir28LQ",
        description="YouTube channel feed of Een Blik op de NOS (X answers 403 since 2025-12)"
    )

    # Twitter API Configuration (for @eenblikopdenos). Not read since 2026-10-08: Een Blik op de NOS
    # comes from its YouTube channel. Kept so a .env that still sets them stays valid
    twitter_api_key: str | None = Field(
        default=None,
        description="Twitter API Key (Consumer Key)"
    )
    twitter_api_secret: str | None = Field(
        default=None,
        description="Twitter API Secret (Consumer Secret)"
    )
    twitter_bearer_token: str | None = Field(
        default=None,
        description="Twitter API v2 Bearer Token for fetching tweets"
    )
    twitter_access_token: str | None = Field(
        default=None,
        description="Twitter Access Token (for user-level auth)"
    )
    twitter_access_secret: str | None = Field(
        default=None,
        description="Twitter Access Token Secret"
    )
    twitter_eenblikopdenos_user_id: str = Field(
        default="1636133602575499266",
        description="Twitter user ID for @eenblikopdenos account"
    )

    # Scheduler Configuration
    scheduler_interval_minutes: int = Field(
        default=15,
        ge=1,
        le=1440,
        description="Interval in minutes for RSS feed polling"
    )
    insight_backfill_interval_minutes: int = Field(
        default=15,
        ge=5,
        le=1440,
        description="Interval in minutes for backfilling missing LLM insights"
    )
    insight_backfill_batch_size: int = Field(
        default=30,
        ge=1,
        le=100,
        description="Maximum number of events to process per backfill run"
    )
    international_enrichment_interval_hours: int = Field(
        default=2,
        ge=1,
        le=24,
        description="Interval in hours for automatic international enrichment"
    )
    international_enrichment_batch_size: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Maximum number of events to enrich per scheduled run"
    )
    international_enrichment_max_per_country: int = Field(
        default=5,
        ge=1,
        le=10,
        description="Maximum articles to fetch per country during enrichment"
    )
    # World press (Story 14.54 D, 2026-12-08): news abroad that at least this many Dutch outlets
    # bring is also searched in the US, British, German and French editions of Google News, keeping
    # only the outlets of backend/app/data/world_press.yaml. Each find costs one digest (Article
    # Digest), hence the cap per news item
    international_world_press_enabled: bool = Field(
        default=True,
        description="Search the world press (world_press.yaml) for news abroad",
    )
    international_world_press_min_outlets: int = Field(
        default=2,
        ge=1,
        le=20,
        description="Distinct Dutch outlets (no talk shows) a news item needs before the world press is searched",
    )
    international_world_press_max: int = Field(
        default=3,
        ge=0,
        le=10,
        description="At most this many world-press articles per news item",
    )
    # One LLM check per news item before anything foreign is added (2026-12-09): a dry run of 12
    # items got 77 of 77 right for single occurrences, but 0 of 8 and 4 of 13 for items that are one
    # step of a longer story (the company's claim, the accusation), because the search also finds
    # the earlier and later steps and no word rule tells them apart
    international_check_enabled: bool = Field(
        default=True,
        description="Let the LLM judge per headline whether it reports the item's occurrence",
    )
    international_max_per_country: int = Field(
        default=3,
        ge=1,
        le=10,
        description="At most this many articles per searched country (judged the same news)",
    )

    # Bias Analysis Scheduler Configuration (Epic 10)
    bias_analysis_scheduler_enabled: bool = Field(
        default=False,
        description="Enable scheduled bias analysis job (default disabled to save LLM costs)"
    )
    bias_analysis_interval_hours: int = Field(
        default=6,
        ge=1,
        le=24,
        description="Interval in hours for scheduled bias analysis"
    )
    bias_analysis_batch_size: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of articles to analyze per scheduled run"
    )
    # Gekleurde zinnen op verzoek (Story 10.7): a paying user or the admin starts the bias
    # analysis of one news item in the app (table bias_requests, migration 019)
    bias_request_enabled: bool = Field(
        default=True,
        description="Scheduled job that runs the bias analyses requested in the app"
    )
    bias_request_interval_seconds: int = Field(
        default=5,
        ge=2,
        le=3600,
        description="How often the bias request job looks whether the website signalled a request"
    )
    bias_request_fallback_seconds: int = Field(
        default=300,
        ge=10,
        le=3600,
        description="While the backend listens to Supabase, it looks at the queue only this often"
    )
    # Vind meer op X (Story 14.50): a paying user or the admin starts the search for posts about
    # one news item in the app (table post_searches, migration 032)
    post_search_enabled: bool = Field(
        default=True,
        description="Scheduled job that runs the searches for posts requested in the app"
    )
    post_search_interval_seconds: int = Field(
        default=5,
        ge=2,
        le=3600,
        description="How often the post search job looks whether the website signalled a request"
    )
    post_search_fallback_seconds: int = Field(
        default=300,
        ge=10,
        le=3600,
        description="While the backend listens to Supabase, it looks at the queue only this often"
    )
    # Bron voorstellen (Story 14.42): readers give the web address of a newspaper or website they
    # miss (table source_suggestions, migration 027); the backend notes what is there. No AI
    # Conflicten (Story 14.61): Wikipedia's list (the class) and UCDP's deaths per month, once a
    # week; no AI, no news (it goes on while the news is paused)
    conflict_sources_enabled: bool = Field(
        default=True,
        description="Scheduled job that checks Wikipedia's list of conflicts and UCDP's deaths"
    )
    source_suggestions_enabled: bool = Field(
        default=True,
        description="Scheduled job that checks the sites readers asked for (reachable, feed, text)"
    )
    source_suggestions_interval_minutes: int = Field(
        default=5,
        ge=1,
        le=1440,
        description="How often the job looks in Supabase for sites it has not checked yet"
    )
    source_suggestions_batch_size: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Sites checked per run"
    )
    bias_request_article_cap: int = Field(
        default=16,
        ge=1,
        le=50,
        description=(
            "Articles analysed per request (one LLM call each): the newest of every Dutch outlet "
            "first, articles that have an analysis are skipped"
        ),
    )

    # Foreign article digest (Epic 11, "Wat schreef …?"): Google News only gives the headline,
    # so the text is fetched from the publisher and the LLM stores a Dutch gist
    article_digest_enabled: bool = Field(
        default=True,
        description="Scheduled job that fetches foreign article texts and stores a Dutch LLM gist"
    )
    article_digest_interval_minutes: int = Field(
        default=15,
        ge=5,
        le=1440,
        description="Interval in minutes for the article digest job"
    )
    article_digest_batch_size: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of foreign articles to digest per scheduled run"
    )
    article_digest_max_age_hours: int = Field(
        default=72,
        ge=1,
        le=720,
        description="The scheduled job only digests foreign articles added in the last N hours "
        "(older ones via POST /admin/trigger/article-digests)"
    )
    article_digest_text_chars: int = Field(
        default=6000,
        ge=500,
        le=20000,
        description="Characters of article text sent to the LLM"
    )

    # Buitenlandse krant als bron (Story 14.57): a foreign article is added only with its text
    foreign_min_words: int = Field(
        default=150,
        ge=0,
        le=2000,
        description="A foreign article (Google News, a foreign feed) is added only when its page "
        "gives at least this many words of text (a closed or paid page gives fewer)"
    )
    foreign_reanalyse_hours: int = Field(
        default=72,
        ge=1,
        le=168,
        description="Story 14.57: a foreign paper with a text that joins after the analysis starts "
        "one more analysis only while the item's news is at most this old",
    )

    # Buitenlandse outlets via hun feed (Story 9.8): backend/app/data/foreign_feeds.yaml
    foreign_feeds_enabled: bool = Field(
        default=False,
        description="Scheduled job that reads the foreign outlets' feeds and links an article to the "
        "Dutch news item with the same news (embedding candidates, one LLM verdict)"
    )
    foreign_feeds_interval_minutes: int = Field(
        default=15,
        ge=5,
        le=1440,
        description="Interval in minutes for the foreign feeds job"
    )
    foreign_feeds_max_asks: int = Field(
        default=30,
        ge=0,
        le=500,
        description="At most this many LLM verdicts per run (all outlets together); the rest waits "
        "for the next run"
    )

    # Aan tafel (Story 14.46): talk shows on YouTube, backend/app/data/talkshows.yaml. Whether a
    # topic may start its own news item and whether the analysis reads it are switches in Beheer
    # (llm_config talkshow_start_items, talkshow_reanalyse), read every run
    talkshows_enabled: bool = Field(
        default=False,
        description="Scheduled job that reads the talk shows' YouTube captions, splits them into "
        "topics with a piece each (LLM) and links each topic to the news item it is about"
    )
    talkshows_interval_minutes: int = Field(
        default=15, ge=5, le=1440, description="Interval in minutes for the talk show job"
    )
    talkshows_max_transcripts: int = Field(
        default=10,
        ge=0,
        le=100,
        description="At most this many captions fetched per run (YouTube refuses an address that "
        "asks too many); the rest waits for the next run"
    )
    talkshows_max_asks: int = Field(
        default=20,
        ge=0,
        le=500,
        description="At most this many LLM calls per run (topic splits and verdicts together)"
    )
    talkshows_min_seconds: int = Field(
        default=90, ge=0, le=3600, description="Shorter videos are left out (a teaser, a clip)"
    )
    talkshows_max_minutes: int = Field(
        default=30,
        ge=1,
        le=240,
        description="Longer videos are left out (a whole episode or podcast: many topics, many tokens)"
    )
    talkshows_gemini_daily: int = Field(
        default=15,
        ge=0,
        le=1000,
        description="Videos a day (Pacific day, as Gemini's free tier counts) whose spoken text "
        "Gemini writes when YouTube refuses the captions or they are off; 0 = never. The free tier "
        "gives 20 requests a day per model and the voice search's check uses the same model"
    )
    talkshows_gemini_model: str = Field(
        default="gemini-3.5-flash",
        description="Gemini model that writes a talk show's spoken text from the YouTube link"
    )

    # Journalistieke maatstaven (Story 14.44): the critical analysis also gives per article the
    # accusations with their reaction (Leidraad B.3) and opinions in the own voice (C). Off: measured
    # 2026-11-24, the rest of the analysis shrank by a third; the owner decides. On also needs the
    # block of backend/app/llm/templates/standards_block.txt in llm_config.prompt_critical
    standards_enabled: bool = Field(
        default=False,
        description="Ask the journalistic standards in the critical analysis (Story 14.44)"
    )

    # Zelfde tekst (Epic 14, Story 14.27): articles of one news item that are the same text
    # (agency copy, or shared by the titles of one publisher), per link in
    # event_articles.scoring_breakdown.copy. No LLM: a comparison of the texts
    copy_detection_enabled: bool = Field(
        default=True,
        description="Scheduled job that groups the articles of a news item that are the same text"
    )
    copy_detection_interval_seconds: int = Field(
        default=60,
        ge=10,
        le=3600,
        description="How often the job compares the news items whose articles changed"
    )
    copy_detection_window_hours: int = Field(
        default=72,
        ge=1,
        le=8760,
        description="The job compares news items that got an article in the last N hours "
        "(older ones via POST /admin/trigger/copy-detection?hours=…)"
    )
    # Achtergrondstukken (Epic 14, Story 14.29): documents in Bron of Open State about a news item,
    # searched with the terms of the factual analysis (no extra LLM call)
    background_documents_enabled: bool = Field(
        default=True,
        description="Scheduled job that searches the analysis's search terms in Bron (api.bron.live)"
    )
    background_documents_interval_minutes: int = Field(
        default=15,
        ge=1,
        le=1440,
        description="How often the job searches news items with new search terms"
    )
    background_documents_batch_size: int = Field(
        default=20,
        ge=1,
        le=500,
        description=(
            "News items searched per run (per term a Bron and an officielebekendmakingen.nl call,"
            " plus their linked documents)"
        )
    )
    # Overheidsstukken in de analyse (Story 14.51): with the switch documents_in_analysis in Beheer
    # the analysis reads the documents tied to the news, and an item whose analysis came before
    # such a document gets one more analysis (Insight Backfill)
    document_reanalyse_hours: int = Field(
        default=72,
        ge=1,
        le=720,
        description="A news item gets its one extra analysis for a document only this many hours"
        " after it was first seen",
    )
    document_reanalyse_daily: int = Field(
        default=10,
        ge=0,
        le=500,
        description="Extra analyses for a document per 24 hours, at most",
    )
    # Officiële bronnen (Stories 14.33/14.34): Kamervragen that cite an article, the Kamer's votes
    # on motions in the Tijdlijn, press releases of the Rijksoverheid quoted word for word
    official_sources_enabled: bool = Field(
        default=True,
        description="Scheduled job that reads new Kamervragen, votes and Rijksoverheid releases",
    )
    official_sources_interval_minutes: int = Field(
        default=15,
        ge=5,
        le=1440,
        description="How often the job looks for new Kamervragen and press releases",
    )
    press_releases_politie_enabled: bool = Field(
        default=True,
        description="Read the Politie's news (Story 14.39) from its open data API through the "
        "Playwright browser (politie.nl refuses plain HTTP clients)",
    )
    official_sources_window_days: int = Field(
        default=4,
        ge=1,
        le=90,
        description="Kamervragen and releases of the last N days are read (older ones via "
        "POST /admin/trigger/official-sources?days=…)",
    )
    copy_cluster_min_probability: float = Field(
        default=0.5,
        ge=0.05,
        le=0.99,
        description="Two articles join one group from this chance that they are copies of one text",
    )

    # Stemmen zoeken (Epic 14, Story 14.10): AI search for a voice that is missing, queued by the
    # admin in the app (table voice_searches, migration 009)
    voice_search_enabled: bool = Field(
        default=True,
        description="Scheduled job that runs the AI searches for missing voices queued in the app"
    )
    voice_search_interval_seconds: int = Field(
        default=5,
        ge=2,
        le=3600,
        description=(
            "How often the voice search job looks at its queue, in seconds: the app cannot reach "
            "the backend, so a queued search waits this long at most"
        )
    )
    voice_search_fallback_seconds: int = Field(
        default=300,
        ge=10,
        le=3600,
        description=(
            "While the backend listens to Supabase for new searches and reviews (Story INFRA-2), "
            "it looks at the queue in Supabase only this often (a missed signal)"
        ),
    )
    voice_search_web_timeout_seconds: float = Field(
        default=60.0,
        ge=5.0,
        le=300.0,
        description="Timeout of one call to the search model (llm_config provider_voice_web)"
    )
    voice_search_web_thinking_budget: Optional[int] = Field(
        default=1024,
        ge=0,
        le=24576,
        description=(
            "Thinking tokens of the Gemini search model (empty = the model decides: 15-25 s; "
            "1024: 5-17 s and as many finds in the test of 2026-10-08; 0: 2-6 s, fewer finds)"
        ),
    )
    voice_search_batch_size: int = Field(
        default=2,
        ge=1,
        le=10,
        description="Maximum number of queued searches per scheduled run"
    )

    # Claude Code as LLM provider (llm_config value "claude-code" or "claude-code:<model>"): the
    # local `claude` CLI with the login of the user running the backend, not an API key
    claude_code_bin: str = Field(
        default="claude",
        description="The Claude Code command (path or name on PATH)"
    )
    claude_code_model: Optional[str] = Field(
        default="haiku",
        description=(
            "Model when llm_config says only 'claude-code' (owner 2026-10-14: haiku, the subscription "
            "ran out on Sonnet); empty = the CLI default"
        ),
    )
    claude_code_timeout_seconds: int = Field(
        default=600,
        ge=30,
        le=3600,
        description="Seconds one Claude Code call may take"
    )
    claude_code_max_parallel: int = Field(
        default=2,
        ge=1,
        le=8,
        description="Claude Code calls that may run at the same time"
    )
    claude_code_effort: Optional[str] = Field(
        default="medium",
        pattern="^(low|medium|high|xhigh|max)$",
        description=(
            "Effort of every Claude Code call (owner 2026-10-09: medium on all steps); empty = the "
            "model's default, which may be high for Haiku"
        ),
    )

    # AI-gebruik on the admin dashboard: every LLM call (tokens per provider, model and step) is
    # kept in the local database (llm_usage), with Claude's subscription limits
    llm_usage_flush_seconds: int = Field(
        default=60,
        ge=5,
        le=3600,
        description="Seconds between writes of the noted LLM calls to the local database"
    )
    llm_usage_retention_days: int = Field(
        default=90,
        ge=1,
        le=3650,
        description="Days the noted LLM calls are kept"
    )
    gemini_free_daily_requests: int = Field(
        default=20,
        ge=0,
        description=(
            "Requests a day per model in Gemini's free tier (resets at midnight Pacific time); "
            "0 = no limit shown"
        ),
    )

    # Database Configuration
    database_url: str = Field(
        default="sqlite+aiosqlite:///./data/db.sqlite",
        description="SQLAlchemy database URL (Supabase PostgreSQL in production)"
    )
    # The Supabase pooler in session mode allows 15 clients for the whole project. Beyond that it
    # refuses new ones (EMAXCONNSESSION) and work that needs the database, such as an analysis,
    # fails within seconds. Pool size + overflow stays below 15; a busy moment waits for a free
    # connection (pool timeout) instead. With the local database (INFRA-2) the limit is that of
    # the Supabase pool (SUPABASE_POOL_SIZE) instead.
    database_pool_size: int = Field(
        default=6,
        description="Connections the backend keeps open to the database",
    )
    database_max_overflow: int = Field(
        default=6,
        description="Extra connections at busy moments (pool size + overflow < 15)",
    )

    # Local working database (Story INFRA-2). With SUPABASE_DATABASE_URL set, DATABASE_URL is a local
    # Postgres with everything and Supabase holds only what the website shows. The backend
    # publishes changes there (writing costs no egress) and reads only what the website writes
    # there (voice searches, access codes, shared entries, research requests).
    supabase_database_url: str = Field(
        default="",
        description="Supabase PostgreSQL that the website reads; empty = DATABASE_URL is Supabase",
    )
    supabase_pool_size: int = Field(
        default=2,
        ge=1,
        le=6,
        description="Connections the backend keeps open to Supabase (the pooler allows 15 in all)",
    )
    supabase_max_overflow: int = Field(
        default=2,
        ge=0,
        le=6,
        description="Extra connections to Supabase at busy moments",
    )
    publish_enabled: bool = Field(
        default=True,
        description="Publish changes of the local database to Supabase (needs SUPABASE_DATABASE_URL)",
    )
    publish_interval_seconds: int = Field(
        default=10,
        ge=2,
        le=3600,
        description=(
            "How often the backend looks for changes to publish, in seconds (a local check; "
            "Supabase is only written when something changed)"
        ),
    )
    publish_window_days: int = Field(
        default=45,
        ge=0,
        le=3650,
        description=(
            "Supabase holds the news of the last N days (first seen), active items and items "
            "readers wrote to; older news is removed there and stays local. 0 = everything"
        ),
    )
    publish_batch_rows: int = Field(
        default=500,
        ge=10,
        le=5000,
        description="Rows per statement when publishing to Supabase",
    )
    local_backup_enabled: bool = Field(
        default=True,
        description="Event maintenance makes a daily pg_dump of the local working database",
    )
    local_backup_dir: str = Field(
        default="data/local-db/backups",
        description="Where the daily backups of the local working database go",
    )
    local_backup_keep: int = Field(
        default=7,
        ge=1,
        le=60,
        description="Daily backups kept",
    )
    pg_dump_path: str = Field(
        default=str(Path.home() / ".local/share/news-aggregator/postgres17/bin/pg_dump"),
        description="pg_dump of the local Postgres (the same major version as the server)",
    )

    # ML and AI Configuration
    embedding_model_name: str = Field(
        default="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        description="Embedding model for article vectorization",
    )
    embedding_dimension: int = Field(
        default=384,
        ge=64,
        le=2048,
        description="Dimensionality of article embeddings used throughout event detection",
    )
    model_cache_dir: str = Field(
        default="data/models",
        description="Directory where ML models and caches are stored",
    )
    tfidf_cache_path: str = Field(
        default="data/models/tfidf_vectorizer.joblib",
        description="File path for persisted TF-IDF vectorizer",
    )
    tfidf_max_features: int = Field(
        default=6000,
        ge=500,
        le=20000,
        description="Maximum features retained by the TF-IDF vectorizer",
    )
    spacy_model_name: str = Field(
        default="nl_core_news_lg",
        description="spaCy model used for Dutch NLP tasks",
    )

    # LLM Provider Configuration
    llm_provider: str = Field(
        default="mistral",
        description="Primary LLM provider (mistral, openai)"
    )
    llm_prompt_article_cap: int = Field(
        default=16,
        ge=3,
        le=20,
        description="Maximum number of articles included in an LLM prompt",
    )
    angle_groups_max: int = Field(
        default=4,
        ge=0,
        le=8,
        description=(
            "A simple division of the angles (Story 14.41): with more angle groups than this the "
            "model merges the ones that look most alike, in one small call (0 = leave them)"
        ),
    )
    llm_prompt_max_characters: int = Field(
        default=20000,
        ge=2000,
        le=25000,
        description="Hard cap on character length for generated LLM prompts",
    )
    llm_model_name: str = Field(
        default="mistral-small-latest",
        description="Default model used for LLM insight generation",
    )
    llm_temperature: float = Field(
        default=0.2,
        ge=0.0,
        le=1.0,
        description="Sampling temperature applied to LLM requests",
    )
    llm_api_base_url: str = Field(
        default="https://api.mistral.ai/v1",
        description="Base URL for the configured LLM provider API",
    )
    llm_api_timeout_seconds: float = Field(
        default=120.0,
        ge=1.0,
        le=300.0,
        description="Request timeout (in seconds) for LLM API calls",
    )
    llm_api_max_retries: int = Field(
        default=3,
        ge=0,
        le=6,
        description="Maximum retry attempts for transient LLM API failures",
    )
    llm_api_retry_backoff_seconds: float = Field(
        default=2.0,
        ge=0.0,
        le=30.0,
        description="Base backoff delay (seconds) between LLM retry attempts",
    )

    # API Keys (optional, will be validated when needed)
    mistral_api_key: Optional[str] = Field(
        default=None,
        description="Mistral API key for LLM services"
    )
    deepseek_api_key: Optional[str] = Field(
        default=None,
        description="DeepSeek API key for critical analysis (higher quality reasoning)"
    )
    openai_api_key: Optional[str] = Field(
        default=None,
        description="OpenAI API key for LLM services"
    )
    tavily_api_key: Optional[str] = Field(
        default=None,
        description="Tavily API key for web search"
    )

    # DeepSeek Configuration
    deepseek_model_name: str = Field(
        default="deepseek-chat",
        description="DeepSeek model name"
    )
    deepseek_reasoner_model_name: str = Field(
        default="deepseek-reasoner",
        description="DeepSeek Reasoner model (R1) for deeper analysis"
    )
    deepseek_api_base_url: str = Field(
        default="https://api.deepseek.com/v1",
        description="Base URL for DeepSeek API"
    )
    deepseek_timeout_seconds: float = Field(
        default=300.0,
        ge=30.0,
        le=600.0,
        description="Request timeout for DeepSeek API (longer than default, DeepSeek is slow)"
    )

    # Gemini Configuration
    gemini_api_key: Optional[str] = Field(
        default=None,
        description="Google Gemini API key (free tier: 1500 requests/day)"
    )
    gemini_model_name: str = Field(
        default="gemini-2.5-flash",
        description="Gemini model name (gemini-2.5-flash for free tier)"
    )

    # Op X (Story 14.50): the key of xAI's API, whose x_search finds posts on X. Only the pilot
    # uses it (scripts/measure_x_sources.py); the backend itself searches nothing on X. Declared
    # here because a key in .env that the settings do not know stops every start
    xai_api_key: Optional[str] = Field(
        default=None,
        description="xAI API key for the pilot's search on X (Grok x_search, paid per post read)",
    )

    # Logging Configuration
    log_level: str = Field(
        default="INFO",
        description="Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)"
    )

    # Event Detection / Vector Index Configuration
    vector_index_path: str = Field(
        default="data/vector_index.bin",
        description="Filesystem path to the persisted hnswlib index",
    )
    vector_index_metadata_path: str = Field(
        default="data/vector_index.meta.json",
        description="Path for JSON metadata describing the vector index",
    )
    vector_index_max_elements: int = Field(
        default=20000,
        ge=1024,
        le=200000,
        description="Initial capacity for the vector index graph",
    )
    vector_index_m: int = Field(
        default=16,
        ge=4,
        le=64,
        description="hnswlib M parameter controlling graph connectivity",
    )
    vector_index_ef_construction: int = Field(
        default=200,
        ge=32,
        le=800,
        description="hnswlib ef_construction parameter for build accuracy",
    )
    vector_index_ef_search: int = Field(
        default=64,
        ge=16,
        le=512,
        description="hnswlib ef_search parameter balancing latency and recall",
    )
    event_candidate_top_k: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of candidate events returned per query",
    )
    event_candidate_time_window_days: int = Field(
        default=7,
        ge=1,
        le=60,
        description="Only events updated within this window are considered active",
    )
    event_retention_days: int = Field(
        default=14,
        ge=1,
        le=90,
        description="Archive events that have been inactive beyond this many days",
    )
    event_maintenance_interval_hours: int = Field(
        default=24,
        ge=1,
        le=168,
        description="Interval in hours for periodic event maintenance tasks",
    )
    event_index_rebuild_on_drift: bool = Field(
        default=True,
        description="Trigger a full vector index rebuild when drift is detected",
    )
    storage_prune_enabled: bool = Field(
        default=True,
        description=(
            "Event maintenance clears working data the app never reads: embedding and tf-idf of "
            "articles that are only in archived events, and old raw LLM responses"
        ),
    )
    raw_llm_response_retention_days: int = Field(
        default=7,
        ge=1,
        le=365,
        description="Keep raw LLM responses (llm_insights, article_bias_analyses) this many days",
    )
    insight_history_days: int = Field(
        default=60,
        ge=1,
        le=3650,
        description=(
            "Keep analyses that a newer one overwrote (llm_insight_history, local only, Story "
            "14.58) this many days"
        ),
    )
    event_score_weight_embedding: float = Field(
        default=0.6,
        ge=0.0,
        le=1.0,
        description="Weight applied to embedding cosine similarity when scoring events",
    )
    event_score_weight_tfidf: float = Field(
        default=0.3,
        ge=0.0,
        le=1.0,
        description="Weight applied to TF-IDF cosine similarity when scoring events",
    )
    event_score_weight_entities: float = Field(
        default=0.1,
        ge=0.0,
        le=1.0,
        description="Weight applied to entity overlap when scoring events",
    )
    event_score_threshold: float = Field(
        default=0.82,
        ge=0.0,
        le=1.0,
        description="Minimum hybrid score required to link an article to an existing event",
    )
    event_score_time_decay_half_life_hours: float = Field(
        default=48.0,
        ge=0.0,
        le=168.0,
        description="Half-life in hours for time decay applied to stale events (0 disables)",
    )
    event_score_time_decay_floor: float = Field(
        default=0.35,
        ge=0.0,
        le=1.0,
        description="Lower bound for the time decay multiplier to prevent scores dropping to zero",
    )
    event_llm_enabled: bool = Field(
        default=True,
        description="Enable LLM-based final decision for event assignment from top candidates",
    )
    event_llm_top_n: int = Field(
        default=4,
        ge=1,
        le=10,
        description=(
            "Number of candidate events the LLM sees for its final decision (best score first, "
            "then the same headline; Story 14.54: with 2, candidates stayed out of view in 50 of "
            "221 verdicts on 2026-11-18/19)"
        ),
    )
    # Tweede blik (Story 14.54): news items of a few Dutch articles judged again a few hours later
    event_second_look_enabled: bool = Field(
        default=False,
        description=(
            "Run the job Event Second Look: active news items of 1 to "
            "EVENT_SECOND_LOOK_MAX_ARTICLES Dutch newspaper articles are judged again once, and "
            "their articles move to the item with the same news (off until its dry run on 15-19 "
            "November passes the gate)"
        ),
    )
    event_second_look_interval_minutes: int = Field(
        default=30, ge=5, le=1440, description="How often the second look runs (minutes)"
    )
    event_second_look_min_age_hours: float = Field(
        default=2,
        ge=0,
        le=72,
        description=(
            "An item is judged again from this age on (hours since first_seen_at): the outlets "
            "that bring the same news have had time to publish"
        ),
    )
    event_second_look_max_age_hours: float = Field(
        default=30,
        ge=1,
        le=240,
        description=(
            "An item older than this (hours since first_seen_at) is no longer judged again; a "
            "backfill judges an item as of first_seen_at plus this many hours"
        ),
    )
    event_second_look_max_articles: int = Field(
        default=3,
        ge=1,
        le=10,
        description=(
            "Only items with at most this many Dutch newspaper articles (no talk show pieces, "
            "supplementary sources or foreign articles) are judged again"
        ),
    )
    event_second_look_max_asks: int = Field(
        default=20,
        ge=1,
        le=500,
        description="At most this many LLM calls per run of the second look",
    )
    event_llm_min_score: float = Field(
        default=0.40,
        ge=0.0,
        le=1.0,
        description="Minimum score required for a candidate to be considered by LLM",
    )
    event_min_entity_overlap: float = Field(
        default=0.05,
        ge=0.0,
        le=1.0,
        description="Minimum entity overlap required to cluster articles (below this, force NEW_EVENT)",
    )
    event_low_entity_llm_threshold: float = Field(
        default=0.15,
        ge=0.0,
        le=1.0,
        description="Entity overlap below this always triggers LLM verification",
    )

    # Exploration / Onderzoeksmodus (Epic 11, Story 11.8)
    exploration_enabled: bool = Field(
        default=True,
        description="Precompute event entities and related events for the exploration UI",
    )
    event_places_enabled: bool = Field(
        default=True,
        description=(
            "Waar speelt het nieuws? (Story 14.38): compute the places of a news item "
            "(event_places) in the exploration refresh"
        ),
    )
    event_coverage_enabled: bool = Field(
        default=True,
        description=(
            "Het beoordelingskader zonder AI (Story 14.49): who speaks where, numbers per outlet, "
            "form and silent main sources (event_coverage) in the exploration refresh"
        ),
    )
    event_coverage_silent_enabled: bool = Field(
        default=False,
        description=(
            "Story 14.49: also store the main sources without an article in a news item. Off: "
            "measured 2026-12-06, the feeds carry only part of what an outlet publishes, so no "
            "article in the database is not silence"
        ),
    )
    exploration_entities_max_per_event: int = Field(
        default=40,
        ge=1,
        le=200,
        description="Maximum number of canonical entities stored per event",
    )
    related_events_top_k: int = Field(
        default=12,
        ge=1,
        le=50,
        description="Maximum number of related events stored per event",
    )
    related_events_min_score: float = Field(
        default=0.30,
        ge=0.0,
        le=1.0,
        description="Minimum relation score for a related event to be stored",
    )
    related_events_weight_embedding: float = Field(
        default=0.55,
        ge=0.0,
        le=1.0,
        description="Weight of centroid cosine similarity in the relation score",
    )
    related_events_weight_entities: float = Field(
        default=0.35,
        ge=0.0,
        le=1.0,
        description="Weight of idf-weighted entity overlap in the relation score",
    )
    related_events_weight_countries: float = Field(
        default=0.10,
        ge=0.0,
        le=1.0,
        description="Weight of detected-country Jaccard overlap in the relation score",
    )
    exploration_refresh_timeout_seconds: int = Field(
        default=300,
        ge=10,
        le=3600,
        description="Timeout for the exploration refresh that runs after event maintenance",
    )

    # Propagandamodel-koppeling (Epic 11, Story 11.17)
    propaganda_db_path: str = Field(
        default=str(DEFAULT_PROPAGANDA_DB_PATH),
        description=(
            "Path to the propaganda-model SQLite database (opened read-only). Relative paths "
            "are resolved from the repository root; empty means the sibling default."
        ),
    )
    propaganda_sync_enabled: bool = Field(
        default=True,
        description="Sync the approved propaganda-model graph to the pm_* tables",
    )
    propaganda_sync_interval_minutes: int = Field(
        default=60,
        ge=5,
        le=1440,
        description="Interval of the propaganda-model sync job (only syncs when the file changed)",
    )

    # Wie is dit? (Epic 12): research of named entities by the propaganda-model agents
    entity_research_enabled: bool = Field(
        default=True,
        description="Triage names in the news and queue research targets in the propaganda model",
    )
    entity_research_interval_minutes: int = Field(
        default=15,
        ge=5,
        le=1440,
        description="Interval of the entity research job (triage, queue, status, rounds)",
    )
    entity_research_lookback_days: int = Field(
        default=7,
        ge=1,
        le=90,
        description="Only names of events updated within this many days are triaged automatically",
    )
    entity_research_min_pm_relations: int = Field(
        default=3,
        ge=1,
        le=50,
        description="Names with fewer approved propaganda-model relations are researched",
    )
    entity_research_auto_threshold: float = Field(
        default=60.0,
        ge=0.0,
        le=200.0,
        description="Minimum priority for automatic research (without a tap in the app)",
    )
    entity_research_daily_targets: int = Field(
        default=300,
        ge=0,
        le=2000,
        description=(
            "Ceiling on automatic research targets queued per day (12 until 2026-11-17; the "
            "queue size and the scout's brakes in the propaganda model now set the pace)"
        ),
    )
    entity_research_queue_size: int = Field(
        default=15,
        ge=1,
        le=500,
        description=(
            "Automatic research targets that may wait in the propaganda model at once: every "
            "cycle tops the queue up with the names of the newest news (the scout takes 3 a round)"
        ),
    )
    entity_research_daily_writers: int = Field(
        default=5,
        ge=0,
        le=2000,
        description=(
            "Writers of articles (Story 14.60) that go before the other names per day: past "
            "this number a writer takes only a place of the queue no other name asks for (the "
            "scout finished 13 to 20 targets a day, and a writer outranks a name of the news)"
        ),
    )
    entity_research_daily_requests: int = Field(
        default=30,
        ge=0,
        le=500,
        description="Maximum research targets per day that come from taps in the app",
    )
    entity_research_cooldown_days: int = Field(
        default=30,
        ge=1,
        le=365,
        description="Days after which a name with still too few relations may be researched again",
    )
    entity_research_max_articles: int = Field(
        default=8,
        ge=1,
        le=20,
        # 8 since 2026-10-19 (local database, no egress): Kandinsky's title was in the sixth article
        description="Articles read per person for role cues (only the first 6000 characters)",
    )
    entity_research_triage_batch: int = Field(
        default=200,
        ge=10,
        le=5000,
        description="Maximum names triaged per run",
    )
    entity_research_wikidata_enabled: bool = Field(
        default=True,
        description=(
            "Look up persons without a role cue in Wikidata: athletes, artists and fictional "
            "characters are not sent to the propaganda model"
        ),
    )
    entity_research_wikidata_per_cycle: int = Field(
        default=20,
        ge=0,
        le=500,
        description="Maximum Wikidata lookups per entity research cycle (tapped names first)",
    )
    entity_research_wikidata_seconds_per_cycle: int = Field(
        default=60,
        ge=5,
        le=600,
        description="Time the Wikidata lookups may take per cycle (the requests are paced)",
    )
    entity_research_wikidata_contact: str = Field(
        default="",
        description=(
            "E-mail address or URL for the Wikidata User-Agent: Wikimedia allows 200 requests a "
            "minute with it, 10 without"
        ),
    )
    pm_api_base_url: str = Field(
        # 127.0.0.1, not localhost: on macOS "localhost" may resolve to ::1 first, where port 5000
        # belongs to the AirPlay receiver (httpx then hangs); the pm server listens on IPv4
        default="http://127.0.0.1:5000",
        description="Base URL of the local propaganda-model server (REST API)",
    )
    pm_agent_token_path: str = Field(
        default="",
        description=(
            "Token file of the propaganda-model account nieuws-agent; empty means "
            "<propaganda-model>/data/tokens/nieuws-agent.token"
        ),
    )
    # The propaganda model schedules the rounds of its agents itself (since 2026-10-07); these
    # only serve the admin status (LinkedIn brake, active hours)
    nieuws_scout_active_start_hour: int = Field(
        default=8, ge=0, le=23, description="Pm agent rounds only from this local hour"
    )
    nieuws_scout_active_end_hour: int = Field(
        default=22, ge=1, le=24, description="Pm agent rounds only until this local hour"
    )
    nieuws_scout_python: str = Field(
        default="python3", description="Python used to run the propaganda-model scripts"
    )

    # Dun bewijs (Epic 14, Story 14.13): evidence research for thin propaganda-model links
    evidence_research_enabled: bool = Field(
        default=True,
        description=(
            "Queue thin links that readers see under 'Wie zit erachter?' as research targets in "
            "the propaganda model and pull the outcome (requires migration 011)"
        ),
    )
    evidence_research_interval_minutes: int = Field(
        default=15,
        ge=5,
        le=1440,
        description="Interval of the evidence research job (status, queue, rounds)",
    )
    evidence_research_daily_targets: int = Field(
        default=6,
        ge=0,
        le=200,
        description="Maximum links queued for evidence research per day",
    )
    evidence_research_request_window_days: int = Field(
        default=7,
        ge=1,
        le=90,
        description="Only links requested by the app within this many days are queued",
    )
    evidence_research_cooldown_days: int = Field(
        default=30,
        ge=1,
        le=365,
        description="Days after which a link that is still thin may be researched again",
    )
    @field_validator("propaganda_db_path", mode="before")
    @classmethod
    def _resolve_propaganda_db_path(cls, value: object) -> str:
        """Empty -> sibling default; relative -> resolved from the repository root."""

        raw = str(value).strip() if value is not None else ""
        if not raw:
            return str(DEFAULT_PROPAGANDA_DB_PATH)
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = (REPO_ROOT / path).resolve()
        return str(path)

    # CORS Configuration
    frontend_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000",
        description="Comma-separated list of allowed frontend origins"
    )

    model_config = ConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        protected_namespaces=("settings_",),
    )

    @property
    def allowed_origins(self) -> list[str]:
        """Parse frontend_origins into a list of allowed CORS origins."""
        return [origin.strip() for origin in self.frontend_origins.split(",") if origin.strip()]

    @property
    def propaganda_project_dir(self) -> Path:
        """Root of the propaganda-model project (<root>/data/propaganda_model.db)."""
        return Path(self.propaganda_db_path).parent.parent

    @property
    def pm_agent_token_file(self) -> Path:
        """Token file of the propaganda-model account nieuws-agent."""
        raw = self.pm_agent_token_path.strip()
        if raw:
            path = Path(raw).expanduser()
            return path if path.is_absolute() else (REPO_ROOT / path).resolve()
        return self.propaganda_project_dir / "data" / "tokens" / "nieuws-agent.token"

    @property
    def has_mistral_key(self) -> bool:
        """Check if Mistral API key is available."""
        return bool(self.mistral_api_key)

    @property
    def has_deepseek_key(self) -> bool:
        """Check if DeepSeek API key is available."""
        return bool(self.deepseek_api_key)

    @property
    def has_openai_key(self) -> bool:
        """Check if OpenAI API key is available."""
        return bool(self.openai_api_key)

    @property
    def has_tavily_key(self) -> bool:
        """Check if Tavily API key is available."""
        return bool(self.tavily_api_key)

    @property
    def has_gemini_key(self) -> bool:
        """Check if Gemini API key is available."""
        return bool(self.gemini_api_key)



def get_settings() -> Settings:
    """
    Get application settings instance.

    This function instantiates the Settings class and handles validation errors
    according to the Architecture.md Error Handling Strategy.

    Returns:
        Settings: Validated application settings

    Raises:
        ValidationError: If required environment variables are missing or invalid
    """
    try:
        return Settings()
    except ValidationError as e:
        # Log validation error details for debugging
        print(f"Configuration validation error: {e}", file=sys.stderr)
        raise


def validate_env_cli() -> None:
    """
    CLI command to validate environment configuration.

    This function can be called via: python -m backend.app.core.config --check
    """
    try:
        settings = get_settings()
        print("✅ Environment configuration is valid")
        print(f"Database URL: {settings.database_url}")
        print(f"RSS polling interval: {settings.scheduler_interval_minutes} minutes")
        print(f"LLM provider: {settings.llm_provider}")
        print(f"Mistral API key: {'✅ Set' if settings.has_mistral_key else '❌ Not set'}")
        print(f"OpenAI API key: {'✅ Set' if settings.has_openai_key else '❌ Not set'}")
        print(f"Tavily API key: {'✅ Set' if settings.has_tavily_key else '❌ Not set'}")
        print(f"Log level: {settings.log_level}")
    except ValidationError as e:
        print("❌ Environment configuration is invalid:")
        for error in e.errors():
            field = ".".join(str(loc) for loc in error["loc"])
            print(f"  - {field}: {error['msg']}")
        sys.exit(1)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Configuration validation utility")
    parser.add_argument("--check", action="store_true", help="Validate environment configuration")

    args = parser.parse_args()

    if args.check:
        validate_env_cli()
    else:
        parser.print_help()
