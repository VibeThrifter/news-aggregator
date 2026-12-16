# Claude Code Guide - News Aggregator Project

This document provides Claude Code with essential context and guidelines for working on the 360° News Aggregator project.

## Rules
- Never commit without asking
- Frontend build warnings about `<img>` vs `<Image>` are expected and NOT errors - the build succeeds despite these warnings
- Local working database (owner 2026-10-13, Story INFRA-2; Supabase stopped the project for egress: 20 GB of 5.5 GB, all from the backend reading Supabase): the backend works on a local Postgres 17 (`DATABASE_URL`) with everything. Supabase (`SUPABASE_DATABASE_URL`) only holds what the website shows; the backend publishes changed rows there every 10 s (`backend/app/services/publish_service.py`; writing costs no egress, reading does). The backend never reads Supabase, except what the website writes there: `voice_searches` (it listens: `LISTEN voice_search`), `access_codes`, `shared_entries*` and the research requests (pulled per cycle, `website_requests.py`). A table the website reads goes in `PUBLISHED_TABLES`, a column it does not show in its `skip`; run every migration on both databases (a column Supabase lacks is left out until it is there). Setup and steps: `scripts/local_db.py`, `docs/stories/active/INFRA-2-lokale-werkdatabase.md`. The local Postgres 17 is conda-forge (micromamba, no sudo): binaries `~/.local/share/news-aggregator/postgres17/bin`, data `~/.local/share/news-aggregator/pg17-data`, LaunchAgent `nl.newsaggregator.postgres17`; connect on `127.0.0.1`, never `localhost` (a sleeping Mac cannot look it up). The website's own tables exist only in Supabase: a psql/script write to them uses `SUPABASE_DATABASE_URL`, never `DATABASE_URL`. Daily `pg_dump` of the local database (job Local Database Backup, `data/local-db/backups/`)
- Supabase storage (owner's rule 2026-10-07): Supabase keeps what the app shows; working data goes once nothing reads it, and never at the cost of accuracy. Event Maintenance clears every day the embedding + tf-idf of articles that are only in archived events (new articles are matched against event centroids, which stay) and raw LLM responses older than 7 days (`STORAGE_PRUNE_ENABLED`, `RAW_LLM_RESPONSE_RETENTION_DAYS`). `normalized_tokens` is not stored; centroids are stored with 6 decimals (`round_centroid`). The full article text stays in Supabase (search), but anon cannot read it (migration 013); `normalized_text`, vectors, centroids and raw LLM responses are only local (INFRA-2). Images are not in Supabase, only links (`image_url`), which stay. Measure before cutting: check that a change leaves clustering, related events and search unchanged. Since 2026-12-06 (owner: Supabase was at 477 of 500 MB, "oude artikelen van de bouwfase hoeven niet bewaard"), Supabase holds only recent news: an item, its articles and everything of it are published while it is active, first seen within `PUBLISH_WINDOW_DAYS` (45), has a reader's row in Supabase (voice search, shared entry, bias request: they cascade with it), or is in a topic of Onderwerpen (Story 14.55, owner 2026-12-09: the topic page links to its items; about 440 items); older news is removed there by the publisher's hourly sweep (`_sweep_window` in `publish_service.py`) and stays in the local database, so a wider window brings it back. After a big removal, `VACUUM (FULL)` the tables in Supabase: the size it counts only shrinks then (477 → 82 MB)
- Supabase security (2026-10-07, migration 014): the public anon key (in every browser) only reads. Writes go through the backend (postgres) or a SECURITY DEFINER function; `llm_config` is backend only (`/admin/llm-config`). Every table in `public` has RLS on: a new table enables it in its migration, adds a read policy only for what the frontend shows, and never grants anon/authenticated INSERT, UPDATE or DELETE. New tables get only SELECT for anon by default

## 📋 Project Overview

A proof-of-concept news aggregation system that demonstrates pluralistic news consumption through:
- **Multi-source ingestion** (NOS, NU.nl RSS feeds)
- **Event detection** using hybrid ML approach (embeddings + TF-IDF + entities)
- **Bias analysis** with LLM-powered insights
- **Interactive web interface** for exploring news events and viewpoints

## 📚 Essential Documentation

Always consult these canonical documents before starting any task:

| Document | Purpose | When to Reference |
| -------- | ------- | ---------------- |
| `docs/PRD.md` | Product scope, features, success metrics | Planning & feature decisions |
| `docs/architecture.md` | Tech stack, patterns, project structure | Implementation & design |
| `docs/context-events.md` | Event detection algorithm specification | ML/NLP work |
| `docs/stories/stories.md` | **Authoritative backlog** with ready-to-execute stories | Primary task source |

## 🛠 Current Technical Setup

### Backend (Python 3.11)
- **Framework**: FastAPI with Uvicorn
- **Database**: local PostgreSQL 17 (working database) + Supabase PostgreSQL (what the website shows), SQLAlchemy ORM (asyncpg driver)
- **Dependencies**: venv + pip with `requirements.txt`
- **ML Stack**: PyTorch 2.2.2 + sentence-transformers 2.7.0 + hnswlib + spaCy (fully operational)
- **Testing**: pytest with coverage target ≥80%
- **Deployment**: Runs locally (heavy ML models), writes to cloud database

### Frontend (Next.js 14)
- **Framework**: Next.js App Router
- **Styling**: Tailwind CSS 3.4
- **Components**: React 18 with TypeScript
- **Data Access**: Direct Supabase queries via `@supabase/supabase-js`
- **Testing**: Playwright for E2E tests
- **Deployment**: Vercel (auto-deploys from GitHub)

### Deployment Architecture
- **Backend**: Runs locally (to avoid 512MB memory limits for ML models)
- **Database**: local PostgreSQL 17 with everything; Supabase PostgreSQL (free tier, 500MB, 5.5 GB egress/month) with what the website shows
- **Frontend**: Vercel (free tier, auto-deploys from GitHub)
- **Data Flow**: Backend works on the local database → publishes changed rows to Supabase → Frontend reads from Supabase

### Development Tools
- **Build System**: Comprehensive Makefile with all dev targets
- **Linting**: ruff + black (Python), ESLint (JavaScript/TypeScript)
- **Environment**:
  - Backend: `.env` (DATABASE_URL = local Postgres, SUPABASE_DATABASE_URL, API keys)
  - Frontend: `frontend/.env.local` (Supabase credentials)
- **Utility scripts**: `/scripts/test_rss_feeds.py` voor snelle feedchecks; voeg nieuwe helpers in dezelfde map toe

## ⚙️ Quick Start Commands

```bash
# Setup everything
make setup              # Install both backend and frontend dependencies

# Development servers
make backend-dev        # Start backend on http://localhost:8000
make frontend-dev       # Start frontend on http://localhost:3000
make dev               # Start both servers

# Testing & Quality
make test              # Run backend tests
make lint              # Run linting for both backend and frontend
make validate          # Verify current setup is working

# Utilities
make help              # Show all available commands
make clean             # Clean up generated files
```

## 📝 Implementation Guidelines

### 1. Story-Driven Development
- **Primary source**: All tasks must originate from `docs/stories/stories.md`
- **Follow order**: Execute stories in sequence unless user reprioritizes
- **Complete checklists**: Each story has detailed subtask checkboxes to follow
- **Update status**: Mark subtasks as completed and fill in "Story Wrap Up" sections

### 2. Architecture Compliance
- **Module structure**: Follow the repository pattern and modular monolith layout
- **Path conventions**:
  - Backend: `backend/app/` (services, routers, models, core)
  - Frontend: `frontend/app/` and `frontend/components/`
  - Data: `data/` (exports, models, cache)
- **Provider abstraction**: Keep LLM clients, feed readers, vector indices behind adapters for easy swapping

### 3. Code Quality Standards
- **Python**: PEP 8 + type hints, ruff + black formatting, pytest coverage ≥80%
- **TypeScript**: Strict mode + ESLint/Prettier, Playwright for E2E tests
- **Logging**: Structured logging with structlog and correlation IDs
- **Error handling**: Consistent error response format per architecture

### 4. Testing Requirements
- **Unit tests**: For all business logic and services
- **Integration tests**: For API endpoints and database operations
- **E2E tests**: For critical user workflows
- **Coverage**: Maintain ≥80% coverage target
- **CI**: Ensure GitHub Actions stay green

## 🔧 Development Workflow

### Starting a Story
1. **Read the story** completely in `docs/stories/stories.md`
2. **Review references** in PRD, architecture, and context documents
3. **Check prerequisites** (dependencies, previous stories)
4. **Plan implementation** following the story's subtask checklist

### During Implementation
1. **Create branches** for significant features
2. **Follow TDD** where appropriate (write tests first)
3. **Test frequently** using `make validate`, `make test`, `make lint`
4. **Update documentation** when stories require it
5. **Respect module boundaries** defined in architecture

### Completing a Story
1. **Verify acceptance criteria** are all satisfied
2. **Run full test suite** (`make test`, `make lint`)
3. **Update story status** (mark subtasks complete, fill wrap-up section)
4. **Report to user** with story ID, completed ACs, test outcomes
5. **Note manual steps** user must perform (API keys, etc.)

## 🚨 Important Notes

### Current Status
- **Backend**: Fully functional with Python 3.11 + venv, runs locally on a local PostgreSQL 17 and publishes to Supabase (INFRA-2)
- **Frontend**: Next.js 14 deployed on Vercel with light theme UI (Pluriformiteit)
- **Database**: local PostgreSQL 17 for the backend; Supabase PostgreSQL (cloud) for the website, direct queries via Supabase JS client
- **ML Features**: Fully operational - PyTorch embeddings, vector search (hnswlib), spaCy NER
- **LLM Classification**: Mistral-based semantic event type classification (replaced keyword matching)
- **Clustering Performance**: 32.0% clustering rate (2.16x improvement from 14.78% baseline)
- **Event assignment** (2026-10-08): the LLM judges every candidate that may be the same news (embedding ≥ 0.70 and
  tf-idf ≥ 0.20, or the same people and places, or two shared title words), not only high scores, and its verdict
  decides. Articles are assigned one at a time. When the LLM cannot judge (session limit), the article waits as an
  orphan (while its news is younger than 20 h) instead of starting an event. A failed classification leaves the type
  unknown (asked again in the catch-up), never "other". `backend/app/services/event_service.py` (`LLM_ASK_*`,
  `merge_split_events`)
  Since 2026-11-18 (the same news stood in two or three items): the LLM first says in one sentence what it sees
  and then gives its verdict (`VERDICT_FORMAT`; asked for the verdict alone, Haiku joined 24 of 50 pairs on the same
  news, with the reason first 49), and an event is one piece of news: a later development or someone else's
  statement on another day is other news (with the old rule "continuation of the same story" it joined 12 of 31
  look-alikes, now 3). Three shared title words also bring the LLM in, and an item that holds such a headline of
  the last 48 h is a candidate even when the embeddings do not bring it up (a short or wrong text, a busy story;
  `LLM_ASK_TITLE_WORDS_ALONE`, `_title_candidates`). The LLM sees the articles of an item whose headlines say what
  the new one says. Measure again on labelled pairs before changing the prompt or the model
  Since 2026-11-19 every event service and Event Maintenance use one vector index and assign one article at a
  time through its lock (`shared_vector_index` in `backend/app/services/vector_index.py`): after a poll that timed
  out two event services were alive, each with its own copy of the index, and an item one started was no
  candidate for the other. Never give a service its own `VectorIndexService()` outside tests.
  The LLM sees at most `EVENT_LLM_TOP_N` items (4 in `.env` since 2026-12-08, 2 before: in 50 of 221 verdicts a
  candidate stayed out of view, and the right item was once the third); when more may be the same news the rest
  is logged (`llm_candidates_left_out`)
  Since 2026-12-08 (Story 14.54, owner: "bouw alles"; the attacks on the Krimbrug of 16-19 November stood in 17
  items): an item is one occurrence with everything the outlets publish about it in the day or two around it
  (the run-up, how it went on and ended, reactions, analysis), and a new occurrence in the same affair (the next
  attack, a new claim or decision) is a new item that follows the earlier one. The prompt is built from a rule
  set (`AssignmentRules`; `RULES_V3` is live, `RULES_V1` is the old rule, kept to compare; `assignment_prompt`),
  shows the time of the article and of every candidate, and the answer has three lines: REASON, VERDICT, FOLLOWS.
  On 220 labelled cases (Haiku, 4 candidates): the same news together 93-96 % (old rule 77.5 %), nothing joined
  wrongly 94-96 % (96.6 %), FOLLOWS names the right earlier item in 84 % and the right story in 96 %. Two runs
  of one rule differ 3 points, so measure a new rule twice (`scripts/measure_event_assignment.py`; the cases
  hold article texts and are not in git: `data/event-assignment-measure/`). Weak spot: a conference or tournament
  of many days stays one item
  Since 2026-12-09 (the first live run of rule v3 put the same news in two items twice) two older hard rules that
  drop a candidate before the LLM sees it are narrower: the sports rule holds only for sports news and counts whole
  words (as letters anywhere, "ijs" in "bewijs" was skating and "par" in "partij" golf: Stichting Lira against Meta
  at NOS and NRC), and a crime article without a place is no reason to skip (it asked for half of all names in
  common: the arrests for vote fraud in Gorinchem). Places that differ only keep the scores from joining crime
  news (`place_mismatch`): the NER writes one place in many ways ("Zuid-Hollandse Gorinchem", "gemeente
  Gorinchem"), and that vote fraud stood in five items (`_sports_rule_applies`, `_detect_sport_category`).
  Parool's English translations (`/amsterdam-news/`, `skip_urls` in `source_profiles.yaml`) are not read: with
  no word in common with the Dutch article each started an item of its own (48 such items; the 18 still active
  were archived on 2026-12-09)
  The story (`events.story_id`, `follows_event_id`, `merged_into_event_id`, migration 033, published;
  `backend/app/services/event_stories.py`): a new item with FOLLOWS joins the story of the item it follows; an
  item that loses all its articles (`move_articles`, the second look) points to the item they went to, its page
  goes on to that item (`frontend/lib/merged-event.ts`) and what followed it follows that item. The event page
  shows "Dit verhaal" under the title (owner 2026-12-09: a horizontal strip, the story's items side by side
  on one time line with day and time, picture and title, this one marked and in the middle, swipe for more;
  `frontend/components/explore/StoryStrip.tsx`), the Tijdlijn takes the story's items, and the front page
  puts the items of one story on the same day in one card (`bundleStories` in `frontend/lib/front-page.ts`).
  `move_articles` also sets an item's description and title back to those of the earliest article it keeps when
  they came from one that left (`refresh_seed_text`)
  Dichtbij dit nieuws (2026-12-09, owner: "zodat de gebruiker door de hele situatie kan spitten"; not at the top,
  that distracts): at the foot of the event page the related events (`event_relations`) of the item and of every
  item of its story that are not in the story, those of the same days (±7) first, older ones behind "Eerder of
  later" (`frontend/lib/explore/nearby.ts`, `components/explore/NearbyNews.tsx`; a close text with one shared name
  or two names with a person, never country or theme alone; titles only). An item without articles (merged) is no
  related event (`is_candidate` in `related_events_service.py`): it took places in the top 12
  Tweede blik (on since 2026-12-09, `EVENT_SECOND_LOOK_ENABLED=true` in `.env`; it runs only while the news is not
  paused): the job Event Second Look judges once more, with the
  same rule, the items of 2 to 30 hours old with at most 3 Dutch newspaper articles, so what got split comes
  together (`EventService.second_look`, local table `event_second_looks`; it never starts an item). Dry run on
  17 November 12:00-20:00: 55 newspaper articles moved, 48 right, 2 borderline, 3 loosely tied, 2 wrong (91 %
  with the borderline ones, gate 90 %). That window was judged by the old bare verdict. On live news with rule
  v3 (2026-12-09, 40 calls, the newest third of the window): 23 newspaper articles moved, 21 right, 2 borderline,
  none wrong (91 % strict); it found four of that day's five splits, but it spreads articles over two items that
  are themselves the same news and never judges an item again once it holds more than 3 (Gorinchem stayed in two).
  The owner switched it on after that dry run. Every merge starts a new analysis
- **LLM Insights**: Auto-generation working with Mistral API, narrative summaries, frames, coverage gaps. The analysis reads at most 16 articles (`LLM_PROMPT_ARTICLE_CAP`, 8 until 2026-10-14; the newest of every outlet first) and every article's text up to 4,000 characters (`ARTICLE_TEXT_CHAR_LIMIT` in `backend/app/llm/prompt_builder.py`; until 2026-10-13 only the first three sentences, so later quotes and context counted as "missing"). The texts share the room of the cap (16 × 4,000): a news item with few or short articles reads its long ones up to 12,000 characters (`ARTICLE_TEXT_MAX_CHARS`, since 2026-11-17; one in four Dutch articles is longer than 4,000 and what stood after it was "missing" or "niet aan het woord"), and a text that is still cut says so ("Tekst (ingekort)"). The critical analysis says per authority whether the article lets it speak (`speaks` ja/nee; only then it is a speaker in "Wie zegt wat?"), never counts as omitted what happened after an article was published, and calls something missing only when no article has it. A fallacy is a reasoning that stands in the text: the outlet or a quoted speaker draws the conclusion and gives the reason, and the finding names both. A suggestion the model reads into the order or choice of facts is a frame, and naming someone's function or background is no ad hominem (owner 2026-12-09: a candidate senator's job at Dokters van de Wereld called "politiek relevant" stood as an ad hominem; on 6 such items the old prompt's finding went to the frames in all 6 and real fallacies stayed; against a same-day control on 6 items frames, claims and authorities kept their size, missing context was 39 against 46, too few to tell from chance; `scripts/measure_fallacy_rule.py`). A find of Zoek met AI (no text) counts with its digest; an article without text is left out instead of stopping the analysis. In crime and court news the summary puts together in one paragraph what the articles report about the suspect (age, residence, nationality, origin or status, description, record), per outlet and per source, and who gives which trait; never what no article gives, never "verzwijgt", nothing inferred from a name, "verdachte" until a verdict, no address (Story 14.45, 2026-11-25). The summary has two parts (owner 2026-12-02: "een pluriforme reconstructie uit alle bronnen", "een reconstructie van de gebeurtenis vs de meningen erover"): first the reconstruction of what happened from all sources, with every detail of the course of events that any source gives, also when only one has it (a talk show, a column, a foreign outlet: with that source and its reservation, "zou"), then under the fixed heading "Wie vindt wat?" the opinions (who, what they are, where it stood or was said) and the differences in emphasis between outlets; no verdict in the first part, no new fact in the second (point 7 of `prompt_factual`). Owner 2026-12-03: "hou het simpel … een stuk over alle feiten bij elkaar en geen detail overslaan en een ander stuk met de meningen": the reconstruction is as long as the facts ask (no cap on paragraphs; every name with its function, time, place, number and step from every article, and the background an article gives), so a summary is about 1,400 words; a sentence that made the model go through the articles a second time pushed calls to 592–596 s of the 600 s limit and is out (Story 14.48, `docs/stories/active/story-14-48-feit-en-mening.md`; the statements list and counting sources per fact are not built). A talk show piece gives the analysis its checked speakers ("Sprekers aan tafel"); another name that stands only in the piece's text may be a caption error and is written as what the person is (`TALKSHOW_NOTE`). Every article also gives the pages its text links to, public bodies first, so a claim with a linked Kamerstuk is not "zonder bron" (Story 14.30). Since 2026-12-10 (GeenStijl's "decennia oude traditie in de lokale Turkse gemeenschap" linked its own earlier piece, which rested on NRC, and the analysis wrote "geen link naar bronnen": the text came from the feed, whose links were dropped, and own-site links were left out) every link comes with the words it stands on and an own earlier article counts, marked "eigen eerder stuk" (`source_metadata.link_refs`, `extract_link_refs`/`fragment_link_refs` in `parser.py`; the feed readers of GeenStijl, INDEPEN and the magazines take them from the feed's HTML; an own link only when its words stand in the text, so "lees ook" blocks stay out; `links` stays the pages of other sites). The selected articles share 40 links (`PROMPT_LINKS_TOTAL`, at least `PROMPT_LINKS_PER_ARTICLE` 8 each) and the prompt says how many are not shown: with 8 of 18 the analysis wrote "er staat geen link bij deze bewering". Stored articles: `scripts/backfill_link_refs.py`. Eén stap doorklikken (switch `links_in_analysis` in Beheer, off): the backend reads at most 3 linked pages per item without AI (owner 2026-12-10: "niet te veel, het moet niet veel meer kosten"; measured with 6) and puts under the link the passage (350 characters) that shares the most words with the article's sentence, the title and up to 2 links of that page ("dat stuk linkt verder"); no passage found = nothing (`backend/app/services/link_reading.py`). Blind (two judges, 52 of 54 agreed, 2026-12-10): a found passage is about the sentence in 29 of 35, 27 of 30 when the link is a source (gate 90 %); the page's start in 6 of 19, so it is never given. On 6 items the analysis with it named what the linked piece carries in 5 and made no new error; calls up to 165 s (`scripts/measure_link_reading.py`). One text at more outlets (Zelfde tekst, Story 14.27) is read once: a copy after the first brings only its sentences that are not in the prompt yet and takes a place only with 40 words of them (`OWN_TEXT_MIN_WORDS`); every article of the group says "Zelfde tekst als …", and the data block (not the prompt in the database) tells the LLM it is one source. The angle groups are a simple division (Story 14.41): the prompt asks for at most four, and when the analysis still gives more than `ANGLE_GROUPS_MAX` (4) the model of the factual step merges the ones that look most alike in one small call (step `angles`; the answer is checked: every angle once, at most four; a failed answer leaves the groups; `backend/app/llm/angle_groups.py`). In the picture every outlet stands once, in the angle most of its articles are in (`outletHomes` in `frontend/lib/explore/figure.ts`); the tab Invalshoeken lists them all. Journalistieke maatstaven (Story 14.44: per article an accusation and whether the accused answers, Leidraad B.3; an opinion in the own voice, C) are built but off (`STANDARDS_ENABLED=false`): asked inside the critical analysis, the rest of that analysis shrank by a third and the findings were 86–89 % right (2026-11-24). Their prompt block is in `backend/app/llm/templates/standards_block.txt`, not in `prompt_critical`; the owner decides (`docs/stories/active/story-14-44-journalistieke-maatstaven.md`). Geheugen van de analyse (Story 14.58, 2026-12-11; owner: "kan het niet al dingen zien die de nieuwe analyse niet ziet"): every analysis a newer one overwrites is kept in the local table `llm_insight_history` (migration 040, local only, `findings` = every list by column name, no raw response; Event Maintenance removes it after `INSIGHT_HISTORY_DAYS` 60), so a question about re-analyses or a prompt change on live items needs no backup. A re-analysis lists only half of the claims without support its predecessor found (39 pairs of the backups: 47 % came back), but the ones it leaves out have support twice as often (blind: 41 % against 20 % of the claims it lists), so keeping them without AI (switch `findings_memory`, `backend/app/services/findings_memory.py`) failed its gate: 58 % right against 80 % for the analysis's own claims; off. Measure: `scripts/measure_reanalysis.py` (`pairs`, `when`, `carry`, `sample`, `score`). Eigenaar (2026-12-11; owner, on DPG Media and Mediahuis: "ook … in de analyse … als het van toepassing is"): when the news makes a media group a party (a headline names the group, a company it owns or one of its titles, not as the source of a report: "Volkskrant: …", "meldt RTL Nieuws", "Café Parool"; or an article's entities name the group or a company), the articles of its titles say `Eigenaar: <group>` and `OWNER_NOTE` asks how they bring news about their own owner against outlets of another owner, never a motive the articles do not give. Ownership comes from the propaganda model (current `eigendom` only: GeenStijl left Mediahuis in 2018, Metro in 2020), no AI (`backend/app/services/outlet_owners.py`, switch `owners_in_analysis` in Beheer, off). In 45 days it fired on 2 of 1,042 analysed items, both borderline (GeenStijl mocking Trouw, a Telegraaf reader poll); with it the analysis wrote nothing about owners in either, so no harm, and the case it is for (news about DPG or Mediahuis itself) did not occur (`scripts/measure_outlet_owners.py` scan/run/show)
- **REST API**: Backend endpoints for admin/trigger functions
- **Event Detail**: Epic 14 "Eén beeld": "Wie zegt wat?" as one picture (outlets, the speakers they quote, missing voices, numbered findings) with tabs Klopt het? / Wie praat? / Wat ontbreekt? (missing voices, missing context, the debate) / Niet gevraagd (per outlet the questions it did not ask; Story 14.24) / Hoe gebracht? / Tijdlijn, plus "Wie zit erachter?" (propagandamodel). Readers can add their own answers (doubt, fallacy, contradiction, error, speaker, source, missing voice, question, remark, moment; `lib/explore/own.ts`, marked "jij", numbered after the analysis, stored on this device). They can share them with other readers and take over what others shared ("Van anderen", `lib/shared.ts`, migration 012). Nothing of others is in your picture until you take it over, and there is no AI: extra AI is admin only. No game mechanics. Spec: `docs/stories/active/epic-14-een-beeld.md`
- **Front page**: Story 14.19/14.21: the top story as a small "Wie zegt wat?" (per outlet the summary sentence that
  names it) plus "Klopt het?" (one claim without evidence, who makes it, the question to ask). Two more top stories
  follow, then the news per day. Under the start of the story every card has one hook. That is a small "Klopt het?"
  when someone with a name makes a claim, else the next part of the story: the first summary heading about the news,
  with its first sentence. The front page shows what is there, never what is missing ("Niet aan het woord" and
  questions not asked stay on the event page; `components/front/`, `lib/front-page.ts`).
  The lead is picked from the last 24 h, most Dutch outlets first.
  It shows news with an article of any newspaper or news site that is read (`news_sources`, enabled), big or
  small (owner 2026-12-10: "ik wil geen onderscheid in grote of kleine kranten"; until then only news with a main
  source: in a normal week that leaves out about 210 of 980 analysed items, mostly one article of GeenStijl, De
  Dagelijkse Standaard or NieuwRechts). The main sources ("Hoofdbron" in Beheer; NOS, RTL Nieuws, NU.nl, AD, De
  Telegraaf, Het Parool, de Volkskrant, Trouw and NRC, `DEFAULT_MAIN_SOURCES` in `source_service.py`) still decide
  what the map, the topics and the top stories of the research rounds take (the Nederlands Dagblad is one since
  2026-12-11). 120 per page sorted on `first_seen_at`; "Meer nieuws"
  loads the next page (`FEED_PAGE_SIZE`). Never sort the feed on `last_updated_at`: maintenance and re-analyses move it
- **LLM provider per step**: `llm_config` keys `provider_<step>` (event assignment, classification, factual, critical, digest, voice search, bias) via `backend/app/llm/providers.py`; never hard-wire a provider. Values: mistral, deepseek, deepseek-r1, gemini, `gemini-fast[:model]` (Gemini 3.5 Flash with minimal thinking, 1-3 s a call; `backend/app/llm/gemini_fast.py`) or `claude-code[:haiku|sonnet|opus]`, which runs the local Claude Code CLI (`claude -p`, the owner's subscription, no API key; `backend/app/llm/claude_code.py`, `CLAUDE_CODE_*`). Selectable on /admin/llm-config. Since 2026-10-04 every step runs on Claude Code (DeepSeek credit ran out); since 2026-10-14 every Claude Code step runs on Haiku, the analyses too (owner: Sonnet used too much of the subscription), and a bare `claude-code` means Haiku (`CLAUDE_CODE_MODEL`). At most `CLAUDE_CODE_MAX_PARALLEL` (2) calls run at once; a waiting call of the news pipeline (classification, event assignment) gets the next free slot before analyses, digests and the rest (`NEWS_PIPELINE_PRIORITY`): the analyses that every link starts held both slots while the poll waited (2026-10-08). Every call runs with `--effort medium` (`CLAUDE_CODE_EFFORT`, owner 2026-10-09; without it Sonnet ran on medium and Haiku probably on high)
- **Kaart (Story 14.38)**: `/kaart` shows where the news happens: the Netherlands per place (CBS provinces) and the
  world per country (a globe, d3-geo, no map service). A place counts when the headline, or the start of at least
  half of the Dutch articles after "in/te/bij/op", names it (`backend/app/services/event_places.py`, no AI; places
  from GeoNames in `backend/app/data/gazetteer/`, rebuilt with `scripts/build_gazetteer.py`, hand rules in
  `extra.yaml`). A country, a capital or Den Haag needs that preposition (they also stand for a government); sport
  gets no places; at most 3 per news item; an item without an analysis title gets none. Table `event_places`
  (migration 026, published), computed in the exploration refresh after the entities. Blind: Netherlands 92.5 %,
  abroad 88 % "speelt hier"; measure again (`scripts/measure_event_places.py`, two blind judges) before changing
  the rule
- **Beoordelingskader (Story 14.49, 2026-12-06)**: `docs/beoordelingskader.md` orders every way the app judges news
  (four links: source, outlet, all outlets, the power behind; six questions). Without AI the backend reads from
  every Dutch article text who speaks and who is only named (`backend/app/nlp/voices.py`), the numbers per outlet
  (`details.py`) and length, kind and author per article, into `event_coverage`, and per outlet what 30 days add
  up to into `outlet_patterns` (migration 030, both published; `backend/app/services/event_coverage.py`, in the
  exploration refresh after the places). The website shows them in "Wie praat?" (matrix), "Wat ontbreekt?"
  (numbers), "Hoe gebracht?" (the verb an outlet brings a statement with) and the outlet card
  (`frontend/lib/explore/texts.ts`). Speaking cells: 95 % right in the last own sample of 60; measure again
  (`scripts/measure_coverage_sample.py`) before changing a rule. Main sources without an article are computed
  but off (`EVENT_COVERAGE_SILENT_ENABLED`): the feeds do not hold everything an outlet publishes
- **Oorsprong en keten (Story 14.59, 2026-12-15)**: owner: "ik wil van elk nieuws de oorsprong van het nieuws
  weten en daarna de keten van doorvertellen". Without AI the backend reads per Dutch article what it names as
  its source (`backend/app/nlp/sourcing.py`: a dateline "WENEN (ANP) -", "meldt de NOS", "bevestigt aan De
  Telegraaf", "zegt tegen NU.nl" in NU.nl = own contact, "melden ingewijden"; `earlier` when the telling is older
  reporting, "meldde de VRT in september") into `event_coverage.articles[id].via` (no migration). Blind, two
  judges on a fresh sample after tuning: 115 of 120 readings right for both (95.8 %), now/earlier 93-96 %; it
  finds about half of the sources the judges list in whole articles (`scripts/measure_sourcing.py`). The website
  puts the steps together without AI (`frontend/lib/explore/chain.ts`): the origin, an earlier item of the story,
  foreign papers before the first Dutch article, the first Dutch outlet and what it names, a press release with
  who quotes it ("had it before it was online" only when the app read the text before: `fetched_at`), outlets
  at once (each within 3 min, 15 in all; what is seen, never "embargo"), agency texts, retold via a medium, own
  contact, anonymous sources; each step "staat er", "gemeten" or "afgeleid". Shown as "Van bron tot krant" on top
  of the Tijdlijn (`components/explore/map/ChainStrip.tsx`), a line under the title, a pill per article under
  "Alle bronnen en artikelen", and the "via" pills in the picture from what the texts name (else the analysis's
  free text as before). The origin itself is one field of the factual analysis (switch `origin_in_analysis`,
  off; block `templates/origin_block.txt`, added by the builder; `llm_insights.origin`, migration 042, both
  databases): who, how (one of eleven), the literal sentence, the article; kept only when the sentence stands in
  that article (`backend/app/llm/origin.py`), else `prompt_metadata.origin_rejected`. Gate B (the rest of the
  analysis keeps its size, 90 % right blind) is not run yet: `scripts/measure_origin.py`. The analysis prompt
  gives every time in Dutch clock time since then (`dutch_clock` in `prompt_builder.py`: it wrote a release of
  16:06 as "om 15:06"). Spec: `docs/stories/active/story-14-59-oorsprong-en-keten.md`
- **Op X en Bluesky (Story 14.50, 2026-12-07)**: a post on X or Bluesky about a news item is a small source of
  it (owner: "behandel het als bron", "iets kleinere bron … als de kranten"): a row of `event_documents` (source
  `x`/`bluesky`, `details.post`), never an article, so it counts nowhere as an outlet or article. The backend reads
  each post itself from its address (X's embed endpoint, FxTwitter for the rest of a long post, Bluesky's public
  API; `backend/app/services/social_posts.py`, no LLM, no search). The analysis reads at most 5 posts under the
  articles (`POST_NOTE` in `prompt_builder.py`): only in the summary (an opinion under "Wie vindt wat?", a fact
  with "zou"), what the writer is only from the account's own profile text. After every analysis one small call
  (step `post_angles`, `backend/app/llm/post_angles.py`) says which angle each post shares, or names its own
  view (`details.post.angle`, checked per post). In "Wie zegt wat?" (Gesprek) a post is a small balloon in that
  angle after its outlets, or in a group named after its own view; the platform is never a group (owner
  2026-12-07: "'op x' is geen viewpoint"). Also a card under "Wie praat?", a row in the Tijdlijn and a list under
  the sources (`frontend/lib/explore/posts.ts`). A post is added by hand (`scripts/add_post.py`, admin
  endpoint); the automatic search is not built: in the pilot the own model kept 8 of 13 posts rightly, below the
  90 % gate (`scripts/measure_x_sources.py`, Grok `x_search`, about $0.11 a news item). `XAI_API_KEY` is only
  for Grok. Vind meer op X (owner 2026-12-08: "zo goedkoop en volledig mogelijk"): `PostFinder.find` in
  `backend/app/services/x_sources.py` searches one news item on request, never by itself. Free: Google in
  the Playwright browser (`site:x.com` plus the headline's words and the news' names, six queries, every
  result resolved through a browser tab; `x_web_search.py`; other search engines and plain HTTP get a
  captcha, Nitter is closed), Bluesky (`bluesky_search.py`) and Mastodon (`mastodon_search.py`). It reads each post itself, drops outlets'
  accounts, forwarded articles (a news site is every source, configured or polled, every outlet of 60
  days and the Dutch and Flemish sites the app does not read, Joop among them: `OTHER_NEWS_SITES`; never
  a platform or a public body, `news_sites_of`) and what
  is outside the days of the news, lets one LLM step say what each
  adds (`backend/app/llm/post_check.py`, step `post_check`) and stores at most 8. Grok joins only with the
  switch "Betaald zoeken op X" in Beheer on (`llm_config` `x_search_paid`, off by default; block "Wat geld
  kost": a new service that costs money per use gets a line with cost `geld` in `settings_registry.py`) and only when
  the free search left fewer than four posts, at most $1 a day. `POST /admin/trigger/find-posts/{id}`,
  `scripts/find_posts.py`. The check is not measured blind (gate 90 %). Paying readers start it
  with a button (owner 2026-12-08: "doe maar meteen bij nieuws voor iedereen"): a code with role admin or
  pro queues one news item under "Wie praat?" (`post_searches`, migration 032, Supabase only; the same
  request comes back within a day, 10 per code a day, 40 in all), the job Post Searches runs it and what
  it keeps stands with the news at once for every reader, without approval
  (`backend/app/services/post_search_requests.py`, `frontend/components/explore/map/PostSearch.tsx`).
  Mastodon is the third platform (owner 2026-12-08: "ook op andere relevante
  vergelijkbare platforms"; source `mastodon`). It has no free word search, so the headline's three most
  distinctive words are read as hashtag timelines on mastodon.social and mastodon.nl, and a post needs two
  headline words. A post is read only from a public server (`is_public_host`) and stored under its address on
  the writer's own server. On 6 items about 2 of 5 kept posts were right. Not built:
  - social.overheid.nl: no find in 827 posts;
  - Reddit and Threads: they need an account or an app, which is the owner's choice;
  - LinkedIn, Facebook, Instagram, TikTok: no open search.
  Every list of post sources goes through `social_posts.POST_SOURCES`; Background Documents keeps them in
  `OTHER_JOB_SOURCES`. Spec: `docs/stories/active/story-14-50-x-als-bron.md`
- **Overheidsstukken in de analyse (Story 14.51, 2026-12-07)**: until then the analysis read only the press
  releases of the government; the other `event_documents` stood only in the Tijdlijn. The job Background
  Documents now also reads, once and without AI, the text of the documents tied to the news for sure: a document
  an article links to (Kamerstuk, motion, ruling, law article, page of a public body) and Kamervragen that cite
  an article (`backend/app/services/document_texts.py`, local table `document_texts`, migration 031). Per kind:
  the XML of officielebekendmakingen.nl; a Kamer document through the Kamer's open data (its publication there,
  else its own pdf or Word file: letters of 16 November were not on officielebekendmakingen.nl three weeks later);
  a ruling's summary and decision from the Rechtspraak's open data; only the law article a link names; other
  pages with trafilatura; pdfs with pypdf. Only `PUBLIC_SITES` and the open data hosts are fetched, also after a
  redirect. Documents found with the analysis's own search terms are not read (about half were about the news,
  10 of 19). With the switch `documents_in_analysis` in Beheer (`llm_config`, off by default) the analysis reads
  at most 3 (2,000 characters each; `DOCUMENT_NOTE` in `prompt_builder.py`: attributed to the sender, before the
  first article = background, after = reaction or later step, never "missing" in an earlier article). Of a long
  document it reads the pieces that share the most headline words and names with the articles (`document_passage`;
  the start of a Kamerbrief is its letterhead and plan, the overhead of the Mediabegrotingsbrief stood after
  20,000 characters), and a bare cover letter ("Hierbij bied ik u … aan") counts as no text. An item
  whose analysis came before such a document gets one more analysis in Insight Backfill (`prompt_metadata.document_urls`;
  within `DOCUMENT_REANALYSE_HOURS` 72 h, once per item in `document_reanalyses`, at most
  `DOCUMENT_REANALYSE_DAILY` 10 a day). Measure first: `scripts/measure_documents_in_analysis.py`. Spec:
  `docs/stories/active/story-14-51-stukken-in-de-analyse.md`
- **Buitenlandse krant als bron (Story 14.57, 2026-12-10/11)**: owner: "als lange termijnoplossing moeten
  buitenlandse kranten ook als bron worden behandeld" (every foreign article of an item showed "alleen de kop":
  added by a manual trigger during the pause, the digest job paused). International Enrichment and Foreign Feeds
  now keep the text of the page they already fetch (`backend/app/services/foreign_text.py`, trafilatura) in
  `articles.content` with `source_metadata.language`, leave out a page with fewer than `FOREIGN_MIN_WORDS` (150)
  words (a closed or paid page: about one in five) and write the Dutch gist right away in the background. The
  text stays local: the publisher sends a foreign article's `summary` (Google's line) as its `content`
  (`PublishedTable.masked` in `publish_service.py`). The event assignment keeps reading that line
  (`_assignment_text`). With the switch `foreign_as_source` (Beheer, Analyse; on since 2026-12-11) the
  factual analysis reads the text in its own language (`FOREIGN_SOURCE_NOTE`: write Dutch, quotes "(vertaald)",
  the outlet with its country, nothing invented about it), keeps 4 of the 16 places for foreign outlets
  (`FOREIGN_RESERVE_SOURCE`, those with text first) and lets them into the timeline, the angles (spectrum
  "internationaal") and the contradictions (`FOREIGN_FACTUAL_RULES` rewrite the old lines of `prompt_factual`
  in the builder; the prompt in the database is unchanged). The critical analysis keeps reading a foreign
  article as its headline and gives no findings for it (`FOREIGN_TEXT_IN_CRITICAL = False`,
  `FOREIGN_CRITICAL_NOTE`). Measured on 12 items (`scripts/measure_foreign_source.py`, data not in git):
  two blind judges found 93-95 % of what the analysis gives a foreign outlet in its text (Latin 92-95 %,
  Cyrillic 94.5-96 %); with the text in the critical analysis too its Dutch findings shrank by a quarter
  (authorities 85 → 61), with only the note 85 → 75 and claims 93 → 87 (two control runs: 85/85, 93/92), which
  the owner accepted; calls +34 %, slowest 303 s. The website puts a foreign paper the analysis gave an angle
  in that angle, shown by default, with its stance and the summary sentences that name it (`asSource` in
  `frontend/lib/explore/input.ts`, `buildFigure`); one without an angle stays under "Buitenland" with its gist.
  "Niet gevraagd", the no-AI readers, copy detection, Nog niet in de krant and the front page stay Dutch. Spec:
  `docs/stories/active/story-14-57-buitenlandse-krant-als-bron.md`
- **Besluitvorming (Epic 15)**: the propaganda model holds decision-making in the same network (owner decision
  2026-10-07): five categories next to the filters (formele_macht, belangen, kennis_advies, polder, werving; after
  Domhoff), relation types ambt/zeggenschap/controle/geschenk, `bestuurslaag` on organisations and the office as the
  register gives it (`functie`). The registers (government organisations, Tweede Kamer, European Parliament,
  lobbyists) come in without AI; a deterministic registercheck in the model verifies them. The app gives each
  category its own colour and question (`FILTERS` in `lib/explore/labels.ts`, `group` media/besluitvorming), reads an
  office as "is secretaris-generaal bij" and explains both groups in "Over het propagandamodel". "Hoe hangen ze samen?"
  under "Wie zit erachter?" shows how parties of the same news hang together through decision-making (colleagues via a
  hub left out). Local office holders the register names with initials are linked by the research triage (surname +
  office + initial or place, never the name alone). Sync format 8 + migration 016. Spec:
  `docs/stories/active/epic-15-besluitvorming.md`
- **What matters, not what exists (Story 14.23, owner 2026-10-08)**: the pm blocks of an event show only links that
  matter for that news (`lib/explore/why.ts`).
  - Never a link without a source.
  - "Wie zit erachter?" shows who is behind an outlet, never who once had contact with it (Story 14.25, owner
    2026-10-14). That means a place in the outlet (a job, a column, a board seat, an office) or its money (owner,
    funder, an advertiser whose evidence names that outlet). It shows it directly, over a person who also belongs to
    the party (Ullah: hoofdredacteur De Telegraaf, once a VVD board member), or over the owner. A source, an expert,
    an interview, ANP copy or an attack is contact: every outlet has it. A column is a place; being asked as an
    expert is contact. Not shown: their own reporter named only by their own outlet, two newsroom jobs, and ties
    ended on both sides (`behindRoute`). With nothing left the block is gone.
  - "Hoe hangen ze samen?" skips a station that is one of many on both sides (a member, lobbyist or Kamerlid), and
    a direct tie that only says who someone is.
  - People who belong to both the party and the newsroom go first.
  - A verified structure fact needs one classified source to be "onderbouwd" (`certainty_label`); a claim of
    influence still needs two clusters.
  - Relations carry their origin (`origin`/`added_at`, sync format 9, migration 017).
  - The pm's own voice states what happened. An evaluation only appears as an attributed quote.
- **Schrijvers in het netwerk (Story 14.60, 2026-12-15)**: owner: the writers of the articles go to the
  propaganda model like other figures ("dit is geen wikipedia zoeking maar een propaganda model zoeking"). The
  ingest reads them from the page without AI (`backend/app/ingestion/bylines.py`: JSON-LD, then an outlet rule,
  then meta author, then the feed's author; no outlet, desk, agency or organisation; "A en B" split; a pen name
  stays) into `source_metadata.authors` (`name`, `role`, `url`, `outlet` when a byline names another title,
  "Remco Meijer / VK") with `author` = the first name; `event_coverage` gives them per article. NOS has its
  writers only in the page data (`__NEXT_DATA__`): since the template of October 2026 the name and function are
  spans that the text extraction glues ("Noor de Kortredacteur Online") or drops (a byline with a photo). Outlet
  rules: NOS, NU.nl (older pages: `<address>` "Door …"), NieuwRechts (the pen-nib line); NRC's readers' rubric
  signs "Jan Jansen" (`PLACEHOLDER_NAMES`). Own check on 423 pages of 14 outlets (2026-12-15, the visible byline,
  not blind, the rules tuned on that sample): no wrong person, every outlet 100 % (gate 95 %, `OFF_OUTLETS`
  empty); RTL Nieuws names a writer on 4 of 30 pages, NOS 7 of 32, De Telegraaf 9 of 30. Stored articles:
  `scripts/backfill_authors.py` (from the feed's author and old NOS texts; `--refetch` reads the pages). Entity
  Research takes the writers of the window as candidates (`backend/app/services/entity_research/writers.py`),
  never as `event_entities` (a shared writer would tie news items together): category journalist with the byline
  as role ("correspondent Mexico en Midden-Amerika (NOS)", else "schrijft voor <outlet>"), a guest opinion piece
  "schrijver van een opiniestuk in <outlet>" (onbekend, on request), a name the news also names keeps that role
  and gets the line "schrijft ook voor", unless only outlets he writes for name him, as their journalist or
  without a role: that is his own name line in the text ("Jeroen Visser is verslaggever van de Volkskrant", a
  live blog signature), and he is the writer (`own_name_line`; in 45 days 132 writers, every one read the
  writer himself, own reading); the target carries `context.schrijver` (the scout brief says what to do
  with it), a pm person only with a tie to the outlet or the exact name and a journalist's role
  (`lookup_writer`), and a researched writer comes back only after 90 days with a new article. A tapped writer
  key (`person:<slug>`, the website's `slugify`) is found through `source_metadata.authors` at any age. Dry run
  `scripts/writer_candidates.py` (read only). The backfill of 2026-12-15 gave 1,463 of the 4,497
  articles of 45 days a writer (610 writers, 386 go to research by themselves). A writer outranks a name of
  the news (priority 85-105 against 60-65), so only `ENTITY_RESEARCH_DAILY_WRITERS` (5, my default) writers a
  day keep their turn in the automatic queue; the others come after every other name and take the places no
  other name asks for (`_writers_in_turn`, owner 2026-12-16 on a maximum per day: "doe maar allemaal"). The
  gate on the agent (five writers, 5 of 5 the right person) was not run on 12-15: the scout stood on its
  brake for the assessment backlog since 12-11 (390 proposals wait, 386 of them the register positions
  submitted on 12-11; the count looks 14 days back). The owner had the limit raised for the time being
  (550 instead of 150 in the pm's `agent_schedule.py`, back to 150 when those are decided or on 12-25 out
  of the count). The gate ran on 12-16: no wrong person; the two NOS writers got their place at the NOS
  with the article as source, the writer who was in the model was recognised, and the two of de Volkskrant
  and AD ended `niets_gevonden`: the scout's fetch gets only DPG's privacy gate (69 of the 136 writers that
  wait write for a DPG title; not solved, the owner decides). The outlet in the target is where the app read
  the piece, not always the employer (owner 2026-12-16: the search for Carla van der Wal with "Het Parool"
  gave nothing, the name alone "Verslaggever AD"; titles of one publisher share articles): the pm's LinkedIn
  search falls back to the name alone when the search with the outlet is empty, inside its brake of 2
  searches an hour, and the scout then checks which candidate is the writer (function, outlet or sister
  title, subject, time; one fits = the writer, else `twijfel`); where an outlet's pages cannot be read the
  LinkedIn profile is the source (self-reported). A target that waits for LinkedIn comes back whatever its
  status (the pm handed back only `klaar`; eleven stood as `niets_gevonden` since 11-18). Run that
  afternoon: she got her place at the AD (verslaggever since 2014, proposed)
- **Aanvullende bronnen (2026-12-07)**: the opinion and background magazines (owner: "voeg alles behalve jalta toe
  als aanvullende bronnen", not as main sources): EW, Wynia's Week, Vrij Nederland, De Groene Amsterdammer, Follow
  the Money, OneWorld and De Correspondent, one class each in `backend/app/feeds/magazines.py`. Their article joins
  a news item that is there and never starts one (`supplementary` in the metadata, `is_supplementary` in
  `event_service.py`): alone it would be an item without a main source, never on the front page but still an
  analysis. Without news to join, the catch-up asks again after `SUPPLEMENTARY_RETRY_HOURS` (6). The text comes
  from the feed (EW's free items, premium left out; Wynia; VN), from the page (De Groene, FTM, OneWorld) or is
  the feed's introduction (De Correspondent, members only; the analysis reads it as "Tekst (ingekort)",
  `text_is_intro`). `min_words` in `source_profiles.yaml` drops paywalled pages and quizzes.
  Since 2026-12-12 (owner: "Columns en dat soort dingen hoeven niet als hoofdbron") a column, opinion piece,
  commentary, readers' letters or review of any outlet is supplementary too, also of a main source: the
  ingest sets `supplementary` and `opinion` when the URL, the feed's section or the page's own section
  (`page_section`, JSON-LD `articleSection`: NRC's opinion stands under /nieuws/) says so (`opinion_kind` in
  `event_coverage.py`). It does not count as a main source for regional joins or the top stories of the
  research rounds. In 14 days such a piece started 19 items (Volkskrant 9, Trouw 7, Parool 3), 17 of them
  alone. Not added: HP/De Tijd
  (403 on every request, robots.txt shuts out AI bots) and Jalta (lifestyle now). Spectrum is our own estimate.
  Since 2026-12-08 (owner: "kunnen al deze bronnen als bron worden toegevoegd") also Reporters Online (text from
  the feed), the Nederlands Dagblad (`backend/app/feeds/nd.py`: its own articles are for subscribers, so the
  feed's lead goes before the free start of the page, `lead_from_feed`, read as clipped; ANP copy under /varia/
  is left out; its robots.txt says `Content-Signal: ai-input=no`, which the owner chose to accept) and the
  Vredessite (`vredessite.py`: no feed, the reader reads the blocks of its news menu; `crawl_delay` in the
  profile keeps robots.txt's Crawl-Delay). Not added: the Reformatorisch Dagblad (robots.txt shuts out every
  fetcher but search engines, and forbids text mining and AI), Indymedia (empty feed, anonymous open
  publishing, a post a month); Ongehoord Nederland goes through Talkshows (its site has only video pages).
  Since 2026-12-11 (owner: "bouw alles er maar in") 36 more, all supplementary (my default, not the owner's:
  regional and specialist volume would start many items, each an analysis): the regional broadcasters (13 by
  feed, Omroep Flevoland by its weekly news sitemap) and DPG's de Gelderlander, Brabants Dagblad, Tubantia and
  PZC (`backend/app/feeds/regional.py`; only free articles outside the national sections the AD brings, pages
  with the browser behind the privacy gate; `_get_dpg_homepage` now matches the host's end, "ad.nl" matched
  noordhollandsdagblad.nl); EenVandaag, FD (paywalled like the ND: lead + "In het kort"), Metro, NL Times and
  DutchNews (English, `language` en), Tweakers (no games), Binnenlands Bestuur, Katholiek Nieuwsblad
  (`national.py`); ThePostOnline, Sargasso, Frontnieuws, Investico, Argos (`opinion.py`); WNL and Hart van
  Nederland by their news sitemap, Joop and Zembla from BNNVARA's page data, De Kanttekening from the
  WordPress API (its feed holds 10,000 articles, 62 MB) (`site_readers.py`). Hart van Nederland's pages say
  "Geen tekst- en datamining" (added like the ND). About 650-700 articles a day together (regional 500). Owner
  2026-12-11 ("regionale … misschien wel als ze te maken hebben met de hoofdbronnen"): a regional article joins
  only an item with an article of an enabled main source (`joins_main_only` on the reader, `_candidates` in
  `event_service.py`; other items are no candidate, so no LLM call), and no supplementary article is classified
  (no call; it takes the type of the item it joins, like a talk show piece): a supplementary article costs an
  assignment call only when there are candidates. NL Times and DutchNews are off in the source list (English
  summaries of Dutch news, no own voice; the English Parool pages joined nothing). The Nederlands Dagblad is a
  main source since 2026-12-11 (Hoofdbron, and its articles start items like NRC's). Beheer switches an outlet off. The
  Flemish VRT NWS, De Standaard, De Morgen and HLN are foreign feeds (`foreign_feeds.yaml`), `enabled: false`
  until measured. Not added: BNR (Cloudflare 403 on every request), PowNed (no feed, no sitemap, a JS app of
  videos), Pointer (no feed or news sitemap, a piece or two a week), DvhN, Leeuwarder Courant, Noordhollands
  Dagblad and Friesch Dagblad (pages answer 403 and the browser gets a bot check), De Limburger (its pages give
  teasers of other articles instead of the text, also for some free ones)
- **NRC (2026-12-08)**: a main source (owner: "NRC kan hoofdbron worden … omdat ze zo populair zijn"), not
  supplementary: `backend/app/feeds/nrc.py`. The feed has a teaser, a plain fetch of the page the article; the
  parser prunes the "Kies NRC als voorkeursbron" block under every article (`_FURNITURE_XPATH`), the reader
  leaves out puzzles and "Uit The Economist" (translations). Its robots.txt shuts out AI agents by name, like
  those of DPG, NU.nl and RTL; the app reads it with its own fetcher like the other newspapers
- **Instellingen (INFRA-4, 2026-12-08)**: every setting of Beheer is one line in the register
  `backend/app/core/settings_registry.py` (key, group, label, kind switch/number/choice/value, default, limits,
  cost gratis/tokens/geld). The values stay in `llm_config` and are read every round, so no restart;
  `GET /admin/settings`, `PATCH /admin/settings/{key}` (422 outside the limits). `/admin` draws its groups from
  the register (`frontend/components/admin/SettingsPanel.tsx`): a new switch is a line in the register, never
  its own React file, and a setting with cost `geld` also stands under "Wat geld kost". A job is switched with
  `job_<id>`: the job Settings Watch (30 s) pauses or resumes the registered job; a job `.env` leaves out stays
  out ("Staat uit in .env"), and during the pause a job of `PAUSED_JOB_IDS` stays paused. One source list
  (`backend/app/services/source_list.py`, `GET/PATCH /admin/source-list`): outlets (`news_sources`, with
  `counts_loose`) and the senders of press releases, the talk shows and the platforms (local table
  `other_sources`, migration 035), each with Aan and "Telt mee voor Nog niet in de krant"; a sender, a
  programme or a platform that is off is not read. Keys, passwords and paths stay in `.env`
- **Nog niet in de krant (Story 14.52, 2026-12-08)**: news no newspaper or news site brings, big or small, but
  two independent other sources do: a talk show, a sender of press releases, the writer of a post (owner
  2026-12-10: "Doe maar een blok nog niet in de krant en als het wel in de krant is mag het bij het normale
  nieuws"; until then "no main source", so an item at De Dagelijkse Standaard and NieuwRechts stood in the
  block, for a day under the name "Nog niet bij de grote media"). `backend/app/services/loose_items.py`, no AI,
  in the exploration refresh: an item without an article of a newspaper (`Piece.paper`: every article that is no
  talk show piece or press release), with two families of other sources (a talk show is one, the writer of a
  post too, all government senders together one), older than `loose_wait_hours` (24) and
  younger than 7 days, with an analysis, whose news no paper brings in another item (tf-idf ≥ 0.30; or
  ≥ 0.20 with an embedding ≥ 0.75; or ≥ 0.15 with that embedding at three papers: a short piece on big
  news scores low in words; thresholds from 19 items of 19 November against the main sources only, a small
  sample) and that is not the smaller
  of two such items with the same news gets `events.loose_since`
  and `loose_sources` (migration 034, published). The switch `loose_items` is off by default; off clears the
  marks, so the website shows nothing. The front page shows them in the block "Nog niet in de krant" under
  the top stories with "Bij <bronnen>" (`frontend/components/front/LooseItems.tsx`, `lib/loose-items.ts`), the
  filter "Alleen nog niet in de krant", and a line on the event page. Only a newspaper article or a talk show
  topic (`talkshow_start_items`) starts an item, so the block holds only talk show items that a release or a post
  joined: empty on 2026-12-10. Not built: a press release or a post that starts an item. An item whose news
  stands in the papers under a split cluster can still count; "not in the papers" means not in our feeds.
  `POST /admin/trigger/loose-items?dry_run=true&assume_on=true`
- **Doorzoeken in rondes (Story 14.53, 2026-12-08)**: the backend looks up what an analysis leaves open
  (owner: "maak een slim systeem"). The questions come from the newest analysis without AI
  (`backend/app/services/event_questions.py`: a party that does not speak, missing context, a claim without
  support, a contradiction; a claim of someone with a name first) into `event_questions` (migration 036,
  published). One round (`research_rounds.py`) takes the most important open ones and tries the cheapest
  route first: own articles about the same news in other items and posts with the news (no AI), the texts of
  the item's documents and press releases (no AI), posts on X, Bluesky and Mastodon (`PostFinder`, once per
  item), Gemini with Google Search for a party or context (at most 12 a day); paid search only at level Diep
  with `research_paid` on (off by default). Without AI a party counts only when it speaks in the text (the
  reader of `nlp/voices.py`) or wrote it; being named is nothing. The record of a Kamer debate is where a claim was
  made and never a find for it (`debate_record`). Only a source the round added (an article,
  a post) asks for a new analysis, whose questions feed the next round. Levels: Zuinig (1 round, 2 questions,
  no AI), Normaal (2, 3, one new analysis), Diep (3, 5); per kind of item in Beheer: top stories Normaal, Nog
  niet in de krant Normaal, the rest Uit (owner). It stops at the level's rounds, when a round finds nothing,
  when the new analysis asks nothing new, at the day's budget (`research_daily_rounds` 40,
  `research_daily_analyses` 10) or when the news is older than `research_max_age_hours` (72). Finds go live
  without approval (owner). Every round is logged in `event_research_runs` (local). A code with role admin
  or pro asks one more round with "Zoek verder" (`research_requests`, migration 037, Supabase only;
  `research_requests.py`); such a round is extra, it neither ends nor counts as one of the item's own rounds.
  Not measured blind yet (gate: 90 % of 50 finds right) and never run against a live
  backend
- **Onderwerpen (Story 14.55, 2026-12-09)**: `/onderwerpen` is a map of the news by topic (owner: "een overzicht
  van vergelijkbare verhalen om patronen te kunnen ontdekken of om gewoon brede context te krijgen"). A topic is one
  matter over weeks or months (a war with everything round it, a crisis, an affair). Made once and kept
  (`backend/app/services/event_atlas.py`): a strict graph (each other's 30 nearest by centroid, cosine ≥ 0.6, and a
  shared rare person, organisation, place or group; countries and names in > 2 % of items do not count), consensus
  over 16 Louvain runs, only groups of 10+ items of hard news, then the LLM (step `atlas_check`,
  `provider_atlas_check`, Haiku; `backend/app/llm/atlas_check.py`) names each and drops the titles about another
  matter (fewer than five left = no topic); same name = one topic. New items join the topic most of their links go
  to only when the LLM agrees (one call per topic); nothing that stands moves. Never recompute topics daily: another
  seed keeps 72 % of items, a recompute after 11 days 73 %. Blind (two judges): without AI 43 % then 62 % of items
  belonged; with Haiku 59/60, joined items 34/34, names 30/30; stability 98 % topics, 93 % areas. The price: 33
  topics with 431 of 8,908 items, the rest is loose news (grey dots). Tables `atlas_topics`, `event_atlas`
  (migration 038, 039 the picture's link per item; published without window: the map keeps older news as a light archive, title, day, outlets);
  the map is one request (`atlas_points()`), search `atlas_search(q)`. The switch `atlas` (Beheer, Nieuwsitems,
  cost tokens; on since 2026-12-09, owner "doe alles") lets the exploration refresh add new items, and the daily
  refresh makes new topics of loose news of 30 days (a group asked once is not asked again, `data/atlas_state.json`);
  a build is by hand:
  `scripts/atlas.py build [--keep-places] --publish` (about 55 Haiku calls) or `POST /admin/trigger/atlas?rebuild=true`.
  The website: the page (map, search, time bar, the topic with "Het verloop", "Grootste items", "Ernaast"), "Onderwerpen" in the
  masthead when topics exist (on a phone the three masthead links are icons), the block "Onderwerpen in het
  nieuws" on the front page under Nog niet in de krant (the topics with 2+ items in the week up to the newest
  topic item, `recentTopics`, `components/front/FrontTopics.tsx`), "Alles over <onderwerp>" in "Dichtbij dit nieuws". Measure first:
  `scripts/measure_atlas.py`, `scripts/measure_atlas_ai.py` (data in `data/atlas-measure/`, not in git). Spec:
  `docs/stories/active/story-14-55-atlas-van-het-nieuws.md`
- **Conflicten (Story 14.61, 2026-12-16)**: owner: "een pagina voor conflicten en categorisatie voor elk
  geografisch conflict", "conflict zoals oekraine oorlog of haiti gang oorlog aparte label". Every conflict of a
  fixed register is a label on its news: `backend/app/data/conflicts.yaml` (56: the rows of Wikipedia's "List of
  ongoing armed conflicts", some split as readers know them, plus Taiwan, Korea and Kosovo by hand; class =
  deaths a year in four steps; changes only by hand, `scripts/conflicts.py register` reports what the list
  changed). Candidates without AI (`conflict_register.py`: the register's words, folded, in title, description,
  Dutch headlines and names; naming a country is not enough, about half of such items are other news), the verdict
  by Haiku per conflict, 40 items a call, every pair once (step `conflict_check`, `provider_conflict_check`,
  `backend/app/llm/conflict_check.py`; local table `event_conflict_checks`); a specific label goes before the
  broader one (`gaat_voor`), at most two per item, a row set by hand stays (`backend/app/services/event_conflicts.py`).
  Tables `conflicts` (counts, weeks, the atlas topics inside) and `event_conflicts`, migration 043, published
  without window; an item of a conflict keeps its page in Supabase (`_shown`). Blind (two judges, 160 pairs):
  approved 91.6 / 93.7 %, rejected but belonging 6.2 / 10.8 %, hard news without a candidate word 1 and 0 of 100,
  two runs agree 94.5 %; the kind of piece (gevechten, diplomatie, ...) failed its gate (85.1 / 78.9 %) and is
  not asked (`ASK_FACETS`). Archive 2026-12-16: 767 items under 31 conflicts (Oekraïne 319, Gaza 175, Iran 96,
  Haïti 1), about 100 Haiku calls. Switch `conflicts` (Beheer, Nieuwsitems, cost tokens; on since 2026-12-16):
  the exploration refresh asks about the candidates of a new analysis and the daily round about the rest, at most
  `conflicts_daily_calls` (60) a day (`data/conflicts_state.json`). Website: `/conflicten` (globe: colour = class,
  blue dot = our news; list by most news or heaviest), `/conflicten/<id>` (Het verloop, all items, the topics
  inside), the label instead of the category on cards and the event page, "Alles over <label>" in Dichtbij dit
  nieuws, a pill in the topic panel of Onderwerpen (`frontend/components/conflicts/`, `lib/conflicts/`; fixture
  behind `?demo=1`). Measure: `scripts/measure_conflicts.py` (data in `data/conflict-measure/`, not in git).
  Kept current without AI (owner 2026-12-16: "worden die aantal doden … dynamisch bijgehouden?" → "ja maak 1 en
  2"; job Conflict Sources, daily look, weekly check, goes on during the pause, needs the switch `conflicts`;
  `backend/app/services/conflict_sources.py`): the class comes from Wikipedia's list (`live_classes`, used by
  `sync_register`; a new or vanished row is reported in Beheer, never added), the deaths per month from UCDP's
  free downloads (CC BY 4.0, no token: the API needs one, the files do not): the last whole year from the final
  GED (`ged261-csv.zip`), later months from the monthly candidate files (`GEDEvent_v26_0_<m>.csv`, a month
  behind, preliminary). The register says per conflict which UCDP violence counts (`ucdp`: `land` = all of its
  countries minus what another label counts by number; a list = those UCDP conflicts in its countries; UCDP's
  candidate months put new violence under a placeholder per country, "XXX475", which only `land` catches).
  Local table `ucdp_months`, `conflicts.deaths` (+ names, until, source; migration 045, both databases). The
  conflict page shows "Doden" (last year, this year so far, twelve months); Beheer (Nieuwsitems) lists UCDP
  violence no label counts (2026-12-16: "Government of Iran - Civilians", 19,893 in 2026, belongs to no label,
  the owner's choice). The front page has "Conflicten in het nieuws" (counts of 30 days) under Onderwerpen
  Spec: `docs/stories/active/story-14-61-conflicten.md`
- **Article text**: trafilatura reads the text from the page (`backend/app/ingestion/parser.py`). NU.nl is read
  from the page's own data instead (JSON-LD `articleBody`; `parser: page_data` in `source_profiles.yaml`,
  `page_data_text`, since 2026-11-19): the extraction returned a block of the page whenever one held enough text
  ("Stel een vraag", readers' comments), so the stored text of 14 of 48 NU.nl articles in a day was not the
  article, and half of the others had a written-out backslash-n instead of paragraphs (names like
  "blokkade\nDe"). Check a source's stored texts against its pages before trusting them
  (`scripts/refetch_article_text.py --wrong-text` does it for NU.nl and stores the page's text)
- **RSS Polling**: Automated every 15 minutes via APScheduler (backend). Only current news (owner 2026-10-08):
  feed items published more than 24 h ago are not fetched, and the catch-up of every poll takes only Dutch articles
  whose news is at most 24 h old (counted from publication; foreign articles are never enriched).
  `CURRENT_NEWS_HOURS` in `backend/app/services/ingest_service.py`
  Every poll also compares the feed's headline of articles already stored (Story 14.32): a new headline becomes
  the title and the old one goes to `source_metadata.title_history` (Tijdlijn: "… verandert de kop"); a spelling fix
  only becomes the title, a live blog keeps its first headline (`backend/app/ingestion/headlines.py`)
- **Insight Backfill**: Scheduled job every 30 minutes catches up on missing LLM insights

### Scheduled Jobs (APScheduler)

| Job | Interval | Description |
| --- | -------- | ----------- |
| RSS Feed Polling | 15 min | Polls all RSS feeds for new articles |
| Insight Backfill | 15 min | Generates LLM insights for events missing them, then redoes (≥ 30 min after the last one) analyses that leave out a Dutch outlet that joined later, a government document (Story 14.51) or a foreign paper with its own text (Story 14.57: once per item, news ≤ `FOREIGN_REANALYSE_HOURS` 72 h, at most `foreign_reanalyse_daily` 10 a day in Beheer, the items with most Dutch outlets first; local table `foreign_reanalyses`, migration 041) |
| International Enrichment | 2 hours | Buitenlandse kranten (Epic 9; Story 14.54 D, 2026-12-09: the Krimbrug items had no foreign paper, the search words were English). One LLM call (`prompt_keyword_extraction`, `keyword_extraction_prompt.txt`) reads the item's Dutch headlines and the other items of its story and gives per involved country a search query in that country's language and script, and one in English, German and French. Google News is searched per country (at most 5) with the item's days in the query, and for an item of at least `INTERNATIONAL_WORLD_PRESS_MIN_OUTLETS` (2) Dutch outlets also in the US, British, German and French edition, only outlets of `backend/app/data/world_press.yaml`. Before anything is added one LLM call judges the headlines (step `foreign_check`, `llm_config.provider_foreign_match`, else the event assignment's provider; `INTERNATIONAL_CHECK_ENABLED`): the same occurrence or other news; an item with a story sees the other items with a letter and their first Dutch headlines, names the item each headline fits best, and only its own counts. When the call fails nothing is added and a later round asks again. Only real times: with days in the query Google gives the day alone (08:00), so the time comes from the article's own page, and without one the article is left out (Reuters, Bloomberg and other closed pages: 36 of 99 approved headlines). At most `INTERNATIONAL_MAX_PER_COUNTRY` (3) per country and `INTERNATIONAL_WORLD_PRESS_MAX` (3) of the world press; an item gets 240 s. Measured on 14 items of 16-19 November: 63 additions, all about the item's news (a blind second judge: 62 the item's news, 1 not to tell, none other news; gate 90 %); of the 44 headlines the check rejected the blind judge called 9 the item's news, so the check is strict. On the whole Krimbrug story 45 additions, 38 right, 6 with the neighbouring item of the story (before the letters and headlines; with them 108 of 110 approved headlines right against 110 of 121, own judgement), 1 loosely tied. That is one story: measure another before trusting the story part (`scripts/measure_international_search.py`). Every added article costs one more call for its Dutch gist (Article Digest). Google's description of a result is its headline with the outlet, never text; of a cluster only the article's own line is stored (`own_description` in `backend/app/feeds/google_news.py`: the analysis read the other outlets' headlines as that article's text) (`backend/app/services/international_enrichment.py`) |
| Event Second Look | 30 min | Tweede blik (Story 14.54): judges once more the news items of 2 to 30 hours old with at most 3 Dutch newspaper articles; an article whose news stands in another item moves there on the LLM's verdict (the rule of the event assignment), once per item, at most `EVENT_SECOND_LOOK_MAX_ASKS` (20) calls a run. Off by default (`EVENT_SECOND_LOOK_ENABLED`); on in `.env` since 2026-12-09, after a dry run on live news (`scripts/second_look.py`). Pauses with the news |
| Event Maintenance | daily | Refreshes centroids, archives stale events, then clears working data of archived news (storage rule, see Rules). Every hour (first 5 min after the start) it checks whether the last run is 24 h ago; that moment is kept in `data/scheduler_state.json`, so restarts and a sleeping Mac do not reset it (a 24 h interval never ran from 2026-10-02 to 10-08). |
| Local Database Backup | hourly check | A `pg_dump` of the local working database when the newest one in `data/local-db/backups/` is a day old (it holds what Supabase does not; the age comes from the files, so restarts and a sleeping Mac do not skip it; 7 kept, `LOCAL_BACKUP_*`, INFRA-2) |
| Publish to Supabase | 10 s | Sends the rows of the local database that changed to Supabase, without the columns that stay local (INFRA-2, `PUBLISH_*`); nothing to send = no Supabase traffic |
| LLM Usage | 60 s | "AI-gebruik" in Beheer: every LLM call is noted (provider, model, step, tokens; `backend/app/llm/usage.py`) and written to the local table `llm_usage` (local only, migration 020, kept 90 days; `LLM_USAGE_*`). Claude Code runs with `--output-format stream-json` and reports the subscription's limits with every call (share of the 5-hour window and the week, reset times); Gemini's free tier counts requests per model per day (`GEMINI_FREE_DAILY_REQUESTS`). `GET /admin/llm-usage` |
| Bias Analysis | 6 hours | Per-sentence bias detection (Epic 10, disabled by default) |
| Bias Requests | 5 s | Gekleurde zinnen op verzoek (Story 10.7): a code with role admin or pro starts the per-sentence bias of one news item under "Hoe gebracht?" (`bias_requests`, migration 019, Supabase only; 20 per code a day, 100 in all). The job listens (`LISTEN bias_request`, else every 5 minutes) and analyses the Dutch articles with text and no analysis, the newest of every outlet first, at most `BIAS_REQUEST_ARTICLE_CAP` (16). The analyses are published, so every reader sees them (`backend/app/services/bias_requests.py`) |
| Post Searches | 5 s | Vind meer op X (Story 14.50): a code with role admin or pro starts the search for posts about one news item on X, Bluesky and Mastodon (`post_searches`, migration 032, Supabase only). The job listens (`LISTEN post_search`, else every 5 minutes) and runs one search at a time (`PostFinder.find`, minutes); what it keeps is published with the news. Goes on during the pause (`POST_SEARCH_*`, `backend/app/services/post_search_requests.py`) |
| Source Suggestions | 5 min | Bron voorstellen (Story 14.42): a reader gives the web address of a newspaper or website they miss under "Alle bronnen en artikelen" (`source_suggestions`, migration 027, Supabase only; per domain, others join with a tap; 10 per device a day). The job looks in Supabase for sites it has not checked and notes whether the site answers, its feed and the words of its newest article (a paywall leaves few). The address comes from a stranger: only public addresses are fetched, also after a redirect (`is_public_host`; never loosen it). Others see a domain only once the site answered; Beheer lists them ("Voorgestelde bronnen"), most asked first. No AI, goes on during the pause (`SOURCE_SUGGESTIONS_*`, `backend/app/services/source_suggestions.py`) |
| Conflict Sources | 24 hours (checks weekly) | Conflicten (Story 14.61): the class of every conflict from Wikipedia's list and the deaths per month from UCDP's downloads into `conflicts`; a new or vanished conflict and UCDP violence no label counts are reported in Beheer. No AI, goes on during the pause, needs the switch `conflicts` (`CONFLICT_SOURCES_ENABLED`, `job_conflict_sources`, `backend/app/services/conflict_sources.py`, state in `data/conflict_sources_state.json`) |
| Exploration Refresh | 24 hours (na Event Maintenance) | Event Maintenance → daarna Exploration refresh (entiteiten + gerelateerde events, Epic 11; daarna de plekken van de kaart, Story 14.38) |
| Entity Research | 15 min | Wie is dit? (Epic 12): triage van namen in het nieuws (rol + belang; kunstenaars, sporters en verzonnen personages zonder rol in het netwerk gaan er niet heen: uit de tekst, anders Wikidata, nooit op "overleden"; `wikidata.py`), onderzoeksdoelen naar het propagandamodel en resultaten ophalen. Sinds 2026-11-17 (er wachtten 5.311 namen, 12 per dag gaan eruit): een zinsdeel of opmaakrest is geen naam (`name_defect`), een organisatie gaat alleen vanzelf met een rol in de analyse of twee artikelen (anders op verzoek, net als clubs die alleen in sportnieuws staan), vanzelf gaat alleen nieuws van de laatste 7 dagen en dat van de laatste 24 uur eerst, en elk doel krijgt hoogstens drie zinnen uit de artikelen mee die de naam noemen (`context.zinnen`: "Cultureel Centrum" zegt op zichzelf niets). Sinds 2026-11-18 (de agent wees de helft van wat hij kreeg zelf af): buitenlandse personen gaan mee, na de Nederlandse (eigenaar: "buitenlanders kunnen ook politiek verbonden zijn met wat er in Nederland gebeurt"; `FOREIGN_FACTOR` 0.8, de agent zoekt de band met Nederland), wie alleen in amusement- of sportnieuws staat gaat op verzoek (politici niet), en een organisatienaam die een gewoon woord is ("Kom") of de achternaam van een persoon in hetzelfde artikel ook (`not_a_name`). De rondes van de pm-agent `nieuws-scout` plant het propagandamodel zelf (launchd; sinds 2026-11-17 elke 10 minuten, max 90/dag, 08–22, op Sonnet met effort medium, met een abonnementsrem die de stand van `/admin/llm-usage` leest en een rem op de beoordelingsachterstand; de nieuws-app vult de wachtrij elke cyclus aan tot `ENTITY_RESEARCH_QUEUE_SIZE` (15) automatische doelen met de namen uit het nieuwste nieuws, plafond `ENTITY_RESEARCH_DAILY_TARGETS` 300); de nieuws-app start ze niet (sinds 2026-10-09 is die code weg) en toont in de status alleen wat de pm-runs melden. `ENTITY_RESEARCH_ENABLED`, `ENTITY_RESEARCH_*`; vereist migratie 006 + draaiende pm-server |
| Article Digest | 15 min | "Wat schreef …?": haalt de tekst van nieuwe buitenlandse artikelen op (Google News geeft alleen de kop) en laat de LLM een Nederlandse kern van hoogstens twee zinnen schrijven in `source_metadata.digest`. Sinds Story 14.57 (2026-12-10) slaat de stap die het artikel toevoegt de tekst op en schrijft hij de kern meteen op de achtergrond (`digest_soon` in `foreign_text.py`, ook tijdens de pauze); de job leest dan de opgeslagen tekst en is alleen nog de inhaalslag. Alleen artikelen van de laatste 72 uur, oudere via de admin-backfill (`ARTICLE_DIGEST_*`; provider: `llm_config.provider_digest`, anders die van de feitenanalyse) |
| Foreign Feeds | 15 min | Buitenlandse outlets via hun eigen feed (Story 9.8): one block per outlet in `backend/app/data/foreign_feeds.yaml` (name, feed, country; Al Jazeera first). A headline of the last 24 h gets the current Dutch news items near it in the shared vector index (multilingual embedding of headline + intro, similarity ≥ 0.50, a Dutch article of the last 48 h, at most 3) and one short LLM verdict (step `foreign_match`, `llm_config.provider_foreign_match`, else the event assignment's provider; no pipeline priority). Same news = the article joins that item the way Epic 9 adds one (`is_international`, no embedding; since Story 14.57 with the page's text, and a page with fewer than `FOREIGN_MIN_WORDS` words is not linked: status `no_text`); a foreign article never starts an item or an analysis and does not move `last_updated_at`. A "no" is kept with the items it was about (`data/foreign_feeds_state.json`, 48 h) and asked again only when a new item comes near. At most `FOREIGN_FEEDS_MAX_ASKS` (30) verdicts a run (`FOREIGN_FEEDS_*`, off by default). Front page: "Alleen met Al Jazeera" under Filters, kept on the device (`lib/foreign-outlets.ts`). Measure a new outlet first: `scripts/measure_foreign_match.py` (gate: ≥ 90 % of the links right) |
| Talkshows | 15 min | Aan tafel (Story 14.46): the YouTube channels in `backend/app/data/talkshows.yaml` (Pauw & De Wit, Buitenhof, Nieuws van de Dag, Vandaag Inside, NPO Radio 1; one block per programme; `programmes` names another programme on the same channel, De Oranjezondag). A video of the last 24 h (1,5–30 min) gets its automatic Dutch captions (`youtube-transcript-api`, no key; at most 10 a run, 2 s apart, the round stops at YouTube's first refusal: `talkshow_transcript_blocked`; then, and when a channel switched its captions off, Gemini writes the spoken text from the video's link instead, free tier only: `talkshows_gemini_daily` (15) a Pacific day, counted in `data/talkshows_gemini_state.json`, `talkshows_gemini_model`, not for whole episodes, read up to a minute past the length limit, without speakers so names still come only from title, description or being addressed; owner 2026-12-07: "we moeten wel de transcripts hebben", "het moet wel gratis zijn") and one LLM call (step `talkshow`, `llm_config.provider_talkshow`) splits it into topics (one affair = one topic) with a piece each: a headline with the strongest statement, 120–250 words, the statements with speaker and time. Per topic the shared vector index gives candidates (≥ 0.50, Dutch news of 72 h, at most 3), plus at most 3 items with a newspaper headline that shares three distinctive words with the topic (`TITLE_MIN_SHARED`: a table's opinion lies far from the article that reports the occurrence; links right went from 88–91 % to 97.7 % on 2026-12-01), and a short verdict (step `talkshow_match`) links it: an article of the programme with `source_metadata.talkshow`, no embedding (centroid, clustering and `last_updated_at` stay), entities for "Wie is dit?". A name with a statement or in "<Naam> bij <programma>:" only when the video's title or description gives it or the host addresses the speaker (`allowed_speaker`, `_checked_headline`), else "een gast"; a quote must stand in the captions around its time. Who speaks (2026-12-09; owner: the sentence of Lighthouse TV that the Krimbrug was bombarded with hundreds of drones was the programme's own announcement, and the analysis gave it to "een gast"): every statement has a kind (`soort`: eigen, aankondiging = the programme's spoken introduction, voorgelezen = a post, statement or letter the host reads out; `QUOTE_KINDS`, shown as "het programma" / "de presentator"), the headline is someone's own statement, the text says with every claim who makes it and gives a named guest the function the programme announces, and the analysis writes an announcement or a read-out as such, a read-out as the sender's (`TALKSHOW_NOTE`). Blind, 573 statements of 27 videos (`scripts/measure_talkshow_speakers.py`, four judges): named right 98.3 % (old prompt 95.9 %), all 96.3 % (93.8 %), announcements 15 of 15, no accusation under a wrong name; weak spot: a clip played at the table (a debate, a speech) still becomes "een gast" or "de presentator" now and then. A clip of an episode already read, or an episode read after its clips, is not read twice (no AI): runs of five words shared with the captions of the channel's other read videos of 7 days around it are left out, and a video with less than `talkshows_min_seconds` left gets status `repeat` (`repeated_spans` in `backend/app/feeds/talkshows.py`; Lighthouse TV's clips of its episode of 18 November stood beside it in three items). Two switches in Beheer (`llm_config`, read every run): `talkshow_start_items` (a topic that is news without an item goes the normal route and may start one; on for the test) and `talkshow_reanalyse` (the analysis reads the pieces, a talk show counts as a later outlet, an item with only a talk show gets an analysis; on since 2026-12-01, owner: a talk show is a source like the others, in the summary, the angles, the speakers and the claims, because the site's mission is the most pluriform picture of an event; off: the talk show stands among the sources with the headline of its piece, like a newspaper that joined after the analysis). On the website a talk show is an outlet among the others (no block "Aan tafel", owner 2026-12-01): its own logo (the picture of its YouTube channel, `SOURCE_LOGOS` in `frontend/lib/format.ts`: a new programme gets a line there), the named speakers of its statements as speakers without AI (`Speaker.atTable`), and the piece with every statement and its moment in the video in the article panel; the wording is spoken, not written ("Wat werd gezegd bij …?"). A topic without an item is asked again for 72 h when a new item comes near. Alternative tables (owner 2026-12-06: Lighthouse TV, blckbx, De Nieuwe Wereld and others "in het spectrum") are in the yaml, all off until measured except Ongehoord Nederland (on since 2026-12-08 without a measurement, owner: "zorg gewoon dat alles werkt met minimale test"; since then `TALKSHOWS_ENABLED=true` in `.env`, so the job runs whenever the news is not paused); a programme can read whole episodes up to its own `max_minutes` (only videos matching `long_match`) in sections of about 25 minutes cut at a silence, one LLM call each, a topic over a cut that lands in the same item becomes one piece, and its topics join news up to `news_days` old (at most 7; else 72 h). Local table `talkshow_videos` (migration 029; captions cleared after 3 days, 30 when linked). Measure a programme or model first: `scripts/measure_talkshows.py` (`TALKSHOWS_*`, off by default, `backend/app/services/talkshows.py`) |
| Copy Detection | 60 s | Zelfde tekst (Story 14.27): groups the articles of a news item that are the same text (agency copy, or one article of a publisher in several titles) by comparing the texts word for word (passages of 12+ words in the same order, quotes left out; no AI) and stores per link `event_articles.scoring_breakdown.copy` (share, chance calibrated on pairs judged blind: precision 100 %, recall 93 % on new pairs; source: persbureau when the owners differ or a text names ANP, uitgever when the titles share one article code). Only news items that got an article in the last 72 h and changed. The event page shows each text as a numbered finding (`=7`): a line between the balloons in "Wie zegt wat?", a card under "Wie praat?", a pill per article under "Alle bronnen en artikelen"; the analysis reads it once (`COPY_DETECTION_*`, `backend/app/services/copy_detection.py`) |
| Background Documents | 15 min | Achtergrondstukken (Story 14.29): the factual analysis gives at most two search terms a government document would have in its title (`zoektermen` in `prompt_factual`, kept in `llm_insights.prompt_metadata`; empty for foreign news, sport, entertainment). The job searches news items whose newest analysis has new terms in Bron of Open State (`api.bron.live`, no key: council documents, Woo documents, local party news, regulations), keeps at most 5 documents with the term in their title, newest first, and stores them in `event_documents` (migration 021, published); the Tijdlijn shows them at their date. Searched terms: `event_document_searches` (local, migration 022). Story 14.31 adds the same terms in the titles of Kamerstukken, Kamervragen, Handelingen and the Staatsblad (officielebekendmakingen.nl SRU, no key; at most 5, no Staatscourant: that was noise) and the documents of public bodies the articles link to in their text (`source_metadata.links`, Story 14.30: officielebekendmakingen.nl and Tweede Kamer numbers looked up, other pages read for title and date; at most 6, source `link`); the Tijdlijn says which outlets link to a document. A news item is searched again when its terms or links change (`event_document_searches.links`, migration 023, local). No LLM call (`BACKGROUND_DOCUMENTS_*`, `backend/app/services/background_documents.py`, `background_sources.py`) |
| Official Sources | 15 min | Sporen rond het nieuws (Stories 14.33/14.34): new Kamervragen on officielebekendmakingen.nl that link to an article of the news (read once, `parliament_questions_read`, local; who asked), the Kamer's votes on the motions and amendments in the Tijdlijn (open data of the Kamer), and new news releases compared word for word with the articles of four days around them (a quote of 8+ words or running text that stands in the release; `press_releases`, local). Story 14.39: the releases come from 17 senders (`backend/app/services/release_sites.py`): the Rijksoverheid and the sites on its platform (OM, Koninklijk Huis, NVWA, Rekenkamer, NCTV, IGJ), sitemaps (Defensie, ProRail, Rechtspraak, CBS, Raad van State, Nationale ombudsman, Tweede Kamer, Rijkswaterstaat, Ajax) and the Politie (open data API through the Playwright browser with its own user agent; Akamai refuses plain HTTP; `PRESS_RELEASES_POLITIE_ENABLED`). Big sitemaps are read hourly; a sender's boilerplate (sequences in many of its releases, such as a tip line) does not count as taken over; a sender silent longer than its `quiet_days` is logged (`press_release_sites_quiet`). Measured: 5 % of 733 releases of 44 organisations came back word for word, control 1; companies, the ANP press portal, NGOs and parties hardly, so they are not read. Finds go to `event_documents` (source `kamervragen`/`persbericht`, `details`, migration 024, published; migration 025 local) and show in the Tijdlijn and per article; the analysis reads per article which quotes stand in a release (`PRESS_NOTE`). Story 14.40: a release also goes into news it is about when no outlet quotes it (tf-idf of the release and the articles from a day before to three days after it, vectorizer fitted on two weeks of Dutch articles; `TOPIC_MIN` 0.30, not for Ajax; blind: 90 % belongs to the news, 70 % of those found; score in `details.topic`), and the analysis reads the text of at most two releases of the news as the sender's version (`RELEASE_NOTE` in `prompt_builder.py`). Story 14.56 (owner 2026-12-09, the OM release on the vote fraud in Gorinchem: "Het moet als bron behandeld worden", like a talk show): a release is also an article of its sender (`source_metadata.media_type` `persbericht`, `press_release.url`; address `<release>#nieuws-<id>`, no embedding, no tf-idf, `last_updated_at` stays, never starts an item) in the one item it belongs to best: quoted by an article there, or a topic score of `SOURCE_TOPIC_MIN` 0.40 (at 0.30–0.39 the Politie's fireworks releases joined every fireworks item; own judgement: 13 of 14 right above the rule), not Ajax, news first seen within 7 days (`source_event`, `_sync_source` in `press_releases.py`). The sender stands among the outlets (tag "persbericht", counted in "bronnen", no spectrum, position or 30-day pattern; `parseRelease` in `frontend/lib/explore/input.ts`) and the analysis reads it as a source (`RELEASE_SOURCE_NOTE`: attributed to the sender, in the angles, no hoor en wederhoor) while the switch `release_as_source` (Beheer, Analyse, on by default) is on; off, the next match takes the articles away. It is no newspaper anywhere else (`release_flags.py`: second look, copy detection, map, coverage, bias, story titles, foreign search, Nog niet in de krant, research rounds). First run 2026-12-10: 13 releases became a source. No key, no LLM (`OFFICIAL_SOURCES_*`, `backend/app/services/official_sources.py`) |
| Research Rounds | 5 min | Doorzoeken in rondes (Story 14.53): one round for one news item that is due (top stories and Nog niet in de krant first), within the day's budgets; levels and numbers are settings of Beheer (`backend/app/services/research_rounds.py`). Pauses with the news |
| Research Requests | 5 s | Zoek verder (Story 14.53): a code with role admin or pro asks one more round for one news item (`research_requests`, migration 037, Supabase only; 10 per code a day, 40 in all). The job listens (`LISTEN research_request`, else every 5 minutes); goes on during the pause (`backend/app/services/research_requests.py`) |
| Settings Watch | 30 s | Instellingen (INFRA-4): applies the job switches of Beheer (`job_<id>` in `llm_config`) to the running jobs |
| Voice Search | 5 s | "Zoek met AI" (Epic 14, Story 14.10): runs the searches for missing voices the admin queued in the app (`voice_searches`, migration 009). Since INFRA-2 it looks in Supabase only after a signal of the website (`LISTEN voice_search`, migration 018) or every 5 minutes (`VOICE_SEARCH_FALLBACK_SECONDS`); an approval only stores the verdict in Supabase and the backend adds the article locally (`apply_reviews`). Gemini with Google Search finds and judges articles in one call (`llm_config.provider_voice_web`: `gemini-search[:model]`, or `google-news` for the old route; `GEMINI_API_KEY`). At the same time it searches own articles with an LLM check (`llm_config.provider_voice_search`: `gemini-fast`; when it fails, the provider of the factual analysis does the step). Only when Gemini fails: the same news on Google News, reading the pages ourselves. A copy of an article already in the news is never a find (same headline, an aggregator link ending in the outlet and a number like `headliner.nl/item/…-nieuwrechts-23375`, or the same text start; `is_copy`, 2026-10-13), and Gemini gets the headlines that are already there. Finds show as soon as they are there (first after about 5-10 s, done in about 15 s) and the admin can approve them right away; it becomes a source of the event (`VOICE_SEARCH_*`). Gemini's free tier allows 20 requests a day per model: Google search on 2.5 Flash, the check on 3.5 Flash. Whoever adds a missing voice first sees the voices already searched ("Al gezocht met AI", Story 14.22, migration 015): readers only what was approved, the admin everything |
| Propagandamodel Sync | 60 min | Synct het goedgekeurde propagandamodel (alleen-lezen) naar de `pm_*`-tabellen, alleen als het DB-bestand gewijzigd is (Epic 11, Story 11.17; `PROPAGANDA_SYNC_ENABLED`, `PROPAGANDA_SYNC_INTERVAL_MINUTES`, vereist migratie 005). Sinds format 5 ook de argumenten achter elke relatie (voor/tegen/nuance, status, bronnen) en de uitleg per mechanisme: vereist migratie 010 (Story 14.12). Sinds format 8 (Epic 15) ook de besluitvorming (`bestuurslaag`, `functie`, vijf categorieën): vereist migratie 016 |
| Evidence Research | 15 min | Dun bewijs (Story 14.13): verbanden onder "Wie zit erachter?" die op dun bewijs rusten (de eventpagina meldt ze aan via `request_relation_research`) gaan als onderzoeksdoel naar het propagandamodel (`nieuws_doelen`, soort `relatie`, max 6/dag) en de uitkomst komt terug (`relation_research`). De rondes van de pm-agent `nieuws-bewijs` (bewijs vóór én tegen) plant het propagandamodel zelf (launchd, elke 2 uur, max 3/dag = 6 verbanden, 08–22; de nieuws-app start ze niet); daarna beslist de automatische beoordeling van het propagandamodel, elk uur (bronzoeker, bronchecker, smaadtoets, aanklager, immuunpoort, bronklassen, opruimen; niemand beoordeelt met de hand). Elke cyclus meldt alle aangevraagde verbanden ook als voorrang (`POST /api/nieuws/voorrang`, zonder budget): het propagandamodel controleert hun bronnen eerst en zijn bronzoeker zoekt een bron waar die ontbreekt (agents doen alles, Story 14.17). `EVIDENCE_RESEARCH_*`; vereist migratie 011 |

**Note (Pauze, owner 2026-11-19, INFRA-3):** Beheer has a switch "Nieuws ophalen" that pauses the news and its analyses, to save AI tokens: RSS Feed Polling (with its catch-up), Insight Backfill, International Enrichment, Bias Analysis, Article Digest, Foreign Feeds, Talkshows, Background Documents, Official Sources, Research Rounds and Event Second Look (`PAUSED_JOB_IDS` in `backend/app/core/scheduler.py`; a job that runs finishes). The website keeps working: Publish to Supabase, Voice Search, Bias Requests, Post Searches and Research Requests (someone asks with a button), Event Maintenance, the backup and LLM Usage go on, and so do the admin triggers. Everything of the propaganda model goes on too (owner: "de wachtrij moet worden afgewerkt"): Entity Research and Evidence Research keep filling the queue from the news that is there and pull the results, the pm's agents (`nieuws-scout`, `nieuws-bewijs`) keep their rounds, and the Propagandamodel Sync runs. While paused, Event Maintenance archives nothing (`archive=False`, since 2026-12-09: the news that stands still would leave the website after `EVENT_RETENTION_DAYS`). The switch is kept in `data/scheduler_state.json` (`paused_since`), so a restart stays paused; on resume the feeds are polled at once. A new job that fetches news or calls an LLM by itself goes in `PAUSED_JOB_IDS`.

**Note:** Bias Analysis is disabled by default to save LLM costs (one call per article). Enable with `BIAS_ANALYSIS_SCHEDULER_ENABLED=true`. Paying users (an access code with role `pro`, made with `scripts/access_code.py create --role pro`) and the admin start it per news item instead (Bias Requests).

**Note:** Exploration refresh draait direct na een geslaagde Event Maintenance (eigen timeout `EXPLORATION_REFRESH_TIMEOUT_SECONDS`) en na elke insight-generatie per event. Uitzetten met `EXPLORATION_ENABLED=false`. Vereist migratie `database/migrations/004_explore_entities_relations.sql`.

**Note (Epic 12 "Wie is dit?"):** namen in de nieuws-app zijn aantikbaar; ontbreekt een naam in het propagandamodel of heeft hij < 3 verbanden, dan zet de job "Entity Research" hem als onderzoeksdoel klaar in `~/Workspace/propaganda-model` (`POST /api/nieuws/doelen`, account `nieuws-agent`). Het onderzoek doet de pm-missie `nieuws-scout`, die het propagandamodel zelf inplant (agent-runner + LinkedIn-tool met snelheidsrem 2/uur, 10/dag); de pm-service `nieuws_autokeur_service.py` keurt alleen neutrale structuurfeiten met bron-URL automatisch goed (eigenaarsbesluit 2026-09-30, terug te draaien met `scripts/admin.py intrekken`). Privépersonen worden nooit onderzocht. Spec: `docs/stories/active/epic-12-wie-is-dit.md`.

**Note (Epic 13 "Waarom zo?"):** het propagandanetwerk toont verbanden *tussen* dingen in plaats van alles rond één knoop: RPC `pm_paths` (migratie `database/migrations/007_waarom_zo.sql`, zelfde regels als `frontend/lib/explore/pm-paths.ts`), vragen per filter (3 meest specifieke + bundel), "Verbind met beeld", "Zoek verband met…". Specifiek wint van "meeste verbanden".

Story 13.10:
- Wat een stap toevoegt is doorzichtig. Aantikken = houden; de rest gaat weg bij de volgende stap of met "Rest weg".
- Een vraag waarvan je niets houdt, wordt ingetrokken.
- Alle personen en organisaties van het nieuws staan in het netwerk; namen die niet in het model staan, zijn grijs
  gestippeld.
- Elke vraag kan per richting: "Invloed op X" / "Invloed van X". Dit vereist migratie `008_invloed_richting.sql`,
  met dezelfde regels als `influenceOf` in `frontend/lib/explore/pm-graph.ts`. Zonder die migratie zie je de vragen
  zonder richting.

Spec: `docs/stories/active/epic-13-waarom-zo.md`.

### LLM Prompts Updaten

De LLM prompts worden opgeslagen in de Supabase `llm_config` tabel. De lokale templates in `backend/app/llm/templates/` dienen als versiecontrole en referentie.

**BELANGRIJK: Houd database en lokale templates in sync!**
- Database = productie (wat de LLM daadwerkelijk gebruikt)
- Lokale templates = versiecontrole (voor git history en review)

**Beschikbare prompt keys:**
| Key | Bestand | Doel |
|-----|---------|------|
| `prompt_factual` | `factual_prompt.txt` | Fase 1: feitelijke analyse (summary, timeline, clusters) |
| `prompt_critical` | `critical_prompt.txt` | Fase 2: kritische analyse (frames, fallacies, authority) |
| `prompt_classification` | - | Artikel classificatie naar event type |

**Workflow bij prompt wijzigingen:**

1. **Wijzig BEIDE** - database én lokale template. De database gaat via de backend (die moet draaien): de
   publieke anon-sleutel mag sinds migratie 014 alleen lezen en ziet `llm_config` niet:
   ```bash
   # Update database (de backend leegt meteen zijn config-cache)
   PYTHONPATH=. python3.11 -c "
   import requests

   new_prompt = '''<NIEUWE PROMPT HIER>'''

   resp = requests.patch('http://localhost:8000/admin/llm-config/prompt_factual', json={'value': new_prompt})
   print(f'Database: {resp.status_code}')  # 200 = success
   "
   ```

2. **Update lokale template** - bewerk `backend/app/llm/templates/<bestand>.txt` met dezelfde wijzigingen

3. **Test de wijziging:**
   ```bash
   curl -X POST "http://localhost:8000/admin/trigger/generate-insights/{event_id}"
   ```

4. **Commit lokale template** - zodat wijzigingen in git history staan

**Huidige prompt ophalen uit database:**
```bash
PYTHONPATH=. python3.11 -c "
import requests
resp = requests.get('http://localhost:8000/admin/llm-config/prompt_factual')
print(resp.json()['value'])
"
```

### Admin Endpoints

```bash
# Trigger RSS polling manually
curl -X POST "http://localhost:8000/admin/trigger/poll-feeds"

# Assign enriched Dutch articles that are in no event (also runs, last 24 h only, in every poll cycle)
curl -X POST "http://localhost:8000/admin/trigger/assign-events?limit=200&max_age_hours=72"

# Catch-up as every poll does it (25 Dutch articles of the last 24 h), with a bigger batch: enrich + assign
# left-behind articles, newest first, then ask again the type of articles whose classification failed
curl -X POST "http://localhost:8000/admin/trigger/catch-up?limit=100"

# Merge news items of one Dutch article into the item with the same news (LLM verdict; dry_run=true only lists moves;
# older_than_hours=N skips the newest N hours, e.g. what an earlier run decided)
curl -X POST "http://localhost:8000/admin/trigger/merge-split-events?hours=72&limit=100&dry_run=true"

# Tweede blik (Story 14.54): judge again the items of a few Dutch newspaper articles (dry_run=true, the default,
# only lists the moves; since/until = a window of old news). Without the backend: scripts/second_look.py
curl -X POST "http://localhost:8000/admin/trigger/second-look?limit=20&dry_run=true"

# Put articles in another news item by hand (news that stands in two items, an article in the wrong one):
# article_ids and/or from_event (all its articles). An item left empty is archived, keeps its old analysis and
# its page goes on to the item its articles went to (`merged_into_event_id`, Story 14.54); the items that keep
# or get articles are analysed again
curl -X POST "http://localhost:8000/admin/trigger/move-articles?to_event=12937&from_event=12936&article_ids=112905"

# Ask again the type of enriched Dutch articles whose classification failed (newest first)
curl -X POST "http://localhost:8000/admin/trigger/classify-pending?limit=50"

# Trigger insight backfill (default 10 events)
curl -X POST "http://localhost:8000/admin/trigger/backfill-insights"

# Trigger insight backfill with custom limit
curl -X POST "http://localhost:8000/admin/trigger/backfill-insights?limit=50"

# Generate insight for specific event
curl -X POST "http://localhost:8000/admin/trigger/generate-insights/{event_id}"

# Trigger event maintenance
curl -X POST "http://localhost:8000/admin/trigger/maintenance"

# International enrichment for specific event (Epic 9)
curl -X POST "http://localhost:8000/admin/trigger/enrich-international/{event_id}"

# Batch international enrichment (default 5 events)
curl -X POST "http://localhost:8000/admin/trigger/enrich-international-batch"

# Batch enrichment with custom limit
curl -X POST "http://localhost:8000/admin/trigger/enrich-international-batch?limit=10"

# Bias analysis for specific article (Epic 10)
curl -X POST "http://localhost:8000/admin/trigger/analyze-bias/{article_id}"

# Batch bias analysis (articles without analysis)
curl -X POST "http://localhost:8000/admin/trigger/analyze-bias-batch?limit=10"

# Gekleurde zinnen op verzoek (Story 10.7): run the requested bias analyses now (the job does this after a signal)
curl -X POST "http://localhost:8000/admin/trigger/bias-requests?limit=1"

# Vind meer op X (Story 14.50): run the searches for posts requested in the app now (minutes each)
curl -X POST "http://localhost:8000/admin/trigger/post-searches?limit=1"

# Bron voorstellen (Story 14.42): check the sites readers asked for now (the job does this every 5 minutes)
curl -X POST "http://localhost:8000/admin/trigger/source-suggestions?limit=5"

# Exploration (Epic 11): recompute entities + related events for one event
curl -X POST "http://localhost:8000/admin/trigger/exploration/{event_id}"

# Exploration backfill, one page (repeat with offset=next_offset until done=true; force=true recomputes entities)
curl -X POST "http://localhost:8000/admin/trigger/exploration-backfill?limit=100&offset=0&include_archived=true"

# Exploration refresh for all active events (also runs after event maintenance)
curl -X POST "http://localhost:8000/admin/trigger/exploration-refresh"

# Exploration status (row counts, last runs, cache size)
curl "http://localhost:8000/admin/exploration/status"

# Propagandamodel sync (Epic 11, Story 11.17): only syncs when the pm database changed; force=true always syncs
# (returns 409 while the pm_* tables are not secured - run database/migrations/005_propagandamodel.sql first)
curl -X POST "http://localhost:8000/admin/trigger/propagandamodel-sync?force=false"

# Propagandamodel sync status (db path/mtime, synced version, row counts, last run)
curl "http://localhost:8000/admin/propagandamodel/status"

# Wie is dit? (Epic 12): one entity research cycle now (status, triage, queue, round)
curl -X POST "http://localhost:8000/admin/trigger/entity-research"

# Research one name now (ignores budgets/cooldown; private persons never): person:|org:|actor:<slug>
curl -X POST "http://localhost:8000/admin/trigger/entity-research/person:dilan-yesilgoz"

# Entity research status (queue counts, budgets, nieuws-scout rounds of the pm, LinkedIn brake, pm server)
curl "http://localhost:8000/admin/entity-research/status"

# Dun bewijs (Story 14.13): one evidence research cycle now (status, queue, priority)
curl -X POST "http://localhost:8000/admin/trigger/evidence-research"

# Queue one propaganda-model link for evidence research now (ignores budget and cooldown), e.g. PBL -> NOS
curl -X POST "http://localhost:8000/admin/trigger/evidence-research/1564"

# Evidence research status (queue counts, budget, nieuws-bewijs rounds of the pm, last runs)
curl "http://localhost:8000/admin/evidence-research/status"

# Wat schreef …?: Dutch gist of one foreign article now (fetch text + LLM, also when it has one)
curl -X POST "http://localhost:8000/admin/trigger/article-digest/{article_id}"

# Gist batch for foreign articles of active news without one (leave out max_age_hours = backfill all)
curl -X POST "http://localhost:8000/admin/trigger/article-digests?limit=50"

# Buitenlandse outlets via hun feed (Story 9.8): read the feeds now; dry_run=true asks the LLM but writes nothing
curl -X POST "http://localhost:8000/admin/trigger/foreign-feeds?dry_run=true&max_asks=10"

# Aan tafel (Story 14.46): read the talk shows' new videos now; dry_run=true asks the LLM but writes nothing
curl -X POST "http://localhost:8000/admin/trigger/talkshows?dry_run=true&max_asks=10&max_transcripts=3"

# Op X en Bluesky (Story 14.50): put a post with a news item (read from its address), list them, take one away
curl -X POST "http://localhost:8000/admin/trigger/event-post/{event_id}?url=https://x.com/SGPnieuws/status/2122972135354253411&kind=stem"
curl "http://localhost:8000/admin/event-posts/{event_id}"
curl -X POST "http://localhost:8000/admin/trigger/place-posts/{event_id}"
# Vind meer op X: search one news item (free: Google + Bluesky; Grok only with the switch on); minutes
curl -X POST "http://localhost:8000/admin/trigger/find-posts/{event_id}?dry_run=true"
# Without the backend: PYTHONPATH=. .venv/bin/python scripts/find_posts.py {event_id} [--store --publish]
curl -X DELETE "http://localhost:8000/admin/trigger/event-post/{event_id}?url=https://x.com/SGPnieuws/status/2122972135354253411"
# Without the backend: PYTHONPATH=. .venv/bin/python scripts/add_post.py add --event {event_id} --url … --publish

# Beoordelingskader (Story 14.49): who speaks where, numbers and form, of the last N days or of one news item
curl -X POST "http://localhost:8000/admin/trigger/event-coverage?days=45&dry_run=true"
curl -X POST "http://localhost:8000/admin/trigger/event-coverage/{event_id}"

# Onderwerpen (Story 14.55): status, keep up to date (new items), make again (one LLM call per candidate topic),
# take off the website. Without the backend: PYTHONPATH=. .venv/bin/python scripts/atlas.py status|build|refresh|publish
curl "http://localhost:8000/admin/atlas/status"
curl -X POST "http://localhost:8000/admin/trigger/atlas"
curl -X POST "http://localhost:8000/admin/trigger/atlas?rebuild=true&relayout=false"

# Conflicten (Story 14.61): status, ask about new candidates (within the day's cap), the whole archive, by hand
# per item (conflict=<id> or none), take off the website. Without the backend:
# PYTHONPATH=. .venv/bin/python scripts/conflicts.py register|status|build|refresh|set|clear|publish|sources
curl "http://localhost:8000/admin/conflicts/status"
curl -X POST "http://localhost:8000/admin/trigger/conflicts"
curl -X POST "http://localhost:8000/admin/trigger/conflicts?rebuild=true"
curl -X POST "http://localhost:8000/admin/trigger/conflicts/{event_id}?conflict=haiti"
# Conflicten: Wikipedia's class and UCDP's deaths now (force=false: only what is due, as the weekly job)
curl -X POST "http://localhost:8000/admin/trigger/conflict-sources?force=true"

# Kaart (Story 14.38): places of the news items of the last N days (dry_run=true only counts), or of one news item
curl -X POST "http://localhost:8000/admin/trigger/event-places?days=45&dry_run=true"
curl -X POST "http://localhost:8000/admin/trigger/event-places/{event_id}"

# Zelfde tekst (Story 14.27): compare the news items of the last N hours now (force=true also unchanged ones,
# include_archived=true a backfill, dry_run=true only counts), or one news item (returns its groups)
curl -X POST "http://localhost:8000/admin/trigger/copy-detection?hours=72&force=false"
curl -X POST "http://localhost:8000/admin/trigger/copy-detection/{event_id}"

# Achtergrondstukken (Story 14.29): search Bron now for news items with new search terms, or one news item again
curl -X POST "http://localhost:8000/admin/trigger/background-documents?limit=20"
curl -X POST "http://localhost:8000/admin/trigger/background-documents/{event_id}"

# Overheidsstukken in de analyse (Story 14.51): read the texts of the documents tied to the news now (all, or one item)
curl -X POST "http://localhost:8000/admin/trigger/document-texts?limit=20"
curl -X POST "http://localhost:8000/admin/trigger/document-texts?event_id={event_id}"

# Sporen rond het nieuws (Stories 14.33/14.34): read new Kamervragen, votes and Rijksoverheid releases now
# (days widens the window for a backfill; 60 sets and 60 releases per call), match old Kamervragen again
curl -X POST "http://localhost:8000/admin/trigger/official-sources?days=4&steps=kamervragen,persberichten"
curl -X POST "http://localhost:8000/admin/trigger/kamervragen-rematch?days=90"

# Onderzoek in opdracht van (Story 14.36): read who ordered a study in the texts of the last N days (new articles get it when stored)
curl -X POST "http://localhost:8000/admin/trigger/sponsored-research?days=60"

# Zoek met AI (Story 14.10): run the queued searches for missing voices now (the job does this every 5 s)
curl -X POST "http://localhost:8000/admin/trigger/voice-search?limit=2"
# Access codes for it (admin only for now): create / list / revoke; the code is printed once
PYTHONPATH=. .venv/bin/python scripts/access_code.py create --role admin --label Eigenaar

# Instellingen (INFRA-4): every setting per group, change one; the source list
curl "http://localhost:8000/admin/settings"
curl -X PATCH "http://localhost:8000/admin/settings/loose_items" -H "Content-Type: application/json" -d '{"value": true}'
curl "http://localhost:8000/admin/source-list"
curl -X PATCH "http://localhost:8000/admin/source-list/persbericht:politie" -H "Content-Type: application/json" -d '{"enabled": false}'

# Nog niet in de krant (Story 14.52): recompute; dry_run + assume_on shows what the switch would give while off
curl -X POST "http://localhost:8000/admin/trigger/loose-items?dry_run=true&assume_on=true"

# Doorzoeken in rondes (Story 14.53): the items that are due, one item at a level, the requested rounds, status
# (dry_run=true: only the routes without AI, nothing written)
curl -X POST "http://localhost:8000/admin/trigger/research-rounds?limit=1&dry_run=true"
curl -X POST "http://localhost:8000/admin/trigger/research-rounds/{event_id}?level=normaal&dry_run=true"
curl -X POST "http://localhost:8000/admin/trigger/research-requests?limit=1"
curl "http://localhost:8000/admin/research-rounds/status"

# AI-gebruik: Claude subscription (5-hour window, week), Gemini free tier, tokens per model and step
curl "http://localhost:8000/admin/llm-usage"

# Check scheduler status (includes exploration_last_run, propagandamodel_last_run and article_digest_last_run)
curl "http://localhost:8000/admin/scheduler/status"

# Pauze (INFRA-3): is the backend paused, pause it, resume it (also the switch "Nieuws ophalen" in Beheer)
curl "http://localhost:8000/admin/pause"
curl -X POST "http://localhost:8000/admin/pause" -H "Content-Type: application/json" -d '{"paused": true}'
```

### Public API Endpoints

```bash
# List all events
curl "http://localhost:8000/api/v1/events"

# Get event details (by ID or slug)
curl "http://localhost:8000/api/v1/events/{event_id}"
curl "http://localhost:8000/api/v1/events/{slug}"

# Get LLM insights for event
curl "http://localhost:8000/api/v1/insights/{event_id}"

# Get article bias analysis (Epic 10)
curl "http://localhost:8000/api/v1/articles/{article_id}/bias"

# Get event-level bias summary (Epic 10)
curl "http://localhost:8000/api/v1/events/{event_id}/bias-summary"
```

### What NOT to Do
- ❌ Don't install Poetry (project uses venv + pip)
- ❌ Don't upgrade Python beyond 3.11 (PyTorch compatibility)
- ❌ Don't create features outside the story backlog
- ❌ Don't skip testing requirements
- ❌ Don't commit secrets or API keys (especially Supabase credentials)
- ❌ Don't try to deploy backend to cloud (runs locally due to ML models)

### When to Ask for Help
- If story requirements conflict with current setup
- If you need credentials or external API access
- If tests are failing due to missing dependencies
- If architecture decisions need clarification

## 📁 Key File Locations

```
├── docs/
│   ├── PRD.md                    # Product requirements
│   ├── architecture.md          # Technical blueprint
│   ├── context-events.md         # Event detection spec
│   └── stories/stories.md        # **PRIMARY TASK SOURCE**
├── backend/
│   ├── app/                     # Main application code
│   └── tests/                   # Test suites
├── frontend/                    # Next.js application
├── scripts/                     # CLI helpers (RSS probe, smoke tests)
├── data/                        # Exports, models, cache
├── requirements.txt             # Python dependencies
├── .env.example                 # Environment template
├── Makefile                     # Development commands
└── CLAUDE.md                    # **THIS FILE**
```

## 🎯 Success Criteria

- Stories completed according to acceptance criteria
- Tests passing with ≥80% coverage
- Code follows architecture patterns and quality standards
- Documentation stays current with implemented features
- User can run `make setup` → `make dev` → functional application

---

**Remember**: This is a proof-of-concept demonstrating pluralistic news analysis. Focus on working functionality over optimization, but maintain good architecture for future scaling.