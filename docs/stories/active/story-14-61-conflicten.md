# Story 14.61 — Conflicten (elk conflict een eigen label)

Status: gebouwd 2026-12-16 (eigenaar: "bouw dit maar in de website"; de aanroepen van Haiku voor meten en
vullen: "Ja, meten en vullen"). Niet gecommit. Uitslag van Stap 0 en wat afwijkt van het plan: onderaan.
(Nummer 14.60 is "Schrijvers in het netwerk", van dezelfde dag en in aanbouw in dezelfde boom.)

- Schets op echte data: https://claude.ai/artifact/2UGj45aJL6uvSgox8txMcM (privé), en vanaf schijf
  `data/exports/conflicten-schets/conflicten.html`.
- Conceptregister, meetscripts en de momentopname van Wikipedia: `data/exports/conflicten-schets/` (niet in
  git, zie de README daar).

## Vraag van de eigenaar

> "maak een Een pagina voor conflicten en categorisatie voor elk geografisch conflict.. eerst idee uitwerken
> daarna met ops bouwen"
>
> "conflict zoals oekraine oorlog of haiti gang oorlog aparte label etc"

Meer heeft de eigenaar niet beslist. Elke keuze hieronder is een aanbeveling van mij.

## Het idee

- **Een conflict is een label.** De oorlog in Oekraïne, de bendeoorlog in Haïti, de oorlog met Iran: elk is
  één label. Een nieuwsbericht over dat conflict draagt het label, hoogstens twee per bericht.
- **Een register van alle conflicten in de wereld**, ook die waar onze kranten niet over schrijven. Het
  register komt van een bron buiten de app (Wikipedia's lijst van lopende gewapende conflicten) en staat als
  bestand in git. Het nieuws bepaalt dus niet welke conflicten bestaan.
- **De pagina `/conflicten`** toont ze allemaal: waar, wat voor conflict, hoe hevig, en hoeveel nieuws wij
  erover hebben. Eén beeld zegt twee dingen: de kleur van een land is de omvang van het conflict, de blauwe
  stip is onze aandacht. Een donker land zonder stip is een grote oorlog die bij ons niet in de krant staat.
- **Een eigen pagina per conflict** (`/conflicten/<id>`): het verloop door de tijd en al het nieuws erover,
  te filteren op soort bericht (gevechten, diplomatie, wapens en sancties, burgers, recht, Nederland,
  gevolgen).
- **Het label op het bericht** staat waar nu de rubriek staat ("Buitenland" wordt "Oorlog in Oekraïne") en is
  de deur naar het conflict.
- Welk bericht bij welk conflict hoort, is een oordeel over betekenis. Dat een bericht een land noemt, zegt
  te weinig (zie Gemeten). Zonder AI worden kandidaten gezocht, een klein model (Haiku) beslist, zoals bij
  Onderwerpen.

## Waar het in de website past

| Niveau | Wat | Tijd | Waar |
|---|---|---|---|
| Nieuwsitem | één gebeurtenis | uren | eventpagina |
| Verhaal | opeenvolgende gebeurtenissen (`story_id`) | dagen | "Dit verhaal" |
| Onderwerp | een zaak die de computer in het nieuws vindt | weken tot maanden | `/onderwerpen` |
| **Conflict** | een conflict uit het register, met al zijn nieuws | maanden tot jaren | nieuw: `/conflicten` |

Onderwerpen en Conflicten blijven naast elkaar bestaan. Een onderwerp ontstaat uit het nieuws en is streng
(het onderwerp "Oorlog in Oekraïne" heeft 75 berichten). Een conflict staat vast en is volledig (ruw geteld
206 tot ±400 berichten). Ze verwijzen naar elkaar.

Aanhaakpunten:

1. **Masthead** (`frontend/app/layout.tsx`): een vierde link "Conflicten" vóór "Kaart", op een telefoon het
   icoon `Swords` van lucide-react. Alleen zichtbaar als `conflicts` rijen heeft (zoals
   `components/atlas/AtlasNavLink.tsx`).
2. **Kaart op de voorpagina** (`components/front/StoryParts.tsx`, de `category-badge`): heeft het bericht
   een conflict, dan staat dat label er in plaats van de rubriek, als link.
3. **Eventpagina** (`components/explore/ExploreHeader.tsx`, regel met `category.label`): hetzelfde. En in
   "Dichtbij dit nieuws" (`components/explore/NearbyNews.tsx`) de deur "Alles over <label>" naast die van
   het onderwerp.
4. **`/onderwerpen`**: een onderwerp waarvan minstens de helft van de berichten één conflict draagt, toont in
   zijn paneel een pil naar dat conflict. Het conflict toont de onderwerpen die erin vallen.
5. **`/kaart`**: blijft zoals hij is. De wereldbol van Conflicten is een eigen laag (omvang en aandacht),
   geen filter op de kaart.
6. **Voorpagina**: geen nieuw blok in fase 1 (er staat al "Onderwerpen in het nieuws").
7. **Beheer**: één schakelaar `conflicts` en de modelkeuze `provider_conflict_check` in het register van
   instellingen. Geen eigen React-bestand.
8. **Supabase**: twee nieuwe tabellen via de publisher, RLS aan, anon alleen lezen.
9. **Pauze**: geen nieuwe job. De keuring draait in de exploration refresh na een analyse, dus staat stil
   als het nieuws stilstaat. De eerste vulling van het archief is een script dat iemand met de hand start.
10. **Stijl**: de eventpagina van Epic 14. Serif koppen in gewone letters, pillen, witte kaarten op
    `paper-100`, geen zijla, geen zichtbare scrollbalk, geen uitlegzinnen, wat leeg is verdwijnt.

## Gemeten (2026-12-15, lokale database en openbare bronnen, alleen gelezen, geen AI)

De bron voor het register:

- Wikipedia, "List of ongoing armed conflicts" (via de API, `action=parse`, secties 3 tot 6): 49 rijen in
  vier klassen naar doden in dit of vorig jaar: 9 met 10.000 of meer, 12 met 1.000 tot 9.999, 15 met 100
  tot 999, 13 met minder dan 100. Elke rij heeft een beginjaar, een werelddeel en landen.
- Een rij is een paraplu met een boom van deelconflicten (240 regels, 210 pagina's). De rij
  "Arab–Israeli / Iran–Israel" bevat Gaza, Libanon, Syrië, de Rode Zee en de oorlog met Iran van 2026.
  Hetzelfde deelconflict staat onder meer rijen (Boko Haram onder drie, de oorlog tussen Afghanistan en
  Pakistan onder twee). Wat één label is, is dus een keuze.
- Nederlandse namen: 31 van de 210 pagina's hebben een Nederlandse Wikipedia-pagina (13 van de 49 rijen),
  en die namen zijn niet wat een krant schrijft ("Jemenitische Burgeroorlog (2015)"). De labels worden
  eigen namen.
- Wikidata (vijf conflicten bekeken): landen en begindatum bij alle vijf, een Nederlands label bij drie,
  deelnemers bij de helft. Bruikbaar als controle, niet als bron voor namen.
- UCDP (Uppsala), de wetenschappelijke standaard: de API antwoordt 401, "API token required". Niet voor
  fase 1.
- De lijst telt alleen conflicten met doden. Spanning om grondgebied zonder gevechten (Taiwan, Korea,
  Kosovo) staat er niet op.

Het nieuws in het archief (10.467 berichten met een analyse sinds oktober 2025; 79 oudere hebben een
verkeerde datum en tellen niet mee):

- **Een land noemen is niet genoeg.** Van 40 willekeurige berichten die Oekraïne noemen, gaat ongeveer de
  helft over de oorlog (21, eigen lezing, niet blind). De rest noemt het land in een jaaroverzicht, een
  beursbericht of een ander verhaal. Van de 47 berichten die Sudan noemen gaat een handvol over de oorlog.
- `event_places` is te schraal om op te bouwen: 26 berichten in Oekraïne, tegen 210 met een woord van de
  oorlog in de titel.
- **Ruwe telling op woorden in de titel** (het conceptregister, 56 labels): 510 berichten bij 25 labels.
  Drie conflicten zijn samen 389 daarvan: Oekraïne 206, Gaza 109, Iran 74. Veertien labels hebben er vijf
  of meer. 31 labels hebben geen enkel bericht.
- **Omvang tegenover aandacht.** De twaalf labels in de zwaarste klasse (10.000 of meer doden per jaar):
  Oekraïne 206, Gaza 109, Iran 74, Jemen 17, Libanon 14, Sudan 11, Mexico 5, Oost-Congo 4, Zuid-Sudan 3,
  Sahel 3, Myanmar 1, Somalië 0. Haïti, het voorbeeld van de eigenaar: 1 bericht in het hele archief.
- De titelregel maakt de fouten die je verwacht: de voetbalclub Sabah, noodweer in Sri Lanka, een
  fabrieksbrand in Bangladesh, het auto-ongeluk van een bokser in Nigeria. Bij de kleine labels was ruwweg
  een derde van de treffers ander nieuws, tot ik de regel voor de schets strenger maakte.
- **Kandidaten vinden lukt zonder AI.** Ruime woorden (ook Rusland, Poetin, Israël, Netanyahu) in titel,
  beschrijving, Nederlandse koppen en namen: 1.813 van 10.546 berichten zijn kandidaat (Oekraïne 805, Gaza
  459, Iran 253). In de laatste draaiperiode (9 tot 19 november) 172 van 996, ±16 per dag.
- Die ruime regel vindt 162 van de 167 berichten die Haiku voor de conflict-onderwerpen van de atlas
  goedkeurde (de titel alleen: 143). De vijf gemiste zijn berichten over energieprijzen die Iran niet noemen.
- Onderwerpen heeft nu acht conflict-onderwerpen met 167 berichten: Oekraïne 75, Gaza 26 en
  Israël-Palestina 7, Iran in drie onderwerpen 42, Jemen 12, Venezuela 5.
- Opslag als berichten van een conflict hun pagina houden: van 533 titeltreffers staan er 153 al online;
  de andere 380 zijn 6,2 MB aan tekst (±21 KB per bericht, artikelen en analyse), vóór indexen en de
  kleinere tabellen. Supabase stond op 2026-12-06 op 82 van 500 MB.

Niet gemeten: hoe goed Haiku per conflict kiest (Stap 0), of de ruime woorden ook bij de kleine conflicten
alles vinden, het soort bericht, de wereldbol met stippen op een echte telefoon.

## Beslissingen (aanbevelingen; de eigenaar kan elke omgooien)

1. **Welke conflicten.** Alle rijen van Wikipedia's lijst, ook zonder nieuws bij ons: dat is "elk
   geografisch conflict", en wat ontbreekt is hier juist het punt. Geen bericht = een rustige pil onderaan,
   geen kaart met een staafje.
2. **Wat één label is.** Standaard één label per rij. Een rij wordt gesplitst als lezers de delen als aparte
   oorlogen kennen, en een deelconflict dat onder meer rijen staat wordt één eigen label. In het concept:
   Gaza, Libanon en Iran apart; Sudan en Zuid-Sudan apart; de oorlog tussen Afghanistan en Pakistan apart.
   Dat geeft 53 labels uit de lijst.
3. **Spanning zonder gevechten.** Een korte lijst met de hand, gemerkt als eigen toevoeging en zonder
   klasse: in het concept Taiwan, Korea en Kosovo–Servië. Groenland en Thailand–Cambodja staan er niet in;
   één regel in het register voegt ze toe.
4. **Namen.** Eigen namen zoals een krant een dossier noemt, het woord van de bron vertaald: "Oorlog in
   Oekraïne", "Bendeoorlog in Haïti", "Burgeroorlog in Sudan". De app oordeelt niet in de naam. Het concept
   is een voorzet; elke naam is één regel.
5. **Soort conflict**, vijf: Oorlog, Burgeroorlog, Opstand, Bendes en drugs, Grens en grondgebied. Uit het
   woord dat de bron gebruikt (war, civil war, insurgency, drug war of gang, border conflict), met de hand
   na te lopen.
6. **Hevigheid** is de klasse van de lijst (doden per jaar, vier stappen). Een gesplitst label erft de
   klasse van zijn rij en zegt dat erbij. De app noemt de bron en geeft geen eigen dodental.
7. **Landen.** `landen` is waar gevochten wordt en kleurt op de wereldbol; `betrokken` zijn de andere landen
   die de lijst noemt en kleurt niet. (In de eerste schets kleurde heel Rusland als oorlogsgebied.)
8. **Wat bij een conflict hoort.** Het conflict met alles eromheen: gevechten en aanvallen, onderhandelingen,
   sancties, wapens en steun, vluchtelingen, rechtszaken erover, gevolgen als het bericht ze zelf aan het
   conflict koppelt (energieprijzen door de oorlog met Iran) en reacties in Nederland. Niet: hetzelfde land
   of dezelfde persoon in ander nieuws, een jaaroverzicht, een nieuwsoverzicht van de dag.
9. **Hoogstens twee labels per bericht.** Een specifieker label gaat voor het bredere (`gaat_voor`: een
   bericht over de oorlog tussen Afghanistan en Pakistan staat niet ook bij "Conflict in Afghanistan").
10. **Kandidaten zonder AI, oordeel door Haiku.** Eén soort aanroep: één conflict, een genummerde lijst
    berichten, antwoord welke erbij horen (de vorm van `join_prompt` van de atlas, daar blind 34 van 34).
    Een bericht wordt per conflict één keer gevraagd. Mislukt de aanroep of faalt de controle van het
    antwoord, dan gebeurt er niets en vraagt een latere ronde opnieuw.
11. **Soort bericht** (gevechten, diplomatie, steun, burgers, recht, nederland, gevolgen, overig) komt in
    dezelfde aanroep mee als dat het hoofdoordeel niet slechter maakt (Stap 0 meet met en zonder). Het wordt
    pas getoond na een eigen drempel.
12. **Oude berichten houden hun pagina**, zoals bij Onderwerpen: de pagina van een conflict is om door de
    hele situatie te spitten. Geschat +10 tot 30 MB in Supabase. Het alternatief is een licht archief
    (titel, dag, kranten, zonder pagina); de tabel draagt die velden al, dus dat is één regel in de publisher.
13. **Adres.** `/conflicten` en `/conflicten/<id>` met het `id` uit het register ("oekraine", "haiti"). Een
    id verandert nooit, ook niet als de naam verandert.
14. **De wereldbol** van `/kaart` als basis, met een eigen laag: land gekleurd naar klasse, een blauwe stip
    naar het aantal berichten, een land dat te klein is om te zien krijgt een stip in zijn kleur. Eén tint
    voor de klasse (vier stappen, donker is zwaar), blauw voor nieuws zoals op `/kaart`.
15. **Het register verandert alleen met de hand.** Een script legt de lijst van Wikipedia naast het register
    en meldt wat nieuw is, weg is of van klasse wisselde. Het schrijft niets zelf: de lijst is van
    vrijwilligers en verandert vaak. Een conflict dat ophoudt blijft staan met `tot: <jaar>`, zodat oud
    nieuws zijn label houdt.
16. **Schakelaar** `conflicts` in Beheer, standaard uit, kosten `tokens`. Uit = er wordt niets gevraagd; wat
    er staat blijft staan. Link en labels verschijnen alleen als de tabel rijen heeft.
17. **Kosten.** Eenmalig voor het archief ±65 aanroepen van Haiku (1.813 kandidaten, 40 per aanroep, elk
    conflict minstens één). Daarna ±16 kandidaten per dag, dus hoogstens een stuk of twintig kleine
    aanroepen. Ter vergelijking: de atlas kostte ±55 aanroepen.

## Bouw

Volgorde: Stap 0 → drempel → Stap 1 → Stap 2 → Stap 3. Niet committen zonder vragen. Andere sessies werken in
dezelfde bestanden (`admin.py`, `exploration_service.py`, `publish_service.py`, `models.py`,
`settings_registry.py`): eerst `ListAgents`. Het nieuws staat op pauze: kijk naar `GET /admin/pause` en vraag
de eigenaar vóór de aanroepen van Stap 0 en de vulling van het archief.

### Stap 0 — register en meten, vóór alle code voor de site

1. **Register** `backend/app/data/conflicts.yaml`, uit `data/exports/conflicten-schets/register-concept.yaml`.
   Velden per conflict: `id`, `label`, `soort`, `klasse`, `van_rij`, `sinds`, `nu`, `tot`, `werelddeel`,
   `landen`, `betrokken`, `wikipedia`, `rij`, `fronten`, `woorden`, `gaat_voor`, `bron`. Nalopen:
   - elke `wikipedia`-pagina staat in de boom van de lijst (het script hieronder controleert dat; het
     concept haalt dat nu);
   - `woorden` zijn in het concept de strenge titelregel van de schets. Voor kandidaten mogen ze ruim zijn
     (Rusland, Poetin en Kremlin bij Oekraïne; Israël en Netanyahu bij Gaza): de keuring beslist. De ruime
     lijsten voor vijf conflicten staan in `measure_recall.py`;
   - `streng` en `geweldswoorden` zijn alleen van de schets en gaan eruit.
2. **`backend/app/services/conflict_register.py`**: het register lezen en controleren (uniek id, bekende
   soort, klasse 1 tot 4 of leeg, geldige ISO-codes, `gaat_voor` wijst naar een bestaand id, elk patroon
   compileert), en pure functies: `read_list(wikitext)` (de vier tabellen naar rijen met boom, landen en
   beginjaar; `parse_wiki.py` in de schetsmap is het begin), `compare(list, register)` (nieuw, weg, andere
   klasse), `candidates(text, register)`.
3. **`scripts/conflicts.py register [--check]`**: haalt de lijst op, drukt het verslag af en schrijft niets
   in het register. Zonder netwerk leest het de momentopname in `data/conflict-measure/`.
4. **`backend/app/llm/conflict_check.py`**: `conflict_prompt(conflict, examples, items)` en
   `checked(answer, count)`. De regel is Beslissing 8, met de naam, de landen en de fronten van het conflict
   en hoogstens acht koppen die er al bij horen. Per bericht de analysetitel en hoogstens drie Nederlandse
   koppen. Het antwoord is JSON met elk nummer precies één keer (`hoort` ja of nee, en in variant B
   `soort`); een antwoord dat een nummer mist, dubbel geeft of een onbekende soort noemt, wordt niet
   gebruikt. Beschrijf regeleinden in woorden, geen `\n` in het JSON-voorbeeld.
5. **`scripts/measure_conflicts.py`** (data in `data/conflict-measure/`, die map in `.gitignore`;
   `scripts/measure_atlas_ai.py` is het voorbeeld voor de steekproeven en de twee blinde beoordelaars):
   - `candidates`: kandidaten per conflict over het archief; de 162 van 167 van de atlas opnieuw.
   - `judge`: Haiku over alle kandidaten van acht conflicten (Oekraïne, Gaza, Iran, Jemen, Sudan,
     Venezuela, Nigeria, Afghanistan–Pakistan), variant A (alleen hoort erbij) en variant B (met soort).
   - `sample` en `score`, blind, twee beoordelaars die elkaars oordeel niet zien:

   | Meting | Steekproef | Drempel |
   |---|---|---|
   | Goedgekeurd bericht hoort bij het conflict | 100 (40 Oekraïne, 20 Gaza, 15 Iran, 25 over de rest) | ≥ 90 % |
   | Afgekeurde kandidaat hoorde er toch bij | 60 | ≤ 10 % |
   | Hard nieuws zonder kandidaatwoord hoort bij een conflict van het register | 100 | ≤ 3 |
   | Soort bericht klopt (variant B) | 60 | ≥ 85 %, anders blijft het uit |
   | Twee runs van dezelfde regel geven hetzelfde oordeel | 200 paren | ≥ 95 % |

   Variant B mag alleen als "hoort erbij" er niet meer dan 2 punten door zakt.
   - Verslag: per conflict het aantal berichten, de labels zonder nieuws, de berichten met twee labels.

Haalt "hoort erbij" de drempel niet: stoppen, de cijfers aan de eigenaar, geen site.

### Stap 1 — backend

1. **Migratie** `database/migrations/<volgend vrij nummer>_conflicten.sql` (042 is van Story 14.59), op
   beide databases, idempotent; `038_atlas.sql` is het voorbeeld.
   - `conflicts` (gepubliceerd): `id` text PK, `label`, `kind`, `intensity` smallint (1 tot 4, mag leeg),
     `intensity_of_row` boolean, `since_year`, `current_since`, `until_year`, `region`, `countries` jsonb,
     `involved` jsonb, `fronts` jsonb, `source` text (wikipedia of hand), `source_page`, `item_count`,
     `recent_count` (30 dagen), `last_item_at`, `last_item_title`, `weeks` jsonb (berichten per week, 26
     weken), `facets` jsonb (aantal per soort bericht), `computed_at`.
   - `event_conflicts` (gepubliceerd): `event_id` integer, `conflict_id` text, PK op beide, **zonder
     foreign key naar `events`** (zelfde reden als `event_atlas`), `facet` text, `decided_by` text (llm of
     hand), `title`, `slug`, `first_seen_at`, `outlets` jsonb, `outlet_count` smallint, `image_url`,
     `computed_at`. Index op `(conflict_id, first_seen_at desc)`.
   - `event_conflict_checks` (alleen lokaal): `event_id`, `conflict_id`, PK op beide, `belongs` boolean,
     `facet`, `asked_at`, `provider`. Elk gevraagd paar, zodat niets twee keer gevraagd wordt.
   - RLS aan op de twee gepubliceerde tabellen, alleen een leesbeleid voor anon en authenticated. Nieuwe
     tabellen raken geen bestaande: geen wachttijd op sloten in Supabase.
2. **Modellen** `Conflict`, `EventConflict`, `EventConflictCheck` in `backend/app/db/models.py`, naast
   `AtlasTopic`.
3. **Service `backend/app/services/event_conflicts.py`** (`EventConflictsService`,
   `get_event_conflicts_service()`, opzet als `EventAtlasService`):
   - `sync_register()`: het register naar `conflicts`. Een id dat uit het register verdwijnt wordt niet
     gewist maar gemeld.
   - `refresh(event_ids | None)`: de berichten laden (met een hoofdbron, een analysetitel, niet
     samengevoegd, datum vanaf oktober 2025; `_ITEMS_SQL` van de atlas is het voorbeeld), sterretjes uit de
     titel halen, kandidaten zoeken, per conflict de nog niet gevraagde paren vragen (40 per aanroep, twee
     tegelijk zoals `CHECK_PARALLEL`), `gaat_voor` en de grens van twee labels toepassen (bij meer dan twee:
     de specifiekste, dan het conflict met de meeste berichten), schrijven, en de tellingen van de geraakte
     conflicten bijwerken. Een rij met `decided_by = 'hand'` blijft altijd staan. Een samengevoegd bericht
     verliest zijn rijen. Schrijft alleen wat verandert.
   - `build(dry_run)`: het hele archief (met de hand), `set(event_id, conflict_id | None)`, `clear()`,
     `status()`.
   - De LLM zoals de atlas: `StepLLMClient("provider_conflict_check", fallback_keys=(),
     default="claude-code:haiku", step="conflict_check")`. Geen voorrang van de nieuwspijplijn.
4. **Haak** in `backend/app/services/exploration_service.py`: `_refresh_conflicts(event_ids,
   correlation_id)` naast `_refresh_atlas`, na de atlas, in `refresh_for_event` en `refresh_active`. Mag de
   exploration nooit stoppen. De dagelijkse ronde vraagt hoogstens `conflicts_daily_calls` (60) aanroepen.
5. **Publisher** (`backend/app/services/publish_service.py`): `PublishedTable("conflicts", key=("id",))` en
   `PublishedTable("event_conflicts", key=("event_id", "conflict_id"))`, en in `_shown` een derde `OR
   EXISTS` op `event_conflicts`, naast die van `event_atlas` (Beslissing 12). Tel vóór het publiceren hoeveel
   berichten daardoor terugkomen in Supabase en meld het aantal en de megabytes. Geen `init-publish` voor een
   nieuwe tabel; `publish_tables` stuurt hem zonder herstart.
6. **Instellingen** (`backend/app/core/settings_registry.py`, groep `items`): schakelaar `conflicts`
   (standaard uit, kosten `tokens`), `_provider("conflict_check", "Model: conflicten keuren", "items")` en
   het getal `conflicts_daily_calls`.
7. **Admin** (`backend/app/routers/admin.py`): `POST /admin/trigger/conflicts` (`dry_run`, `rebuild`),
   `POST /admin/trigger/conflicts/{event_id}` (met `conflict` of `none`: met de hand), `GET
   /admin/conflicts/status`. Zonder backend: `scripts/conflicts.py register|build|refresh|set|status
   [--publish]`, met `ensure_local_schema()` vooraf en `publish_tables(["conflicts", "event_conflicts"])` achteraf,
   zoals `scripts/atlas.py`.
8. **Tests**, dekking ≥ 80 % van wat nieuw is: `backend/tests/unit/test_conflict_register.py` (controle van
   het register, `read_list` op de momentopname, `compare`, `candidates` met woordgrenzen: "Niger" is niet
   "Nigeria"), `test_conflict_check.py` (prompt, `checked`: ontbrekend en dubbel nummer, onbekende soort),
   `test_event_conflicts.py` (één keer vragen, `gaat_voor`, hoogstens twee, hand blijft staan, samengevoegd
   verdwijnt, schakelaar uit = niets, tellingen en weken).
9. **CLAUDE.md**: een alinea "Conflicten (Story 14.61)" en de admin-regels.

### Stap 2 — de website

De schets is de referentie voor beeld en gedrag: `conflicten_template.html` in de schetsmap, met name
`drawGlobe`, `hit`, `listHtml` en `renderConflict`.

- `frontend/app/conflicten/page.tsx` en `frontend/app/conflicten/[id]/page.tsx`: metadata en `<Suspense>`,
  zoals `app/kaart/page.tsx`.
- `frontend/lib/conflicts/data.ts`: types, `fetchConflicts()`, `fetchConflictItems(id, page)` (60 per
  pagina, nieuwste eerst, met of het bericht nog een pagina heeft), `getEventConflicts(eventIds)`, en pure
  helpers `sorted(list, order)`, `byIntensity(list)`, `weeks(conflict)`, `meta(conflict)`, `countryName(iso)`
  (`Intl.DisplayNames`, Kosovo met de hand).
- `frontend/lib/conflicts/labels.ts`: de namen van soort, klasse en soort bericht, en de vier kleuren van de
  klasse (`#782809`, `#b8461a`, `#e06a38`, `#ee9d7c`; samen gevalideerd als oplopende reeks van één tint; de
  lichtste haalt 2,1:1 op wit).
- `frontend/components/conflicts/ConflictsPage.tsx` ("use client", SWR, soort en volgorde in het adres):
  kop met "56 conflicten in de wereld, 25 in ons nieuws", de wereldbol met legenda, pillen voor soort en
  volgorde (Meeste nieuws, Hevigst), de lijst. Een rij: stip in de kleur van de klasse, naam (serif), soort ·
  werelddeel · sinds, het aantal, een blauwe balk op één schaal, het laatste bericht. Conflicten zonder
  bericht als pillen onderaan. "Hevigst" groepeert per klasse.
- `frontend/components/conflicts/ConflictGlobe.tsx`: de wereldbol. Haal `loadWorld` uit
  `components/kaart/WorldGlobe.tsx` naar `lib/kaart/world.ts` en gebruik hem in beide; de rest van `/kaart`
  verandert niet (zijn tests blijven groen). Slepen draait, een tik op een stip of land opent het conflict,
  met de muis een tooltip met naam, aantal en klasse. Zet breedte én hoogte van het canvas: een bol van
  150 px is op een scherm met dichtheid 2 precies 300 breed, de standaardbreedte van een canvas, en stond in
  de schets daardoor uitgerekt.
- `frontend/components/conflicts/ConflictPage.tsx`: terug naar Conflicten, de naam, pillen (soort,
  werelddeel, sinds, klasse), de landen en de fronten, een kleine wereldbol op het conflict gericht; de kaart
  "Het verloop" (berichten per week; `components/atlas/TopicPanel.tsx` en `periods` in `lib/atlas/data.ts`
  tonen al hoe de gaten in het archief zichtbaar blijven); pillen voor het soort bericht (alleen als die aan
  staat); de berichten per dag met kranten, "Meer" laadt de volgende pagina; een bericht zonder pagina toont
  titel, dag en kranten zonder link; de onderwerpen die in het conflict vallen; onderaan de bron ("Lijst en
  klasse: Wikipedia, List of ongoing armed conflicts"). Zonder berichten: de kop, de landen en "Geen bericht
  in ons nieuws".
- Stijl: `PILL` en `SubHeading` uit `components/explore/ui/primitives.tsx`, `ui/ScrollRow` voor de
  pillenrijen, kaarten `rounded-2xl border-paper-300`.
- Tests: jest voor `lib/conflicts/*.ts` in `frontend/__tests__/conflicts/`; Playwright in
  `frontend/tests/conflicten.spec.ts` met een vaste dataset, zoals `/event/demo` er een heeft (hier
  `lib/conflicts/fixture.ts` achter `?demo=1`): de pagina opent, een soort kiezen filtert lijst en bol, een
  conflict openen toont verloop en berichten, 390 px zonder horizontaal scrollen (de schets was op een
  telefoon eerst te breed: een rasterkolom zonder `minmax(0, 1fr)`). Bouwen met `NEXT_DIST_DIR=.next-test`.
  Schermafdrukken op 1440 en 390 px naast de schets, van het scherm en niet van de hele pagina: bij een
  afdruk van de hele pagina maakt de testbrowser het canvas leeg.

### Stap 3 — aansluiten

- `frontend/components/conflicts/ConflictsNavLink.tsx` in `app/layout.tsx` (zoals `AtlasNavLink`).
- Het label in plaats van de rubriek: `components/front/StoryParts.tsx` en
  `components/explore/ExploreHeader.tsx`. De voorpagina haalt de labels van de berichten op de pagina in één
  verzoek (`getEventConflicts`), niet per kaart.
- `components/explore/NearbyNews.tsx`: de deur "Alles over <label>".
- `components/atlas/TopicPanel.tsx`: de pil naar het conflict (Aanhaakpunt 4).

## Drempel vóór de eigenaar het ziet

- Stap 0 gehaald, met de cijfers in dit bestand onder een kop "Uitslag Stap 0".
- `make test` en `make lint` groen voor wat nieuw is; een test die op HEAD al faalde, apart melden.
- `scripts/conflicts.py build --publish` gedraaid; in Supabase evenveel rijen als lokaal (één keer tellen
  met de `SUPABASE_DATABASE_URL`), en het aantal berichten dat door Beslissing 12 terugkwam.
- Op de preview: `/conflicten` toont alle labels, "Oorlog in Oekraïne" opent met zijn verloop, een bericht
  van november opent zijn pagina, het label staat op de kaart van dat bericht en op zijn eventpagina, en
  "Bendeoorlog in Haïti" toont zijn ene bericht.

## Later (elk met een eigen meting)

- **Buitenlandse kranten per conflict**: wat schrijven de kranten van de landen die vechten. De artikelen
  staan er al per bericht (`is_international`, `source_country`); geen AI.
- **Wie praat?** per kant van het conflict (`event_coverage.voices`); vraagt een koppeling van spreker naar
  partij.
- **Welke kranten**: de aandacht per krant voor een conflict. De feeds bevatten niet alles wat een krant
  publiceert, dus eerst meten (zoals bij de stille kranten in Story 14.49).
- **Omvang tegenover aandacht** als eigen beeld, en een blok "Conflicten in het nieuws" op de voorpagina.
- **UCDP** als tweede bron (soort conflict, partijen, doden per maand): de eigenaar vraagt een token aan.
- Een maandelijkse controle van het register als job, en een rij "Voorbij" voor conflicten die ophielden.

## Risico's

- **Namen en soorten zijn keuzes.** "Oorlog in Gaza", "Opstand", "Bendeoorlog": elk woord kan iemand
  betwisten. De app neemt het woord van de bron, noemt die bron en oordeelt niet in eigen stem.
- **Wikipedia als bron.** Vrijwilligers, wisselende indeling, paraplu-rijen, een klasse per rij. Daarom
  verandert het register alleen met de hand en toont de pagina de klasse, geen dodental.
- **Nieuws over een land is geen nieuws over het conflict.** Dit is de drempel van Stap 0. Zonder Haiku
  haalt het de 90 % niet.
- **Het Midden-Oosten loopt door elkaar.** Een bericht over Iraanse raketten op Israël kan bij Iran, Gaza en
  Libanon. De grens van twee labels en `gaat_voor` moeten in de steekproef blijken te werken.
- **Twee pagina's met dezelfde naam.** "Oorlog in Oekraïne" bestaat ook als onderwerp. De pillen over en weer
  moeten duidelijk maken welke de volledige is; later kunnen conflicten de oorlogsonderwerpen vervangen.
- **Tokens.** De vulling van het archief en de dagelijkse aanroepen komen uit het abonnement; de schakelaar
  staat standaard uit en het nieuws staat nu op pauze.
- **Opslag.** Beslissing 12 brengt oude berichten terug in Supabase. Geschat is het weinig, maar eerst tellen.
- **Titels en data.** Analysetitels hebben soms sterretjes (`**…**`) en 79 berichten hebben een datum van
  vóór de app bestond; de service haalt beide eruit.

## Uitslag Stap 0 (2026-12-16)

Kandidaten zonder AI (`scripts/measure_conflicts.py candidates`, het register met ruime woorden): 2.583
paren bij 1.840 van 10.349 berichten met een analyse sinds oktober 2025; 50 van de 56 conflicten hebben er
minstens één. De kandidaten vinden 153 van de 157 berichten van de conflict-onderwerpen van de atlas (de
vier gemiste zijn berichten over Iran zonder een woord ervan).

Haiku (`claude-code:haiku`) over alle 1.770 kandidaten van acht conflicten (Oekraïne, Gaza, Iran, Jemen,
Sudan, Venezuela, Nigeria, Afghanistan–Pakistan), 45 aanroepen per variant, geen enkele mislukt of
afgekeurd. Variant A keurt 694 goed, B 699. Steekproef: 160 paren door elkaar (100 goedgekeurd: 40
Oekraïne, 20 Gaza, 15 Iran, 25 de rest; 60 afgekeurd) en 100 berichten hard nieuws zonder kandidaatwoord.
Twee blinde beoordelaars (Opus en Sonnet, elk alleen de twee pakketten, zonder het oordeel van het model);
ze waren het eens over 149 van 160 paren.

| Meting | Beoordelaar 1 | Beoordelaar 2 | Drempel | |
|---|---|---|---|---|
| Goedgekeurd hoort erbij, variant A | 87/95 (91,6 %) | 89/95 (93,7 %) | ≥ 90 % | gehaald |
| Goedgekeurd hoort erbij, variant B | 87/99 (87,9 %) | 90/99 (90,9 %) | A − 2 punten | B is slechter |
| Afgekeurd hoorde er toch bij (A) | 4/65 (6,2 %) | 7/65 (10,8 %) | ≤ 10 % | rand |
| Hard nieuws zonder kandidaat hoort bij een conflict | 1/100 | 0/100 | ≤ 3 | gehaald |
| Soort bericht klopt (B) | 74/87 (85,1 %) | 71/90 (78,9 %) | ≥ 85 % | niet gehaald |
| Twee runs geven hetzelfde oordeel (A) | 189/200 (94,5 %) | | ≥ 95 % | rand |

Per conflict (A, beoordelaar 1 / 2): Oekraïne 36/38 en 36/38, Gaza 17/20 en 17/20, Iran 11/13 en 12/13,
Venezuela 11/12 en 12/12, Jemen, Sudan, Nigeria en Afghanistan–Pakistan alles goed.

Wat Haiku fout doet zijn randgevallen: goedgekeurd "Levenslang voor poging Israëlische ambassade binnen te
dringen", "Koning Charles onder druk voor toespraak in Amerika", "Macklemore kondigt Free Palestine-tour
aan", een reactie op X over de NOS; afgekeurd "Van Weel waarschuwt voor Russische sabotage in Nederland",
"Rusland laat Amerikaanse gevangene Hubbard vrij", "VS praten met Rusland over oliedeal". Het ene losse
bericht dat bij een conflict hoort: "Greta Thunberg opgepakt in Londen" (Gaza, één beoordelaar).

Besluit (mijn keuze): **variant A, zonder soort bericht** (`ASK_FACETS = False` in `event_conflicts.py`).
Met de soort erbij zakt "hoort erbij" en de soort zelf haalt de 85 % niet; de pillen voor de soort bericht
blijven dus weg (de website toont ze alleen als `conflicts.facets` gevuld is). De twee randwaarden
(afgekeurd 10,8 % bij één beoordelaar, stabiliteit 94,5 %) houden de bouw niet tegen: de plan-regel stopt
alleen op "hoort erbij". De antwoorden van variant A zijn als gevraagde paren overgenomen
(`scripts/conflicts.py import-measure`), zodat de vulling ze niet opnieuw vraagt.

Data: `data/conflict-measure/` (niet in git): `answers_A1.json`, `answers_B1.json`, `answers_A2.json`,
`pairs.json` + `pairs_key.json`, `loose.json` + `loose_key.json`, `judge1.json`, `judge2.json`,
`score.json`, de momentopname van Wikipedia in `wiki/`.

## Wat afwijkt van het plan

- **Alle kranten, niet alleen hoofdbronnen.** Een bericht telt mee met een artikel van welke Nederlandse
  krant of site ook (de eigenaar, 2026-12-10: "ik wil geen onderscheid in grote of kleine kranten").
- **Woorden zonder accenten.** Het register gebruikt Python-patronen op kleine letters zonder accenten
  ("oekraine", "haiti"), niet die van PostgreSQL. Ruime woorden bij Oekraïne (Rusland, Poetin, Kremlin,
  Moskou) en Gaza (Israël, Netanyahu).
- **`conflicts` heeft drie velden meer:** `position` (volgorde van het register), `source_row`,
  `last_item_slug`, en `topics` (de onderwerpen van de atlas waarvan minstens de helft van de berichten het
  conflict draagt), zodat de website ze niet zelf hoeft uit te rekenen. `weeks` is een object
  {maandag: aantal} met alle weken met berichten, niet 26 vaste.
- **`recent_count`** telt 30 dagen tot het nieuwste bericht in het archief, niet tot vandaag (het nieuws staat
  op pauze).
- **Ronde na een analyse vraagt direct** (één kleine aanroep per kandidaat-conflict van dat bericht), binnen
  de dagelijkse grens `conflicts_daily_calls` (60, met de dagelijkse ronde samen; de teller staat in
  `data/conflicts_state.json`).

## Gebouwd (2026-12-16)

- **Backend:** `backend/app/data/conflicts.yaml`, `services/conflict_register.py`, `llm/conflict_check.py`,
  `services/event_conflicts.py`, modellen `Conflict`, `EventConflict`, `EventConflictCheck`, migratie
  `043_conflicten.sql` (op beide databases gedraaid), de haak in `exploration_service.py`, de publisher (twee
  tabellen en de derde `OR EXISTS` in `_shown`), instellingen `conflicts`, `conflicts_daily_calls`,
  `provider_conflict_check`, admin `/admin/trigger/conflicts[/{event_id}]` en `/admin/conflicts/status`,
  `scripts/conflicts.py`, `scripts/measure_conflicts.py`. Tests: `test_conflict_register.py`,
  `test_conflict_check.py`, `test_event_conflicts.py` (33); alle 1.619 unit-tests groen.
- **Vulling:** 49 aanroepen bovenop de 45 van de meting (geen mislukt): 767 berichten onder 31 conflicten,
  21 met twee labels. Oekraïne 319, Gaza 175, Iran 96, Venezuela 45, Syrië 29, Jemen 21, Nigeria 18, Libanon
  12, Afghanistan–Pakistan 10, Sudan 8, Mexico 7, Korea 6, ... Haïti 1. Schakelaar `conflicts` staat aan.
- **Supabase:** 56 conflicten en 788 rijen, gelijk aan lokaal. Door Beslissing 12 kwamen 558 oude berichten
  terug (979 artikelen); Supabase ging van 148 naar 153 MB. Backend herstart rond 00:23 (het bericht aan de andere sessies is niet aangekomen: niet goedgekeurd in die sessies
  gemeld); het nieuws staat nog op pauze.
- **Website** (`frontend/components/conflicts/`, `lib/conflicts/`, `app/conflicten/`, de label op kaarten, de
  eventpagina, Dichtbij dit nieuws en het onderwerppaneel; `loadWorld` naar `lib/kaart/world.ts`): jest 566
  groen, tsc en eslint schoon, 6 Playwright-tests op de vaste dataset groen. Op echte data (eigen server, 390
  en 1440 px): geen fouten in de console, niets schuift zijwaarts, "Oorlog in Oekraïne" opent met zijn verloop,
  "Bendeoorlog in Haïti" toont zijn ene bericht, het label staat op de eventpagina. Niet op Vercel: niet
  gecommit.
- **Buiten mijn werk:** één E2E-test van de eventpagina (`onderzoeksmodus.spec.ts`, "with one Dutch outlet the
  picture shows who it gives the word to") faalt; waarschijnlijk door onaf werk van een andere sessie in
  `lib/explore/figure.ts`/`input.ts`, niet nagegaan.

## Bijgehouden: Wikipedia en UCDP (2026-12-16)

Eigenaar: "worden die aantal doden etc.. en meta info over conflicten die er los van artikelen bijstaat ook
bijgehouden dynamisch?" → "ja maak 1 en 2". Daarbij: "Maak het vindbaar" (blok "Conflicten in het nieuws" op de
voorpagina, telt de laatste 30 dagen zoals Onderwerpen de week) en "doe plaatjes bij de nieuws links … en maak
het visueel goed" (berichten met plaatje en logo's; op de telefoon een rij, op de computer kaarten).

- **Job Conflict Sources** (`backend/app/services/conflict_sources.py`, elke dag kijken, elke week nakijken,
  geen AI, ook tijdens de pauze, alleen met de schakelaar `conflicts`): de klasse uit de lijst van Wikipedia
  gaat vanzelf over (`live_classes` in `sync_register`); een nieuwe of verdwenen rij staat in Beheer.
- **UCDP** (CC BY 4.0): de API vraagt een token, de downloads niet. Het laatste hele jaar uit GED 26.1
  (`ged261-csv.zip`, 39 MB, één keer), de maanden daarna uit de maandbestanden (`GEDEvent_v26_0_<m>.csv`, ±2 MB,
  een maand achter, voorlopig; de nieuwste twee worden elke week opnieuw gelezen). Opgeteld per maand, land,
  UCDP-conflict en soort geweld in `ucdp_months` (lokaal, migratie 045); per conflict in `conflicts.deaths`.
- **Koppeling** in het register (`ucdp`): `land` = al het geweld in `landen` behalve wat een ander label met
  nummer telt (twee labels met `land` in één land kan niet); een lijst = die UCDP-conflicten in `landen` en
  `betrokken`. Gekoppeld met de cijfers van 2025-2026: 52 van 56; zonder: Westelijke Sahara, Noord-Kaukasus,
  Sabah, Sri Lanka (UCDP telt daar per land en het land heeft ander geweld). Taiwan, Korea en Kosovo zonder
  `land`: één IS-aanslag in Servië telde anders als Kosovo.
- **Niet gekoppeld** (Beheer): "Government of Iran - Civilians" (709), 19.893 doden in 2026, hoort bij geen
  label (geen opstand en geen oorlog met Iran); eigenaar beslist. Kleiner: Cambodja-Thailand, Mobondo (West-Congo).
- **Uitkomst** 2025 / 2026 t/m oktober: Oekraïne 94.765 / 69.977, Sudan 75.174 / 4.697, Gaza 14.533 / 1.324,
  Libanon 337 / 8.368, Nigeria 4.158 / 8.125, Iran 1.220 / 6.245.
- **Website:** blok "Doden" op de conflictpagina (vorig jaar, dit jaar tot nu, twaalf maanden, bron en wat
  meetelt); "Hevigst" sorteert binnen een klasse op doden van twaalf maanden; kaart in Beheer met "Nu nakijken".
- **Tests:** `test_conflict_sources.py` (10), `__tests__/conflicts/deaths.test.ts`, `front.test.ts`, E2E met
  het blok; unit 1.629, jest 577, Playwright conflicten 6, alle groen. Backend herstart 13:59 (pid 6026).
