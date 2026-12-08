# Story 14.51: Overheidsstukken in de analyse

Plan van 2026-12-07, niet gebouwd. De eigenaar vroeg of de stukken van politie, rechtbank, Tweede Kamer en
wetboek als bron in de analyses meetellen. Dat bleek alleen voor de persberichten zo te zijn. Daarna zei hij
"doe maar" op een plan. Alles hieronder is een aanbeveling die hij kan omgooien.

## Doel

De analyse leest bij een nieuwsitem ook de overheidsstukken die erbij gevonden zijn, en niet alleen de
persberichten. Denk aan een Kamerbrief, Kamervragen, een motie met de stemming erover, een uitspraak van de
rechter en het wetsartikel waar een artikel naar linkt. Zo komt in de reconstructie wat het stuk zelf zegt, en
ziet de kritische analyse waar een artikel het stuk anders of maar half weergeeft.

## Stand nu

| Wat | Leest de analyse het? |
|---|---|
| Persberichten van 17 afzenders (ook Politie, OM, Rechtspraak, Tweede Kamer, CBS; Stories 14.34/14.39/14.40) | Ja: per artikel de citaten die letterlijk in een persbericht staan (`PRESS_NOTE`) en de tekst van hoogstens twee persberichten (`RELEASE_NOTE`, 3.000 tekens) |
| Talkshows, berichten op X en Bluesky | Ja |
| Links in de tekst van een artikel (Story 14.30) | Alleen het adres, hoogstens 5 per artikel |
| Achtergrondstukken (Bron, officielebekendmakingen.nl, gelinkte stukken; Stories 14.29/14.31), Kamervragen, stemmingen (14.33) | Nee, alleen de Tijdlijn. `event_documents` bewaart titel, soort, afzender, datum en adres, geen tekst |
| Uitspraken van rechters, wetteksten | Alleen als een artikel ernaar linkt: dan staat het als rij `link` in de Tijdlijn, met titel en datum |

## Gemeten (2026-12-07, lokale database)

| Wat | Uitkomst | Betekenis voor de bouw |
|---|---|---|
| Items met een stuk (zonder persberichten en berichten) | 199 van de 1.816 items van de laatste 45 dagen (11 %) | Ongeveer 4 items per dag |
| Wanneer een stuk gevonden wordt | Met een zoekterm gevonden stukken kwamen bijna allemaal pas ná de laatste analyse (raadsstukken 128 van 135, Kamerstukken 60 van 67, moties 91 van 137). Gelinkte stukken vaker ervoor (43 van 168 erna) | De zoektermen komen uit de analyse zelf. Wie een stuk wil laten lezen, heeft een tweede analyse nodig |
| Datum van het stuk | Zoekterm-stukken zijn bijna allemaal van vóór het nieuws (achtergrond). Gelinkte stukken deels erna. Kamervragen op één na erna | De analyse moet weten of een stuk vóór of na het artikel kwam |
| Kamervragen | 18 stuks: 8 binnen 72 uur na het eerste artikel, 9 na meer dan vijf dagen (tot 38 dagen) | Een venster van 72 uur vangt de helft |
| Hoort het stuk bij het nieuws (eigen lezing, niet blind, 25 willekeurige stukken van 30 dagen) | Gelinkte stukken 6 van 6. Zoekterm-stukken 10 van 19: fout waren bijvoorbeeld moties over de hypotheekrenteaftrek en de studierente bij "Heinen appte DENK tijdens belastingstemming", de jaarrekening van Wijdemeren bij de raadsverkiezing, en een glasvezelvergunning bij "Gesprekken Zwaluwenberg" | Zoekterm-stukken gaan niet zonder toets de analyse in |
| Links in Nederlandse artikelen (30 dagen, 1.374 links) | 133 naar officielebekendmakingen.nl of tweedekamer.nl, 40 naar rijksoverheid.nl, 28 naar een uitspraak op rechtspraak.nl, 25 naar wetten.overheid.nl (4 naar één artikel). 4 artikelen noemen een ECLI in hun tekst | Uitspraken en wetten komen het best binnen via de links |
| Persberichten van de Rechtspraak | 24, waarvan 1 met een ECLI in de opgeslagen tekst | Via het persbericht vind je de uitspraak zelden; fase 0 kijkt of de link wel in de HTML staat |

## Beslissingen (aanbevelingen)

1. **Eerst alleen stukken met een directe band met het nieuws.** Fase 1 leest:
   - een stuk waar een artikel van het item naar linkt (bron `link`, of `officielebekendmakingen` met een lege
     `term`): de journalist wees er zelf naar;
   - Kamervragen die een artikel van het item noemen (bron `kamervragen`, Story 14.33);
   - een motie of amendement alleen als een artikel ernaar linkt, met de uitslag van de stemming (`details`).

   Stukken die met een zoekterm gevonden zijn (Bron, officielebekendmakingen.nl met een `term`) komen pas in
   fase 2, na een eigen toets. Tot dan staan ze alleen in de Tijdlijn.

2. **De tekst wordt één keer gelezen en lokaal bewaard.** Daarvoor komt een nieuwe tabel `document_texts` (adres,
   tekst, gelezen op). Die staat alleen lokaal, zoals `press_releases`, en wordt niet gepubliceerd (opslagregel
   Supabase). Per soort:
   - officielebekendmakingen.nl (Kamerstuk, Kamerbrief, Kamervragen, antwoord, motie, Staatsblad): de tekst van
     de publicatie (XML of HTML), zonder kop en voetnoten;
   - Kamervragen: de vragen zelf;
   - rechtspraak.nl: de uitspraak uit de open data van de Rechtspraak (`data.rechtspraak.nl/uitspraken/content?id=<ECLI>`,
     geen sleutel), en daarvan alleen de inhoudsindicatie en de beslissing;
   - wetten.overheid.nl: alleen het artikel waar de link naar wijst (`/Artikel…` of `#…`). Een link naar een hele
     wet levert geen tekst op;
   - andere pagina's van overheden: met trafilatura, zoals de artikelen (`backend/app/ingestion/parser.py`).

   Een stuk zonder leesbare tekst (een pdf zonder tekstlaag, een weigering) gaat niet mee. Het adres staat al bij
   de links. Alleen openbare adressen worden opgehaald (`is_public_host`).

3. **Hoeveel.** Per item hoogstens 3 stukken van elk hoogstens 2.000 tekens (`DOCUMENTS_IN_PROMPT`,
   `DOCUMENT_TEXT_CHARS`). Samen is dat zo'n tiende bovenop de ruimte voor de artikelen (16 × 4.000). Eerst het
   stuk waar de meeste outlets naar linken, dan Kamervragen, dan de rest, het nieuwste eerst. Een stuk dat al als
   persbericht in de prompt staat, telt niet nog eens.

4. **Wat de analyse ermee mag.** Er komt een blok `DOCUMENT_NOTE` in het datablok, in de feitelijke en de
   kritische analyse, net als `RELEASE_NOTE`. Het staat in `prompt_builder.py`, niet in `llm_config`, dus de prompts
   in de database veranderen niet. Wat het blok zegt:
   - Een stuk is de tekst van wie het schreef: "in de Kamerbrief van 9 november schrijft de minister …", "een
     motie van … vraagt …", "de rechtbank oordeelt …". Het staat nooit als vaststaand feit zonder afzender.
   - Een stuk van vóór het eerste artikel is achtergrond. Het mag in de reconstructie, met zijn datum en afzender.
   - Een stuk van erna is een reactie. Kamervragen en moties gaan onder "Wie vindt wat?" (wie, welke partij, wat).
     Een latere uitspraak of brief krijgt hoogstens één zin met zijn datum.
   - Wat alleen in een later stuk staat, "ontbreekt" niet in een artikel. Dat is de bestaande tijdregel.
   - Geeft een artikel een stuk anders of maar half weer, dan zegt de kritische analyse dat, met het stuk als bron
     ("Klopt het?"). Dat is wat dit het meest oplevert.

5. **Eén extra analyse per item, één keer.** Insight Backfill neemt, na de items die een outlet missen, de items
   waarvan de nieuwste analyse een stuk uit fase 1 niet las dat er nu wel is. Welke stukken een analyse las, komt in
   `prompt_metadata.document_urls`, zoals `selected_article_ids`. Voorwaarden:
   - het eerste artikel is hoogstens 72 uur oud (`DOCUMENT_REANALYSE_HOURS`);
   - het item kreeg nog geen analyse om een stuk;
   - de vorige analyse is minstens 30 minuten oud;
   - hoogstens `DOCUMENT_REANALYSE_DAILY` (10) per dag.

   Geeft de nieuwe analyse nieuwe zoektermen, dan starten de stukken die daarmee gevonden worden geen nieuwe
   analyse. Kamervragen die na 72 uur komen, staan alleen in de Tijdlijn. Verwacht: zo'n 3 items per dag, op Haiku
   via het abonnement. Insight Backfill staat in `PAUSED_JOB_IDS`, dus tijdens de pauze gebeurt er niets.

6. **Een schakelaar in Beheer.** `documents_in_analysis` in `llm_config`, bij elke ronde gelezen (zoals
   `talkshow_reanalyse`), en uit tot de drempel gehaald is. Uit betekent geen stukken in de prompt en geen extra
   analyse. Het lezen van de teksten (beslissing 2) loopt wel altijd mee in de job "Achtergrondstukken": het kost
   geen AI, en fase 0 heeft de teksten nodig.

7. **De website verandert niet.** De Tijdlijn toont de stukken al, en de samenvatting noemt ze bij naam.

## Fase 0: meten, zonder de backend te starten

`scripts/measure_documents_in_analysis.py` werkt zoals bij Story 14.48: niets wordt opgeslagen of gepubliceerd,
en de backend wordt niet gestart (een start archiveert het gepauzeerde nieuws). Het script neemt 20 items van de
laatste 45 dagen met een stuk uit fase 1 dat leesbare tekst heeft. Per item draaien de feitelijke en de kritische
analyse twee keer: zonder en met het blok van beslissing 4 (Haiku, abonnement).

Twee blinde beoordelaars kijken per item (zoals bij Story 14.38):
- wat voegt de versie met stukken toe, en klopt dat;
- staan er nieuwe fouten in: een stuk als vaststaand feit, een later stuk als weglating, een motie als besluit, een
  verkeerde datum, een stuk over ander nieuws.

Het script telt ook hoeveel stukken per soort leesbare tekst geven, de lengte van de prompt en hoe lang elke
aanroep duurt (de grens is 600 s).

**Drempel:**
- in minstens 18 van de 20 items (90 %) geen nieuwe fout;
- bij minstens de helft iets toegevoegd;
- geen aanroep boven 450 s.

## Fase 1: bouwen, na de drempel

1. `backend/app/services/document_texts.py`: het lezen per soort (beslissing 2), aangeroepen door de job
   "Achtergrondstukken" nadat die stukken heeft opgeslagen. Alleen stukken uit fase 1, hoogstens een paar per
   ronde.
2. Een migratie met het volgende vrije nummer, alleen lokaal (zoals 022, 025 en 029): `document_texts`.
3. `backend/app/llm/prompt_builder.py`: stukken ophalen en kiezen, `DOCUMENT_NOTE`, en
   `prompt_metadata.document_urls`.
4. `backend/app/services/insight_service.py`: de keuze van beslissing 5 in `backfill_missing_insights`, na
   `_events_missing_dutch_outlets`.
5. De schakelaar `documents_in_analysis`: `llm_config` en Beheer, zoals `talkshow_reanalyse`.
6. `DOCUMENT_REANALYSE_HOURS` en `DOCUMENT_REANALYSE_DAILY` eerst als veld in `Settings`, dan pas in
   `.env.example`: een onbekende sleutel in `.env` stopt elke start.
7. Tests:
   - de lezers, op voorbeelden van officielebekendmakingen.nl, de Rechtspraak en wetten.nl;
   - de volgorde van kiezen, en het blok alleen als er stukken zijn;
   - de keuze voor een extra analyse: één keer, 72 uur, de daggrens, en niets met de schakelaar uit.
8. `CLAUDE.md`: een regel bij "LLM Insights" en bij Insight Backfill.

## Gebouwd (2026-12-07, eigenaar: "bouw het")

Fase 1 is gebouwd vóór de volledige meting van fase 0. De schakelaar staat uit, dus de analyses veranderen niet tot
de meting de drempel haalt.

- **Lezen** (`backend/app/services/document_texts.py`, lokale tabel `document_texts`, migratie 031 lokaal gedraaid).
  De job Achtergrondstukken leest na elke ronde de stukken uit fase 1 zonder tekst, hoogstens 20 per ronde, het
  nieuwste nieuws eerst. Een stuk dat niet lukte, wordt na 6 uur nog eens geprobeerd, hoogstens 3 keer. Per soort:
  - officielebekendmakingen.nl: de XML;
  - een Tweede Kamer-nummer: via de open data van de Kamer de publicatie op officielebekendmakingen.nl, anders het
    eigen bestand van de Kamer (pdf of Word). Brieven van 16 november stonden drie weken later nog niet op
    officielebekendmakingen.nl;
  - een uitspraak (ECLI): de inhoudsindicatie en de beslissing uit de open data van de Rechtspraak;
  - wetten.overheid.nl: alleen het artikel dat de link noemt, niet een hele wet;
  - een andere pagina van een publieke instantie: trafilatura, en een pdf met pypdf (nieuw in `requirements.txt`).
  Er wordt alleen iets opgehaald van `PUBLIC_SITES` en de open-datahosts, ook na een redirect.
- **Eerste lezing** van de 240 stukken uit fase 1 die er nu zijn: 214 gaven tekst en 26 niet. Van de
  Tweede Kamer gaven 75 van de 77 tekst; zonder het eigen bestand van de Kamer waren dat er 48. Wat geen tekst gaf,
  zijn vooral links naar een hele wet (15), persberichten van de Europese Commissie (die laden met JavaScript) en
  een aanbiedingsbrief zonder inhoud.
- **Prompt** (`prompt_builder.py`): met de schakelaar aan staan onder de artikelen hoogstens 3 stukken van
  hoogstens 2.000 tekens, met `DOCUMENT_NOTE` (beslissing 4). Eerst het stuk waar de meeste outlets naar linken,
  dan Kamervragen, dan het nieuwste. Elk stuk zegt of het vóór of na het eerste artikel kwam. De URL's staan in
  `prompt_metadata.document_urls`.
- **Passages** (`document_passage`): van een lang stuk leest de analyse de stukken van ongeveer 500 tekens die
  de meeste woorden uit de koppen en de meeste namen uit de artikelen delen. Een woord dat zelden in het stuk
  staat, weegt zwaarder; regels die op elke pagina terugkomen (het briefhoofd) tellen niet. De passages staan in
  de volgorde van het stuk, met […] waar iets is weggelaten. Waarom: in de eerste proef kreeg de analyse het begin
  van elke brief, dus het briefhoofd en de inhoudsopgave. In de Mediabegrotingsbrief stond de overhead pas na
  20.000 tekens; nu worden stukken tot 150.000 tekens bewaard, en van een pdf de eerste 60 pagina's. Een kale
  aanbiedingsbrief ("Hierbij bied ik u … aan") telt als stuk zonder tekst; een lengtegrens kon niet, want de
  motie van wantrouwen van Wilders is maar 174 tekens.
- **Extra analyse** (`insight_service.py`, `backfill_missing_insights`): een item krijgt één extra analyse als er
  na de analyse een stuk met tekst bij komt. Dat gebeurt binnen `DOCUMENT_REANALYSE_HOURS` (72 uur), één keer per
  item (`document_reanalyses`) en hoogstens `DOCUMENT_REANALYSE_DAILY` (10) per dag, net als de analyses die een
  late Nederlandse outlet opnieuw doet.
- **Schakelaar** `documents_in_analysis` in `llm_config` (lokaal op `false`) en in Beheer: de kaart
  "Overheidsstukken". Een algemene `SwitchCard` doet nu ook de kaart van de talkshows.
- **Beheer-endpoint**: `POST /admin/trigger/document-texts?limit=20[&event_id=…]`.
- **Tests**: `test_document_texts.py` (15) en `test_documents_in_analysis.py` (9).
- **Meetscript**: `scripts/measure_documents_in_analysis.py` (`read`, `list`, `run <ids>`, `show <ids>`). De
  antwoorden gaan naar `data/documents-measure/`, en verder wordt er niets opgeslagen.

## Proef op drie items (2026-12-07, geen volledige fase 0)

De items: EU-lening Oekraïne (12684), BBB-motie boa's op azc's (12579) en NPO-overhead (12566). Per item is de
analyse gedraaid zonder en met de stukken, op Haiku, en niets is opgeslagen
(`data/documents-measure/`). Geen aanroep duurde langer dan 229 s.

- **Ronde 1** (het begin van elk stuk): de analyse kreeg het briefhoofd en de inhoudsopgave, dus vrijwel niets
  over het nieuws. Er kwam geen fout bij, maar ook bijna niets nieuws. Toen is het kiezen van passages gebouwd.
- **Ronde 2** (passages): de analyse neemt de eigen woorden van de motie over ("COA-terreinen gelden niet als
  openbare ruimte"), en de Kamerbrief van februari als achtergrond bij de lening van 90 miljard, met datum en
  afzender. Wel kwamen er twee fouten bij, allebei door hoe het stuk in de prompt stond:
  - **Datum een dag te vroeg.** De datum stond in UTC: een brief van 16 november staat opgeslagen als 15
    november 23:00 UTC. De analyse schreef daarom dat "het stuk van de Tweede Kamer zelf" een dag eerder
    gedateerd is dan het artikel zegt. Opgelost: de datum is nu de Nederlandse dag (`_dutch_day`).
  - **Vindplaats als afzender.** Er stond "Brief regering van Tweede Kamer". Opgelost: bij de Tweede Kamer, de
    Eerste Kamer en wetten.nl staat nu "Gepubliceerd door", en `DOCUMENT_NOTE` zegt dat een brief van de
    regering van de minister is.
- **Wat het oplevert is bescheiden bij deze drie.** NieuwRechts citeert de stukken zelf al, dus de analyse had
  de feiten meestal al via dat artikel. Stukken voegen het meest toe waar geen enkel artikel ze citeert; zulke
  items horen in de volledige meting.

## Fase 2, later en met een eigen meting: stukken gevonden met een zoekterm

Deze stukken gaan alleen mee met een toets per stuk. Dat kan een kleine aanroep zijn met de titel, de eerste
1.000 tekens en de samenvatting ("gaat dit stuk over dit nieuws of de directe achtergrond ervan?"), of scherpere
zoektermen. De drempel is 90 % op een blinde steekproef; de eigen lezing nu is 10 van 19. Zonder die toets blijven
ze in de Tijdlijn.

## Uitspraken en wetten: wat er verder kan, en waarom niet nu

- **Uitspraken** komen in fase 1 binnen via de links: 28 in 30 dagen. Je kunt ook de open data van de Rechtspraak
  doorzoeken op rechtbank en datum, voor een rechtszaak in het nieuws waar niemand naar linkt. Maar zonder ECLI is
  het onzeker of je de juiste uitspraak hebt, dus dat zit niet in dit plan.
- **Wetten**: alleen het artikel waar een link naar wijst. Je kunt zonder AI "artikel 141 van het Wetboek van
  Strafrecht" in een artikeltekst herkennen en de wettekst ophalen (BWB). Maar dan voegt het de wet toe, niet het
  nieuws, dus dat zit niet in dit plan.

## Open voor de eigenaar

- Fase 0 draaien: 80 aanroepen op het abonnement, een paar uur; kies daarbij ook items waar geen artikel de stukken citeert. Pas daarna de schakelaar aan.
- Kamervragen die na 72 uur komen: alleen in de Tijdlijn (mijn standaard), of toch een latere extra analyse.
