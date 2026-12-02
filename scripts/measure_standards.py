#!/usr/bin/env python3
"""Measure "Journalistieke maatstaven" (Story 14.44) on the local database. Writes nothing there.

    # 1. Run the critical analysis with the prompt of the template (not llm_config) on news items
    #    whose article set did not change since their stored analysis; compare with that analysis
    PYTHONPATH=. .venv/bin/python scripts/measure_standards.py run --events 12 --out runs.json

    # 2. Blind set for two judges: per article the text and the findings, never why
    PYTHONPATH=. .venv/bin/python scripts/measure_standards.py sample runs.json --out sample.md

    # 3. Score the judges' verdicts (one JSON file per judge, see `sample`)
    PYTHONPATH=. .venv/bin/python scripts/measure_standards.py score runs.json judge1.json judge2.json

    # 4. Do agency copies credit ANP on the page? (the byline is not stored)
    PYTHONPATH=. .venv/bin/python scripts/measure_standards.py anp --pages 30

`run` costs one critical analysis per news item (Claude Code, Haiku); it reuses the stored
factual summary instead of running the factual phase again. The gate (plan): precision >= 90 %
per shown verdict, and at most +15 % output tokens of the critical step.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pydantic import ConfigDict  # noqa: E402
from sqlalchemy import text  # noqa: E402

from backend.app.db.session import get_sessionmaker  # noqa: E402
from backend.app.llm import prompt_builder as prompt_builder_module  # noqa: E402
from backend.app.llm.prompt_builder import PromptBuilder  # noqa: E402
from backend.app.llm.schemas import CriticalPayload  # noqa: E402
from backend.app.services.insight_service import InsightService  # noqa: E402
from backend.app.services.standards import ArticleText, check_standards  # noqa: E402

COUNTED = (
    "fallacies",
    "frames",
    "coverage_gaps",
    "unsubstantiated_claims",
    "authority_analysis",
    "media_analysis",
    "statistical_issues",
)
ACCUSATION = (
    r"(beschuldig|verwijt|intimidatie|misstand|grensoverschrijdend|wangedrag|nalatig|klokkenluider|"
    r"integriteit|fraude|aangifte tegen|zou hebben|ten onrechte|misleid)"
)


BLOCK_FILE = ROOT / "backend/app/llm/templates/standards_block.txt"


def with_standards_block(prompt: str) -> str:
    """The critical prompt with the MAATSTAVEN block of standards_block.txt (not live yet)."""
    parts: dict[str, list[str]] = {}
    current = None
    for line in BLOCK_FILE.read_text().splitlines():
        if line.startswith("## "):
            current = line[3:].split(" ")[0]
            parts[current] = []
        elif current and not line.startswith("# "):
            parts[current].append(line)
    schema = "\n".join(parts["schema"]).strip("\n")
    instruction = "\n".join(parts["instruction"]).rstrip() + "\n\n"
    anchor = '"assessment": "string"}'
    marker = "IMPORTANT: Be thorough but precise."
    if anchor not in prompt or marker not in prompt:
        raise RuntimeError("critical prompt changed: cannot place the MAATSTAVEN block")
    head, tail = prompt.split(anchor, 1)
    prompt = head + anchor + ",\n" + schema + tail
    return prompt.replace(marker, instruction + marker, 1)


async def _template_prompt(key: str, fallback: str) -> str:
    """The measured prompt: the template file with the MAATSTAVEN block, not what llm_config holds."""
    if key == "critical":
        return with_standards_block(prompt_builder_module._FILE_CRITICAL_TEMPLATE)
    return fallback


async def candidates(days: int) -> list[dict[str, Any]]:
    """News items with a stored analysis of the last `days` days and at least two Dutch articles
    with text; per item the counts of its stored critical analysis and whether a text has words of
    an accusation."""
    counted = ", ".join(
        f"case when jsonb_typeof(i.{c}::jsonb) = 'array' then jsonb_array_length(i.{c}::jsonb) else 0 end as {c}"
        for c in COUNTED
    )
    sql = text(
        f"""
        select * from (
            select distinct on (i.event_id) i.event_id as id, e.title, i.summary,
                   i.prompt_metadata::text as meta, {counted}
            from llm_insights i join events e on e.id = i.event_id
            where e.archived_at is null and i.summary is not null
              and i.generated_at > now() - make_interval(days => :days)
            order by i.event_id, i.generated_at desc
        ) newest
        join lateral (
            select count(*) filter (where not coalesce(a.is_international, false)
                                    and length(a.content) > 500) as nl,
                   bool_or(a.content ~* :accusation) as accusation
            from event_articles ea join articles a on a.id = ea.article_id
            where ea.event_id = newest.id
        ) texts on true
        where texts.nl >= 2
        """
    )
    async with get_sessionmaker()() as session:
        rows = (
            (await session.execute(sql, {"days": days, "accusation": ACCUSATION})).mappings().all()
        )
    return [dict(row) for row in rows]


async def articles_of(ids: list[int], clipped: set[int], reduced: set[int]) -> list[ArticleText]:
    sql = text(
        "select id, url, source_name, content, is_international from articles where id = any(:ids)"
    )
    async with get_sessionmaker()() as session:
        rows = (await session.execute(sql, {"ids": ids})).mappings().all()
    return [
        ArticleText(
            article_id=row["id"],
            url=row["url"] or "",
            source_name=row["source_name"] or "",
            body=row["content"] or "",
            is_international=bool(row["is_international"]),
            clipped=row["id"] in clipped,
            reduced=row["id"] in reduced,
        )
        for row in rows
    ]


async def run(args: argparse.Namespace) -> None:
    prompt_builder_module._get_prompt_from_db = _template_prompt  # type: ignore[assignment]
    builder = PromptBuilder()
    rows = await candidates(args.days)
    rng = random.Random(args.seed)
    rng.shuffle(rows)
    picked: list[tuple[dict[str, Any], Any]] = []
    want_accusation = round(args.events * 2 / 3)
    for want in (True, False):
        quota = want_accusation if want else args.events - want_accusation
        for row in rows:
            if quota <= 0:
                break
            if bool(row["accusation"]) != want or any(r["id"] == row["id"] for r, _ in picked):
                continue
            meta = json.loads(row["meta"] or "{}")
            try:
                package = await builder.build_critical_prompt_package(row["id"], row["summary"])
            except Exception as exc:  # noqa: BLE001
                print(f"skip {row['id']}: {exc}")
                continue
            # Only an unchanged article set makes the comparison with the stored analysis fair
            if sorted(package.selected_article_ids) != sorted(
                meta.get("selected_article_ids") or []
            ):
                continue
            picked.append((row, package))
            quota -= 1
    print(f"{len(picked)} news items: {[row['id'] for row, _ in picked]}")

    service = InsightService()
    client = await service._get_client_for_phase("critical")
    semaphore = asyncio.Semaphore(2)

    async def one(row: dict[str, Any], package: Any) -> dict[str, Any]:
        async with semaphore:
            print(f"analysing {row['id']} {row['title'][:60]}")
            result = await client.generate_json(package.prompt, CriticalPayload)
        payload: CriticalPayload = result.payload
        articles = await articles_of(
            package.selected_article_ids,
            set(package.clipped_article_ids),
            set(package.reduced_article_ids),
        )
        kept, counts = check_standards(payload.maatstaven, articles)
        meta = json.loads(row["meta"] or "{}")
        old_tokens = (meta.get("usage") or {}).get("critical_completion_tokens")
        new_tokens = (result.usage or {}).get("completion_tokens")
        dumped = payload.model_dump(mode="json")
        return {
            "event_id": row["id"],
            "title": row["title"],
            "accusation_words": bool(row["accusation"]),
            "old": {"tokens": old_tokens, **{c: row[c] for c in COUNTED}},
            "new": {"tokens": new_tokens, **{c: len(dumped.get(c) or []) for c in COUNTED}},
            "maatstaven_raw": dumped.get("maatstaven") or [],
            # Visible answer vs its maatstaven part (output tokens also count the thinking)
            "answer_chars": len(result.raw_content or ""),
            "maatstaven_chars": len(json.dumps(dumped.get("maatstaven") or [], ensure_ascii=False)),
            "maatstaven": kept,
            "counts": counts,
            "articles": [
                {
                    "article_id": a.article_id,
                    "url": a.url,
                    "source": a.source_name,
                    "body": a.body,
                    "international": a.is_international,
                    "complete": a.complete,
                }
                for a in articles
            ],
            "new_payload": {c: dumped.get(c) for c in COUNTED},
        }

    results = await asyncio.gather(
        *(one(row, package) for row, package in picked), return_exceptions=True
    )
    out = [r for r in results if isinstance(r, dict)]
    for r in results:
        if isinstance(r, Exception):
            print(f"failed: {type(r).__name__}: {r}")
    Path(args.out).write_text(json.dumps({"events": out}, ensure_ascii=False, indent=1))
    report(out)


class CriticalControl(CriticalPayload):
    """The critical analysis as it is now: the schema without maatstaven (the control run)."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.get("properties", {}).pop("maatstaven", None)
    )


async def control(args: argparse.Namespace) -> None:
    """The same news items with the prompt llm_config holds now (no MAATSTAVEN block) and the
    schema without maatstaven: a baseline of the same day and the same texts."""
    measured = json.loads(Path(args.runs).read_text())["events"]
    builder = PromptBuilder()
    service = InsightService()
    client = await service._get_client_for_phase("critical")
    semaphore = asyncio.Semaphore(2)

    async def one(event: dict[str, Any]) -> dict[str, Any]:
        async with get_sessionmaker()() as session:
            summary = (
                await session.execute(
                    text(
                        "select summary from llm_insights where event_id = :id "
                        "order by generated_at desc limit 1"
                    ),
                    {"id": event["event_id"]},
                )
            ).scalar_one()
        package = await builder.build_critical_prompt_package(event["event_id"], summary)
        if "MAATSTAVEN" in package.prompt:
            raise RuntimeError("llm_config already holds the MAATSTAVEN block")
        async with semaphore:
            print(f"control {event['event_id']} {event['title'][:60]}")
            result = await client.generate_json(package.prompt, CriticalControl)
        dumped = result.payload.model_dump(mode="json")
        return {
            "event_id": event["event_id"],
            "tokens": (result.usage or {}).get("completion_tokens"),
            "answer_chars": len(result.raw_content or ""),
            **{c: len(dumped.get(c) or []) for c in COUNTED},
        }

    results = await asyncio.gather(*(one(e) for e in measured), return_exceptions=True)
    out = [r for r in results if isinstance(r, dict)]
    for r in results:
        if isinstance(r, Exception):
            print(f"failed: {type(r).__name__}: {r}")
    Path(args.out).write_text(json.dumps({"events": out}, ensure_ascii=False, indent=1))
    compare(measured, out)


def compare(measured: list[dict[str, Any]], controls: list[dict[str, Any]]) -> None:
    by_id = {c["event_id"]: c for c in controls}
    pairs = [(e, by_id[e["event_id"]]) for e in measured if e["event_id"] in by_id]
    with_block = sum(e["new"]["tokens"] or 0 for e, _ in pairs)
    without = sum(c["tokens"] or 0 for _, c in pairs)
    if without:
        print(
            f"output tokens, same day and texts: without block {without}, with block {with_block} "
            f"({with_block / without - 1:+.1%}, {len(pairs)} items)"
        )
    chars_with = sum(e["answer_chars"] for e, _ in pairs)
    chars_without = sum(c["answer_chars"] for _, c in pairs)
    if chars_without:
        print(
            f"answer characters: without {chars_without}, with {chars_with} "
            f"({chars_with / chars_without - 1:+.1%})"
        )
    for field in COUNTED:
        print(
            f"{field:24} without {sum(c[field] for _, c in pairs):4}  "
            f"with {sum(e['new'][field] for e, _ in pairs):4}"
        )
    for e, c in pairs:
        print(f"  {e['event_id']}: tokens {c['tokens']} -> {e['new']['tokens']}")


def report(events: list[dict[str, Any]]) -> None:
    old_tokens = [e["old"]["tokens"] for e in events if e["old"]["tokens"] and e["new"]["tokens"]]
    new_tokens = [e["new"]["tokens"] for e in events if e["old"]["tokens"] and e["new"]["tokens"]]
    if old_tokens:
        growth = sum(new_tokens) / sum(old_tokens) - 1
        print(
            f"output tokens: old {sum(old_tokens)}, new {sum(new_tokens)} ({growth:+.1%}, {len(old_tokens)} items)"
        )
    answer = sum(e.get("answer_chars", 0) for e in events)
    part = sum(e.get("maatstaven_chars", 0) for e in events)
    if answer:
        print(f"maatstaven in the answer: {part} of {answer} characters ({part / answer:.1%})")
    for field in COUNTED:
        old = sum(e["old"][field] for e in events)
        new = sum(e["new"][field] for e in events)
        print(f"{field:24} old {old:4}  new {new:4}")
    given = {
        k: sum(e["counts"].get(k, 0) for e in events)
        for k in ("hearings_given", "hearings_kept", "opinions_given", "opinions_kept")
    }
    print("findings:", given)
    verdicts: dict[str, int] = {}
    for e in events:
        for entry in e["maatstaven"]:
            for h in entry["wederhoor"]:
                verdicts[h["reactie"]] = verdicts.get(h["reactie"], 0) + 1
            if entry.get("rectificatie"):
                verdicts["rectificatie"] = verdicts.get("rectificatie", 0) + 1
    print("kept verdicts:", verdicts)


def sample(args: argparse.Namespace) -> None:
    """Blind set: per Dutch article its text and the kept findings (numbered), never the model's
    reasons. The judges also list what the analysis missed."""
    events = json.loads(Path(args.runs).read_text())["events"]
    lines = [
        "# Blinde beoordeling: journalistieke maatstaven",
        "",
        "Lees per artikel de tekst en beoordeel elke bevinding. Antwoord als JSON (zie onderaan).",
        "",
        "- **Wederhoor**: klopt het dat het artikel de genoemde partij iets verwijt (een misstap, wangedrag,",
        "  nalatigheid, een strafbaar feit; kritiek op beleid of een standpunt telt niet, een verdenking of eis",
        "  die politie/OM/rechter bekendmaakt ook niet), en klopt de reactie (ja = reageert zelf of via",
        "  woordvoerder/advocaat/verklaring; weigert; niet_bereikbaar; nee = geen reactie en niet gezegd dat",
        "  erom gevraagd is)? Een bevinding is juist als beide kloppen.",
        "- **Mening in eigen stem**: geeft het medium in die zin ZELF een oordeel (niet geciteerd, niet",
        "  toegeschreven, geen feitelijke beschrijving, geen grap)? Opinie (column, commentaar) telt niet.",
        "- **Gemist**: noem beschuldigingen met hun reactie, en oordelen in eigen stem, die er wel zijn maar",
        "  niet bij de bevindingen staan.",
        "",
    ]
    for event in events:
        kept = {entry["article_id"]: entry for entry in event["maatstaven"]}
        for article in event["articles"]:
            if article["international"]:
                continue
            entry = kept.get(article["article_id"], {})
            lines += [
                f"## Artikel {article['article_id']} ({article['source']})",
                "",
                article["url"],
                "",
            ]
            lines += ["```", article["body"].strip(), "```", ""]
            findings = []
            for i, h in enumerate(entry.get("wederhoor", []), start=1):
                findings.append(
                    f"- W{i}: verwijt aan **{h['wie']}** (door {h['door'] or '?'}): \"{h['zin']}\" — reactie: "
                    f"**{h['reactie']}**"
                    + (f" — \"{h['reactie_zin']}\"" if h.get("reactie_zin") else "")
                )
            for i, o in enumerate(entry.get("mening_eigen_stem", []), start=1):
                findings.append(f"- M{i}: \"{o['zin']}\" — oordeel: {o['oordeel']}")
            lines += ["Bevindingen:", *(findings or ["- geen"]), ""]
    lines += [
        "## Antwoord",
        "",
        "Eén JSON-object, sleutels = artikelnummers:",
        "",
        "```json",
        '{"<artikel_id>": {"W1": "juist|onjuist", "M1": "juist|onjuist", '
        '"gemist_wederhoor": [{"wie": "...", "reactie": "ja|weigert|niet_bereikbaar|nee"}], '
        '"gemist_mening": ["zin"]}}',
        "```",
    ]
    Path(args.out).write_text("\n".join(lines))
    print(f"wrote {args.out}")


def score(args: argparse.Namespace) -> None:
    events = json.loads(Path(args.runs).read_text())["events"]
    findings: dict[tuple[str, str], str] = {}  # (article_id, W1) -> kind:verdict
    for event in events:
        for entry in event["maatstaven"]:
            for i, h in enumerate(entry["wederhoor"], start=1):
                findings[(str(entry["article_id"]), f"W{i}")] = f"wederhoor:{h['reactie']}"
            for i, _ in enumerate(entry["mening_eigen_stem"], start=1):
                findings[(str(entry["article_id"]), f"M{i}")] = "mening"
    judges = [json.loads(Path(p).read_text()) for p in args.judges]
    for n, judge in enumerate(judges, start=1):
        right: dict[str, list[int]] = {}
        missed = {"wederhoor": 0, "mening": 0}
        for (article_id, key), kind in findings.items():
            verdict = str((judge.get(article_id) or {}).get(key, "")).lower()
            right.setdefault(kind, [0, 0])
            right[kind][1] += 1
            right[kind][0] += verdict.startswith("juist")
        for answer in judge.values():
            missed["wederhoor"] += len(answer.get("gemist_wederhoor") or [])
            missed["mening"] += len(answer.get("gemist_mening") or [])
        print(f"judge {n}:")
        for kind, (ok, total) in sorted(right.items()):
            print(f"  {kind:26} {ok}/{total} juist ({ok / total:.0%})")
        print(f"  gemist: {missed}")
    if len(judges) == 2:
        both = sum(
            1
            for (article_id, key) in findings
            if str((judges[0].get(article_id) or {}).get(key, "")).lower()[:5]
            == str((judges[1].get(article_id) or {}).get(key, "")).lower()[:5]
        )
        print(f"judges agree on {both}/{len(findings)} findings")
        strict: dict[str, list[int]] = {}
        for (article_id, key), kind in findings.items():
            a = str((judges[0].get(article_id) or {}).get(key, "")).lower().startswith("juist")
            b = str((judges[1].get(article_id) or {}).get(key, "")).lower().startswith("juist")
            strict.setdefault(kind, [0, 0])
            strict[kind][1] += 1
            strict[kind][0] += a and b
        print("right by both judges:")
        for kind, (ok, total) in sorted(strict.items()):
            print(f"  {kind:26} {ok}/{total} ({ok / total:.0%})")


PHOTO_CONTEXT = re.compile(r"jpg|jpeg|png|webp|fig|caption|foto|image|photo|credit", re.IGNORECASE)


def text_credit(html: str, author: list[str]) -> str | None:
    """Where the page credits ANP for the text: the JSON-LD author, the source field of the
    article, or ANP in the text or byline; a photo credit ("© ANP", ANP-123.jpg) does not count."""
    if any("ANP" in value for value in author):
        return "author"
    if re.search(r'"(displaySource|source)"\s*:\s*(\[0,)?(&quot;|")?ANP', html):
        return "source-field"
    for match in re.finditer(r"\bANP\b", html):
        around = html[max(0, match.start() - 120) : match.end() + 60]
        if PHOTO_CONTEXT.search(around):
            continue
        return "text: " + re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", around)).strip()[-90:]
    return None


async def anp(args: argparse.Namespace) -> None:
    """Agency copies (Zelfde tekst, persbureau) of De Telegraaf, RTL Nieuws and AD: does the page
    credit ANP (byline, JSON-LD author, text)? Uses the app's own Playwright fetcher (consent)."""
    from backend.app.ingestion.playwright_fetch import fetch_with_playwright

    sql = text(
        """
        select a.id, a.source_name, a.url
        from event_articles ea join articles a on a.id = ea.article_id
        where ea.scoring_breakdown::jsonb -> 'copy' ->> 'source' = 'persbureau'
          and (ea.scoring_breakdown::jsonb -> 'copy' ->> 'share')::float >= 0.3
          and a.source_name = any(:outlets) and a.content !~ '\\mANP\\M'
        order by a.id desc
        """
    )
    async with get_sessionmaker()() as session:
        rows = (
            (await session.execute(sql, {"outlets": ["De Telegraaf", "RTL Nieuws", "AD"]}))
            .mappings()
            .all()
        )
    per_outlet: dict[str, list[Any]] = {}
    for row in rows:
        per_outlet.setdefault(row["source_name"], []).append(row)
    take = max(1, args.pages // 3)
    tally: dict[str, list[int]] = {}
    for outlet, items in per_outlet.items():
        for row in items[:take]:
            html = await fetch_with_playwright(row["url"])
            html = html or ""
            author = re.findall(r'"author"\s*:\s*(\{[^}]*\}|\[[^\]]*\]|"[^"]*")', html)
            credit = text_credit(html, author)
            tally.setdefault(outlet, [0, 0])
            tally[outlet][0] += bool(credit)
            tally[outlet][1] += 1
            print(f"{outlet:12} {len(html):7} text_credit={credit or '-'} {row['url'][:80]}")
    for outlet, (ok, total) in tally.items():
        print(f"{outlet}: {ok}/{total} pages credit ANP for the text")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run")
    p_run.add_argument("--events", type=int, default=12)
    p_run.add_argument("--days", type=int, default=21)
    p_run.add_argument("--seed", type=int, default=1444)
    p_run.add_argument("--out", required=True)
    p_control = sub.add_parser("control")
    p_control.add_argument("runs")
    p_control.add_argument("--out", required=True)
    p_sample = sub.add_parser("sample")
    p_sample.add_argument("runs")
    p_sample.add_argument("--out", required=True)
    p_score = sub.add_parser("score")
    p_score.add_argument("runs")
    p_score.add_argument("judges", nargs="+")
    p_report = sub.add_parser("report")
    p_report.add_argument("runs")
    p_anp = sub.add_parser("anp")
    p_anp.add_argument("--pages", type=int, default=30)
    args = parser.parse_args()
    if args.cmd == "run":
        asyncio.run(run(args))
    elif args.cmd == "control":
        asyncio.run(control(args))
    elif args.cmd == "sample":
        sample(args)
    elif args.cmd == "score":
        score(args)
    elif args.cmd == "report":
        report(json.loads(Path(args.runs).read_text())["events"])
    elif args.cmd == "anp":
        asyncio.run(anp(args))


if __name__ == "__main__":
    main()
