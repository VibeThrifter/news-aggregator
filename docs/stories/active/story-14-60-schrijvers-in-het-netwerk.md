# Story 14.60: Schrijvers in het netwerk

Status: built 2026-12-15 (backend, brief and website), live on the backend since that evening, backfill
run. 2026-12-16 (owner: "doe maar allemaal"): the writers past five a day go after the other names, the
scout's brake is raised for the time being, committed 6ad939f. The gate "the agent" ran that morning:
no wrong person, 3 of 5 handled right, 2 of 5 (de Volkskrant, AD) nothing found behind DPG's privacy
gate (see Wrap up).
Owner 2026-12-15, about a NOS article by "Boris van der Spek,
correspondent Mexico en Midden-Amerika" and "Victoria Lamers Bocaranda, redacteur Online": "is het
interessant om voor achter het nieuws ook journalisten erin te zetten (connected met propagandamodel) …
die het artikel hebben geschreven?", "ik … wil het propaganda netwerk gewoon zo compleet mogelijk in kaart
hebben", "als ze nog niet in propagandamodel staan, laat agent ze dus opzoeken en toevoegen aan
propagandamodel.. wat eveneens met andere figuren van belang wordt gedaan", and on finding the right
person: "bij zoeken kan je de krant erbij vermelden", "dit is geen wikipedia zoeking maar een propaganda
model zoeking". Then: "schrijf uit en bouw met opus".

The owner decided: the writers of the articles go to the propaganda model through the agent that already
researches the other names of the news, with the outlet named in the target. Every other default below is
mine.

## What it is

The writer of an article (the name line: name, function, outlet) becomes a research target of "Wie is
dit?" (Epic 12) like every other figure of importance. The agent `nieuws-scout` of the propaganda model
looks the person up, with the outlet and the function in the target, and submits who it is, the place at
the outlet and the other ties it can source. Nothing new is invented for this: same queue, same budgets,
same automatic assessment in the propaganda model.

## Where we are (measured 2026-12-15, local database)

- **The writer is hardly read.** `source_metadata.author` is filled from the feed only. Last 30 days: AD
  248 of 248, GeenStijl 74 of 74, De Telegraaf 148 of 311; NOS 0 of 200, and nothing for RTL Nieuws,
  NU.nl, de Volkskrant, Trouw, Het Parool, De Dagelijkse Standaard, NieuwRechts. Of the 430 different
  feed authors a part is a desk ("Binnenlandredactie", "onze Telesportredactie", "Onze parlementaire
  redactie").
- **NOS.** Until April 2026 the stored text held the name line in about 1 of 10 articles (126 of 2,370
  texts, 62 writers: "Pomme Rademaker / redacteur Economie"). Since October: 0 of 796. The page of an
  article without a personal name line says `author: {"@type": "Organization", "name": "NOS Nieuws"}`
  in its JSON-LD; where the page keeps a personal name line is not looked up yet.
- **Other pages (one page each, 2026-12-15).** NRC: JSON-LD `author` is a list of persons with the
  address of their author page (two writers on one article). Nederlands Dagblad: the page data names
  the author. GeenStijl: a pen name ("Zorro"). De Dagelijkse Standaard: "Redactie Dagelijkse
  Standaard" as an organisation. Not seen: the DPG titles, NU.nl and RTL (a fetch without the source's
  profile gets the privacy gate), De Telegraaf (403 on a plain fetch).
- **Entity Research takes names from `event_entities` only**, so a writer is a candidate only when the
  text itself names him. The role reader already knows the NOS name line (`cue_from_byline` in
  `backend/app/services/entity_research/roles.py`, weight `W_BYLINE`), and a journalist has the base
  priority of a politician (`BASE_PRIORITY[JOURNALIST]` 100). One NOS writer stands in the table that
  way ("Roeland Müller, verslaggever Economie (NOS)", status nieuw).
- **Journalists in `entity_research`: 246.** 168 nieuw (122 with decision research, whose newest news is
  of 18 November or older: the news is paused since 2026-11-19 and only news of the last
  `ENTITY_RESEARCH_LOOKBACK_DAYS` goes by itself), 22 klaar, 12 niets_gevonden, 11 niet_nodig, 33
  overgeslagen (22 by the agent: "Geen publieke rol gevonden", such as a programme maker of an
  entertainment programme).
- **The propaganda model**: 191 persons with a place in a newsroom, 131 of them with newsroom jobs only.
  Neither NOS writer of the owner's example is in it; it does hold "E.H. Lamers (wethouder Nijmegen)" and
  "M. van der Spek (wethouder Vijfheerenlanden)", so a link is never made on a surname.
- **The agent's brief already covers it** (`~/Workspace/propaganda-model/missies/nieuws_scout_brief.md`):
  journalists are in "Wie wel", the table has "Journalist ↔ medium: `mediaorganisatie → persoon`,
  `dienstverband`", and the sources are "colofon, auteurspagina of redactiepagina van het medium". It
  says nothing about a target that is the writer of the article.
- **The website** shows `form.author` as plain text in the article's line (kind · words · author,
  `frontend/lib/explore/texts.ts`), from `event_coverage`.

## Build

### 1. Read the writers of an article (no AI, no extra request)

- New `backend/app/ingestion/bylines.py`: `extract_authors(html, *, url, source_name, feed_author)` →
  a list of `{"name", "role", "url"}` (role = the function as the outlet gives it, url = the author page;
  both optional). Order of sources: the page's own data (JSON-LD `author` of the article's node: persons,
  `jobTitle`, `url`; an outlet's page data where it has no JSON-LD author, as for the Nederlands Dagblad),
  the outlet's name line in the page (NOS: name with the function under it), a meta author tag, the
  feed's author.
- A writer is a person, as the page gives it. Left out: the outlet's own name, a JSON-LD
  `Organization`, a desk ("redactie", "onze … redactie", "Binnenlandredactie", "Redactie Dagelijkse
  Standaard"), a press agency (ANP, Reuters, AFP, AP, Belga, DPA, Bloomberg) and anything longer than a
  name. Several writers are split ("A en B", "A, B", "door A"). A pen name or a single word ("Zorro")
  is kept as the writer for the website and is never a research target (the triage already holds a
  single name: "Alleen een voor- of achternaam").
- Called where the article's page is parsed during the ingest (the HTML is there; find the call of
  `parse_article_html`). Stored as `articles.source_metadata.authors`; `source_metadata.author` stays
  the first name, so everything that reads it keeps working. When the page gives nothing, the feed's
  author (cleaned by the same rules) is the list.
- Why NOS's name line left the stored text since October: find out, and read it from the page (not from
  the extracted text). An article with only "NOS Nieuws" has no writer.
- Per outlet check the real pages through the ingest's own fetch with the source's profile (DPG's privacy
  gate, the Playwright route): AD, de Volkskrant, Trouw, Het Parool, NU.nl, RTL Nieuws, De Telegraaf,
  NRC, Nederlands Dagblad, NOS first; the supplementary and regional readers get whatever the generic
  JSON-LD and meta rules give. An outlet whose page names nobody stays without.
- Stored articles: `scripts/backfill_authors.py`, modelled on `scripts/backfill_link_refs.py`: (a) from
  what is stored, free: the feed's author cleaned, and the NOS name line in old stored texts; (b) with
  `--refetch --days N` the pages of Dutch articles of the last N days again, with the source's crawl
  delay, a cap per outlet and a dry run. No LLM.
- `event_coverage.py` puts the writers with their function in the article's form (`authors`, next to
  `author`), so the website has them. Check that `event_coverage` is published with it and nothing else
  needs a migration (a new key in a JSON column needs none).

### 2. Writers as candidates of Entity Research

- **Not in `event_entities`.** A shared writer would tie news items together: related events and
  "Dichtbij dit nieuws" count a shared name, the topics of Onderwerpen a shared rare person, and the
  network of a news item shows every entity as a party of the news.
- `EntityResearchService._load_candidates` gets a second source: the writers (`source_metadata.authors`)
  of the Dutch articles of news items inside the lookback window, one candidate per person
  (`person:<slug>`), with the articles, outlets and events he wrote for. The candidate carries its role
  as a fact, no guess from the text: category journalist, label "<functie> (<outlet>)", or
  "schrijft voor <outlet>" without a function.
- An article that is an opinion piece (`source_metadata.opinion`, since 2026-12-12) names its writer as
  "schrijver van een opiniestuk in <outlet>", role category unknown until the agent says who it is: a
  guest writer is no journalist of the outlet.
- The same key as a name the news mentions (a journalist who is also in the news; a namesake): the role
  from the mentions stays, and the context gets a line that someone of that name also writes for
  <outlet>. The agent tells them apart (its brief: namesakes it cannot separate → `twijfel`).
- The target (`doel_payload`): `context.organisaties` holds the outlet, `context.rolzinnen` a line per
  article "<naam>, <functie>: schrijver van '<kop>' (<outlet>, <datum>)", `context.artikelen` the
  articles he wrote (at most 5, newest first), and a new `context.schrijver` = `{"medium", "functie",
  "auteurspagina", "artikelen": n, "opinie": bool}`. Check what `POST /api/nieuws/doelen` in the
  propaganda model's `server.py` accepts and stores of the context, and that the scout's round sees it.
- The rules stay those of every name: by itself only news of the last
  `ENTITY_RESEARCH_LOOKBACK_DAYS`, the newest first; who writes only sport or entertainment goes on
  request; already in the model with `ENTITY_RESEARCH_MIN_PM_RELATIONS` ties: not needed; the queue and
  the daily ceiling are unchanged. Prominence of a writer = the articles and news items he wrote.
- A link to a person already in the model is made only when that person has a tie with the same outlet
  (or the exact full name and role journalist), never on the name alone (`pm_coverage.py`).
- Look at what happens after `klaar`: a writer for whom the agent found only the place at the outlet has
  fewer ties than the minimum, and `enqueue` asks such a row again after
  `ENTITY_RESEARCH_COOLDOWN_DAYS`. A writer is asked again only when he wrote again since the last
  research and at least 90 days went by (newsrooms change; the redactieleiding targets use a quarter
  too).
- `TRIAGE_VERSION` goes up only if the rules for existing names change; they should not.

### 3. The agent's brief (propaganda model)

`~/Workspace/propaganda-model/missies/nieuws_scout_brief.md` (it has uncommitted changes of other work:
add, change nothing else, no commit; check whether `pm-base/` holds a copy that must follow). A short
block "Doel met `context.schrijver`":

- The person wrote the article(s) in the context. Whoever writes or reports for a news outlet has a
  public role in the media: this is never `overgeslagen` for "geen rol in het netwerk".
- Search with the outlet and the function ("Boris van der Spek NOS correspondent Mexico"), never the
  name alone; the author page or colofon of the outlet first.
- Submit the place at the outlet (`mediaorganisatie → persoon`, `dienstverband`, the function as the
  outlet gives it), with the article's name line or the author page as the source and the quote. A
  freelancer the outlet names as such: `personeel`/`mediaplatform` as the model already does it for
  freelancers and columnists (follow the precedents, step 2 of the brief).
- A regular column is a place (`mediaplatform`, as the brief says for columnists); one guest piece is no
  tie with the outlet: research the person in his own public role (professor, director, politician),
  and a private person who wrote a letter is `overgeslagen`.
- Then what the brief asks of every person: earlier and other employers, side jobs, board seats, a
  party or lobby function, a move between media and politics or communication; only what a source says
  by name, the limits on private matters unchanged.
- Namesakes: the outlet decides. A profile that does not name the outlet or the function is not him.

### 4. The website

- The article's line shows every writer with his function ("Boris van der Spek, correspondent Mexico en
  Midden-Amerika"), and the name can be tapped like every other name ("Wie is dit?": the person in the
  network when the model has him with a tie to this outlet, else the request to research him, as for
  other names). Reuse the components that do this for names in the text; no new kind of panel.
- "Wie zit erachter?": a writer of this news' articles counts as a person with a place in his outlet.
  The rule of Story 14.25 stays: with only newsroom jobs he is not shown ("they bring the news"); with
  a tie outside the newsroom (an office, a board seat, a party or lobby function, money) he stands under
  his outlet the way a person with a place there stands now, with the source. If this needs a new
  design instead of the existing rows, leave it out and report: the owner decides on new pictures.
- No uppercase headings, no side drawers, no meta sentences (the owner's style rules).

## Measure (gates)

- **Writers read right**: per main source 30 articles of the last weeks, the stored writers against the
  page (own judgement, the list of misses in the report): at least 95 % of the names right and whole, no
  desk, agency or outlet as a person. An outlet below the gate is switched off for this (a list in the
  module) and named in the report.
- **Candidates**: a dry run of the triage that lists the writer candidates of the last 30 days with
  role label, decision and priority (a script or the existing trigger with a dry run); how many a day
  the feeds would bring at the normal flow of news.
- **The agent**: after the backend restart (not part of the build), five writers through
  `POST /admin/trigger/entity-research/person:<slug>` (among them the two of the owner's example and one
  with a common name), then read what the scout submitted: the right person, the place at the outlet
  with its source. Gate: 5 of 5 the right person; a wrong person is a stop.

## Not in the build

- No register route for name lines (the owner chose the agent).
- Writers are no entities of a news item and no speakers; the analysis does not read them.
- No backend restart and no commit by the builder: other sessions share the tree and the backend.
- The news is paused (since 2026-11-19): new writers come in when it runs again; the backfill of the
  last days gives the first ones.

## Tests

- `backend/tests/` for `bylines.py` (JSON-LD person list, NOS name line, organisation and desk left
  out, several writers, pen name, the feed fallback) with small page fixtures, for the writer
  candidates (role label, opinion piece, same key as a mentioned name, the context of the target, the
  re-ask rule) and for the form in `event_coverage`.
- Frontend: the unit tests next to `texts.ts` for the writers' line.
- `black`/`ruff` with `--config pyproject.toml`, the frontend's lint and type check
  (`NEXT_DIST_DIR=.next-test` for a build: the owner's dev server uses `.next`).

## Wrap up (2026-12-15)

- **Built**: sections 1-4, by two Opus agents, read and tested afterwards (23 new backend tests, 13
  frontend tests; later 2 more for the fix below). Backend restarted with the code, still paused.
- **Backfill**: the pages of the last 45 days read again (`scripts/backfill_authors.py --refetch`,
  then the free run and old NOS texts): 1,463 of 4,497 articles of 45 days have writers. Per outlet,
  read / with a writer: AD 248/127, De Dagelijkse Standaard 300/76, De Telegraaf 189/50 (111 more
  got the bot check), GeenStijl 74/72, Het Parool 240/194, NOS 200/42 (+145 from old texts), NRC
  38/37, NU.nl 265/205, Nederlands Dagblad 14/13, NieuwRechts 136/104, RTL Nieuws 299/46, Trouw
  227/196, de Volkskrant 243/214. `event_coverage` recomputed for 45 days (899 items changed).
- **Gate writers read right**: the builder's own check, 423 pages of 14 outlets, no wrong person,
  every outlet 100 % (in sample: the rules were tuned on those pages; not blind).
- **Gate candidates**: 45 days give 610 writers: 386 research, 151 on request (117 only sport or
  entertainment), 66 also named in the news (counted before the fix below), 6 skipped (pen names
  of one word), 1 already in the model. On a day with news 110-200 people write; in the first days
  100-150 of them are new and 60-95 go to the queue by themselves. After the restart the automatic
  queue gave 8 of its first 10 free places to writers. No other name was waiting that day (the
  news is paused, and every name of the window that goes by itself was queued or done), so nothing
  was pushed out; with news coming in a writer does outrank a name (priority 85-105 against
  60-65 for the names that waited in the queue). See "Writers in turn" below.
- **Gate the agent: not run on 2026-12-15.** `nieuws-scout` made no round since 2026-12-11: its
  brake on the assessment backlog of the propaganda model held it (limit 150). Measured again on
  2026-12-16: 390 proposals wait, 386 of them made on 2026-12-11 (the register positions that were
  submitted in one go), not the scout's work; about 9 a day are decided (430 on 12-11, 390 now; the
  "50 a day" of the first report was wrong). The count looks 14 days back, so they leave it on
  2026-12-25 whatever happens. Owner 2026-12-16 ("doe maar allemaal", on raising the limit for a
  while): the limit is 550 for the time being (`agent_schedule.py` in the propaganda model and the
  scout's launchd file; only that agent was loaded again), back to 150 when the proposals of 12-11
  are decided or out of the count. The active hours stay: the scout starts at 08:00, and without a
  fresh measurement of the subscription it makes at most 6 rounds a day (the last measurement is
  of 12-11). Five writers wait as forced targets, first in its queue (`nieuws_doelen` 582 to
  586): Boris van der Spek and Victoria Lamers Bocaranda (NOS), Jeroen Visser (de Volkskrant, the
  common name), Sebastiaan Quekel (AD), Michael van der Galien (De Dagelijkse Standaard). Read what
  the scout submits for them when it runs again: 5 of 5 the right person, a wrong one is a stop.
- **Gate the agent: run on 2026-12-16** (rounds 1 and 2 of the scout, 08:50 and 09:06, 64 s and
  370 s; the five were its first targets). No wrong person. Per writer:
  - Boris van der Spek (NOS): new person #5506, NOS → him `dienstverband`, function "correspondent
    Mexico en Midden-Amerika", source the NOS article of 2026-04-28 with the name line from the
    page data (relation #9507). The LinkedIn follow-up found his profile with the NOS context (it
    gives the same function) and added `personeel` NRC, freelance, from 2024-02 (#9509). The stored
    profile reads shifted (function and organisation swapped in two rows), so that period may be
    the period of another row: the right person, the dates of #9509 not sure.
  - Victoria Lamers Bocaranda (NOS): new person #5507, NOS → her `dienstverband`, "redacteur
    Online", source the NOS article of 2025-12-06 (#9508). Nothing found outside the name line.
  - Michael van der Galien (De Dagelijkse Standaard): recognised as the person already in the
    model (#5086, relations 8923 and 8970); nothing new, so the target ends `niets_gevonden`.
  - Jeroen Visser (de Volkskrant) and Sebastiaan Quekel (AD): `niets_gevonden`. The scout's fetch
    of the author page and the articles got only DPG's privacy gate, so it could not check the
    name line word for word, and its web search gave nothing. Nothing submitted, no namesake.
  Read: the right person in 3 of 3 where the scout named one; the gate "5 of 5" is not met
  because of the 2 it could not read. Everything it submitted is `voorgesteld` and still goes
  through the pm's assessment. **Open: DPG.** The propaganda model has no code for DPG's privacy
  gate, so its source check probably meets the same wall. Of the 136 writers that go to research
  now, 69 write for a DPG title (de Volkskrant 26, Trouw 22, Het Parool 13, AD 8; NRC 36, De
  Telegraaf 10, NU.nl 9, NOS 4): until the pm can read those pages they end `niets_gevonden`, each
  costs part of a round, and such a writer is asked again only after 90 days with a new article.
  Not built, the owner decides: the pm reads DPG pages past the gate (the news app's fetcher
  does), or DPG writers wait until it can. The scout also logged that
  `linkedin_naar_model.py --persoon-rol` crashes (`/api/roles` gives a list); not repaired.
- **The outlet is not always the employer (owner 2026-12-16)**: "de zoeking carla van der wal het
  parool ging mis.. maar als je alleen carla van der wal zoekt krijg je wel [Verslaggever AD] … dus
  dit gaat fout met deze methode.. wellicht daarna nog een check welke de goeie is en of het
  kloppend lijkt". The app read two of her three pieces of the week in Het Parool (one the English
  translation of the other) and one in the AD, so the target said Het Parool; titles of one
  publisher share articles. The pm's LinkedIn search put the outlet behind the name, and LinkedIn
  looks for every word in the profile. Changed in the propaganda model: a search with the context
  that gives nothing is followed by one on the name alone, inside the same rate brake (both count;
  `zoek_met_terugval` in `tools/linkedin/extract.py`, results marked `zonder_context`), and the
  brief tells the scout to go on searching (the other outlets of the context, then the name alone)
  and then to check which candidate is the writer: a journalist's function, at the target's
  outlet, another outlet of the context or a title of the same publisher, the subject and the
  time; exactly one fits = the writer, with the place at the outlet the source names; more or
  none = `twijfel`. Where the outlet's pages cannot be read (DPG), the LinkedIn profile is the
  source (self-reported), and a refused search becomes `vervolg: linkedin` instead of
  `niets_gevonden`. Also repaired: `linkedin_naar_model.py --persoon-rol` crashed on the list
  `/api/roles` returns. Tests of the tool pass (no network).
- **A target that waits for LinkedIn never came back (found 2026-12-16)**: the scout wrote eleven
  targets since 18 November as `niets_gevonden` with `vervolg: linkedin` (the other sources gave
  nothing and the brake refused the search), and the pm handed back only `klaar` with that
  follow-up. They were mostly writers and columnists whose outlet's pages cannot be read (Marcia
  Luyten, Maarten van Gestel, Sophie van Leeuwen), so LinkedIn was their source. The pm now hands
  back both (`_VERVOLG_SQL` in its `server.py`, test 9d in `scripts/test_nieuws_doelen.py`), the
  brief says so, and of several waiting targets in a round the highest priority goes first.
- **The owner's case, run the same afternoon** ("agent draaien mag nu"; the scout had made its 6
  rounds of the day, the limit without a fresh measurement of the subscription, so two extra
  rounds were started by hand; the brake of 2 searches an hour stayed, the owner's choice). 14:11:
  the hour's searches were used, she waited. 14:45: the search with the outlet gave nothing, the
  tool searched the name alone, one candidate ("Verslaggever AD"), which fits the AD article of
  the target and the publisher Het Parool shares with it; the scout read the profile and proposed
  her place at the AD (pm person #5512, relation #9514, verslaggever since 2014-02, source her
  LinkedIn profile, self-reported). In the same round a second AD writer got his place from a page
  the scout could read (DPG Media's list of its editorial staff of 2024), so DPG writers are not
  all behind the wall. Jeroen Visser and Sebastiaan Quekel, who ended `niets_gevonden` in the
  morning, are sent again. Committed in the pm: 68c49e3 and d287009; its `server.py`, the test and
  `agent_schedule.py` hold this work inside older open work and are not committed there.
- **Found after the build, fixed**: a writer whom only his own outlet names in the text was handled
  as a name of the news. The text keeps the line a paper puts under a piece ("Jeroen Visser is
  verslaggever van de Volkskrant"), the signature under a live blog update and "onze verslaggever
  …"; without a role such a writer waited instead of going to the agent, and with one he went
  without `context.schrijver`. Now he is the writer when only outlets he writes for name him, as
  their journalist or without a role (`own_name_line` in `entity_research/writers.py`); named by
  another outlet or with another role, that role stays as before. Measured on 45 days: 132 writers
  are named only by their own outlet, 94 of them outside a piece with their stored name line, and
  every one read was the writer himself (own reading of the list, not blind).
- **Website, checked in a browser on the local site**: the AD card of the Krimbrug item gives the
  writers per article and Hans Nijenhuis opens as "Schreef voor AD"; De Telegraaf gives Valentijn
  Bartels; a NOS item gives "Robert Alting, redacteur Online"; "Wie zit erachter?" of the item on
  doctors and side effects shows Sander Compagner under De Andere Krant.
- **Writers in turn (2026-12-16)**: owner "doe maar allemaal" on a maximum per day for writers.
  `ENTITY_RESEARCH_DAILY_WRITERS` (5; the scout finished 13 to 20 targets a day on 9-11 December):
  that many writers a day keep their turn in the automatic queue; the others come after every
  other name and take only a place no other name asks for (`_writers_in_turn` in `service.py`), so
  the scout is not idle while only writers wait, as now during the pause (122 writers of the last
  7 days wait, no other name). A tapped writer keeps his turn. The number is my default, not the
  owner's. The status gives `writers_today` and `writers_first`. Two tests; live since the restart
  of 2026-12-16 00:16.
- **Open**: the backend links a writer on the exact name
  with a journalist's role without a tie to the outlet, the website only with the tie; thin evidence
  that only a writer brings is not sent to the evidence research; for a writer every office counts
  as a tie outside the newsroom. Found, not fixed: the parser's JSON-LD pattern misses the
  Nederlands Dagblad's escaped script type, and De Telegraaf's 45 kB check page passes
  `is_bot_check` (111 of 300 pages in the backfill).
