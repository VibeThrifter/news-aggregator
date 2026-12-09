"""Instellingen (INFRA-4): every setting of Beheer in one register, and the job switches."""

from __future__ import annotations

import pytest

from backend.app.core import settings_registry as registry
from backend.app.core.settings_registry import BY_KEY, GROUPS, SETTINGS, SettingError
from backend.tests.unit._exploration_fixtures import real_module


def test_every_setting_is_complete_and_its_default_fits() -> None:
    groups = {group.key for group in GROUPS}
    assert len(BY_KEY) == len(SETTINGS)
    for setting in SETTINGS:
        assert setting.label and setting.group in groups, setting.key
        assert all(extra in groups for extra in setting.also_in), setting.key
        if setting.source == "llm_config":
            stored = registry.stored_default(setting)
            assert registry.encode(setting, stored if setting.kind != "switch" else setting.default)
            assert registry.decode(setting, stored) == setting.default, setting.key
        else:
            assert setting.env_field


def test_what_costs_money_is_off_until_switched_on() -> None:
    paid = [setting for setting in SETTINGS if setting.cost == "geld"]
    assert {setting.key for setting in paid} >= {"x_search_paid", "research_paid"}
    assert all(setting.default is False for setting in paid)
    assert BY_KEY["loose_items"].default is False
    assert BY_KEY["research_level_default"].default == "uit"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("loose_items", "misschien"),
        ("loose_wait_hours", 0),
        ("loose_wait_hours", 2.5),
        ("loose_wait_hours", "veel"),
        ("event_score_threshold", 1.5),
        ("research_level_lead", "maximaal"),
        ("provider_factual", ""),
        ("standards_enabled", True),
    ],
)
def test_a_value_that_does_not_fit_is_refused(key: str, value: object) -> None:
    with pytest.raises(SettingError):
        registry.encode(BY_KEY[key], value)


def test_values_are_stored_as_the_backend_reads_them() -> None:
    assert registry.encode(BY_KEY["loose_items"], True) == "true"
    assert registry.encode(BY_KEY["loose_wait_hours"], "12") == "12"
    # The event service reads its numbers from .env: read-only in Beheer
    assert BY_KEY["event_score_threshold"].source == "env"
    assert registry.encode(BY_KEY["research_level_lead"], "Diep") == "diep"
    assert registry.decode(BY_KEY["loose_wait_hours"], "kapot") == 24
    assert registry.decode(BY_KEY["research_level_lead"], "onzin") == "normaal"


def test_the_page_gets_every_setting_with_its_group_and_note() -> None:
    values = {setting.key: setting.default for setting in SETTINGS}
    page = registry.describe(values, jobs={"talkshows": False, "official_sources": True})
    by_group = {group["key"]: group["settings"] for group in page["groups"]}
    assert [group["key"] for group in page["groups"]] == [group.key for group in GROUPS]
    # A paid switch also stands under "Wat geld kost"
    assert "research_paid" in {item["key"] for item in by_group["geld"]}
    assert "research_paid" in {item["key"] for item in by_group["doorzoeken"]}
    talkshows = next(item for item in by_group["nieuws"] if item["key"] == "job_talkshows")
    assert (
        talkshows["editable"] is False
        and talkshows["value"] is False
        and ".env" in talkshows["note"]
    )
    official = next(item for item in by_group["rond"] if item["key"] == "job_official_sources")
    assert official["editable"] is True and official["value"] is True
    env = next(item for item in by_group["analyse"] if item["key"] == "standards_enabled")
    assert env["editable"] is False


@pytest.mark.asyncio
async def test_a_job_switch_pauses_and_resumes_its_job(tmp_path) -> None:
    module = real_module("backend.app.core.scheduler")
    scheduler = module.NewsAggregatorScheduler()
    scheduler._state_file = tmp_path / "scheduler_state.json"
    scheduler.start()
    try:
        assert scheduler.job_ids()["official_sources"] is True
        values = {key: True for key in registry.JOB_SWITCHES.values()}
        values["job_official_sources"] = False
        assert scheduler.apply_job_switches(values) == {"official_sources": "paused"}
        assert scheduler.scheduler.get_job("official_sources").next_run_time is None
        # Nothing to do the second time
        assert scheduler.apply_job_switches(values) == {}

        values["job_official_sources"] = True
        assert scheduler.apply_job_switches(values) == {"official_sources": "resumed"}
        assert scheduler.scheduler.get_job("official_sources").next_run_time is not None

        # While the backend is paused, a job of the pause stays paused; the others follow
        scheduler.set_paused(True)
        assert scheduler.apply_job_switches(values) == {}
        assert scheduler.scheduler.get_job("official_sources").next_run_time is None
        assert scheduler.scheduler.get_job("copy_detection").next_run_time is not None
    finally:
        scheduler.set_paused(False)
        scheduler.shutdown()
