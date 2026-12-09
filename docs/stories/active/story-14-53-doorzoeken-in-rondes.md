# Story 14.53 — Doorzoeken in rondes

Status: gebouwd 2026-12-08/09, niet gecommit. Nog niet gezien tegen een draaiende backend en niet blind gemeten.

## Vraag van de eigenaar

> "en dan kan ook aan getoggled worden hoeveel voor de nieuwe events nog bijgezocht wordt door de AI en
> zoekfuncties.. en de vragen die dit oproept zullen ook weer meer zoekingen en analyses kunnen volgen.. dit
> zou in iteraties ook kunnen gaan.. dit ook in te stellen.. maak een slim systeem"

## Wat er al is

Elke zoekfunctie bestaat, maar los van elkaar en zonder vervolg:

| Zoekt | Hoe | Start nu | Kost |
|---|---|---|---|
| Ontbrekende stem (Zoek met AI) | Gemini + Google, eigen artikelen | beheerder per stem | gratis laag, 20 per dag per model |
| Berichten op X, Bluesky, Mastodon | Google in Playwright, open API's | knop (pro, beheerder) | gratis; Grok betaald |
| Overheidsstukken | Bron, officielebekendmakingen, links | vanzelf uit zoektermen | gratis, geen AI |
| Persberichten | 17 afzenders, woord voor woord en onderwerp | vanzelf | gratis, geen AI |
| Buitenlandse artikelen | Google News | vanzelf | tokens voor de kern |
| Wie is dit? / dun bewijs | agents van het propagandamodel | vanzelf, eigen budget | abonnement |

Een analyse levert gemiddeld **6,8 ontbrekende stemmen of context en 4,7 beweringen zonder onderbouwing** op
(1.004 items sinds 15 november). Dat zijn de vragen. Niemand zoekt ze nu na, behalve met de hand.

## Ontwerp

### De ronde

Eén ronde voor één nieuwsitem:

1. **Vragen verzamelen** uit de nieuwste analyse (geen extra AI): ontbrekende stem, bewering zonder
   onderbouwing ("Klopt het?"), niet gestelde vraag, tegenspraak tussen outlets, zoekterm voor een stuk.
2. **Kiezen.** Hoogstens `searches_per_round` vragen, op volgorde van: een bewering van iemand met een naam,
   een ontbrekende partij die in het nieuws zelf wordt aangesproken, een tegenspraak, de rest. Een vraag die al
   is nagezocht gaat nooit opnieuw.
3. **Zoeken langs de goedkoopste route eerst.** Per soort vraag een vaste ladder; de volgende sport alleen als
   de vorige niets gaf:
   - eigen artikelen en persberichten (geen AI) → overheidsstukken (geen AI) → Bluesky/Mastodon/Google
     (gratis) → Gemini met Google Search (gratis laag) → betaald (alleen met de schakelaar).
4. **Vondst controleren** met de controles die er al zijn (kopie van wat er staat, buiten de dagen van het
   nieuws, doorgestuurd artikel, één LLM-oordeel of het de vraag beantwoordt).
5. **Opnieuw analyseren** alleen als de ronde iets toevoegde: een nieuwe partij die spreekt, een stuk dat een
   bewering onderbouwt of tegenspreekt. Anders geen analyse.
6. **Vergelijken.** De nieuwe analyse geeft nieuwe vragen. Wat beantwoord is, sluit; wat nieuw is, kan in de
   volgende ronde.

### Wanneer het stopt

- Het maximum aantal rondes van het niveau is bereikt.
- Een ronde vond niets, of de nieuwe analyse geeft geen nieuwe vraag.
- Het dagbudget is op (analyses, Gemini-verzoeken, deel van het Claude-abonnement: de rem die `nieuws-scout`
  al heeft, gelezen uit `/admin/llm-usage`).
- Het nieuws is ouder dan `research_max_age_hours` (72).

Tussen twee rondes zit minstens 30 minuten, zodat stukken die vanzelf binnenkomen eerst meetellen.

### Eén knop, vier niveaus

| Niveau | Rondes | Vragen per ronde | Routes | Opnieuw analyseren |
|---|---|---|---|---|
| Uit | 0 | – | – | – |
| Zuinig | 1 | 2 | alleen zonder AI en gratis zoeken | nee, vondsten staan erbij |
| Normaal | 2 | 3 | plus Gemini gratis laag | ja, hoogstens 1 |
| Diep | 3 | 5 | plus betaald, alleen met `research_paid` aan (standaard uit) | ja, na elke ronde |

In te stellen per soort item (INFRA-4, groep "Doorzoeken"):

- `research_level_lead`: het topverhaal en de twee erna (voorstel: Normaal)
- `research_level_loose`: Nog niet in de krant (voorstel: Normaal; hier is het meeste te vinden)
- `research_level_default`: al het andere nieuws (voorstel: Uit)
- per item een knop "Zoek verder" voor beheerder en pro-code, die één ronde extra geeft

Onder "Geavanceerd" de getallen zelf: rondes, vragen per ronde, analyses per dag (`research_daily_analyses`,
voorstel 10), en per route een schakelaar. Wie daar niets aanraakt, heeft genoeg aan de vier niveaus.

### Opslag

- `event_questions` (migratie 036, lokaal; gepubliceerd zonder de ruwe antwoorden): per item de vraag, soort,
  uit welke analyse, ronde, status (`open`, `gezocht`, `gevonden`, `niets`, `beantwoord`), de routes die zijn
  geprobeerd en wat het opleverde.
- `event_research_runs` (lokaal): per ronde wat het kostte (aanroepen, tokens) en waarom het stopte.
- Vondsten gaan waar ze nu ook heen gaan: een artikel, een `event_documents`-rij of een bericht.

### Website

- Bij elke bevinding die is nagezocht één regel: "Nagezocht: gevonden bij …" of "Nagezocht op 3 plekken, niets
  gevonden". Geen oordeel; "niets gevonden" is geen bewijs dat het er niet is.
- Tijdlijn: een rij per ronde ("Ronde 2: reactie van het COA gevonden").
- De voorpagina toont alleen wat erbij kwam, nooit wat ontbreekt (bestaande regel).

### Job

`Research Rounds`, elke 5 minuten, één item tegelijk, geen voorrang op de nieuwspijplijn; in
`PAUSED_JOB_IDS`. De knop "Zoek verder" gaat door tijdens de pauze, zoals de andere knoppen.

## Wat het kost

Per ronde: hoogstens één analyse (de duurste stap), één klein LLM-oordeel per vondst, en bij Normaal en Diep
één Gemini-verzoek per vraag. Met 10 analyses per dag als plafond blijft het onder wat de documentheranalyse
(Story 14.51) nu al mag. Het echte verbruik meten in de eerste week (`event_research_runs`).

## Poort voor vanzelf aanzetten

Vondsten van "Zoek met AI" keurt de beheerder nu met de hand goed; berichten op X staan er zonder goedkeuring.
In rondes kan niemand goedkeuren. Daarom eerst meten, blind, op 50 vondsten: beantwoordt de vondst de vraag en
hoort hij bij dit nieuws? Vanzelf plaatsen bij ≥ 90 %. Daaronder: vondsten staan klaar voor de beheerder en de
ronde gaat niet verder.

## Besluiten van de eigenaar (2026-12-08)

1. Vondsten van een ronde mogen zonder goedkeuring bij het nieuws ("Ja"). De meting met de poort van 90 % blijft
   als voorstel van het plan ervoor staan; de eigenaar heeft die niet apart genoemd.
2. Niveaus per soort item: top Normaal, Nog niet in de krant Normaal, rest Uit ("ja").
3. Betaald zoeken in "Diep": "alleen als ingesteld, default uit". Een eigen schakelaar
   `research_paid` (uit), naast `x_search_paid`; zonder die schakelaar zoekt Diep nooit betaald.

## Volgorde van bouwen

1. `event_questions` vullen uit bestaande analyses (geen AI) en tonen in Beheer: laat zien welke vragen er zijn.
2. De ronde met alleen de routes zonder AI (niveau Zuinig), meten.
3. Gemini-route en heranalyse (Normaal), poort meten.
4. Diep en de knop "Zoek verder".

## Afronding (2026-12-09)

Gebouwd:

- `event_questions.py`: de open vragen uit de nieuwste analyse, zonder AI (migratie 036, beide databases).
- `research_rounds.py`: de ronde, de niveaus, de stopregels en de dagbudgetten; job Research Rounds (5 min, op
  pauze met het nieuws).
- "Zoek verder": `research_requests` (migratie 037, alleen Supabase), `research_requests.py`, job Research
  Requests.
- Instellingen in de groep Doorzoeken van Beheer.
- Het verslag van een Kamerdebat is waar een bewering is gedaan en geldt nooit als vondst ervoor
  (`debate_record`): vier beweringen over het Rwanda-plan wezen alle naar het plenaire verslag.
- Een ronde op verzoek ("Zoek verder") is extra: ze beëindigt de eigen rondes van een item niet en telt er niet
  als één van. Het tabblad "Wat ontbreekt?" staat er ook als alleen de knop of iets nagezochts te tonen is.

Wat de proef zonder AI gaf (60 grootste items van 17 tot 19 november, 295 vragen): bij 11 een vondst. De eerste
regel ("de naam staat in de tekst") gaf veel valse treffers; nu telt een partij alleen als ze in de tekst aan
het woord komt of de tekst zelf schreef. Het meeste zal dus van de zoekroutes met AI moeten komen.

Niet gedaan:

- De routes met AI (berichten, Gemini) en de nieuwe analyse zijn niet gedraaid: dat kost tokens en de backend
  staat uit. Alleen de routes zonder AI zijn op echt nieuws geprobeerd, één ronde ook met schrijven.
- De blinde meting (50 vondsten, 90 % goed) staat nog open.
- Zoeken in Bron en officielebekendmakingen per vraag is niet gebouwd: de ronde leest de stukken die al bij
  het nieuws staan.
- Een tegenspraak wordt alleen in stukken nagezocht, niet op het web.
