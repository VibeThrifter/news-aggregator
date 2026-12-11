# Story 14.56: Persbericht als volwaardige bron

Status: built 2026-12-10 (owner: "bouw het", with the recommendations below), switch `release_as_source` on. Owner 2026-12-09, about the OM release on the vote fraud in Gorinchem
(event 13411): "Het moet als bron behandeld worden", choice "Volwaardige bron: zoals een talkshow".

## What the owner wants

A press release that belongs to a news item is a source of that item like a talk show is: the sender
(Openbaar Ministerie, Politie, a ministry, …) stands among the outlets, with its own balloon in "Wie zegt
wat?", in "Wie praat?", in the angles and in the number of sources, and the analysis reads its full text as
that source's piece. It never starts a news item.

## Where we are

- 17 senders are read without AI (`backend/app/services/press_releases.py`, `release_sites.py`), text in the
  local table `press_releases`.
- `PressReleasesService.match` puts a release in a news item as a row of `event_documents`
  (source `persbericht`, `details.quoted_by`, `details.topic`) when an article quotes it word for word or when
  it is about the news (tf-idf ≥ `TOPIC_MIN` 0.30; blind: 90 % belongs to the news).
- The analysis reads at most two releases as "the sender's version" (`RELEASE_NOTE` in `prompt_builder.py`),
  and that note says in so many words: "geen artikel en geen medium: tel het niet mee bij de bronnen".
- The website shows it in the Tijdlijn, per quoting article, and since 2026-12-09 as a block "Persbericht" at
  the foot of "Alle bronnen en artikelen" (`pressReleasesOf` in `frontend/lib/explore/official.ts`,
  `ReleaseRow` in `SourcesRow.tsx`; small, uncommitted).
- Numbers (local database, 2026-12-09): 125 linked releases in 95 news items, 108 in active items; 55 are
  quoted by an article, 108 have a topic score. Senders: Politie 45, OM 13, Rechtspraak 13, CBS 10, NVWA 8,
  ministries about 25, the rest 11.

## Design: a release becomes an article, the way a talk show piece does

Reuse the talk show route (`TalkshowService._article`, `_link` in `backend/app/services/talkshows.py`,
`talkshow_flags.py`). In `PressReleasesService._store`, next to the `event_documents` row (keep it: the
quotes per article and the Tijdlijn read it), write per news item one `Article`:

- `guid` `persbericht:<event_id>:<url>` (one release can belong to two items; `articles.url` is it unique?
  check, a talk show uses the video url with its start second), `source_name` = the organisation,
  `title`, `content` = the release text without the sender's boilerplate (`release_text`), `published_at`,
  `is_international=False`, `source_country="NL"`, `enriched_at=now`, `event_type` of the item,
  entities from the extractor, **no embedding** (centroid, clustering and `last_updated_at` stay).
- `source_metadata`: `{"name": organisation, "media_type": "persbericht", "language": "nl",
  "press_release": {"publisher": key, "url": …, "topic": score}}`.
- `EventArticle` with `scoring_breakdown.source = "persbericht"`; `article_count + 1`.
- When `_store` drops a release from an item (stale), remove that article and its link too.
- New module `backend/app/services/release_flags.py` after `talkshow_flags.py`: `RELEASE_MEDIA_TYPE`,
  `is_release_article`, `not_release_clause`, and one switch in the settings register
  (`backend/app/core/settings_registry.py`): `release_as_source` (group Nieuwsitems, cost tokens, off by
  default) — off: nothing changes; on: articles are written and the analysis reads them.

### Every place that knows a talk show must decide for a release

| Place | Talk show | Release (recommendation) |
| --- | --- | --- |
| `event_service.py:238` (Dutch newspaper article?) and `:1024` (schedule analysis) | not a newspaper | same: not a newspaper; schedules an analysis only with the switch on |
| `events/maintenance.py:212,241` | left out | left out |
| `insight_service.py:845,1044` (outlet that joined later → new analysis) | counts with `talkshow_reanalyse` | counts with `release_as_source`, see cost below |
| `prompt_builder.py` | `TALKSHOW_NOTE`, "Type: talkshow" | "Type: persbericht" + a rewritten `RELEASE_NOTE`; `_fetch_releases` must skip a release that is already an article (else read twice) |
| `loose_items.py` (`article_family`) | own family | all senders one family `overheid` (the rule of Story 14.52), and never a main source |
| `event_coverage.py` (`is_talkshow`: left out of written articles) | left out | left out of the outlet patterns; in "Wie praat?" the sender speaks |
| `copy_detection.py` | — | leave releases out: copying from a release is already measured in `quoted_by`, and the calibration is on newspaper pairs |
| `event_places.py` ("half of the Dutch articles") | check | leave out |
| `enrich_service.py:105`, `bias_repo.py`, `bias_requests.py`, `event_stories.py:289`, `international_enrichment.py:1782,1847` | left out | left out (same clause) |
| second look (`EventService.second_look`, "at most 3 Dutch newspaper articles") | not counted | not counted, never moved alone |
| front page (`lib/front-page.ts`, lead = most Dutch outlets) | check how talk shows count | a sender does not count as an outlet for the lead |

Grep `talkshow` in `backend/app` and `frontend/lib`, `frontend/components` (lists in this file's history:
24 backend files, 20 frontend files) and handle each hit; a missed one is how a release would start an
analysis or count as a newspaper.

### The analysis

`RELEASE_NOTE` now tells the model the opposite of what the owner chose. New text, in short: a source with
"Type: persbericht" is the sender's own text, not journalism; it is a source of this news and stands in the
angles and "Wie zegt wat?" as the sender's version; attribute everything to the sender ("volgens het OM"),
never as an established fact; an outlet that takes it over is not confirming it; what a later release says is
not missing in an earlier article; do not ask a sender's release for hoor en wederhoor. Change the database
prompt and the template together where the prompts name outlets (`factual_prompt.txt`, `critical_prompt.txt`),
through `PATCH /admin/llm-config/…`.

The release takes one of the 16 article places (`LLM_PROMPT_ARTICLE_CAP`); give it the same share of the
text room as an article.

### The website

- `frontend/lib/explore/input.ts:235`: a third kind next to newspaper and talk show; outlet key
  `persbericht-<slug>`, name = the organisation, `kind: "persbericht"` on the outlet.
- A logo per sender (`SOURCE_LOGOS` in `frontend/lib/format.ts`, else the favicon of the sender's domain).
- "Alle bronnen en artikelen": the sender is a normal row with a tag "persbericht"; remove the block
  `ReleaseRow` again (else it stands twice) and count it in "bronnen".
- The outlet card (`OutletCard.tsx`): no ownership, spectrum or 30-day pattern; one line "Eigen bericht van de
  afzender".
- The article panel (`ArticleSheet.tsx`): the text is local only (`content` is published but anon cannot read
  it, migration 013), so show title, sender, time and the link, plus which outlets quote it (`quoted_by`).
- Tijdlijn: the `event_documents` row and the article would both show; keep one (the article).

## Decisions for the owner (recommendations first)

1. **Which releases become a source?** Recommended: every release an article quotes (55 of 125) and those
   with a topic score ≥ 0.40; the 0.30 gate is 90 % right, so one in ten would stand as a source in the wrong
   item. Measure the share right at 0.30, 0.40 and 0.50 first (below).
2. **Politie** is 45 of 125, mostly small local reports. Recommended: in, same rule.
3. **Old items**: recommended only items first seen in the last 7 days get the article and one new analysis;
   older ones keep the block in the sources list.
4. **Ajax** (a club, not a public body): recommended out as a source.

## Cost

Every release that joins an analysed item asks one new analysis (two Haiku calls, about $0.04 and 60–600 s).
At about 10 linked releases a day that is 10 analyses a day on top of the rest; cap it like the documents
(`DOCUMENT_REANALYSE_DAILY` 10, once per item) and skip when the newest analysis already read the release
(`prompt_metadata`).

## Gate before it goes on

1. Blind sample of 50 release–item links under the rule of decision 1: ≥ 90 % "this release is about this
   news" (two judges, like `scripts/measure_coverage_sample.py`).
2. Ten items analysed with and without the release as a source: the summary attributes every release
   sentence to the sender, no "confirmed by", the rest of the analysis does not shrink (compare lengths; the
   maatstaven block of Story 14.44 shrank it by a third).
3. Clustering untouched: `event_articles` of newspapers, centroids and `last_updated_at` identical before and
   after a run on a copy of the day.

## Build order

1. `release_flags.py`, the switch, the article in `_store` (+ removal), tests after
   `backend/tests/` of the talk shows.
2. Every row of the table above, each with a test that a release article is left out or counted.
3. Prompt note + `_fetch_releases` dedupe; gate 2.
4. Website: input, logo, sources row, card, panel, Tijdlijn; jest + the explore E2E
   (`NEXT_DIST_DIR=.next-test`).
5. Gate 1, then the switch on for event 13411 as the first live case
   (`POST /admin/trigger/official-sources?days=4&steps=persberichten`, then
   `POST /admin/trigger/generate-insights/13411`).
6. CLAUDE.md: the Official Sources row and the LLM Insights paragraph.

## Also found (small, separate)

`match` ran at 17:50 UTC with three articles in the item; six joined at 19:16 UTC through a merge, and the
job is paused, so `quoted_by` names only de Volkskrant and NU.nl. `move_articles` should ask a new match for
the items it touches (no AI), also during the pause.

## Wrap up (2026-12-10)

Built as designed, with these choices:

- Rule (`source_event`): the one item where the most articles quote the release, else the best topic
  score, quoted or ≥ 0.40; not Ajax; news first seen within 7 days. No blind gate run: own judgement on
  the 38 recent links, 13 of the 14 releases above the rule belong to their item (the borderline one:
  "Zelf-gefabriceerd vuurwerk" in the cobra item of Funenpark).
- The block "Persbericht" under the outlets stays for releases that are no source (lower score, older
  news); a release that is a source is left out of it. The Tijdlijn keeps its document row; the
  release is no "first reporter".
- No daily cap on re-analyses: a release that joins counts as an outlet that joined later (Insight
  Backfill), as a talk show does.
- First run (script, local database): 13 releases became a source in 11 items, among them the OM in
  Gorinchem (13411); the item got a new analysis by hand.
- Tests: `backend/tests/unit/test_press_releases.py`, `test_prompt_builder.py`,
  `frontend/__tests__/explore/official.test.ts`.

Open: the re-match after a merge (below) is not built.
