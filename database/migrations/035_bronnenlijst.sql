-- Migration: one list of sources in Beheer (INFRA-4)
--
-- news_sources.counts_loose : the outlet counts as a source for "Nog niet in de krant"
--                             (Story 14.52). Both databases (news_sources is published).
-- other_sources             : the sources that are no outlet with a feed: the senders of press
--                             releases, the talk shows and the platforms, with the same switches
--                             (enabled, counts_loose). The backend adds a row for each one it
--                             knows (backend/app/services/source_list.py). Local working database
--                             only: the website never reads it. On Supabase the CREATE is harmless
--                             but not needed; run this file there for the news_sources column.
--
-- Idempotent.

BEGIN;
SET LOCAL lock_timeout = '1s';

ALTER TABLE news_sources ADD COLUMN IF NOT EXISTS counts_loose BOOLEAN NOT NULL DEFAULT TRUE;

CREATE TABLE IF NOT EXISTS other_sources (
    source_key VARCHAR(80) PRIMARY KEY,
    kind VARCHAR(20) NOT NULL,
    display_name VARCHAR(128) NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    counts_loose BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE other_sources ENABLE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE other_sources FROM PUBLIC, anon, authenticated;
    END IF;
END
$$;

COMMIT;
