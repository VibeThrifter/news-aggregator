-- Migration: talk show videos the backend read (Story 14.46, "Aan tafel")
--
-- The job "Talkshows" reads the YouTube channels of talkshows.yaml, splits the captions of a video
-- into topics (LLM) and links each topic to the news item it is about. This table remembers every
-- video it read: the topics with their piece and where each went (`parts`), and the captions
-- (`transcript`, cleared after a while). What the website shows is the article of each linked
-- topic (`articles.source_metadata.talkshow`), which is published like every article.
--
-- Local working database only: the website never reads it, so it is not in PUBLISHED_TABLES and
-- does not go to Supabase. The backend also creates the table at startup (create_all); this file
-- is the record. Idempotent.

BEGIN;

CREATE TABLE IF NOT EXISTS talkshow_videos (
    video_id VARCHAR(32) PRIMARY KEY,
    show VARCHAR(64) NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    published_at TIMESTAMPTZ NOT NULL,
    duration INTEGER,
    status VARCHAR(32) NOT NULL,
    transcript JSONB,
    parts JSONB,
    model VARCHAR(64),
    read_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_talkshow_videos_published ON talkshow_videos (published_at);

COMMIT;
