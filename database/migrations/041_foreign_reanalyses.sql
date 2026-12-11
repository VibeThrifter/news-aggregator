-- Migration: the news items that got their one extra analysis for a foreign paper (Story 14.57)
--
-- foreign_reanalyses : a news item whose analysis came before a foreign article with a readable text
--                      of its own joined; Insight Backfill analyses it once more (at most
--                      foreign_reanalyse_daily a day, while the news is at most
--                      FOREIGN_REANALYSE_HOURS old) and notes it here, so it happens once.
--
-- Local working database only: the website never reads it and it is never in PUBLISHED_TABLES.
-- The backend also creates the table at startup (create_all); this file is the record. Idempotent.

BEGIN;

CREATE TABLE IF NOT EXISTS foreign_reanalyses (
    event_id INTEGER PRIMARY KEY
        CONSTRAINT fk_foreign_reanalyses_event REFERENCES events(id) ON DELETE CASCADE,
    reanalysed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_foreign_reanalyses_at ON foreign_reanalyses (reanalysed_at);

COMMIT;
