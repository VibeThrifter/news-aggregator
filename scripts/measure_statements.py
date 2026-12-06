"""Story 14.48, phase 2: measure a list of statements (fact or opinion, who, sources) in the factual analysis.

Every news item is analysed twice on the provider of the factual step: once with the prompt as it is
(control) and once with the list before the summary. Nothing is stored in the database; every answer
goes to data/statements-measure/<event>-<variant>.json (not in git).

    PYTHONPATH=. .venv/bin/python scripts/measure_statements.py 11353 11770 11682

First run, 2026-12-02 (three items): the kinds were right, but the summary shrank to 48-77 % of the
control and the sources per fact were incomplete (the analysis reads at most 16 articles). See
docs/stories/active/story-14-48-feit-en-mening.md. Check /admin/pause before running: 2 LLM calls an item.
"""

# ruff: noqa: E501  (the rules below are prompt text, kept as the model reads them)
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from backend.app.llm.schemas import FactualPayload
from backend.app.services.insight_service import InsightService

HERE = Path(__file__).resolve().parent.parent / "data" / "statements-measure"
HERE.mkdir(parents=True, exist_ok=True)


class Statement(BaseModel):
    tekst: str = Field(..., description="Eén zin: wat er gemeld of gezegd wordt")
    soort: Literal["feit", "mening"]
    wie: str = Field(
        default="", description="Wie het meldt, zegt of vindt, met wat die is en waar die bij hoort"
    )
    bronnen: list[str] = Field(
        default_factory=list, description="URL van elk artikel dat het brengt"
    )
    voorbehoud: bool = Field(
        default=False, description="De bron brengt het zelf onzeker (zou, naar verluidt)"
    )
    moment: str = Field(default="", description="Wanneer het gebeurde, als een bron dat geeft")


class StatementsFirst(BaseModel):
    uitspraken: list[Statement] = Field(
        default_factory=list, description="Eerst invullen, vóór summary"
    )


class PilotPayload(FactualPayload, StatementsFirst):
    """The statements stand before the summary in the schema: the model lists first, then writes."""


RULES = """0. **EERST DE UITSPRAKEN** - Vul vóór je de summary schrijft de lijst `uitspraken` (hoogstens 30): alles wat de
   bronnen over deze gebeurtenis melden of ervan vinden, één uitspraak per regel.
   - soort "feit": een bron brengt het als iets dat gebeurde of zo is. Ook wat een betrokkene met woorden deed (een
     eis, een ontkenning, een aankondiging, een besluit) is een feit. soort "mening": een oordeel, een verwijt, een
     verwachting, een advies.
   - Brengen meer bronnen hetzelfde feit, dan is dat ÉÉN uitspraak met de URL van elk van die artikelen in
     `bronnen`. Voeg alleen samen wat echt hetzelfde is: een ander getal, een ander moment of een andere lezing is
     een eigen uitspraak.
   - Een detail dat maar één bron geeft, staat er ook in, met die ene URL.
   - `wie`: bij een feit wie het meldt of vertelt (de publicatie, of de persoon die het zegt); bij een mening wie
     het vindt, met wat die persoon is en waar die bij hoort, zoals een bron het geeft.
   - `voorbehoud`: true als de bron het zelf onzeker brengt ("zou", "naar verluidt").
   - De summary vertelt daarna niets wat niet in deze lijst staat: deel 1 uit de feiten, deel 2 uit de meningen.

"""
SCHEMA_LINE = (
    '  "uitspraken": [{"tekst": "één zin: wat er gemeld of gezegd wordt", "soort": "feit | mening", '
    '"wie": "wie het meldt, zegt of vindt", "bronnen": ["url van elk artikel dat het brengt"], '
    '"voorbehoud": false, "moment": "wanneer het gebeurde, anders leeg"}],\n'
)


def with_statements(prompt: str) -> str:
    marker = "JSON OUTPUT SCHEMA:\n{\n"
    if prompt.count(marker) != 1:
        raise ValueError("the prompt has no single JSON OUTPUT SCHEMA line")
    return prompt.replace(marker, RULES + marker + SCHEMA_LINE)


async def one(service: InsightService, event_id: int, variant: str) -> None:
    target = HERE / f"{event_id}-{variant}.json"
    if target.exists():
        print(f"RESULT {event_id} {variant} already there", flush=True)
        return
    package = await service.prompt_builder.build_factual_prompt_package(event_id, max_articles=None)
    client = await service._get_client_for_phase("factual")
    prompt = package.prompt if variant == "control" else with_statements(package.prompt)
    schema = FactualPayload if variant == "control" else PilotPayload
    started = time.monotonic()
    try:
        result = await service._call_with_fallback(client, prompt, schema, phase="factual")
    except Exception as exc:  # the next one goes on
        print(
            f"RESULT {event_id} {variant} FAILED {type(exc).__name__}: {str(exc)[:200]}", flush=True
        )
        return
    seconds = round(time.monotonic() - started)
    payload = result.payload.model_dump(mode="json")
    target.write_text(
        json.dumps(
            {
                "event_id": event_id,
                "variant": variant,
                "provider": result.provider,
                "model": result.model,
                "seconds": seconds,
                "prompt_chars": len(prompt),
                "raw_chars": len(result.raw_content),
                "payload": payload,
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    print(
        f"RESULT {event_id} {variant} ok {seconds}s statements={len(payload.get('uitspraken', []))} "
        f"summary_words={len(payload['summary'].split())}",
        flush=True,
    )


async def main() -> None:
    ids = [int(a) for a in sys.argv[1:]]
    service = InsightService()
    await asyncio.gather(*(one(service, i, v) for i in ids for v in ("control", "new")))
    print("RESULT done", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
