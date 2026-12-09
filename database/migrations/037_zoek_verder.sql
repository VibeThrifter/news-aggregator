-- Migration: Zoek verder - one more research round for a news item, on request (Story 14.53)
--
-- "Doorzoeken in rondes" looks up what an analysis leaves open (backend/app/services/
-- research_rounds.py). By itself it does so for the kinds of news the owner set a level for; a
-- paying user or the admin asks one more round for one news item with a button. What the round
-- finds stands with the news at once, for every reader (event_questions is published and readable
-- by anon; owner 2026-12-08: finds go live without approval).
--
-- research_requests            : one request per news item. Queued by the app, run by the local
--                                backend (job "Research Requests"), which notes here what it gave.
-- research_role_allowed()      : the roles that may start it: admin and pro
-- access_code_role()           : also says can_research
-- request_research()           : queue a request (a code whose role may; rate-limited)
-- research_request_for_event() : the latest request of a news item, for every reader (no code)
--
-- The table has RLS enabled WITHOUT policies and no privileges for anon/authenticated: the
-- frontend only uses the functions below. The backend connects as postgres; it listens on
-- channel 'research_request' (pg_notify).
--
-- Supabase only (the website's table, like post_searches). Requires migrations 032 and 036.
-- New objects and CREATE OR REPLACE FUNCTION only (no lock on a table the backend uses). Idempotent.

BEGIN;
SET LOCAL lock_timeout = '1s';

CREATE TABLE IF NOT EXISTS research_requests (
    id BIGSERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    requested_by BIGINT REFERENCES access_codes(id) ON DELETE SET NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'wachtrij'
        CHECK (status IN ('wachtrij', 'bezig', 'klaar', 'fout')),
    status_reason TEXT,
    -- Questions the round looked up, and how many of them got a find (set by the backend)
    questions INTEGER,
    found INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_research_requests_event ON research_requests (event_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_research_requests_queue ON research_requests (created_at)
    WHERE status IN ('wachtrij', 'bezig');
CREATE INDEX IF NOT EXISTS ix_research_requests_requested_by ON research_requests (requested_by, created_at DESC);

ALTER TABLE research_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON research_requests FROM PUBLIC, anon, authenticated;
REVOKE ALL ON SEQUENCE research_requests_id_seq FROM PUBLIC, anon, authenticated;

-- ---------------------------------------------------------------------------------------------
-- Helpers (not callable by the app)
-- ---------------------------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION research_role_allowed(p_role text)
RETURNS boolean
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT p_role IN ('admin', 'pro');
$$;

-- One request as the app sees it (never who asked), with how many questions of the news were
-- looked up in this database: they arrive through the publisher, a few seconds after the round
CREATE OR REPLACE FUNCTION research_request_json(r research_requests)
RETURNS json
LANGUAGE sql
STABLE
AS $$
    SELECT json_build_object(
        'id', r.id, 'event_id', r.event_id, 'status', r.status, 'status_reason', r.status_reason,
        'questions', r.questions, 'found', r.found,
        'searched', (
            SELECT count(*)::int FROM event_questions q
            WHERE q.event_id = r.event_id AND q.status <> 'open'
        ),
        'created_at', r.created_at, 'finished_at', r.finished_at
    );
$$;

-- ---------------------------------------------------------------------------------------------
-- RPC functions (PostgREST: supabase.rpc('<name>', {...})). All return json.
-- ---------------------------------------------------------------------------------------------

-- {"role": "admin"|"pro"|null, "can_search": bool, "can_analyze_bias": bool, "can_search_posts": bool,
--  "can_research": bool}
CREATE OR REPLACE FUNCTION access_code_role(p_code text)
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
    IF NOT FOUND THEN
        RETURN json_build_object(
            'role', NULL, 'can_search', false, 'can_analyze_bias', false, 'can_search_posts', false,
            'can_research', false
        );
    END IF;
    RETURN json_build_object(
        'role', v_code.role,
        'can_search', voice_search_role_allowed(v_code.role),
        'can_analyze_bias', bias_role_allowed(v_code.role),
        'can_search_posts', post_search_role_allowed(v_code.role),
        'can_research', research_role_allowed(v_code.role)
    );
END;
$$;

-- {"ok": bool, "reason": text|null, "request": {...}|null}
-- Reasons: geen_toegang, onbekend_event, limiet, druk. A request for the same news that is queued,
-- running or finished less than a day ago comes back instead of a new one (a failed one may be
-- asked again).
CREATE OR REPLACE FUNCTION request_research(p_code text, p_event_id integer)
RETURNS json
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_code access_codes%ROWTYPE;
    v_request research_requests%ROWTYPE;
    v_count integer;
BEGIN
    SELECT * INTO v_code FROM access_code_lookup(p_code);
    IF NOT FOUND OR NOT research_role_allowed(v_code.role) THEN
        RETURN json_build_object('ok', false, 'reason', 'geen_toegang', 'request', NULL);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM events WHERE id = p_event_id) THEN
        RETURN json_build_object('ok', false, 'reason', 'onbekend_event', 'request', NULL);
    END IF;

    SELECT * INTO v_request
    FROM research_requests
    WHERE event_id = p_event_id
      AND (status IN ('wachtrij', 'bezig')
           OR (status = 'klaar' AND finished_at > now() - interval '1 day'))
    ORDER BY created_at DESC
    LIMIT 1;
    IF FOUND THEN
        RETURN json_build_object('ok', true, 'reason', NULL, 'request', research_request_json(v_request));
    END IF;

    -- A round takes minutes and may end in a new analysis: 10 news items a day per code, 40 for
    -- everyone
    SELECT count(*)::int INTO v_count
    FROM research_requests
    WHERE requested_by = v_code.id AND created_at > now() - interval '1 day';
    IF v_count >= 10 THEN
        RETURN json_build_object('ok', false, 'reason', 'limiet', 'request', NULL);
    END IF;
    SELECT count(*)::int INTO v_count
    FROM research_requests
    WHERE created_at > now() - interval '1 day';
    IF v_count >= 40 THEN
        RETURN json_build_object('ok', false, 'reason', 'druk', 'request', NULL);
    END IF;

    INSERT INTO research_requests (event_id, requested_by)
    VALUES (p_event_id, v_code.id)
    RETURNING * INTO v_request;
    UPDATE access_codes SET last_used_at = now() WHERE id = v_code.id;
    PERFORM pg_notify('research_request', 'request:' || v_request.id);

    RETURN json_build_object('ok', true, 'reason', NULL, 'request', research_request_json(v_request));
END;
$$;

-- The latest request of a news item, or null; for every reader
CREATE OR REPLACE FUNCTION research_request_for_event(p_event_id integer)
RETURNS json
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    -- A table alias (not a subquery) so the row has the research_requests type
    SELECT research_request_json(ps)
    FROM research_requests ps
    WHERE ps.event_id = p_event_id
    ORDER BY ps.created_at DESC
    LIMIT 1;
$$;

REVOKE ALL ON FUNCTION research_role_allowed(text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION research_request_json(research_requests) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION access_code_role(text) FROM PUBLIC;
REVOKE ALL ON FUNCTION request_research(text, integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION research_request_for_event(integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION access_code_role(text) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION request_research(text, integer) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION research_request_for_event(integer) TO anon, authenticated;

DO $$
DECLARE
    f text;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'public.access_code_role(text)',
        'public.request_research(text, integer)',
        'public.research_request_for_event(integer)'
    ] LOOP
        IF NOT (SELECT prosecdef FROM pg_proc WHERE oid = f::regprocedure) THEN
            RAISE EXCEPTION 'Function % must be SECURITY DEFINER', f;
        END IF;
    END LOOP;
    IF has_table_privilege('anon', 'public.research_requests', 'SELECT') THEN
        RAISE EXCEPTION 'anon must not read research_requests (who asked)';
    END IF;
    RAISE NOTICE 'Migration 037_zoek_verder completed successfully';
END;
$$;

COMMIT;

-- Let PostgREST (Supabase REST API) pick up the new table and functions immediately
NOTIFY pgrst, 'reload schema';
