"""Shared test setup."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _no_background_digests(monkeypatch: pytest.MonkeyPatch) -> list[list[int]]:
    """A test that adds foreign articles never starts the real Article Digest in the background
    (Story 14.57, ``foreign_text.digest_soon``): it would reach the real database and the LLM. The
    ids it would digest are noted here."""

    from backend.app.services import foreign_text

    started: list[list[int]] = []

    async def note(article_ids: list[int], correlation_id: str | None) -> None:
        started.append(list(article_ids))

    monkeypatch.setattr(foreign_text, "_digest_all", note)
    return started
