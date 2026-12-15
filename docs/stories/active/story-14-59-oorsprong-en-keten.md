# Story 14.59: Oorsprong en keten

Status: built 2026-12-15 (owner: "Bouw de story"), not committed; see "Story Wrap Up" at the end.
Gate A passed, gate B not run. Owner 2026-12-13, about the Rwanda item (11682): "wat is de bron
eigenlijk van dit nieuws.. hoe komen de kranten en het anp het te weten", "ik wil van elk nieuws de
oorsprong van het nieuws weten en daarna de keten van doorvertellen", "schrijf als story uit". The owner
decided nothing else: every default below is mine. Build with Opus. The example is worked out by hand in
the sketch of Story 14.47 (`story-14-47-schets.html`, strip "Van bron tot krant").

## What it is

- **Oorsprong**: who brought the news into the world and how (an announcement, a press conference, a
  post, a court session, a report, a medium's own research), as an article says it itself.
- **Keten**: the steps from that origin to every outlet, in time: who had it first, through which
  channel each outlet got it (press agency, press release, another medium, its own contact, anonymous
  sources) and who took it from whom.
- Every step says what it rests on, in one of three words:
  - **staat er**: a sentence of an article says it (shown with the sentence and its article);
  - **gemeten**: the same text, a quote that stands word for word in a release, a link, a time;
  - **afgeleid**: only the times point to it. The app states what it sees ("7 outlets binnen 6
    minuten") and never the reason ("embargo"), as `frontend/lib/explore/official.ts` already does.
- What happens outside the texts (an embargo, a spokesperson who calls beforehand, who leaked) stays
  unknown. The app then says "staat in geen artikel" and never guesses.

## Where we are

The pieces are there, spread over the page, and nothing says where the news starts:

- Tijdlijn (`frontend/lib/explore/chronology.ts`): first article per outlet with its delay, moments of
  the analysis, documents, talk shows, changed headlines, "tegelijk verschenen".
- Press releases (`press_releases.py`, `event_documents.details.quoted_by`): which article has which
  quotes word for word, and the time the release went online.
- Zelfde tekst (`copy_detection.py`, `event_articles.scoring_breakdown.copy`): agency copy and one
  article in several titles, with the agency when a text names it.
- Links (`source_metadata.links`, `link_refs`): the pages an article links to, other outlets too.
- The analysis: `timing_analysis.why_now` and per article `media_analysis[].sourcing_pattern`, both free
  text. The "via ANP" pills in the picture are parsed from the analysis's free text
  (`VIA` in `frontend/lib/explore/speakers.ts`), not measured.
- No-AI text readers to build on: `backend/app/nlp/voices.py` (who speaks, sentence splitting),
  `sponsored_research.py` (the same kind of reader, 144 lines), stored per article in
  `event_coverage.articles` (published, already read by the website).

Missing: the origin as a fact with its sentence; which medium an article names as its source; one
ordered chain.

## Measured (2026-12-15, no AI; scratch scripts, not in the repo)

News items first seen since 15 November: 1,989 with a Dutch text, 308 with two or more Dutch outlets,
132 with three or more. Rough patterns, not validated:

1. **Almost every bigger item carries a trace of where it comes from.** Of the 132 items with 3+
   outlets: a press agency is named in 57 %, the same text stands at more outlets in 49 %, an article
   names another medium as its source in 36 % (30 % a medium that is not in the item, 15 % one that
   is), anonymous sources in 17 %, a press conference in 14 %, a release is quoted word for word in
   8 %. Counting an outlet's own contact and a phrase such as "maakt bekend" in the first sentences
   too, 95 % has at least one trace. Over all 1,989 items: an agency 16 %, another medium 12 %.
2. **The first outlet is usually the agency.** In those 132 items the first article is De Dagelijkse
   Standaard's in 35, RTL Nieuws's in 30, the AD's in 18, De Telegraaf's in 12, NU.nl's in 11, the
   NOS's in 8. De Dagelijkse Standaard publishes the ANP wire at once (324 of its roughly 590
   articles carry the ANP's name). "Who was first" then shows the agency's time, not an outlet's find.
3. **How news comes out** (my own reading of the first sentences of two articles in 40 random items
   with 3+ outlets, not blind; the items are listed at the end): the party announces it itself in 18
   (a statement, release or decision 13, a post on Instagram 3, a press moment 2), a public event that
   reporters attend in 11 (court 4, sport 4, parliament 2, an election result), another medium had it
   first in 6 (a talk show, a news programme, a city broadcaster, a trade site, foreign magazines, a
   blog's own research), a book in 1, an incident in 4. In about three quarters (29) those first
   sentences already say how, or the event itself is the origin.
4. **Naming a medium is readable without AI.** Of 24 sentences in which a simple pattern found
   another medium, all 24 name it as the source of what the sentence says ("gaat in zijn plaats,
   meldt de NOS", "schrijft RTV Noord", "bevestigt aan De Telegraaf"). Seven point to older reporting
   ("meldde de NOS een paar maanden geleden"): background, no step of this news. One miss seen: "meldt
   stadszender AT5" (the name was not in my list). The patterns for the kind of origin are too coarse:
   the one for a statement or release ("maakt bekend", "laat weten", "in een verklaring") fires in
   77 % of the 132 items.
5. **A chain made by hand goes wrong.** Mine for item 11682 had three errors, found only when each
   step was checked against the database:
   - the press release "at 15:06" was UTC; it went online at 16:06. The analysis made the same error
     ("Het persbericht verscheen om 15:06"): the prompt gives times in UTC;
   - the first Dutch article (De Dagelijkse Standaard, 14:00) is no ANP text but its own piece that
     says "meldt de NOS" four times; the ANP text came at 16:13 (Trouw) and 16:15;
   - "the NOS had passages of the release before it was online": the NOS article is of 16:00, but the
     app fetched its text at 16:14, so the stored text may be later than 16:00.
   And the real first step stood in another item (11531): the evening before, the ANP reported on
   "ingewijden" that the summit would take place and wrote "Het 'terugkeercentrum' komt volgens
   meerdere media in Rwanda".

## The idea

- **The origin is one field of the factual analysis**, with the literal sentence it rests on. The
  backend checks without AI that the sentence stands in that article; else there is no origin.
- **The chain is put together without AI** from facts that are stored with their time: publication,
  release, same text, links, and (new) the medium, agency or anonymous source an article names.
- A step never comes from a guess. Three errors in one hand-made chain (point 5) are the reason.

Not chosen:
- **The origin from patterns alone**: they find phrases, not which one is the origin (point 4). The
  fallback if the origin field fails its gate, and then only for an unambiguous first sentence.
- **The model writes the chain**: it reads at most 16 articles, mixes up clock times (point 5) and
  gives no evidence per step. `sourcing_pattern` stays what it is.
- **A separate small call per item**: one more call for every analysis; the field rides in a call
  that runs anyway.
- **Keeping every version of an article's text** (to know what stood there at 16:00): every article
  fetched several times. The chain says "tekst zoals gelezen om 16:14" instead.

## Design

### 0. Clock times in the prompt (first, small)

`backend/app/llm/prompt_builder.py` writes times with `.isoformat()` in UTC (articles 999, the span
962–963, releases 1557, posts 1869). One helper gives Dutch time with its offset
(`astimezone(DUTCH_TIME)`, "2026-11-16T16:06+01:00"), so a time the model repeats is the clock time a
reader knows. Timelines hardly carry clock times (20 of 2,356 timeline moments since 15 November),
so this changes free text ("om 15:06") and everything this story adds.

### 1. What an article names as its source (no AI)

New `backend/app/nlp/sourcing.py`, pure functions in the style of `sponsored_research.py`, on the
sentences of `voices.split_sentences`. Per article at most six readings:

- `persbureau`: the dateline ("WENEN (ANP) -", "MADRID (ANP/AFP) -", "door ANP": the whole text is the
  agency's) or a mention ("zo vertellen betrokken diplomaten aan persbureau AFP");
- `medium`: another medium as the source of a statement. A verb or preposition of telling (meldt,
  schrijft, bericht, onthult, volgens, aldus, na berichtgeving van, bevestigt aan, zegt tegen, in
  gesprek met) with a medium's name. Names: `news_sources`, `talkshows.yaml`, `foreign_feeds.yaml`,
  `world_press.yaml`, the media in the propaganda model, and any capitalised name after a word for a
  medium ("stadszender AT5", "de website Spreekbuis", "het Duitse Bild"). "Meerdere media" and
  "Amerikaanse entertainmentbladen" count as a medium without a name;
- `eigen`: the same patterns with the article's own outlet ("zegt tegen NU.nl" in NU.nl, "deze krant",
  "onderzoek van", "in handen van", "Woo-verzoek"): the outlet asked or found it itself;
- `anoniem`: "ingewijden", "bronnen rond/bij/in", "Haagse bronnen", "anonieme bron".

Each reading keeps the name, the sentence (300 characters), its place, and `eerder` when the sentence
points back ("in juni", "een paar maanden geleden", "eerder", "destijds") or its link (`link_refs`)
goes to a page of more than two days before the item's first article.

Stored in `event_coverage.articles[<id>].via` by `EventCoverageService` (it builds that form
already): no migration, published as it is. Tests (`backend/tests/unit/test_sourcing.py`) with the
real sentences of the measurement: the ones quoted above, "Dat heeft zijn dochter bevestigd aan het
ANP na berichtgeving van de website Spreekbuis", "Volgens People hebben bronnen bevestigd …", and as
no source "Hij werkt bij de NOS" and "presentator van Nieuwsuur".

### 2. The origin (one field of the factual analysis)

- Prompt block `backend/app/llm/templates/origin_block.txt`, added by the builder while the switch is on
  (like the standards block; the prompt in the database does not change). Draft:

  > Geef in "oorsprong" hoe dit nieuws naar buiten is gekomen, zoals de artikelen het zelf zeggen.
  > "wie": wie het naar buiten bracht, zoals het artikel die noemt. "hoe": één van aankondiging,
  > persconferentie, persbericht, bericht op sociale media, zitting of uitspraak, debat of stemming,
  > rapport of cijfers, eigen onderzoek van een medium, uitzending of interview, openbare gebeurtenis,
  > anonieme bronnen. "zin": de zin uit een artikel waarin dat staat, letterlijk. "article_url": het
  > adres van dat artikel. "eerder_bij": zegt een artikel dat een ander medium het nieuws al eerder
  > bracht, de naam van dat medium zoals het er staat; anders null. Staat in geen artikel hoe het
  > nieuws naar buiten kwam: null. Raad niet en leid niets af uit tijdstippen.

- Schema: `oorsprong` in the factual payload (`backend/app/llm/schemas.py`, next to `zoektermen`), with
  a validator that turns anything odd into null. It never fails an analysis.
- Check without AI, before the upsert (`backend/app/llm/origin.py`, pure): the article with that address
  is in the item; `anchor()` of `findings_memory.py` finds the sentence in its text with at least 80 %
  of its words, and the stored sentence is the article's own; `hoe` is in the list; `wie` may be empty
  only for "openbare gebeurtenis". Else no origin, with the reason in `prompt_metadata.origin_rejected`.
- Stored in a new column `llm_insights.origin` (jsonb; next free migration, 042 today, on both
  databases; the publisher sends it once Supabase has it). `frontend/lib/api.ts` selects it; check
  that `llm_insight_history` keeps it with the other findings.
- Switch `origin_in_analysis` (`settings_registry.py`, group analyse, cost tokens, default off).

### 3. The chain (website, pure, no AI)

New `frontend/lib/explore/chain.ts`, like `chronology.ts`: `buildChain(input)` returns the steps in
order, each with its time, its outlets and its evidence.

| Step | From | Evidence |
| --- | --- | --- |
| oorsprong | `insight.origin` | staat er |
| eerder | an earlier item of the story (`input.story`), `origin.eerder_bij`, a `medium` reading without a name | staat er |
| buitenland eerst | foreign articles with a real time before the first Dutch one | gemeten |
| eerst in Nederland | the first Dutch article and what it names | gemeten |
| persbericht | the release's time and who quotes it | gemeten |
| tegelijk | 3+ outlets, each within 3 minutes of the one before, 15 minutes in all | afgeleid |
| persbureau | the earliest article of a same-text group or with a dateline, the outlets that carry it, how many more agency texts follow | gemeten |
| doorverteld | article B names medium A (not `eerder`): A in the item, or "niet in dit nieuws" | staat er |
| eigen navraag | `eigen` readings | staat er |
| anonieme bronnen | `anoniem` readings | staat er |

- A statement about a text holds for the text as the app read it. "Had it before the release was
  online" is said only when the article's `fetched_at` lies before the release's time (add `fetched_at`
  to the article select); else the step only lists who quotes it.
- `intake(outlet)`: the strongest thing known about one outlet, in this order: agency text (60 % or
  more the same), a quoted release, a named medium, its own contact, anonymous sources. Nothing known:
  nothing shown.
- Tests (`frontend/__tests__/chain.test.ts`) on a fixture of item 11682 with the steps as the sketch has
  them after the correction: ANP via ingewijden (15 November 22:00, another item), five foreign outlets
  07:00–13:14, De Dagelijkse Standaard 14:00 naming the NOS, seven outlets 16:00–16:06, the release
  16:06 quoted by the NOS, the ANP text 16:13 at Trouw and De Dagelijkse Standaard, ingewijden at the
  AD and Het Parool, GeenStijl 17:30 with the NOS link as `eerder`, Trouw 20:08 naming persbureau AFP,
  NU.nl's own contact ("zegt tegen NU.nl").

### 4. On the page

- **Under the title** of every news item (`ExploreHeader.tsx`), one line: "Oorsprong: vijf regeringen en
  Rwanda, persconferentie in Wenen · eerst in Nederland: De Dagelijkse Standaard 14:00, via de NOS".
  Without an origin: only "Eerst bij …". Without a chain: nothing. A tap opens the Tijdlijn at the
  strip.
- **Tijdlijn** (`TijdlijnTab.tsx`): on top the strip "Van bron tot krant", built like "Dit verhaal"
  (`StoryStrip.tsx`): one step per card with time, what it is and the outlets; an inferred step has a
  dashed edge. A tap lights the step's outlets in the picture and shows the evidence under the strip:
  the sentence with a link to its article, "95 % dezelfde tekst", or the times.
- **Wie zegt wat?**: the "via" pill of an outlet comes from `intake` (measured) when the item has
  readings, else from the old parse.
- **Alle bronnen en artikelen**: per article a pill "noemt de NOS" next to the pills for the same text
  and the press release.
- **De kring** (Story 14.47, not built): its layer Herkomst is this chain.
- The origin is chosen by the analysis: the AI line of the page stays, and the origin always shows
  its sentence and article.
- Switch `source_chain` (group nieuwsitems, cost gratis, default on once gate A passes): off hides the
  strip and the line.

### 5. Later, the owner's choice

- **Per outlet over 30 days** (`outlet_patterns`, outlet card): which share of its articles is agency
  text, names another medium, has its own contact. It answers "waar haalt deze krant zijn nieuws
  vandaan" and takes up the ANP shares measured on 2026-12-10.
- **A medium that is named but not read** ("meldt stadszender AT5", Spreekbuis): a count per name
  shows which sources the app misses most.

## Gates

A. **The reader** (before the strip shows `doorverteld`, `eigen navraag` and `anonieme bronnen`):
   `scripts/measure_sourcing.py` draws 120 readings; two blind judges rate "names this medium, agency
   or anonymous source as the source of what the sentence says" and "this news or earlier". Gate: 90 %
   on both. Reported, not a gate: of 40 articles the judges read in full, the share of such sentences
   the reader found.
B. **The origin** (before the switch goes on): `scripts/measure_origin.py` on the 40 items below plus
   20 with two outlets, each analysed three times on the same day (with the block, and twice without).
   - The rest keeps its size: words of the summary, timeline items, angles and contradictions within
     the spread of the two control runs; the slowest call under 300 s.
   - Two blind judges rate every origin that passed the check: who and how are right according to the
     articles. Gate: 90 %. Reported: the share of items that get an origin, and how it compares with
     my reading below.

Below a gate: narrow the patterns (A), or drop the field and try the fallback (B). The numbers go to
the owner before anything is switched on.

## Decisions for the owner (recommendations first)

1. The origin through the analysis as one checked field (recommended), or only what patterns find.
2. The line under the title of every news item (recommended), or the chain only in the Tijdlijn.
3. The name "Van bron tot krant" (recommended, as in the sketch), or "Hoe kwam dit in het nieuws?".
4. Inferred steps shown as what is seen, without the word embargo (recommended), or not shown.
5. The 30-day view per outlet: after gate A (recommended), or not.

## Cost

- The reader, the chain and the page: no tokens.
- The origin: about 150 prompt and 100 output tokens in a call that runs anyway, under 2 % of an
  analysis ($0.0195); no extra call.
- The gates: 180 factual calls (about $1 by the CLI's count) and two blind judges for about 60 origins,
  120 readings and 40 articles.

## Build order

1. Dutch clock times in the prompt, with a test.
2. `sourcing.py` with its tests, `via` in `event_coverage.articles`, `measure_sourcing.py`, gate A.
3. `chain.ts` with the fixture and tests; the strip in the Tijdlijn; the pills. This part ships
   without AI: a chain without an origin already says who was first and through whom.
4. The origin: schema, block, check, migration, switch off; `measure_origin.py`, gate B, report.
5. The line under the title; earlier steps from the story; CLAUDE.md.
6. Optional: the 30-day view per outlet.

## Also found

- The Rwanda news stands in two items (11682 and 12161) and its run-up in a third (11531). They are
  from before the story layer (2026-12-08) and have no `story_id`, so the chain of an old item misses
  its earlier steps.
- `togetherClusters` (two minutes from the first of a group) makes two groups of three of the seven
  outlets of 16:00–16:06 and leaves out the AD.
- RTL Nieuws's article on the CBS figures about data centres carries 06:27, three minutes before
  the release and the other outlets (06:30, item 12538). The chain would show it.

## The 40 items read by hand

Announcement by the party itself: 11682, 12161, 13203, 11728, 11432, 11766, 12253, 12535, 12670, 13006,
12538, 13363, 12436 (statement, release or decision); 11969, 13361, 11418 (Instagram); 11428, 11562
(press moment). A public event: 12673, 12967, 12262, 13254 (court); 11405, 13349, 11740, 11424 (sport);
13244, 13258 (parliament); 12540 (election result). Another medium first: 12895 (talk show Eva), 12503
(AT5), 11491 (a politician's statement, taken from the NOS and Nieuwsuur), 12946 (Spreekbuis, then
the ANP), 12532 (People and TMZ), 11674 (GeenStijl's own research). A book: 12089 (memoirs). An
incident: 11517, 12227, 12530, 12966.

## Story Wrap Up (2026-12-15)

Built in the build order, steps 1 to 5; step 6 (the 30-day view per outlet) is not built.

1. **Clock times**: `dutch_clock` in `prompt_builder.py`; the period, the article times, releases and posts
   in the prompt are Dutch time with offset ("2026-11-16T16:06+01:00").
2. **The reader** (`backend/app/nlp/sourcing.py`, 12 tests), hooked into `build_coverage`: per article
   `via` in `event_coverage.articles`. Gate A (`scripts/measure_sourcing.py`, two blind judges, Sonnet and
   Opus agents):
   - round 1 (120 readings): 80 % and 85 % right. Wrong were mostly "eigen" (an outlet naming its own
     older article: "schreef Het Parool eerder") and "naar verluidt" as anonymous source;
   - after narrowing those rules, a fresh sample (seed 2026, round 2): 115/120 right for both judges
     (95.8 %), now/earlier agrees 95.7 % and 93.0 %. Gate passed;
   - recall, reported: the reader finds 51-53 % of the sources the judges list in 40 whole articles.
     Missed: a medium named only as the subject of the sentence ("In een aflevering van Zembla kwam
     aan het licht" is now read; "reageerde tegen de NOS" too), media in a list ("de Volkskrant bracht
     eerder in verband"), podcasts and programmes by title ("Kapper van de Sterren").
   On all news since 15 November: 74 % of the items with three or more outlets have a reading
   (agency 53 %, another medium 44 %, own contact 13 %, anonymous 13 %).
3. **The chain** (`frontend/lib/explore/chain.ts`, 9 tests on a fixture of item 11682,
   `frontend/__tests__/explore/fixtures/rwanda-11682.json`): steps, `intake`, `articleVia`, `originLine`.
   On the page: "Van bron tot krant" on top of the Tijdlijn (`ChainStrip.tsx`), the line under the title
   (`ExploreHeader.tsx`), pills per article (`SourcesRow.tsx`), the "via" pills of the picture from `intake`
   when the item has readings (`figure.ts`). `fetched_at` is loaded with the articles.
4. **The origin**: `FactualPayload.oorsprong` (and `FactualPayloadNoOrigin` while the switch is off, so the
   model does not see the field), `templates/origin_block.txt`, `backend/app/llm/origin.py` (check, 5
   tests), `InsightService.origin_for`, column `llm_insights.origin` (migration 042, run on the local
   database and on Supabase), switch `origin_in_analysis` (Beheer, Analyse, off). One trial call on
   11682 (Haiku, 179 s): "de regeringen van Nederland, Duitsland, Denemarken, Oostenrijk en Griekenland,
   persconferentie", with Trouw's sentence "De landen kondigden de plannen maandag aan tijdens een
   gezamenlijke persconferentie in Wenen."; kept by the check.
5. **CLAUDE.md** paragraph "Oorsprong en keten".

Not built or changed from the design:
- The switch `source_chain` for the website: a switch in Beheer does not reach the website (it reads
  Supabase only); the chain shows only stored facts and needs no switch. The origin has its switch.
- Gate B is not run: 180 factual calls on Haiku (about 3 hours at two calls at a time, about $1 by the
  CLI's count) while the news is paused to save tokens. Run it with `scripts/measure_origin.py items`,
  `run`, `report`; then two blind judges on `data/origin-measure/judge.json`.
- The 30-day view per outlet (step 6).

For the owner: the backend runs the old code until it restarts (the coverage of new analyses gets `via`
only after that), and nothing is committed. The coverage of the last 45 days was recomputed without the
backend on 2026-12-15 (`EventCoverageService.refresh_recent(45)`: 1,066 rows written, 14 of empty items
removed as the daily job does); the publisher sent them, and 593 items in Supabase have readings. Seen on
the page of 11682 (dev server, phone width): the line "Eerst in Nederland bij De Dagelijkse Standaard,
14:00" and nine steps, from the foreign press at 07:00 to persbureau AFP at 22:55.

