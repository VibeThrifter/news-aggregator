-- Migration: the origin of a news item (Story 14.59)
--
-- llm_insights.origin : how the news came out, as an article says it: {"wie", "hoe", "zin",
--                       "article_url", "eerder_bij"}. Written by the factual analysis while the
--                       switch origin_in_analysis is on, and only when the backend found the sentence
--                       in that article (backend/app/llm/origin.py); else null.
--
-- Run on both databases (published: the website reads it in "Van bron tot krant"). On Supabase the
-- backend holds transactions open: run it with a short lock_timeout and try again. Idempotent.

SET lock_timeout = '1s';

ALTER TABLE llm_insights ADD COLUMN IF NOT EXISTS origin JSONB;
