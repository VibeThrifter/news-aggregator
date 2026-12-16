"""Conflicten (Story 14.61): the service's decisions, without a database."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from backend.app.llm.conflict_check import ConflictCheck, ItemVerdict
from backend.app.services import event_conflicts as ec
from backend.app.services.conflict_register import item_text, load_register

T0 = datetime(2026, 11, 18, 12, tzinfo=timezone.utc)


def _item(i, title, headlines=(), day=0):
    return ec.ConflictItem(
        id=i,
        title=title,
        slug=f"item-{i}",
        first_seen_at=T0.replace(day=T0.day + day),
        outlets=["NOS"],
        headlines=list(headlines),
        text=item_text(title, None, headlines, []),
    )


class FakeLLM:
    def __init__(
        self, answer=lambda n: [ItemVerdict(nr=k, hoort=k % 2 == 1) for k in range(1, n + 1)]
    ):
        self.prompts: list[str] = []
        self.answer = answer

    async def generate_json(self, prompt, schema):
        self.prompts.append(prompt)
        n = (
            prompt.split("Berichten:\n")[1].count("\n")
            + 1
            - prompt.split("Berichten:\n")[1].count("   - ")
        )
        return SimpleNamespace(payload=ConflictCheck(oordeel=self.answer(n)))


def test_clean_title_takes_stars_out():
    assert ec.clean_title("**Drones op Kyiv**  vannacht") == "Drones op Kyiv vannacht"


def test_week_of_is_the_monday_in_amsterdam():
    # Sunday 23:30 UTC is Monday 00:30 in Amsterdam
    assert ec.week_of(datetime(2026, 11, 22, 23, 30, tzinfo=timezone.utc)) == "2026-11-23"
    assert ec.week_of(datetime(2026, 11, 18, 12, tzinfo=timezone.utc)) == "2026-11-16"


def test_pending_jobs_asks_every_pair_once():
    pairs = {"oekraine": [1, 2, 3], "gaza": [2]}
    todo, jobs = ec.pending_jobs(pairs, {(1, "oekraine"), (2, "gaza")}, 1)
    assert todo == {"oekraine": [2, 3]}
    assert jobs == [("oekraine", [2]), ("oekraine", [3])]


def test_wanted_rows_goes_before_and_caps_at_two():
    register = load_register()
    belongs = {
        1: {"afghanistan": None, "afghanistan-pakistan": None},
        2: {"oekraine": None, "gaza": None, "iran": None},
    }
    rows = ec.wanted_rows(belongs, {}, register, {"oekraine": 9, "gaza": 5, "iran": 1})
    assert rows[1] == {"afghanistan-pakistan": (None, "llm")}
    assert rows[2] == {"oekraine": (None, "llm"), "gaza": (None, "llm")}


def test_a_hand_row_always_stays():
    register = load_register()
    rows = ec.wanted_rows({3: {"gaza": None, "iran": None}}, {3: {"haiti": None}}, register, {})
    assert rows[3]["haiti"] == (None, "hand")
    assert len(rows[3]) == 2


def test_stale_rows_merged_item_loses_everything():
    have = [(1, "oekraine"), (2, "gaza"), (2, "iran")]
    wanted = {2: {"gaza": (None, "llm")}}
    # item 1 is in scope but not loaded (merged): its row goes; item 2 keeps gaza only
    assert ec.stale_rows(have, wanted, loaded=[2]) == [(1, "oekraine"), (2, "iran")]


@pytest.mark.asyncio
async def test_ask_maps_numbers_to_items_and_refuses_bad_answers():
    service = ec.EventConflictsService(llm=FakeLLM(), register=load_register())
    items = [_item(10, "Drones op Kyiv"), _item(11, "Poetin op bezoek")]
    got = await service.ask(load_register()["oekraine"], items, [])
    assert got == {10: (True, None), 11: (False, None)}

    service = ec.EventConflictsService(
        llm=FakeLLM(lambda n: [ItemVerdict(nr=1, hoort=True)]), register=load_register()
    )
    assert await service.ask(load_register()["oekraine"], items, []) is None


@pytest.mark.asyncio
async def test_ask_pending_asks_only_new_pairs_and_records(monkeypatch):
    llm = FakeLLM()
    service = ec.EventConflictsService(llm=llm, register=load_register())
    items = {
        1: _item(1, "Drones op Kyiv"),
        2: _item(2, "Bendes in Port-au-Prince", day=1),
        3: _item(3, "Kabinet valt over stikstof", day=2),
    }
    recorded: list = []

    async def asked(_items):
        return {(1, "oekraine")}

    async def examples():
        return {}

    async def provider():
        return "claude-code:haiku"

    async def record(verdicts, cid, prov):
        recorded.append((cid, dict(verdicts), prov))

    monkeypatch.setattr(service, "_asked", asked)
    monkeypatch.setattr(service, "_examples", examples)
    monkeypatch.setattr(service, "_provider", provider)
    monkeypatch.setattr(service, "_record", record)
    stats = await service._ask_pending(items, max_calls=None, dry_run=False)
    assert stats["candidates"] == 2 and stats["pending"] == 1 and stats["calls"] == 1
    assert recorded == [("haiti", {2: (True, None)}, "claude-code:haiku")]
    assert "Bendeoorlog in Haïti" in llm.prompts[0]

    stats = await service._ask_pending(items, max_calls=0, dry_run=False)
    assert stats["calls"] == 0


@pytest.mark.asyncio
async def test_refresh_does_nothing_while_the_switch_is_off(monkeypatch):
    service = ec.EventConflictsService(llm=FakeLLM(), register=load_register())

    async def off():
        return False

    monkeypatch.setattr(service, "enabled", off)
    assert await service.refresh() == {"skipped": "off"}


def test_daily_cap_counts_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(ec, "STATE_PATH", str(tmp_path / "state.json"))
    service = ec.EventConflictsService(register=load_register())
    assert service._calls_left(10) == 10
    service._count_calls(4)
    service._count_calls(3)
    assert service._calls_left(10) == 3
    assert service._calls_left(5) == 0
