# Story 14.44: Journalistieke maatstaven (gebouwd, staat uit: de meting haalde de drempel niet)

Plan van 2026-11-24, gebouwd dezelfde dag. Staat uit (`STANDARDS_ENABLED=false`): zie "Meting en stand" onderaan.
De eigenaar beslist hoe verder (beslissing 9). Pas als het live gaat, hoort deze story in `epic-14-een-beeld.md`.

## Doel

Per artikel tonen aan welke regels van de **Leidraad van de Raad voor de Journalistiek** (versie 1 september 2026,
https://rvdj.nl/leidraad/sept-2026/) de tekst voldoet en waar niet. Bij elke bevinding staat de zin waarop die
rust en de regel zelf. Dit is de maatstaf van het vak zelf; de kritische analyse kijkt nu als sceptische analist
(cui bono, drogredenen).

**Grens:** de AI ziet de tekst, niet het werkproces. Hij ziet dat er geen reactie van de beschuldigde in staat,
niet of die gevraagd is en hoeveel tijd hij kreeg (dat beoordeelt de Raad). Daarom altijd "wat de tekst laat
zien", nooit "schendt", "onzorgvuldig" of "gegrond".

## Gemeten (2026-11-24, lokale database, laatste 14 dagen)

2.532 Nederlandse artikelen met tekst (> 500 tekens).

| Wat | Uitkomst | Betekenis voor de bouw |
|---|---|---|
| Kritische analyse (7 dagen) | 539 aanroepen, Haiku, gemiddeld 22.475 output-tokens en 95 s per aanroep | Er komt bij 16 artikelen × ~200 tokens ≈ 3.000 tokens (+15 %) bij. Meten of de rest van de analyse daar niet slechter van wordt |
| Wederhoorzinnen (regex: "niet bereikbaar voor commentaar", "laat in een reactie weten", "wilde niet reageren" …) | 24 artikelen (1 %) | Een regex ziet niet of er een beschuldiging is; dat moet de LLM doen |
| Anonieme bronnen (regex) | 44 artikelen; met reden ("naam bekend bij de redactie", "wil anoniem blijven") 6 | Leidraad B.2 vraagt geen reden, alleen "in beginsel de bronnen vermeld" → geen ✗ voor een anonieme bron zonder reden |
| URL in rubriek opinie/column/commentaar | 31 artikelen | Nodig voor de uitzondering: wederhoor geldt niet voor opinie (B.3) |
| Kop gewijzigd (`source_metadata.title_history`) | 176 artikelen | Rectificatie en kopwijziging zijn al bekend |
| Zelfmoord/zelfdoding/suïcide in de tekst | 17 artikelen, ~11 echt over een zelfdoding of suïcidale gedachten; 113 in 4 (Rooney: AD, Telegraaf, NU.nl alle drie met 113; Epstein bij NOS, NU.nl en Trouw zonder) | De rest is beeldspraak ("politieke zelfmoord"). Het onderwerp moet de LLM bepalen, 113 kan een regex vinden. Klein aantal |
| ANP-kopie (Zelfde tekst, `persbureau`, aandeel ≥ 30 %) die ANP noemt in de opgeslagen tekst of het auteursveld | De Telegraaf 2 van 44, RTL Nieuws 9/43, AD 1/29, Trouw 0/7, De Dagelijkse Standaard 53/53 | **Niet te gebruiken zonder controle:** de naamregel slaan we niet op (auteur = "Binnenlandredactie" of leeg) en curl krijgt bij deze sites alleen een cookiemuur (5–8 kB). Eerst 30 pagina's met de eigen fetcher bekijken |
| Persberichten | 84 aan nieuws gekoppeld, 15 woordelijk overgenomen (40 artikelen). Van de 14 artikelen met ≥ 8 % persberichttekst noemen er 13 de afzender | "Bron niet vermeld" bij persberichten is zeldzaam. Het aandeel zelf (Telegraaf: 47 % en 45 % uit een persbericht van BuZa) is een feit om te tonen, geen overtreding |

## Wat de Leidraad zegt en wat in de tekst te zien is

Letterlijk uit de Leidraad (sept 2026). Alleen regels die uit de tekst te beoordelen zijn:

| Regel | Tekst Leidraad | Check | Fase |
|---|---|---|---|
| B.3 Wederhoor | "Wie beschuldigd wordt, krijgt voldoende gelegenheid om, bij voorkeur in dezelfde publicatie, te reageren op de aantijgingen." Geldt niet voor opinie en "berichtgeving van feitelijke aard, zoals verslagen van openbare bijeenkomsten" | LLM: per beschuldiging van een genoemde persoon/organisatie: reageert die (citaat of parafrase), weigert of is niet bereikbaar (= gevraagd), of niets | 1 |
| C Feit/mening | "In hun publicaties maken journalisten een duidelijk onderscheid tussen feiten, beweringen en meningen." Columnisten en recensenten zijn vrij | LLM: in een nieuwsstuk een oordeel in de eigen stem van de journalist, niet toegeschreven | 1 |
| D Rectificatie | "Wanneer blijkt, dat een publicatie onjuistheden bevat (…) moeten journalisten op passende wijze en zo snel mogelijk rectificeren." | Zonder AI: correctiezin in de tekst ("In een eerdere versie …", "Correctie:", "Rectificatie") en kopwijziging. Alleen als ✓ te tonen; een stille wijziging zien we pas in fase 3 | 1 |
| B.2 Bronnen | "In publicaties worden in beginsel de bronnen vermeld." | Bestaat al: beweringen zonder bron ("Klopt het?"), `anonymous_source_count`. Alleen in de rij per artikel laten terugkomen | 1 |
| C.1 Verdachten | Voorkomen dat "verdachten en veroordeelden door het grote publiek eenvoudig kunnen worden geïdentificeerd", met uitzonderingen (naam essentieel, algemene bekendheid, verwarring, opsporing, zoekt zelf de openbaarheid) | LLM: verdachte/veroordeelde met volledige achternaam + welke uitzondering geldt | 2 |
| A Waarheidsgetrouw | "Ze vermijden eenzijdige en tendentieuze berichtgeving." | Kop beweert meer dan de tekst ("is" tegenover "zou") | 2 |
| C Afkomst | Afkomst, nationaliteit, ras, religie, geaardheid "alleen dan vermeld wanneer dit nodig wordt geacht voor een goed begrip" | LLM: vermeld + nodig? Subjectief (een signalement bij een opsporingsbericht is nodig). Alleen bij een gehaalde meting | 2 |
| A Transparantie (nieuw sept 2026) | "Journalisten zijn transparant over hun opdracht, aanpak en manier van werken" | Feiten die er al zijn: ANP-tekst, persberichtaandeel, `source_metadata.sponsored` (8 artikelen). Tonen als feit, geen ✓/✗ | 1 (feiten) |

**Niet uit de tekst te beoordelen:** B.1 (werkwijze, verborgen camera), B.4 (embargo, inzage), citaten in een andere
context dan de geïnterviewde mocht verwachten, beeld, en de afweging van privacy tegen het maatschappelijk belang.

**Andere richtlijn (niet de Leidraad, apart labelen):** de mediarichtlijn van 113 bij zelfdoding (hulplijn
vermelden, geen methode). Fase 2.

## Beslissingen (aanbevelingen; de eigenaar kan ze terugdraaien)

1. **Maatstaf = Leidraad RvdJ sept 2026**, de regel letterlijk in de app bij het aantikken. De eigen code van elk
   medium komt later (fase 3).
2. **Formulering:** wat de tekst laat zien. "In de tekst reageert X niet op het verwijt van Y." Nooit
   "onzorgvuldig", "schendt" of "gegrond". Bij een niet-bereikbare beschuldigde: ✓ ("X was niet bereikbaar").
3. **Geen cijfer of score** per medium of artikel (een oordeel, game-achtig, juridisch risico). Per artikel een
   rij: wat voldoet én wat niet; wat niet van toepassing is, staat er niet.
4. **Niets op de voorpagina** (die toont wat er is, niet wat ontbreekt).
5. **Wederhoor over media heen:** reageert X bij een ander medium wel, dan staat dat erbij ("Bij NOS reageert X
   wel: '…'"). Dat kan alleen deze app.
6. **Een "nee" alleen bij een volledige tekst.** Is de tekst ingekort (`Tekst (ingekort)`, `capsule.clipped` in
   `prompt_builder.py`) of een betaalmuurintro, dan kan de reactie in het weggelaten deel staan: dan geen ✗.
7. **Elke bevinding citeert een zin die letterlijk in het artikel staat**; staat de zin er (na normalisatie) niet
   in, dan valt de bevinding weg. Dat is de belangrijkste rem op verzonnen bevindingen.
8. **ANP en persberichten: feit, geen ✗.** De Leidraad eist niet met zoveel woorden "noem ANP". Pas na de
   paginacontrole (zie meting) beslist de eigenaar of "noemt ANP niet" een ✗ onder A wordt.
9. **Waar de AI-check draait: in de kritische analyse** (eigenaar 2026-11-24: "als het niet teveel extra LLM
   kracht kost"). Geen extra aanroep: een eigen lijst `maatstaven` per artikel in het antwoord (zie Datamodel).
   - **Budget:** hoogstens +15 % output-tokens van de stap `critical` (nu gemiddeld 22.475). Zuinig vragen: alleen
     bevindingen, geen lege velden, de zin hoogstens 25 woorden, `waarom` hoogstens 12. Meten met `llm_usage`
     (stap `critical`, output_tokens vóór en na).
   - Gaat alleen door als de andere velden niet slechter worden (zelfde items oud tegen nieuw: aantal beweringen,
     drogredenen, autoriteiten, en een blinde voorkeur).
   - Haalt het het budget of de vergelijking niet: **niet** zelf overstappen op een eigen stap (`standards`, ~540
     extra Haiku-aanroepen per week). Eerst terug naar de eigenaar met de cijfers.
10. **Geen backfill**: alleen nieuwe analyses krijgen het (de Insight Backfill doet analyses opnieuw zodra een
    medium later aansluit).

## Datamodel

**Gewijzigd bij het bouwen (2026-11-24):** `media_analysis` heeft één blok per **medium**, niet per artikel
(gemiddeld 1,9 blokken per analyse tegen 2,36 gelezen artikelen; bij groot nieuws 5 blokken voor 16 artikelen). De
maatstaven staan daarom in een eigen lijst per artikel: veld `maatstaven` van `CriticalPayload`, opgeslagen in
de nieuwe kolom **`llm_insights.maatstaven`** (jsonb, migratie 028, op beide databases gedraaid; gepubliceerd
zodra beide databases de kolom hebben). Fase 1 vraagt alleen wederhoor en mening in eigen stem (geen
`verdachte_herkenbaar`, geen `zelfdoding`: fase 2), en geen `waarom`, maar `oordeel` (het oordelende woord),
om tokens te sparen.

Het model geeft (velden in deze volgorde: zinnen vóór oordeel):

```json
"maatstaven": [{"article_url": "…", "soort": "nieuws|opinie|verslag",
  "wederhoor": [{"zin": "letterlijk", "wie": "…", "door": "…", "reactie_zin": "letterlijk of leeg", "reactie": "ja|weigert|niet_bereikbaar|nee"}],
  "mening_eigen_stem": [{"zin": "letterlijk", "oordeel": "…"}]}]
```

`backend/app/services/standards.py` (`check_standards`, pure functies, `backend/tests/unit/test_standards.py`)
houdt alleen wat de tekst draagt en schrijft per artikel met iets te melden
`{article_id, article_url, source, soort, wederhoor[], mening_eigen_stem[], rectificatie?}`:

- elke zin moet in het artikel staan (aanhalingstekens, streepjes, spaties en hoofdletters genormaliseerd; een
  ingekort citaat met … telt als elk deel van 4+ woorden er in volgorde staat);
- een reactie ("ja", "weigert", "niet_bereikbaar") heeft haar zin nodig;
- "nee" alleen bij een volledig gelezen tekst (niet ingekort, geen kopie waarvan alleen de eigen zinnen gelezen
  zijn, minstens 600 tekens) en niet als dezelfde partij elders in het artikel wél reageert;
- opinie (rubriek in de URL wint: /opinie/, /commentaar/, /column/, /blog/, /lezersbrieven/ …) krijgt geen
  wederhoor en geen mening; een verslag geen wederhoor; een buitenlands artikel niets; hoogstens 3 per soort;
- zonder AI: een correctiezin in de tekst ("In een eerdere versie van dit artikel …", "Correctie:", "dit artikel
  is aangepast") als `rectificatie`. Kopwijzigingen staan al bij het artikel (Story 14.32).

`InsightService.standards_for` doet dit na de kritische analyse en zet de tellingen (gegeven/gehouden) in
`prompt_metadata.maatstaven`; een fout laat de analyse doorgaan zonder maatstaven.

## Prompt

- Het blok staat in `backend/app/llm/templates/standards_block.txt` (schemaregel + instructie 10), **niet** in
  `critical_prompt.txt` of `llm_config.prompt_critical`: die twee blijven gelijk en zonder blok zolang het uit staat.
  Aanzetten = beide delen in template en `llm_config` (PATCH via de backend, zie CLAUDE.md "LLM Prompts Updaten")
  plus `STANDARDS_ENABLED=true`. Uit = het model ziet het veld `maatstaven` niet (`CriticalPayloadNoStandards`) en
  de controle draait niet. `scripts/measure_standards.py run` zet het blok zelf in de prompt.
- De regels van de Leidraad letterlijk in de prompt, met de uitzonderingen (opinie, verslag van een openbare
  bijeenkomst; columnisten vrij).
- Per beschuldiging eerst de zin, dan pas het oordeel. Bij de clustering voegde Haiku met alleen het oordeel 24 van
  50 paren met hetzelfde nieuws samen, met de reden eerst 49.
- Geen `\n` in het JSON-schema van de prompt (Haiku schrijft dan letterlijk backslash-n; zie de prompt-escapes-regel).
- Een gekopieerde tekst (Zelfde tekst) wordt één keer gelezen. Bij een artikel met "Zelfde tekst als …" of
  "Tekst (ingekort)" geeft het model nooit "nee" (de reactie kan in het niet gelezen deel staan); de backend
  houdt dat ook tegen. Gebouwd: de bevinding van de groep wordt niet naar de kopieën doorgezet.

## Meetdrempel (vóór de UI)

1. **Script** `scripts/measure_standards.py` (leest alleen; zelfde opzet als `scripts/measure_event_places.py`):
   draait het nieuwe promptdeel op een steekproef zonder iets te schrijven en maakt een blinde set. Per artikel
   alleen de tekst en de voorgestelde bevinding met zin, nooit waarom.
2. **Steekproef, zuinig:** 12 nieuwsitems uit 14 dagen met een recente analyse, gekozen op veel beschuldigingen
   (misdaad, politiek, rechtszaken) plus een paar met opinie. De nieuwe kritische analyse van die 12 levert ~100
   artikelen met maatstaven op: dat is de blinde set én de vergelijking met de bestaande analyse (stap 5) in één
   keer. Kosten ongeveer 12 analyses (~2 % van een week). Te weinig beschuldigingen in de set: 6 items bijnemen,
   niet meer.
3. **Twee blinde beoordelaars** per artikel: is er een beschuldiging aan een genoemde partij, en reageert die
   (ja / weigert / niet bereikbaar / nee)? Is er een oordeel in de eigen stem?
4. **Drempel:** precisie ≥ 90 % voor elke getoonde ✗ en ≥ 90 % voor elke ✓, per maatstaf. Een maatstaf onder de
   drempel komt niet in de app. Recall rapporteren, niet als drempel.
5. **Vergelijking en budget** uit beslissing 9, op dezelfde 12 items.
6. **Tweede meting, geen drempel:** uitspraken van de Raad met trefwoord "hoor en wederhoor" (`https://rvdj.nl/<jaar>/<nummer>/`,
   2015–2026, met uitkomst gegrond/ongegrond en de titel van het artikel). Alleen artikelen die nog online staan
   (lezen met de eigen fetcher of het webarchief). Volledige overeenstemming is niet te verwachten: de Raad
   beoordeelt het werkproces (bijvoorbeeld te weinig tijd voor een reactie). Rapporteer de overeenstemming.
7. **ANP-paginacontrole** (voor beslissing 8): 30 ANP-kopieën van de Telegraaf, RTL Nieuws en AD ophalen met
   `backend/app/ingestion/playwright_fetch.py` (`fetch_with_playwright`, met de opgeslagen cookies) en zoeken naar
   "ANP" in de naamregel en de JSON-LD `author`.

## Weergave (gebouwd; live pas na de drempel)

- **Per artikel** onder "Alle bronnen en artikelen" (`SourcesRow.tsx` → `ArticleStandardsMarks` in
  `frontend/components/explore/sources/Standards.tsx`): pills, groen ✓ wanneer de tekst aan de regel voldoet ("X
  reageert", "X wil niet reageren", "X niet bereikbaar", "Rectificeert"), oranje – wanneer niet ("Geen reactie van X",
  "Mening in eigen stem"). Aantikken klapt in de pagina open: de zinnen uit het artikel (als citaat met een lijn
  ervoor, omdat de zin zelf aanhalingstekens kan hebben), bij "Geen reactie" het verwijt en de reactie bij een ander
  medium ("Bij De Telegraaf reageert Verbeek wel, op: …"), dan de regel letterlijk ("Leidraad B.3 ↗: …") en "Door AI
  gevonden." (AI Act 50(4), zie `ai-disclosure-required`).
- **Wie praat?** (`StemmenTab.tsx`): een kaart "Wederhoor" per beschuldigde partij, met per medium of die partij er
  reageert, wie het verwijt maakt, het verwijt en de reactie. Partijen zonder reactie eerst. Afwijking van het plan:
  geen genummerde bevinding in de figuur, maar een kaart naast de andere kaarten van "Wie praat?"; zo zie je de
  media naast elkaar (de één geeft de reactie, de ander niet), en de figuur blijft rustig.
- **Hoe gebracht?** (`FindingsTabs.tsx`): een kaart "Mening in eigen stem" (medium, het oordeelwoord, de zin).
- De tellers van de twee tabs tellen de partijen en de oordelen mee.
- Logica in `frontend/lib/explore/standards.ts` (puur; tests `frontend/__tests__/explore/standards.test.ts`), types
  in `frontend/lib/types.ts`, kolom `maatstaven` in `INSIGHT_COLUMNS` (`frontend/lib/api.ts`). Het demonieuws
  (`/event/demo`) heeft verzonnen voorbeelden.
- Niets op de voorpagina (die toont wat er is, nooit wat er ontbreekt).

## Bouwvolgorde

1. `scripts/measure_standards.py` + promptdeel (nog niet in `llm_config`) → meting stap 1–5 en de ANP-controle.
2. Binnen budget en drempel: door. Anders terug naar de eigenaar. Beslissing 8 (ANP) op basis van de paginacontrole.
3. Schema (`backend/app/llm/schemas.py`: model `Maatstaven` in `MediaAnalysis`, nulls naar leeg zoals de andere
   velden), check op letterlijke zin + ingekorte tekst in `backend/app/services/insight_service.py`, module
   `standards.py`, unit tests.
4. Prompt in template en `llm_config` tegelijk; één analyse opnieuw draaien
   (`/admin/trigger/generate-insights/{id}`) en controleren.
5. Frontend + tests; build met `NEXT_DIST_DIR=.next-test` (de dev-server van de eigenaar draait op :3000).
6. CLAUDE.md (één regel bij LLM Insights), deze story naar `epic-14-een-beeld.md`, wrap-up met de cijfers.

## Meting en stand (2026-11-24)

Twaalf nieuwsitems uit 21 dagen (8 met beschuldigingswoorden), alleen items met dezelfde artikelset als de opgeslagen
analyse; Haiku (`claude-code:haiku`, effort medium), twee tegelijk. Ruwe uitkomsten in de scratchpad van de sessie;
opnieuw te draaien met `scripts/measure_standards.py run|control|sample|score`.

**Vergelijking (beslissing 9): niet gehaald.** Controle: dezelfde 12 items, dezelfde dag en teksten, de prompt van
`llm_config` (= template zonder blok, gecontroleerd met diff) en het schema zonder `maatstaven`.

| | zonder blok | met blok |
|---|---|---|
| output-tokens | 416.052 | 356.882 (−14 %) |
| tekens in het antwoord | 371.689 | 266.157 (−28 %; het blok zelf 3,7 %) |
| onderbouwing ontbreekt (beweringen) | 97 | 63 |
| autoriteiten | 80 | 51 |
| ontbrekende context | 98 | 65 |
| kaders | 68 | 54 |
| media-analyse | 61 | 48 |
| statistiek | 22 | 16 |
| drogredenen | 11 | 4 |

Het budget is dus geen probleem, maar het model maakt de rest van de analyse een derde korter zodra het blok erin
staat (11 van de 12 items minder tokens). De eerste vergelijking met de opgeslagen analyses (+23,8 % tokens) was niet
zuiver: die zijn van 15–18 november, vóór de promptwijzigingen van 17 november en de ruimere tekstlimiet.

**Precisie (stap 4): niet gehaald.** Twee blinde beoordelaars (Sonnet, los van elkaar), eens over 28 van de 28:

| getoond | juist |
|---|---|
| Mening in eigen stem (–) | 16/18 (89 %) |
| Geen reactie (–) | 6/7 (86 %) |
| Reageert (✓) | 2/3 (67 %) |
| Rectificatie | niet voorgekomen |

De fouten: twee keer is het medium zelf de "aanklager" bij wat geen misstap is (een tegenstelling: "staat in
contrast met de toespraak"; politieke kritiek: "bruuskeerde de VVD"), één keer een zin over de zorgen van anderen,
één keer een woord dat feiten samenvat ("succesvolle" na gewonnen koersen). Gemist volgens de beoordelaars: 1
beschuldiging, 4 meningen. De controle op letterlijke zinnen hield 10 van 11 wederhoor- en 18 van 20
meningbevindingen. Het blok in `standards_block.txt` is daarna aangescherpt op deze vier soorten fouten; dat is
**niet** gemeten.

**ANP (beslissing 8):** het woord "ANP" op de pagina is meestal een fotocredit (bestandsnaam, "© ANP"). Een
tekstcredit in de naamregel of JSON-LD `author`: RTL Nieuws 8 van 10 kopieën, de Telegraaf 1 van 10 (`displaySource`),
AD 0 van 10. De opgeslagen tekst heeft geen naamregel. Dus: Zelfde tekst blijft een feit, geen ✗ voor een ontbrekende
ANP-vermelding.

**Gebouwd en getest, staat uit:** schema + `CriticalPayloadNoStandards`, `backend/app/services/standards.py` (alleen
letterlijke zinnen, geen "nee" bij ingekorte tekst of kopie, opinie zonder wederhoor en mening, verslag zonder
wederhoor), kolom `llm_insights.maatstaven` (migratie 028, gedraaid op beide databases; leeg zolang het uit staat),
de weergave (zie Weergave), het demonieuws. Tests: `test_standards.py`, `test_insight_standards.py`,
`frontend/__tests__/explore/standards.test.ts`.

**Wat de eigenaar kan kiezen** (niet zelf gedaan, beslissing 9):
1. Een eigen stap `standards` (één Haiku-aanroep per analyse, ~540 per week): de kritische analyse blijft heel.
2. Opnieuw proberen in de kritische analyse met een kleiner blok (bijvoorbeeld alleen wederhoor) of de instructie
   dat de andere velden niet korter worden; elke poging kost een meting (12 analyses met blok + 12 zonder).
3. Laten rusten.

## Fase 2 en 3 (aparte stories, na deze)

- **Fase 2:** verdachten herkenbaar (C.1), kop tegenover tekst (A), afkomst (C), 113-richtlijn. Elk met dezelfde drempel.
- **Fase 3:**
  - stille correcties (artikelen na 6 en 24 uur opnieuw lezen en vergelijken);
  - citaten van Kamerleden naast de Handelingen (die halen we al op, Story 14.31);
  - elk medium langs zijn eigen code (en de Mediawet voor de NOS);
  - een bronprofiel per medium (tellingen met een link naar elk geval: eigenaarsbesluit, want het lijkt op een score);
  - cijfers naast CBS StatLine;
  - peilingen: steekproef, marge, opdrachtgever.

## Risico's

- **Een medium ten onrechte iets verwijten:** de drempel, de letterlijke zin, de formulering en geen ✗ bij een
  onvolledige tekst.
- **Haiku en lange uitvoer:** de analyse is al 22k tokens. Vandaar het budget van +15 % en de vergelijking; een
  eigen stap kost meer en gaat alleen met toestemming van de eigenaar.
- **Opinie als nieuws gezien:** de rubriek uit de URL plus `soort`; de 31 opinie-URL's zitten in de meting.
