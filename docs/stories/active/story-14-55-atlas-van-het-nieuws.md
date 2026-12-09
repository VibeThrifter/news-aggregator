# Story 14.55 — Atlas van het nieuws (onderwerpen)

Status: plan, 2026-12-09. Niets gebouwd. De eigenaar bouwt het met Opus vanaf dit bestand.

- Schets op echte data: https://claude.ai/artifact/5imyLyQh7JAeo7DE4J7SnB (privé), en vanaf schijf
  `data/exports/atlas-schets/atlas.html`.
- Meetscripts en de data van de schets: `data/exports/atlas-schets/` (niet in git, zie de README daar).

## Vraag van de eigenaar

> "Het doel van de website is analyse. Is er een manier om vergelijkbare events te plotten met een tsne achtig
> plaatje van clusters of netwerk zodat je er overzichtelijk in kan navigeren. Bijvoorbeeld je wilt meer weten
> van de oorlog in oekraine of een ander onderwerp.. dan wil je een overzicht van vergelijkbare verhalen om
> patronen te kunnen ontdekken of om gewoon brede context te krijgen.. Plaats en tijd events?"

Na de schets (2026-12-09): "Als beginnetje maar in de website, maar denk eerst even over hoe het zou integreren
in de hele website voordat je echt gaat programmeren."

## Doel

Een laag boven nieuwsitem en verhaal: het **onderwerp**. De lezer ziet al het nieuws als kaart, zoekt of tikt
een onderwerp (Oekraïne, Gaza, de formatie) en krijgt het verloop door de tijd, de grootste items en wat
ernaast ligt. Zonder AI, uit wat de backend al berekent.

Fase 1 (het beginnetje) is alleen de kaart "Waarover" met zoeken, de tijdbalk en het onderwerp eronder. De
ordeningen "Wanneer" en "Waar" en de tabs "Wie praat?" en "Welke kranten?" uit de schets komen later.

## Waar het in de website past

De site heeft nu drie niveaus. De atlas voegt het vierde toe en verandert de andere niet.

| Niveau | Wat | Tijd | Waar op de site |
|---|---|---|---|
| Nieuwsitem | één gebeurtenis | uren | eventpagina |
| Verhaal | opeenvolgende gebeurtenissen (`story_id`, Story 14.54) | dagen | "Dit verhaal", bundel op de voorpagina |
| **Onderwerp** | alles over dezelfde zaak | weken tot maanden | nieuw: `/onderwerpen` |
| **Gebied** | onderwerpen die bij elkaar horen | blijvend | de grote namen op de kaart |

Aanhaakpunten, per bestaand onderdeel:

1. **Masthead** (`frontend/app/layout.tsx`): link "Onderwerpen" vóór "Kaart". Alleen zichtbaar als er
   onderwerpen in Supabase staan (zie Beslissing 9).
2. **Eventpagina**: onderaan, in "Dichtbij dit nieuws" (`components/explore/NearbyNews.tsx`), een pil
   "Alles over <naam onderwerp>" naar `/onderwerpen?onderwerp=<id>&item=<eventId>`. Niet onder de titel: de
   eigenaar vond links daar afleiden (2026-12-09, bij "Dichtbij dit nieuws"). "Dit verhaal" en "Dichtbij dit
   nieuws" blijven wat ze zijn: het verhaal is de keten van dagen, dichtbij is wat om dit item heen ligt, het
   onderwerp is de lange lijn.
3. **Voorpagina**: niets in fase 1. Fase 2: een rij "Onderwerpen van deze week" (de onderwerpen met de
   meeste items van 7 dagen) onder de topverhalen. De voorpagina blijft van vandaag.
4. **`/kaart`**: blijft de plek voor "waar". De atlas krijgt geen eigen wereldkaart. Fase 3: `/kaart`
   krijgt een filter `?onderwerp=<id>` en het onderwerp een pil "Op de kaart".
5. **Zoeken**: de zoekbalk van de atlas zoekt in de titels van de items en de namen van onderwerpen. Fase 3:
   de zoekbalk van de voorpagina toont ook onderwerpen.
6. **Wie is dit? / actorpagina**: fase 3, "In welke onderwerpen komt deze naam voor".
7. **Beheer**: één schakelaar `atlas` in het register (`backend/app/core/settings_registry.py`), geen eigen
   React-bestand.
8. **Supabase**: twee nieuwe tabellen via de publisher, RLS aan, anon alleen lezen (migratie 014 is de regel).
9. **Pauze**: geen LLM en geen ophalen, dus niets voor `PAUSED_JOB_IDS`. Het draait in de exploration
   refresh, na de verwante items.
10. **Stijl**: de eventpagina van Epic 14. Serif koppen in gewone letters, pillen, witte kaarten
    (`rounded-2xl border-paper-300`) op `paper-100`, geen zijla, geen zichtbare scrollbalk, geen
    uitlegzinnen, wat leeg is verdwijnt. Het onderwerp klapt onder de kaart uit, zoals de plek bij `/kaart`.

## Gemeten (2026-12-09, lokale database, alleen gelezen)

De basis:

- 12.925 nieuwsitems hebben een centroid (384 dimensies). 10.778 hebben een artikel van een hoofdbron;
  8.909 daarvan hebben een analyse (dus een eigen titel).
- Het archief is zes periodes: 10–19 okt 2025 (268 items), 18 nov–7 dec 2025 (1.038), 16 dec–3 jan (1.853),
  13–28 apr 2026 (1.600), 21 sep–21 okt 2026 (4.544), 9–19 nov 2026 (1.348). Daartussen draaide de backend
  niet. Als hij draait: ±147 items met een hoofdbron per dag.
- `event_relations`: 142.821 rijen; tussen de 10.778 items 92.747 koppelingen, 138 items zonder.
- Verhalen met twee of meer items: 1 (Krimbrug). De verhaallaag is van 8 december en heeft nog niet gedraaid.

Liggen dezelfde onderwerpen bij elkaar?

- Van de 370 items met Oekraïne, Rusland, Zelensky, Poetin of Krim in de titel is bij de mediaan 80 % van
  de 10 naaste buren (centroid) ook zo'n item.
- Louvain op de relaties, één run: 18 gebieden van 15+ items (99 % van de items), daarbinnen 134
  onderwerpen. Het gebied Oekraïne/Rusland heeft 634 items en bevat 77 % van die 370. Daarbinnen: de oorlog
  en de wapens (128), het vredesplan Trump–Zelensky (118), Europa en Orbán (56), sabotage en spionage (32),
  maar ook ruis (luchtvaart 108, ruimtevaart 50).
- t-SNE van 10.778 centroids: 66 s. 71 % van de 10 naaste buren op het platte vlak zit in hetzelfde gebied
  (sport 90 %, Oekraïne 79 %, Gaza 77 %). Er zijn dus dwalers.

Is de verdeling stabiel? Dit bepaalt het ontwerp.

| Meting | Uitkomst |
|---|---|
| Dezelfde data, andere seed (één run): items die bij hun onderwerp blijven | 71–72 % (gebieden 77–81 %) |
| Alles opnieuw berekenen na 11 dagen nieuw nieuws: oude items die blijven | 73 % |
| Consensus: 8 runs, een koppeling telt als 60 % van de runs het eens is | twee bouwsels: 87 % gelijk; 95 % van de items in een onderwerp, ±115 onderwerpen; 16 runs in 90 s |
| Nieuwe items laten aanhaken (onderwerpen van vóór 9 nov, 1.348 items van 9–19 nov) | 57 % haakt aan (o.a. +38 formatie, +25 Oekraïne/Zelensky/Trump, +20 Gaza); 22 % vormt 21 nieuwe groepen van 6+; 22 % blijft los |

Aanhaken = een item krijgt het onderwerp waar minstens de helft van het relatiegewicht naar zijn buren met
een onderwerp heen gaat, met minstens 2 zulke buren, herhaald tot er niets meer bijkomt.

Zegt de naam waar het onderwerp over gaat? Naam = de drie namen of woorden die vaak in het onderwerp staan
en weinig bij de andere. Dekking = het deel van de items met een van die drie in titel, koppen of namen.

| Fijnheid van de onderwerpen | Onderwerpen | Mediane grootte | Items in een onderwerp waarvan de naam de helft dekt |
|---|---|---|---|
| grof (resolutie 1) | 137 | 50 | 26 % (61 onderwerpen) |
| resolutie 3 | 380 | 22 | 39 % (190) |
| resolutie 8 | 747 | 11 | 46 % (405) |
| resolutie 20 | 883 | 7 | 40 % (512), maar nog maar 67 % van de items in een onderwerp |

- Oekraïne, Gaza, Floradorp: dekking 0,66–0,94. Rommelbakken ("opgesloten · schoonmaakster", "swift ·
  secret · michael", 355 items): 0,04–0,15. De dekking scheidt ze dus.
- Samenhang (cosinus naar het midden) scheidt ze niet. Boven 0,95 is het sjabloontekst (een botcontrole
  "verification This", de ochtendspits): geen onderwerp.
- Ruim de helft van het nieuws hoort bij geen benoembaar onderwerp. Dat is geen fout: los nieuws blijft een
  grijs puntje in zijn gebied.

Wat de website nu zou tonen: alleen de laatste periode (1.348 items) geeft 99 kleine onderwerpen, het
grootste 28 items. Met 45 dagen is de kaart een weekoverzicht; brede context vraagt het archief
(Beslissing 3).

Niet gemeten: of een beoordelaar het met de onderwerpen eens is (Stap 0), de recursieve splitsing
(Beslissing 4), gebieden als groepen van onderwerpen, de kaart op een echte telefoon.

## Beslissingen (aanbevelingen; de eigenaar kan elke omgooien)

1. **Naam en adres.** "Onderwerpen", `/onderwerpen`, een gekozen onderwerp in het adres
   (`?onderwerp=<id>`), zodat terug en delen werken. Geen aparte pagina per onderwerp in fase 1.
2. **Wat erop staat.** Items met een artikel van een hoofdbron en een analysetitel (de titel is dan eigen
   tekst, de regel van `event_entities` en `event_places`). Samengevoegde items niet. Geen horoscoop,
   Wekdienst of puzzel (`NON_NEWS` in de schets).
3. **Archief licht (keuze van de eigenaar).** Aanbeveling: de atlastabel houdt alle items, ook ouder dan 45
   dagen, met alleen titel, dag, kranten en plek. ±300 bytes per item: 3 MB nu, ±16 MB per jaar, tegen 82
   van 500 MB. Een oud item heeft geen pagina meer; tikken toont titel, dag en kranten zonder link. Zonder
   archief (45 dagen) is alles aantikbaar maar verdwijnt de brede context. Het is één argument in
   `PUBLISHED_TABLES` (`window=_shown("t.event_id")` of niets).
4. **Onderwerpen worden één keer gemaakt en blijven dan staan.** Nooit elke dag opnieuw verdelen (73 %
   blijft). Maken: consensus over meerdere Louvain-runs op `event_relations`. Een groep waarvan de naam
   minder dan de helft dekt, wordt fijner gesplitst tot de naam dekt of er minder dan 6 over zijn; de rest is
   los. Daarna haken nieuwe items aan (regel hierboven), en wat los blijft en samen een groep van 6+ met een
   dekkende naam vormt, wordt een nieuw onderwerp. Een onderwerp houdt zijn nummer. Opnieuw maken kan alleen
   met de hand en houdt nummers aan via overlap (het nieuwe onderwerp krijgt het nummer van het oude waar de
   meeste van zijn items vandaan komen, bij minstens de helft).
5. **Gebieden** zijn groepen van onderwerpen (Louvain op de koppelingen tussen onderwerpen). Een gebied heet
   naar de soort nieuws die er minstens 45 % van is (de bestaande `event_type`: Politiek, Buitenland,
   Misdaad, …) met de eerste namen van zijn grootste onderwerpen; anders alleen die namen.
6. **Namen zonder AI**, met de dekkingsregel als bewaker. Namen komen uit analysetitels, koppen en
   `event_entities`; een naam die `name_defect` (`backend/app/services/entity_research/roles.py`) afkeurt of
   aan elkaar geplakte tekst is ("onCarrie ten Napel"), telt niet. Een onderwerp houdt zijn naam tot het de
   helft gegroeid is. AI-namen ("Oorlog in Oekraïne: het vredesplan") zijn fase 3, als schakelaar met kosten
   `tokens`, na een blinde vergelijking.
7. **Plek op de kaart.** t-SNE één keer over alles; daarna staat een item vast. Elk item van een onderwerp
   wordt naar het midden van zijn onderwerp getrokken (verder dan 1,5 × de mediane afstand komt op die
   rand), zodat een onderwerp één wolk is en de naam klopt met wat eronder ligt. Een nieuw item komt bij het
   gemiddelde van zijn hoogstens 5 sterkste buren in hetzelfde onderwerp, met een kleine vaste verschuiving.
   Opnieuw leggen alleen met de hand, met de oude plekken als start.
8. **Kleur.** Puntjes zijn grijs. Blauw is het gekozen onderwerp, oranje een zoektreffer (`accent.blue`,
   `accent.orange`). Buren van het gekozen onderwerp krijgen hun naam in beeld en donkerder puntjes, geen
   derde kleur. Geen kleur per gebied: op een puntenwolk zijn hoogstens drie kleuren uit elkaar te houden.
9. **Schakelaar.** `atlas` in Beheer, standaard uit. Uit = er wordt niets berekend. De link in de masthead
   en de pil op de eventpagina verschijnen alleen als `atlas_topics` rijen heeft; weghalen van de site is
   `POST /admin/trigger/atlas?clear=true`.
10. **Wie praat? en Welke kranten?** niet in fase 1. De verhouding per krant (de NOS brengt de oorlog in
    Oekraïne 2,1× zo vaak als gemiddeld, Het Parool 0,2×) hangt af van wat de feeds bevatten; dat vraagt een
    eigen meting, zoals bij de stille kranten in Story 14.49.

## Bouw

Volgorde: Stap 0 → drempel → Stap 1 → Stap 2 → Stap 3. Niet committen zonder vragen. Andere sessies werken in
dezelfde bestanden (`admin.py`, `exploration_service.py`, `publish_service.py`, `models.py`): eerst
`ListAgents`. De backend staat uit en het nieuws is gepauzeerd; alles moet met een script kunnen, zonder de
backend te starten.

### Stap 0 — meten, vóór alle code voor de site

`scripts/measure_atlas.py` (geen AI, schrijft alleen in `data/atlas-measure/`, die map in `.gitignore`). De
scripts in `data/exports/atlas-schets/` zijn de uitgangspunten:

- `build_sketch.py`: graaf uit `event_relations`, Louvain, aanhaken van te kleine groepen.
- `measure_consensus.py`: `consensus()` en de dekking van een naam.
- `labels2.py`: namen ten opzichte van de buren in hetzelfde gebied.
- `measure_attach.py`: nieuwe items laten aanhaken.
- `measure_res.py`: fijnere onderwerpen.

Te bouwen en te meten:

1. De maakprocedure van Beslissing 4 en 5 als pure functies in `backend/app/services/event_atlas.py`
   (`build_topics`, `name_topic`, `name_coverage`, `attach`, `new_topics`, `build_areas`, `keep_ids`).
2. Stabiliteit: twee keer maken met andere seeds. Items die bij hun onderwerp blijven ≥ 90 % (nu 87 % met 8
   runs; meer runs of een hogere grens proberen). Gebieden ook ≥ 90 %.
3. Verslag: aantal onderwerpen, deel van de items in een benoemd onderwerp, deel los, de 30 grootste
   onderwerpen met naam en dekking, en apart alles in het gebied van Oekraïne (het voorbeeld van de
   eigenaar: ≥ 70 % van de 370 titelitems in één gebied).
4. Blind, twee beoordelaars (agents, zoals bij de eerdere drempels), elk los:
   - 60 items uit benoemde onderwerpen, met de naam en de 8 grootste titels van het onderwerp: "hoort erbij /
     hoort er niet bij / niet te zeggen". Drempel ≥ 90 % hoort erbij.
   - 30 onderwerpen met naam en 8 titels: "zegt de naam waar dit over gaat?". Drempel ≥ 90 %.
5. Door de tijd: maken op alles vóór 9 november 2026, dan 9–19 november laten aanhaken. Oude items houden
   hun onderwerp (100 %, per ontwerp). 40 aangehaakte nieuwe items blind: ≥ 90 % hoort erbij. De nieuwe
   groepen met naam in het verslag, met de vraag of een beoordelaar ze een eigen onderwerp vindt of een
   bestaand (bijvoorbeeld "coalitie · vvd · cda" naast de formatie).
6. De kaart: na het trekken ligt ≥ 95 % van de items van een benoemd onderwerp binnen de straal van zijn
   wolk; een schermafdruk van de hele kaart (een losse HTML zoals de schets) voor de eigenaar.

Haalt een drempel het niet: stoppen, de cijfers aan de eigenaar, geen UI.

### Stap 1 — backend (geen AI)

1. **Migratie `database/migrations/038_atlas.sql`**, op beide databases, idempotent
   (`030_beoordelingskader.sql` is het voorbeeld voor twee gepubliceerde tabellen met RLS):
   - `atlas_topics`: `id` integer PK (de backend geeft het nummer, nooit hergebruikt), `level` smallint
     (1 gebied, 2 onderwerp), `parent_id`, `label` jsonb (hoogstens 3), `kind` text (gebied), `names` jsonb,
     `coverage` real, `item_count`, `first_seen_at`, `last_seen_at`, `x`, `y` real (plek van de naam),
     `near` jsonb (`[{id, score}]`, hoogstens 5), `stats` jsonb (leeg, fase 2), `computed_at`.
   - `event_atlas`: `event_id` integer PK **zonder foreign key** (met het archief staat het item niet meer
     in Supabase; zelfde reden als `story_id`), `topic_id`, `area_id` (beide mogen leeg: los), `x`, `y` real
     (0–1), `title`, `title_fold` (kleine letters zonder accenten, voor zoeken), `slug`, `first_seen_at`,
     `outlets` jsonb, `outlet_count` smallint, `event_type`, `follows_event_id` (overgenomen van `events`,
     voor de lijnen van een verhaal in het verloop), `computed_at`. Index op `topic_id`.
   - RLS aan op beide, alleen een leesbeleid voor anon en authenticated.
   - Twee functies (SECURITY INVOKER, STABLE, `GRANT EXECUTE` aan anon):
     `atlas_points()` geeft één jsonb met alle punten als rijtjes
     `[event_id, x, y, topic_id, dag, outlet_count, online]` (`online` = het item staat in `events`; x en y
     op 4 decimalen; ±120 KB gezipt bij 10.000 items, één verzoek in plaats van elf pagina's van 1.000);
     `atlas_search(q text)` geeft de `event_id`'s met `title_fold LIKE '%q%'` (hoogstens 3.000) en de
     onderwerpen waarvan naam of namen `q` bevatten. De website haalt zelf de accenten uit `q`.
   - Nieuwe tabellen raken geen bestaande tabel: geen wachttijd op sloten in Supabase.
2. **Modellen** `EventAtlas`, `AtlasTopic` in `backend/app/db/models.py`, naast `EventPlace`.
3. **Service `backend/app/services/event_atlas.py`** (`EventAtlasService`, `get_event_atlas_service()`,
   opzet als `EventPlacesService`):
   - `build(dry_run)`: alles maken (Stap 0), t-SNE (`sklearn.manifold.TSNE`, cosine, perplexity 40,
     PCA-start, vaste seed; `data/exports/atlas-schets/tsne_layout.py`), trekken, wegschrijven. Met de hand.
     De centroids en de relaties komen uit `RelatedEventsService.cache` (`EventVectorCache.vectors`) en
     `event_relations`. `scikit-learn` 1.3.2 staat in `requirements.txt`; `networkx` (3.5, voor Louvain)
     zit alleen in de venv omdat torch het meebrengt: zet het met versie in `requirements.txt`.
   - `refresh(event_ids | None)`: nieuwe items aanhaken en plaatsen, nieuwe onderwerpen uit wat los is van
     de laatste 30 dagen, titels en kranten bijwerken, samengevoegde items weg, tellingen en `near` van
     geraakte onderwerpen bijwerken. Schrijft alleen rijen die veranderen (de publisher stuurt wat
     verandert). Raakt nooit het onderwerp of de plek van een item dat er al stond.
   - `rebuild(relayout)`: opnieuw maken met behoud van nummers (`keep_ids`); zonder `relayout` blijven de
     plekken.
   - `clear()`, `status()`.
4. **Haak** in `backend/app/services/exploration_service.py`: `_refresh_atlas(event_ids, correlation_id)`
   naast `_refresh_places`, aangeroepen ná `self.related_service.refresh(...)` in `refresh_for_event` en
   `refresh_active`. Mag nooit de exploration stoppen (zelfde vorm als `_refresh_loose`).
5. **Publisher** (`backend/app/services/publish_service.py`, `PUBLISHED_TABLES`):
   `PublishedTable("atlas_topics", key=("id",))` en `PublishedTable("event_atlas", key=("event_id",))`
   (met archief) of met `window=_shown("t.event_id")` (zonder). Geen `init-publish` voor een nieuwe tabel
   (dat merkt elke rij als gepubliceerd): `ensure_local_schema` maakt de triggers.
6. **Schakelaar** `atlas` in `settings_registry.py` (soort switch, standaard uit, kosten gratis).
7. **Admin** in `backend/app/routers/admin.py`: `POST /admin/trigger/atlas` (`dry_run`, `rebuild`,
   `relayout`, `clear`) en `GET /admin/atlas/status`. Zonder backend: `scripts/atlas.py build|refresh|status
   [--publish]`, met `ensure_local_schema()` vooraf en `publish_once()` achteraf zoals
   `scripts/add_post.py`.
8. **Tests** (`backend/tests/unit/test_event_atlas.py`, dekking ≥ 80 % van de service): consensus op een
   speelgraaf, de aanhaakregel (drempel, steun, herhaling), naam en dekking, splitsen tot de naam dekt,
   `keep_ids`, een nieuw item krijgt een plek en verplaatst niets, samengevoegd item verdwijnt, schakelaar
   uit = niets.
9. **CLAUDE.md**: een alinea "Atlas (Story 14.55)" en de admin-regels, zoals bij Kaart.

### Stap 2 — frontend, het beginnetje

Nieuwe bestanden:

- `frontend/app/onderwerpen/page.tsx`: metadata en `<Suspense>`, zoals `app/kaart/page.tsx`.
- `frontend/lib/atlas/data.ts`: types, `fetchAtlas()` (`atlas_points` via `rpcOrNull` uit `lib/rpc.ts` +
  alle rijen van `atlas_topics`), `fetchTopicItems(topicId)`, `searchAtlas(q)`, `getEventTopic(eventId)`,
  en pure helpers: `periods(days)` (de tijdas met gaten: aaneengesloten dagen, gat > 2 dagen = nieuwe
  periode), `fold`, `topicLabel`.
- `frontend/lib/atlas/view.ts`: pure functies voor het doek: `layout`, `fitTo`, `core` (de dichtste 80 %
  van een onderwerp, anders zoomt een dwaler te ver uit), `nearest`, `placeLabels` (namen die elkaar niet
  raken, grootste eerst). De functies met die namen in
  `data/exports/atlas-schets/atlas_template.html` zijn de referentie.
- `frontend/components/atlas/AtlasPage.tsx` ("use client", SWR, toestand in het adres zoals
  `components/kaart/KaartPage.tsx`: `onderwerp`, `q`, `van`, `tot`, `item`).
- `frontend/components/atlas/AtlasMap.tsx`: canvas voor de puntjes, DOM voor de namen, aanwijzer-events
  zoals `components/kaart/WorldGlobe.tsx` (slepen, knijpen, wiel, tik), knoppen + − Alles.
- `frontend/components/atlas/TimeBar.tsx`: items per dag met de gaten zichtbaar, het gekozen onderwerp in
  blauw eroverheen, slepen kiest een periode, tik kiest een hele periode, pil "Hele periode".
- `frontend/components/atlas/TopicPanel.tsx`: onder de kaart. Serif kop met de naam, één regel (aantal
  items, eerste en laatste dag, gebied), kaart "Het verloop" (een puntje per item per dag, groter = meer
  kranten, lijnen tussen items van één verhaal via `follows_event_id`), en pillen "Grootste items" en
  "Ernaast". Een item opent `/event/<slug of id>` (zoals `NearbyNews.tsx`); een item dat niet meer online
  is, toont titel, dag en kranten.

Het beeld en het gedrag: zoals de schets, zonder de ordeningen Wanneer en Waar, zonder de tabs Wie praat?,
Welke kranten? en Waar?, en zonder het blok "Zo is deze schets gemaakt".

- Uitgezoomd staan de namen van de gebieden (serif); vanaf zoom 2,2 de namen van de onderwerpen (pil),
  grootste eerst, zonder overlap. Los nieuws heeft geen naam.
- Zoeken: treffers oranje, eronder de onderwerpen met de meeste treffers als pillen, Enter kiest de eerste.
- Een onderwerp kiezen (naam, puntje, zoekpil, "Ernaast"): de kaart zoomt naar de kern, het paneel vult
  zich, het adres krijgt `?onderwerp=`.
- Start zonder keuze: de hele kaart, met het onderwerp met de meeste items van de laatste 7 dagen gekozen,
  zodat er meteen iets te lezen staat (zoals `/kaart` opent met de drukste plek).
- Telefoon: het doek is `clamp(340px, 60vh, 580px)` hoog en vangt één vinger (`touch-action: none`);
  erbuiten scrolt de pagina. Geen horizontaal scrollen op 390 px.

Tests: jest voor `lib/atlas/*.ts` (`periods`, `fold`, `fitTo`, `nearest`, `placeLabels`) in
`frontend/__tests__/atlas/`; Playwright met een vaste dataset van ±300 punten (`lib/atlas/fixture.ts`,
`?demo=1`, zoals `/event/demo`): de pagina opent, zoeken kleurt, een onderwerp kiezen vult het paneel, 390
px zonder horizontaal scrollen. Bouwen met `NEXT_DIST_DIR=.next-test`. Schermafdrukken op 1440 en 390 px
naast de schets leggen.

### Stap 3 — aansluiten

- `frontend/components/atlas/AtlasNavLink.tsx` in `app/layout.tsx`: toont "Onderwerpen" als `atlas_topics`
  een rij heeft (één kleine vraag, antwoord een uur in `sessionStorage`).
- `NearbyNews.tsx`: de pil "Alles over <naam>" als het item een rij in `event_atlas` met een onderwerp heeft,
  ook als er verder niets dichtbij is.
- `/onderwerpen?onderwerp=<id>&item=<eventId>` omcirkelt dat item op de kaart en in het verloop.

## Drempel vóór de eigenaar het ziet

- Stap 0 gehaald (stabiliteit ≥ 90 %, twee blinde steekproeven ≥ 90 %, aanhaken ≥ 90 %).
- `make test` en `make lint` groen voor wat nieuw is; een test die op HEAD al faalde, apart melden.
- `scripts/atlas.py build --publish` gedraaid; in Supabase evenveel rijen als lokaal (tellen met de
  `SUPABASE_DATABASE_URL`, één keer).
- `/onderwerpen` op de preview: "Oekraïne" zoeken geeft de onderwerpen van de oorlog, een onderwerp toont
  zijn verloop over de periodes, een item van november opent zijn pagina.

## Later (elk met een eigen meting)

- Fase 2: de ordening "Wanneer" (banen per gebied); de tabs "Wie praat?" (uit `event_coverage.voices`),
  "Welke kranten?" (Beslissing 10) en "Waar?" in `atlas_topics.stats`; de rij op de voorpagina.
- Fase 3: `/kaart?onderwerp=`, de actorpagina, onderwerpen in de zoekbalk van de voorpagina, AI-namen als
  schakelaar, de eerste alinea van de samenvatting bij oude items.

## Risico's

- **Rommelbakken.** Ruim de helft van het nieuws heeft geen onderwerp met een dekkende naam. De kaart moet
  ook dan rustig zijn: los nieuws is grijs en naamloos.
- **Verschuivende groepen.** Opgelost door vast te houden wat er staat; de prijs is dat een fout in de
  eerste verdeling blijft tot iemand opnieuw maakt. `rebuild` houdt nummers aan, maar een adres van een
  gesplitst onderwerp kan bij de grootste helft uitkomen.
- **Gaten in de tijd.** Het archief is zes periodes; de tijdbalk toont de gaten. Een patroon over maanden
  is hier een patroon over periodes.
- **Opslagregel van 6 december.** Het archief licht houdt titels van oud nieuws in Supabase. Het zijn eigen
  titels en ±16 MB per jaar, maar het is de keuze van de eigenaar.
- **Telefoon.** 10.000 puntjes op een canvas liepen in de schets goed op een laptop; niet getest op een
  telefoon. Uitweg: buiten het gekozen gebied alleen de items van 60 dagen tekenen.
- **Namen uit NER.** Aan elkaar geplakte namen en woorden als "Direct" kwamen in de schets voor; de filters
  van Beslissing 6 moeten in de steekproef van Stap 0 blijken te werken.
- **t-SNE verklaart niets.** De plek zegt alleen "lijkt in tekst"; de richting betekent niets. Daarom is het
  onderwerp de eenheid (met een naam die uit zijn items komt) en wordt elk item naar zijn onderwerp
  getrokken. Blijft het beeld onrustig, dan is de uitweg een indeling zonder t-SNE: gebieden als cirkels,
  onderwerpen erin gepakt.

## Uitslag Stap 0 (2026-12-09, Opus): drempel niet gehaald, gestopt vóór database en site

Gebouwd: de rekenfuncties (`backend/app/services/event_atlas.py`, 14 tests in
`backend/tests/unit/test_event_atlas.py`) en `scripts/measure_atlas.py` (verslag en steekproeven in
`data/atlas-measure/`). Wijzigingen tegenover het plan: ook het fijner splitsen gaat via consensus; gebieden
zijn zonder toeval (gemiddelde-koppeling van de onderwerpvectoren, cosinus 0,35), want Louvain-gebieden hielden
maar 70–85 %.

| Meting | Uitkomst | Drempel |
|---|---|---|
| Stabiliteit onderwerpen (16 runs, drie paren) | 88–92 % | 90 % |
| Stabiliteit gebieden | 78–85 % | 90 % |
| Items in een benoemd onderwerp | 58 % van 8.895 | — |
| Blind, hoort het item erbij (60) | A 26, B 29 ja; beide ja 26 (43 %); eens in 55 | 90 % |
| Blind, aangehaakt item hoort erbij (40) | A 16, B 21 ja | 90 % |
| Blind, zegt de naam het (30) | A 8, B 10 ja; samenhang 9 en 8 | 90 % |

Wat misgaat: de graaf van `event_relations` ("zelfde thema") verbindt nieuws dat alleen een soort of een
land deelt. Een onderwerp "Gaza · Israël" krijgt het Nederlandse paviljoen in Auschwitz, "Oekraïne" krijgt
Schröder in het Russische bedrijfsleven, "Vanmiddag · zon · graden" krijgt MH370. Kleine onderwerpen zijn
rommelbakken met namen uit entertainment en sport ("Annemarie Koekoek · Anthony Joshua"); de dekkingsregel
laat ze door, omdat zulke namen in hun eigen titels staan. Goed gaan: Sudan, Arsenal, de boeren en de BBB, de
Franse staatsschuld, de Televizier-Ring, Rwanda.

Volgende stap is de keuze van de eigenaar (zie het antwoord in de sessie van 2026-12-09).

## Ronde 2 en 3 (2026-12-09, eigenaar: "1 ja 2 goed idee 3 met haiku misschien.. maak het togglebaar")

1. **Strenge graaf** (`strict_edges`): twee items zijn gekoppeld als ze elkaars 30 naaste buren in tekst
   zijn (cosinus ≥ 0,6) en een zeldzame persoon, organisatie, plaats of groep delen (samen idf ≥ 3; een naam
   in meer dan 2 % van de items, zoals Trump of Israël, telt niet; landen tellen niet).
2. **Alleen grote onderwerpen van hard nieuws** (`is_shown`): 10+ items, minder dan de helft entertainment,
   sport, weer of koningshuis.
3. **Haiku** (stap `atlas_check`, `backend/app/llm/atlas_check.py`): per onderwerp één aanroep. Haiku geeft
   een naam en zegt welke koppen niet over de zaak gaan; minder dan vijf over één zaak = geen onderwerp.
   Voor nieuwe items één aanroep per onderwerp: welke nieuwe koppen horen erbij. Onderwerpen met dezelfde
   naam worden één onderwerp. Eerste prompt ("één zaak", de helft moet erbij) wees ook "Oorlog in Oekraïne"
   af, omdat de vredesbesprekingen een andere zaak zouden zijn; de regel noemt nu een oorlog met alles
   eromheen.

| Meting | Strenge graaf | + Haiku | Drempel |
|---|---|---|---|
| Stabiliteit onderwerpen / gebieden | 97,7 % / 93,2 % | (zelfde basis) | 90 % |
| Item hoort erbij (60, A / B) | 37 / 37 | 59 / 59 (1 onduidelijk) | 90 % |
| Aangehaakt item hoort erbij (A / B) | 20 / 20 van 40 | 34 / 34 van 34 | 90 % |
| Naam zegt het (30, A / B) | 10 / 11 | 30 / 30, samenhang 30 / 30 | 90 % |

De prijs: 31 onderwerpen met 408 van de 8.908 items (54 kandidaten, 19 geen onderwerp). Kosten: ±110
Haiku-aanroepen voor het hele archief, daarna een paar per dag. Zonder Haiku haalt de atlas de drempel niet,
dus de schakelaar `atlas` zet het geheel aan, met kosten `tokens`; de provider staat in
`provider_atlas_check` (standaard `claude-code:haiku`). Antwoorden en steekproeven:
`data/atlas-measure/ai/`.

## Gebouwd (2026-12-09, fase 1)

- Backend: `event_atlas.py` (pure functies + `EventAtlasService`: `build`, `refresh`, `clear`, `status`),
  `llm/atlas_check.py`, migratie 038 (beide databases gedraaid), modellen `AtlasTopic`/`EventAtlas`, publisher
  (zonder venster: archief licht, mijn aanbeveling; `publish_tables` voor een nieuwe tabel zonder herstart),
  schakelaar `atlas` + `provider_atlas_check`, haak `_refresh_atlas` in de exploration refresh, admin
  `/trigger/atlas` en `/atlas/status`, `scripts/atlas.py`. Tests: `test_event_atlas.py`, `test_atlas_check.py`.
- Eén keer gebouwd en gepubliceerd: 33 onderwerpen, 431 items in een onderwerp, 8.908 items op de kaart, 21
  gebieden (meest één onderwerp groot; hun naam staat alleen in de regel onder de kop). 287 s, ±55 Haiku-aanroepen.
- Website: `/onderwerpen` (`components/atlas/*`, `lib/atlas/*`), link in de masthead vanaf tabletbreedte (op
  een telefoon paste hij er niet bij), pil "Alles over …" in "Dichtbij dit nieuws". Jest: `__tests__/atlas/`.
- Nieuwe onderwerpen uit los nieuws (eigenaar "doe alles"): de dagelijkse refresh legt het losse nieuws van 30
  dagen naast elkaar; een grote groep hard nieuws gaat naar Haiku, een groep wordt maar één keer gevraagd
  (`data/atlas_state.json`). Dezelfde naam als een bestaand onderwerp = erbij.
- Niet gebouwd: Wanneer/Waar, Wie praat?/Welke kranten?, de rij op de voorpagina, de Playwright-test met een vaste dataset.
- Een draaiende backend kent de nieuwe tabellen en de haak pas na een herstart.
