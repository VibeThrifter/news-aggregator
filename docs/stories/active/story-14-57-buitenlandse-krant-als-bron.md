# Story 14.57: Buitenlandse krant als volwaardige bron

Status: plan 2026-12-10, approved by the owner the same day ("akkoord": all five recommendations under
"Decisions for the owner" stand). Built 2026-12-10/11 (see "Gate: result" and "Wrap-up"); the owner
accepted the smaller loss of the variant ("ok", 2026-12-11) and the switch `foreign_as_source` is on. Owner 2026-12-10, after asking why every foreign article of event 13488
(Oekraïners zonder stroom) said "alleen de kop": "als lange termijnoplossing moeten buitenlandse kranten ook
als bron worden behandeld". Same wording as for the press release (Story 14.56) and the talk show (14.46).
The recommendations below are the owner's decisions now.

## What the owner wants

A foreign newspaper that reports the same news is a source of the item like a Dutch one: the app has its
text, the analysis reads it, and the outlet stands in "Wie zegt wat?" with what it says, its speakers, its
angle and its claims. Not a headline with a two-sentence gist beside the analysis.

## Where we are

- A foreign article comes in through International Enrichment (Google News per country, an LLM check on the
  headlines; `backend/app/services/international_enrichment.py`) or Foreign Feeds (Al Jazeera;
  `foreign_feeds.py`). It is stored with `is_international`, no embedding, and `content` = Google's line of
  about 100 characters (the headline with the outlet) or the feed's intro. The page is fetched once for its
  time (`fetch_page_html`, `page_published_time`) and its text is thrown away.
- Article Digest (`article_digest.py`, a separate job, in `PAUSED_JOB_IDS`) fetches the page again, writes
  two Dutch sentences into `source_metadata.digest` and throws the text away again.
- The analysis gets the foreign article with that 100-character line as its "text" (`_article_text` in
  `prompt_builder.py` takes `content` first, so not even the gist), keeps `FOREIGN_RESERVE` 2 places for
  foreign outlets, and the factual prompt says: no spectrum, not in timeline, clusters or contradictions,
  only in the summary (`factual_prompt.txt` lines 14-16, 259, 286, 289).
- The website gives a foreign outlet a balloon with the gist or "alleen de kop", no stance, sentence or
  speakers (`frontend/lib/explore/figure.ts`, `NewsFigure.tsx:448`, `OutletCard.tsx:221`,
  `ArticleSheet.tsx:82`).
- Why event 13488 showed only headlines: its six foreign articles were added on 9 December 17:48 UTC by a
  manual trigger while the news was paused; the digest job is paused, so nothing wrote the gist. 42 articles
  of that evening are in that state.

Numbers (local database, 2026-12-10):

- Since 15 November: 1,047 foreign articles in 218 news items (of 1,001 analysed items, 22 %); median 4 per
  item, 147 items have more than 2, 47 more than 6. Search country: US 480, GB 140, then CN 41, ES 32,
  RU 29, DE 27, UA 27.
- Can the page be read? Of 517 gists 396 came from text (77 %). On the new route of 9 December (search in
  the country's language, only articles with a time on their page): 40 of 45 (89 %). Fetched again today
  without AI, the 42 pending ones: 34 readable (81 %), median 2,900 characters, 10 over 4,000; 8 gave nothing
  (Reuters twice, Sky News, DIE ZEIT, Libération, Цензор.НЕТ, News24, azcentral) and FAZ gave 456 characters
  (the free start of a paid article).
- No foreign article has its text stored (0 of 1,047 with more than 400 characters).

## Design

### 1. The text comes in at the door

- International Enrichment already has the page's html when it reads the time. Take the text from the same
  html (`trafilatura.extract`, the call in `fetch_article_text`), no second fetch. Foreign Feeds fetches the
  page when the LLM says "same news" (it has only the feed's intro now).
- Store it in `articles.content`; the Google line moves to `summary`. Add `source_metadata.language` when the
  page or the search country gives it.
- **A page that cannot be read is not added** (recommendation), the way an article without a real time is
  left out now: fewer than `FOREIGN_MIN_WORDS` (150, a setting in `.env`) words = no source. That drops about
  one in five to one in ten finds, mostly closed pages, and it ends "alleen de kop" for new articles.
  Alternative the owner may prefer: keep such a find as a bare link under the sources.
- The text stays local (storage rule: nothing on the website shows it, and Dutch search does not need it).
  `publish_service.py` sends `content` empty for a row with `is_international`; check how the table's `skip`
  is built and add the smallest per-row rule. Run nothing on Supabase: no new column.
- The gist stays (it is what "Wat schreef …?" shows before an analysis names the outlet): the digest reads
  the stored text instead of fetching, and **the step that adds an article writes its gist right away**
  (`enrich_event`, the foreign feeds' link step), so a manual trigger during the pause no longer leaves
  articles without one. The job Article Digest stays as the catch-up. This part is independent of the
  switch and can go first.

### 2. The analysis reads it as a source

Decision: the analysis reads the article's **own text in its own language** (recommendation), not a Dutch
rendering written by another call. Reasons: no extra call per article, no second model between the outlet
and the analysis (the summary must keep single-source details "with that source and its reservation"), and
the gist call already exists. The gate below tests it per script; if Cyrillic, Chinese or Arabic texts fail,
the fallback for those languages is a Dutch rendering of 150-250 words written by the digest call (the shape
of a talk show piece), and the analysis reads that with "Tekst (weergave)".

- `prompt_builder.py`: `_article_text` already returns `content`, so the text flows in. Add
  `FOREIGN_SOURCE_NOTE` (next to `TALKSHOW_NOTE`, `RELEASE_SOURCE_NOTE`), shown when a foreign capsule has
  text: the text is in its own language; write everything in Dutch; a quote is your translation, so give it
  as "(vertaald)" and never as the speaker's Dutch words; name the outlet with its country ("het Oekraïense
  Ukrinform"); say nothing about what the outlet is (state, party, owner) that the data block does not give.
- The source line keeps "Land: … (INTERNATIONAAL)" and "Spectrum: onbekend": there is no estimate for
  foreign outlets and none is made.
- `factual_prompt.txt` (database and template together, see CLAUDE.md): with the switch on, foreign sources
  join timeline, clusters (the angle groups) and contradictions; point 6 (how foreign media bring it) stays.
  Keep the old lines in a block the builder switches, like `standards_block.txt`, so "off" is the old prompt.
- `critical_prompt.txt`: a foreign article counts for `speaks` per authority, claims, frames and fallacies.
  Something a foreign article has is not "missing". "Niet gevraagd" (questions an outlet did not ask) stays
  Dutch outlets only in this story: it is the part that grows per outlet, and the Journalistieke maatstaven
  showed what a bigger critical answer costs the rest.
- Places: `FOREIGN_RESERVE` 2 → 4 of the 16 (`LLM_PROMPT_ARTICLE_CAP`), still the newest article of every
  foreign outlet first, and the texts share the room like all others (`_text_level`).
- A foreign text never starts an item, gets no embedding, tf-idf or NER, and does not move
  `last_updated_at` (all as now).

### 3. A foreign outlet that joins after the analysis

The first analysis already waits for the search (`generate` in `insight_service.py`, phase 0). Later finds
(the 2-hour job, Foreign Feeds) get one more analysis in Insight Backfill, bounded like the documents of
Story 14.51: once per item, within 72 h of the item's first article, at most `foreign_reanalyse_daily` (10,
a number in the settings register), items with the most Dutch outlets first, and only when the analysis is
`INSIGHT_REFRESH_TTL` old. Reuse the `document_reanalyses` pattern (`insight_service.py:925`); a local table
or a column there, no Supabase migration.

### 4. One switch

`foreign_as_source` in `backend/app/core/settings_registry.py` (group Analyse, cost tokens, **off** until the
gate is passed). Off: text is still stored and the gist written (part 1), the prompt and the website are as
today. On: parts 2, 3 and 5.

### 5. The website

A foreign outlet is an outlet among the others, with a small country tag the way a release has "persbericht"
(`parseRelease` in `frontend/lib/explore/input.ts` is the model):

- "Wie zegt wat?": in the angle the analysis gives it, with its summary sentence and its speakers; no
  spectrum position. An outlet the analysis did not read (over the cap, or joined later and not yet
  re-analysed) keeps today's balloon with the gist.
- "Wie praat?", "Klopt het?", "Hoe gebracht?", Tijdlijn: its speakers, claims, frames and moments like any
  outlet. The no-AI matrix of `event_coverage` stays Dutch (see the table).
- Article panel: the gist, the summary sentences that name the outlet, the link. The foreign text itself is
  never shown.
- "alleen de kop" stays only for old articles without a gist.

28 frontend files test `isInternational` (`grep -rln "isInternational\|is_international" frontend/lib
frontend/components frontend/app`); go through each, most keep their rule.

### Every place that knows a foreign article must decide

| Place | Now | Recommendation |
| --- | --- | --- |
| `event_service.py`, second look, `merge_split_events` | never assigned, never counted | same |
| `events/maintenance.py` (centroid, archive) | left out | same |
| `event_coverage.py`, `nlp/voices.py`, outlet patterns | Dutch texts only | same: the reader knows Dutch grammar only |
| `copy_detection.py` | left out | same in this story (agency copy among foreign outlets is a later question) |
| `event_places.py`, `event_atlas.py`, `event_stories.py` | left out | same |
| `loose_items.py` ("Nog niet in de krant") | a foreign paper is no newspaper | same: the block is about Dutch papers |
| `bias_requests.py`, `bias_repo.py`, `standards.py` | Dutch only | same |
| `research_rounds.py`, `voice_search.py`, `x_sources.py` | check each | a party that speaks in a foreign text is found (the analysis says so); the no-AI route stays Dutch |
| `event_entity_service.py` ("Wie is dit?") | names from Dutch texts | same; names from the analysis come along as they do now |
| front page (`lib/front-page.ts`) | lead counts Dutch outlets | same |
| `prompt_builder.py`, `insight_service.py`, `article_digest.py`, `international_enrichment.py`, `foreign_feeds.py`, `publish_service.py` | see above | change |

## Cost

- No new call per article: the gist call exists.
- A bigger prompt for the 22 % of items with foreign papers: up to four texts of about 2,900 characters in
  both analysis steps, roughly a fifth to a third more input for an item with six Dutch articles; scripts
  other than Latin take two to three times the tokens per character.
- At most 10 extra analyses a day (part 3).
- Risk: analyses of big items already ran 592-596 s of the 600 s limit once. The gate measures the time.

## Gate, before the website part

`scripts/measure_foreign_source.py`, on 12 items of 8-9 December that have readable foreign articles (4 with
only Latin script, 4 with Ukrainian or Russian, 4 mixed or other), each analysed twice on the same day: the
live prompt and the new one (same-day control, two runs differ by themselves).

1. Of everything the new analysis gives a foreign outlet (summary sentences that name it, speakers, claims,
   its angle): at least 90 % stands in that article's text. Two blind judges that read the language.
2. Per script apart: a script under 90 % gets the Dutch rendering (fallback of part 2) and is measured again.
3. The Dutch part does not shrink: frames, claims, authorities and missing context per item within the
   spread of the control.
4. No call over 540 s.

About 48 Haiku calls plus the judges; say so before running it, and check `/admin/pause` and the
subscription's window first.

## Gate: result (2026-12-10)

Built: steps 1 and 2 (`foreign_text.py`; text, language and gist at the door in International Enrichment and
Foreign Feeds; Article Digest reads the stored text; the publisher sends `summary` as `content` of a foreign
article; `FOREIGN_SOURCE_NOTE`, `FOREIGN_FACTUAL_RULES`, reserve 4, switch `foreign_as_source` off; the event
assignment keeps reading the Google line, `_assignment_text`). 1480 tests pass. Live on item 13305: 12 foreign
articles with their text (2-4k characters, en/ro), gist in the background, Supabase holds the Google line;
on item 13266 one paid page (MLex) was left out. Of 100 foreign pages of the measurement items 79 are readable.

Measurement: 12 items (Krimbrug, Oekraïne, Iran, AI, Londen …), factual + critical, arm `off` (live) and
arm `on` (switch on, texts in memory), Haiku, one run each (`data/foreign-source-measure/`, not in git).

1. Right (two blind judges, Sonnet and Opus, each the whole sheet): of 543 findings about 58 foreign articles
   93-95 % "ja" (Opus 92.8 %, Sonnet 95.4 %; agreement 513 of 543). Cyrillic 94.5 / 96.2 %, Latin 92.0 /
   95.0 %: both scripts pass, no Dutch rendering needed. Angles 59/59, speakers 50/50, contradictions 57-59/59,
   summary sentences 91-94 %, timeline 88-89 % (mostly "onduidelijk": a date not in the text). The 10 that
   both call wrong are mostly a summary sentence that gives two outlets a detail only one has (BBC/Evening
   Standard, Yahoo/Le Figaro, Al Jazeera/Guardian), once a number ("bijna 25" for "meer dan 20"). 27 summary
   sentences were left out of the count: the sheet's matcher found "NV" inside "aanval".
2. The Dutch part (items resting on a Dutch source, off → on, all 12 items):
   authorities 85 → 61, unsubstantiated claims 93 → 75, frames 71 → 60, timeline 62 → 57, clusters 60 → 64,
   contradictions 14 → 24, missing context 82 → 86, fallacies 11 → 9, media analysis 55 → 56. Authorities
   drop in 9 of 12 items. Foreign items added: 53 authorities, 27 claims, 15 frames, 52 timeline moments,
   71 angle places. The summary grows from 9,575 to 14,526 words. **Fails**: the critical analysis has room
   for about the same number of findings and the foreign texts take a quarter of it. No second control run,
   so the spread is unknown, but the direction is the same in almost every item.
3. Time: slowest call 289 s (limit 540 s); per item factual + critical 2,916 → 4,179 s over the 12 items
   (+43 %).

Follow-up 2026-12-11 (owner: "ok" to measuring the variant where only the factual analysis reads the text).
Only the critical call was run again, on the factual result of arm `on` (arm `off2` on that of `off`):

| Dutch part, 12 items | off | off2 (control) | on | split | split2 |
|---|---|---|---|---|---|
| authorities | 85 | 85 | 61 (+53 foreign) | 63 (+20) | 75 |
| unsubstantiated claims | 93 | 92 | 75 (+27) | 82 (+13) | 87 |
| frames | 71 | 73 | 60 (+15) | 70 (+15) | 68 |
| missing context | 82 | 84 | 86 | 77 | 82 |
| fallacies | 11 | 8 | 9 (+4) | 9 (+2) | 14 |
| seconds, 12 items | 2,916 | 2,863 | 4,179 | 3,820 | 3,901 |

- `split`: the critical analysis reads a foreign article as its headline (`FOREIGN_TEXT_IN_CRITICAL =
  False`). It still judged 20 foreign speakers, from the summary, on a bare headline.
- `split2` (now in the code): plus `FOREIGN_CRITICAL_NOTE`, no findings for a foreign paper or for whom only
  a foreign paper quotes; a foreign paper may count in coverage_gaps. No foreign finding is left. Frames,
  missing context and fallacies are within the control; claims 6 % and authorities 12 % below it (lower than
  both control runs in 6 of 12 items). The control shows two runs agree closely in their totals (85/85,
  93/92, 71/73), so that is a real, smaller loss: probably the longer summary the critical analysis reads.
- The factual part was not run twice, so the Dutch timeline 62 → 57 has no control.
- The judges' verdicts (93-95 %) hold for split2's summary, timeline, angles and contradictions (same factual
  result); the foreign speakers, claims and frames they judged are gone in split2.

## Wrap-up (2026-12-11)

- Step 4 built: the re-analysis rule (`_events_with_unread_foreign` in `insight_service.py`, local table
  `foreign_reanalyses`, migration 041 run on the local database only, setting `foreign_reanalyse_daily` 10,
  `FOREIGN_REANALYSE_HOURS` 72; an analysis notes the foreign articles it read with their text in
  `prompt_metadata.foreign_text_ids`, so recent news analysed before the switch gets its one extra
  analysis). The Dutch room of the outlet check counts four foreign places when the switch is on (it
  counted two, which would have redone items of 13-14 Dutch outlets every round).
- Website: a foreign paper in an angle of the analysis stands in that angle after the Dutch outlets, in the
  picture by default (`asSource`), with its stance; the outlet card shows the summary sentences that name it.
  Without an angle: "Buitenland" with the gist, as before. Timeline and contradictions already showed foreign
  sources. No speakers, claims or frames for foreign papers (the critical analysis gives none).
- Tests: backend 1605 passed (one failure that is not this story: `test_insight_pipeline` expects provider
  "mistral"); frontend 524 passed, `tsc` clean. New: `test_foreign_reanalysis.py`, a critical-prompt check
  in `test_prompt_builder.py`, a figure test.
- `CLAUDE.md`: a status paragraph, the rows of Insight Backfill, Article Digest and Foreign Feeds.
- Not done: the 42 articles of 9 December without a gist (`POST /admin/trigger/article-digests?limit=50`
  when the owner wants it); old articles get no text.

## Build order

1. Text at the door, gist at the door, publisher rule (part 1) with unit tests; one manual run of
   `POST /admin/trigger/enrich-international/{event_id}` on a fresh item to see text and gist arrive.
2. Prompt note, prompt block, reserve, switch (parts 2 and 4), off.
3. The gate. Stop here and report.
4. Re-analysis rule (part 3), website (part 5), `CLAUDE.md`, wrap-up in this file.

Old articles are not caught up (current news only): the 42 of 9 December get their gist with
`POST /admin/trigger/article-digests?limit=50&max_age_hours=72` if the owner wants it, and none of the 1,047
gets its text.

## Decisions for the owner

1. The analysis reads the foreign text itself (recommended) or a Dutch rendering per article.
2. A find whose page cannot be read is left out (recommended) or kept as a bare link.
3. Four places of sixteen for foreign outlets (now two).
4. One extra analysis per item when a foreign paper joins later, at most 10 a day.
5. "Niet gevraagd" and the no-AI readers stay Dutch only.

## Not in this story

A spectrum or ownership for foreign outlets, agency copy among foreign outlets, a foreign article that
starts an item, new foreign feeds, a backfill of old texts.
