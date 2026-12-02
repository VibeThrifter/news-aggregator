"""Claude Code as an LLM provider: the ``claude`` command on this machine, not an API key.

Owner's request (2026-10-03): let Claude Code do the AI work instead of DeepSeek, selectable per
pipeline step. Every call starts ``claude -p`` with the prompt on stdin and reads its events
(``--output-format stream-json``): the answer, and the subscription's limits (how much of the
5-hour window and of the week is used), noted for the admin dashboard (``llm/usage.py``). The call
uses the login of the user running the backend (their Claude subscription): ``ANTHROPIC_API_KEY``
is removed from its environment.

- No tools, no MCP servers, no settings or project context (``CLAUDE.md``): it runs in its own
  empty working directory with its own system prompt, so it only answers the prompt.
- Structured answers: the Pydantic schema is passed as ``--json-schema``; the validated
  ``structured_output`` is used, else the text answer is parsed like the other providers do.
- Selectable in ``llm_config`` per step: ``claude-code`` (the model of the CLI or
  ``CLAUDE_CODE_MODEL``) or ``claude-code:<model>`` (``haiku``, ``sonnet``, ``opus`` or a full id).
- Every call runs with ``CLAUDE_CODE_EFFORT`` (default medium; the CLI's own default may be high).
- At most ``CLAUDE_CODE_MAX_PARALLEL`` calls run at once; each has ``CLAUDE_CODE_TIMEOUT_SECONDS``.
  A waiting call of the news pipeline (classification, event assignment) gets the next free slot
  before the others (``NEWS_PIPELINE_PRIORITY``).
"""

from __future__ import annotations

import asyncio
import heapq
import itertools
import json
import os
import re
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, TypeVar

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import get_logger
from backend.app.llm.client import (
    BaseLLMClient,
    LLMAuthenticationError,
    LLMGenericResult,
    LLMQuotaExhaustedError,
    LLMResponse,
    LLMResponseError,
    LLMResult,
    LLMTimeoutError,
    _normalize_spectrum_values,
    _strip_markdown_fences,
)
from backend.app.llm.schemas import InsightsPayload
from backend.app.llm.usage import note_llm_call

logger = get_logger(__name__).bind(component="ClaudeCodeClient")

T = TypeVar("T")

PROVIDER = "claude-code"
SYSTEM_PROMPT = (
    "Je bent een pluriformiteitsanalist die Nederlandstalige nieuwsgebeurtenissen objectief duidt. "
    "Je beantwoordt alleen de opdracht in het bericht, zonder vragen terug en zonder tools."
)
JSON_ONLY = "\n\nAntwoord uitsluitend met één JSON-object, zonder uitleg en zonder codeblok."
# Errors in the answer that mean the subscription limit is reached for now
LIMIT_WORDS = (
    "usage limit",
    "rate limit",
    "limit reached",
    "hit your limit",
    "too many requests",
    "overloaded",
)

# Who waits for a slot first: the news pipeline's short calls (Haiku, ±7 s) go before the
# analyses that every link starts and the backfill (Sonnet, up to two minutes a call). Those used
# to hold both slots while the poll queued behind them: on 2026-10-08 evening half of the polls ran
# into their 300 s limit
NEWS_PIPELINE_PRIORITY = 0
DEFAULT_PRIORITY = 1

# Haiku now and then closes a field of its structured answer with its own tag ("</summary>") or
# as JSON ('",') instead of with the tool's tag; the CLI then reads the next field into this one.
# 80 analyses from 2026-10-14 to 11-19 (21 of 996 in the last 30 days) had
# '</summary>\n<parameter name="timeline">[…]' at the end of the summary on the page, and an empty
# timeline (2: clusters) in the analysis.
LEAKED_FIELD = re.compile(
    r'(?:</\w+>|",?)\s*<parameter name="(?P<name>\w+)">(?P<value>.*)\Z', re.S
)


class _Slots:
    """At most ``size`` holders at once; waiting callers get a slot in order of priority (lower
    first), then in order of arrival."""

    def __init__(self, size: int) -> None:
        self._free = max(1, size)
        self._waiting: list[tuple[int, int, asyncio.Future[None]]] = []
        self._arrivals = itertools.count()

    @asynccontextmanager
    async def hold(self, priority: int = DEFAULT_PRIORITY) -> AsyncIterator[None]:
        await self._acquire(priority)
        try:
            yield
        finally:
            self._release()

    async def _acquire(self, priority: int) -> None:
        if self._free > 0 and not self._waiting:
            self._free -= 1
            return
        waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        heapq.heappush(self._waiting, (priority, next(self._arrivals), waiter))
        try:
            await waiter
        except asyncio.CancelledError:
            if waiter.done() and not waiter.cancelled():  # handed a slot just before: pass it on
                self._release()
            raise

    def _release(self) -> None:
        # A slot goes straight to the first live waiter (a cancelled waiter is done already)
        while self._waiting:
            _, _, waiter = heapq.heappop(self._waiting)
            if not waiter.done():
                waiter.set_result(None)
                return
        self._free += 1


# One set of slots per process: at most N claude processes at the same time
_SLOTS: _Slots | None = None
_SLOTS_SIZE = 0


def provider_model(provider: str | None) -> str | None:
    """``claude-code:sonnet`` → ``sonnet``; ``claude-code`` → None (the default model)."""

    if not provider or ":" not in provider:
        return None
    model = provider.split(":", 1)[1].strip()
    return model or None


def is_claude_code(provider: str | None) -> bool:
    name = (provider or "").strip().lower()
    return name in ("claude", "claude-code", "claude_code") or name.startswith(
        ("claude-code:", "claude_code:")
    )


def repair_leaked_fields(data: dict[str, Any]) -> list[str]:
    """Put fields that ended up inside a text field (``LEAKED_FIELD``) back in their own place.

    The text field is cut where the leak starts. A leaked field goes in its place only when that
    field did not come through itself. Returns the names of the fields changed (empty: nothing to
    repair).
    """

    changed: list[str] = []
    for key, value in list(data.items()):
        if not isinstance(value, str):
            continue
        match = LEAKED_FIELD.search(value)
        if match is None:
            continue
        data[key] = value[: match.start()].rstrip()
        changed.append(key)
        name, rest = match.group("name"), match.group("value")
        while True:
            # A leaked field may itself be closed with its own tag and hold the next one
            inner = LEAKED_FIELD.search(rest)
            raw = (rest[: inner.start()] if inner else rest).strip()
            raw = re.sub(r"</parameter>\s*\Z", "", raw).strip()
            if data.get(name) in (None, "", [], {}):
                try:
                    data[name] = json.loads(raw)
                    changed.append(name)
                except ValueError:
                    if raw and raw[0] not in "[{":
                        data[name] = raw
                        changed.append(name)
            if inner is None:
                break
            name, rest = inner.group("name"), inner.group("value")
    return changed


def _slots(size: int) -> _Slots:
    global _SLOTS, _SLOTS_SIZE
    if _SLOTS is None or _SLOTS_SIZE != size:
        _SLOTS, _SLOTS_SIZE = _Slots(size), size
    return _SLOTS


def _workdir() -> Path:
    """An empty directory: no CLAUDE.md or project settings to pick up."""

    path = Path(tempfile.gettempdir()) / "pluriformiteit-claude-code"
    path.mkdir(parents=True, exist_ok=True)
    return path


class ClaudeCodeClient(BaseLLMClient):
    """Runs prompts through the local Claude Code CLI (``claude -p``)."""

    provider = PROVIDER

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        model: str | None = None,
        priority: int = DEFAULT_PRIORITY,
    ) -> None:
        self.settings = settings or get_settings()
        self.model = model or self.settings.claude_code_model or None
        self.priority = priority

    @property
    def model_name(self) -> str:
        return f"claude-code:{self.model}" if self.model else "claude-code"

    def _command(self, schema: dict[str, Any] | None) -> list[str]:
        command = [
            self.settings.claude_code_bin,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--tools",
            "",
            "--strict-mcp-config",
            "--setting-sources",
            "",
            "--no-session-persistence",
            "--system-prompt",
            SYSTEM_PROMPT,
        ]
        if self.model:
            command += ["--model", self.model]
        if self.settings.claude_code_effort:
            command += ["--effort", self.settings.claude_code_effort]
        if schema is not None:
            command += ["--json-schema", json.dumps(schema, ensure_ascii=False)]
        return command

    @staticmethod
    def _events(text: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """The result envelope and the subscription's limits in the CLI's output.

        stream-json prints one event per line: the limits in ``rate_limit_event``, the answer in
        ``result``. A single JSON object (``--output-format json``) is the envelope itself.
        """

        envelope: dict[str, Any] = {}
        limits: dict[str, Any] | None = None
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") == "rate_limit_event":
                info = event.get("rate_limit_info")
                limits = info if isinstance(info, dict) else limits
            elif event.get("type") == "result":
                envelope = event
        if not envelope and text:
            try:
                whole = json.loads(text)
            except json.JSONDecodeError:
                whole = None
            envelope = whole if isinstance(whole, dict) else {}
        return envelope, limits

    def _used_model(self, envelope: dict[str, Any]) -> str:
        """The model that answered (``claude-haiku-5-5``), else the one asked for."""

        models = envelope.get("modelUsage")
        if not isinstance(models, dict) or not models:
            return self.model or PROVIDER

        def cost(name: str) -> float:
            entry = models[name]
            return float(entry.get("costUSD") or 0) if isinstance(entry, dict) else 0.0

        return max(models, key=cost)

    async def _run(
        self, prompt: str, *, schema: dict[str, Any] | None, correlation_id: str | None
    ) -> dict[str, Any]:
        """Start ``claude -p`` and return its result envelope."""

        env = {key: value for key, value in os.environ.items() if key != "ANTHROPIC_API_KEY"}
        timeout = self.settings.claude_code_timeout_seconds
        async with _slots(self.settings.claude_code_max_parallel).hold(self.priority):
            try:
                process = await asyncio.create_subprocess_exec(
                    *self._command(schema),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=str(_workdir()),
                    env=env,
                )
            except FileNotFoundError as exc:
                command = self.settings.claude_code_bin
                raise LLMAuthenticationError(
                    f"Claude Code niet gevonden ({command}); installeer het of zet CLAUDE_CODE_BIN"
                ) from exc
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(prompt.encode("utf-8")), timeout=timeout
                )
            except asyncio.TimeoutError as exc:
                process.kill()
                await process.wait()
                raise LLMTimeoutError(
                    f"Claude Code antwoordde niet binnen {timeout} seconden"
                ) from exc

        text = stdout.decode("utf-8", errors="replace").strip()
        envelope, limits = self._events(text)
        failed = process.returncode != 0 or bool(envelope.get("is_error")) or not envelope
        if envelope or limits:
            note_llm_call(
                provider=PROVIDER,
                model=self._used_model(envelope),
                usage=envelope.get("usage"),
                ok=not failed,
                cost_usd=envelope.get("total_cost_usd"),
                duration_ms=envelope.get("duration_ms"),
                rate_limit=limits,
            )
        message = str(
            envelope.get("result") or stderr.decode("utf-8", errors="replace") or text[-300:]
        )[:300]
        if failed:
            lowered = message.lower()
            rejected = (limits or {}).get("status") == "rejected"
            if rejected or any(word in lowered for word in LIMIT_WORDS):
                raise LLMQuotaExhaustedError(f"Claude Code: {message}", provider=PROVIDER)
            if "login" in lowered or "authenticat" in lowered or "api key" in lowered:
                raise LLMAuthenticationError(f"Claude Code is niet ingelogd: {message}")
            raise LLMResponseError(f"Claude Code faalde: {message}", retryable=True)
        logger.info(
            "llm_call_succeeded",
            provider=PROVIDER,
            model=self.model_name,
            duration_ms=envelope.get("duration_ms"),
            prompt_length=len(prompt),
            correlation_id=correlation_id,
        )
        return envelope

    async def _json(
        self, prompt: str, schema_class: type[T], *, correlation_id: str | None
    ) -> tuple[T, str, dict[str, Any]]:
        """Run with the schema; one retry for a provider hiccup or an answer that does not fit."""

        schema: dict[str, Any] | None = schema_class.model_json_schema()  # type: ignore[attr-defined]
        last: Exception | None = None
        for attempt in (1, 2):
            try:
                envelope = await self._run(
                    prompt + JSON_ONLY, schema=schema, correlation_id=correlation_id
                )
            except LLMResponseError as exc:
                last = exc
                # The schema itself may be what the CLI rejects: the second try goes without it
                schema = None
                continue
            structured = envelope.get("structured_output")
            if isinstance(structured, dict):
                repaired = repair_leaked_fields(structured)
                if repaired:
                    logger.warning(
                        "claude_code_leaked_fields_repaired",
                        fields=repaired,
                        correlation_id=correlation_id,
                    )
            raw = (
                json.dumps(structured, ensure_ascii=False)
                if structured is not None
                else str(envelope.get("result") or "")
            )
            content = _normalize_spectrum_values(_strip_markdown_fences(raw))
            try:
                return schema_class.model_validate_json(content), content, envelope  # type: ignore[attr-defined]
            except Exception as exc:
                logger.warning(
                    "claude_code_json_invalid",
                    attempt=attempt,
                    error=str(exc)[:200],
                    correlation_id=correlation_id,
                )
                last = LLMResponseError(
                    f"JSON van Claude Code klopt niet: {str(exc)[:200]}", retryable=True
                )
        raise last or LLMResponseError("Claude Code gaf geen antwoord")

    @staticmethod
    def _usage(envelope: dict[str, Any]) -> dict[str, Any] | None:
        usage = envelope.get("usage")
        if not isinstance(usage, dict):
            return None
        return {
            "prompt_tokens": usage.get("input_tokens"),
            "completion_tokens": usage.get("output_tokens"),
            "cost_usd": envelope.get("total_cost_usd"),
        }

    async def generate(self, prompt: str, *, correlation_id: str | None = None) -> LLMResult:
        payload, content, envelope = await self._json(
            prompt, InsightsPayload, correlation_id=correlation_id
        )
        return LLMResult(
            provider=PROVIDER,
            model=self.model_name,
            payload=payload,
            raw_content=content,
            usage=self._usage(envelope),
        )

    async def generate_text(
        self,
        prompt: str,
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        correlation_id: str | None = None,
    ) -> LLMResponse:
        envelope = await self._run(prompt, schema=None, correlation_id=correlation_id)
        return LLMResponse(
            provider=PROVIDER,
            model=self.model_name,
            content=str(envelope.get("result") or "").strip(),
            usage=self._usage(envelope),
        )

    async def generate_json(
        self,
        prompt: str,
        schema_class: type[T],
        *,
        correlation_id: str | None = None,
    ) -> LLMGenericResult:
        payload, content, envelope = await self._json(
            prompt, schema_class, correlation_id=correlation_id
        )
        return LLMGenericResult(
            provider=PROVIDER,
            model=self.model_name,
            payload=payload,
            raw_content=content,
            usage=self._usage(envelope),
        )


__all__ = [
    "DEFAULT_PRIORITY",
    "NEWS_PIPELINE_PRIORITY",
    "ClaudeCodeClient",
    "is_claude_code",
    "provider_model",
    "repair_leaked_fields",
]
