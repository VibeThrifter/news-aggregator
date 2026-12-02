-- Migration: Bron voorstellen - readers say which newspaper or website they miss (Story 14.42)
--
-- source_suggestions         : one row per site (its domain), with how many readers asked for it,
--                              what the backend found there (does the site answer, a feed, a
--                              readable text) and what the admin decided
-- source_suggestion_votes    : which devices asked for a site, with their optional reason
-- suggest_source()           : ask for a site, or join who asked (device token; limits)
-- unsuggest_source()         : take that back
-- source_suggestions_list()  : what readers asked for, most asked first: only sites that answer
--                              (and your own), never the reasons
-- source_suggestions_admin() : admin: everything, with the reasons and what the backend found
-- moderate_source_suggestion(): admin: added, rejected, open again, check again, delete
--
-- No AI and no accounts: the author is the sha256 of the random token of a device, as in
-- migration 012 (shared_device_hash). Only a domain is public, never free text: a site others see
-- is one the backend reached, so nothing needs moderation before it shows.
--
-- The tables have RLS enabled WITHOUT policies and no privileges for anon/authenticated: the
-- frontend only uses the functions below. The backend connects as postgres and looks every few
-- minutes for sites it has not checked (job "Source Suggestions").
--
-- Supabase only (the website's tables). Requires migrations 009 (access_codes) and 012
-- (shared_device_hash). New objects only (no lock on a table the backend uses). Idempotent.

BEGIN;
SET LOCAL lock_timeout = '1s';

CREATE TABLE IF NOT EXISTS source_suggestions (
    domain VARCHAR(100) PRIMARY KEY,
    votes INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(12) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'toegevoegd', 'afgewezen')),
    -- What the backend found (null: not checked yet)
    checked_at TIMESTAMPTZ,
    reachable BOOLEAN,
    feed_url VARCHAR(1024),
    feed_items INTEGER,
    -- Words of the text of the newest article in the feed (a paywall leaves few)
    text_words INTEGER,
    check_note VARCHAR(200),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_source_suggestions_unchecked ON source_suggestions (created_at)
    WHERE checked_at IS NULL;
CREATE INDEX IF NOT EXISTS ix_source_suggestions_votes ON source_suggestions (votes DESC);

CREATE TABLE IF NOT EXISTS source_suggestion_votes (
    domain VARCHAR(100) NOT NULL REFERENCES source_suggestions(domain) ON DELETE CASCADE,
    device_hash CHAR(64) NOT NULL,
    note VARCHAR(300),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (domain, device_hash)
);
CREATE INDEX IF NOT EXISTS ix_source_suggestion_votes_device ON source_suggestion_votes (device_hash, created_at DESC);

ALTER TABLE source_suggestions ENABLE ROW LEVEL SECURITY;
ALTER TABLE source_suggestion_votes ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON source_suggestions FROM PUBLIC, anon, authenticated;
REVOKE ALL ON source_suggestion_votes FROM PUBLIC, anon, authenticated;

-- ---------------------------------------------------------------------------------------------
-- Helpers (not callable by the app)
-- ---------------------------------------------------------------------------------------------

-- The domain in what a reader typed ("https://www.FTM.nl/artikelen" -> "ftm.nl"), or null
CREATE OR REPLACE FUNCTION source_suggestion_domain(p_input text)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    v text := lower(btrim(COALESCE(p_input, '')));
BEGIN
    IF length(v) > 300 THEN
        RETURN NULL;
    END IF;
    v := regexp_replace(v, '^[a-z][a-z0-9+.-]*://', '');
    v := regexp_replace(v, '[/?#].*$', '');
    v := regexp_replace(v, '^[^@]*@', '');
    v := regexp_replace(v, ':\d+$', '');
    v := regexp_replace(v, '^www\.', '');
    v := regexp_replace(v, '\.$', '');
    IF length(v) > 100 OR v !~ '^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$' THEN
        RETURN NULL;
    END IF;
    RETURN v;
END;
$$;

-- A site whose feed the app already reads (news_sources: feeds.nos.nl counts for nos.nl)
CREATE OR REPLACE FUNCTION source_suggestion_followed(p_domain text)
RETURNS boolean
LANGUAGE sql
STABLE
AS $$
    SELECT EXISTS (
        SELECT 1 FROM news_sources n
        WHERE n.enabled
          AND lower(n.feed_url) ~ ('^https?://([a-z0-9.-]+\.)?' || replace(p_domain, '.', '\.') || '(:\d+)?(/|$)')
    );
$$;

-- One site as readers see it: never the reasons, never what the backend found
CREATE OR REPLACE FUNCTION source_suggestion_json(s source_suggestions, p_hash text)
RETURNS json
LANGUAGE sql
STABLE
AS $$
    SELECT json_build_object(
        'domain', s.domain, 'votes', s.votes, 'status', s.status,
        'mine', p_hash IS NOT NULL AND EXISTS (
            SELECT 1 FROM source_suggestion_votes v WHERE v.domain = s.domain AND v.device_hash = p_hash
        )
    );
$$;

-- ---------------------------------------------------------------------------------------------
-- RPC functions (PostgREST: supabase.rpc('<name>', {...})). All return json.
-- ---------------------------------------------------------------------------------------------

-- {"ok": bool, "reason": text|null, "suggestion": {...}|null}
-- Reasons: geen_apparaat, ongeldig (no web address), volgen_we_al, limiet, druk. Asking for a site
-- someone else asked for joins them; asking again only changes your reason.
CREATE OR REPLACE FUNCTION suggest_source(p_device text, p_input text, p_note text DEFAULT NULL)
RETURNS json
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_hash text := shared_device_hash(p_device);
    v_domain text := source_suggestion_domain(p_input);
    v_note text := NULLIF(btrim(COALESCE(p_note, '')), '');
    v_row source_suggestions%ROWTYPE;
    v_count integer;
    v_new boolean;
BEGIN
    IF v_hash IS NULL THEN
        RETURN json_build_object('ok', false, 'reason', 'geen_apparaat', 'suggestion', NULL);
    END IF;
    IF v_domain IS NULL OR length(COALESCE(v_note, '')) > 300 THEN
        RETURN json_build_object('ok', false, 'reason', 'ongeldig', 'suggestion', NULL);
    END IF;
    SELECT * INTO v_row FROM source_suggestions WHERE domain = v_domain;
    v_new := NOT FOUND;
    IF source_suggestion_followed(v_domain) OR (NOT v_new AND v_row.status = 'toegevoegd') THEN
        RETURN json_build_object('ok', false, 'reason', 'volgen_we_al', 'suggestion', NULL);
    END IF;

    IF NOT EXISTS (SELECT 1 FROM source_suggestion_votes WHERE domain = v_domain AND device_hash = v_hash) THEN
        SELECT count(*)::int INTO v_count FROM source_suggestion_votes
        WHERE device_hash = v_hash AND created_at > now() - interval '1 day';
        IF v_count >= 10 THEN
            RETURN json_build_object('ok', false, 'reason', 'limiet', 'suggestion', NULL);
        END IF;
    END IF;
    IF v_new THEN
        SELECT count(*)::int INTO v_count FROM source_suggestions WHERE created_at > now() - interval '1 day';
        IF v_count >= 300 THEN
            RETURN json_build_object('ok', false, 'reason', 'druk', 'suggestion', NULL);
        END IF;
        INSERT INTO source_suggestions (domain) VALUES (v_domain) ON CONFLICT DO NOTHING;
    END IF;

    INSERT INTO source_suggestion_votes (domain, device_hash, note) VALUES (v_domain, v_hash, v_note)
    ON CONFLICT (domain, device_hash) DO UPDATE SET note = COALESCE(EXCLUDED.note, source_suggestion_votes.note);
    UPDATE source_suggestions
    SET votes = (SELECT count(*) FROM source_suggestion_votes WHERE domain = v_domain), updated_at = now()
    WHERE domain = v_domain
    RETURNING * INTO v_row;

    RETURN json_build_object('ok', true, 'reason', NULL, 'suggestion', source_suggestion_json(v_row, v_hash));
END;
$$;

-- {"ok": bool, "votes": int|null}. A site nobody asks for any more goes (unless the admin decided)
CREATE OR REPLACE FUNCTION unsuggest_source(p_device text, p_domain text)
RETURNS json
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_hash text := shared_device_hash(p_device);
    v_count integer;
BEGIN
    IF v_hash IS NULL THEN
        RETURN json_build_object('ok', false, 'votes', NULL);
    END IF;
    DELETE FROM source_suggestion_votes WHERE domain = p_domain AND device_hash = v_hash;
    UPDATE source_suggestions
    SET votes = (SELECT count(*) FROM source_suggestion_votes WHERE domain = p_domain), updated_at = now()
    WHERE domain = p_domain
    RETURNING votes INTO v_count;
    DELETE FROM source_suggestions WHERE domain = p_domain AND votes = 0 AND status = 'open';
    RETURN json_build_object('ok', true, 'votes', COALESCE(v_count, 0));
END;
$$;

-- [suggestion, ...]: open ones first, most asked first, then what was added in the last 90 days.
-- Others' sites only when the backend reached them; your own always (also when rejected).
CREATE OR REPLACE FUNCTION source_suggestions_list(p_device text DEFAULT NULL)
RETURNS json
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_hash text := shared_device_hash(p_device);
BEGIN
    RETURN COALESCE(
        (
            SELECT json_agg(source_suggestion_json(s, v_hash) ORDER BY (s.status = 'open') DESC, s.votes DESC, s.domain)
            FROM source_suggestions s
            WHERE s.domain IN (
                SELECT x.domain
                FROM source_suggestions x
                WHERE (
                        x.reachable IS TRUE
                        AND (x.status = 'open' OR (x.status = 'toegevoegd' AND x.updated_at > now() - interval '90 days'))
                      )
                   OR EXISTS (
                        SELECT 1 FROM source_suggestion_votes v WHERE v.domain = x.domain AND v.device_hash = v_hash
                      )
                ORDER BY (x.status = 'open') DESC, x.votes DESC, x.domain
                LIMIT 40
            )
        ),
        '[]'::json
    );
END;
$$;

-- [{domain, votes, status, checked_at, reachable, feed_url, feed_items, text_words, check_note,
--   created_at, notes: [text, ...]}, ...]: open first, most asked first; [] for a code that is
-- not the admin's
CREATE OR REPLACE FUNCTION source_suggestions_admin(p_code text)
RETURNS json
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_code access_codes%ROWTYPE;
BEGIN
    SELECT * INTO v_code FROM access_code_lookup(p_code);
    IF NOT FOUND OR v_code.role <> 'admin' THEN
        RETURN '[]'::json;
    END IF;
    RETURN COALESCE(
        (
            SELECT json_agg(
                json_build_object(
                    'domain', s.domain, 'votes', s.votes, 'status', s.status,
                    'checked_at', s.checked_at, 'reachable', s.reachable, 'feed_url', s.feed_url,
                    'feed_items', s.feed_items, 'text_words', s.text_words, 'check_note', s.check_note,
                    'created_at', s.created_at,
                    'notes', COALESCE(
                        (
                            SELECT json_agg(v.note ORDER BY v.created_at DESC)
                            FROM source_suggestion_votes v
                            WHERE v.domain = s.domain AND v.note IS NOT NULL
                        ),
                        '[]'::json
                    )
                )
                ORDER BY (s.status = 'open') DESC, s.votes DESC, s.created_at DESC
            )
            FROM source_suggestions s
            WHERE s.domain IN (
                SELECT x.domain FROM source_suggestions x
                ORDER BY (x.status = 'open') DESC, x.votes DESC, x.created_at DESC
                LIMIT 200
            )
        ),
        '[]'::json
    );
END;
$$;

-- {"ok": bool, "reason": text|null}
-- p_action: 'toegevoegd' (the app reads it now), 'afgewezen', 'open' (decide later), 'opnieuw'
-- (the backend checks the site again) or 'verwijder'
CREATE OR REPLACE FUNCTION moderate_source_suggestion(p_code text, p_domain text, p_action text)
RETURNS json
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_code access_codes%ROWTYPE;
    v_action text := lower(btrim(COALESCE(p_action, '')));
BEGIN
    SELECT * INTO v_code FROM access_code_lookup(p_code);
    IF NOT FOUND OR v_code.role <> 'admin' THEN
        RETURN json_build_object('ok', false, 'reason', 'geen_toegang');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM source_suggestions WHERE domain = p_domain) THEN
        RETURN json_build_object('ok', false, 'reason', 'onbekend');
    END IF;
    IF v_action IN ('toegevoegd', 'afgewezen', 'open') THEN
        UPDATE source_suggestions SET status = v_action, updated_at = now() WHERE domain = p_domain;
    ELSIF v_action = 'opnieuw' THEN
        UPDATE source_suggestions SET checked_at = NULL, updated_at = now() WHERE domain = p_domain;
    ELSIF v_action = 'verwijder' THEN
        DELETE FROM source_suggestions WHERE domain = p_domain;
    ELSE
        RETURN json_build_object('ok', false, 'reason', 'ongeldig');
    END IF;
    UPDATE access_codes SET last_used_at = now() WHERE id = v_code.id;
    RETURN json_build_object('ok', true, 'reason', NULL);
END;
$$;

REVOKE ALL ON FUNCTION source_suggestion_domain(text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION source_suggestion_followed(text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION source_suggestion_json(source_suggestions, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION suggest_source(text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION unsuggest_source(text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION source_suggestions_list(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION source_suggestions_admin(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION moderate_source_suggestion(text, text, text) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION suggest_source(text, text, text) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION unsuggest_source(text, text) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION source_suggestions_list(text) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION source_suggestions_admin(text) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION moderate_source_suggestion(text, text, text) TO anon, authenticated;

DO $$
BEGIN
    RAISE NOTICE 'Migration 027_bron_voorstellen completed successfully';
END $$;

COMMIT;

-- Let PostgREST (Supabase REST API) pick up the new tables and functions immediately
NOTIFY pgrst, 'reload schema';
