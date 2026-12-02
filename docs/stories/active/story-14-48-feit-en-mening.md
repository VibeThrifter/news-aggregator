# Story 14.48: Feit en mening (wat gebeurde er, en wie vindt wat)

Plan van 2026-12-02, niet gebouwd. Wat de eigenaar zelf zei staat hieronder met "eigenaar"; de rest zijn
aanbevelingen die hij kan omgooien. Pas als het live gaat, hoort deze story in `epic-14-een-beeld.md`.

## Doel

Eigenaar (2026-12-02), bij een detail uit een talkshow dat alleen onder "Klopt het?" stond: "ik wil een
pluriforme reconstructie uit alle bronnen hebben". Daarna: "dingen gepresenteerd als feiten en meningen apart
zien", "een reconstructie van de gebeurtenis vs de meningen erover", "dan worden de gepresenteerde feiten gebruikt
voor een reconstructie", en: "Misschien dat verschil feit en mening helemaal in de kern moet zitten van alles".

Dus: overal waar de app een uitspraak van een bron toont, zie je of die als feit is gebracht of een mening is.
De reconstructie van het nieuws is gebouwd uit wat bronnen als feit brengen, elk met zijn bronnen. De meningen
staan per persoon bij elkaar.

Eigenaar (2026-12-02, laat op de avond), over een zin onder "Wie vindt wat?" van item 11770: "Dit zinnetje vind
ik heel goed: Geopolitiek analist Frans-Paul van der Putten, verbonden aan Clingendael, ziet in Het Parool meer
verschillen dan overeenkoms met Jalta, omdat China, Rusland en de VS rivalen zijn zonder gemeenschappelijke
vijand." Waarom: "Je weet meten vanuit welke bias iemand een mening geeft en het is ook een mening wordt
duidelijk laten zien", "want mening is gescheiden van feiten in de samenvatting toch".

Dat is de maat voor elke mening die de app toont (mijn lezing van die zinnen): bij de naam staat wat iemand is
en waar die bij hoort, zodat je ziet van waaruit iemand spreekt, en de zin laat zien dat het een mening is. De
eigenaar gaf er geen opdracht bij. Wat het voor de bouw betekent staat bij stap 0 en fase 2.

Wat het niet is: de app zegt niet wat waar is. "Gebracht als feit" betekent dat een bron het zo brengt, niet dat
het klopt. Of het klopt, blijft de vraag van "Klopt het?".

## Wat er al is

| Plek | Wat er staat | Onderscheid feit en mening |
|---|---|---|
| Samenvatting | Sinds 2026-12-02 twee delen: de reconstructie, daarna "Wie vindt wat?" (punt 7 van `prompt_factual`) | Ja, in de tekst. Alleen de 29 items met een talkshow zijn zo geschreven; de rest volgt bij een nieuwe analyse |
| "Klopt het?" | Beweringen zonder bewijs (`unsubstantiated_claims`) | Elke bewering heeft al een label `presented_as` (feit, advies, mening, voorspelling). De app toont het als grijs regeltje "gebracht als feit" (`FindingDetail.tsx:458`) en doet er verder niets mee |
| Tijdlijn | Gebeurtenissen met hun bronnen (`timeline`) | Alleen feiten, gemiddeld 2,2 per item |
| Tegenspraak | Twee lezingen van hetzelfde (`contradictions`) | Alleen bij 7 % van de items |
| Sprekers | `authority_analysis`, per artikel | Geen. Wat iemand zegt en wat iemand vindt staan door elkaar |
| Talkshowstuk | Uitspraken met spreker en moment (`source_metadata.talkshow.quotes`) | Geen |
| Maatstaven (14.44, uit) | "Mening in de eigen stem" van een medium | Staat uit |

## Gemeten (2026-12-02, lokale database, alleen gelezen)

| Wat | Uitkomst | Betekenis voor de bouw |
|---|---|---|
| Analyses van de laatste 45 dagen (nieuwste per item) | 1.793 | |
| Beweringen onder "Klopt het?" | 8.474; gemiddeld 4,7 per item; 1.758 items hebben er minstens één | Het label staat er al, op bijna elk item |
| Verdeling van het label | feit 77 %, mening 12 %, voorspelling 8 %, advies 3 %; daarnaast 11 eigen schrijfwijzen ("mening/oordeel", "voorspelling/feit") | Het label moet genormaliseerd worden voor de app het gebruikt |
| Items met beide soorten | 1.135 van 1.758 (65 %); alleen "feit": 598; alleen iets anders: 25 | Een verdeling in twee groepen is bij twee op de drie items te zien |
| Klopt het label? Eigen steekproef, 47 beweringen, eerst zelf gelabeld zonder het label te zien (één beoordelaar, alleen de bewering gelezen, niet het artikel) | Vier soorten: 36 van 47 gelijk (77 %). Twee soorten (feit of niet): 41 van 47 (87 %); gewogen naar de echte verdeling ongeveer 92 %. Per label: feit 19 van 20, mening 11 van 13, voorspelling 5 van 8, advies 1 van 6 | Het onderscheid in tweeën is bruikbaar, dat in vieren niet. "Advies" betekent bij het model vaak "een deskundige zegt het" |
| Zes van de 29 nieuwe samenvattingen zin voor zin gelezen (12088, 12044, 11673, 11563, 12055, 13083) | Deel 1, ongeveer 115 zinnen: 1 mening (13083) en 2 eigen duidingen ("Opvallend is …"). Deel 2, ongeveer 63 zinnen: 7 brengen een nieuw feit (11 %), in 4 van de 6 | De reconstructie blijft schoon. Feiten lekken naar "Wie vindt wat?" |
| Zinnen over wat er niet staat, in dezelfde zes | In 3 van de 6: "Welke die zijn, wordt in het stuk niet uitgelegd", "komen in GeenStijl niet voor", "geeft geen eigen commentaar", en één keer de uitleg over ondertiteling uit `TALKSHOW_NOTE` overgeschreven (13083) | De telling van eerder vandaag ("geen van de 29") zocht alleen op "ontbreken" en "aangeleverde". Deze vormen zag ze niet |
| Lengte van de samenvatting in twee delen | Deel 1 gemiddeld 420 woorden, deel 2 gemiddeld 251; de langste ruim 1.000 | Langer dan vroeger; de eigenaar heeft er nog niets over gezegd |
| Sprekers per item (`authority_analysis`) | Gemiddeld 2,6; elke spreker hangt aan één artikel (meting Story 14.47) | Wie bij vijf outlets aan het woord komt, staat er één keer |
| Talkshowstukken | 44, gemiddeld 4,1 uitspraken, zonder soort | |
| Omvang van de kritische analyse | Gemiddeld 12.861 tekens over de vijf grootste velden | De maat voor "de rest krimpt niet" in de drempel van fase 2 |

De steekproeven staan in de bijlage. Ze zijn een eerste aanwijzing, geen drempel: één beoordelaar, kleine aantallen.

### Gemeten bij de zin van de eigenaar (2026-12-02, alleen gelezen)

Alle 29 samenvattingen in twee delen. Geteld zijn de mensen met een naam die onder "Wie vindt wat?" een mening
geven (7.300 woorden, één lezer), met wat er bij hun naam staat, waar die ook valt in de samenvatting. Niet
geteld: wie daar alleen met een achternaam staat (ongeveer 20, vooral politici uit de reconstructie),
organisaties en media, en gewone mensen (een moeder, fans, lezers).

| Wat | Uitkomst | Betekenis voor de bouw |
|---|---|---|
| Mensen met een naam | 83 | |
| Zoals de zin van de eigenaar: wat iemand is en waar die bij hoort (partij, organisatie, medium) | 45 (54 %) | De opdracht van nu levert die zin bij ruim de helft |
| Alleen de partij of de organisatie | 7: vijf Kamerleden met hun partij tussen haakjes (dat volstaat), en Jos Wienen (CDA) en Marlou Schrover van de Universiteit Leiden zonder functie | |
| Alleen een functie | 21: "sinoloog Dorien Emmers", "defensieanalist Patrick Bolder", "communicatie-expert Victor Vlam" | Je weet wat iemand is, niet van waaruit die spreekt |
| Alleen de naam | 10: Albert Verlinde, Kamran Ullah, Sylvana Simons, Thomas van Groningen (2 keer), Johan Derksen, Victor Vlam, Jan Slagter, Renze Klamer, Kees de Bever | Zeven van de tien zaten aan een talkshowtafel |
| De bron gaf meer dan de samenvatting overnam | 9 van de 33 bij wie iets ontbreekt, en nog 2 talkshowgasten buiten de telling (tabel in de bijlage) | De gegevens zijn er: een regel in punt 7 kan dit herstellen |
| De bron geeft zelf niet meer, op de plek waar ik keek | 19: bij 6 zegt het talkshowstuk alleen "gast" (Verlinde, Van Groningen, Derksen, Vlam), bij 6 geeft het een functie zonder organisatie, bij 7 geeft het artikel rond de naam alleen een functie | Een regel in de opdracht helpt hier niet. De app weet soms meer ("Wie is dit?", het propagandamodel); de samenvatting schrijft alleen wat de bronnen geven |
| Niet nagekeken | 5 | |
| Zonder naam | Ongeveer 31 keer "een gast", "een andere gast", "een beller" | Zo bedoeld (Story 14.46: een naam alleen als die gecontroleerd is). Van waaruit zij spreken is niet te zien |
| Talkshowgasten, geteld zonder AI (de rol in `source_metadata.talkshow.quotes` tegen de samenvatting, 150 tekens rond elke keer dat de achternaam valt) | 46 gasten met een naam; 10 hebben als rol alleen "gast" of "presentator". Van de 36 met een rol die iets zegt noemt de samenvatting er 34: bij 31 staat iets van de rol bij de naam, bij 3 niets (Elodie Verweij, Kamran Ullah, Sylvana Simons, alle drie Pauw & De Wit in 11353). Van de 17 rollen met een organisatie staat die er bij 11 | De maat om na een wijziging van punt 7 opnieuw te tellen |
| Is te zien dat het een mening is? | Bijna elke zin heeft een werkwoord van vinden (vindt, noemt, ziet, verwacht, waarschuwt, betwijfelt). Het lek zit aan de andere kant: feiten onder "Wie vindt wat?" (11 %, zie hierboven). In 11770 staat "Trump, die na de midterms een nederlaag leed" alleen daar | Stap 0 |
| Taal van het model | Zes fouten in de 7.300 woorden, zonder ernaar te zoeken: "overeenkoms" (in de zin van de eigenaar), "kopen" voor "koppen", "de Denk-Kamerlid", "fel kritiek", "linkse activisme", "draagt de toegenomen rechten". De eerste twee staan ook in het ruwe antwoord: het is Haiku, niet onze verwerking | Geen regel; hoort bij de keuze voor Haiku |
| Een naam verkeerd gelezen uit de beschrijving van de video | "Hubert Smeets van Raam" (11770). De beschrijving zegt "Hubert Smeets van Raam op Rusland"; de stap `talkshow` las "van Raam" als deel van de naam. Het staat zo in de kop van het stuk (artikel 113620), in de samenvatting en als naam onder "Wie is dit?" (`person:hubert-smeets-van-raam`) | Open in Story 14.46 |

## Beslissingen (aanbevelingen)

1. **Twee soorten, niet vier.** "Gebracht als feit" (iets gebeurde of is zo) en "mening of verwachting" (een
   oordeel, een verwijt, een verwachting, een advies). De grens is die van punt 7 van `prompt_factual`: wat een
   betrokkene met woorden deed (een eis, een ontkenning, een aankondiging, een besluit) is deel van de gebeurtenis.
   Daarnaast een vlag "met voorbehoud" voor wat de bron zelf onzeker brengt ("zou", "naar verluidt").
2. **Nooit "feit" zonder "gebracht als" of "volgens".** Een bewering van het Russische ministerie van Defensie
   is gebracht als feit en kan onwaar zijn. In de app staat "gebracht als feit" en wie het brengt, nooit "feiten"
   als kopje boven beweringen.
3. **In twee fasen.** Fase 1 laat zien wat er al is (het label onder "Klopt het?", de twee delen van de
   samenvatting), zonder AI en zonder migratie. Fase 2 maakt één lijst van uitspraken per nieuwsitem waar alles
   uit put. Dat is "de kern", en die komt er pas na een drempel.
4. **De lijst staat vóór de samenvatting in het antwoord van het model.** Bij de eventtoewijzing ging Haiku van
   24 naar 49 van 50 goed toen het eerst moest opschrijven wat het zag en dan pas oordelen (`VERDICT_FORMAT`).
   Hier hetzelfde: eerst de uitspraken met soort en bron, dan de samenvatting die daaruit volgt.
5. **Eerst proberen in de feitenanalyse, een eigen stap alleen als de rest krimpt.** In de analyse zelf kost het
   geen extra aanroep, alleen een langer antwoord. Story 14.44 liet zien dat een extra blok de rest met een derde
   kan laten krimpen; daarom een controle van dezelfde dag. Krimpt de rest meer dan 10 %, dan wordt het een eigen
   stap (`provider_statements`), en die kost één aanroep per analyse erbij.
6. **Het model labelt, regels controleren wat te controleren is.** Een bron-URL moet een artikel van het item
   zijn. Een naam bij een talkshow moet bij "Sprekers aan tafel" staan, anders "een gast". De soort zelf kan een
   regel niet controleren; daarvoor is de drempel.
7. **Oude analyses worden niet opnieuw gedaan.** Het nieuws staat op pauze om tokens te sparen. Nieuwe analyses
   krijgen de lijst; een item zonder lijst ziet eruit zoals nu.
8. **Eigen antwoorden van lezers krijgen geen soort.** Die blijven zoals ze zijn.
9. **Volgorde met Story 14.47 (De kring).** Fase 1 van de kring staat hier los van. De laag Stemmen (fase 2 van
   de kring) kan niet op de analyse van nu draaien, omdat een spreker aan één artikel hangt. De lijst van
   uitspraken geeft per spreker alle bronnen, dus fase 2 hier gaat vóór de laag Stemmen daar.
10. **Story 14.44 blijft uit.** De mening van een medium in de eigen stem komt in de lijst als een uitspraak van
    het medium zelf ("de Volkskrant, eigen tekst").

## Bouw

### Stap 0: afmaken wat op 2026-12-02 is gebouwd (een paar regels in de opdracht)

Geen nieuwe functie. De steekproef vond drie lekken in de samenvatting in twee delen, en de zin van de eigenaar
geeft een vierde punt:

- **Zinnen over wat er niet staat.** Punt 7 verbiedt "ontbreken" en "de aangeleverde teksten". Voeg de gevonden
  vormen toe als FOUT-voorbeelden: "wordt in het stuk niet uitgelegd", "komt bij … niet voor", "geeft geen eigen
  commentaar".
- **De uitleg over ondertiteling.** `TALKSHOW_NOTE` in `backend/app/llm/prompt_builder.py` krijgt één zin: deze
  uitleg is voor het model en komt niet in de samenvatting.
- **Een feit in "Wie vindt wat?".** Eén voorbeeld bij punt 7. FOUT: onder "Wie vindt wat?" voor het eerst
  vertellen dat de Russische ambassade een schermafdruk van het bericht plaatste. GOED: dat staat in de
  reconstructie, en onder "Wie vindt wat?" staat alleen wat de gast ervan vindt.
- **Wat iemand is en waar die bij hoort** (de maat van de eigenaar, zie Doel). Punt 7 vraagt per mening nu "wie
  het vindt, wat die persoon is, en waar het stond of klonk". Maak daarvan: bij de eerste keer dat de naam valt
  staat wat die persoon is en waar die bij hoort (de partij, de organisatie, het medium, of voor wie die werkte
  of adviseerde), zo volledig als de bron het geeft. Van een talkshowgast staat het bij "Sprekers aan tafel".
  Geeft geen bron het, dan alleen de naam: niets uit de eigen kennis van het model. De mening zelf krijgt een
  werkwoord van vinden (vindt, ziet, verwacht, noemt, betwijfelt), met de reden die de persoon erbij geeft (de
  reden is mijn toevoeging: de zin van de eigenaar heeft er een, "omdat …").
  - GOED: de zin van de eigenaar, met "overeenkomsten".
  - FOUT: "Kamran Ullah zegt bij Pauw & De Wit dat D66 en CDA de VVD hebben verraden", terwijl bij de sprekers
    aan tafel "hoofdredacteur van De Telegraaf" staat.
  - FOUT: "Hoogleraar Claes de Vreese zegt …", terwijl het artikel schrijft dat hij het kabinet bij de formatie
    adviseerde over regeren in minderheid.

Database (`llm_config.prompt_factual`) en `backend/app/llm/templates/factual_prompt.txt` blijven gelijk. De
backend draait niet: schrijven gaat met `get_llm_config_service().update_config("prompt_factual", template)` en
`invalidate_cache()`. Geen backslash-n in het JSON-schema van de opdracht.

Daarbij een telling zonder AI, `scripts/measure_summary_parts.py`: per samenvatting of het vaste kopje er staat,
de woorden per deel, en de zinnen die op een lijst van verboden vormen lijken. Die telling draait na elke
wijziging van punt 7. Ze telt te weinig (zie Gemeten), dus ze vervangt het lezen van een steekproef niet.
Ze telt ook per talkshowgast met een rol of die rol bij de naam staat (nu: iets van de rol bij 31 van 34, de
organisatie bij 11 van 17; zie Gemeten bij de zin van de eigenaar).

Het effect van stap 0 is pas te zien bij een nieuwe analyse. Vier items tonen het vierde punt: 11353 (Ullah,
Simons, Wienen, Verweij), 11770 (Schuwer, Emmers), 12301 (De Vreese, Wouters) en 11682 (Reyntjens, Bakker): tien
namen, met daarbij de lengte van beide delen tegen nu (niet korter dan 90 %). Een nieuwe analyse schrijft de
hele samenvatting opnieuw; de zin van de eigenaar in 11770 kan dan anders uitvallen.

### Fase 1: laten zien wat er al is (alleen frontend, geen AI, geen backend, geen migratie)

1. **`frontend/lib/explore/kind.ts`** (nieuw). `claimKind(presentedAs)` geeft `"feit"`, `"mening"` of `null`:
   begint het label met "feit" dan feit, is het leeg dan `null`, al het andere mening. "Voorspelling/feit" en
   de andere dubbele schrijfwijzen (11 van 8.474) tellen als mening: het voorzichtige label wint.
2. **"Klopt het?"** (`frontend/components/explore/map/FindingsTabs.tsx`, `frontend/lib/explore/findings.ts`).
   De beweringen in twee groepen, elk met een kopje in de stijl van de pagina: "Gebracht als feit, zonder bewijs"
   en "Meningen en verwachtingen". Een groep zonder beweringen is er niet. De nummers van de bevindingen
   veranderen niet.
3. **De kaart van een bewering** (`FindingDetail.tsx:458`). Bij een mening staat niet "geen bewijs" (een mening
   heeft geen bewijs nodig) maar wie het vindt en de vraag uit de analyse.
4. **Voorpagina** (`frontClaim` en `storyHook` in `frontend/lib/front-page.ts`). "Klopt het?" op de voorpagina
   neemt alleen een bewering die als feit is gebracht. Een mening "zonder bewijs" op de voorpagina is niet
   eerlijk. Is er geen, dan valt de kaart terug op het volgende deel van het verhaal, zoals nu.
5. **De samenvatting** (`frontend/components/explore/summary/FullStory.tsx`, `frontend/lib/explore/summary.ts`).
   Het deel onder het vaste kopje "Wie vindt wat?" wordt een eigen blok onder de reconstructie. Een samenvatting
   zonder dat kopje blijft zoals nu. "Samenvatting door AI." blijft staan.
6. **Sprekers** (`frontend/components/explore/map/PeopleCards.tsx:180`). Bij de beweringen van een spreker staat
   de soort.
7. **Tests.** Vitest voor `kind.ts`, voor de keuze op de voorpagina en voor het splitsen van de samenvatting.
   Bouwen alleen met `NEXT_DIST_DIR=.next-test`.

### Drempel, fase 1 (vóór de eigenaar het ziet)

- Twee blinde beoordelaars, 100 beweringen, getrokken naar de echte verdeling, elk met de zin uit het artikel
  erbij. Feit of niet: bij beide minstens 90 % gelijk aan het label.
- Haalt het label dat niet, dan blijft het een regeltje zoals nu en komt de verdeling in groepen pas met fase 2.
- Op 20 eventpagina's met de hand: beide groepen kloppen met wat er staat, geen lege groep, geen verschoven nummers.
- Een scherm van 390 px breed: de kopjes passen, er is geen schuifbalk.

### Fase 2: de lijst van uitspraken (eerst meten, dan bouwen)

**Wat het is.** De feitenanalyse geeft naast de samenvatting een lijst `uitspraken`, hoogstens 30 per item:

| Veld | Inhoud |
|---|---|
| `tekst` | Eén zin: wat er gezegd of gemeld wordt |
| `soort` | `feit` (gebracht als iets dat gebeurde of zo is) of `mening` (oordeel, verwijt, verwachting, advies) |
| `wie` | Wie het zegt of vindt, met wat die persoon is en waar die bij hoort (partij, organisatie, medium), zoals de bron het geeft. Het medium zelf als het in de eigen tekst staat |
| `bronnen` | De URL's van alle artikelen die het brengen |
| `voorbehoud` | Waar als de bron het zelf onzeker brengt ("zou") |
| `moment` | Bij een feit: wanneer het gebeurde, als een bron dat geeft |

**Backend.**
- `backend/app/llm/schemas.py`: klasse `InsightStatement`, veld `uitspraken` in `FactualPayload` en
  `InsightsPayload`, in het schema vóór `summary`.
- `backend/app/llm/templates/factual_prompt.txt` en `llm_config.prompt_factual`: de lijst met de grens van punt 7,
  en de regel dat de samenvatting niets vertelt wat niet in de lijst staat.
- `backend/app/llm/statements.py` (nieuw), aangeroepen waar `insight_service.py` de analyse opslaat: een bron die
  geen artikel van het item is gaat eruit, een uitspraak zonder bron ook, een naam bij een talkshow die niet bij
  de sprekers van het stuk staat wordt "een gast" (`_table_speakers` in `prompt_builder.py`), dubbele worden één.
  Wat eruit gaat wordt geteld in het log.
- Migratie 030: `llm_insights.statements jsonb`, op beide databases. `llm_insights` staat al in
  `PUBLISHED_TABLES`; de publisher laat een kolom weg die Supabase nog niet heeft.
- `scripts/measure_statements.py`, naar het voorbeeld van `scripts/measure_talkshows.py`: de analyses draaien
  zonder iets op te slaan, een steekproef trekken voor de beoordelaars, en de uitkomst tellen.

**Drempel, fase 2 (vóór er iets op de website komt).** Twaalf nieuwsitems met vier of meer Nederlandse outlets,
waarvan vier met een talkshow, twee uit misdaad of rechtbank en twee met een column of opinieblog. Van elk de
feitenanalyse met de nieuwe opdracht en, op dezelfde dag, met de opdracht van nu als controle: 24 aanroepen op
Haiku. Kijk eerst bij `/admin/pause` en meld het aan de andere sessies.

| Wat | Hoe gemeten | Drempel |
|---|---|---|
| De soort klopt | Twee blinde beoordelaars, elke uitspraak met de zin uit de bron | Bij beide minstens 90 % |
| De bron zegt het echt | Dezelfde beoordelaars | Minstens 95 % |
| `wie` klopt | Dezelfde beoordelaars | Minstens 95 %, en geen enkele beschuldiging op een verkeerde naam |
| Details van één bron staan erin | Met de hand een lijst voor drie items (begin: het telefoontje naar Denk in 11353 en de bijlage van Story 14.47 voor 11682) | Minstens 80 % teruggevonden |
| De rest krimpt niet | Lengte van samenvatting, tijdlijn en invalshoeken tegen de controle | Minstens 90 % van de controle |
| De samenvatting volgt de lijst | Zinnen in deel 2 die een feit brengen dat niet in de lijst staat | Minder dan 5 % (nu 11 %) |

Haalt de lijst de soort of de bron niet, dan stopt fase 2 en blijft fase 1 staan. Krimpt alleen de rest, dan
dezelfde meting met de lijst als eigen stap.

**Op de website (na de drempel, eerst een schets voor de eigenaar).** Waar de lijst zichtbaar wordt, is een
keuze die de eigenaar moet zien voor ze gebouwd wordt, net als bij de kring. Het voorstel om mee te beginnen:

- **De reconstructie met haar bronnen.** Onder deel 1 van de samenvatting een uitklapbare lijst: elk feit met
  de logo's van de bronnen die het brengen. "Bij 6 bronnen", "alleen Het Parool", "met voorbehoud". Dit is de
  pluriforme reconstructie in één blik: wat iedereen meldt en wat maar één bron heeft.
- **"Wie vindt wat?" per persoon.** De meningen gegroepeerd op wie ze heeft, met wat die persoon is, waar die bij
  hoort en waar het stond of klonk (de zin van de eigenaar als voorbeeld, zie Doel).
- **Sprekers.** In "Wie zegt wat?" en op de kaart van een spreker staat wat iemand als feit brengt apart van
  wat iemand vindt, over alle outlets heen. Dit zijn ook de gegevens voor de laag Stemmen van Story 14.47.
- **Tijdlijn.** Een feit met een moment staat op zijn moment.
- **Talkshowstuk.** De opdracht van de stap `talkshow` vraagt per uitspraak de soort erbij; dat geldt voor nieuwe
  stukken en kost geen extra aanroep. De 44 bestaande stukken blijven zoals ze zijn.

## Kosten in AI-aanroepen

| Onderdeel | Aanroepen |
|---|---|
| Stap 0 | Geen. Het effect is pas te zien bij de eerstvolgende analyse |
| Stap 0, het effect zien | Vier analyses op Haiku (11353, 11770, 12301, 11682) |
| Fase 1, in gebruik | Geen |
| Fase 1, drempel | Twee beoordelaars over 100 beweringen: ongeveer 8 |
| Fase 2, drempel | 24 feitenanalyses op Haiku (2 tot 8 minuten elk) en twee beoordelaars |
| Fase 2, in gebruik | In de feitenanalyse: geen extra aanroep, wel een langer antwoord (geschat 1.500 tot 2.000 tokens per analyse). Als eigen stap: één aanroep per analyse erbij |
| Oude analyses | Geen |

## Risico's

- **"Gebracht als feit" wordt gelezen als "waar".** Daarom beslissing 2, en altijd wie het brengt erbij.
- **De rest van de analyse krimpt** (Story 14.44). Daarom de controle van dezelfde dag en de uitweg naar een
  eigen stap.
- **Dezelfde gebeurtenis, anders verwoord.** Of twee outlets hetzelfde melden, beslist het model. Een fout
  daarin geeft een verkeerd aantal bronnen bij een feit. De beoordelaars meten dit met "de bron zegt het echt".
- **Grensgevallen.** Een raming van een instituut is een verwachting en staat dus bij "mening of verwachting";
  dat kan een lezer vreemd vinden. Een stelling van een partij in een conflict is gebracht als feit, door die
  partij. De naam van de groep ("Meningen en verwachtingen") en het veld `wie` moeten dit dragen.
- **Namen uit ondertiteling.** Een talkshowstuk kan een verkeerd verstane naam bevatten ("Kuzu Mans"). De lijst
  krijgt dezelfde controle als de samenvatting; het stuk zelf heeft die controle nog niet (open in Story 14.46).
- **Langere samenvattingen.** Twee delen maken de tekst langer. Wordt de lijst zichtbaar, dan kan de tekst
  korter; dat is een keuze van de eigenaar.

## Wat de eigenaar beslist

1. Stap 0 nu doen (een paar regels in de opdracht, geen aanroepen), met de regel uit de zin van 2026-12-02 erbij?
2. Fase 1 bouwen (met Opus), met de drempel van 100 beweringen ervoor?
3. Twee soorten in plaats van vier (beslissing 1)?
4. De drempel van fase 2 draaien terwijl het nieuws op pauze staat (24 aanroepen op Haiku)?
5. De volgorde met de kring: fase 1 van de kring los, de laag Stemmen na fase 2 hier (beslissing 9)?
6. Talkshowgasten die in het stuk alleen "gast" heten (25 van de 123 uitspraken met een naam): een vaste gast
   krijgt zijn rol uit `talkshows.yaml` (Story 14.46)? Niet gemeten of dat haalbaar is.
7. Item 11770 met de hand herstellen: "overeenkomsten", "koppen" en de naam Hubert Smeets (kop van het stuk,
   samenvatting, de naam onder "Wie is dit?")?

## Bijlage: de steekproeven van 2026-12-02

**Beweringen (47).** Getrokken per label (20 feit, 13 mening, 8 voorspelling, 6 advies), dus niet naar de echte
verdeling. Waar mijn label afweek van dat van de analyse:

| Item | Bewering (begin) | Analyse | Mijn lezing |
|---|---|---|---|
| 11731 | "Het budget van structureel honderd miljoen extra … is volgens critici niet genoeg" | advies | mening |
| 12417 | "Dus eerst de koers op de klimaattop. De rekening … komt later wel" | voorspelling | mening |
| 10499 | "Volgens het Spaanse hof wordt … de band tussen het koningshuis en de strijdkrachten onderstreept" | advies | mening |
| 12658 | "… is duidelijk dat deze oproep aan dovemansoren is gericht" | feit | mening |
| 11738 | "De gemeente wil zo snel mogelijk beginnen met de bouw van seniorenwoningen" | voorspelling | feit |
| 12809 | "Lukt het cybercriminelen toch, dan kan dat leiden tot een volledige overname" | advies | verwachting |
| 10716 | "… is de toegang voor de criminelen vaak snel weer te blokkeren" | advies | feit |
| 11053 | "Y. wordt gezien als een van de hoofdrolspelers in het conflict" | mening | feit |
| 11265 | "Zelenskyy claims Starlink blocked Ukraine's defenses" | mening | feit |
| 11959 | "Met een B2-visum mag je niet aan het werk, ook niet als influencer" | advies | feit |
| 12662 | "Iedere extra tekening … vergroot de politieke druk om door te gaan" | voorspelling | mening |

Er waren 48 beweringen getrokken. Eén (10969, een uitspraak van Miley Cyrus met het label mening) liet ik weg:
uit de zin alleen was niet op te maken wat ze beweert.

**Wat de bron gaf en de samenvatting wegliet (11).** Bij de zin van de eigenaar. De rol van een talkshowgast
komt uit `source_metadata.talkshow.quotes` (de analyse krijgt hem bij "Sprekers aan tafel"); bij een artikel is
gekeken rond de eerste keer dat de naam valt. De laatste twee staan buiten de telling van 83.

| Item | In de samenvatting | In de bron |
|---|---|---|
| 11353 | "Kamran Ullah zegt bij Pauw & De Wit …" | Talkshowstuk: hoofdredacteur van De Telegraaf |
| 11353 | "Sylvana Simons vindt …" | Talkshowstuk: voormalig BIJ1-partijleider |
| 11353 | "Jos Wienen (CDA)" | Talkshowstuk: burgemeester van Haarlem (CDA) |
| 11682 | "Rwanda-deskundige Filip Reyntjens" | de Volkskrant: Rwanda-kenner en emeritus hoogleraar Recht en Politiek aan de Universiteit van Antwerpen |
| 11770 | "Sinoloog Dorien Emmers" | Talkshowstuk: sinoloog bij KU Leuven |
| 11770 | "Oud-ambassadeur Henne Schuwer" | Talkshowstuk: voormalig ambassadeur in de VS en lid van de Adviesraad Internationale Vraagstukken |
| 12161 | "Marlou Schrover van de Universiteit Leiden" | NieuwRechts: emeritus hoogleraar Marlou Schrover van de Universiteit Leiden |
| 12301 | "Politicoloog Julia Wouters" | RTL Nieuws: politicoloog en oud-spindoctor |
| 12301 | "Hoogleraar Claes de Vreese" | NOS: adviseerde het kabinet bij de formatie over regeren in minderheid; hoogleraar politieke communicatie |
| 11682 | "correspondent Alexander Bakker vanuit Wenen" | Talkshowstuk: EU-correspondent van De Telegraaf |
| 11353 | "Volgens Elodie Verweij in Pauw & De Wit …" | Talkshowstuk: politiek verslaggever van het AD |

**Samenvattingen (6).** Wat op de verkeerde plek stond:

| Item | In de reconstructie | Onder "Wie vindt wat?" | Zinnen over wat er niet staat |
|---|---|---|---|
| 12088 | "Opvallend is de rol van …" (eigen duiding) | De schermafdruk van de Russische ambassade; de brug is na 2014 aangelegd | |
| 12044 | | Box 3 is met rechts aangenomen; de communicatie zou vrijdag zijn misgegaan | "Welke die zijn, wordt in het stuk niet uitgelegd"; "komen in GeenStijl niet voor" |
| 11673 | | De vakbond over werkdruk; de reden van vertrek | "Die toon is satirisch en geeft geen feitelijk oordeel van het medium weer" |
| 11563 | "Dat is de context waarin de Amerikaanse autoriteiten de zaak plaatsen" (eigen duiding) | Het beleid van Biden dat is teruggedraaid | |
| 12055 | | | |
| 13083 | De beller "vindt dat je ook met een dictator moet praten" | | De uitleg over ondertiteling uit `TALKSHOW_NOTE`; "geeft geen eigen commentaar op de top" |
