-- Migration: Conflicten, bronnen (Story 14.61, 2026-12-16)
--
-- The deaths per month of every conflict from UCDP (Uppsala Conflict Data Program, CC BY 4.0;
-- backend/app/services/conflict_sources.py, job Conflict Sources, once a week, no AI).
--
-- conflicts.deaths        : {"2025-01": n, ...} deaths (UCDP "best") per month, from January of
--                           last year; the last whole year from the final GED, later months from
--                           the monthly candidate files (preliminary). Published.
-- conflicts.deaths_names  : the UCDP conflicts counted, most deaths first (at most five).
-- conflicts.deaths_until  : the last month with data ("2026-10").
-- conflicts.deaths_source : the UCDP files the numbers come from.
-- ucdp_months             : UCDP's events summed per month, country, UCDP conflict and kind of
--                           violence. Local only (RLS on, no policy, nothing published).
--
-- Run on both databases (the publisher leaves out a column Supabase lacks until it is there).
-- Idempotent.

BEGIN;
SET LOCAL lock_timeout = '1s';

ALTER TABLE conflicts ADD COLUMN IF NOT EXISTS deaths JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE conflicts ADD COLUMN IF NOT EXISTS deaths_names JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE conflicts ADD COLUMN IF NOT EXISTS deaths_until TEXT;
ALTER TABLE conflicts ADD COLUMN IF NOT EXISTS deaths_source TEXT;

CREATE TABLE IF NOT EXISTS ucdp_months (
    month TEXT NOT NULL,
    country_id INTEGER NOT NULL,
    conflict_id INTEGER NOT NULL,
    conflict_name TEXT NOT NULL DEFAULT '',
    violence SMALLINT NOT NULL,
    deaths INTEGER NOT NULL DEFAULT 0,
    events INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL,
    PRIMARY KEY (month, country_id, conflict_id, conflict_name, violence)
);

ALTER TABLE ucdp_months ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ucdp_months FROM anon, authenticated;

COMMIT;
