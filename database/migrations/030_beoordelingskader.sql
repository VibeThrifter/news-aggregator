-- Migration: Het beoordelingskader zonder AI (Epic 14, Story 14.49)
--
-- What the article texts of a news item show, read without AI
-- (backend/app/services/event_coverage.py, docs/beoordelingskader.md):
--
-- event_coverage  : one row per news item. voices = who speaks at which outlet and who is only
--                   named there (with the verb and the place in the text); details = the numbers
--                   per outlet; articles = length, kind and author per article; silent = main
--                   sources that do not bring the news. No article text.
-- outlet_patterns : one row per outlet: what its news items of the last `days` days add up to.
--
-- Both are written by the backend (postgres) in the local database in the exploration refresh
-- and published to Supabase (PUBLISHED_TABLES); anon and authenticated may only read them (RLS
-- on, read policy, SELECT only).
--
-- Run on both databases (local working database and Supabase), then
-- `scripts/local_db.py init-publish` for the publish triggers. New tables only. Idempotent.

BEGIN;
SET LOCAL lock_timeout = '1s';

CREATE TABLE IF NOT EXISTS event_coverage (
    event_id INTEGER NOT NULL,
    voices JSONB NOT NULL DEFAULT '[]'::jsonb,
    details JSONB NOT NULL DEFAULT '[]'::jsonb,
    articles JSONB NOT NULL DEFAULT '{}'::jsonb,
    silent JSONB,
    computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_event_coverage PRIMARY KEY (event_id),
    CONSTRAINT fk_event_coverage_event FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS outlet_patterns (
    outlet VARCHAR(255) NOT NULL,
    days INTEGER NOT NULL DEFAULT 30,
    data JSONB NOT NULL DEFAULT '{}'::jsonb,
    computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_outlet_patterns PRIMARY KEY (outlet)
);

ALTER TABLE event_coverage ENABLE ROW LEVEL SECURITY;
ALTER TABLE outlet_patterns ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS event_coverage_public_read ON event_coverage;
DROP POLICY IF EXISTS outlet_patterns_public_read ON outlet_patterns;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE event_coverage FROM anon, authenticated;
        GRANT SELECT ON TABLE event_coverage TO anon, authenticated;
        CREATE POLICY event_coverage_public_read ON event_coverage
            FOR SELECT TO anon, authenticated USING (true);
        REVOKE ALL ON TABLE outlet_patterns FROM anon, authenticated;
        GRANT SELECT ON TABLE outlet_patterns TO anon, authenticated;
        CREATE POLICY outlet_patterns_public_read ON outlet_patterns
            FOR SELECT TO anon, authenticated USING (true);
    END IF;
END
$$;

COMMIT;
