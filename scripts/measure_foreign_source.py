#!/usr/bin/env python3
"""Measure Story 14.57 (buitenlandse krant als bron) on given news items. Writes nothing to the
database: the foreign texts are put into the articles in memory only.

    # 1. read the pages of the items' foreign articles (no AI), the way the enrichment now does
    PYTHONPATH=. .venv/bin/python scripts/measure_foreign_source.py fetch 13488 13203 ...
    # 2. both arms on the same day: off = the live prompt (headlines), on = the texts as sources
    PYTHONPATH=. .venv/bin/python scripts/measure_foreign_source.py run off 13488 13203 ...
    PYTHONPATH=. .venv/bin/python scripts/measure_foreign_source.py run on 13488 13203 ...
    # 3. sheets for the blind judges: what the "on" analysis gives each foreign outlet + its text
    PYTHONPATH=. .venv/bin/python scripts/measure_foreign_source.py sheets
    # 4. after the judges wrote judge-<name>.json: the gate
    PYTHONPATH=. .venv/bin/python scripts/measure_foreign_source.py report

Two Haiku calls per item and arm (factual, critical; Claude Code, the providers of llm_config).
The gate (story): of what the analysis gives a foreign outlet at least 90 % stands in its text
(per script apart), the Dutch part does not shrink beyond the spread of the control, no call over
540 s. Data in data/foreign-source-measure/ (not in git: it holds article texts).
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select, text  # noqa: E402

from backend.app.db.models import Article, EventArticle  # noqa: E402
from backend.app.db.session import get_sessionmaker  # noqa: E402
from backend.app.llm.prompt_builder import FOREIGN_SOURCE_NOTE, PromptBuilder  # noqa: E402
from backend.app.llm.schemas import CriticalPayloadNoStandards, FactualPayload  # noqa: E402
from backend.app.services.foreign_text import page_language, page_text, word_count  # noqa: E402
from backend.app.services.insight_service import InsightService  # noqa: E402
from backend.app.services.international_enrichment import fetch_page_html  # noqa: E402

DATA = ROOT / "data" / "foreign-source-measure"
TEXTS = DATA / "texts.json"
CALL_LIMIT_SECONDS = 540
# Findings counted for "the Dutch part does not shrink" (critical) and the factual parts
CRITICAL_PARTS = (
    "frames",
    "unsubstantiated_claims",
    "authority_analysis",
    "coverage_gaps",
    "fallacies",
    "media_analysis",
)
FACTUAL_PARTS = ("timeline", "clusters", "contradictions")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-ÝА-ЯЁІЇЄ\"'(])")


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _save(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def script_of(value: str) -> str:
    """latin, cyrillic or other: the script most letters of the text are in."""

    letters = Counter()
    for char in value:
        if not char.isalpha():
            continue
        if "Ѐ" <= char <= "ӿ":
            letters["cyrillic"] += 1
        elif char.isascii() or "À" <= char <= "ɏ":
            letters["latin"] += 1
        else:
            letters["other"] += 1
    return letters.most_common(1)[0][0] if letters else "latin"


async def foreign_articles(event_id: int) -> list[Article]:
    async with get_sessionmaker()() as session:
        rows = await session.execute(
            select(Article)
            .join(EventArticle, EventArticle.article_id == Article.id)
            .where(EventArticle.event_id == event_id, Article.is_international.is_(True))
        )
        return list(rows.scalars().all())


async def cmd_fetch(ids: list[int]) -> None:
    texts: dict[str, Any] = _load(TEXTS) if TEXTS.exists() else {}
    for event_id in ids:
        for article in await foreign_articles(event_id):
            if str(article.id) in texts:
                continue
            try:
                html = await asyncio.wait_for(fetch_page_html(article.url), 25)
            except Exception:  # noqa: BLE001 - a page that does not answer has no text
                html = None
            body = await page_text(html)
            texts[str(article.id)] = {
                "event_id": event_id,
                "outlet": article.source_name,
                "url": article.url,
                "title": article.title,
                "text": body,
                "words": word_count(body),
                "language": page_language(html),
                "script": script_of(body or article.title or ""),
            }
            print(f"{event_id} {article.id} {texts[str(article.id)]['words']:5} words  "
                  f"{texts[str(article.id)]['script']:8} {article.source_name}", flush=True)
        _save(TEXTS, texts)


class MeasureBuilder(PromptBuilder):
    """The live builder; the foreign articles get the text read by ``fetch``, in memory only."""

    def __init__(self, texts: dict[str, Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.texts = texts

    async def _fetch_articles(self, session, event_id):  # type: ignore[override]
        articles = await super()._fetch_articles(session, event_id)
        for article in articles:
            found = self.texts.get(str(article.id))
            if not article.is_international or not found or not found.get("text"):
                continue
            # Out of the session first: a changed article is never flushed or written
            session.expunge(article)
            article.content = found["text"]
            if found.get("language"):
                article.source_metadata = {
                    **(article.source_metadata or {}),
                    "language": found["language"],
                }
        return articles


async def cmd_run(arm: str, ids: list[int]) -> None:
    texts = _load(TEXTS)
    if arm in ("split", "split2", "off2"):
        return await cmd_split(texts, ids, arm)
    # Arm "on" as measured on 2026-12-10: the critical analysis read the foreign text too
    builder = MeasureBuilder(texts, foreign_as_source=arm == "on", foreign_in_critical=arm == "on")
    service = InsightService()
    factual_client = await service._get_client_for_phase("factual")
    critical_client = await service._get_client_for_phase("critical")
    semaphore = asyncio.Semaphore(2)

    async def one(event_id: int) -> None:
        out = DATA / arm / f"{event_id}.json"
        if out.exists():
            print(f"skip {event_id} ({arm}: done)")
            return
        factual_package = await builder.build_factual_prompt_package(event_id)
        has_note = FOREIGN_SOURCE_NOTE in factual_package.prompt
        if has_note != (arm == "on"):
            raise RuntimeError(f"{event_id}: arm {arm} but foreign note in prompt = {has_note}")
        async with semaphore:
            started = time.time()
            factual = await factual_client.generate_json(factual_package.prompt, FactualPayload)
            factual_seconds = time.time() - started
        critical_package = await builder.build_critical_prompt_package(
            event_id, factual.payload.summary
        )
        async with semaphore:
            started = time.time()
            critical = await critical_client.generate_json(
                critical_package.prompt, CriticalPayloadNoStandards
            )
            critical_seconds = time.time() - started
        _save(
            out,
            {
                "event_id": event_id,
                "arm": arm,
                "selected": factual_package.selected_article_ids,
                "factual_chars": factual_package.prompt_length,
                "critical_chars": critical_package.prompt_length,
                "seconds": {"factual": round(factual_seconds), "critical": round(critical_seconds)},
                "factual": factual.payload.model_dump(mode="json"),
                "critical": critical.payload.model_dump(mode="json"),
            },
        )
        print(f"done {event_id} {arm}: {factual_seconds:.0f}s + {critical_seconds:.0f}s",
              flush=True)

    results = await asyncio.gather(*(one(i) for i in ids), return_exceptions=True)
    for event_id, result in zip(ids, results, strict=True):
        if isinstance(result, Exception):
            print(f"failed {event_id}: {type(result).__name__}: {result}")


async def cmd_split(texts: dict[str, Any], ids: list[int], arm: str = "split") -> None:
    """Arm "split" (live since the gate): the factual analysis of arm "on" (it read the foreign
    texts), the critical analysis with foreign articles as headlines. Arm "off2": the critical
    analysis of arm "off" once more (the spread of two runs). Only the critical call runs."""

    # "split" ran before FOREIGN_CRITICAL_NOTE, "split2" with it (the builder adds it by itself)
    base = "off" if arm == "off2" else "on"
    builder = MeasureBuilder(texts, foreign_as_source=arm != "off2", foreign_in_critical=False)
    critical_client = await InsightService()._get_client_for_phase("critical")
    semaphore = asyncio.Semaphore(2)

    async def one(event_id: int) -> None:
        out = DATA / arm / f"{event_id}.json"
        if out.exists():
            print(f"skip {event_id} ({arm}: done)")
            return
        on = _load(DATA / base / f"{event_id}.json")
        package = await builder.build_critical_prompt_package(event_id, on["factual"]["summary"])
        if FOREIGN_SOURCE_NOTE in package.prompt:
            raise RuntimeError(f"{event_id}: foreign note in the critical prompt")
        async with semaphore:
            started = time.time()
            critical = await critical_client.generate_json(
                package.prompt, CriticalPayloadNoStandards
            )
            seconds = time.time() - started
        _save(out, {
            **on,
            "arm": arm,
            "critical_chars": package.prompt_length,
            "seconds": {"factual": on["seconds"]["factual"], "critical": round(seconds)},
            "critical": critical.payload.model_dump(mode="json"),
        })
        print(f"done {event_id} {arm}: {seconds:.0f}s", flush=True)

    results = await asyncio.gather(*(one(i) for i in ids), return_exceptions=True)
    for event_id, result in zip(ids, results, strict=True):
        if isinstance(result, Exception):
            print(f"failed {event_id}: {type(result).__name__}: {result}")


def _outlet_words(name: str) -> list[str]:
    """Words a summary sentence uses for an outlet: its name and its distinctive parts."""

    name = re.sub(r"\.(com|ua|ru|net|org|co\.uk|de|fr)$", "", name or "", flags=re.I).strip()
    words = [name] if name else []
    words += [w for w in re.split(r"[\s:.\-–]+", name) if len(w) >= 4 and w.lower() not in {
        "news", "the", "times", "daily", "post"}]
    return words


def names_outlet(sentence: str, outlet: str) -> bool:
    """The sentence names the outlet as a whole word ("NV" stood inside "aanval")."""

    return any(
        re.search(rf"(?<!\w){re.escape(word)}(?!\w)", sentence, flags=re.I)
        for word in _outlet_words(outlet)
    )


def findings_for(run: dict[str, Any], url: str, outlet: str) -> list[dict[str, str]]:
    """What the analysis gives one foreign article: summary sentences that name the outlet,
    timeline moments and contradictions with its url, its stance in an angle, and the critical
    findings tied to its url (speakers, claims, frames, fallacies)."""

    found: list[dict[str, str]] = []
    factual, critical = run["factual"], run["critical"]
    for sentence in _SENTENCE.split(factual.get("summary") or ""):
        if names_outlet(sentence, outlet):
            found.append({"kind": "samenvatting", "text": sentence.strip()})
    for item in factual.get("timeline") or []:
        if url in (item.get("sources") or []):
            found.append({"kind": "tijdlijn", "text": f"{item.get('time')}: {item.get('headline')}"})
    for cluster in factual.get("clusters") or []:
        for source in cluster.get("sources") or []:
            if source.get("url") == url:
                found.append({
                    "kind": "invalshoek",
                    "text": f"{cluster.get('label')}: {source.get('stance') or ''}".strip(),
                })
    for item in factual.get("contradictions") or []:
        for side in ("claim_a", "claim_b"):
            claim = item.get(side) or {}
            if url in (claim.get("sources") or []):
                found.append({"kind": "tegenstrijdigheid", "text": claim.get("summary") or ""})
    for item in critical.get("authority_analysis") or []:
        if item.get("article_url") == url:
            found.append({
                "kind": "spreker",
                "text": f"{item.get('authority') or item.get('name')}"
                f" ({item.get('authority_type') or item.get('role') or ''}), spreekt in dit "
                f"artikel: {item.get('speaks', '')}; "
                f"{item.get('claimed_expertise') or item.get('claim') or ''}",
            })
    for item in critical.get("unsubstantiated_claims") or []:
        if item.get("article_url") == url:
            found.append({
                "kind": "bewering",
                "text": f"{item.get('source_in_article') or ''}: {item.get('claim') or ''}",
            })
    for item in critical.get("frames") or []:
        if url in (item.get("sources") or []) or item.get("article_url") == url:
            found.append({"kind": "frame", "text": item.get("description") or str(item)[:300]})
    for item in critical.get("fallacies") or []:
        if url in (item.get("sources") or []):
            found.append({"kind": "drogreden", "text": item.get("description") or ""})
    return [f for f in found if f["text"]]


def cmd_sheets() -> None:
    texts = _load(TEXTS)
    by_url = {value["url"]: value for value in texts.values()}
    items: list[dict[str, Any]] = []
    for path in sorted((DATA / "on").glob("*.json")):
        run = _load(path)
        selected = set(run["selected"])
        for article_id, value in texts.items():
            if int(article_id) not in selected or value["event_id"] != run["event_id"]:
                continue
            if not value.get("text") or value["words"] < 150:
                continue
            for number, finding in enumerate(
                findings_for(run, value["url"], value["outlet"]), start=1
            ):
                items.append({
                    "id": f"{run['event_id']}-{article_id}-{number}",
                    "url": value["url"],
                    "outlet": value["outlet"],
                    "script": value["script"],
                    **finding,
                })
    _save(DATA / "findings.json", items)
    # One sheet for the judges: per article its text once, then the findings to check
    lines = [
        "# Klopt wat de analyse over dit buitenlandse artikel zegt?",
        "",
        "Per artikel staat eerst zijn tekst, dan wat een analyse eraan toeschrijft. Oordeel per "
        "regel: `ja` (staat in de tekst of volgt er direct uit; een vertaald citaat mag in andere "
        "woorden), `nee` (staat er niet in, of de tekst zegt iets anders), `onduidelijk`. Een "
        "invalshoek is goed als de stance het accent van dit artikel weergeeft. Een "
        "samenvattingszin is goed als wat hij aan dit medium toeschrijft in de tekst staat.",
        "",
    ]
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        grouped[item["url"]].append(item)
    for url, group in grouped.items():
        value = by_url[url]
        lines += [f"## {value['outlet']}: {value['title']}", "", "```", value["text"][:12000],
                  "```", ""]
        lines += [f"- `{item['id']}` ({item['kind']}) {item['text']}" for item in group]
        lines.append("")
    (DATA / "sheet.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"{len(items)} findings of {len(grouped)} foreign articles -> {DATA / 'sheet.md'}")


def _dutch_counts(run: dict[str, Any], foreign_urls: set[str]) -> Counter[str]:
    """Per part the items that rest on a Dutch source; ``<part>_foreign`` the ones that rest
    only on foreign articles."""

    counts: Counter[str] = Counter()

    def tally(part: str, urls: list[str]) -> None:
        if urls and all(url in foreign_urls for url in urls):
            counts[f"{part}_foreign"] += 1
        else:
            counts[part] += 1

    factual = run["factual"]
    for item in factual.get("timeline") or []:
        tally("timeline", list(item.get("sources") or []))
    for cluster in factual.get("clusters") or []:
        for source in cluster.get("sources") or []:
            tally("clusters", [source.get("url") or ""])
    for item in factual.get("contradictions") or []:
        urls = [u for side in ("claim_a", "claim_b") for u in (item.get(side) or {}).get("sources") or []]
        tally("contradictions", urls)
    for part in CRITICAL_PARTS:
        for item in run["critical"].get(part) or []:
            if not isinstance(item, dict):
                counts[part] += 1
                continue
            urls = [item["article_url"]] if item.get("article_url") else list(item.get("sources") or [])
            tally(part, [u for u in urls if isinstance(u, str)])
    counts["summary_words"] = len((run["factual"].get("summary") or "").split())
    return counts


def cmd_report() -> None:
    texts = _load(TEXTS)
    foreign_urls = {value["url"] for value in texts.values()}
    # Foreign articles that joined after the fetch (psql: the items' is_international urls)
    if (DATA / "foreign_urls.json").exists():
        foreign_urls |= set(_load(DATA / "foreign_urls.json"))
    script_of_url = {value["url"]: value["script"] for value in texts.values()}
    # Gate 1 and 2: the judges, per script
    findings = {item["id"]: item for item in _load(DATA / "findings.json")}
    # A summary sentence that does not name the outlet as a whole word came from the old matcher
    findings = {
        key: item for key, item in findings.items()
        if item["kind"] != "samenvatting" or names_outlet(item["text"], item["outlet"])
    }
    # judge-<name>.json or judge-<name>-<part>.json: the parts of one judge are merged
    by_judge: dict[str, dict[str, str]] = defaultdict(dict)
    for path in sorted(DATA.glob("judge-*.json")):
        name = path.stem.removeprefix("judge-").split("-")[0]
        by_judge[name].update({v["id"]: v["verdict"] for v in _load(path)})
    for name, verdicts in by_judge.items():
        per: dict[str, Counter[str]] = defaultdict(Counter)
        for finding_id, verdict in verdicts.items():
            if finding_id in findings:
                per[script_of_url[findings[finding_id]["url"]]][verdict] += 1
                per["alle"][verdict] += 1
                per[f"- {findings[finding_id]['kind']}"][verdict] += 1
        print(f"\njudge {name}: {len(verdicts)} of {len(findings)} findings judged")
        for script, counts in sorted(per.items()):
            total = sum(counts.values())
            right = counts["ja"]
            print(f"  {script:20} ja {right}/{total} = {right / total:.1%}  nee {counts['nee']}  "
                  f"onduidelijk {counts['onduidelijk']}")
    if len(by_judge) == 2:
        first, second = by_judge.values()
        both = [i for i in findings if i in first and i in second]
        same = sum(first[i] == second[i] for i in both)
        wrong_both = [i for i in both if first[i] == second[i] == "nee"]
        print(f"\nagreement {same}/{len(both)}; both 'nee': {len(wrong_both)} {wrong_both}")
    # Gate 3 and 4: the Dutch part and the time
    arms = [arm for arm in ("off", "off2", "on", "split", "split2") if (DATA / arm).exists()]
    print(f"\nDutch part per item ({' -> '.join(arms)}); seconds factual+critical")
    totals: dict[str, Counter[str]] = {arm: Counter() for arm in arms}
    seconds_total: Counter[str] = Counter()
    slowest = 0
    for path in sorted((DATA / "off").glob("*.json")):
        runs = {arm: _load(DATA / arm / path.name) for arm in arms
                if (DATA / arm / path.name).exists()}
        if len(runs) != len(arms):
            continue
        counts = {arm: _dutch_counts(run, foreign_urls) for arm, run in runs.items()}
        for arm, run in runs.items():
            totals[arm].update(counts[arm])
            seconds_total[arm] += sum(run["seconds"].values())
            slowest = max(slowest, *run["seconds"].values())
        parts = "  ".join(
            f"{part[:6]} " + "->".join(str(counts[arm][part]) for arm in arms)
            for part in (*FACTUAL_PARTS, *CRITICAL_PARTS, "summary_words")
        )
        print(f"  {path.stem}: {parts}  s " + "/".join(
            str(sum(runs[arm]["seconds"].values())) for arm in arms))
    print("totals: " + "\n        ".join(
        f"{part:24} " + " -> ".join(
            f"{totals[arm][part]}" + (f" (+{totals[arm][part + '_foreign']} foreign)"
                                       if totals[arm][part + '_foreign'] else "")
            for arm in arms)
        for part in (*FACTUAL_PARTS, *CRITICAL_PARTS, "summary_words")
    ))
    print("seconds: " + " -> ".join(f"{arm} {seconds_total[arm]}" for arm in arms))
    print(f"slowest call {slowest}s (limit {CALL_LIMIT_SECONDS}s)")
    _ = text  # imported for ad hoc queries in a session


def main() -> None:
    command, rest = sys.argv[1], sys.argv[2:]
    if command == "fetch":
        asyncio.run(cmd_fetch([int(x) for x in rest]))
    elif command == "run":
        asyncio.run(cmd_run(rest[0], [int(x) for x in rest[1:]]))
    elif command == "sheets":
        cmd_sheets()
    elif command == "report":
        cmd_report()
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
