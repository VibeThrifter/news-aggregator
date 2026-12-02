"""Claude Code as LLM provider: the local `claude` CLI, selectable per step in llm_config.

A fake `claude` script plays the CLI: it prints the events of `claude -p --output-format
stream-json` (the subscription's limits, then the result envelope) and reports what it was started
with (arguments, API key in the environment).
"""

from __future__ import annotations

import asyncio
import json
import stat
import sys
from pathlib import Path

import pytest
from pydantic import BaseModel

from backend.app.core.config import get_settings
from backend.app.llm.claude_code import (
    DEFAULT_PRIORITY,
    NEWS_PIPELINE_PRIORITY,
    ClaudeCodeClient,
    _Slots,
    is_claude_code,
    provider_model,
    repair_leaked_fields,
)
from backend.app.llm.client import LLMQuotaExhaustedError, LLMTimeoutError
from backend.app.llm.providers import build_llm_client
from backend.app.llm.usage import latest_limits, llm_step, take_pending

FAKE = """#!{python}
import json, os, sys, time
prompt = sys.stdin.read()
args = sys.argv[1:]
mode = os.environ.get("FAKE_CLAUDE_MODE", "structured")
seen = {{"args": args, "api_key": "ANTHROPIC_API_KEY" in os.environ, "cwd": os.getcwd(), "prompt": prompt}}
with open(os.environ["FAKE_CLAUDE_LOG"], "w") as log:
    json.dump(seen, log)
if mode == "sleep":
    time.sleep(5)
if mode == "limit":
    print(json.dumps({{"type": "result", "is_error": True, "result": "Claude AI usage limit reached|1759500000"}}))
    sys.exit(1)
if mode == "rejected":
    print(json.dumps({{"type": "rate_limit_event", "rate_limit_info": {{"status": "rejected",
        "resetsAt": 1792016400, "rateLimitType": "five_hour",
        "unifiedWindows": {{"five_hour": {{"utilization": 1.0, "resetsAt": 1792016400}}}}}}}}))
    print(json.dumps({{"type": "result", "is_error": True, "result": "Er ging iets mis"}}))
    sys.exit(1)
print(json.dumps({{"type": "system", "subtype": "init", "model": "claude-haiku-5-5"}}))
print(json.dumps({{"type": "rate_limit_event", "rate_limit_info": {{"status": "allowed",
    "resetsAt": 1792016400, "rateLimitType": "five_hour", "isUsingOverage": False,
    "unifiedWindows": {{"five_hour": {{"utilization": 0.24, "resetsAt": 1792016400}},
                       "seven_day": {{"utilization": 0.4, "resetsAt": 1792447200}}}}}}}}))
envelope = {{"type": "result", "subtype": "success", "is_error": False, "duration_ms": 12,
            "usage": {{"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 535,
                      "cache_creation_input_tokens": 3003}},
            "modelUsage": {{"claude-haiku-5-5": {{"costUSD": 0.001}}}}, "total_cost_usd": 0.001}}
if mode == "structured":
    envelope["structured_output"] = {{"category": "politiek", "reason": "kabinet"}}
    envelope["result"] = "zie structured_output"
elif mode == "leaked":
    envelope["structured_output"] = {{"summary": "Titel\\n\\nHet verhaal.</summary>\\n<parameter name=\\"timeline\\">[{{\\"time\\": \\"2026\\", \\"headline\\": \\"Begin\\"}}]", "clusters": [{{"label": "Een invalshoek"}}]}}
    envelope["result"] = "zie structured_output"
else:
    envelope["result"] = "```json\\n{{\\"category\\": \\"economie\\", \\"reason\\": \\"gas\\"}}\\n```"
print(json.dumps(envelope))
"""


class Category(BaseModel):
    category: str
    reason: str


class Summary(BaseModel):
    summary: str
    timeline: list[dict] = []
    clusters: list[dict] = []


@pytest.fixture
def fake_claude(tmp_path: Path, monkeypatch):
    script = tmp_path / "claude"
    script.write_text(FAKE.format(python=sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "seen.json"
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-be-used")
    settings = get_settings().model_copy(
        update={"claude_code_bin": str(script), "claude_code_timeout_seconds": 30}
    )

    def seen() -> dict:
        return json.loads(log.read_text())

    return settings, seen


def test_selectable_per_step_with_a_model():
    assert is_claude_code("claude-code") and is_claude_code("Claude-Code:haiku")
    assert not is_claude_code("deepseek")
    assert provider_model("claude-code:sonnet") == "sonnet"
    assert provider_model("claude-code") is None
    client = build_llm_client("claude-code:haiku", get_settings())
    assert isinstance(client, ClaudeCodeClient) and client.model_name == "claude-code:haiku"


async def test_structured_answer_without_tools_context_or_api_key(fake_claude):
    settings, seen = fake_claude
    client = ClaudeCodeClient(settings=settings, model="haiku")
    result = await client.generate_json("Welke categorie?", Category)

    assert result.payload == Category(category="politiek", reason="kabinet")
    assert result.provider == "claude-code" and result.model == "claude-code:haiku"
    assert result.usage == {"prompt_tokens": 10, "completion_tokens": 5, "cost_usd": 0.001}
    call = seen()
    args = call["args"]
    assert args[:4] == ["-p", "--output-format", "stream-json", "--verbose"]
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--model") + 1] == "haiku"
    # Owner 2026-10-09: medium effort on every step (the CLI default may be high)
    assert args[args.index("--effort") + 1] == "medium"
    assert json.loads(args[args.index("--json-schema") + 1])["required"] == ["category", "reason"]
    assert "--strict-mcp-config" in args and "--no-session-persistence" in args
    # The subscription login, never an API key; an empty working directory (no CLAUDE.md)
    assert call["api_key"] is False
    assert "pluriformiteit-claude-code" in call["cwd"]
    assert call["prompt"].startswith("Welke categorie?")


async def test_reads_the_text_answer_when_there_is_no_structured_output(fake_claude, monkeypatch):
    settings, _ = fake_claude
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "text")
    result = await ClaudeCodeClient(settings=settings).generate_json("Welke categorie?", Category)
    assert result.payload.category == "economie"
    text = await ClaudeCodeClient(settings=settings).generate_text("Zeg iets")
    assert text.content.startswith("```json")


async def test_a_reached_limit_is_a_quota_error(fake_claude, monkeypatch):
    settings, _ = fake_claude
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "limit")
    with pytest.raises(LLMQuotaExhaustedError):
        await ClaudeCodeClient(settings=settings).generate_json("x", Category)


async def test_a_call_noted_with_its_tokens_step_and_the_subscription_limits(fake_claude):
    """AI-gebruik in Beheer: tokens per step, and how much of the 5-hour window and the week."""
    settings, _ = fake_claude
    take_pending()
    with llm_step("factual"):
        await ClaudeCodeClient(settings=settings, model="haiku").generate_json("x", Category)

    [call] = take_pending()
    assert call["provider"] == "claude-code" and call["model"] == "claude-haiku-5-5"
    assert call["step"] == "factual" and call["ok"] is True
    assert (call["input_tokens"], call["output_tokens"]) == (10, 5)
    assert (call["cache_read_tokens"], call["cache_write_tokens"]) == (535, 3003)
    assert call["cost_usd"] == 0.001 and call["duration_ms"] == 12
    windows = call["rate_limit"]["unifiedWindows"]
    assert windows["five_hour"]["utilization"] == 0.24
    assert windows["seven_day"]["utilization"] == 0.4
    assert latest_limits()["info"]["status"] == "allowed"


async def test_a_rejected_subscription_is_a_quota_error_whatever_the_message(
    fake_claude, monkeypatch
):
    settings, _ = fake_claude
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "rejected")
    take_pending()
    with pytest.raises(LLMQuotaExhaustedError):
        await ClaudeCodeClient(settings=settings).generate_text("x")
    [call] = take_pending()
    assert call["ok"] is False and call["rate_limit"]["status"] == "rejected"


async def test_a_call_that_takes_too_long_times_out(fake_claude, monkeypatch):
    settings, _ = fake_claude
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "sleep")
    quick = settings.model_copy(update={"claude_code_timeout_seconds": 1})
    with pytest.raises(LLMTimeoutError):
        await ClaudeCodeClient(settings=quick).generate_text("x")


async def test_a_waiting_news_call_gets_the_next_slot_before_earlier_analyses():
    """The analyses every link starts (Sonnet, up to two minutes a call) held both slots while
    the poll's short calls queued behind them: half the polls of 2026-10-08 evening timed out."""
    slots = _Slots(1)
    order: list[str] = []
    release = asyncio.Event()

    async def call(name: str, priority: int) -> None:
        async with slots.hold(priority):
            order.append(name)
            if name == "analysis 1":
                await release.wait()

    first = asyncio.create_task(call("analysis 1", DEFAULT_PRIORITY))
    await asyncio.sleep(0)
    waiting = [
        asyncio.create_task(call("analysis 2", DEFAULT_PRIORITY)),
        asyncio.create_task(call("classification", NEWS_PIPELINE_PRIORITY)),
        asyncio.create_task(call("analysis 3", DEFAULT_PRIORITY)),
        asyncio.create_task(call("event assignment", NEWS_PIPELINE_PRIORITY)),
    ]
    await asyncio.sleep(0)
    release.set()
    await asyncio.gather(first, *waiting)

    assert order == ["analysis 1", "classification", "event assignment", "analysis 2", "analysis 3"]


async def test_never_more_calls_at_once_than_there_are_slots():
    slots = _Slots(2)
    running = most = 0

    async def call(priority: int) -> None:
        nonlocal running, most
        async with slots.hold(priority):
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.01)
            running -= 1

    await asyncio.gather(*(call(index % 2) for index in range(7)))

    assert most == 2


async def test_a_cancelled_waiter_does_not_keep_a_slot():
    """A poll that times out cancels its waiting calls; their slot must not get lost."""
    slots = _Slots(1)
    release = asyncio.Event()

    async def holder() -> None:
        async with slots.hold():
            await release.wait()

    async def waiter() -> None:
        async with slots.hold(NEWS_PIPELINE_PRIORITY):
            pass

    held = asyncio.create_task(holder())
    await asyncio.sleep(0)
    cancelled = asyncio.create_task(waiter())
    await asyncio.sleep(0)
    cancelled.cancel()
    release.set()
    await held
    with pytest.raises(asyncio.CancelledError):
        await cancelled

    await asyncio.wait_for(waiter(), timeout=1)


def test_the_news_steps_ask_for_their_slot_first():
    client = build_llm_client("claude-code:haiku", get_settings(), priority=NEWS_PIPELINE_PRIORITY)
    assert client.priority == NEWS_PIPELINE_PRIORITY
    assert build_llm_client("claude-code:sonnet", get_settings()).priority == DEFAULT_PRIORITY


async def test_without_an_effort_the_cli_picks_its_own(fake_claude):
    settings, seen = fake_claude
    await ClaudeCodeClient(settings=settings.model_copy(update={"claude_code_effort": None})).generate_text("x")
    assert "--effort" not in seen()["args"]


def test_a_field_leaked_into_the_summary_goes_back_to_its_own_place():
    # As stored for event 12503 (2026-11-18): the timeline at the end of the summary, empty itself
    data = {
        "summary": 'Titel\n\nHet verhaal.</summary>\n<parameter name="timeline">'
        '[{"time": "2024-12-08", "headline": "Man doodgestoken"}]',
        "timeline": [],
        "clusters": [{"label": "Een invalshoek"}],
    }

    assert repair_leaked_fields(data) == ["summary", "timeline"]
    assert data["summary"] == "Titel\n\nHet verhaal."
    assert data["timeline"] == [{"time": "2024-12-08", "headline": "Man doodgestoken"}]
    assert data["clusters"] == [{"label": "Een invalshoek"}]


def test_a_chain_of_leaked_fields_and_a_field_that_came_through_itself():
    data = {
        "summary": 'Het verhaal.</summary>\n<parameter name="timeline">[]</timeline>\n'
        '<parameter name="zoektermen">["spreidingswet"]</parameter>',
        "timeline": [{"time": "2026", "headline": "Al goed"}],
    }

    assert repair_leaked_fields(data) == ["summary", "zoektermen"]
    assert data["summary"] == "Het verhaal."
    assert data["timeline"] == [{"time": "2026", "headline": "Al goed"}]
    assert data["zoektermen"] == ["spreidingswet"]


def test_a_field_closed_as_json_leaks_too():
    # Event 9566 (2026-10-15): the summary closed with '",' as if it were JSON
    data = {"summary": 'Het verhaal.",\n<parameter name="timeline">[{"time": "2026"}]', "timeline": []}

    assert repair_leaked_fields(data) == ["summary", "timeline"]
    assert data["summary"] == "Het verhaal."
    assert data["timeline"] == [{"time": "2026"}]


def test_a_summary_without_a_leak_stays_as_it_is():
    data = {"summary": "Een tekst met <b>een tag</b> en </summary> maar geen veld.", "timeline": []}

    assert repair_leaked_fields(data) == []
    assert data["summary"] == "Een tekst met <b>een tag</b> en </summary> maar geen veld."


async def test_a_leaked_answer_is_repaired_before_it_is_read(fake_claude, monkeypatch):
    settings, _ = fake_claude
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "leaked")
    result = await ClaudeCodeClient(settings=settings, model="haiku").generate_json("Vat samen", Summary)

    assert result.payload.summary == "Titel\n\nHet verhaal."
    assert result.payload.timeline == [{"time": "2026", "headline": "Begin"}]
    assert result.payload.clusters == [{"label": "Een invalshoek"}]
