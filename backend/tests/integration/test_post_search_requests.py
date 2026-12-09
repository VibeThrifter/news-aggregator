"""Vind meer op X (Story 14.50): a search for posts queued in the app, run by the backend."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from backend.app.services.post_search_requests import PostSearchRequestService
from backend.tests.integration._two_databases import TwoDatabases, execute, fetch, two_databases

MIGRATIONS = Path(__file__).resolve().parents[3] / "database" / "migrations"

# What the functions read of the news in Supabase
NEWS = """
CREATE TABLE events (id SERIAL PRIMARY KEY);
CREATE TABLE event_documents (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    source VARCHAR(32) NOT NULL,
    url TEXT NOT NULL
);
CREATE TABLE article_bias_analyses (id SERIAL PRIMARY KEY, article_id INTEGER);
CREATE TABLE event_articles (id SERIAL PRIMARY KEY, event_id INTEGER, article_id INTEGER);
"""

# Supabase: the news, the access codes (009), the bias requests (019) and the post searches (032)
SUPABASE = (
    NEWS
    + (MIGRATIONS / "009_stemmen_zoeken.sql").read_text()
    + (MIGRATIONS / "019_bias_op_verzoek.sql").read_text()
    + (MIGRATIONS / "032_vind_meer_op_x.sql").read_text()
)

PRO = "pf-pro-abcdefghijklmnop"
ADMIN = "pf-admin-abcdefghijklmnop"
UNKNOWN = "pf-onbekend-0000000"


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


async def rpc(dbs: TwoDatabases, sql: str, *args: object) -> dict | None:
    value = (await fetch(dbs.remote_url, f"select {sql} as v", *args))[0]["v"]
    return json.loads(value) if value is not None else None


async def add_codes(dbs: TwoDatabases) -> None:
    await execute(
        dbs.remote_url,
        "INSERT INTO access_codes (code_hash, role) VALUES ($1, 'pro'), ($2, 'admin')",
        code_hash(PRO),
        code_hash(ADMIN),
    )
    await execute(dbs.remote_url, "INSERT INTO events (id) VALUES (1)")


async def test_pro_and_admin_may_search_and_every_reader_sees_it() -> None:
    async with two_databases(SUPABASE) as dbs:
        await add_codes(dbs)

        assert await rpc(dbs, "access_code_role($1)", PRO) == {
            "role": "pro",
            "can_search": False,
            "can_analyze_bias": True,
            "can_search_posts": True,
        }
        assert (await rpc(dbs, "access_code_role($1)", ADMIN))["can_search_posts"] is True
        assert (await rpc(dbs, "access_code_role($1)", UNKNOWN))["can_search_posts"] is False

        first = await rpc(dbs, "request_post_search($1, $2)", PRO, 1)
        assert first["ok"] is True
        assert first["request"]["status"] == "wachtrij"
        # A second click (or another user) gets the same request back
        again = await rpc(dbs, "request_post_search($1, $2)", ADMIN, 1)
        assert again["request"]["id"] == first["request"]["id"]

        assert (await rpc(dbs, "request_post_search($1, $2)", UNKNOWN, 1))[
            "reason"
        ] == "geen_toegang"
        assert (await rpc(dbs, "request_post_search($1, $2)", PRO, 99))[
            "reason"
        ] == "onbekend_event"

        await execute(
            dbs.remote_url,
            "INSERT INTO event_documents (event_id, source, url) VALUES "
            "(1, 'x', 'https://x.com/a/status/1'), (1, 'kamervragen', 'https://example.org/k')",
        )
        public = await rpc(dbs, "post_search_for_event($1)", 1)
        assert public["id"] == first["request"]["id"]
        assert public["posts"] == 1
        assert "requested_by" not in public
        assert await rpc(dbs, "post_search_for_event($1)", 2) is None

        # The app reads the table only through the functions
        rows = await fetch(
            dbs.remote_url, "select has_table_privilege('anon', 'post_searches', 'select') as v"
        )
        assert rows[0]["v"] is False


async def test_a_finished_search_counts_for_a_day_and_a_failed_one_may_be_asked_again() -> None:
    async with two_databases(SUPABASE) as dbs:
        await add_codes(dbs)
        first = (await rpc(dbs, "request_post_search($1, $2)", PRO, 1))["request"]["id"]
        await execute(
            dbs.remote_url,
            "UPDATE post_searches SET status = 'klaar', finished_at = now() - interval '2 hours'",
        )
        assert (await rpc(dbs, "request_post_search($1, $2)", PRO, 1))["request"]["id"] == first
        await execute(
            dbs.remote_url, "UPDATE post_searches SET finished_at = now() - interval '25 hours'"
        )
        second = (await rpc(dbs, "request_post_search($1, $2)", PRO, 1))["request"]["id"]
        assert second != first
        await execute(
            dbs.remote_url,
            "UPDATE post_searches SET status = 'fout', finished_at = now() WHERE id = $1",
            second,
        )
        third = (await rpc(dbs, "request_post_search($1, $2)", PRO, 1))["request"]["id"]
        assert third not in (first, second)


async def test_a_code_has_a_daily_limit() -> None:
    async with two_databases(SUPABASE) as dbs:
        await add_codes(dbs)
        await execute(dbs.remote_url, "INSERT INTO events (id) SELECT generate_series(2, 12)")
        for event_id in range(1, 11):
            assert (await rpc(dbs, "request_post_search($1, $2)", PRO, event_id))["ok"] is True
        assert (await rpc(dbs, "request_post_search($1, $2)", PRO, 11))["reason"] == "limiet"
        # Another code still may
        assert (await rpc(dbs, "request_post_search($1, $2)", ADMIN, 11))["ok"] is True


async def test_the_backend_runs_the_search_and_notes_what_it_kept() -> None:
    async with two_databases(SUPABASE) as dbs:
        await add_codes(dbs)
        await execute(dbs.remote_url, "INSERT INTO events (id) VALUES (2)")
        await rpc(dbs, "request_post_search($1, $2)", PRO, 1)
        await rpc(dbs, "request_post_search($1, $2)", PRO, 2)
        asked: list[int] = []

        async def find(event_id: int, *, correlation_id: str | None = None) -> dict:
            asked.append(event_id)
            if event_id == 2:
                raise RuntimeError("Google vraagt een captcha")
            return {"found": 30, "kept": [{}, {}, {}], "stored": 3, "paid": "uit"}

        service = PostSearchRequestService(queue_session_factory=dbs.remote, find=find)
        stats = await service.run_pending(limit=5)
        assert (stats["ran"], stats["done"], stats["failed"]) == (2, 1, 1)
        assert asked == [1, 2]

        done = await rpc(dbs, "post_search_for_event($1)", 1)
        assert (done["status"], done["found"], done["kept"]) == ("klaar", 30, 3)
        assert done["finished_at"] is not None
        failed = await rpc(dbs, "post_search_for_event($1)", 2)
        assert failed["status"] == "fout"
        assert failed["status_reason"] == "Google vraagt een captcha"


async def test_without_the_migration_the_job_does_nothing() -> None:
    async with two_databases(NEWS) as dbs:
        service = PostSearchRequestService(queue_session_factory=dbs.remote)
        assert "skipped" in await service.run_pending(limit=1)
