# Story 14.54: Eén gebeurtenis, één bericht, en het verhaal erboven

Plan van 2026-12-08. De eigenaar zag bij item 12088 ("Oekraïne valt Krimbrug voor tweede dag op rij aan") dat
hetzelfde nieuws over veel items verspreid stond en dat er geen buitenlandse krant bij zat: "Ja dat is een groot
probleem.. hoe kunnen we deze fout duurzaam fixen? en hier zouden echt buitenlandse kranten bij moeten". Daarna:
"is eerste dag krimbrug aanvallen iets anders dan 2e dag …? Of zou hier de timeline prominent gebruikt moeten
worden? En een soort super event?" Op het advies hieronder zei hij "bouw alles".

Stand 2026-12-09: gebouwd en gemeten, niet gecommit; zie "Gebouwd" onderaan. Waar dat afwijkt van het plan
hieronder, geldt "Gebouwd".

## Doel

1. Een nieuwsitem is één gebeurtenis, met alles wat de media er in de dag of twee eromheen over brengen:
   verslag, een ander moment ervan (begin, einde), beelden, uitleg, analyse, column en reacties.
2. Een nieuwe gebeurtenis in hetzelfde verhaal (een nieuwe aanval, een onthulling, een besluit) is een nieuw
   item. Boven de items staat het verhaal: de reeks items die op elkaar volgen, als tijdlijn bovenaan elk item
   en als één blok op de voorpagina.
3. Wat toch gesplitst raakt, wordt vanzelf hersteld (tweede blik).
4. Nieuws dat in het buitenland speelt krijgt buitenlandse kranten: media van de betrokken landen in hun eigen
   taal, en bij groter nieuws de wereldpers.

Geen groot super-event met één analyse: de analyse leest hoogstens 16 artikelen, "Wat ontbreekt?" klopt niet
meer als dag 1 naast dag 4 staat, en de voorpagina sorteert op `first_seen_at`.

## Gemeten (2026-12-08, logboeken en lokale database, zonder AI)

| Wat | Uitkomst |
|---|---|
| Krimbrug/Destinus, 16–19 november | 6 gebeurtenissen in 17 items; 4 artikelen zonder item (binnen vlak voor de pauze) |
| Wanneer gingen de regels van 18 november aan | 22:42 (eerste `reason=` in `logs/app.log.1`). Alles van 17 en 18 november is met het kale oordeel beoordeeld |
| Reparatie daarna | Twee proefrondes `merge-split-events`, beide gestopt op `llm_unavailable`; nooit echt gedraaid |
| Regel "a later development is other news" | Splitst één ontmoeting (Trump, Xi, Poetin, 19 nov) in begin, einde, beelden en analyse: "het einde van diezelfde ontmoeting, dus dat is een ander moment" |
| `EVENT_LLM_TOP_N=2` | 221 oordelen (18 nov 22:42 – 19 nov 19:05): bij 50 bleven kandidaten buiten beeld, 22 daarvan werden een nieuw item, 7 met een item buiten beeld dat 3+ kopwoorden deelt. Zeker fout: ICJ-uitspraak Myanmar (artikel 113145 → item 13158, item 12967 niet gezien) |
| Items met één Nederlands artikel | 326–360 van ± 400–430 items per dag |
| `merge_split_events` | Alleen items met één Nederlands artikel, alleen met de hand |
| Verhaal in de app nu | `storyThread` in `frontend/lib/explore/chronology.ts`: uit `event_relations`, twee gedeelde namen binnen 14 dagen; een knop onder de titel en rijen in de Tijdlijn. Grof: elk Oekraïne-item lijkt op elk ander |
| Buitenland bij 12088 | Vier keer gezocht, 0 gevonden: Engelse zoekwoorden in één zoekvraag ("Crimean bridge attack Ukraine Aksyonov Sevastopol") in Google News UA/RU. "Кримський міст атака" en "Крымский мост атака" met `after:`/`before:` geven elk 100 |
| Wereldpers | `WESTERN_SOURCES` filtert Guardian, BBC, AP, NYT weg tenzij VS of VK betrokken is; alleen betrokken landen worden doorzocht |
| Buitenlandse artikelen nu | 214–403 per dag in 48–93 items; elk krijgt een kern (Article Digest, één LLM-oproep) |

## Beslissingen (aanbevelingen, de eigenaar zei "bouw alles")

### A. De regel en de kandidaten (`backend/app/services/event_service.py`)

1. **Regel v2.** Zelfde item = dezelfde gebeurtenis: een andere krant erover, een ander moment of andere kant
   ervan (begin, verloop, einde, afloop, beelden, liveblog), en uitleg, analyse, column, profiel of reacties in
   de dag of twee erna. Nieuw item = een andere gebeurtenis, ook binnen hetzelfde verhaal: iets nieuws dat
   gebeurt of uitkomt (nieuwe aanval, nieuw besluit, onthulling of claim die het verhaal verandert), hetzelfde
   soort gebeurtenis met andere mensen of op een andere plek, een terugblik of vervolg meer dan ongeveer twee
   dagen later. De tekst staat als constante `ASSIGNMENT_RULES`; de prompt komt uit één functie
   `assignment_prompt(...)` zodat het meetscript varianten kan meten.
2. **De AI ziet tijd.** Bij het nieuwe artikel `Published: JJJJ-MM-DD UU:MM` (Europe/Amsterdam), per kandidaat
   `Articles from … to …` en per voorbeeldartikel datum, tijd en bron.
3. **Derde regel in het antwoord:** `FOLLOWS: EVENT_n` of `NONE`, alleen bij NEW_EVENT: het item waarvan dit
   artikel het verhaal voortzet met een nieuwe gebeurtenis. Een gedeeld thema, land, oorlog of soort
   gebeurtenis is niet hetzelfde verhaal. Het Een Blik op de NOS-prompt houdt twee regels.
4. **Hoogstens 4 kandidaten** (`EVENT_LLM_TOP_N` 2 → 4). `_shortlist` blijft: beste score, dan dezelfde kop, dan
   de rest.
5. **Drempels vooraf** (meetscript `scripts/measure_event_assignment.py`, gelabelde gevallen in
   `data/event-assignment-measure/cases.json`, elk geval = artikel + hoogstens 4 kandidaten zoals de backend ze
   toont; labels per kandidaat: `same`, `follows`, `either` (grensgeval: beide goed), `other`):
   - G1: artikelen met een `same`-kandidaat komen in dat item: ≥ 95 %;
   - G2: artikelen zonder `same`-kandidaat worden nergens bij gevoegd: ≥ 90 % (een `either`-kandidaat telt niet als fout);
   - G3: van de gegeven `FOLLOWS`-oordelen wijst ≥ 90 % naar een `follows`- of `either`-kandidaat.
   Dezelfde gevallen ook met de regel van nu (v1), ter vergelijking. De Krimbrug en de top staan in de
   voorbeelden van de prompt; de drempels gelden ook apart op de gevallen uit andere verhalen.

### B. Het verhaal (kolommen op `events`, migratie 033)

- `story_id integer`: sleutel van het verhaal = het id van het eerste item ervan. Geen foreign key (de
  publicatieveger haalt oude items uit Supabase; de sleutel blijft dan een groepsnaam).
- `follows_event_id integer`: het item waarop dit item volgt (herkomst van de koppeling).
- `merged_into_event_id integer`: gezet als een item leeg raakt door een verplaatsing; de pagina verwijst door.
- Index op `story_id` waar gevuld. Alle drie gaan mee naar Supabase (niet in `skip`).
- Koppelen (`backend/app/services/event_stories.py`, pure hulpfuncties + tests):
  - nieuw item X volgt P: `X.follows_event_id = P.id`; `root = P.story_id or P.id`; `P.story_id = root` als die leeg
    was; `X.story_id = root`. Een fout oordeel zet dus alleen X (en wat later op X volgt) verkeerd.
  - item S gaat op in T: `S.merged_into_event_id = T.id`; items die op S volgden, volgen T; heeft alleen S een
    verhaal, dan krijgt T het; hebben beide een ander verhaal, dan gaan de items van S' verhaal naar dat van T.
- Lokale tabel `event_second_looks` (alleen lokaal, zoals `event_document_searches`): `event_id` (pk),
  `looked_at`, `outcome`, `details jsonb`.

### C. Tweede blik (`EventService.second_look`, job `event_second_look`)

- Elke 30 minuten, in `PAUSED_JOB_IDS`. Neemt actieve items van 2 tot 30 uur oud met hoogstens 3 Nederlandse
  krantenartikelen (talkshowstukken, aanvullende bronnen en buitenlandse artikelen tellen niet mee en verhuizen
  mee), nieuwste eerst, elk één keer (`event_second_looks`).
- Overgeslagen: items waar lezers iets bij zochten of deelden (`_has_reader_content`) en items met een bericht van
  X, Bluesky of Mastodon (`social_posts.POST_SOURCES`).
- Bij het oprichten bewaart het item welke kandidaten de AI zag (`scoring_breakdown.asked` op de eerste
  `event_articles`-rij: per kandidaat id en aantal artikelen). De tweede blik vraagt de AI alleen als er nu een
  kandidaat is die toen niet getoond werd, of een getoonde kandidaat artikelen bijkreeg. Anders: `kept_unchanged`,
  geen oproep. Items zonder die aantekening (ouder werk): altijd vragen.
- Het oordeel gaat over het eerste artikel van het item (`_decide` met `exclude_event_ids`, `llm_only=True`).
  Zegt de AI EVENT_n, dan worden ook de andere krantenartikelen van het item elk gevraagd; elk artikel gaat waar
  zijn eigen oordeel het zet. Raakt het item leeg, dan verhuist de rest mee naar het item dat de meeste artikelen
  kreeg en wordt het item gearchiveerd met `merged_into_event_id`. Zegt de AI NEW_EVENT met `FOLLOWS`, en heeft
  het item nog geen verhaal, dan krijgt het dat.
- Kan de AI niet oordelen (`defer`), dan stopt de ronde en wordt niets aangetekend.
- Een aanvullende bron start nooit een item, ook hier niet: de tweede blik verplaatst alleen naar bestaande items.
- Verplaatsen gaat via `move_articles` (zwaartepunten, index, archief, nieuwe analyse van wat veranderde).
- Hoogstens `EVENT_SECOND_LOOK_MAX_ASKS` (20) AI-oproepen per ronde. `POST /admin/trigger/second-look?limit=&dry_run=true`.
- Drempel: proefronde (`dry_run`) op het nieuws van 15–19 november; van de voorgestelde verplaatsingen ≥ 90 % goed.

### D. Buitenlandse kranten (`backend/app/services/international_enrichment.py`, `backend/app/feeds/google_news.py`)

1. **Zoeken in de taal van het land.** De kleine sleutelwoordstap (`prompt_keyword_extraction`,
   `KeywordExtractionPayload`) geeft per betrokken land `search_query`: 2–4 woorden in de hoofdtaal en het
   schrift van dat land, zoals de media daar het nieuws noemen. Zonder `search_query` (oude analyses): de eerste
   twee Engelse zoekwoorden.
2. **Eén korte zoekvraag met data**, niet alle woorden aan elkaar: `<search_query> after:<dag−1> before:<dag+3>`.
3. **Wereldpers.** De stap geeft ook `world_queries` (`en`, `de`, `fr`: elk 2–4 woorden). Voor items met een
   betrokken land en minstens `INTERNATIONAL_WORLD_PRESS_MIN_OUTLETS` (2) Nederlandse media zoekt de backend in
   de Amerikaanse, Britse, Duitse en Franse editie en houdt alleen media uit `backend/app/data/world_press.yaml`
   (domein, naam, land), één artikel per medium, hoogstens `INTERNATIONAL_WORLD_PRESS_MAX` (3) per item.
   `WESTERN_SOURCES` blijft gelden voor het zoeken per land.
4. **Eerst filteren, dan pas het echte adres ophalen.** Google News geeft bron en datum in de feed; het adres
   ontcijferen kost een verzoek per artikel. Volgorde: datumvenster, geen sociale media (`facebook.com`,
   `youtube.com`, `t.me`, `x.com`, …), kop deelt woorden met de zoekvraag (eerste 4 letters van een woord van 4+
   letters; twee woorden bij een zoekvraag van 3+), één per medium, dan ontcijferen.
5. Per land hoogstens 5 (als nu). Een buitenlands artikel start nooit een item of analyse (als nu).
6. Drempel: `scripts/measure_international_search.py` (proef, schrijft niets) op 12 items van 16–19 november;
   van wat erbij zou komen gaat ≥ 90 % over het nieuws van het item. Haalt de koptoets dat niet, dan komt het
   oordeel van `foreign_match` ervoor (niet gebouwd).

### E. Website

1. **Het verhaal onder de titel** (`frontend/components/explore/ExploreHeader.tsx`): heeft het item een
   `story_id` met minstens één ander item, dan staat daar een korte tijdlijn: per item dag, tijd en titel, het
   huidige gemarkeerd, elk een link; hoogstens 3 ervoor en 3 erna, de rest achter een pil. Vorm als de rijen van
   de Tijdlijn (`AxisRow`, `EpisodeLink`). Zonder verhaal blijft de knop van nu (namen uit `event_relations`).
2. **Tijdlijn-tab:** met een verhaal komen de `episode`-rijen uit de items van het verhaal in plaats van uit
   `event_relations` (`storyThread` krijgt ze mee).
3. **Voorpagina** (`frontend/lib/front-page.ts`, `components/front/`): items van één verhaal op dezelfde dag
   staan als één kaart; de andere staan eronder als regels met tijd en titel, elk een eigen link. Niets over wat
   ontbreekt.
4. **Doorverwijzen:** de pagina van een item met `merged_into_event_id` gaat naar dat item
   (`frontend/app/event/[id]/page.tsx`, aan de serverkant, hoogstens drie stappen).
5. Stijlregels: geen metazinnen, geen hoofdletterkoppen, schreefkoppen, geen scrollbalken, pillen.

### F. Krimbrug als proef (data, zonder de backend te starten)

Zes berichten in één verhaal: eerste aanval (16 nov), tweede aanval en instorting (17 nov), Destinus meldt zijn
raketten (17 nov avond), Rusland dreigt Nederland (18 nov), derde aanval (19 nov), NRC over personeel van
Destinus (19 nov). Verplaatsen met `move_articles`, daarna zoeken naar buitenlandse kranten met deel D, kernen,
nieuwe analyses, publiceren.

## Bouwvolgorde

1. Migratie 033 lokaal en in Supabase.
2. A (regel, tijd, FOLLOWS, top-N) + meetscript; meten; pas daarna geldt de nieuwe regel.
3. B + C (verhaal, tweede blik) op dezelfde bestanden als A, dus daarna. D en E staan los en lopen ernaast.
4. F, zodra D er is.
5. CLAUDE.md, `.env` (`EVENT_LLM_TOP_N=4`), tests.

## Gebouwd (2026-12-08 en 09)

Niets is gecommit. De backend draaide niet (het nieuws staat sinds 19 november op pauze): alles is gemeten met
scripts en tests op het nieuws van 15–19 november. De oordelen over goed en fout zijn van Claude, uit de koppen
en teksten; er was geen tweede beoordelaar.

### A. De regel en de kandidaten

- `assignment_prompt(...)` bouwt de prompt uit een regelset (`AssignmentRules`). `RULES_V1` is de oude regel
  (blijft voor de vergelijking), `RULES_V3` staat aan (`ASSIGNMENT_RULES`). De AI ziet de tijd van het artikel en
  van elke kandidaat en antwoordt in drie regels: REASON, VERDICT, FOLLOWS (`VERDICT_FORMAT_FOLLOWS`).
- `EVENT_LLM_TOP_N=4` in `.env` (was 2). Beheer toont het getal alleen-lezen: het komt uit `.env`.
- Meetscript `scripts/measure_event_assignment.py`, 220 met de hand gelabelde gevallen (artikel + de kandidaten
  zoals de backend ze toont) in `data/event-assignment-measure/` (buiten git: er staan artikelteksten in). Er kwam
  een vijfde label bij: `loose` (hoort bij het verhaal, niet bij dit item). Haiku, vier kandidaten in beeld:

| Regel | G1 zelfde nieuws samen | G2 niets samengevoegd | G3 FOLLOWS goed | G1 met `either` | G3 goed verhaal |
|---|---|---|---|---|---|
| v1 (oud) | 79/102 = 77,5 % | 114/118 = 96,6 % | – (0 van 6 gevonden) | 79/102 | – |
| v2 | 96/102 = 94,1 % | 111/118 = 94,1 % | 27/30 = 90,0 % | 98/102 | 30/30 |
| v3, eerste keer | 95/102 = 93,1 % | 113/118 = 95,8 % | 22/26 = 84,6 % | 98/102 | 25/26 |
| v3, tweede keer | 98/102 = 96,1 % | 111/118 = 94,1 % | 21/25 = 84,0 % | 99/102 | 24/25 |
| v4 | 95/102 = 93,1 % | 113/118 = 95,8 % | 18/22 = 81,8 % | 98/102 | 20/22 |

  Op de 148 gevallen uit andere verhalen dan de voorbeelden in de prompt: v1 32/43 en 103/105; v3 41/43 (beide
  keren) en 100/105 en 98/105.
- Gekozen: v3. Die regel telt ook de aanloop naar een gebeurtenis mee (de voorbeschouwing van een wedstrijd, de
  dag voor een uitspraak) en laat de AI de data vergelijken. v2 (zonder die twee; splitste een wedstrijd van zijn
  voorbeschouwing) en v4 (de volgende dag van een conferentie of toernooi is een nieuw item) zijn gemeten en niet
  gehouden: geen verschil groter dan dat tussen twee keer dezelfde regel (3 procentpunt).
- Drempels: G1 (≥ 95 %) gehaald in één van de twee keren, gemiddeld 94,6 %; G2 (≥ 90 %) gehaald; G3 strikt
  (≥ 90 %) niet gehaald: 84 %. Bijna alle missers van G3 wijzen naar het item met hetzelfde nieuws in plaats van
  naar het vorige item van het verhaal; het verhaal zelf klopt in 24 van 25 en 25 van 26 gevallen.
- Zwakke plek: een conferentie, top of toernooi van veel dagen blijft één item.
- Een harde grens van twee dagen in de code is doorgerekend op de antwoorden (verandert 1 à 2 `either`-gevallen)
  en niet gebouwd: aanvullende bladen die dagen later publiceren zouden er ook door buiten vallen.

### B. Het verhaal

- Migratie 033 draaide op beide databases: `events.story_id`, `follows_event_id`, `merged_into_event_id` en lokaal
  `event_second_looks`.
- `backend/app/services/event_stories.py`: `plan_follow` en `plan_merge` (zonder database, getest), `link_follows`
  (een nieuw item met FOLLOWS krijgt het verhaal van het item waarop het volgt) en `mark_merged` (een item dat
  leeg raakt wijst naar het item waar zijn artikelen heen gingen; wat erop volgde, volgt dat item).
- `move_articles` zet sinds 9 december ook de beschrijving en de kop van een item terug naar die van het vroegste
  artikel dat het houdt, als ze van een vertrokken artikel kwamen (`refresh_seed_text` in
  `backend/app/events/maintenance.py`). Gevonden bij 12478: de beschrijving van een verplaatst artikel stuurde de
  zoekwoorden naar het verkeerde nieuws.

### C. Tweede blik: gebouwd, staat uit

- `EventService.second_look`, job `event_second_look` (in `PAUSED_JOB_IDS`), `scripts/second_look.py` (proef
  tenzij `--apply`), `POST /admin/trigger/second-look`, schakelaar in Beheer. `EVENT_SECOND_LOOK_ENABLED` staat
  niet in `.env`, dus Beheer toont "Staat uit in .env".
- Proef op 17 november 12:00–20:00, regel v3, vier kandidaten: 184 kleine items, 177 bekeken, 88 zonder iets om
  te vragen, 99 AI-oproepen, 46 items met een verplaatsing (45 helemaal, 1 deels), 55 krantenartikelen.
  Nagelopen: 48 goed, 2 grensgeval (`either`), 3 los verbonden, 2 fout (een artikel over asielcijfers bij de
  kabinetscrisis; een Telegraaf-artikel waarvan de opgeslagen tekst van een ander artikel is). Met `either` als
  goed 50/55 = 91 % (drempel 90 %), strikt 48/55 = 87 %.
- Waarom toch uit: het venster is beoordeeld door het oude kale oordeel, dat veel splitste. Met regel v3 aan
  blijft er minder te herstellen en vraagt de tweede blik vooral naar items in drukke verhalen; hoe goed hij
  dan is, is niet gemeten. Elke samenvoeging start een nieuwe analyse (tokens). Eerst een proef op live nieuws
  (`scripts/second_look.py`), dan aanzetten.
- Proef op live nieuws (9 december 20:10, regel v3, vóór het samenvoegen met de hand; 40 AI-oproepen, het nieuwste
  derde van het venster): 332 items in het venster, 111 bekeken, 78 zonder iets nieuws om te vragen, 16 items met
  een verplaatsing, 23 krantenartikelen. Nagelopen: 21 goed, 2 grensgeval (de twee stukken van De Dagelijkse
  Standaard over de AOW-opties van één rapport; de tweede zittingsdag van Overasselt bij het item van de eerste),
  geen fout: strikt 21/23 = 91 %, met de grensgevallen 100 % (drempel 90 %). Van de vijf bekende splitsingen van
  die dag vond hij Lira, Andrew Tate, Boer zoekt vrouw en het NOS-item over de daklozen; Parool's reportage lag
  voorbij waar de oproepen op waren. Gorinchem ging van vijf naar twee items: hij verdeelde de artikelen over
  twee items die zelf hetzelfde nieuws waren (13411 en 13359), en een item met meer dan drie krantenartikelen
  bekijkt hij niet meer. Verder 9 samenvoegingen die met de hand niet gevonden waren (onder meer de lobbyreis
  voor ASML, het afscheid van Senait, het staatsbezoek aan Qatar). Uitvoer: `scripts/second_look.py --out`, niet
  in git.

### D. Buitenlandse kranten

- De sleutelwoordstap geeft per betrokken land een zoekvraag in de taal en het schrift van dat land en voor de
  wereldpers een Engelse, Duitse en Franse. Hij leest nu ook de Nederlandse koppen van het item (hoogstens 5) en
  de andere items van het verhaal, zodat de zoekvraag over deze stap gaat en niet over het hele verhaal.
- Zoeken: één korte vraag met data per land (`after:`/`before:`), en voor items met twee of meer Nederlandse
  media ook de Amerikaanse, Britse, Duitse en Franse editie, alleen media uit
  `backend/app/data/world_press.yaml`. Eerst filteren, dan pas het echte adres ophalen.
- Anders dan het plan: de koptoets alleen was niet genoeg. Eerste proef (12 items): losse gebeurtenissen 77 van
  77 goed, maar een stap in een langer verhaal 0 van 8 en 4 van 13. Daarom oordeelt per item één AI-oproep over
  de gevonden koppen (stap `foreign_check`, `provider_foreign_match`, anders die van de itemtoewijzing;
  `INTERNATIONAL_CHECK_ENABLED`). Lukt die oproep niet, dan komt er niets bij en vraagt een latere ronde opnieuw.
- Hoort het item bij een verhaal, dan ziet de controle de andere items met een letter, hun dag en hun eerste
  drie Nederlandse koppen, en zegt hij per kop bij welk item die het best past; alleen het item zelf telt.
- Alleen echte tijdstippen: met datums in de zoekvraag geeft Google alleen de dag (08:00). Het tijdstip komt dan
  van de pagina van het artikel zelf; geeft die geen tijdstip binnen het venster, dan komt het artikel er niet
  bij. Een zoekvraag op de exacte kop zonder datum geeft hetzelfde 08:00 (geprobeerd). Zo vallen media af die
  hun pagina afschermen (Reuters, Bloomberg, El País): 36 van de 99 goedgekeurde koppen in de meting.
- Per land hoogstens 3 (was 5), wereldpers hoogstens 3, aangevuld met het volgende goedgekeurde artikel als er
  een afvalt.
- De job geeft een item 240 seconden (was 120): de zoektocht bevat nu een AI-oproep en leest pagina's; gemeten
  20–70 seconden per item.
- Meting met controle, echte tijdstippen en verhaalblok, 14 items (16–19 november): 63 toevoegingen, alle 63
  over het nieuws van het item (3 daarvan de aanloop ernaartoe, bij de kwartaalcijfers van Nvidia); 44 koppen
  afgewezen, 36 zonder tijdstip weggelaten; 2 items kregen niets (Servië, memoires van Biden).
- Blind nagelopen (9 december): een tweede beoordelaar (Sonnet, een eigen sessie) kreeg de 63 toegevoegde en de
  44 afgewezen koppen door elkaar, zonder het oordeel van de controle. Van de 63 toegevoegde noemde hij er 62
  het nieuws van het item, 0 ander nieuws en 1 niet te zeggen (Le Figaro over de aanval op Kyiv, zonder de
  ambassade in de kop): de drempel van 90 % is gehaald. Van de 44 afgewezen noemde hij er 28 ander nieuws, 9
  toch het nieuws van het item en 7 niet te zeggen. De controle is dus streng: ongeveer een op de vijf afgewezen
  koppen had erbij gemogen (4 daarvan het besluit van de DMV bij Waymo; 3 het ontbieden van de ambassadeur, toen
  nog een eigen item).
- Echte ronde op het hele Krimbrug-verhaal (8 items, toen nog met alleen de titels van de andere items): 45
  toevoegingen, 38 goed, 6 bij het buurbericht van hetzelfde verhaal, 1 los verbonden, geen enkele over ander
  nieuws. Daarna kreeg de controle de letters en de koppen. Op dezelfde zoekresultaten van 7 items (179
  koppen): eerst 121 goedgekeurd waarvan 110 terecht (91 %), daarna 110 waarvan 108 (98 %); bij de eerste
  aanval eerst 22 goedgekeurd waarvan 10 over de instorting een dag later, daarna 11 en geen fout. Dit is één
  verhaal: bij een ander verhaal opnieuw meten.
- Kosten per item: één kleine oproep extra (de controle) en per toegevoegd artikel één kern (Article Digest);
  in de metingen 4 à 5 artikelen per item, bij een item met drie landen 12.

### E. Website

- "Dit verhaal" onder de titel (`frontend/components/explore/StoryStrip.tsx`, `lib/explore/story-strip.ts`): de
  items van het verhaal met dag, tijd en titel, het huidige gemarkeerd, hoogstens 3 ervoor en 3 erna.
- De Tijdlijn neemt de items van het verhaal in plaats van die uit `event_relations`.
- Voorpagina: items van één verhaal op dezelfde dag delen één kaart (`bundleStories` in `lib/front-page.ts`); de
  kaart is het eerste item in de volgorde van de lezer, de andere staan eronder als regels.
- De pagina van een opgegaan item gaat door naar het item waar de artikelen staan (`lib/merged-event.ts`,
  hoogstens drie stappen).

### F. Krimbrug

- Zeven items in verhaal 11896: eerste aanval (11896, 16 nov), tweede aanval en instorting (12088), Destinus
  meldt zijn raketten (12517), Rusland beschuldigt Nederland (12478), derde aanval (13113), NRC over personeel
  van Destinus (13010), drone bij de ambassade en ambassadeur ontboden (12966). Dertien lege items verwijzen door.
- De inslag bij de ambassade en het ontbieden van de ambassadeur dezelfde middag stonden eerst als twee items;
  regel v3 voegde in beide metingen het eerste ambassade-artikel bij het item over de ambassadeur, dus ze zijn
  op 9 december samengevoegd (12989 → 12966).
- Buitenlandse kranten: 45 artikelen bij de zeven items, elk met een Nederlandse kern. De zes die bij het
  buurbericht stonden, zijn met de hand goed gezet (3 over de instorting van 11896 naar 12088; 3 over de inslag
  gingen mee met de samenvoeging).
- Nieuwe analyses van de zeven items op 9 december.

### Waar de metingen staan

`data/event-assignment-measure/` (buiten git, er staan artikelteksten in): `cases.json` en `answers-v1…v4.jsonl`
(de regel), `run2/` (de tweede keer v3), `second-look/` (de proef van 17 november met de beoordeling per
artikel) en `foreign-search/` (de meting op 14 items, de blinde beoordeling ervan, de echte ronde op de Krimbrug, de
controle voor en na de letters en koppen, en de 60 kernen en 128 clusterbeschrijvingen zoals ze waren voor
het herstel). Opnieuw uitrekenen zonder AI:
`scripts/measure_event_assignment.py report --rules v1 v2 v3 v4`.

### Bijvangst

- Kern van een buitenlands artikel zonder leesbare tekst: 59 van de 750 zulke kernen eindigden met een zin als
  "Meer dan de kop is niet beschikbaar, omdat de tekst niet kon worden opgehaald" (de prompt zei dat zelf). De
  prompt zegt het niet meer, `without_text_remark` in `article_digest.py` haalt zo'n zin eruit, en de 60
  opgeslagen kernen zijn hersteld (zonder AI).
- Googles beschrijving van een zoekresultaat is de kop met het medium, en bij een cluster een lijst met de
  koppen van andere media eronder. Die lijst stond als tekst bij het eerste artikel, en de analyse las hem zo
  ("Via een pagina van The New York Times meldt een Reuters-bericht …" bij 12088; "Uit de koppen die een
  BBC-overzicht noemt" bij 11770). `own_description` in `backend/app/feeds/google_news.py` bewaart nu alleen de
  regel van het artikel zelf; de 128 opgeslagen artikelen (in 100 items) zijn hersteld zonder AI. De analyse van
  12088 is opnieuw gemaakt; 33 andere getoonde items hebben nog een analyse die zo'n lijst las.
- 159 Nederlandse artikelen van 19 november kregen nooit een item (de pauze kwam eerst).
- 11731 en 11673 zijn twee items met hetzelfde nieuws van 16 november; niet hersteld.
- Eén Telegraaf-artikel van 281 (111448) heeft de tekst van een ander artikel.
- De regel "Key entities" in de sleutelwoordprompt is alfabetisch en begint met getallen; niet aangepast.

## Eerste live ronde (2026-12-09)

Sessie 0d haalde op 9 december met de hand het nieuws op (het nieuws staat nog op pauze): 349 artikelen, 103
nieuwe items, 30 oordelen van de AI (20 nieuw, 10 erbij), één item dat op een ander volgt (13291 na 11353).
Nagelopen op hetzelfde nieuws in twee items, met een herhaling van de kandidaatstap zonder AI (op een kopie van
de vectorindex):

- Stichting Lira tegen Meta (NOS 13218, NRC 13266) en de arrestaties voor stemfraude in Gorinchem (GeenStijl en
  NRC 13197, NOS 13215; gelijkenis 0,87 en 0,85): twee oude harde regels lieten het andere item vallen voordat de
  AI het zag.
  - De sportregel zocht sportwoorden als letters waar ook in de tekst: "ijs" in "prijs" en "bewijs" was
    schaatsen, "par" in "partij" golf, "set" tennis. Zo had bijna elk artikel een sport, en waren twee artikelen
    over hetzelfde nieuws "verschillende sporten". In de 220 gelabelde gevallen vielen zo 3 van de 123 paren met
    hetzelfde nieuws en 2 van de 28 paren met een vervolg weg, Krimbrug-paren erbij.
  - De misdaadregel vroeg de helft van alle namen gemeen zodra één kant geen plaats had. De naamherkenning vond
    "Gorinchem" niet in het NOS-artikel; de overlap was 0,18.
  - Nu geldt de sportregel alleen voor sportnieuws (één kant sport, de andere sport of niet ingedeeld) en telt
    hij hele woorden (`_sports_rule_applies`, `_detect_sport_category`). Een kant zonder plaats is geen reden
    meer; twee verschillende plaatsen houden misdaadnieuws nog uit elkaar. In de gelabelde gevallen valt geen
    paar meer weg. In de herhaling van deze ronde vielen met de oude regels 24 nabije items (gelijkenis ≥ 0,70)
    weg bij 114 artikelen, met de nieuwe 1 bij 154 (de ronde liep nog): een oplichting in een andere plaats.
    Werkt na een herstart van de backend.
- Daklozen (NRC en GeenStijl 13199; NOS, NRC en DDS 13216): toen het NOS-artikel kwam, stond in 13199 alleen het
  korte stuk van GeenStijl, met te weinig gemeen om de AI te vragen. Daarna kwam NRC erbij. Daar is de tweede
  blik voor (staat uit).
- Twee keer De Dagelijkse Standaard met stukken over hetzelfde dossier: AOW-opties uit het IBO-rapport (13231 en
  13242) en de personeelskorting van 500 euro in de Senaat (13237 en 13246). De AI noemde het eerste paar twee
  opties en dus ander nieuws, het tweede had te weinig gemeen. Grensgevallen, niet aangepast.
- De drie items met hetzelfde nieuws zijn op 9 december met de hand samengevoegd (zie onder).

### Na de herstart (catch-up van 0d, 67 artikelen)

De nieuwe regels waren actief: 16 artikelen gingen op het oordeel van de AI bij een item, waarvan 2 die de oude
filters hadden tegengehouden (RTL over de verdachten van Overasselt, met een tekst van 272 tekens; Parool over
The Debut). Een vergelijking van alleen de koppen naar betekenis (zonder AI, de items van 30 uur) liet nog meer
dubbel nieuws zien, met drie oorzaken:

- Andrew Tate (Telegraaf tegenover AD, RTL en NU.nl), Boer zoekt vrouw (RTL tegenover AD) en Lira: gesplitst in
  de poll van voor de herstart; met de huidige code is het andere item een kandidaat voor de AI.
- Gorinchem stond in vijf items. De misdaadregel liet ook een kandidaat vallen als beide kanten een plaats
  hadden en die verschilden, maar de naamherkenning schrijft één plaats op vele manieren ("Zuid-Hollandse
  Gorinchem", "gemeente Gorinchem", "Turks-Gorinchemse gemeenschap", of "Turkse gemeenschap" als plaats). Nu
  houdt een plaatsverschil alleen de scores tegen (`place_mismatch`): de AI oordeelt, en zonder oordeel van de
  AI komen ze nooit samen. In de herhaling zijn alle vijf Gorinchem-items een kandidaat voor de AI.
- Parool zet sinds oktober Engelse vertalingen van zijn eigen stukken in de feed (`/amsterdam-news/`, 10 à 24
  per week). Zonder één gemeenschappelijk woord kwam de AI er nooit aan te pas: 48 items met alleen zo'n
  vertaling. Ze worden niet meer ingelezen (`skip_urls` in `source_profiles.yaml`). Van de 48 items waren er
  nog 18 actief; die zijn op 9 december gearchiveerd (zonder AI, geen lezer had er iets op gezocht of gedeeld).
  In 13 items staat zo'n vertaling naast Nederlandse artikelen; die staan er nog.
- Parool's eigen reportage over de daklozen (13519) kwam bij geen van beide daklozen-items: de tekst gaat over
  mensen op straat en ligt naar betekenis dichter bij andere portretten (0,81–0,89) dan bij het nieuws (0,69),
  en de kop deelt geen woorden in dezelfde vorm ("dakloos" tegenover "daklozen"). Een route op de betekenis van
  de kop zou dit vangen; niet gebouwd, eerst meten.
- Overasselt: de eerste zittingsdag (13367) en de bekentenis van de chauffeur een dag later (13223) zijn twee
  items zonder verhaal ertussen. De catch-up werkt van nieuw naar oud, dus het latere item bestond eerst en
  FOLLOWS (wat volgt dit op) kon de band niet leggen.

### Hersteld (9 december, eigenaar: "ok")

- Met de hand samengevoegd (`move-articles`, na de proef van de tweede blik): Lira in 13266, Gorinchem in 13411,
  daklozen in 13199 (met Parool's reportage), Andrew Tate in 13305, Boer zoekt vrouw in 13356. Van 14 items naar
  5; de lege items wijzen naar waar hun artikelen heen gingen. Elk van de vijf krijgt een nieuwe analyse.
- De 18 actieve items met alleen een Engelse vertaling van Parool gearchiveerd.

## Open voor de eigenaar

- Pushen: de reparatie van de eerste live ronde is gecommit (9 december), niet gepusht.
- Tweede blik aanzetten: de proef op live nieuws haalde de drempel (zie C). Aanzetten is
  `EVENT_SECOND_LOOK_ENABLED=true` in `.env` en een herstart van de backend; hij loopt pas als het nieuws niet
  op pauze staat. Elke samenvoeging start een nieuwe analyse.
- De 9 samenvoegingen die de proef nog vond (13231, 13317, 13366, 13322, 13373, 13427, 13314, 13399, 13360) zijn
  niet uitgevoerd: de tweede blik doet ze als hij aan staat.
- De tweede blik verdeelt artikelen over twee items die zelf hetzelfde nieuws zijn en bekijkt een item met meer
  dan drie krantenartikelen niet meer (Gorinchem bleef in de proef in twee items). Niet aangepast.
- Een route op de betekenis van de kop (Parool's reportage over de daklozen): eerst meten wat hij vangt en
  hoeveel AI-oproepen hij kost.
- Het oude nieuws van 15–19 november buiten de Krimbrug is niet hersteld: ongeveer 700 AI-oproepen en 300 nieuwe
  analyses.
- De 159 artikelen van 19 november zonder item: `POST /admin/trigger/assign-events?max_age_hours=…` als het
  nieuws weer loopt. Ook artikel 111065 staat los (De Dagelijkse Standaard, ANP: Russische aanval op bruggen in
  Kyiv, 17 november): het stond bij de tweede aanval op de Krimbrug en geen ander medium bracht dat nieuws.
- Artikelen van media die hun pagina afschermen (Reuters, Bloomberg) vallen af omdat er geen tijdstip is. Ze
  toch tonen kan alleen met de dag, zonder uur; de Tijdlijn en "wie was eerst" moeten daar dan mee omgaan.
- Wereldpers alleen bij items met twee of meer Nederlandse media, hoogstens 3 per item.
- De 33 getoonde items waarvan de analyse een lijst met koppen van andere media als artikeltekst las (zie
  Bijvangst): opnieuw analyseren kost 33 analyses op Haiku.
- De analyse leest van een buitenlands artikel uit Google News de kop, niet de Nederlandse kern die Article
  Digest uit de tekst schrijft (`_article_text` in `prompt_builder.py` neemt de kern alleen als er geen tekst
  is). De kern lezen geeft de analyse meer, maar is niet gemeten.
- Een persbericht of aanvullend blad dat een item start (Story 14.52 wacht daarop) is niet gebouwd.
