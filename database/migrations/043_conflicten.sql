-- Migration: Conflicten (Epic 14, Story 14.61)
--
-- Every conflict in the world is a label (backend/app/services/event_conflicts.py,
-- docs/stories/active/story-14-61-conflicten.md). The register is a file in git
-- (backend/app/data/conflicts.yaml, from Wikipedia's "List of ongoing armed conflicts" plus a few
-- by hand); a small model (step conflict_check, Haiku) says which candidate news items belong.
--
-- conflicts              : one row per conflict of the register, with what the pages show (counts,
--                          news per week, kinds of piece, the topics of Onderwerpen inside it).
-- event_conflicts        : one row per news item and conflict (at most two per item). No foreign
--                          key: the page of a conflict also lists older news (title, day, outlets).
-- event_conflict_checks  : every pair the model was asked, so nothing is asked twice. Local only.
--
-- conflicts and event_conflicts are published to Supabase (PUBLISHED_TABLES); anon and
-- authenticated may only read them. Run on both databases (event_conflict_checks is only
-- created where it is needed, the local one, but it does no harm in Supabase: RLS on, no policy).
-- New tables only, idempotent. Never `init-publish` for them: the backend makes the publish
-- triggers at its start (ensure_local_schema).

BEGIN;
SET LOCAL lock_timeout = '1s';

CREATE TABLE IF NOT EXISTS conflicts (
    id TEXT NOT NULL,
    label TEXT NOT NULL,
    kind TEXT NOT NULL,
    intensity SMALLINT,
    intensity_of_row BOOLEAN NOT NULL DEFAULT false,
    since_year SMALLINT,
    current_since SMALLINT,
    until_year SMALLINT,
    region TEXT,
    countries JSONB NOT NULL DEFAULT '[]'::jsonb,
    involved JSONB NOT NULL DEFAULT '[]'::jsonb,
    fronts JSONB NOT NULL DEFAULT '[]'::jsonb,
    source TEXT NOT NULL DEFAULT 'wikipedia',
    source_page TEXT,
    source_row TEXT,
    position SMALLINT NOT NULL DEFAULT 0,
    item_count INTEGER NOT NULL DEFAULT 0,
    recent_count INTEGER NOT NULL DEFAULT 0,
    first_item_at TIMESTAMPTZ,
    last_item_at TIMESTAMPTZ,
    last_item_title TEXT,
    last_item_slug TEXT,
    weeks JSONB NOT NULL DEFAULT '{}'::jsonb,
    facets JSONB NOT NULL DEFAULT '{}'::jsonb,
    topics JSONB NOT NULL DEFAULT '[]'::jsonb,
    computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_conflicts PRIMARY KEY (id),
    CONSTRAINT ck_conflicts_intensity CHECK (intensity IS NULL OR intensity BETWEEN 1 AND 4)
);

CREATE TABLE IF NOT EXISTS event_conflicts (
    event_id INTEGER NOT NULL,
    conflict_id TEXT NOT NULL,
    facet TEXT,
    decided_by TEXT NOT NULL DEFAULT 'llm',
    title TEXT NOT NULL,
    slug TEXT,
    first_seen_at TIMESTAMPTZ NOT NULL,
    outlets JSONB NOT NULL DEFAULT '[]'::jsonb,
    outlet_count SMALLINT NOT NULL DEFAULT 0,
    image_url TEXT,
    computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_event_conflicts PRIMARY KEY (event_id, conflict_id),
    CONSTRAINT ck_event_conflicts_decided_by CHECK (decided_by IN ('llm', 'hand'))
);

CREATE INDEX IF NOT EXISTS idx_event_conflicts_conflict
    ON event_conflicts (conflict_id, first_seen_at DESC);

CREATE TABLE IF NOT EXISTS event_conflict_checks (
    event_id INTEGER NOT NULL,
    conflict_id TEXT NOT NULL,
    belongs BOOLEAN NOT NULL,
    facet TEXT,
    provider TEXT,
    asked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_event_conflict_checks PRIMARY KEY (event_id, conflict_id)
);

ALTER TABLE conflicts ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_conflicts ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_conflict_checks ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS conflicts_public_read ON conflicts;
DROP POLICY IF EXISTS event_conflicts_public_read ON event_conflicts;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE conflicts FROM anon, authenticated;
        GRANT SELECT ON TABLE conflicts TO anon, authenticated;
        CREATE POLICY conflicts_public_read ON conflicts
            FOR SELECT TO anon, authenticated USING (true);
        REVOKE ALL ON TABLE event_conflicts FROM anon, authenticated;
        GRANT SELECT ON TABLE event_conflicts TO anon, authenticated;
        CREATE POLICY event_conflicts_public_read ON event_conflicts
            FOR SELECT TO anon, authenticated USING (true);
        REVOKE ALL ON TABLE event_conflict_checks FROM anon, authenticated;
    END IF;
END
$$;

COMMIT;
