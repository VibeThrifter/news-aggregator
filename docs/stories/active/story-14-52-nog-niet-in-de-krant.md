# Story 14.52 — Nog niet in de krant

Status: gebouwd 2026-12-08, schakelaar uit, niet gecommit. Nog niet gezien tegen een draaiende backend.

## Vraag van de eigenaar

> "als wij opvallende dingen in deze bronnen, talkshows of social media vinden die allemaal geen hoofdbron
> zijn zouden we natuurlijk zelf een event er van kunnen maken?" — "ja doe maar 1 sowieso" — "En ook een toggle
> waarmee we dat aan en uit kunnen zetten en of bronnen kunnen selecteren hiervoor en liefst geïntegreerd met
> de andere opties"

"1" = regel 1: twee onafhankelijke bronnen over hetzelfde.

## Wat er nu is

- Een nieuwsitem zonder artikel van een hoofdbron bestaat al (kleine outlets, een talkshow met
  `talkshow_start_items`), krijgt een analyse, maar staat nooit op de voorpagina.
- Een persbericht, een Kamervraag en een bericht op X/Bluesky/Mastodon beginnen nooit een item.
- Aanvullende bladen (EW, FTM, …) beginnen bewust nooit een item.

## Meting (`scripts/measure_loose_sources.py`, geen AI, schrijft niets)

Alleen 15–19 november telt: van 22 oktober tot 13 november zijn de hoofdbronnen niet gelezen, dus daar lijkt
alles "niet in de krant".

| Soort | Totaal | Zonder hoofdbron (tf-idf < 0,30, −1 tot +3 dagen) |
|---|---|---|
| Persbericht (zonder Ajax) | 121 | 114 |
| Talkshowonderwerp dat nieuws is | 66 | 66 |
| Artikel van een kleine outlet in een item zonder hoofdbron | 495 | 416 |
| Kamervraag | 0 (gelezen tot 10 november) | – |

Regel 1 (twee afzenders, score ≥ 0,30, binnen 3 dagen, overheid als één familie): **25 groepen in 5 dagen**.

- 20 zijn twee kleine outlets, bijna altijd De Dagelijkse Standaard + NieuwRechts (Woo-stukken reis Halsema,
  grond voor moskeeën, azc Kamp van Zeist, motie boa's in azc's).
- 4 zijn overheid + een outlet (CBS-cijfer, uitspraak Rechtspraak, ProRail).
- 4 hebben een talkshow erbij (rang Máxima, "Wegwezen" in de Kamer).
- Zonder de familieregel komen er 17 schijngroepen bij: hetzelfde bericht bij OM en Politie, bij Defensie en
  Rijksoverheid, bij Koninklijk Huis en Rijksoverheid, bij NVWA en Rijksoverheid.

Wat de meting niet zegt:

- "Zonder hoofdbron" betekent: niet in wat wij van de hoofdbronnen hebben. De feeds bevatten niet alles; de
  rang van Máxima stond vrijwel zeker in de kranten. Niet blind beoordeeld.
- De regel levert nu vooral op wat twee rechtse sites samen brengen, omdat alleen zij volume hebben. De
  aanvullende bladen (sinds 7 december) en de alternatieve tafels (uit) zijn nog niet meegeteld.
- Berichten op sociale media zijn niet gemeten: die worden alleen bij een bestaand item gezocht.
- Wachttijd persbericht → eerste hoofdbron: mediaan 2,8 uur, 90 % binnen 22 uur, maar op 7 gevallen.

## Ontwerp

### Regel (geen AI)

Een item is "Nog niet in de krant" als:

1. het geen artikel van een hoofdbron heeft, en
2. er twee onafhankelijke bronnen in staan die mogen meetellen (zie Bronkeuze), en
3. het oudste stuk minstens `LOOSE_WAIT_HOURS` (24) oud is en hoogstens 7 dagen.

Onafhankelijk = een andere familie. Families: overheid (alle 16 afzenders samen), elke uitgever (eigenaar uit
het propagandamodel, anders de outlet zelf), elk talkshowprogramma, elke schrijver op een platform. Twee
artikelen met dezelfde tekst (Zelfde tekst, Story 14.27) tellen als één.

Komt er later een hoofdbron bij, dan is het een gewoon item; de Tijdlijn zegt hoeveel uur na de eerste bron.

### Wat erbij moet in de backend

- **Persbericht bij een item zonder hoofdbron.** Werkt al: de onderwerpkoppeling (Story 14.40) kijkt naar alle
  Nederlandse artikelen. Alleen meetellen als familie is nieuw.
- **Persbericht dat een item begint.** Alleen als er binnen 3 dagen een tweede familie over hetzelfde is
  (talkshowonderwerp of artikel zonder item). Het item krijgt het persbericht als `event_documents`-rij en het
  artikel of talkshowstuk als artikel; een persbericht wordt zelf nooit een artikel.
- **Aanvullend blad.** Mag een item beginnen als het in de bronkeuze aan staat (nu: nooit).
- **Sociale media.** Niet in deze story. Er is geen vrije stroom berichten, en één bericht is geen nieuws;
  berichten tellen pas mee als tweede familie wanneer ze bij een bestaand item zonder hoofdbron zijn gevonden.
- **Tabel.** `events.loose_since` (migratie 034, beide databases, gepubliceerd): gezet door de
  exploration refresh na de plekken, leeg zodra een hoofdbron erbij komt.

### Website

- Voorpagina: onder de drie topverhalen een blok "Nog niet in de krant", hoogstens 5, nieuwste eerst. Elke
  kaart noemt wie het wel brengt ("De Dagelijkse Standaard en NieuwRechts", "Politie en Vandaag Inside").
- Filter "Alleen nog niet in de krant" onder Filters.
- De eventpagina blijft gelijk; bovenaan één regel: "Geen van de hoofdbronnen schreef hierover" met de datum van
  de laatste controle. Geen oordeel over waarom.

### Schakelaar en bronkeuze

- `loose_items` in `llm_config` (uit bij de start), groep "Nieuws" in Instellingen. Uit = het blok en het filter
  zijn weg; items zonder hoofdbron blijven zoals nu.
- Per bron een derde vinkje naast "Aan" en "Hoofdbron": **"Telt mee voor Nog niet in de krant"**
  (`news_sources.counts_loose`). Voor de afzenders van persberichten, de talkshowprogramma's en de platforms
  dezelfde kolom in de bronnenlijst van INFRA-4. Start: alle aan, Ajax uit.

## Kosten

Geen AI voor de regel. Wel: elk item krijgt nu al een analyse, ook zonder hoofdbron; persberichten die een item
beginnen geven er naar schatting 1–2 per dag bij.

## Poort voor het aanzetten

Blind, twee beoordelaars, 50 items: (a) is het één gebeurtenis, (b) stond het echt niet in een hoofdbron (op de
site van de krant gezocht), (c) is het nieuws en geen mening. Aan bij ≥ 90 % op (a) en ≥ 80 % op (b).

## Open voor de eigenaar

1. Mag een blok dat nu vooral DDS + NieuwRechts toont op de voorpagina, of eerst wachten tot de aanvullende
   bladen een week meedraaien?
2. Tellen twee titels van één uitgever als één familie (voorstel: ja)?
3. Wachttijd 24 uur, of korter met het risico dat de krant het een uur later wel heeft?

## Afronding (2026-12-08)

Gebouwd: `backend/app/services/loose_items.py` (zonder AI, in de exploration refresh), migratie 034 (beide
databases), het blok op de voorpagina, de filterknop en de regel op de eventpagina.

Keuzes die ik zelf nam (de eigenaar zei "bouw alles"): de schakelaar staat uit bij de start, één uitgever is
één familie, wachten 24 uur.

Proef op de stand van 2026-11-20 08:00 UTC: 1.788 items bekeken, 20 "nog niet in de krant", 8 afgevallen omdat
een hoofdbron het nieuws in een ander item brengt.

Niet gebouwd: een persbericht of aanvullend blad dat zelf een item begint (wacht op Story 14.54).

Bekende grens: staat hetzelfde nieuws door een gesplitst cluster in twee items, dan kan het ene nog als "nog
niet in de krant" tellen (item 12044). "Niet in een hoofdbron" betekent: niet in onze feeds.

### Aanscherping (2026-12-09, eigenaar: "fix de fouten eerst")

De proeflijst van 19 november (19 items) had fouten. Hersteld in `loose_items.py`:

- Nieuws dat wel in de kranten staat onder een ander item (kabinetscrisis, mkb-pakket, belastingplan): naast
  tf-idf ≥ 0,30 telt nu ook ≥ 0,20 met een embedding ≥ 0,75, of ≥ 0,15 met die embedding bij drie hoofdbronnen.
- Een item zonder analyse telt niet (de kaart zou de kop van één bron dragen).
- Van twee items met hetzelfde nieuws (legerrang Máxima) telt alleen het grootste (tf-idf ≥ 0,30 én embedding
  ≥ 0,75; losser gaf valse paren tussen twee stukken van één outlet).

De lijst van 19 november is nu 12 items. De drempels komen uit deze ene lijst: meet opnieuw op vers nieuws.

### Elke krant is de krant (2026-12-10)

Eigenaar: "ik wil geen onderscheid in grote of kleine kranten", "was dat niet nieuws dat uit andere bronnen komt
dan de kranten?", "Doe maar een blok nog niet in de krant en als het wel in de krant is mag het bij het normale
nieuws".

- Regel 1 is nu: het item heeft geen artikel van een krant of nieuwssite, hoofdbron of niet (`Piece.paper`). De
  twee onafhankelijke bronnen zijn dus een talkshow, een afzender van persberichten of een schrijver op een
  platform; een krant telt nooit mee als een van de twee. "Elders in de krant" vergelijkt met alle kranten.
- De voorpagina toont nieuws met een artikel van elke krant die wordt opgehaald (`listEvents` in
  `frontend/lib/api.ts`), niet meer alleen van een hoofdbron. In de week van 12-19 november komen er 211 items
  met een analyse bij de 771 (192 daarvan met één outlet).
- De naam is weer "Nog niet in de krant" (één dag "Nog niet bij de grote media").
- Beheer: het vinkje "Nog niet in de krant" staat alleen nog bij persberichten, talkshows en platforms.
- Droog op de lokale database (2026-12-10): 0 items; de drie die er stonden (Rijksoverheid + NieuwRechts,
  Rijksoverheid + De Dagelijkse Standaard, Rechtspraak + beide) zijn gewoon nieuws.
- Het blok blijft leeg tot iets anders dan een krantenartikel of een talkshow een item kan starten (een
  persbericht, een bericht): niet gebouwd.
- De kaart, de onderwerpen en de topverhalen van het doorzoeken nemen nog alleen nieuws met een hoofdbron.
- De drempels van "elders in de krant" zijn gemeten tegen de hoofdbronnen; tegen alle kranten niet opnieuw.
