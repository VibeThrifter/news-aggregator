-- Migration: Doorzoeken in rondes (Story 14.53)
--
-- event_questions      : a question the analysis of a news item leaves open (a party that does
--                        not speak, a claim without support, missing context, a contradiction)
--                        and what looking it up gave. Written by the backend in the local
--                        database (backend/app/services/event_questions.py, research_rounds.py)
--                        and published to Supabase (PUBLISHED_TABLES): the event page says what
--                        was looked up. anon and authenticated may only read it.
-- event_research_runs  : one round per row: what it cost and why it stopped. Local only (on
--                        Supabase the table stays empty and closed).
--
-- Run on both databases, then `scripts/local_db.py init-publish` for the publish triggers.
-- New tables only. Idempotent.

BEGIN;
SET LOCAL lock_timeout = '1s';

CREATE TABLE IF NOT EXISTS event_questions (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    kind VARCHAR(20) NOT NULL CHECK (kind IN ('stem', 'bewering', 'context', 'tegenspraak')),
    key VARCHAR(64) NOT NULL,
    question TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    priority INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(12) NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'gevonden', 'niets', 'beantwoord')),
    round INTEGER,
    routes JSONB NOT NULL DEFAULT '[]'::jsonb,
    found JSONB NOT NULL DEFAULT '[]'::jsonb,
    searched_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_event_questions_event_key UNIQUE (event_id, key)
);

CREATE INDEX IF NOT EXISTS idx_event_questions_event ON event_questions (event_id);

CREATE TABLE IF NOT EXISTS event_research_runs (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    round INTEGER NOT NULL,
    level VARCHAR(12) NOT NULL,
    reason VARCHAR(12) NOT NULL,
    questions INTEGER NOT NULL DEFAULT 0,
    found INTEGER NOT NULL DEFAULT 0,
    reanalysed BOOLEAN NOT NULL DEFAULT FALSE,
    stopped VARCHAR(24),
    cost JSONB NOT NULL DEFAULT '{}'::jsonb,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_event_research_runs_event ON event_research_runs (event_id, started_at);

ALTER TABLE event_questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_research_runs ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS event_questions_public_read ON event_questions;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE event_questions FROM PUBLIC, anon, authenticated;
        REVOKE ALL ON TABLE event_research_runs FROM PUBLIC, anon, authenticated;
        REVOKE ALL ON SEQUENCE event_questions_id_seq FROM PUBLIC, anon, authenticated;
        REVOKE ALL ON SEQUENCE event_research_runs_id_seq FROM PUBLIC, anon, authenticated;
        GRANT SELECT ON TABLE event_questions TO anon, authenticated;
        CREATE POLICY event_questions_public_read ON event_questions
            FOR SELECT TO anon, authenticated USING (true);
    END IF;
END
$$;

COMMIT;
