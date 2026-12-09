-- Migration: Nog niet in de krant (Story 14.52)
--
-- A news item no main source brings, with two independent sources about it (two publishers, the
-- government and an outlet, a talk show and an outlet), counts as "Nog niet in de krant" once it
-- is old enough (backend/app/services/loose_items.py, no AI).
--
-- events.loose_since   : since when it counts (the moment the rule first held); NULL when it does
--                        not count, or once a main source brought it.
-- events.loose_sources : who brings it, for the card ("De Dagelijkse Standaard", "Politie").
--
-- Run on both databases (local working database and Supabase); the publisher sends the columns
-- once Supabase has them. Adding a nullable column takes a short lock on events. Idempotent.

BEGIN;
SET LOCAL lock_timeout = '1s';

ALTER TABLE events ADD COLUMN IF NOT EXISTS loose_since TIMESTAMPTZ;
ALTER TABLE events ADD COLUMN IF NOT EXISTS loose_sources JSONB;

CREATE INDEX IF NOT EXISTS idx_events_loose_since ON events (loose_since) WHERE loose_since IS NOT NULL;

COMMIT;
