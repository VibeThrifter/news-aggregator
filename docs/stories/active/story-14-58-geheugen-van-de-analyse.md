# Story 14.58: Geheugen van de analyse

Status: built 2026-12-11 (owner: "ok" on this plan, so the recommendations below), switch
`findings_memory` off; the history runs. Owner 2026-12-10: "wordt überhaupt de vorige analyse gebruikt
om op voort te borduren of wordt alles helemaal opnieuw geanalyseerd", "kan het niet al dingen zien die
de nieuwe analyse niet ziet", "denk er even opnieuw over na zuinig en vindingrijk". See "Wrap up" below.

## Where we are

A new source (an outlet, a talk show, a press release, a merge) starts a full analysis from scratch:
`InsightService.generate_for_event` builds both prompts from the articles and
`InsightRepository.upsert_insight` overwrites the row. Nothing of the earlier analysis is read or kept.

## Measured (no AI; `scripts/measure_reanalysis.py`)

1. **One in three analyses is a re-analysis.** 16–18 November: 829 analysed items with 1,410 Dutch
   articles (618 items have one article; 581 articles joined later) and 1,243 factual calls in
   `llm_usage`, so about 415 re-analyses. A full analysis is $0.0195 by the CLI's own count (critical
   $0.0136 and 86 s, factual $0.0059 and 31 s).
2. **Changing when it runs saves almost nothing** (`when`). Today's rule, modelled on the arrival
   times: 1,260 full analyses (real 1,243). A later article that waits until the item is quiet for
   60/120/180 minutes or its articles doubled: 1,217/1,202/1,195, so 3–5 % fewer, and the later outlet
   waits 1–3 hours instead of at most about half an hour. Most items with more articles have two or
   three, hours apart. A later article that is a pure copy of one already there: 15 of 581.
3. **A new analysis loses half of what the old one found** (`pairs`). The backups still hold overwritten
   analyses: 39 items were analysed again between two backups while none of their articles left (9 with
   the same articles, 30 with articles joined). Of the old analysis's findings, back in the new one:
   claims without support 47 % (100 of 214), authorities 77 % (105 of 136), timeline 81 % (88 of 109),
   contradictions 6 of 10; of the names and numbers in the old summary 81 % (802 of 994). Of the 114
   claims that did not come back, 104 of the 112 whose article text is there still stand in that text
   (69 literally, 35 with most of their words). With the same articles (9 pairs) it is no better.
   Frames (14 %), fallacies (25 %) and coverage gaps (18 %) are free text: word overlap cannot tell
   whether two are the same, so those numbers say little.

Limits of point 3: 39 pairs; between some pairs a prompt changed (summary rule 2–3 December, fallacy rule
9 December); findings are matched on shared words; nobody judged whether a finding that did not come back
was right.

## The idea

Asked twice about the same articles, the model lists a different half of the claims. So the analyses of
one item are repeated draws that are already paid for, and today each one throws the earlier draw away.
Keep, without AI, what an earlier analysis found about an article that is still in the item. The new
analysis stays made from scratch: the prompts do not change and the model is not steered by the old one.

Not chosen:
- **The earlier analysis in the prompt** ("check these, keep what holds"): tokens on every re-analysis,
  the model tends to take over what it is given, and a block added to the critical analysis shrank the
  rest by a third before (Story 14.44). The fallback if the gate below fails.
- **Analysing only the new article** (a delta): saves at most about 14 % (re-analyses are a third, the
  critical step 70 % of an analysis, a delta perhaps 60 % of that) for a second prompt to keep and measure.
- **Reading each article once in its own call**: more calls, not fewer (618 of 829 items have one
  article), and a per-article LLM step was rejected on 2026-11-15.
- **Another rule for when**: point 2.

## Design

### 1. Keep every analysis (local, no switch)

- Local table `llm_insight_history` (next free migration number, local only, never in
  `PUBLISHED_TABLES`; model in `backend/app/db/models.py`): `event_id`, `provider`, `model`,
  `generated_at`, `replaced_at`, `prompt_metadata`, `summary` and the finding lists, no `raw_response`.
- `InsightRepository.upsert_insight` (`backend/app/repositories/insight_repo.py:55`) already loads the
  row it overwrites (`existing`): write it to the history first.
- Event Maintenance removes history older than `INSIGHT_HISTORY_DAYS` (60) with the other working data.
  About 12 KB an analysis, some 15 MB a month.
- `scripts/measure_reanalysis.py pairs` then reads the history instead of the backups: every later
  question (what a prompt change does on live items, how stable a finding is) is free.

### 2. The memory (no AI, switch `findings_memory`, off by default)

New module `backend/app/services/findings_memory.py`, pure functions, called in `generate_for_event`
right before the upsert with the earlier analysis, the new one and the texts of the item's articles.

- **Kinds**: `unsubstantiated_claims` first (`article_url` + the claim's words; half get lost).
  `authority_analysis` only when the gate shows few doubles ("Politie" next to "Politiewoordvoerster").
  Never: coverage gaps, missing context, questions not asked, angles, the summary. What is missing is
  judged on all sources and a new source can fill it, so it always comes from the newest analysis.
- **Same finding** = same article and same sentence: `anchor(finding, text)` gives the sentence of the
  article that holds most of the claim's words of four letters or more (at least 60 %, else none); two
  claims that land on the same or the next sentence are one. Fallback when there is no sentence: shared
  words as in `same_finding` of the measuring script.
- **An earlier claim the new analysis does not have is kept when**:
  1. its article is still in the item and the claim has an anchor sentence in its text;
  2. no article that the earlier analysis had not read holds half of the claim's words (a new source
     speaks about it: the new analysis judged it with that source in view and left it out);
  3. it was not left out by three analyses that read its article (`of - seen >= 3`).
- **Counters** in the finding itself: `seen` (analyses that listed it), `of` (analyses that read its
  article), `carried: true` on a kept one. A claim both analyses have gets `seen + 1`. Stored findings
  are plain dicts; check that nothing validates them with a model that forbids extra fields.
- **Order and cap**: the new analysis's own claims first, then at most `FINDINGS_CARRY_MAX` (6) kept
  ones, most seen first. `frontend/lib/explore/findings.ts` numbers in list order, so no frontend change.
- Switch in `backend/app/core/settings_registry.py`: key `findings_memory`, group `analyse`, cost
  `gratis`, default off. Off: the lists are the new analysis's own, as today.
- Tests (`backend/tests/unit/test_findings_memory.py`): both have it → counters; only the old → kept;
  article gone → dropped; a new source speaks about it → dropped; three misses → dropped; cap and order.

### 3. Gate before the switch goes on

Runs on the 39 pairs of the backups, so it does not wait for new news. Add `carry` to
`scripts/measure_reanalysis.py`: it prints the claims the memory would keep, with the article and the
item's current sources. Two blind judges rate 50 of them and, mixed in, 30 claims the new analyses made
themselves:
- the claim stands in the article;
- it is still a claim without support with the sources the item has now;
- it is not the same as a claim the new analysis has.

Gate: 90 % of the kept claims pass all three, and they score no more than 5 points under the new
analyses' own claims. Below the gate: tighten rule 2, or fall back on the prompt variant for claims only.

### 4. Measure only, decide later

- **Details of the reconstruction**: 19 % of the old summary's names and numbers are not in the new
  one. After every re-analysis, note in `prompt_metadata.lost_details` those that still stand in an
  article's text (no AI). A week of live news says whether this is rephrasing or loss; only then decide
  whether the factual prompt gets the list.
- **Counts as a quality signal**: once the history holds some hundreds of pairs, judge whether a claim
  seen in two analyses is right more often than one seen once. If so, order "Klopt het?" by it.
- **Findings follow their article on a merge**: the item that loses its articles keeps its old
  analysis; its claims could go along through the same rules. Not in this story.

## Decisions for the owner (recommendations first)

1. The memory without AI (recommended), or the earlier findings in the prompt for the model to check.
2. Claims first (recommended); authorities after the gate.
3. A kept claim looks like any other (recommended), or gets a small mark.
4. Keep overwritten analyses 60 days in the local database (recommended).

## Cost

No tokens in operation: no LLM call is added or changed. The gate asks two blind judges for 80 claims.
This story does not make an analysis cheaper; it stops throwing away the third that is paid for twice.

## Build order

1. Migration, model, the history write in `upsert_insight`, the prune, a test of the write.
2. `findings_memory.py` with its tests; `carry` in the measuring script (dry run on the backups).
3. Gate 3. Report the numbers to the owner before anything is switched on.
4. The switch and the call in `generate_for_event`; `lost_details` (measure only).
5. CLAUDE.md: the LLM Insights paragraph.

## Also found

- `llm_usage` gives the critical step 19,700 output tokens a call against $0.0136: those two do not fit
  one Haiku price. Check how `backend/app/llm/usage.py` adds the CLI's counts before trusting either.
- The critical step is 70 % of an analysis's cost and time. Its effort (`CLAUDE_CODE_EFFORT` medium,
  owner 2026-10-09) is the one setting that could make every analysis cheaper; it would need its own
  measurement and is not part of this story.

## Wrap up (2026-12-11)

Built as designed (owner: "ok" on the plan, so the four recommendations), with these choices:

- **History** (live since the backend restart of 2026-12-11, pid 30301): local table
  `llm_insight_history` (migration 040, local only, RLS on, never published), written in
  `InsightRepository.upsert_insight` in a savepoint (a failed write never costs the analysis; the same
  analysis saved again is not kept twice). One JSON column `findings` holds every list and block of the
  overwritten row under its column name instead of a column per list, so a list added to `llm_insights`
  later comes along. Event Maintenance removes rows older than `INSIGHT_HISTORY_DAYS` (60,
  `insight_history_pruned`). `scripts/measure_reanalysis.py pairs|carry` read the history next to the
  backups.
- **Memory** (`backend/app/services/findings_memory.py`, switch `findings_memory` off, call in
  `InsightService.remember_claims` right before the upsert; counts in `prompt_metadata.findings_memory`).
  Same claim = the same sentence of the same article, or the next sentence with a third of the words in
  common, or shared words (Jaccard 0.22 or half of the shorter claim, with a light Dutch stem). Rule 2
  counts a sentence (or two in a row) holding half of the claim's words in an article the new analysis
  read and the earlier one did not. The first version took any next sentence as the same claim: two
  different claims side by side became one (the new test caught it), so the dry run kept too little.
- **Lost details** are measured in `carry` from the history and the backups, not written in
  `prompt_metadata` at every analysis: the history makes it free.
- Tests: `test_insight_history.py`, `test_findings_memory.py`, `test_findings_memory_service.py`,
  `test_event_maintenance.py`; the whole backend suite passes (1,499).

### Dry run on the 39 pairs of the backups (no AI)

Old claims 214: back in the new analysis 103, kept 86 (2.2 per pair, after 290 own claims), over the
cap 3, a newly read source speaks about it 12, no anchor sentence 8, article not read now 2, left out
three times 0. Of the names and numbers of the old summary, 192 are not in the new one, and 90 of those
still stand in an article's text (9 % of the 994): the reconstruction loses details too.

### Gate: not passed

Two blind judges (each packet judged by two independent agents; kept and own claims mixed, unmarked;
packets in `data/reanalysis-measure/`, not in git), on 66 kept claims of 30 items and 40 claims the new
analyses made themselves:

| | judge A | judge B | both | judges agree |
| --- | --- | --- | --- | --- |
| kept claims, all three questions right | 38/66 (58 %) | 39/66 (59 %) | 36/66 (55 %) | 61/66 |
| own claims of the new analysis | 32/40 (80 %) | 32/40 (80 %) | 31/40 (78 %) | 38/40 |

Gate was 90 % and at most 5 points under the own claims: kept claims are 21 points under. Per question
(kept): "staat in het artikel" fails 1 of 66 (the anchor works), "dubbel" 3–4 of 66 (own: 1 of 40),
"nog steeds zonder onderbouwing" 27–28 of 66 (own: 8 of 40). In about two thirds of those the support
stands in the claim's own article (a named study, a document, figures with their origin, an
attribution): the earlier analysis should not have listed it. In the other third another source of the
item backs it up.

What it means: a re-analysis does not drop a random half. The claims it leaves out have support twice
as often (41 %) as the claims it lists (20 %), so the lost half is partly a correction. The idea of
"repeated draws, each as good" does not hold for claims.

Stricter rules without AI, tried on the judged claims (no new judging): leaving out claims another
article of the item speaks about keeps 60 of 66 at 60–62 %; leaving out claims with a source word near
their sentence ("volgens", "onderzoek", a number, …) keeps 33 at 64–73 %; both keep 31 at 61–71 %. None
comes near the own claims.

### Decision

The switch stays off; the history stays (cheap, and every later measurement is free with it). Options
for the owner, recommendation first:

1. **Wait for the history** and then measure whether a claim listed by two analyses and missed by a
   third is right as often as an own claim (no AI, no tokens; the backups hold only one item with three
   analyses in a row, so this needs some weeks of live news).
2. **The prompt variant for claims only**: the critical analysis gets the earlier claims its new list
   lacks and checks them. Tokens on every re-analysis and the risk that the rest shrinks (Story 14.44);
   needs its own measurement.
3. Leave it: the history alone.

The new description of the switch (with the measurement) shows in Beheer after the next backend restart.
