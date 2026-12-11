-- Migration: every analysis a newer one overwrote (Story 14.58, geheugen van de analyse)
--
-- llm_insight_history : the llm_insights row as it stood before a new analysis of the same news
--                       item overwrote it (InsightRepository.upsert_insight). findings holds every
--                       list and block of that row by its column name (unsubstantiated_claims,
--                       authority_analysis, timeline, ...); the raw response is not kept. Event
--                       Maintenance removes rows older than INSIGHT_HISTORY_DAYS (60).
--
-- Local working database only: the website never reads it and it is never in PUBLISHED_TABLES.
-- The backend also creates the table at startup (create_all); this file is the record. Idempotent.

BEGIN;

CREATE TABLE IF NOT EXISTS llm_insight_history (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    provider VARCHAR(64) NOT NULL,
    model VARCHAR(128) NOT NULL,
    generated_at TIMESTAMPTZ NOT NULL,
    replaced_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    prompt_metadata JSON,
    summary TEXT,
    findings JSON
);

CREATE INDEX IF NOT EXISTS idx_llm_insight_history_event
    ON llm_insight_history (event_id, generated_at);
CREATE INDEX IF NOT EXISTS idx_llm_insight_history_replaced
    ON llm_insight_history (replaced_at);

ALTER TABLE llm_insight_history ENABLE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE llm_insight_history FROM PUBLIC, anon, authenticated;
    END IF;
END
$$;

COMMIT;
