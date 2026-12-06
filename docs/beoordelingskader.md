# Het beoordelingskader

Hoe de app nieuws beoordeelt: één keten, bij elke schakel dezelfde zes vragen. Voorstel van
2026-12-06 naar de lijst van de eigenaar (de bron zelf; de journalist of het medium; feiten en
meningen; wat wel en niet wordt gezegd; welke sturing de manier van schrijven geeft).

## De keten

| Schakel | Wie | Waar in de app |
| --- | --- | --- |
| 1. De bron | wie iets zegt: een minister, een woordvoerder, een onderzoeker, een persbericht | Wie praat? · Klopt het? |
| 2. Het medium | de journalist en de redactie die kiezen en schrijven | Invalshoeken · Hoe gebracht? · Niet gevraagd |
| 3. Alle media samen | wat geen enkel medium brengt of vraagt | Wat ontbreekt? |
| 4. De macht erachter | eigenaar, geld, ambten, belangen | Wie zit erachter? (propagandamodel) |

## De zes vragen

| Vraag | De bron | Het medium | Alle media samen |
| --- | --- | --- | --- |
| 1. Wat zegt hij? (feit en mening apart) | beweringen, cijfers (Klopt het?) | samenvatting: reconstructie en "Wie vindt wat?" | samenvatting |
| 2. Wat laat hij weg? | – | welke bronnen en cijfers dit medium niet heeft (**14.49**), Niet gevraagd | Wat ontbreekt? (stemmen, context, debat) |
| 3. Klopt het? | bewering zonder bewijs, drogreden, tegenspraak | fout, tegenspraak tussen media | – |
| 4. Hoe zegt hij het? | – | frames, toon, het woord waarmee een uitspraak wordt gebracht (**14.49**), gekleurde zinnen (op verzoek), mening in eigen stem (14.44, uit) | – |
| 5. Van waaruit? | rol en belang van de spreker | positie van het medium, Wie zit erachter? | Hoe hangen ze samen? |
| 6. Waar komt het vandaan en wanneer? | persbericht, Kamerstuk, onderzoek in opdracht | zelfde tekst (persbureau), kopwijziging, soort stuk en auteur (**14.49**) | Tijdlijn, Waarom nu? |

## Wat Story 14.49 toevoegt (zonder AI)

- **Wie komt waar aan het woord?** Per medium wie spreekt en wie alleen wordt genoemd, uit elke
  artikeltekst gelezen (een werkwoord van zeggen naast een naam, "volgens X", `X: "…"`). Eerder
  hing een spreker aan één artikel van de analyse.
- **Welk cijfer noemt wie?** Getallen met hun eenheid die het ene medium geeft en het andere,
  met een volle tekst, niet.
- **Zegt, eist of beweert?** Het werkwoord waarmee een medium een uitspraak brengt, naast dat van
  de andere media voor dezelfde spreker.
- **Soort stuk, lengte en auteur** per artikel, waar het medium dat zelf aangeeft.
- **De laatste 30 dagen** per medium: wie het het vaakst laat spreken, hoe vaak het een gekleurd
  werkwoord kiest, welke soorten stukken het schrijft.

## Wat er niet is, en waarom

| Onderdeel | Stand | Reden |
| --- | --- | --- |
| Hoofdbronnen die het nieuws niet brengen | gebouwd, uit (`EVENT_COVERAGE_SILENT_ENABLED`) | de feeds geven maar een deel van wat een medium publiceert; "geen artikel bij ons" is geen "brengt het niet" |
| Sturing per zin voor elk artikel | alleen op verzoek (Story 10.7) | één AI-aanroep per artikel |
| Mening in eigen stem, wederhoor | gebouwd, uit (Story 14.44) | binnen de kritische analyse kromp de rest met een derde; eigenaar beslist |
| Kop tegenover tekst, foto, volgorde | niet gebouwd | vraagt AI per artikel (kop) of beeldanalyse (foto) |
| Feiten per medium (niet alleen cijfers) | niet gebouwd | het model kan de bronnen van een feit niet tellen (Story 14.48, proef) |
