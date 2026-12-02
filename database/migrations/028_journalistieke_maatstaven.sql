-- Migration: Journalistieke maatstaven (Epic 14, Story 14.44)
--
-- Per article of an analysis what its text shows against the Leidraad of the Raad voor de
-- Journalistiek (september 2026): accusations and whether the accused answers (B.3 wederhoor),
-- judgements in the journalist's own voice (C), a correction note (D). The critical analysis gives
-- them; the backend keeps only findings whose sentences stand in the article
-- (backend/app/services/standards.py).
--
-- llm_insights.maatstaven : JSONB list, one entry per article with something to show
--                           ({article_id, article_url, source, soort, wederhoor[], mening_eigen_stem[],
--                           rectificatie?}). Written by the backend in the local database and
--                           published to Supabase (llm_insights is in PUBLISHED_TABLES; a column
--                           is published once both databases have it). anon reads it like the other
--                           columns of llm_insights (RLS read policy of migration 014).
--
-- Run on both databases (local working database and Supabase) BEFORE the frontend selects the
-- column. A nullable column without default: no table rewrite, only a short lock. The backend can
-- hold transactions open: lock_timeout 1s, run again when it times out. Idempotent.

BEGIN;
SET LOCAL lock_timeout = '1s';

ALTER TABLE llm_insights ADD COLUMN IF NOT EXISTS maatstaven JSONB;

COMMENT ON COLUMN llm_insights.maatstaven IS
    'Journalistieke maatstaven per artikel (Story 14.44): wederhoor, mening in eigen stem, rectificatie; alleen bevindingen waarvan de zin in het artikel staat';

COMMIT;
