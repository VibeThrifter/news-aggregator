# Story 14.47: De kring (de invalshoeken rond het nieuws)

Plan van 2026-12-02, niet gebouwd. De eigenaar zag op 2026-12-01 twee schetsen en zei na de tweede "ga verder".
Wat hij zelf zei staat hieronder met "eigenaar"; de rest zijn aanbevelingen die hij kan omgooien. Pas als het live
gaat, hoort deze story in `epic-14-een-beeld.md`.

Schets: `docs/stories/active/story-14-47-schets.html` (open in een browser; ook op
https://claude.ai/artifact/KBCDEMRnEcgTUtjDRuZsXg, versie 2). Het is een schets met het nieuws van event 11682,
geen app-code. De layoutfuncties in het script zijn wel de referentie voor de bouw.

## Doel

Eigenaar (2026-12-01): "een visualisatie (tsne achtig) hoe we de wie zegt wat verschillende perspectieven zouden
kunnen plotten zodat je echt het idee hebt dat je een 360 visie hebt op de pluriformiteit van het nieuws".

Na de eerste schets, een kring van outlets met de sprekers erin: "dit zegt vooral wie erin voorkwamen.. dat kan
ook een toggle zijn of iets in de visualisatie wat je kan aan togglen maar het gaat vooral om de invalshoeken
visualiseren", en: "de invalshoeken bij elkaar geclusterd een beetje".

Dus: één beeld waarin je in één blik ziet op hoeveel manieren het nieuws gebracht wordt en welke outlets het op
dezelfde manier brengen. Wie er aan het woord komt is een laag die je aanzet.

## Het beeld

- **De kring** is de horizon. In het midden staat "het nieuws".
- **Elke invalshoek is een wolk**: een getint vlak in de kleur van de groep, met daarin de outlets die het nieuws
  zo brengen. Van het midden loopt een lichte baan naar elke wolk. De naam van de invalshoek staat boven of onder
  de kring, met een lijntje naar zijn wolk.
- **Tik op een wolk** (of op zijn naam): die invalshoek. De andere wolken vervagen. Onder het beeld staan de naam,
  de samenvatting van de groep en de ballonnen van die outlets zoals ze nu in "Wie zegt wat?" staan, met hun
  nummers.
- **Onder de kring** staat wat geen outlet belicht (de ontbrekende context uit de analyse), als gestippelde pillen.
- **"Ook tonen"**: lagen die je aanzet. Fase 1: Tegenspraak. Fase 2: Stemmen.

## Gemeten (2026-12-01, lokale database, alleen gelezen, laatste 30 dagen)

| Wat | Uitkomst | Betekenis voor de bouw |
|---|---|---|
| Nieuws met 3 of meer Nederlandse outlets | 135; met 4 of meer: 75; 118 van de 135 hebben een analyse | Het beeld is er voor een deel van het nieuws, niet voor alles |
| Invalshoeken per nieuwsitem (57 items met 4+ outlets en 2+ invalshoeken in de analyse) | 2 groepen: 27, 3: 23, 4: 5, 5: 2 | Bijna de helft heeft er twee. Het beeld moet meer dragen dan "wie hoort bij wie" |
| Wolken na "elke outlet één keer" (ruwe telling op artikel-links; de app telt met `outletHomes`) | 1 wolk: 7, 2: 26, 3: 19, 4: 4, 5: 1 | Een groep verliest soms al zijn outlets. De drempel telt wolken, niet groepen |
| Outlets met artikelen in meer dan één invalshoek | 40 van 286 (14 %), in 25 van 57 items | `outletHomes` kiest er één; dat blijft zo |
| Nederlandse outlets per nieuwsitem | 4 tot 14, mediaan 4; 10 items met 8 of meer | Op een telefoon moeten 14 outlets in een kring van 350 px passen |
| Grootste wolk | tot 7 outlets; 16 van 57 hebben een wolk van 4 of meer | Outlets in een wolk staan in rijen van twee |
| Outlets zonder invalshoek (kwamen erbij na de analyse) | 41 outlets in 27 items, hoogstens 3 per item | Er is een wolk "Nog niet ingedeeld" nodig (bestaat al als groep) |
| Lengte van de naam van een invalshoek | 38 tot 87 tekens, mediaan 58 | Namen lopen over 3 tot 5 regels; niet afkappen |
| Tegenspraak | 33 van 57 hebben er minstens één (23 één, 8 twee, 2 drie) | De laag Tegenspraak is er voor ruim de helft |
| Ontbrekende context | 1 tot 6 punten per item, meestal 3 of 4 | Past als een rij pillen onder de kring |
| Zelfde tekst | 32 van 57 hebben outlets met dezelfde tekst (2 tot 7 outlets) | "=" tussen outlets is vaak te zien |
| Namen van outlets | 18 verschillende; 6 langer dan 12 tekens, langste "De Dagelijkse Standaard" (23) | Korte namen nodig, en een stand met alleen logo's |
| Kan de tekst zelf zeggen welke outlets bij elkaar horen? Steekproef 26 items, 17 gescoord tegen de groepen van de analyse (AUC: 0,5 is gokken) | Onderwerp-profiel uit zinsclusters 0,76 (zonder overgenomen teksten 0,74, gevoelig voor de drempel); opgeslagen artikel-embedding, gecentreerd per item 0,73 (0,66); zinsparen 0,72 (0,63) | Te zwak om outlets te plaatsen. De wolken komen uit de analyse |
| De namen van de invalshoeken als ankers (embedding van naam + samenvatting) | Het dichtstbijzijnde anker is de groep van de analyse bij 54 % van de outlets (gokken: 37 %) | Geen "outlet tussen ankers" uit embeddings |
| Sprekers in de analyse (`authority_analysis`) | Elke spreker hangt aan één artikel: 5 tot 7 % staat bij twee of meer outlets. In 11682 komt Berendsen bij 5 outlets aan het woord | De laag Stemmen kan niet op de analyse draaien (fase 2) |
| Handcontrole event 11682 (10 outlets, 21 artikelen) | 27 stemmen, 34 keer "aan het woord", 28 keer "alleen genoemd". Van de 6 ontbrekende stemmen uit de analyse hielden 3 geen stand | De bijlage is het eerste gelabelde voorbeeld voor fase 2 |

## Beslissingen (aanbevelingen)

1. **De invalshoeken zijn het beeld, de rest is een laag** (eigenaar).
2. **De wolken komen uit de analyse, niet uit embeddings.** Welke outlets bij elkaar staan zijn de groepen die
   `buildFigure` nu al maakt (`outletHomes`, hoogstens vier sinds Story 14.41). Een positie die niemand kan
   uitleggen komt er niet in. Alle wolken staan even ver van het midden: de afstand tussen twee wolken betekent
   niets en mag dus niets lijken te zeggen.
3. **Een derde weergave naast "Gesprek" en "Links/rechts", en de standaard waar het kan.** Naam op de knop:
   "360°". "Gesprek" (de ballonnen van nu) blijft één tik verder en verandert niet. Zo is het terug te draaien
   met één regel.
4. **Vanaf vier Nederlandse outlets en twee wolken.** Geteld op alle outlets van het nieuws, niet op wat de lezer
   aan heeft staan (anders verspringt de knop). Daaronder blijft alles zoals nu.
5. **Een wolk is één knop.** Tik op de wolk of op zijn naam kiest die invalshoek; nog een tik, of "Toon alles",
   maakt het los. De outlets in de wolk zijn in fase 1 geen eigen knoppen: op een telefoon zijn ze te klein, en
   de ballonnen eronder zijn de plek om een outlet aan te tikken.
6. **Onder het beeld staat wat er al is.** In rust: de pillen "Belicht niemand", de groep "Buitenland" en de
   groep "Niet aan het woord". Gekozen invalshoek: naam, samenvatting van de groep (`cluster.summary`) en de
   ballonnen van die groep (`GroupView`), met hun nummers, lijnen en notities. Geen uitlegzinnen.
7. **Tegenspraak is een laag, standaard uit**, en de knop staat er alleen als er iets te tonen is. Hij gebruikt
   de tekens die de app al heeft (⚡ met het nummer van de bevinding, rode streeplijn), niet de "≠" van de schets.
8. **Zelfde tekst**: het bestaande "=" met nummer tussen twee outlets die naast elkaar in één wolk staan. Tussen
   twee wolken tekent fase 1 niets; de notitie op de ballon ("=7 zelfde als AD") blijft.
9. **Logo en korte naam, anders alleen logo's.** Een outlet in een wolk is zijn logo met een korte naam. Past
   het beeld zo niet, dan krijgt dat nieuwsitem alleen logo's (de naam in het `aria-label` en op de ballon).
10. **Volgorde rond de kring**: de volgorde van de analyse (hoofdinvalshoek eerst), vanaf boven met de klok mee.
    Wolken die een tekst delen komen naast elkaar als dat kan.
11. **Het midden is geen knop.** De samenvatting staat er al boven.
12. **Buitenlandse outlets staan niet in de kring** (fase 1): van hen is alleen de kop of een kern bekend, geen
    invalshoek. Ze blijven de groep "Buitenland" onder het beeld.
13. **Stemmen komt als fase 2, na een eigen meting.** Zie onder.

## Bouw, fase 1 (alleen frontend, geen AI, geen backend, geen migratie)

Wat er nu is (gelezen op 2026-12-02):

- `frontend/components/explore/map/NewsFigure.tsx`: `NewsFigure()` tekent de kop "Wie zegt wat?", de schakelaar
  "Gesprek" / "Links/rechts" (alleen als `spectrumAvailable`), de `SourcePicker` en dan `SpectrumMap` of
  `FigureCanvas`. `FigureCanvas` tekent per groep een `GroupView` en daaroverheen de lijnen (`FigureLines`, die
  een lijn overslaat als een van beide ballonnen er niet staat).
- `frontend/lib/explore/figure.ts`: `buildFigure(exploration, shown)` geeft `groups` met `kind` `perspective`
  (sleutel `p:<index>`, naam, kleur uit `GROUP_COLORS`, de outlets als ballon met `text` en `estimated`),
  `unclassified` ("Nog niet ingedeeld"), `own` ("Bronnen van jou"), `foreign` en `missing`, plus `numbers`,
  `markers` en `anchorOf`. `mode` is `perInvalshoek` bij twee of meer Nederlandse outlets met een analyse.
- Bevindingen: `perspective` (`cluster.label`, `cluster.summary`, `index`), `contradiction` (`outletsA`,
  `outletsB`), `copy` (`finding.outletKeys`), `gap` (`isContextGap` in `lib/explore/missing.ts`; ontbrekende
  context heeft geen nummer en staat in het tabblad "Wat ontbreekt?").
- Springen: `useExplore()` geeft `toFinding(id)` (opent de rij in zijn tabblad) en `toAnchor(anchor)` (het beeld
  springt naar `outlet:<key>`, `speaker:<id>`, `gap:<id>`, `contradiction:<id>` of `copy:<id>`).
  `useFocusRing(kind, ids, onFocus, quiet)` in `Markers.tsx` laat iets oplichten; `quiet` licht op zonder te
  scrollen.
- Voorkeur: `prefs.mapMode` (`"auto" | "spectrum"`) in `lib/explore/store.ts`, met `sanitizePrefs`.

Te bouwen, in deze volgorde:

1. **`frontend/lib/explore/layout/ring.ts`** (nieuw, puur, geen DOM). `layoutRing(input)` krijgt de breedte, de
   wolken in volgorde (sleutel, naam, outlets met korte naam), de tegenspraken die getekend worden, en een functie
   `measure(tekst, font)`. Hij geeft rechthoeken en punten terug: kring, midden, per wolk de plekken van de
   outlets, de omtrek, de baan en het naamvak met de regels, per tegenspraak het teken en de lijnen. Neem de
   schets als uitgangspunt:
   - `pebble`: een wolk is een blok outlets (onder elkaar, of in rijen van twee als de wolk boven of onder staat)
     dat zo ver mogelijk naar buiten schuift binnen de kring.
   - `arrange`: verdeel de wolken over de kring naar hun aantal outlets, schuif botsende wolken uit elkaar,
     probeer 72 beginhoeken en kies de beste (geen botsing, evenveel boven als onder, het midden vrij).
   - `band`: de namen boven en onder de kring, elk bij zijn eigen wolk, zonder overlap; de band groeit mee.
   - `convexHull` met een dikke ronde rand voor de omtrek, de baan van het midden naar de wolk, en de tekens van
     de tegenspraak tussen beide kanten, met lijnen die om het midden buigen.
   - Maten uit de schets: smal (< 520 px) 11,5 px tekst, outlet 22 px hoog, rand 9 px, midden 21 px; breed 13,5 px,
     29 px, 14 px, 29 px; straal hoogstens 250 px. Met een logo erbij wordt een outlet zo'n 20 px breder.
   - `density`: probeer eerst logo met korte naam; botst er iets, dan alleen logo's (rondjes van 28 px). De
     functie zegt welke stand hij nodig had.
   - `ringOrder(wolken, zelfdeTekstParen)`: de volgorde van de analyse, tenzij een andere volgorde twee wolken
     met dezelfde tekst naast elkaar zet (alle volgordes proberen; het zijn er hoogstens 120).
2. **`frontend/lib/explore/ring.ts`** (nieuw, puur). `buildRing(exploration, figure)` maakt van het bestaande
   model wat het beeld nodig heeft:
   - wolken: de groepen van `figure` met `kind` `perspective`, `unclassified` of `own`, met hun outlets (een
     geschatte outlet, `estimated`, krijgt een stippelrand, net als zijn ballon) en per `perspective` de
     samenvatting van zijn bevinding;
   - `sameText`: per `copy`-bevinding de paren outlets die in één wolk naast elkaar staan, met het nummer uit
     `figure.numbers`;
   - `contradictions`: de `contradiction`-bevindingen waarvan beide kanten een outlet in het beeld hebben, met
     nummer;
   - `context`: de `gap`-bevindingen met `isContextGap`, met `gap.perspective` als tekst;
   - `available`: vier of meer Nederlandse outlets en twee of meer `perspective`-wolken, geteld zonder wat de
     lezer uitzette (bijvoorbeeld uit `buildFigure(exploration, () => true)`).
3. **`frontend/lib/format.ts`**: `shortSourceName(naam)` naast `SOURCE_LOGOS`: een lijstje voor de lange namen
   ("De Dagelijkse Standaard" → "DDS") en anders zonder "De"/"Het"/"de" vooraan en zonder "Nieuws" achteraan.
4. **`frontend/components/explore/map/RingFigure.tsx`** (nieuw). Het beeld zelf: een SVG voor kring, banen,
   wolken en lijnen, en daaroverheen gewone HTML op de plekken uit de layout voor de outlets (`Favicon` + korte
   naam, `pointer-events: none`), de namen, het midden en de tekens (`Badge` / `MarkerButton` uit `Markers.tsx`).
   Per wolk één doorzichtige knop over zijn vak (`aria-pressed`, `aria-label` met naam en outlets). Meet de
   breedte na het laden (`ResizeObserver`), reserveer de hoogte, en leg opnieuw uit als de fonts geladen zijn.
   Tekst in inkt, nooit in de groepskleur; de kleur zit in het vlak en in een stip bij de naam. Beweging alleen
   als vervagen, niet bij `prefers-reduced-motion`.
5. **`lib/explore/store.ts`**: `mapMode` wordt `"auto" | "talk" | "spectrum"`. `auto` = de kring waar die kan,
   anders de ballonnen; `talk` = altijd de ballonnen. `sanitizePrefs` laat `talk` door.
6. **`NewsFigure.tsx`**:
   - de schakelaar staat er als de kring of "Links/rechts" kan: "360°" (`auto`), "Gesprek" (`talk`) en, als het
     kan, "Links/rechts". Drie knoppen naast de kop passen niet op 390 px: laat de rij omlopen;
   - in de stand 360°: `RingFigure`, de rij "Ook tonen" (alleen met een tegenspraak), bij een gekozen wolk de naam
     en de samenvatting, dan de pillen "Belicht niemand" (tik = `toFinding`), en dan `FigureCanvas` met alleen de
     groepen `foreign` en `missing` plus de gekozen groep. Geef `FigureCanvas` alleen de lijnen en notities van
     groepen die er staan;
   - de keuze is gewone componentstaat (niet bewaard) en vervalt bij een ander nieuwsitem.
7. **Springen.** Een nummer in een rij ("toon in het beeld") moet blijven werken:
   - `outlet:<key>` en `speaker:<id>`: de outlet in de kring licht op zonder te scrollen (`quiet`) en kiest in
     `onFocus` zijn wolk; de ballon die dan verschijnt licht op en scrolt zelf (zijn `useFocusRing` loopt bij het
     verschijnen);
   - `contradiction:<id>`: zet de laag aan en laat het teken oplichten; `copy:<id>`: het "="-teken;
   - `gap:<id>`: de groep "Niet aan het woord" staat er altijd, dus zoals nu;
   - tikt de lezer zelf op een wolk, wis dan het sprongdoel (`useFocusStore.getState().clear()`). Anders licht
     een oude sprong opnieuw op zodra dezelfde ballon weer verschijnt.
8. **Tests** (`npm test` in `frontend/`):
   - `__tests__/explore/ring-layout.test.ts`: zie de drempel;
   - `__tests__/explore/ring.test.ts`: `buildRing` op `lib/explore/fixtures/demo-event.ts` en op kleine eigen
     gevallen (een outlet uitgezet, een groep zonder outlets, een tegenspraak met één kant buiten beeld, een
     nieuwsitem met drie outlets: niet beschikbaar);
   - `__tests__/explore/store.test.ts`: `talk` overleeft `sanitizePrefs`, een onbekende waarde wordt `auto`.
9. **Als het live gaat**: de regel "Event Detail" in `CLAUDE.md` en deze story naar `epic-14-een-beeld.md`.

Wat niet verandert: de ballonnen, de nummering (`numberFindings`), de tabbladen, wat lezers zelf toevoegen, "Van
anderen", "Links/rechts".

## Drempel, fase 1 (vóór de eigenaar het ziet)

1. **Layout zonder botsingen.** `ring-layout.test.ts` loopt over een raster dat de meting dekt: 2 tot 5 wolken,
   met en zonder "Nog niet ingedeeld"; 4 tot 14 outlets, een grootste wolk tot 7; de echte namen (met "De
   Dagelijkse Standaard", "Nieuws van de Dag", "Vandaag Inside"); namen van invalshoeken van 38 tot 87 tekens;
   0 tot 3 tegenspraken; breedtes 320, 358, 480 en 680 px. `measure` is in de test een vaste schatting (tekens ×
   lettergrootte × 0,58). Bij elk geval: elke outlet binnen de kring, geen twee outlets over elkaar, geen twee
   wolken over elkaar, het midden vrij, elke naam binnen het doek en niet over een andere naam, dezelfde invoer
   geeft dezelfde uitkomst. Nul schendingen.
2. **Echte nieuwsitems**, op 390 px en op desktop bekeken (schermfoto's erbij):

   | Event | Vorm |
   |---|---|
   | 11682 | 11 outlets, 5 wolken, 2 tegenspraken, één outlet zonder invalshoek (de schets) |
   | 11353 | 14 outlets, 4 wolken |
   | 12055 | 13 outlets, 3 wolken, één wolk van 7, drie outlets zonder invalshoek |
   | 12805 | 10 outlets, 3 wolken, één wolk van 6 |
   | 11525 | 5 outlets, 4 wolken, 3 tegenspraken |
   | 12841 | 7 outlets, 3 wolken, drie outlets zonder invalshoek |
   | 12851 | 4 outlets, 2 wolken van één outlet, twee outlets zonder invalshoek (de ondergrens) |
   | 12989 | 5 outlets, 1 wolk: geen kring, de ballonnen zoals nu |

   De vormen komen uit een ruwe telling van 2026-12-01; de app kan er een outlet naast zitten (`outletHomes`,
   geschatte outlets).

3. **Gedrag** (Playwright, `npm run test:e2e:explore`, 390 px): geen horizontaal scrollen; tik op een wolk toont
   zijn ballonnen en vervaagt de rest; tik op een nummer in een rij kiest de goede wolk en laat de ballon
   oplichten; "Gesprek" toont precies wat er nu staat.
4. `npm test`, `make lint` en een build groen. De dev-server van de eigenaar draait op :3000: bouw en E2E alleen
   met `NEXT_DIST_DIR=.next-test`. Niet committen zonder te vragen.

## Fase 2: de laag Stemmen (eerst meten, dan bouwen)

Waarom apart: de analyse hangt elke spreker aan één artikel. Een beeld van "wie komt waar aan het woord" op die
gegevens zet bijna elke stem bij één outlet, en dat klopt niet. Dat geldt ook voor de matrix die nu onder "Wie
praat?" staat (`VoicesMatrix` in `StemmenTab.tsx`).

1. **Een stap zonder AI die uit de artikelteksten leest wie waar aan het woord komt en wie alleen genoemd wordt**,
   zoals `event_places` de plekken leest. Eerst het patroon (citaat of bewering met een spreekwerkwoord: zegt,
   stelt, noemt, meldt, schrijft, vindt, waarschuwt, aldus, volgens; ook gesplitst, "kondigt … aan"), dan de naam.
   Een eerste ruwe regel had op 11682 13 van 15 cellen goed maar miste de meeste: gesplitste werkwoorden, namen
   die de naamherkenning niet heeft (VluchtelingenWerk, Sánchez, Reyntjens), en "zogenoemde" telde als "noemde".
2. **Drempel**: `scripts/measure_speakers.py`, twee blinde beoordelaars zoals bij de kaart
   (`scripts/measure_event_places.py`): 90 % of meer van de cellen "aan het woord" klopt. Hoeveel hij vindt, meet
   je tegen de bijlage hieronder en tegen een tweede nieuwsitem dat met de hand is nagelopen. Onder de drempel:
   niet bouwen, terug naar de eigenaar.
3. **Opslag**: een tabel `event_voices` (nieuwsitem, naam, outlet, aan het woord of genoemd), berekend in de
   exploration refresh na de entiteiten. Migratie 030 op beide databases, RLS aan, anon alleen lezen, in
   `PUBLISHED_TABLES`. Geen artikeltekst naar Supabase.
4. **Het beeld** (zoals de schets): knop "Stemmen" onder "Ook tonen". Een stem is een stip: bij één outlet aan de
   rand naast die outlet, bij meer outlets tussen de outlets die hem hebben; dicht = aan het woord, open = alleen
   genoemd. De outlets worden dan wel knoppen: tik op een outlet toont wie het aan het woord laat, tik op een stem
   trekt lijnen naar zijn outlets. Wie bij niemand aan het woord komt (de bestaande lege ballonnen, met hun
   nummer) staat dan buiten de kring. Op een telefoon hebben de meeste stippen geen naam tot je tikt.
5. **De matrix onder "Wie praat?"** leest daarna dezelfde tabel.

Niet gekozen: de kritische analyse vragen om per spreker alle outlets te noemen. Dat kost ruimte in een prompt die
al vol is (Story 14.44: met een blok erbij kromp de rest met een derde) en is niet na te rekenen.

## Later (elk met een eigen meting)

- **Outlets binnen het beeld verschuiven naar hoe hun tekst op elkaar lijkt.** De meting gaf 0,74 tot 0,76 voor
  de beste maat: genoeg om binnen een wolk of tussen buren iets te verschuiven, niet om te plaatsen. Eerst een
  blinde meting op paren outlets.
- **Buitenlandse outlets** als een buitenste boog, als er meer van bekend is dan de kop.

## Risico's

- **Twee wolken is weinig beeld.** Bijna de helft van het nieuws. De drempel van vier outlets en twee wolken
  houdt het dunste weg, en "Gesprek" blijft.
- **Outlets die na de analyse kwamen** staan in "Nog niet ingedeeld" tot de Insight Backfill de analyse opnieuw
  doet. In 27 van 57 items.
- **Lange namen van invalshoeken** maken de band boven en onder de kring hoog (tot vijf regels op een telefoon).
- **Veertien outlets op een telefoon** gaat alleen met logo's. Het logo van een onbekende outlet is een letter.
- **Wat de analyse fout heeft, staat ook in het beeld.** Van de zes ontbrekende stemmen van 11682 klopten er drie
  niet; de punten "ontbrekende context" zijn niet nagelopen.
- **Analyses van vóór 2026-11-18** hebben tot vijf of zes groepen. `GROUP_COLORS` heeft zeven kleuren.

## Bijlage: wie komt waar aan het woord in event 11682 (met de hand uit de 21 artikelen, 2026-12-01)

Aan het woord = een citaat, of wat iemand zegt met zijn naam erbij. Dezelfde gegevens staan als `VOICES` in de
schets.

| Stem | Aan het woord bij | Alleen genoemd bij |
|---|---|---|
| Tom Berendsen | NOS, NU.nl, AD, Het Parool, De Dagelijkse Standaard | De Telegraaf, de Volkskrant, Trouw, GeenStijl |
| Bart van den Brink | de Volkskrant, GeenStijl, Het Parool, De Dagelijkse Standaard | NOS, De Telegraaf, NU.nl, AD, Trouw |
| UNHCR | | NU.nl, AD, Het Parool, de Volkskrant, De Dagelijkse Standaard |
| IOM | | NU.nl, AD, Het Parool, de Volkskrant, De Dagelijkse Standaard |
| VluchtelingenWerk | RTL Nieuws, de Volkskrant | NU.nl, De Dagelijkse Standaard |
| 46 hulporganisaties | NU.nl, De Dagelijkse Standaard | |
| Amnesty International | Trouw | NOS |
| Tineke Strik | De Dagelijkse Standaard, Trouw | |
| Vincent Biruta | De Dagelijkse Standaard | de Volkskrant |
| Europese Commissie | De Dagelijkse Standaard | de Volkskrant |
| Anonieme ingewijden | AD, Het Parool | |
| Mette Frederiksen | | Trouw, De Dagelijkse Standaard |
| Paul Kagame | | de Volkskrant, AD |
| Human Rights Watch | de Volkskrant | |
| Freedom House | de Volkskrant | |
| Nicola Palmer | de Volkskrant | |
| Filip Reyntjens | de Volkskrant | |
| Olivier Nyirubugara | de Volkskrant | |
| Morten Bødskov | Trouw | |
| Christian Stocker | Trouw | |
| Gerhard Karner | Trouw | |
| Pedro Sánchez | De Dagelijkse Standaard | |
| Jeroen Lenaers | De Dagelijkse Standaard | |
| Henk Kamp | De Dagelijkse Standaard | |
| Clingendael | AD | |
| Ministerie van Asiel en Migratie | RTL Nieuws | |
| Mensenrechtenclubs (zonder naam) | De Telegraaf | |

Bij niemand aan het woord, en dat klopt met de teksten: de betrokken migranten en asielzoekers of hun advocaten,
Rwandese mensenrechtenorganisaties en oppositie, Kamerleden en de oppositie in Den Haag. De analyse noemde ook
UNHCR en IOM (die worden genoemd), de Spaanse regering (Sánchez komt aan het woord bij De Dagelijkse Standaard) en
juridische experts (Palmer komt aan het woord bij de Volkskrant).
