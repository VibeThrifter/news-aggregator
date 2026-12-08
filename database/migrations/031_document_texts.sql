-- Migration: the texts of government documents the analysis reads (Story 14.51)
--
-- document_texts       : the text of a document an article of the news links to (a Kamerbrief, a
--                        motion, a ruling, a law article, a page of a ministry) or of Kamervragen
--                        that cite an article, read once by the job "Achtergrondstukken"
--                        (backend/app/services/document_texts.py). status: ok (text), none (no
--                        text to read: a pdf, a whole law, a page without text), failed (the site
--                        did not answer; tried again later, at most a few times).
-- document_reanalyses  : the news items that got their one extra analysis because a document came
--                        after their analysis (Insight Backfill, switch documents_in_analysis).
--
-- Local working database only: the website never reads them (it shows the documents through
-- event_documents). The backend also creates the tables at startup (create_all); this file is the
-- record. Idempotent.

BEGIN;

CREATE TABLE IF NOT EXISTS document_texts (
    url VARCHAR(2048) PRIMARY KEY,
    status VARCHAR(10) NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    -- "Uitspraak", "Wetsartikel": what the reader calls it when event_documents has no doc_type
    kind VARCHAR(80),
    -- "Rechtbank Den Haag": who wrote it, when the document says it better than event_documents
    sender VARCHAR(255),
    attempts INTEGER NOT NULL DEFAULT 1,
    read_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS document_reanalyses (
    event_id INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
    reanalysed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_document_reanalyses_at ON document_reanalyses (reanalysed_at);

COMMIT;
