"""The event assignment prompt (Story 14.54): rules v1 pinned to the prompt of before, v2 with
times and FOLLOWS, and the parsing of the answer."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from backend.app.db.models import Article, Event
from backend.app.llm.client import BaseLLMClient, LLMResponse
from backend.app.services.event_service import (
    ASSIGNMENT_RULES,
    RULES_BY_NAME,
    RULES_V1,
    RULES_V3,
    VERDICT_FORMAT_FOLLOWS,
    EventService,
    LLMEventDecision,
    _parse_follows,
    _parse_verdict,
    _sample_articles,
    assignment_prompt,
    parse_assignment,
)

UTC = timezone.utc


def _prompt_before_story_14_54(article, candidates, event_articles_map) -> str:
    """A literal copy of the general prompt of ``_llm_select_best_event`` until 2026-12-08."""

    event_articles_map = event_articles_map or {}

    # Build prompt with article and candidate events
    article_text = f"{article.title}\n\n{article.content[:1200] if article.content else ''}"
    article_locations = ", ".join(article.extracted_locations or ['unknown'])
    article_date = article.published_at.strftime('%Y-%m-%d') if article.published_at else 'unknown'

    candidates_text = []
    for idx, (event, score) in enumerate(candidates, 1):
        event_desc = f"EVENT {idx} (score={score:.2f}):\n"
        event_desc += f"  Title: {event.title}\n"
        if event.description:
            event_desc += f"  Summary: {event.description[:200]}\n"
        event_desc += f"  Type: {event.event_type or 'unknown'}\n"

        # Include sample article titles AND content snippets for better context
        event_articles = event_articles_map.get(event.id, [])
        if event_articles:
            sample_articles = []
            for a in _sample_articles(article, event_articles):
                if a.title:
                    # Include first 150 chars of content to help distinguish similar topics
                    snippet = ""
                    if a.content:
                        snippet = a.content[:150].replace('\n', ' ').strip()
                        if len(a.content) > 150:
                            snippet += "..."
                    sample_articles.append(f"'{a.title}'" + (f" ({snippet})" if snippet else ""))
            if sample_articles:
                event_desc += f"  Sample articles:\n"  # noqa: F541 - a literal copy
                for sample in sample_articles:
                    event_desc += f"    - {sample}\n"

        event_desc += f"  Last updated: {event.last_updated_at.strftime('%Y-%m-%d') if event.last_updated_at else 'unknown'}\n"
        candidates_text.append(event_desc)

    VERDICT_FORMAT = (  # noqa: N806 - the module constant of then, literally
        "Answer in exactly two lines:\n"
        "REASON: one short sentence: what the new article reports, and whether a candidate event "
        "reports that same news.\n"
        'VERDICT: "EVENT_1" or "EVENT_2" or "EVENT_3" or "NEW_EVENT"'
    )
    return f"""You cluster Dutch news articles into events. An event is ONE piece of news that several outlets report. Decide: does this article report the news of an existing event, or is it NEW_EVENT?

NEW ARTICLE:
Type: {article.event_type or 'unknown'}
Location: {article_locations}
Date: {article_date}
Text: {article_text}

CANDIDATE EVENTS:
{chr(10).join(candidates_text)}

DECISION RULES:

SAME EVENT = the same news:
• Another outlet on the same occurrence: the same statement, decision, verdict, match, accident, study or announcement (often the same press agency text under another headline)
• The same occurrence from another angle or with more details (a plan and the criticism it gets that day; a higher toll; a live blog)

NEW_EVENT = other news, also inside the same larger story:
• A new occurrence in that story: a later development, a side story, or a new statement of someone else on another day (the crash ≠ the minister's visit a day later; the election result ≠ a column about it)
• Different people/victims (even if same crime type)
• Different cities (even if same topic)
• Different sport (voetbal ≠ schaatsen ≠ wielrennen ≠ F1 ≠ tennis)
• Different competition or match (WK voetbal ≠ World Cup schaatsen)
• Same topic but separate incidents

EXAMPLES:
• "Rechter legt X taakstraf op" vs "Taakstraf voor X na mishandeling" → SAME EVENT (the same verdict)
• "WK voetbal loting" vs "World Cup schaatsen Heerenveen" → NEW_EVENT (different sports!)
• "Ajax wint van PSV" vs "Feyenoord verliest" → NEW_EVENT (different matches)
• "Steekpartij Amsterdam" vs "Steekpartij Rotterdam" → NEW_EVENT (different cities)

WARNING: "World Cup" / "WK" appears in MANY different sports. Always check WHICH sport by reading the article content snippets!

IMPORTANT: Read the sample article content snippets carefully - they reveal the actual topic (e.g., "schaatsen", "voetbal", "wielrennen").

{VERDICT_FORMAT}"""


def _article(id: int, title: str, *, published_at=None, fetched_at=None, content="", **extra):
    return Article(
        id=id,
        title=title,
        content=content,
        published_at=published_at,
        fetched_at=fetched_at,
        **extra,
    )


@pytest.fixture
def case():
    """A new NU.nl article on the collapsed Crimean bridge and two candidate items."""

    article = _article(
        111451,
        "Krimbrug gedeeltelijk ingestort na Oekraïense aanvallen",
        published_at=datetime(2026, 11, 17, 9, 45, 1, tzinfo=UTC),
        fetched_at=datetime(2026, 11, 17, 9, 50, tzinfo=UTC),
        content="De Krimbrug is gedeeltelijk ingestort.\n" + "Het verkeer ligt stil. " * 80,
        source_name="NU.nl",
        event_type="international",
        extracted_locations=["Krim", "Rusland"],
    )
    second_day = Event(
        id=12088,
        title="Oekraïne valt Krimbrug voor tweede dag op rij aan",
        description="Oekraïne viel de Krimbrug opnieuw aan. " * 10,
        event_type="international",
        last_updated_at=datetime(2026, 11, 17, 9, 28, tzinfo=UTC),
    )
    first_day = Event(
        id=11896,
        title="Krimbrug opnieuw doelwit van Oekraïense aanval",
        description=None,
        event_type=None,
        last_updated_at=None,
    )
    articles = {
        12088: [
            _article(
                111034,
                "Rusland: Krimbrug voor tweede dag op rij aangevallen",
                published_at=datetime(2026, 11, 17, 1, 8, 42, tzinfo=UTC),
                content="Rusland meldt een nieuwe aanval op de Krimbrug.",
                source_name="De Dagelijkse Standaard",
            ),
            _article(
                111248,
                "Krimbrug deels ingestort na nieuwe Oekraïense aanvallen, autoverkeer stilgelegd",
                published_at=datetime(2026, 11, 17, 8, 26, 7, tzinfo=UTC),
                content="Een deel van de Krimbrug is ingestort.\n" + "Beelden tonen schade. " * 20,
                source_name="NOS",
            ),
            # Naive: stored without its zone, which is UTC
            _article(
                111380,
                "Krimbrug deels ingestort na Oekraïense aanval, verkeer stilgelegd",
                published_at=datetime(2026, 11, 17, 9, 28, 34),
                content="",
                source_name="RTL Nieuws",
            ),
            _article(111999, "", published_at=datetime(2026, 11, 17, 3, 0, tzinfo=UTC)),
        ],
    }
    candidates = [(second_day, 0.734), (first_day, 0.512)]
    return article, candidates, articles


def test_rules_v1_is_the_prompt_of_before(case) -> None:
    article, candidates, articles = case
    assert assignment_prompt(article, candidates, articles, rules=RULES_V1) == (
        _prompt_before_story_14_54(article, candidates, articles)
    )


def test_rules_v1_without_dates_or_articles(case) -> None:
    article, candidates, _ = case
    article.published_at = None
    article.extracted_locations = None
    assert assignment_prompt(article, candidates, None, rules=RULES_V1) == (
        _prompt_before_story_14_54(article, candidates, None)
    )
    assert "Date: unknown" in assignment_prompt(article, candidates, {}, rules=RULES_V1)


def test_the_measured_rules_are_the_default_and_named() -> None:
    # v3 was measured against v1, v2 and v4 (Story 14.54); the old rules stay for the comparison
    assert ASSIGNMENT_RULES is RULES_V3
    assert RULES_BY_NAME == {"v1": RULES_V1, "v3": RULES_V3}
    assert RULES_V3.show_times and not RULES_V1.show_times
    # The run-up to an occurrence belongs to it, and the two-day limit names what to compare
    assert "the run-up to it (the preview of a match" in RULES_V3.rules
    assert "more than two days after the event's newest article (compare the dates)" in RULES_V3.rules


def test_the_rules_show_amsterdam_times(case) -> None:
    article, candidates, articles = case
    prompt = assignment_prompt(article, candidates, articles)

    assert prompt.startswith(
        "You cluster Dutch news articles into events. An event is ONE occurrence, with everything "
        "the outlets publish about it in the day or two around it. Decide: is this article about "
        "the occurrence of an existing event, or is it NEW_EVENT?\n\nNEW ARTICLE:\n"
    )
    # November: Amsterdam is UTC+1
    assert "\nPublished: 2026-11-17 10:45\n" in prompt
    assert "Date:" not in prompt and "Last updated:" not in prompt
    # The span over every article of the item, also the one without a title (the naive time is UTC)
    assert "  Articles from 2026-11-17 02:08 to 2026-11-17 10:28\n" in prompt
    assert (
        "    - 2026-11-17 09:26 NOS: 'Krimbrug deels ingestort na nieuwe Oekraïense aanvallen, "
        "autoverkeer stilgelegd' (Een deel van de Krimbrug is ingestort. Beelden tonen schade."
    ) in prompt
    assert (
        "    - 2026-11-17 10:28 RTL Nieuws: 'Krimbrug deels ingestort na Oekraïense aanval, "
        "verkeer stilgelegd'\n"
    ) in prompt
    # The item without articles gets no span and no samples
    second = prompt.split("EVENT 2 (score=0.51):\n")[1].split("\n\nDECISION RULES:")[0]
    assert second == "  Title: Krimbrug opnieuw doelwit van Oekraïense aanval\n  Type: unknown\n"
    assert "WARNING: \"World Cup\" / \"WK\" appears in MANY different sports." in prompt
    assert "→ NEW_EVENT (a new attack)" in prompt
    assert prompt.endswith("\n\n" + VERDICT_FORMAT_FOLLOWS)
    assert "Answer in exactly three lines:" in prompt and '"EVENT_4"' in prompt


def test_the_rules_with_summer_time_fetched_at_and_unknown_time() -> None:
    article = SimpleNamespace(
        title="Kabinet valt",
        content="",
        published_at=None,
        fetched_at=datetime(2026, 6, 1, 10, 0),  # Naive UTC; Amsterdam is UTC+2 in June
        extracted_locations=None,
        event_type=None,
    )
    assert "\nPublished: 2026-06-01 12:00\n" in assignment_prompt(article, [], {})
    article.fetched_at = None
    assert "\nPublished: unknown\n" in assignment_prompt(article, [], {})


def test_assignment_prompt_takes_stand_ins() -> None:
    """The measure script passes plain objects for the events of a frozen case."""

    article = SimpleNamespace(
        title="Top voorbij: dit spraken ze af",
        content="De top is voorbij.",
        published_at=datetime(2026, 11, 19, 16, 0, tzinfo=UTC),
        fetched_at=None,
        extracted_locations=["Peking"],
        event_type="politics",
    )
    event = SimpleNamespace(
        id=7, title="Top begonnen", description=None, event_type="politics", last_updated_at=None
    )
    sample = SimpleNamespace(
        title="Top van drie leiders begonnen",
        content="De leiders kwamen bijeen.",
        published_at=datetime(2026, 11, 19, 14, 5, tzinfo=UTC),
        fetched_at=None,
        source_name=None,
    )
    prompt = assignment_prompt(article, [(event, 0.6)], {7: [sample]})
    assert "    - 2026-11-19 15:05 unknown: 'Top van drie leiders begonnen' (De leiders" in prompt
    assert "  Articles from 2026-11-19 15:05 to 2026-11-19 15:05\n" in prompt


# --- the answer ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "choice"),
    [
        ("REASON: Hetzelfde protest als event 1, dus geen NEW_EVENT.\nVERDICT: EVENT_1", 1),
        ('REASON: Event 1 gaat over een ander protest.\nVERDICT: "NEW_EVENT"', 0),
        ("EVENT_2", 2),
        ("NEW_EVENT. EVENT 1 IS ABOUT ANOTHER MATCH", 0),
        ("VERDICT: EVENT_0", None),
        ("WEET IK NIET", None),
        ("REASON: THE SAME MEETING.\nVERDICT: EVENT_2\nFOLLOWS: NONE", 2),
        ("REASON: A NEW ATTACK ON EVENT 1'S BRIDGE.\nVERDICT: NEW_EVENT\nFOLLOWS: EVENT_1", 0),
        ("**VERDICT:** NEW_EVENT\n**FOLLOWS:** EVENT_3", 0),
        # A bare verdict comes before the FOLLOWS line, which names a candidate too
        ("NEW_EVENT\nFOLLOWS: EVENT_2", 0),
        ("FOLLOWS: EVENT_2", None),
    ],
)
def test_parse_verdict(answer: str, choice: int | None) -> None:
    assert _parse_verdict(answer) == choice


@pytest.mark.parametrize(
    ("answer", "follows"),
    [
        ("REASON: A NEW ATTACK.\nVERDICT: NEW_EVENT\nFOLLOWS: EVENT_1", 1),
        ('VERDICT: NEW_EVENT\nFOLLOWS: "EVENT_2"', 2),
        ("VERDICT: NEW_EVENT\nFOLLOWS: EVENT 3 (THE FIRST ATTACK)", 3),
        ("**VERDICT:** NEW_EVENT\n**FOLLOWS:** EVENT_4", 4),
        ("REASON: X. VERDICT: NEW_EVENT FOLLOWS: EVENT_2", 2),
        ("VERDICT: NEW_EVENT\nFOLLOWS: NONE", None),
        ("VERDICT: NEW_EVENT", None),
        ("VERDICT: NEW_EVENT\nFOLLOWS: EVENT_0", None),
        # The word in the reason is no label
        ("REASON: THIS ARTICLE FOLLOWS EVENT 1 WITH A NEW ATTACK.\nVERDICT: NEW_EVENT", None),
        ("REASON: IT FOLLOWS EVENT 1.\nVERDICT: NEW_EVENT\nFOLLOWS: NONE", None),
        # The last label counts
        ("FOLLOWS: EVENT_1\nVERDICT: NEW_EVENT\nFOLLOWS: EVENT_2", 2),
    ],
)
def test_parse_follows(answer: str, follows: int | None) -> None:
    assert _parse_follows(answer) == follows


@pytest.mark.parametrize(
    ("answer", "n", "expected"),
    [
        ("REASON: a new attack.\nVERDICT: NEW_EVENT\nFOLLOWS: EVENT_2", 4, (0, 2)),
        ("REASON: the same meeting.\nVERDICT: EVENT_1\nFOLLOWS: NONE", 4, (1, None)),
        ("NEW_EVENT", 2, (0, None)),
        ("EVENT_2", 2, (2, None)),
        ("VERDICT: NEW_EVENT\nFOLLOWS: NONE", 3, (0, None)),
        # FOLLOWS means nothing when the article joins
        ("VERDICT: EVENT_1\nFOLLOWS: EVENT_2", 3, (1, None)),
        # A candidate that was not shown
        ("VERDICT: EVENT_3\nFOLLOWS: NONE", 2, (None, None)),
        ("VERDICT: NEW_EVENT\nFOLLOWS: EVENT_3", 2, (0, None)),
        ("I cannot tell", 2, (None, None)),
        # Lower case works too
        ("reason: x\nverdict: new_event\nfollows: event_1", 1, (0, 1)),
    ],
)
def test_parse_assignment(answer: str, n: int, expected: tuple) -> None:
    assert parse_assignment(answer, n) == expected


# --- the service -----------------------------------------------------------------------------


class _StubLLM(BaseLLMClient):
    provider = "stub"

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls: list[dict] = []

    async def generate_text(self, prompt, *, temperature=None, max_tokens=None, correlation_id=None):
        self.calls.append({"prompt": prompt, "max_tokens": max_tokens})
        return LLMResponse(provider="stub", model="stub", content=self.answer)


def _service(answer: str) -> tuple[EventService, _StubLLM]:
    from backend.app.core.logging import get_logger

    service = object.__new__(EventService)  # No database, no index: only the LLM step
    service.llm_client = _StubLLM(answer)
    service.log = get_logger(__name__)
    return service, service.llm_client


@pytest.mark.asyncio
async def test_llm_decision_carries_follows(case) -> None:
    article, candidates, articles = case
    service, llm = _service("REASON: the next attack.\nVERDICT: NEW_EVENT\nFOLLOWS: EVENT_2")

    decision = await service._llm_select_best_event(
        article=article, candidates=candidates, event_articles_map=articles
    )

    assert decision == LLMEventDecision(new_event=True, follows_event_id=11896)
    assert llm.calls[0]["max_tokens"] == 260
    assert llm.calls[0]["prompt"] == assignment_prompt(article, candidates, articles)


@pytest.mark.asyncio
async def test_llm_decision_join_has_no_follows(case) -> None:
    article, candidates, articles = case
    service, _ = _service("REASON: the same collapse.\nVERDICT: EVENT_1\nFOLLOWS: EVENT_2")

    decision = await service._llm_select_best_event(
        article=article, candidates=candidates, event_articles_map=articles
    )

    assert decision == LLMEventDecision(event_id=12088)


@pytest.mark.asyncio
async def test_een_blik_op_de_nos_keeps_two_lines(case) -> None:
    article, candidates, articles = case
    article.source_name = "Een Blik op de NOS"
    service, llm = _service("REASON: ander onderwerp.\nVERDICT: NEW_EVENT")

    decision = await service._llm_select_best_event(
        article=article, candidates=candidates, event_articles_map=articles
    )

    prompt = llm.calls[0]["prompt"]
    assert prompt.startswith("Je beoordeelt of een bericht van Een Blik op de NOS")
    assert prompt.endswith('VERDICT: "EVENT_1" or "EVENT_2" or "EVENT_3" or "NEW_EVENT"')
    assert "  Last updated: 2026-11-17\n" in prompt and "FOLLOWS" not in prompt
    assert decision == LLMEventDecision(new_event=True)
