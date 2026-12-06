# Story 14.49: Het beoordelingskader zonder AI

**Status:** gebouwd 2026-12-06, niet gecommit. Opdracht van de eigenaar: "bouw het allemaal" na de
vraag of elke manier van beoordelen (bron, medium, feiten, meningen, keuze, sturing) "mooi
gestructureerd" in het project zit. Het kader: `docs/beoordelingskader.md`.

## Wat er is

- `backend/app/nlp/voices.py`: wie spreekt en wie alleen genoemd wordt, per artikeltekst, en één
  naam per stem over de artikelen van een nieuwsitem (`event_voices`).
- `backend/app/nlp/details.py`: getallen met hun eenheid per medium (`event_details`).
- `backend/app/services/event_coverage.py`: tabel `event_coverage` (stemmen, cijfers, vorm per
  artikel) en `outlet_patterns` (per medium over 30 dagen). Draait in de exploration refresh na de
  plekken; `POST /admin/trigger/event-coverage?days=45`, `…/event-coverage/{event_id}`.
- Migratie 030 (lokaal en Supabase, RLS aan, anon alleen lezen), beide tabellen in
  `PUBLISHED_TABLES`. Geen artikeltekst naar Supabase: alleen namen, werkwoorden, getallen.
- Website: de matrix "Wie komt waar aan het woord?" leest de teksten (`lib/explore/texts.ts`),
  "Welk cijfer noemt wie?" onder Wat ontbreekt?, "Zegt, eist of beweert?" onder Hoe gebracht?,
  soort/lengte/auteur per artikel en "De laatste 30 dagen" in de kaart van een medium.

## Meting (2026-12-06)

Steekproeven van cellen "aan het woord" uit 150 nieuwsitems met minstens twee Nederlandse media,
elke keer een nieuwe trekking, zelf beoordeeld (één beoordelaar, niet blind):

| Trekking | Goed |
| --- | --- |
| 1 | 40 van 60 (67 %) |
| 4 | 62 van 70 (89 %) |
| 5 | circa 53 van 60 (88 %) |
| 6 (na de laatste regels) | 57 van 60 (95 %) |

Op het met de hand gelabelde item 11682 (Story 14.47): circa 30 van 34 spreekcellen gevonden.
De grens van 90 % is in de laatste trekking gehaald; de regels zijn op de eerdere trekkingen
bijgesteld, dus een blinde meting door twee beoordelaars (zoals bij de kaart) staat nog open.
Bekende fouten: een afgekorte naam ("Kiev Independent" → "Independent"), een anonieme "D66'er",
een verslaggever van het eigen medium die als spreker telt. Meten: `scripts/measure_coverage_sample.py
--speaks 60 --seed N`.

## Niet gebouwd of uit

- Hoofdbronnen zonder artikel (`silent`): berekend maar uit. Van vier nagekeken cellen was er
  één een artikel dat de titelwoorden misten, en de feeds geven een deel van wat een medium
  publiceert (AD circa 15 per dag). Zonder een bron met alle artikelen van een medium niet tonen.
- Alles wat een AI-aanroep per artikel kost (sturing per zin voor elk artikel, kop tegenover
  tekst, foto) en Story 14.44: beslissing van de eigenaar.
- Cijfers: soms hoort een werkwoord bij het getal ("22 blijft"); de lijst toont wat verschilt,
  niet wat het cijfer betekent.
