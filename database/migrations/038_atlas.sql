-- Migration: Atlas van het nieuws (Epic 14, Story 14.55)
--
-- Topics above news item and story (backend/app/services/event_atlas.py,
-- docs/stories/active/story-14-55-atlas-van-het-nieuws.md):
--
-- atlas_topics : one row per topic (level 2) and per area (level 1). A topic is made once, checked
--                and named by the LLM (step atlas_check), and kept; its id never changes.
-- event_atlas  : one row per news item on the map: its place (x, y in 0..1), its topic and area
--                (empty = loose news, a grey dot) and the few display fields the map needs. No
--                foreign key: the map also holds older news that left the website (light archive,
--                title, day and outlets only).
--
-- Both are written by the backend (postgres) in the local database and published to Supabase
-- (PUBLISHED_TABLES); anon and authenticated may only read them (RLS on, read policy, SELECT only).
-- atlas_points() gives the whole map in one request (PostgREST serves 1,000 rows per request).
--
-- Run on both databases. New tables only, idempotent. Never `init-publish` for them: the backend
-- makes the publish triggers at its start (ensure_local_schema).

BEGIN;
SET LOCAL lock_timeout = '1s';

CREATE TABLE IF NOT EXISTS atlas_topics (
    id INTEGER NOT NULL,
    level SMALLINT NOT NULL DEFAULT 2,
    parent_id INTEGER,
    label TEXT NOT NULL,
    kind TEXT,
    names JSONB NOT NULL DEFAULT '[]'::jsonb,
    item_count INTEGER NOT NULL DEFAULT 0,
    first_seen_at TIMESTAMPTZ,
    last_seen_at TIMESTAMPTZ,
    x REAL,
    y REAL,
    near JSONB NOT NULL DEFAULT '[]'::jsonb,
    stats JSONB NOT NULL DEFAULT '{}'::jsonb,
    computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_atlas_topics PRIMARY KEY (id),
    CONSTRAINT ck_atlas_topics_level CHECK (level IN (1, 2))
);

CREATE TABLE IF NOT EXISTS event_atlas (
    event_id INTEGER NOT NULL,
    topic_id INTEGER,
    area_id INTEGER,
    x REAL NOT NULL,
    y REAL NOT NULL,
    title TEXT NOT NULL,
    title_fold TEXT NOT NULL,
    slug TEXT,
    first_seen_at TIMESTAMPTZ NOT NULL,
    outlets JSONB NOT NULL DEFAULT '[]'::jsonb,
    outlet_count SMALLINT NOT NULL DEFAULT 0,
    event_type TEXT,
    follows_event_id INTEGER,
    computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_event_atlas PRIMARY KEY (event_id)
);

CREATE INDEX IF NOT EXISTS idx_event_atlas_topic ON event_atlas (topic_id);

ALTER TABLE atlas_topics ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_atlas ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS atlas_topics_public_read ON atlas_topics;
DROP POLICY IF EXISTS event_atlas_public_read ON event_atlas;

-- The whole map in one request: [event_id, x, y, topic_id, day (yyyymmdd), outlet_count].
CREATE OR REPLACE FUNCTION atlas_points()
RETURNS JSONB
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
    SELECT COALESCE(jsonb_agg(jsonb_build_array(
        event_id, round(x::numeric, 4), round(y::numeric, 4), topic_id,
        to_char(first_seen_at AT TIME ZONE 'Europe/Amsterdam', 'YYYYMMDD')::int, outlet_count
    ) ORDER BY event_id), '[]'::jsonb)
    FROM event_atlas
$$;

-- Search: the items whose title holds q (q without accents, lower case) and the topics whose
-- label holds it.
CREATE OR REPLACE FUNCTION atlas_search(q TEXT)
RETURNS JSONB
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
    SELECT jsonb_build_object(
        'items', COALESCE((
            SELECT jsonb_agg(event_id) FROM (
                SELECT event_id FROM event_atlas
                WHERE length(q) >= 2 AND title_fold LIKE '%' || q || '%'
                LIMIT 3000
            ) hit
        ), '[]'::jsonb),
        'topics', COALESCE((
            SELECT jsonb_agg(id) FROM atlas_topics
            WHERE length(q) >= 2 AND level = 2 AND lower(label) LIKE '%' || q || '%'
        ), '[]'::jsonb)
    )
$$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE atlas_topics FROM anon, authenticated;
        GRANT SELECT ON TABLE atlas_topics TO anon, authenticated;
        CREATE POLICY atlas_topics_public_read ON atlas_topics
            FOR SELECT TO anon, authenticated USING (true);
        REVOKE ALL ON TABLE event_atlas FROM anon, authenticated;
        GRANT SELECT ON TABLE event_atlas TO anon, authenticated;
        CREATE POLICY event_atlas_public_read ON event_atlas
            FOR SELECT TO anon, authenticated USING (true);
        REVOKE ALL ON FUNCTION atlas_points() FROM PUBLIC;
        REVOKE ALL ON FUNCTION atlas_search(TEXT) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION atlas_points() TO anon, authenticated;
        GRANT EXECUTE ON FUNCTION atlas_search(TEXT) TO anon, authenticated;
    END IF;
END
$$;

COMMIT;
