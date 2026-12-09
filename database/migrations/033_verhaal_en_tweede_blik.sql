-- Migration: the story above the news items and the second look (Story 14.54)
--
-- events.story_id             : the story an item belongs to = the id of the story's first item. A
--                               plain grouping key, no foreign key: the publish sweep removes old
--                               items from Supabase and the key must outlive that.
-- events.follows_event_id     : the item this one follows in its story (where the link came from:
--                               the FOLLOWS line of the event assignment verdict).
-- events.merged_into_event_id : set when an item lost all its articles to another item; its page
--                               redirects there.
-- event_second_looks          : LOCAL ONLY. One row per item the job "Event Second Look" judged
--                               again (backend/app/services/event_service.py, second_look).
--
-- Run the first block on both databases (local working database and Supabase; anon reads events
-- through its table grant, so the new columns need no grant). Run the second block only on the
-- local working database; the backend also creates that table at startup (create_all). Idempotent.

BEGIN;
SET LOCAL lock_timeout = '1s';

ALTER TABLE events ADD COLUMN IF NOT EXISTS story_id INTEGER;
ALTER TABLE events ADD COLUMN IF NOT EXISTS follows_event_id INTEGER;
ALTER TABLE events ADD COLUMN IF NOT EXISTS merged_into_event_id INTEGER;

CREATE INDEX IF NOT EXISTS idx_events_story ON events (story_id) WHERE story_id IS NOT NULL;

COMMIT;

-- Local working database only (the website never reads it). Row level security is on without a
-- policy, so the table is closed to anon should this block ever be run on Supabase.
BEGIN;

CREATE TABLE IF NOT EXISTS event_second_looks (
    event_id INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
    looked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- kept (the LLM kept it apart), kept_unchanged (nothing new to show the LLM, not asked),
    -- merged (all its articles moved), partly (some moved), skipped (readers' content, a post)
    outcome VARCHAR(20) NOT NULL,
    details JSONB
);

ALTER TABLE event_second_looks ENABLE ROW LEVEL SECURITY;

CREATE INDEX IF NOT EXISTS idx_event_second_looks_at ON event_second_looks (looked_at);

COMMIT;
