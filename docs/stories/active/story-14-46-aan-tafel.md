# Story 14.46: Aan tafel (wat talkshows over het nieuws zeggen)

Plan van 2026-11-30, gebouwd 2026-11-30/12-01 (zie "Gebouwd" onderaan). Staat uit (`TALKSHOWS_ENABLED=false`)
tot de drempel gemeten is. De eigenaar besliste over beslissing 2, 5, 7 en 10 (gemerkt met "eigenaar") en tijdens
de bouw over het opdelen (beslissing 1); de rest zijn aanbevelingen die hij kan omgooien. Pas als het live gaat,
hoort deze story in `epic-14-een-beeld.md`.

Vervolg, plan en bouw van 2026-12-06: alternatieve tafels en lange afleveringen (zie onderaan). De zeven nieuwe
programma's staan uit tot de meting.

## Doel

Talkshows zetten hun fragmenten per onderwerp op YouTube, met automatische ondertiteling. De app leest die
ondertiteling, schrijft per fragment een kort stuk (wie zei wat, met een link naar het moment in de video) en
zet dat bij het nieuwsitem waar het fragment over gaat.

Wens van de eigenaar (2026-11-30): geen samenvatting van een hele uitzending, maar per onderwerp iets, en
"geïntegreerd met de rest van events en website".

**Het haakje.** Kranten schrijven "X bij Pauw & De Wit: …". Hun haakje is één uitspraak van één persoon met een
naam: iets nieuws, een aanval, een bekentenis of een reactie op het nieuws van de dag. Zo schrijft de app het
stuk ook: de kop is de sterkste uitspraak, met naam en programma.

## Gemeten (2026-11-30)

| Wat | Uitkomst | Betekenis voor de bouw |
|---|---|---|
| Kanaalfeeds (`youtube.com/feeds/videos.xml?channel_id=…`, zelfde route als Een Blik op de NOS) van 8 kanalen | 45 video's in 48 uur. De feed geeft de 15 nieuwste, met titel en beschrijving | Elke 15 minuten lezen is genoeg. Titel en beschrijving zijn door mensen geschreven en noemen meestal de gast |
| Transcript ophalen (`youtube-transcript-api` 1.2.5, Python 3.11, zonder sleutel) | 9 van 9 gelukt, allemaal automatische Nederlandse ondertiteling, met tijd per regel | Werkt vanaf deze Mac. Geen handgemaakte ondertiteling, geen sprekers |
| Lengte van fragmenten | 1 tot 28 minuten (200–5.000 woorden); podcasts 43–70 minuten (tot 14.000 woorden) | Eén fragment is één onderwerp. Alles boven 30 minuten is een hele aflevering: fase 1 slaat die over |
| Kwaliteit ondertiteling | "volk verstand" waar de titel "VOLLE VERSTAND" zegt; "puikerprestatie"; geen leestekens die je kunt vertrouwen; "eh" en herhalingen | Een citaat uit de ondertiteling is niet letterlijk te vertrouwen. Het stuk parafraseert; elke uitspraak krijgt een link naar het moment |
| Wie praat | Staat niet in de ondertiteling. Buitenhof zet de gast in de titel ("… \| Jeroen Dijsselbloem \| Buitenhof"); aan een tafel met vier gasten (Vandaag Inside, Nieuws van de Dag) staat hooguit één naam in de beschrijving | Het grootste risico: een uitspraak bij de verkeerde naam. Zie beslissing 5 en de drempel |
| Gaat het over nieuws dat al in de app staat? 22 fragmenten van 16–19 november (Pauw & De Wit, Buitenhof, Nieuws van de Dag) naast de nieuwsitems van die dagen met 3+ outlets | 13 tot 15 van de 22, op het oog en alleen op titels (kabinetscrisis, Rwanda-hub, Zembla/FVD, cellentekort, GTA VI, drone bij ambassade). Geen meting: die volgt in de drempel | Ruim de helft heeft een nieuwsitem. De rest (anekdotes, boeken, oplichters) krijgt geen aanroep |
| Meerdere tafels over één onderwerp | VVD-congres op 29–30 november: Nieuwsuur, Buitenhof, De Oranjezondag, 2× NPO Radio 1 | Dit is wat de app kan laten zien: wat elke tafel over hetzelfde nieuws zei |
| Kranten over talkshows (koppen met een programmanaam, 45 dagen, lokale database) | 4 artikelen, 3 over Vandaag Inside zelf | De eigen bronnen brengen dit bijna niet in de kop. Wat aan tafel gezegd wordt, staat nu niet in de app |
| YouTube remt | `yt-dlp` kreeg na ongeveer 80 video's in een paar minuten "Please sign in" | Rustig ophalen, stoppen bij de eerste weigering. Zie beslissing 9 |
| Stand van het nieuws | Laatste artikel 2026-11-19 19:48; pauze sinds 19:55 (INFRA-3); de backend draait niet | Koppelen kan pas als het nieuws weer loopt. De drempel meet op 16–19 november |

Kanalen gevonden: Pauw & De Wit `UCW1ZDlaCn-UlvZ5kQOzd1rA`, Buitenhof `UCxNAO8eeqqFB-AECp4GHR0A`,
Nieuws van de Dag `UCw9byyjU4tOjH5Pb0AkX7ww`, Vandaag Inside (ook De Oranjezondag) `UCxvQFgr1AcMbS1rheMrn4uw`,
NPO Radio 1 `UClRJ0fR9SrsdDSp0_na5Wew`, Nieuwsuur `UCExcZNwh_3Mwm4fF4VSiu2w`, EenVandaag
`UCjxk-pBIdYXjBQGie4uJGoA`, BNR `UCWALr0VavEm8SgPXGafhFDQ`, Eva `UCsc-k4PRY4OmLWpCXTPvdvw` (verbeterd op
2026-12-06: het kanaal dat hier stond was een Frans racekanaal). WNL: `UCHYMlbkPrImCUawU5d83UrQ` plaatst sinds 2014
niets meer, een ander kanaal is niet gevonden. Niet bruikbaar: Op1
(laatste video juni 2024), RTL Tonight (leeg kanaal). Niet gevonden: Bar Laat, Humberto, Renze, Sven op 1.

## Beslissingen (aanbevelingen)

1. **Per onderwerp, niet per uitzending.** Een video is meestal één onderwerp; gaat het gesprek over ander nieuws,
   dan deelt de AI hem op (eigenaar, tijdens de bouw: "als het toch meerdere onderwerpen blijken te zijn in 1 video
   toch splitten"). Eén affaire, crisis of documentaire die van meer kanten besproken wordt, is één onderwerp.
   Video's korter dan 1,5 minuut of langer dan 30 minuten doen niet mee in fase 1.
2. **Een eigen nieuwsitem beginnen is een schakelaar** (eigenaar: "maak dit togglebaar, doe om te testen maar
   toggle aan"). Sleutel `talkshow_start_items` in `llm_config`, schakelaar in Beheer, **aan tijdens de test**.
   - Uit: een fragment komt bij het item waar het over gaat, anders nergens.
   - Aan: een fragment zonder item dat volgens de AI nieuws brengt (een uitspraak van iemand met een naam over
     iets actueels; geen anekdote, boekpromotie of sportpraat), begint een item langs de gewone route. Dat
     artikel krijgt wel een embedding en staat in de index, zodat kranten die de uitspraak later brengen erbij
     komen. Zonder artikel van een hoofdbron staat het item niet op de voorpagina (bestaande regel).
   - Aan kost meer: elk fragment van 1,5–30 minuten krijgt dan een transcript en een aanroep, ook zonder
     kandidaat (ongeveer 20–25 per dag in plaats van 10–15).
3. **De vraag aan de AI is ruimer dan bij artikelen.** Een artikel hoort bij een item als het hetzelfde nieuws
   is. Een tafelgesprek is bijna altijd een reactie, vaak een dag later. De vraag is dus: "gaat dit fragment
   over dit nieuws?" Een fragment over het grotere verhaal zonder dit voorval telt niet. Kandidaten: Nederlandse
   artikelen van de laatste 72 uur.
4. **Kandidaten kosten niets.** Embedding van titel + beschrijving tegen de gedeelde vectorindex (zoals
   Foreign Feeds: gelijkenis ≥ 0,50, hoogstens 3 items). Met schakelaar 2 uit: geen kandidaat = geen
   transcript, geen AI.
5. **Eén AI-aanroep per fragment** (stap `talkshow`): eerst in één zin wat het fragment bespreekt, dan bij
   welk item het hoort (of geen, en of het dan zelf nieuws is), dan het stuk en de uitspraken. Haalt het
   oordeel de drempel niet, dan het oordeel als eigen korte aanroep (zoals `foreign_match`).
   - **Het model is te kiezen** (eigenaar: "ook met welk model/AI"): `llm_config.provider_talkshow`, op
     /admin/llm-config naast de andere stappen (Haiku, Sonnet, Opus, Gemini, Mistral, DeepSeek). Start op
     `claude-code:haiku`; de drempel meet Haiku en Sonnet naast elkaar. Sonnet vraagt meer van het abonnement
     (daarom staat sinds 2026-10-14 alles op Haiku).
   - Een naam bij een uitspraak alleen als titel of beschrijving die naam noemt, of als de spreker in de
     ondertiteling vlak ervoor bij naam wordt aangesproken. Anders "een gast" of "de presentator".
   - Namen gespeld zoals in titel en beschrijving.
   - Een beschuldiging komt nooit bij een naam waar de AI over twijfelt.
   - Parafrase, geen letterlijk citaat. Hoogstens één kort citaat (≤ 20 woorden) per uitspraak, met de tijd.
   - Alleen wat gezegd is; geen oordeel in de eigen stem.
6. **Het stuk.** Kop: de sterkste uitspraak met naam en programma. Tekst van 120–250 woorden. Daaronder de
   uitspraken: wie, kern, tijd. Elke uitspraak linkt naar `youtu.be/<id>?t=<seconden>`: de lezer hoort in één
   tik of het klopt. Erbij staat: "Geschreven door AI uit de automatische ondertiteling." (AI Act 50(4); nooit
   weglaten).
7. **Een nieuwe analyse starten is een schakelaar** (eigenaar: "maak ook togglebaar"). Sleutel
   `talkshow_reanalyse` in `llm_config`, schakelaar in Beheer. Het fragment staat hoe dan ook in een eigen blok
   "Aan tafel" op de eventpagina, in de Tijdlijn en onder "Alle bronnen en artikelen".
   - Uit (aanbevolen als start): een talkshow telt niet als "Nederlandse outlet die later kwam" in de Insight
     Backfill, en een item dat alleen een talkshow heeft krijgt geen analyse tot er een krant bij komt. De
     kritische analyse kost 22.000 output-tokens per keer.
   - Aan: de talkshow telt mee als outlet. De analyse leest het stuk en de talkshow staat in "Wie zegt wat?"
     met zijn gasten als sprekers. In de prompt staat bij dat artikel dat het een AI-stuk uit ondertiteling is.
   - Het model van de analyse blijft de keuze van de stappen Feitelijk en Kritisch op /admin/llm-config; er
     komt geen apart model voor analyses door een talkshow.
8. **Clustering blijft gelijk voor fragmenten die bij een item komen.** Zo'n stuk krijgt entiteiten (namen
   aantikbaar, "Wie is dit?") maar geen embedding in de index en telt niet mee in het centroid, net als een
   buitenlands artikel. Het verplaatst `last_updated_at` niet. Alleen een fragment dat een eigen item begint
   (schakelaar 2 aan) staat in de index. Meet na de test of kranten daardoor in een verkeerd item kwamen.
9. **Rem op YouTube.** Hoogstens 10 transcripts per ronde, 2 seconden ertussen. Bij de eerste weigering stopt
   de ronde en probeert de volgende het opnieuw (`talkshow_transcript_blocked` in de log). Blijft YouTube
   weigeren, dan is de uitwijk Gemini met de video-URL (officiële API; hoort ook wie er praat). Niet in fase 1.
10. **Welke programma's.** Eén blok per programma in `talkshows.yaml`. Start met Pauw & De Wit, Buitenhof,
    Nieuws van de Dag, Vandaag Inside en NPO Radio 1 (eigenaar: "ja doe die maar eerst"). Nieuwsuur en EenVandaag zijn reportages, BNR leest
    nieuws voor: later, na een eigen meting. Een nieuw programma eerst meten.
11. **Opslag.** De ondertiteling blijft lokaal (opslagregel): tabel `talkshow_transcripts`, alleen van
    gekoppelde fragmenten, 30 dagen. Het stuk en de uitspraken gaan naar Supabase.
12. **Pauze en kosten.** De job staat in `PAUSED_JOB_IDS`, staat standaard uit (`TALKSHOWS_ENABLED=false`) en
    krijgt geen voorrang op de nieuwspijplijn. Verwacht: 10–15 aanroepen per dag op Haiku (2.000–6.000 tokens
    invoer per fragment), 20–25 met schakelaar 2 aan, plus de analyses die schakelaar 7 start.

## Bouw

Volgorde: eerst 1–4, dan de drempel, dan pas 5–7.

1. **Feed.** `backend/app/data/talkshows.yaml` (naam, `channel_id`, omroep, `skip_titles`, `enabled`) en
   `backend/app/feeds/talkshows.py`. Het lezen van een kanaalfeed staat al in
   `backend/app/feeds/eenblikopdenos.py` (`_parse_entry`); de opzet met één yaml-blok per outlet in
   `backend/app/feeds/foreign.py` en `backend/app/data/foreign_feeds.yaml`.
2. **Transcript.** `youtube-transcript-api` in `requirements.txt`. Eén functie die de Nederlandse ondertiteling
   geeft als regels met tijd, en voor de prompt als tekst met elke ~30 seconden een tijdmerk (`[12:30]`).
3. **Dienst.** `backend/app/services/talkshows.py`, naar het voorbeeld van
   `backend/app/services/foreign_feeds.py` (`Candidate`, `Judgement`, `build_prompt`, `parse_verdict`, het
   bestand met eerdere "nee"s: hier `data/talkshow_state.json`, 72 uur). Kandidaten uit `shared_vector_index`
   (nooit een eigen `VectorIndexService()`). Provider: `llm_config.provider_talkshow`, anders die van de
   event-toewijzing, via `backend/app/llm/providers.py`. In de prompt geen `\n` in het JSON-schema (regeleinden
   in woorden beschrijven).
4. **Opslaan.** Een artikel met `source_name` = het programma, `content` = het stuk,
   `source_metadata.talkshow = {video_id, duur, omroep, uitspraken: [{spreker, rol, kern, citaat, t}], ai: true}`,
   meteen gekoppeld in `event_articles`. Het artikel bestaat alleen als het oordeel een item gaf, dus er zijn
   geen losse talkshowartikelen. Controleer dat de catch-up en de event-toewijzing het niet oppakken
   (`backend/app/services/enrich_service.py:82` en `:111`, `backend/app/services/event_service.py:453` en
   `:1305` kiezen nu op `is_international`): sluit artikelen met `source_metadata.talkshow` daar uit en laat de
   dienst zelf de entiteiten bepalen. Migratie 028 (lokaal): `talkshow_transcripts`. `articles.source_metadata`
   wordt al gepubliceerd; controleer de `skip` in `backend/app/services/publish_service.py`.
5. **Job en beheer.** Job "Talkshows", elke 15 minuten, in `PAUSED_JOB_IDS`
   (`backend/app/core/scheduler.py`); `POST /admin/trigger/talkshows?dry_run=true&max_asks=10`;
   `TALKSHOWS_*` in `backend/app/core/config.py` en `.env.example`. De twee schakelaars
   (`talkshow_start_items`, `talkshow_reanalyse`) staan in `llm_config` en lezen bij elke ronde, zonder
   herstart; in Beheer (`frontend/app/admin/page.tsx`) een blok "Talkshows" met beide, via de backend
   (`/admin/llm-config/<sleutel>`: anon leest `llm_config` niet). `provider_talkshow` komt op
   `frontend/app/admin/llm-config/page.tsx` (`STEP_LABELS` en de knoppen per stap). De Insight Backfill
   (`backfill_missing_insights` in `backend/app/services/insight_service.py`) leest `talkshow_reanalyse`. Tests:
   `backend/tests/unit/test_talkshows.py` (feed, tijdmerken, oordeel lezen, naamregel, rem).
6. **Website.** Blok "Aan tafel" op de eventpagina, in de stijl van Epic 14 (geen kaarten op elkaar, geen
   hoofdletterkoppen): per programma de uitspraken met spreker, kern en tijd-link, plus de AI-regel. In de
   Tijdlijn het moment van uitzending. Onder "Alle bronnen en artikelen" een pil "talkshow". Typen in
   `frontend/lib/types.ts`. Geen AI aan de kant van de lezer.
7. **Documentatie.** Regel in `CLAUDE.md` (jobtabel, pauzelijst, admin-trigger) en deze story naar de epic.

## Drempel (vóór de website)

`scripts/measure_talkshows.py`, naar `scripts/measure_foreign_match.py`. De database heeft nieuws tot
2026-11-19; neem de fragmenten van 16–19 november van de vijf startprogramma's (ongeveer 60). De lijst met
video's en datums komt van `yt-dlp` in een losse omgeving (geen afhankelijkheid van de backend), langzaam.
Twee blinde beoordelaars, elke keer een verse steekproef.

| Wat | Drempel |
|---|---|
| Het fragment gaat over het item waar het bij kwam | ≥ 90 % van de koppelingen |
| Gevonden van de fragmenten die bij een item horen | melden (verwacht rond 70 %) |
| Elke uitspraak staat in de ondertiteling rond de genoemde tijd (± 30 s) | ≥ 95 % |
| De naam bij een uitspraak volgt uit titel, beschrijving of aanspreking | ≥ 95 % |
| Beschuldiging bij een verkeerde naam | 0 |
| Sprekers gecontroleerd met geluid: Gemini met de video-URL als tweede lezer, 15 fragmenten (gratis laag: 20 per dag) | overeenstemming melden; onder 90 % alleen namen uit titel en beschrijving |
| Haiku naast Sonnet op dezelfde fragmenten (`provider_talkshow`) | alle rijen hierboven per model melden; Sonnet alleen als Haiku een drempel mist en Sonnet hem haalt |
| Eigen items (schakelaar 2 aan): het fragment brengt nieuws, geen anekdote of promotie | ≥ 90 % van de begonnen items |
| Eigen items: er bestond geen item over hetzelfde nieuws | ≥ 90 % |
| Aanroepen en tokens per dag, per stand van de schakelaars | melden |

Haalt de naamregel de drempel niet aan tafels met veel gasten (Vandaag Inside, Nieuws van de Dag), dan gaan
die programma's eruit of krijgen ze alleen "aan tafel bij …" zonder namen per uitspraak.

## Gebouwd (2026-11-30/12-01)

Backend:
- `backend/app/data/talkshows.yaml` (vijf programma's, `skip_titles` voor podcasts en anekdotes),
  `backend/app/feeds/talkshows.py` (kanaalfeed, ondertiteling, tijdmerken), `backend/app/services/talkshows.py`
  (de ronde), `backend/app/services/talkshow_flags.py` (de schakelaars en "is dit een talkshowstuk").
- Twee stappen in plaats van één aanroep (volgt uit het opdelen): `talkshow` deelt de video op en schrijft per
  onderwerp het stuk (`generate_json`, schema `TalkshowSplit`); `talkshow_match` kiest per onderwerp het item
  (`REASON`/`VERDICT`, zoals Foreign Feeds). Beide kiesbaar op /admin/llm-config, standaard `claude-code:haiku`.
- De namenregel staat ook in de code, niet alleen in de prompt: `allowed_speaker` (achternaam in titel of
  beschrijving, of de voornaam los met een aanspreekwoord vlak ervoor; "Dilan Yeşilgöz blijft VVD-leider" is geen
  aanspreking), `_checked_headline` ("Thierry Baudet bij Pauw & De Wit:" wordt "Pauw & De Wit:" als de video hem
  niet als gast noemt) en `quote_in_captions` (60 % van de woordparen rond de tijd).
- Gekoppeld stuk: artikel met `source_metadata.talkshow`, `summary` = het stuk (anon leest `content` niet),
  `enriched_at` gezet zonder embedding, het type van het item, entiteiten, en een exploration-refresh van het item.
- Met `talkshow_start_items` aan: het stuk gaat de gewone weg (`enrich_by_ids`, `EventService.assign_article`), die
  het alsnog bij een item kan zetten. Zonder oordeel (provider faalt) of zonder budget wacht het onderwerp: nooit
  een eigen item, anders staat hetzelfde nieuws twee keer in de app.
- `talkshow_reanalyse` uit: de prompt-bouwer slaat talkshowstukken over, de backfill telt ze niet als later
  gekomen outlet en analyseert geen item met alleen een talkshow, en de event-toewijzing start geen analyse voor
  een talkshowstuk. Aan: de analyse leest ze met `TALKSHOW_NOTE` (verslag uit ondertiteling, geen bevestiging).
- Bias per zin (batch en op verzoek) en de herclassificatie slaan talkshowstukken over.
- Job "Talkshows" (in `PAUSED_JOB_IDS`), `POST /admin/trigger/talkshows`, `TALKSHOWS_*`, migratie 029
  (`talkshow_videos`, lokaal; gedraaid), vier `llm_config`-sleutels (geseed lokaal: `talkshow_start_items=true`,
  `talkshow_reanalyse=false`). 24 tests in `backend/tests/unit/test_talkshows.py`.

Website (in plaats van na de drempel tegelijk gebouwd; staat pas iets op de site als de job aan staat):
- Blok "Aan tafel" op de eventpagina (`components/explore/talkshow/AanTafel.tsx`) tussen de vragen-tabs en "Wie
  zit erachter?": per programma de kop met link naar het moment, het stuk, de uitspraken met tijd-pil, en "Geschreven
  door AI uit de automatische ondertiteling.".
- Tijdlijn ("Pauw & De Wit bespreekt het"), pil "talkshow" onder "Alle bronnen en artikelen", het stuk in het
  artikelvel. In "Wie zegt wat?" staat een talkshow alleen als de analyse zijn video noemt
  (`buildExploreInput`, `talkshowOutlets`).
- Beheer: blok "Talkshows" met de twee schakelaars (`components/admin/TalkshowSwitches.tsx`); /admin/llm-config
  toont `provider_talkshow` en `provider_talkshow_match`.

Rooktest (2026-12-01, `scripts/measure_talkshows.py`, Haiku, 5 video's van Pauw & De Wit en Buitenhof van
16–19 november, kandidaten zoals ze 24 uur na de video stonden):
- Eerste versie: 18 onderwerpen, de Zembla-uitzending in 6 stukken; Haiku zei "geen item" bij het cellentekort
  ("Eindverlof voor gevangenen wordt verruimd" stond erbij) en bij het crisisoverleg (het item meldde de uitkomst);
  koppen als "Thierry Baudet bij Pauw & De Wit" (een fragment, geen gast).
- Na de aanpassing (één affaire = één onderwerp; dezelfde zaak een stap eerder of later is hetzelfde nieuws;
  uitleg van een deskundige is geen nieuws; de kopregel): 12 onderwerpen, 9 gekoppeld (cellentekort bij "Gevangenen
  tot vier weken eerder vrij door cellentekort", Zembla één stuk, crisisoverleg bij "Coalitie D66, VVD en CDA nog
  niet uit de crisis"), 3 wachten (Buitenhof over China in het algemeen), geen eigen items. Twijfel: de
  chipexport bij "Jensen Huang moet Amerikaans Congres te woord staan".
- Kosten: 17 aanroepen voor 5 video's (één om op te delen, één oordeel per onderwerp met kandidaten), 70–210 s
  per video. Met ongeveer 17 nieuwe video's per dag van de vijf programma's is dat zo'n 50–60 aanroepen per dag op
  Haiku, meer dan de 10–15 uit het plan (die rekende met één aanroep per fragment).

Drempel (2026-12-01, Haiku, 41 video's van alle vijf programma's van 16–19 november, 68 onderwerpen, 106
aanroepen; twee blinde beoordelaars op Sonnet, elk alle 68):
- Koppeling goed: 88,4 % en 90,7 % (drempel 90 %). De fouten: Nieuws van de Dag (bellers, meningen) bij een item
  over een andere zaak binnen hetzelfde thema (Zembla/FVD), en twee keer algemeen napraten over de crisis bij "D66'er
  De Graaf wil geen verkiezingen".
- Gemist (geen item terwijl een kandidaat hetzelfde nieuws was): 1 en 4 van 25.
- Uitspraken in de ondertiteling: 96,7 % en 98,9 % (drempel 95 %). Fout: een beller of een Kamerfragment aan de
  verkeerde spreker. Namen toegestaan: 99,1 % en 100 % (drempel 95 %). Beschuldigingen onder een verkeerde naam: 0.
- Eigen items (12): volgens beide beoordelaars maar 4–5 nieuws (de rest meningen van Nieuws van de Dag, Vandaag Inside
  en Bureau Buitenland, de BMW van de premier, Sinterklaas), en bij 5–6 bestond al een item dat niet bij de
  kandidaten stond (Van Baarle "Wegwezen", cellentekort, Sinterklaas, Shenzhen-top). De gewone toewijzing had een
  deel daarvan misschien nog gevonden (niet gemeten: de proef draait die weg niet).
- Fout in de kop: het kanaal van Vandaag Inside zet ook De Oranjezondag online; die koppen zeggen "bij Vandaag Inside".

Koppeling verbeterd (2026-12-01, eigenaar: "een mening gaat over een nieuwsevent, dan hoort die bij dat event"):
- De zoektocht miste items: een gesprek is een mening, een krantenbericht meldt het feit, en hun embeddings liggen
  verder uit elkaar dan die van twee berichten. Naast de drie dichtstbijzijnde items komen nu hoogstens drie items
  mee waarvan een krantenkop drie of meer onderscheidende woorden deelt met het onderwerp (`TITLE_MIN_SHARED`,
  `TITLE_TOP_N`, `_title_matches`; zoals `LLM_ASK_TITLE_WORDS_ALONE` in de event-toewijzing). Op de oordelen van de
  beoordelaars: het goede item bij de kandidaten voor 42 van 44 onderwerpen in plaats van 39, gemiddeld 3,4
  kandidaten per vraag.
- Regel in het oordeel: een item over één uitspraak of één zijpad past alleen als het gesprek daarover gaat; praten
  over de affaire als geheel hoort bij het item over de affaire zelf (`WHICH ITEM`).
- Een video van een ander programma op hetzelfde kanaal krijgt die naam (`programmes` in `talkshows.yaml`,
  `Talkshow.for_video`: De Oranjezondag op het kanaal van Vandaag Inside).
- Opnieuw gemeten op dezelfde 68 onderwerpen (alleen het oordeel opnieuw: `measure_talkshows.py rematch`, 66
  aanroepen; de 19 veranderde onderwerpen blind door twee beoordelaars): koppeling goed 97,7 % bij beide (was 88,4 %
  en 90,7 %), 44 gekoppeld. Van de 11 die nog een eigen item zouden beginnen zijn er 2–3 nieuws en bestond bij 5–6 al
  een item; geen enkel is volgens beide nieuws zonder item. Nog gemist: het gesprek over de box 3-deal (item
  bestond), Wierd Duk over Van Baarle (geen gedeelde kopwoorden), de motie-Bikker bij "De Graaf wil geen
  verkiezingen" (door de nieuwe regel afgewezen; één beoordelaar vond het hetzelfde).

Op de site (2026-12-01, eigenaar): de 44 gekoppelde stukken van 16–19 november zijn echt weggeschreven (lokaal en
Supabase, één `publish_once`, geen AI). "Wie zegt wat?" heeft nu een groep "Aan tafel": per programma wat de tafel
besprak en de sprekers met naam uit de uitspraken van het stuk, elk met wat ze zeiden en een link naar het moment
(`Speaker.atTable`, groep `talkshow` in `figure.ts`; zonder analyse, dus ook met `talkshow_reanalyse` uit). Ze staan
ook onder "Wie praat?". Een programma toont zijn eigen logo in plaats van dat van YouTube: de afbeelding van zijn
YouTube-kanaal (`SOURCE_LOGOS` in `frontend/lib/format.ts`). Eerst was dat het logo van de site van de omroep, maar
Nieuws van de Dag stond in de yaml onder de verkeerde omroep (Ongehoord Nederland; het is SBS6, hersteld) en de site
van SBS6 geeft het logo van Kijk.

Bron in de hele analyse (2026-12-01, eigenaar: "ze moeten gewoon meedoen met de hele analyse, dus ook in de
samenvatting, behandeld als bron; de missie van Pluriformiteit is een zo pluriform mogelijk beeld van events"):
`talkshow_reanalyse` staat aan (standaard en lokaal). Proef op item 11353 (vier talkshows): de samenvatting noemt
wat aan elke tafel gezegd is ("Albert Verlinde verwijt in Vandaag Inside …"), de talkshows staan in alle vier de
invalshoeken, vier sprekers en vijf beweringen komen uit de talkshows; 353 s op Haiku. De analyses van de andere 28
items met een stuk zijn daarna opnieuw gemaakt. Kosten bij een draaiende job: één nieuwe analyse per item waar een
talkshow bij komt (de backfill wacht 30 minuten na de vorige analyse).

Tussen de bronnen (2026-12-01, eigenaar: "als talkshows worden behandeld net als andere bronnen dan moet ook niet
meer de aan tafel staan maar gewoon bij de rest van de bronnen"): het blok "Aan tafel" en de eigen groep in "Wie zegt
wat?" zijn weg. Een talkshow is altijd een outlet in `input.outlets` (`talkshowOutlets` bestaat niet meer), ook
voordat de analyse hem las (dan met de kop van het stuk, zoals een krant die later aanschoof). De sprekers met naam
uit de uitspraken blijven sprekers van die outlet. Het stuk met alle uitspraken en hun moment staat in het
artikelvenster (`talkshow/Statements.tsx`), te openen vanuit de kaart van de talkshow en vanuit "Alle bronnen en
artikelen". De kaart zegt "Wat werd gezegd bij …?" en "fragmenten". De Tijdlijn houdt de regel "… bespreekt het".

Nog te doen: beslissen over `talkshow_start_items` (beide metingen zeggen uit), dan
`TALKSHOWS_ENABLED=true` en een herstart.

Oorspronkelijk nog te doen: de drempel hierboven (ongeveer 60 video's van 16–19 november, Haiku en Sonnet, twee blinde
beoordelaars: `list` → `run` → `packets` → `score`), daarna `TALKSHOWS_ENABLED=true` en een herstart.

### Reconstructie en meningen (2026-12-02)

De eigenaar zag bij nieuwsitem 11353 een detail uit Vandaag Inside (iemand belde vijf keer met Denk en werd één keer
teruggebeld) alleen onder "Klopt het?" staan en niet in de samenvatting: "ik wil een pluriforme reconstructie uit alle
bronnen", en daarna: "een reconstructie van de gebeurtenis vs de meningen erover".

- `prompt_factual` punt 7: de samenvatting heeft twee delen. Eerst de reconstructie uit alle bronnen, met elk detail
  van de toedracht dat een bron geeft, ook als maar één bron het heeft (met die bron en haar voorbehoud). Dan onder het
  vaste kopje "Wie vindt wat?" de meningen (wie, wat die is, waar het stond of klonk) en de verschillen in nadruk.
  Geldt voor alle bronnen, niet alleen talkshows. Database en template zijn gelijk.
- `TALKSHOW_NOTE`: wat aan tafel over de toedracht wordt verteld hoort in de reconstructie, een oordeel bij de meningen.
- Namen: het stuk van Vandaag Inside had "Kuzu Mans" in de lopende tekst, een naam die de ondertiteling verkeerd
  verstond; die kwam in de eerste proef in de samenvatting. De analyse krijgt nu per stuk de gecontroleerde sprekers
  ("Sprekers aan tafel") en schrijft een naam die alleen in de tekst van het stuk staat als wat die persoon is.
  Open: dezelfde controle bij het schrijven van het stuk zelf (`talkshows.py` controleert nu alleen sprekers en kop).
- Uitkomst: de 29 nieuwsitems met een talkshow zijn opnieuw geanalyseerd en gepubliceerd. Alle 29 hebben de twee
  delen en noemen hun talkshow; geen zinnen meer over wat ontbreekt. Bij 12301 staat een mening (Henk Kamp in Nieuws
  van de Dag) in de reconstructie; 11869 en 11965 noemen de talkshow ook alleen daar (niet nagelezen). De
  samenvattingen zijn gemiddeld een derde langer. De oude teksten zijn niet bewaard in de database.
- Idee van de eigenaar, niet gebouwd: "misschien dat verschil feit en mening helemaal in de kern moet zitten van alles".

## Vervolg: alternatieve tafels en lange afleveringen (plan en bouw 2026-12-06, staat uit)

Vraag van de eigenaar (2026-12-06): "Kunnen we ook alternatieve talkshows toevoegen die nieuws events bespreken?
Lighthouse tv, nieuwe wereld, blckbx.. niet interviews maar de reguliere nieuws van de week achtige gesprekke.. of
andere gesprekken waarin events worden besproken van laatste week/maand", en: "en nog meer talkshows die we in het
spectrum missen?". Op het voorstel om stap 1 en 2 hieronder in dit plan te zetten zei hij "ok", daarna "ja n bouw
het plan". Welke programma's erin komen heeft hij niet apart gekozen; de keuze hieronder is mijn aanbeveling, en
alle zeven staan uit.

### Gekeken (2026-12-06, zonder AI)

Per kanaal de feed (de 15 nieuwste video's) en van twaalf video's de ondertiteling. Daarna weigerde YouTube
ondertiteling vanaf deze Mac (na die twaalf en ongeveer negentig andere verzoeken in een half uur); wat daarna op de
lijst stond is niet gemeten. De indeling van links naar rechts hieronder is een inschatting uit titels, geen meting.

| Programma | Kanaal | Abonnees | Wat het plaatst | Gemeten lengte | Ondertiteling |
|---|---|---|---|---|---|
| Lighthouse TV | `UC6vqY5MPOZuv94tvJlxgWag` | 81.000 | Een wekelijkse tafel (2 december: De Hond, VVD, Woo, EU-sancties) en daaruit vier fragmenten per onderwerp; verder interviews, de reeks ProPrivacy en promo's | tafel 89 min (16.600 woorden), fragment 6 min | Nederlands, automatisch |
| blckbx | `UCf4SA-3i1MCLPmNjtNHcm1Q` | 198.000 | "blckbx today" met "Nieuws van de week" (donderdag), losse stukken per onderwerp, "Nieuws vd week" apart, de interviewreeks Soul Session | today 105 min (20.500 woorden), stukken 17 en 18 min | Nederlands, automatisch |
| De Nieuwe Wereld | `UC2LdCiAsuXTM5KxqScV_V8g` | 156.000 | "Nieuws van de Week" (weekend; YouTube heeft deel 1, deel 2 staat op de eigen site), "DNW Politiek" (wekelijks), verder gesprekken over filosofie, gezondheid en wetenschap | DNW Politiek 100 min (19.300 woorden) | DNW Politiek: ja. Nieuws van de Week: stond uit bij de ene aflevering die bekeken is |
| Ongehoord Nederland | `UCa5LuiFv7dUnSF8oxMoxoVw` | niet gezien | Fragmenten van Ongehoord Nieuws per onderwerp, korte stellingen, promo's | 11 en 16 min | Nederlands, automatisch |
| Left Laser | `UCZU-vIoeB1e3by8mVaVLwIg` | 105.000 | Eén video per onderwerp, twee tot drie per week, 100.000 tot 290.000 keer bekeken. Commentaar van een presentator, geen tafel | 15 min | Nederlands, automatisch |
| Wynia's Week | `UC6EOT4o9SfAyVimCuDGwpyQ` | 16.700 | Elke woensdag één gesprek met één gast | 39 min | Nederlands, automatisch |
| Café Weltschmerz | `UClK9f1anqhuSaqDN5YE-wfw` | 7.200 | "Weekoverzicht" van Willem Engel en Jeroen Pols, "De Andere Tafel", columns | Weekoverzicht 105 min (16.100 woorden) | Nederlands, automatisch |
| Eva | `UCsc-k4PRY4OmLWpCXTPvdvw` | 23.000 | Fragmenten per gast (3 december: de minister van Infrastructuur over de VVD), muziek, shorts | niet gemeten | niet gemeten |

Niet gemeten (YouTube weigerde): NieuwRechts `UC1Hc9h4-78v9k4wwq6sHOyQ` (15.800; ongeveer wekelijks een nieuwsvideo),
Dwarsnieuws van Marianne Zwagerman `UClvrvhS6AC2nZjIndmUIUxA` (51.000; peilingen en commentaar), GeenStijl
`UCE51aiJ30nQY14kFY021urg` (192.000; vooral fragmenten uit de Kamer), De Telegraaf `UC1Et9K-hHf-P_LzQkE_Q3Jw`
(fragmenten uit eigen podcasts tussen nieuwsvideo's), Follow the Money `UCKG_iuuTgvIFfjkVaKVtnBA` (13.200; "FTM25",
een weekoverzicht, 300 tot 500 keer bekeken), NRC `UCXlWdChHkYjxUE3choig2Rw` (uitleg en podcasts).

Afgeraden: Blue Tiger Studio `UCuwWXfh9Dk5OD6sdzSOcYiQ` (onregelmatig, titels als "Zijn de Israëli-Khazaren verre-want
aan Dzjengis Khan?"), het kanaal van Forum voor Democratie (een partij met Kamerfragmenten, geen tafel), PowNed
(amusement en misdaad), De Balie (thema-avonden), Omroep ZWART (geen actueel nieuws), De Andere Krant (columns), Indepen
(laatste video februari 2026). Niet gevonden: een kanaal van WNL dat nog plaatst, Bar Laat, EO.

Wat dit zegt:

- De vaste nieuwstafels van deze kanalen duren 89 tot 105 minuten. `talkshows_max_minutes` is 30 en de AI leest
  hoogstens 60.000 tekens (`TRANSCRIPT_PROMPT_CHARS`); een aflevering is 100.000 tot 125.000 tekens.
- Lighthouse TV, Ongehoord Nederland en blckbx knippen zelf fragmenten per onderwerp, Left Laser maakt één onderwerp
  per video: die passen in wat er staat.
- De beschrijving noemt wie aan tafel zit (Lighthouse TV, blckbx, De Nieuwe Wereld), dus `allowed_speaker` heeft wat
  het nodig heeft. De ondertiteling verstaat ook hier namen verkeerd ("Winias Week", "BlackBox").
- Een weektafel bespreekt nieuws van de hele week; de app zoekt kandidaten in het nieuws van 72 uur (`DUTCH_WINDOW`).
- Links van het midden is er weinig gevonden: Left Laser en Follow the Money.

### Stap 1: de fragmenten (alleen `talkshows.yaml`, geen code)

Vijf blokken, elk `enabled: false` tot de meting de drempel haalt: Lighthouse TV, blckbx, Ongehoord Nederland, Left
Laser, Eva. De lange afleveringen vallen vanzelf af (`too_long`).

- `skip_titles`, na te lopen bij de meting: Lighthouse TV `ProPrivacy`, `Insiders`, `documentaire`; blckbx
  `Soul Session`; Ongehoord Nederland `morgen in Ongehoord Nieuws`; Eva `#shorts`.
- Per programma een regel in `SOURCE_LOGOS` (`frontend/lib/format.ts`), de afbeelding van het kanaal.
- Left Laser heeft geen tafel en geen gasten: nagaan of het stuk de presentator als spreker krijgt of "een gast"
  (de naam moet uit titel of beschrijving komen).
- Meten met `scripts/measure_talkshows.py` en de drempel van dit plan (≥ 90 % van de koppelingen goed, ≥ 95 % van de
  uitspraken in de ondertiteling, ≥ 95 % van de namen uit titel, beschrijving of aanspreken, 0 beschuldigingen bij een
  verkeerde naam). Kan pas als het nieuws weer loopt: er is nu niets van na 19 november om aan te koppelen.
- Een onderwerp van zo'n tafel zonder nieuwsitem begint er geen: `talkshow_start_items` uit (die beslissing stond al
  open, en geldt voor alle programma's tegelijk).

### Stap 2: lange afleveringen en nieuws van de week (code)

Voor blckbx today, de tafel van Lighthouse TV, DNW Politiek en het Weekoverzicht van Café Weltschmerz.

1. **Per programma twee velden** in `TalkshowConfig` en `Talkshow` (`backend/app/feeds/talkshows.py`):
   `max_minutes` (anders `talkshows_max_minutes`) en `news_days` (anders 3). Een kanaal met fragmenten én een lange
   tafel krijgt zo niet vanzelf alles.
2. **Een lange aflevering in delen.** Waar nu `too_long` valt (`talkshows.py`, na `duration_of`): is de video langer
   dan 30 minuten en staat het programma het toe, dan gaat de ondertiteling in delen van hoogstens 25 minuten naar de
   AI, elk met een eigen aanroep en de tijden van de hele video. De delen knippen op een stilte of een regel
   ondertiteling, niet midden in een zin. Twee onderwerpen uit naburige delen die bij hetzelfde nieuwsitem uitkomen,
   worden één stuk. `MAX_TOPICS` (6) geldt per deel. Een aflevering van 100 minuten kost vier aanroepen voor het
   opdelen en één oordeel per onderwerp; `talkshows_max_asks` (20 per ronde) moet een aflevering in één ronde afmaken
   of de rest onthouden.
3. **Nieuws van de week.** `DUTCH_WINDOW` wordt per programma (`_title_matches`, `_load_candidates`): 7 dagen voor
   een weektafel. Nagaan of de gedeelde vectorindex items van 7 dagen teruggeeft (`query_candidates`). Geen maand:
   nieuws dat 14 dagen stil ligt wordt gearchiveerd en gearchiveerde items zijn geen kandidaat.
4. **Opnieuw meten**, apart van stap 1: een ruimer venster geeft meer items die op elkaar lijken, en een onderwerp
   in een lange tafel is korter en losser dan een fragment. Zelfde drempel.
5. De Nieuwe Wereld: eerst nagaan of "Nieuws van de Week" vaker zonder ondertiteling staat; zo ja, dan alleen
   DNW Politiek.

Niet in dit plan: Wynia's Week (één gast, eerder een interview) en de kanalen die niet gemeten zijn.

### Gebouwd (2026-12-06)

- `backend/app/data/talkshows.yaml`: Lighthouse TV, blckbx, Ongehoord Nederland, Left Laser, Eva, De Nieuwe Wereld
  en Café Weltschmerz, elk `enabled: false`, met de `skip_titles` van stap 1 (blckbx: `in Soul Session`, want de
  titel van blckbx today kan "Soul Session blikt terug" bevatten). Hun logo's staan in `SOURCE_LOGOS`.
- Per programma (`TalkshowConfig`/`Talkshow` in `backend/app/feeds/talkshows.py`): `max_minutes`, `news_days`
  (hoogstens 7, `NEWS_DAYS_MAX`) en `long_match`. Dat laatste staat niet in het plan: een reguliere expressie op titel
  en beschrijving, alleen die video's mogen langer zijn dan 30 minuten. Zonder dat zou De Nieuwe Wereld ook elke
  lezing over filosofie of gezondheid van 100 minuten in vier aanroepen lezen. Ingevuld voor blckbx
  (`(blckbx|blcbkx) today|nieuws van de week|nieuws vd week`), De Nieuwe Wereld (`NvdW|Nieuws van de Week|DNW
  Politiek`) en Café Weltschmerz (`Weekoverzicht`). Lighthouse TV heeft geen vaste titel voor de tafel: daar mag elke
  video tot 110 minuten, en het voorfilter (zonder nieuwsitem in de buurt geen ondertiteling, geen AI) houdt de
  interviews tegen. Na te lopen bij de meting.
- `sections()` (`backend/app/feeds/talkshows.py`): een hele aflevering in gelijke delen van ongeveer 25 minuten
  (`SECTION_SECONDS`), elke knip vóór de regel met de langste stilte binnen 90 seconden (`SECTION_LOOK_SECONDS`). Een
  aflevering van 100 minuten geeft vier delen.
- `process_video` (`backend/app/services/talkshows.py`): elk deel een eigen aanroep met "part k of n" en de tijden van
  de hele video (`split_prompt(section=…)`); `build_parts(span=…)` houdt de tijden binnen het deel. Daarna eerst alle
  oordelen (`decide_part`), dan het samenvoegen (`join_at_cuts`: het laatste onderwerp van een deel en het eerste van
  het volgende worden één stuk als ze bij hetzelfde nieuwsitem uitkomen), dan het schrijven (`write_part`).
  `place_part` doet nog hetzelfde voor één onderwerp (het opnieuw vragen, het meetscript).
- Budget: past het aantal delen niet meer in de aanroepen van deze ronde, dan bewaart de video zijn ondertiteling met
  status `waiting_budget` en gaat de volgende ronde meteen verder. Ook een video waarvan het opdelen mislukte, leest bij
  de nieuwe poging de bewaarde ondertiteling in plaats van YouTube opnieuw te vragen.
- Kandidaten: `candidates(window=…)` met het venster van het programma (`Talkshow.news_window`; anders 72 uur), ook
  bij het opnieuw vragen en in `scripts/measure_talkshows.py`.
- Tests (`backend/tests/unit/test_talkshows.py`, 35 groen, 8 nieuw): de lijst (zeven uit), `news_days` hoogstens 7, knippen bij
  de stilte, de prompt van een deel, een aflevering van 66 minuten in drie delen met één onderwerp over de knip als één
  stuk, `long_match`, wachten op ruimte zonder YouTube opnieuw te vragen, nieuws van vijf dagen oud alleen met een
  weekvenster, `join_at_cuts`.
- Niet gedaan: de meting. Het nieuws staat op pauze (niets na 19 november om aan te koppelen) en YouTube weigerde op
  2026-12-06 ondertiteling vanaf deze Mac. Pas na de meting gaat een programma aan, per programma met `enabled: true`.

### Op de site gezet (2026-12-07, eigenaar: "ik wil het in de events zien net als de andere bronnen en talkshows")

Het nieuws staat op pauze, dus zonder de backend: de video's van 12 tot 19 november (39 van zes kanalen, uit de
videopagina's van de kanalen) door `process_video`, met de kandidaten zoals ze 24 uur na de video stonden en zonder
eigen items (ook al staat `talkshow_start_items` aan). Daarna de analyse van de items opnieuw en publiceren.

- 21 van de 39 gelezen; daarna weigerde YouTube. Niet gelezen: alle 14 van Lighthouse TV (ook de weektafel van 18
  november), 2 van De Nieuwe Wereld, 2 van Café Weltschmerz. De lijst en het logboek staan in de scratchpad van die
  sessie; een volgende poging slaat over wat gelezen is.
- Gekoppeld, 6 stukken in 6 items: blckbx bij 11353 (kabinetscrisis) en 12832 (klimaattop Antalya), Ongehoord
  Nederland bij 12301 (kabinet gaat door met Buma) en 12402 (VVD en het mkb-pakket), Eva bij 11528 (coalitie gaat door)
  en 12025 (Jamai Loman). De zes analyses zijn opnieuw geschreven (12 Haiku-aanroepen) en noemen hun tafel, zonder
  "het verslag"; gepubliceerd. Op de lokale site (390 px) staan ze bij de bronnen en in de samenvatting.
- Eva zet bij de meeste fragmenten de ondertiteling uit (3 van 5: `TranscriptsDisabled`).
- Niet gemeten of nagelezen: of elke uitspraak bij de goede persoon staat.

### Veel bekeken erbij (2026-12-07, eigenaar: "ja voeg de aanraders maar toe en leftlaser")

Vraag: "nog andere talkshows die belangrijk zijn voor de pluriformiteit?", en "Of veel bekeken worden". Van 32
kanalen de feed gelezen (de 15 nieuwste video's met het aantal keer bekeken) en van vijf de lengte van negen video's
(videopagina); geen ondertiteling, die weigerde YouTube nog. Ter vergelijking het midden van wat aan staat: Vandaag
Inside 32.000, Nieuws van de Dag 22.000, Buitenhof 11.000, Pauw & De Wit 6.000, NPO Radio 1 4.000. Van de
alternatieve tafels Left Laser 127.000 (stond al in de lijst, uit), Eva 41.000, De Nieuwe Wereld 35.000, de rest
7.000-8.500.

Erbij, alle vijf `enabled: false` tot de meting, met een logo in `SOURCE_LOGOS`:

| Programma | Kanaal | Midden bekeken | Wat en hoe lang | In de yaml |
|---|---|---|---|---|
| WNL | `UCUSrVHoJrz68z3Q5qHZZC4w` | 8.000 | Elke dag fragmenten uit Goedemorgen Nederland en WNL op Zondag, 3-24 min | standaard |
| Lubach | `UCn7xknPbWDjGQCzBLhtubiA` | 215.000 (kabinetscrisis 1.050.000) | Satire, één onderwerp van de week, 23-25 min; seizoen weer vanaf februari 2027 | shorts, compilatie en Q&Arjen overgeslagen; `news_days` 7 |
| Dwarsnieuws | `UClvrvhS6AC2nZjIndmUIUxA` | 52.000 | "Dwars door de Politiek" (#DDDP) met de peiling, 56-90 min; commentaren 17-23 min | `max_minutes` 110, `long_match` #DDDP; `news_days` 7 |
| Wynia's Week | `UC6EOT4o9SfAyVimCuDGwpyQ` | 25.000 | Elke woensdag één gesprek over de politiek van de week, 31-70 min | `max_minutes` 75; `news_days` 7 |
| Boekestijn & De Wijk | `UCTaVBuh4oAbK7fYVSo4n3PQ` | 11.000 | Fragmenten uit de BNR-podcast over Oekraïne, Rusland, VS, Europa, 1-23 min, tot negen per dag | standaard |

Bij de meting nalezen: of een grap van Lubach als bewering in een stuk of in de reconstructie komt; of Boekestijn &
De Wijk met negen fragmenten per dag de 10 ondertitelingen per ronde opmaakt.

Niet erbij: GeenStijl (53.000; Kamerfragmenten met een eigen kop, geen gesprek: twijfel), partijkanalen (DENK TV,
PVV: alleen eigen Kamerleden), Nieuwsuur, NOS Stories, De Telegraaf, EenVandaag, Hart van Nederland en NieuwRechts
(al een bron, of reportage), Follow the Money (855), Even Tot Hier (vooral liedjes). Op1 plaatst sinds mei 2024
niets op zijn kanaal, Jensen sinds maart 2026. Links van het midden blijft dun: Left Laser en, als satire, Lubach.

### Ondertiteling via Gemini als YouTube weigert (2026-12-07, gebouwd)

Eigenaar: "we moeten wel de transcripts hebben", "ik kan zelf gewoon op youtube.. ja doe maar een andere optie maar
het moet wel gratis zijn", en over sites als youtube-transcript.io: "hoe moeilijk kan het zijn en die is ook gratis".

Gekeken:
- YouTube weigerde de ondertiteling sinds 12:42 en om 16:21 nog. Een echte browser (Playwright) kreeg op dezelfde
  aanvraag ook de pagina "Sorry...": de rem zit op dit adres, niet op de manier van vragen. Een video kijken gaat wel.
- youtube-transcript.io: gratis 25 transcripten per maand, zonder API, en de voorwaarden verbieden automatisch gebruik
  op het gratis plan.
- Whisper op deze Mac (Intel i7 uit 2017, geen bruikbare videokaart) is trager dan de video zelf duurt.
- Gemini 3.5 Flash leest een YouTube-link zelf (officiële API, gratis laag): WNL 12 min in 40 s, Lubach 25 min in
  91 s (138.000 videotokens bij lage resolutie), Left Laser 15 min in 43 s. De tekst woord voor woord met tijden en
  "eh". Een aanroep kreeg twee keer 503 (druk); 2.5 Flash Lite is er niet meer voor nieuwe gebruikers.

Gebouwd:
- `gemini_transcript` en `parse_timed_text` (`backend/app/feeds/talkshows.py`). Gevraagd zonder spreker. Een naam
  vooraan die er toch staat ("Ruud Koopmans:") en geluiden ("[Muziek]") gaan eruit, zodat een naam alleen uit titel,
  beschrijving of aanspreken komt, zoals bij de ondertiteling van YouTube. De video wordt gelezen tot een minuut na de
  lengtegrens, dus een te lange video kost niet zijn hele lengte en valt daarna af als `too_long`.
- In de ronde (`_fetch_lines`): weigert YouTube, dan gaat de rest van de ronde naar Gemini en niet meer naar YouTube.
  Staat de ondertiteling uit (`TranscriptsDisabled`, zoals bij Eva), dan ook. Ondertiteling die er nog niet is, wacht
  zoals eerst. Geen hele aflevering (een weektafel van 100 minuten past niet in de gratis minuut), dus Dwarsnieuws
  #DDDP, Wynia's Week en de weektafels wachten op YouTube.
- Hoogstens `talkshows_gemini_daily` (15) per dag van Google (middernacht Pacific), geteld in
  `data/talkshows_gemini_state.json` (niet in git), vóór de aanroep. De gratis laag geeft 20 per model per dag en de
  controle van Zoek met AI gebruikt hetzelfde model. Zegt Gemini 429 of 5xx, dan niet meer in die ronde. Elke
  aanroep staat in AI-gebruik (stap `talkshow_transcript`).
- Tests: 40 groen (5 nieuw). De tests lazen de echte sleutel uit de omgeving van de shell; `make_service` zet hem nu
  op niets.

YouTube liet op 2026-12-08 om 12:51 weer toe (de Mac sliep 's nachts; om 11:50 en 12:20 nog geweigerd). Van elk
nieuw kanaal één video: WNL 12 min automatisch, Dwarsnieuws #DDDP 90 min automatisch, Wynia's Week 39 min,
Boekestijn & De Wijk 23 min, Left Laser 15 min. Lubach gaf "geen ondertiteling": die heeft handgemaakte
ondertiteling onder `nl-NL`, en de app zocht alleen `nl`. Nu zoekt hij `nl`, `nl-NL`, `nl-BE` (`DUTCH_CODES`), en
`caption_text` maakt van handgemaakte regels gewone zinnen ("Goedenavond.Welkom" werd "Goedenavond. Welkom"). Bij WNL
verstond YouTube "meneer Bierenze" en Gemini "Meneer Berendsen".

Niet gemeten: of Gemini woorden verzint of weglaat. De controle dat een citaat rond zijn tijd in de tekst staat,
vergelijkt met wat Gemini schreef, niet met het geluid.

### Risico's van dit vervolg

- **YouTube weigert.** Na twaalf keer ondertiteling ophalen was het op 2026-12-06 al zover. Meer kanalen is meer
  verzoeken; de rem (10 per ronde, stoppen bij de eerste weigering) blijft, en de meting moet over dagen gespreid.
- **Beweringen die verder niemand heeft.** De samenvatting neemt elk detail mee dat een bron geeft, ook als maar één
  bron het heeft, met die bron en haar voorbehoud. Dat geldt dan ook voor deze tafels. Bij de meting nalezen hoe zo'n
  bewering in de reconstructie komt te staan, en of een beschuldiging aan een persoon met naam bij de goede spreker
  staat.

## Wie spreekt er, en herhalingen (2026-12-09, gebouwd)

Aanleiding (eigenaar): "Lighthouse TV vertelt in een uitzending dat de brug twee dagen achter elkaar met honderden
drones en raketten is bestookt … is er nog iemand in lighthouse tv.. een expert die dat zegt of is het nieuws wat
de presentator brengt?" Nagelezen in de ondertiteling: het is de aankondiging van het programma zelf (aflevering van
18 november, 52:38), zonder bron. De presentator leest daarna het LinkedIn-bericht van Destinus en een bericht van de
Russische ambassade voor; de gasten zijn een auteur en onderzoeksjournalist, een politiek analist en de oprichter van
het kanaal. Geen deskundige. Drie fouten aan onze kant:

- de samenvatting van bericht 12088 gaf de aankondiging aan "een gast";
- de stukken noemden bijna iedereen "een gast" (23 van de 68 stukken noemden niemand, bij Lighthouse TV 7 van 12),
  ook de presentator die een bericht voorleest;
- hetzelfde gesprek stond twee keer in de berichten 12088, 12208 en 11771: de aflevering en haar fragmenten van een
  dag later.

### Gebouwd

- **Soort uitspraak.** Elke uitspraak heeft een `soort`: eigen, aankondiging (de gesproken inleiding of voice-over
  van het programma) of voorgelezen (een bericht, verklaring of brief van iemand die niet aan tafel zit). Bij de
  laatste twee is er nooit een spreker met naam; de site toont "het programma" of "de presentator"
  (`QUOTE_KINDS`, `KIND_ROLES` in `backend/app/services/talkshows.py`). De prompt (`split_prompt`) heeft een blok WHO
  SPEAKS: wie de presentator is, dat een antwoord na "Wilma, waarom …?" van Wilma is tot de presentator zich tot een
  ander wendt, dat de presentator ook kan zeggen wie net sprak, en "een gast" als het niet te zeggen is. De kop is een
  eigen uitspraak van iemand aan tafel, nooit de aankondiging of iets voorgelezens. De tekst zegt bij elke bewering
  wie haar doet, met de functie waarmee het programma een gast aankondigt. De naamregel (`allowed_speaker`) is niet
  veranderd.
- **De analyse.** `TALKSHOW_NOTE` zegt: een aankondiging of een voorgelezen bericht schrijf je zo op, nooit als
  uitspraak van een gast; een voorgelezen bericht is van de afzender.
- **Herhalingen, zonder AI.** Een video wordt vergeleken met de ondertiteling van de andere gelezen video's van
  hetzelfde kanaal van zeven dagen ervoor of erna: reeksen van vijf woorden, een regel telt als herhaald bij 60 %
  van zijn woorden, gaten onder 30 s worden overbrugd, een stuk telt vanaf 60 s (`repeated_spans` in
  `backend/app/feeds/talkshows.py`). Wat herhaald is, wordt weggelaten; blijft er minder over dan
  `talkshows_min_seconds`, dan krijgt de video de status `repeat` en wordt hij niet gelezen. Een aflevering die na
  haar fragmenten komt, leest dus alleen wat nieuw is.

### Gemeten

Zonder AI op alle 64 opgeslagen video's: de fragmenten delen 72–81 % van hun reeksen met de aflevering, een promo
37–61 %, de andere 277 paren hoogstens 4 %. Met de regel: de vier fragmenten en de promo van 18-19 november zijn
`repeat` (2–12 s over); de aflevering na haar fragmenten houdt 811 s (de eerste twaalf minuten en wat losse stukken);
promo's en reclameblokken in oudere afleveringen vallen weg.

De nieuwe prompt op 27 opgeslagen video's (Haiku, 31 aanroepen, `scripts/measure_talkshow_speakers.py run`; niets
weggeschreven), oud en nieuw door elkaar en blind voorgelegd aan vier beoordelaars (Sonnet, elk een kwart):

| | oude stukken | nieuwe prompt |
|---|---|---|
| uitspraken | 288 | 285 |
| met naam: goed van beslist | 95,9 % (5 fout) | 98,3 % (2 fout) |
| "een gast": goed van beslist | 90,0 % | 94,9 % |
| aankondiging | — | 15 van 15 goed (1 onzeker) |
| voorgelezen | — | 5 goed, 1 fout, 1 onzeker |
| alles: goed van beslist | 93,8 % | 96,3 % |
| beschuldiging onder een verkeerde naam | 0 | 0 |

De twee fouten met naam zijn geen beschuldigingen (een opmerking over Europa bij de verkeerde gast, een zin van de
presentator bij Henk Kamp). Zwakke plek: een fragment dat aan tafel wordt afgespeeld (een Kamerdebat, een toespraak)
wordt soms nog "een gast" of "de presentator" (3 van de 10 fouten). Bij 45 van de 107 uitspraken van "een gast" was
volgens de beoordelaars te zien wie het zei; prompt en naamregel geven liever geen naam dan een verkeerde.

Eén video (Lighthouse TV, `VeMH6NOO0Kc`) kreeg in de eerste van zijn twee delen tien minuten minder stukken dan
eerst; de andere 26 houden dezelfde dekking (alles samen 94,7 % van de tijd, was 96,7 %). Nog eens gelezen (2
aanroepen) dekte die video alles: toeval in één antwoord, niet de prompt.

Niet opnieuw gemeten: of de onderwerpen nog bij het goede bericht komen (de drempel van 90 %). De koppelstap zelf is
niet veranderd.

### Hersteld (2026-12-09)

De stukken van de aflevering van 18 november in de berichten 12805, 12055, 11771 en 12088 hebben de tekst van de
nieuwe prompt (artikelen 113647, 113648, 113650, 113651). Een naam die alleen in de ondertiteling stond en verder in
geen enkel artikel ("Jesper Geurts"), is uit de tekst gehaald. De fragmenten 113641, 113642 en 113643 zijn weg uit
de berichten waar de aflevering al stond; 113640 blijft (in 11353 staat de aflevering niet) en 113649 ook (de nieuwe
indeling had dat stuk niet apart). De analyses van 12088, 11771, 12055 en 12208 zijn opnieuw gemaakt. De andere
talkshowstukken op de site houden hun oude tekst; nieuwe video's krijgen de nieuwe regels.

## Later (na fase 1, elk met een eigen meting)

- **De analyse leest de tafel.** De talkshow als outlet in "Wie zegt wat?", de gasten als sprekers; een bewering
  aan tafel naast wat de artikelen melden in "Klopt het?".
- **Wie zit waar aan tafel?** Uit de uitspraken, zonder AI: per programma welke personen, partijen en
  organisaties hoe vaak aanschuiven. Op de pagina van een naam: "te gast bij …". In het propagandamodel is dit
  contact, geen plek (Story 14.25): nooit onder "Wie zit erachter?".
- **Voorpagina.** Een pil "Besproken bij Pauw & De Wit en Buitenhof" en een filter, zoals "Alleen met Al
  Jazeera" (`frontend/lib/foreign-outlets.ts`).
- **Uit de talkshow in de krant.** Een uitspraak aan tafel die de volgende dag in artikelen staat, woord voor
  woord vergeleken zoals bij persberichten (`backend/app/services/official_sources.py`). Eerst meten: de
  ondertiteling bevat herkenfouten.
- **Hele afleveringen** (langer dan 30 minuten) per onderwerp splitsen.

## Risico's

- **Verkeerde spreker.** Een uitspraak bij de verkeerde naam is een fout over een echte persoon. Daarom de
  naamregel, de tijd-link en de drempel van 0 verkeerde beschuldigingen.
- **Onofficiële route.** YouTube kan de ondertiteling dichtzetten of dit adres weigeren. De rem, de log en de
  uitwijk naar Gemini dekken dat.
- **Auteursrecht.** Het stuk parafraseert, citeert kort en linkt naar de bron; de ondertiteling zelf wordt niet
  gepubliceerd.
