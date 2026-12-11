"""Story 14.58: what happens when a news item is analysed again? Read-only, no AI.

    PYTHONPATH=. .venv/bin/python scripts/measure_reanalysis.py pairs
    PYTHONPATH=. .venv/bin/python scripts/measure_reanalysis.py when --since 2026-11-16 --until 2026-11-19
    PYTHONPATH=. .venv/bin/python scripts/measure_reanalysis.py carry
    PYTHONPATH=. .venv/bin/python scripts/measure_reanalysis.py sample --kept 50 --own 30
    PYTHONPATH=. .venv/bin/python scripts/measure_reanalysis.py score judge-a.json judge-b.json

``pairs``: a new analysis overwrites the old one, but the daily backups still hold it (and since Story
14.58 the local table llm_insight_history). For every item whose analysis changed between two
snapshots while none of its articles left, it counts which findings of the old analysis come back in
the new one, and whether the claims that do not come back still stand in the text of their article.

``when``: on the times the Dutch articles of analysed items came in, it counts the full analyses under
today's rule and under "a later article waits until the item is quiet or its articles doubled".

``carry``: what the memory (``backend/app/services/findings_memory.py``) would keep on those pairs,
and the names and numbers of the old summary that the new one lost while an article still has them.
``sample`` makes the blind packet for two judges (kept claims and the new analyses' own claims, mixed,
unmarked); ``score`` reads their answers and gives the gate (data/reanalysis-measure/, not in git).
"""

# ruff: noqa: E501, S101, S311, S608  (a measurement script: report lines, its own SQL, a fixed seed)
from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import statistics
import subprocess
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from backend.app.core.config import get_settings

PG_BIN = Path.home() / ".local/share/news-aggregator/postgres17/bin"
BACKUPS = Path("data/local-db/backups")
OUT = Path("data/reanalysis-measure")
JSON_FIELDS = (
    "prompt_metadata",
    "timeline",
    "contradictions",
    "fallacies",
    "frames",
    "coverage_gaps",
    "unsubstantiated_claims",
    "authority_analysis",
)
FIELDS = ("event_id", "generated_at", "summary", *JSON_FIELDS)
KINDS = JSON_FIELDS[1:]
# Words that say nothing about which finding it is
STOP = frozenset(
    "de het een en van in op te dat die is zijn was werd wordt worden met voor als aan door ook niet "
    "maar om bij uit over naar dan nog wel er of tot heeft hebben had zich deze dit haar hun hij zij ze "
    "je we wat wie waar hoe kan kunnen zou zal meer geen alle alleen zoals tegen onder na tussen omdat "
    "terwijl volgens artikel artikelen bron bronnen welke".split()
)
WORD = re.compile(r"[a-zà-ÿ0-9]{4,}")
NAME = re.compile(r"(?<![.!?:]\s)(?<!^)\b([A-Z][a-zà-ÿ]+(?:[ -][A-Z][a-zà-ÿ]+)*)")
NUMBER = re.compile(r"\b\d[\d.,]*\b")
_ESCAPE = re.compile(r"\\(.)")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v"}


def _tool(name: str) -> str:
    own = PG_BIN / name
    return str(own) if own.exists() else (shutil.which(name) or name)


def _database() -> str:
    url = get_settings().database_url
    return url.replace("postgresql+asyncpg", "postgresql").replace("@localhost", "@127.0.0.1")


def _rows(lines: Iterable[str], columns: list[str] | None) -> Iterator[dict[str, Any]]:
    """The rows of a COPY stream in text format; a dump names its columns in the COPY line."""

    for line in lines:
        if columns is None:
            if line.startswith("COPY public.llm_insights"):
                columns = [
                    c.strip() for c in line[line.index("(") + 1 : line.index(")")].split(",")
                ]
            continue
        if line.startswith("\\."):
            return
        values = line.rstrip("\n").split("\t")
        if len(values) != len(columns):
            continue
        row: dict[str, Any] = {}
        for name, value in zip(columns, values, strict=True):
            if name not in FIELDS:
                continue
            text = (
                None if value == "\\N" else _ESCAPE.sub(lambda m: _ESCAPES.get(m[1], m[1]), value)
            )
            if name in JSON_FIELDS and text is not None:
                try:
                    row[name] = json.loads(text)
                except ValueError:
                    row[name] = None
            else:
                row[name] = text
        yield row


def _newest(rows: Iterable[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """One analysis per item: there is a row per provider, the newest counts."""

    shot: dict[int, dict[str, Any]] = {}
    for row in rows:
        event = int(row["event_id"])
        if event not in shot or row["generated_at"] > shot[event]["generated_at"]:
            shot[event] = row
    return shot


def snapshots(folder: Path) -> list[tuple[str, dict[int, dict[str, Any]]]]:
    shots = []
    for dump in sorted(folder.glob("*.dump")):
        process = subprocess.Popen(  # noqa: S603
            [_tool("pg_restore"), "--data-only", "--table=llm_insights", "--file=-", str(dump)],
            stdout=subprocess.PIPE,
            text=True,
        )
        assert process.stdout is not None
        shots.append((dump.stem, _newest(_rows(process.stdout, None))))
        process.wait()
    copy = f"\\copy (select {', '.join(FIELDS)} from llm_insights) to stdout"
    live = subprocess.run(  # noqa: S603
        [_tool("psql"), _database(), "-c", copy], capture_output=True, text=True, check=True
    )
    shots.append(("now", _newest(_rows(live.stdout.splitlines(), list(FIELDS)))))
    return shots


def words(text: str | None) -> set[str]:
    return {word for word in WORD.findall((text or "").lower()) if word not in STOP}


def finding_text(kind: str, item: Any) -> str:
    if not isinstance(item, dict):
        return str(item)
    if kind == "unsubstantiated_claims":
        return item.get("claim") or ""
    if kind == "authority_analysis":
        return item.get("authority") or ""
    if kind == "fallacies":
        return item.get("description") or ""
    if kind == "frames":
        return f"{item.get('technique') or ''} {item.get('description') or ''}"
    if kind == "contradictions":
        sides = [(item.get(side) or {}).get("summary") or "" for side in ("claim_a", "claim_b")]
        return " ".join([item.get("topic") or "", *sides])
    if kind == "coverage_gaps":
        return f"{item.get('perspective') or ''} {item.get('description') or ''}"
    return item.get("headline") or ""


def same_finding(kind: str, one: Any, other: Any) -> bool:
    """Two findings say the same: enough of their words are shared (a name: most of its words)."""

    a, b = words(finding_text(kind, one)), words(finding_text(kind, other))
    if not a or not b:
        return False
    shared = len(a & b)
    if kind == "authority_analysis":
        return shared / min(len(a), len(b)) >= 0.6
    return shared / len(a | b) >= 0.22 or shared / min(len(a), len(b)) >= 0.5


def _read(row: dict[str, Any]) -> set[int]:
    return set((row.get("prompt_metadata") or {}).get("selected_article_ids") or [])


def _found(
    shots: list[tuple[str, dict[int, dict[str, Any]]]],
) -> list[tuple[dict[str, Any], dict[str, Any], bool]]:
    """Pairs of an old and a new analysis of one item with no article gone (and whether the new
    one read the same articles)."""

    found: list[tuple[dict[str, Any], dict[str, Any], bool]] = []
    for (_, earlier), (_, later) in zip(shots, shots[1:], strict=False):
        for event, old in earlier.items():
            new = later.get(event)
            if (
                new
                and new["generated_at"] != old["generated_at"]
                and _read(old)
                and _read(old) <= _read(new)
            ):
                found.append((old, new, _read(old) == _read(new)))
    return found


def _query(sql: str) -> list[list[str]]:
    out = subprocess.run(  # noqa: S603
        [_tool("psql"), _database(), "-At", "-F", "\x1f", "-R", "\x1e", "-c", sql],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [record.strip("\n").split("\x1f") for record in out.split("\x1e") if record.strip()]


def _history_found() -> list[tuple[dict[str, Any], dict[str, Any], bool]]:
    """The same pairs from llm_insight_history (Story 14.58): every overwritten analysis and the one
    that came next, exact instead of one a day."""

    kept = ", ".join(f"coalesce((findings->'{name}')::text, 'null')" for name in JSON_FIELDS[1:])
    live = ", ".join(f"coalesce({name}::text, 'null')" for name in JSON_FIELDS[1:])
    rows = _query(
        f"""select event_id, generated_at, coalesce(summary, ''), coalesce(prompt_metadata::text, 'null'), {kept}
            from llm_insight_history
            union all
            select event_id, generated_at, coalesce(summary, ''), coalesce(prompt_metadata::text, 'null'), {live}
            from llm_insights
            where event_id in (select event_id from llm_insight_history)
            order by 1, 2"""  # noqa: S608
    )
    by_event: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for values in rows:
        row: dict[str, Any] = {
            "event_id": values[0],
            "generated_at": values[1],
            "summary": values[2],
        }
        for name, value in zip(JSON_FIELDS, values[3:], strict=False):
            row[name] = json.loads(value)
        by_event[values[0]].append(row)
    found = []
    for analyses in by_event.values():
        for old, new in zip(analyses, analyses[1:], strict=False):
            if _read(old) and _read(old) <= _read(new):
                found.append((old, new, _read(old) == _read(new)))
    return found


def _all_found(folder: Path) -> list[tuple[dict[str, Any], dict[str, Any], bool]]:
    """Backup pairs and history pairs, each pair once."""

    seen: set[tuple[str, str, str]] = set()
    found = []
    try:
        history = _history_found()
    except subprocess.CalledProcessError:  # before migration 040
        history = []
    for old, new, same in [*_found(snapshots(folder)), *history]:
        key = (str(old["event_id"]), str(old["generated_at"])[:19], str(new["generated_at"])[:19])
        if key not in seen:
            seen.add(key)
            found.append((old, new, same))
    return found


def pairs(folder: Path) -> None:
    found = _all_found(folder)
    print(
        f"items analysed again with no article gone: {len(found)} "
        f"(same articles {sum(same for *_, same in found)}, articles joined "
        f"{sum(not same for *_, same in found)})"
    )
    print(f"{'kind':24} {'old':>5} {'again':>6} {'share':>6} {'new':>5}")
    lost: list[tuple[str, str]] = []
    for kind in KINDS:
        old_total = again = new_total = 0
        for old, new, _ in found:
            olds, news = old.get(kind) or [], new.get(kind) or []
            if not isinstance(olds, list) or not isinstance(news, list):
                continue
            new_total += len(news)
            for item in olds:
                old_total += 1
                if any(same_finding(kind, item, other) for other in news):
                    again += 1
                elif kind == "unsubstantiated_claims" and isinstance(item, dict):
                    lost.append((item.get("article_url") or "", item.get("claim") or ""))
        share = again / old_total if old_total else 0
        print(f"{kind:24} {old_total:5} {again:6} {share:6.0%} {new_total:5}")

    kept = gone = 0
    for old, new, _ in found:
        before, after = old.get("summary") or "", new.get("summary") or ""
        for fact in {
            f for f in set(NAME.findall(before)) | set(NUMBER.findall(before)) if len(f) > 2
        }:
            kept, gone = kept + (fact in after), gone + (fact not in after)
    print(
        f"names and numbers of the old summary: {kept + gone}, still in the new one {kept} "
        f"({kept / max(kept + gone, 1):.0%})"
    )

    # The claims that did not come back: do their words still stand in the article?
    urls = sorted({url for url, _ in lost if url})
    listed = ",".join("'" + url.replace("'", "''") + "'" for url in urls) or "''"
    out = subprocess.run(  # noqa: S603
        [
            _tool("psql"),
            _database(),
            "-At",
            "-F",
            "\x1f",
            "-R",
            "\x1e",
            "-c",
            f"select url, content from articles where url in ({listed})",
        ],  # noqa: S608
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    texts = dict(
        record.strip("\n").split("\x1f", 1) for record in out.split("\x1e") if "\x1f" in record
    )

    def flat(text: str) -> str:
        return re.sub(r"[^a-zà-ÿ0-9 ]", "", re.sub(r"\s+", " ", text.lower()))

    literal = mostly = absent = 0
    for url, claim in lost:
        if not texts.get(url):
            continue
        text, said = flat(texts[url]), flat(claim)
        long_words = [word for word in said.split() if len(word) >= 4]
        if said[:60] and said[:60] in text:
            literal += 1
        elif long_words and sum(word in text for word in long_words) / len(long_words) >= 0.8:
            mostly += 1
        else:
            absent += 1
    print(
        f"claims that did not come back: {len(lost)}; with the article's text {literal + mostly + absent}: "
        f"literally in it {literal}, most words in it {mostly}, not {absent}"
    )


def _articles(ids: set[int]) -> dict[int, dict[str, str]]:
    if not ids:
        return {}
    rows = _query(
        "select id, coalesce(url, ''), coalesce(source_name, ''), coalesce(title, ''), "
        f"coalesce(content, '') from articles where id in ({','.join(str(i) for i in sorted(ids))})"  # noqa: S608
    )
    return {
        int(values[0]): {
            "url": values[1],
            "source": values[2],
            "title": values[3],
            "text": values[4],
        }
        for values in rows
        if len(values) == 5
    }


def carry(folder: Path) -> None:
    """What the memory would keep on the pairs, written to data/reanalysis-measure/carry.json."""

    from backend.app.services.findings_memory import ArticleText, remember

    found = _all_found(folder)
    texts = _articles(set().union(*(_read(new) for _, new, _ in found)) if found else set())
    titles = dict(
        (int(values[0]), values[1])
        for values in _query(
            "select id, coalesce(title, '') from events where id in "
            f"({','.join(sorted({str(old['event_id']) for old, _, _ in found})) or '0'})"  # noqa: S608
        )
    )
    totals: Counter[str] = Counter()
    lost_details = rephrased = 0
    report = []
    for old, new, same in found:
        read = sorted(_read(new))
        articles = [
            ArticleText(article_id=i, url=texts[i]["url"], text=texts[i]["text"])
            for i in read
            if i in texts
        ]
        memory = remember(
            old.get("unsubstantiated_claims") or [],
            new.get("unsubstantiated_claims") or [],
            earlier_read=_read(old),
            new_read=_read(new),
            articles=articles,
        )
        totals.update(memory.counts)
        totals["pairs"] += 1
        totals["pairs_with_kept"] += bool(memory.counts["kept"])
        # Names and numbers of the old summary that the new one lacks: still in an article?
        before, after = old.get("summary") or "", new.get("summary") or ""
        body = " ".join(texts[i]["text"] for i in read if i in texts)
        for fact in {
            f for f in set(NAME.findall(before)) | set(NUMBER.findall(before)) if len(f) > 2
        }:
            if fact not in after:
                lost_details, rephrased = (
                    lost_details + (fact in body),
                    rephrased + (fact not in body),
                )
        report.append(
            {
                "event_id": int(old["event_id"]),
                "title": titles.get(int(old["event_id"]), ""),
                "old_at": str(old["generated_at"]),
                "new_at": str(new["generated_at"]),
                "same_articles": same,
                "counts": memory.counts,
                "own": [c for c in memory.claims if not c.get("carried")],
                "kept": [c for c in memory.claims if c.get("carried")],
                "articles": {str(i): texts[i] for i in read if i in texts},
            }
        )
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "carry.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    old_claims = sum(
        totals[k]
        for k in ("again", "article_gone", "no_anchor", "new_source", "left_out", "over_cap")
    )
    print(f"pairs {totals['pairs']}, with a kept claim {totals['pairs_with_kept']}")
    print(
        f"old claims {old_claims + totals['kept']}: back in the new analysis {totals['again']}, "
        f"kept {totals['kept']}, over the cap {totals['over_cap']}, article not read now "
        f"{totals['article_gone']}, no anchor sentence {totals['no_anchor']}, a newly read source "
        f"speaks about it {totals['new_source']}, left out 3 times {totals['left_out']}"
    )
    print(f"own claims of the new analyses {totals['own']}")
    print(
        f"names and numbers of the old summary that the new one lacks: {lost_details + rephrased}, "
        f"of which in an article's text {lost_details}"
    )
    print(f"written: {OUT / 'carry.json'}")


def _passages(text: str, claims: list[str], most: int = 3, limit: int = 600) -> list[str]:
    """Per claim the piece of an article that shares most words with it (for a source that is not
    the claim's own article), each piece once."""

    from backend.app.services.findings_memory import words

    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", text) if p.strip()]
    starts: list[int] = []
    for claim in claims:
        said = words(claim)
        if not parts or not said:
            continue
        best = max(range(len(parts)), key=lambda i: len(said & words(" ".join(parts[i : i + 2]))))
        if len(said & words(" ".join(parts[best : best + 2]))) >= 2:
            start = max(best - 1, 0)
            if all(abs(start - other) > 2 for other in starts):
                starts.append(start)
    pieces = []
    for start in sorted(starts)[:most]:
        piece = " ".join(parts[start : start + 4])
        pieces.append(piece[:limit] + ("…" if len(piece) > limit else ""))
    return pieces


def _keys() -> dict[str, dict[str, Any]]:
    key: dict[str, dict[str, Any]] = {}
    for path in sorted(OUT.glob("key*.json")):
        key.update(json.loads(path.read_text()))
    return key


def sample(
    kept_n: int,
    own_n: int,
    seed: int,
    parts: int = 2,
    extra: list[Path] | None = None,
    name: str = "",
) -> None:
    """Blind packet: per item the claims of its final list ("Klopt het?") shuffled and unmarked,
    the ones to judge numbered; the article of a judged claim in full (to 6,000 characters) and of
    every other source the pieces closest to the judged claims. Split in ``parts`` files by item.

    ``extra``: the carry.json files the earlier packets were made from; after a change of the memory,
    every claim it keeps now that none of them kept and no judge saw (and ``own_n`` own claims of
    those items), numbered after the earlier packets, in packet-<name>-1.md and key-<name>.json."""

    report = json.loads((OUT / "carry.json").read_text())
    rng = random.Random(seed)
    done = {(entry["event_id"], entry["claim"]) for entry in _keys().values()} if extra else set()
    before = (
        {
            (pair["event_id"], claim.get("claim"))
            for path in extra
            for pair in json.loads(path.read_text())
            for claim in pair["kept"]
        }
        if extra
        else set()
    )
    kept = [
        (p, c)
        for p, pair in enumerate(report)
        for c, claim in enumerate(pair["kept"])
        if (pair["event_id"], claim.get("claim")) not in done | before
    ]
    chosen_kept = kept if extra else rng.sample(kept, min(kept_n, len(kept)))
    items = {p for p, _ in chosen_kept}
    own = [
        (p, c)
        for p in sorted(items)
        for c, claim in enumerate(report[p]["own"])
        if (report[p]["event_id"], claim.get("claim")) not in done
    ]
    chosen_own = rng.sample(own, min(own_n, len(own)))
    judged = {("kept", p, c) for p, c in chosen_kept} | {("own", p, c) for p, c in chosen_own}
    name = f"{name or 'extra'}-" if extra else ""

    key: dict[str, dict[str, Any]] = {}
    head = [
        "# Beoordeling: beweringen zonder onderbouwing",
        "",
        'Per nieuwsitem staan de lijst beweringen die de lezer onder "Klopt het?" ziet en de bronnen '
        "van het item. Beoordeel elke bewering met een nummer (B1, B2, …); de beweringen met een "
        "streepje staan er alleen voor vraag 3. Van het artikel van een genummerde bewering staat de "
        "tekst er (tot 6.000 tekens), van de andere bronnen de stukken die het dichtst bij de "
        "genummerde beweringen liggen.",
        "",
        "1. staat: staat deze bewering (ook in andere woorden) in het genoemde artikel? ja/nee",
        "2. onbewezen: is het met de bronnen van dit item nog steeds een bewering zonder onderbouwing "
        "(geen bron of bewijs in de tekst, geen document, geen andere bron die het onderbouwt)? ja/nee",
        "3. dubbel: zegt een andere bewering in de lijst van dit item hetzelfde? nee, of het nummer of "
        "de eerste woorden van die andere",
        "",
    ]
    blocks: list[list[str]] = []
    earlier = [int(i[1:]) for i in _keys()] if extra else []
    number = max(earlier, default=0)
    for p in sorted(items):
        pair = report[p]
        listed = [("own", c, claim) for c, claim in enumerate(pair["own"])] + [
            ("kept", c, claim) for c, claim in enumerate(pair["kept"])
        ]
        rng.shuffle(listed)
        lines = [f"## Item {pair['event_id']}: {pair['title']}", "", "### Beweringen", ""]
        judged_here: list[dict[str, Any]] = []
        for kind, c, claim in listed:
            source = next(
                (
                    a["source"]
                    for a in pair["articles"].values()
                    if a["url"]
                    and a["url"].rstrip("/") == str(claim.get("article_url") or "").rstrip("/")
                ),
                "onbekend artikel",
            )
            text = (
                f"\"{claim.get('claim', '')}\" (wie: {claim.get('source_in_article', '')}; "
                f"gebracht als: {claim.get('presented_as', '')}; artikel: {source}, "
                f"{claim.get('article_url') or 'geen url'})"
            )
            if (kind, p, c) in judged:
                number += 1
                key[f"B{number}"] = {
                    "kind": kind,
                    "event_id": pair["event_id"],
                    "claim": claim.get("claim"),
                }
                judged_here.append(claim)
                lines.append(f"- **B{number}** {text}")
            else:
                lines.append(f"- — {text}")
        lines += ["", "### Bronnen", ""]
        cited = {str(claim.get("article_url") or "").rstrip("/") for claim in judged_here}
        said = [str(claim.get("claim") or "") for claim in judged_here]
        for article in pair["articles"].values():
            if not article["text"]:
                continue
            title = f"**{article['source']}**: {article['title']} ({article['url']})"
            if article["url"].rstrip("/") in cited:
                body = article["text"][:6000] + ("…" if len(article["text"]) > 6000 else "")
                lines += [title, "", body, ""]
            else:
                pieces = _passages(article["text"], said)
                lines += [title, ""]
                lines += [f"Fragment: {piece}" for piece in pieces] or [
                    "(geen stuk over deze beweringen)"
                ]
                lines.append("")
        blocks.append(lines)
    total = sum(len("\n".join(block)) for block in blocks)
    files, current, size = [], [], 0
    for block in blocks:
        current.append(block)
        size += len("\n".join(block))
        if size >= total * (len(files) + 1) / parts and len(files) < parts - 1:
            files.append(current)
            current = []
    files.append(current)
    for index, chunk in enumerate(files, start=1):
        text = "\n".join(head + [line for block in chunk for line in block])
        (OUT / f"packet-{name}{index}.md").write_text(text)
        print(f"packet-{name}{index}.md: items {len(chunk)}, {len(text):,} characters")
    (OUT / f"key{'-' + name.rstrip('-') if extra else ''}.json").write_text(
        json.dumps(key, indent=1, ensure_ascii=False)
    )
    print(
        f"items {len(items)}, judged claims {len(key)} (kept {len(chosen_kept)}, own {len(chosen_own)})"
    )


def _yes(value: Any) -> bool:
    return str(value).strip().lower().startswith("ja")


def score(answers: list[Path]) -> None:
    """The gate: per kind (kept, own) the share that passes all three questions, per judge and when
    both judges let it pass."""

    key = _keys()
    report = json.loads((OUT / "carry.json").read_text())
    still = {(pair["event_id"], claim.get("claim")) for pair in report for claim in pair["kept"]}
    dropped = [
        i
        for i, e in key.items()
        if e["kind"] == "kept" and (e["event_id"], e["claim"]) not in still
    ]
    if dropped:
        print(f"judged kept claims the memory no longer keeps (left out): {', '.join(dropped)}")
    # answers per judge: every file of judge-a-*.json is judge a
    by_judge: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for path in answers:
        judge = path.stem.split("-")[1] if path.stem.startswith("judge-") else path.stem
        by_judge[judge].update({row["id"]: row for row in json.loads(path.read_text())})
    judges = list(by_judge.values())
    missing = [i for i in key if any(i not in judge for judge in judges)]
    if missing:
        print(f"not answered by every judge: {', '.join(missing)}")
    for kind in ("kept", "own"):
        ids = [
            i
            for i, entry in key.items()
            if entry["kind"] == kind and i not in dropped and i not in missing
        ]
        if not ids:
            continue
        passes = []
        for judge in judges:
            ok = {
                i: _yes(judge.get(i, {}).get("staat"))
                and _yes(judge.get(i, {}).get("onbewezen"))
                and str(judge.get(i, {}).get("dubbel", "nee")).strip().lower().startswith("nee")
                for i in ids
            }
            passes.append(ok)
            failed = Counter(
                question
                for i in ids
                for question, bad in (
                    ("staat", not _yes(judge.get(i, {}).get("staat"))),
                    ("onbewezen", not _yes(judge.get(i, {}).get("onbewezen"))),
                    (
                        "dubbel",
                        not str(judge.get(i, {}).get("dubbel", "nee"))
                        .strip()
                        .lower()
                        .startswith("nee"),
                    ),
                )
                if bad
            )
            print(
                f"{kind:5} judge {len(passes)}: {sum(ok.values())}/{len(ids)} pass "
                f"({sum(ok.values()) / len(ids):.0%}); failed on {dict(failed)}"
            )
        both = sum(all(p[i] for p in passes) for i in ids)
        agree = sum(len({p[i] for p in passes}) == 1 for i in ids)
        print(
            f"{kind:5} both judges: {both}/{len(ids)} ({both / len(ids):.0%}); judges agree on {agree}/{len(ids)}"
        )


TTL = 30 * 60  # no new analysis within 30 minutes of the last one
BACKFILL = 7 * 60  # average wait for the 15-minute job
FULL_USD, FULL_SECONDS = 0.0195, 117  # measured averages of llm_usage: factual + critical


def today(rows: list[tuple[int, str, bool]]) -> tuple[int, list[int]]:
    """Full analyses under today's rule, and how long each later article waits for one."""

    fulls, waits = 1, []
    last, arrived, covered, pending = rows[0][0], {rows[0][1]}, {rows[0][1]}, []
    for at, outlet, _ in rows[1:]:
        if pending and at > last + TTL + BACKFILL:  # Insight Backfill: an outlet the analysis lacks
            last = last + TTL + BACKFILL
            fulls, waits, pending, covered = (
                fulls + 1,
                waits + [last - p for p in pending],
                [],
                set(arrived),
            )
        arrived.add(outlet)
        if at - last >= TTL:  # the article itself starts one
            last = at
            fulls, waits, pending, covered = (
                fulls + 1,
                waits + [last - p for p in pending] + [0],
                [],
                set(arrived),
            )
        elif outlet not in covered:
            pending.append(at)
    if pending:
        last = max(last + TTL + BACKFILL, pending[-1])
        fulls, waits = fulls + 1, waits + [last - p for p in pending]
    return fulls, waits


def when_quiet(rows: list[tuple[int, str, bool]], quiet: int) -> tuple[int, int, list[int]]:
    """Full analyses when a later article waits until the item's articles doubled since the last
    full analysis or nothing came in for ``quiet`` seconds; a pure copy of an article there waits for
    nothing. Returns the full analyses, the later articles that are no copy, and the waits."""

    fulls, later, waits = 1, 0, []
    last, at_last, count, pending = rows[0][0], 1, 1, []
    for at, _, copy in rows[1:]:
        if pending and at > max(pending[-1] + quiet, last + TTL):
            last = max(pending[-1] + quiet, last + TTL)
            fulls, waits, pending, at_last = (
                fulls + 1,
                waits + [last - p for p in pending],
                [],
                count,
            )
        if copy:
            continue
        count, later = count + 1, later + 1
        pending.append(at)
        if count >= 2 * at_last and at - last >= TTL:
            last = at
            fulls, waits, pending, at_last = (
                fulls + 1,
                waits + [last - p for p in pending],
                [],
                count,
            )
    if pending:
        last = max(pending[-1] + quiet, last + TTL)
        fulls, waits = fulls + 1, waits + [last - p for p in pending]
    return fulls, later, waits


def when(since: str, until: str) -> None:
    sql = f"""
        select ea.event_id, a.source_name,
               extract(epoch from least(ea.linked_at, coalesce(a.enriched_at, a.fetched_at, ea.linked_at)))::bigint,
               coalesce(ea.scoring_breakdown::jsonb->'copy'->>'share', ''),
               coalesce(ea.scoring_breakdown::jsonb->'copy'->>'group', '')
        from event_articles ea
        join articles a on a.id = ea.article_id
        join events e on e.id = ea.event_id
        where e.first_seen_at >= '{since}' and e.first_seen_at < '{until}'
          and not coalesce(a.is_international, false)
          and exists (select 1 from llm_insights i where i.event_id = e.id)
        order by 1, 3"""  # noqa: S608
    out = subprocess.run(  # noqa: S603
        [_tool("psql"), _database(), "-At", "-F", "\x1f", "-c", sql],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    items: dict[str, list[tuple[int, str, bool]]] = defaultdict(list)
    groups: dict[str, set[str]] = defaultdict(set)
    for line in out.splitlines():
        event, outlet, at, share, group = line.split("\x1f")
        copy = bool(group) and group in groups[event] and float(share or 0) >= 0.9
        if group:
            groups[event].add(group)
        items[event].append((int(at), outlet or "onbekend", copy))

    def line(name: str, fulls: int, waits: list[int]) -> None:
        ordered = sorted(waits) or [0]
        print(
            f"{name:32} full analyses {fulls:5}  ${fulls * FULL_USD:6.2f}  {fulls * FULL_SECONDS / 3600:5.1f} h"
            f"  wait for a full one: median {statistics.median(ordered) / 60:4.0f} min,"
            f" p90 {ordered[int(len(ordered) * 0.9)] / 60:4.0f} min"
        )

    later = sum(len(rows) - 1 for rows in items.values())
    copies = sum(copy for rows in items.values() for *_, copy in rows)
    print(
        f"items {len(items)}, articles {len(items) + later}, later articles {later}, pure copies {copies}"
    )
    results = [today(rows) for rows in items.values()]
    line("today", sum(f for f, _ in results), [w for _, ws in results for w in ws])
    for minutes in (60, 120, 180):
        quiet = [when_quiet(rows, minutes * 60) for rows in items.values()]
        line(
            f"wait until quiet {minutes} min",
            sum(f for f, *_ in quiet),
            [w for *_, ws in quiet for w in ws],
        )
    sizes: dict[int, list[int]] = defaultdict(lambda: [0, 0, 0])
    for rows in items.values():
        cell = sizes[min(len(rows), 6)]
        cell[0], cell[1], cell[2] = (
            cell[0] + 1,
            cell[1] + today(rows)[0],
            cell[2] + when_quiet(rows, 7200)[0],
        )
    for size in sorted(sizes):
        count, now, quiet_fulls = sizes[size]
        print(
            f"  {size}{'+' if size == 6 else ' '} articles: items {count:4}, full today {now:4}, quiet 120 min {quiet_fulls:4}"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("pairs").add_argument("--backups", type=Path, default=BACKUPS)
    timing = commands.add_parser("when")
    timing.add_argument("--since", default="2026-11-16")
    timing.add_argument("--until", default="2026-11-19")
    commands.add_parser("carry").add_argument("--backups", type=Path, default=BACKUPS)
    blind = commands.add_parser("sample")
    blind.add_argument("--kept", type=int, default=50)
    blind.add_argument("--own", type=int, default=30)
    blind.add_argument("--seed", type=int, default=1458)
    blind.add_argument("--parts", type=int, default=2)
    blind.add_argument("--extra", type=Path, nargs="+", default=None)
    blind.add_argument("--name", default="")
    commands.add_parser("score").add_argument("answers", type=Path, nargs="+")
    args = parser.parse_args()
    if args.command == "pairs":
        pairs(args.backups)
    elif args.command == "carry":
        carry(args.backups)
    elif args.command == "sample":
        sample(args.kept, args.own, args.seed, args.parts, args.extra, args.name)
    elif args.command == "score":
        score(args.answers)
    else:
        when(args.since, args.until)


if __name__ == "__main__":
    main()
