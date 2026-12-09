# Story 14.50: Op X (wat op X staat en in geen artikel)

Plan van 2026-12-06. De eigenaar besliste over het doel en over de soorten (gemerkt met "eigenaar"); de rest
zijn aanbevelingen die hij kan omgooien. Stand 2026-12-07: een bericht van X of Bluesky is een kleine bron
van een nieuwsitem (opslag, analyse, website; zie "Gebouwd" onderaan, dat de beslissingen 5 tot en met 8
vervangt) en vijf voorbeelden staan bij hun item. Het automatisch zoeken is niet gebouwd: de proef haalde
de drempel niet. Pas als het live gaat, hoort deze story in `epic-14-een-beeld.md`.

## Doel

Bij een nieuwsitem zoekt de app op X naar wat daar staat en in geen artikel: een stem die geen outlet aan het
woord laat, een feit of stuk dat ontbreekt, een onderbouwde weerspreking, en wat een officiële instantie zelf
meldt. Wat de toets doorstaat wordt een bron van het item, zoals een talkshow dat is: in "Wie zegt wat?", in
de Tijdlijn en in de analyse.

Eigenaar (2026-12-06): "ik wil dat bij events ook op twitter wordt gezocht naar relevante info en tweets over
het onderwerp en die als bronnen verwerken en behandelen". Niet de tweets van wie al in de artikelen staat:
"die hebben we dus al en zijn al meegenomen door de artikelen.. ik wil juist andere inzichten vinden", "of
officiële bronnen".

## Gemeten (2026-12-06)

| Wat | Uitkomst | Betekenis voor de bouw |
|---|---|---|
| Artikelen die naar een tweet linken (`source_metadata.links`, Nederlandse artikelen, 30 dagen) | 30 van 2.943 (1 %); 27 schrijven "… op X" zonder link | De artikelen brengen X bijna niet mee. Er moet gezocht worden |
| X API | Sinds februari 2026 betalen per gelezen tweet, tegoed vooraf; het tarief staat alleen in de console. Zoekt op trefwoorden | Vrij zoeken op een onderwerp geeft ruis waar per tweet voor betaald wordt. Niet de route |
| Grok API, tool `x_search` | Zoekt op betekenis in X. $5 per 1.000 teruggegeven tweets plus tokens (docs.x.ai). Parameters: `from_date`, `to_date` (JJJJ-MM-DD), `allowed_x_handles` / `excluded_x_handles` (elk hoogstens 20, niet samen) | De route. Niet getest: er is geen sleutel. Hoe de tweets terugkomen (links in het antwoord of als citaties) en welk model het goedkoopst is, zoekt fase 0 uit |
| Een tweet lezen zonder sleutel: `https://cdn.syndication.twimg.com/tweet-result?id=<id>&token=a` | Geeft tekst, schrijver (naam, account), tijd, taal, of het een antwoord is, links en beeld, aantal likes. Getest op een tweet van 2026-11-17 | Hiermee controleert de app elke tweet zelf. Het is de dienst achter ingesloten tweets, niet gedocumenteerd: valt hij weg, dan vervalt de tweet (nooit de tekst van Grok overnemen) |
| `publish.twitter.com/oembed` | Gaf voor drie tweets een leeg antwoord | Niet gebruiken |
| Gratis routes, getest | De tijdlijn van een X-account zonder sleutel (`syndication.twitter.com/srv/timeline-profile/…`) geeft oude tweets (2011, 2018, 2021), geen nieuwe: onbruikbaar. Bluesky zoekt gratis en zonder sleutel (`api.bsky.app/xrpc/app.bsky.feed.searchPosts?q=…&lang=nl`; `public.api.bsky.app` weigert). De Mastodon-server van de overheid (`social.overheid.nl/api/v1/timelines/public?local=true`) is gratis en heeft alleen officiële accounts | Voor X zelf is er geen gratis route. Bluesky en social.overheid.nl kunnen er gratis naast, met dezelfde toets (beslissing 12) |
| Kosten (eigenaar 2026-12-06) | "5 euro per 1000 tweets kan opzich nog wel" | Grok blijft de route. De proef kost ongeveer $1,50 (29 items × 10 tweets) plus tokens |
| Stand van het nieuws | Pauze sinds 2026-11-19; 29 items hebben de nieuwe samenvatting | Fase 0 meet op die items, met `from_date`/`to_date` rond hun datum, zonder de backend te starten |

## Beslissingen

1. **Wat telt (eigenaar).** Een tweet telt alleen als hij iets brengt dat geen artikel van het item heeft.
   Het doel is pluriformiteit (eigenaar 2026-12-06: "het zou mooi zijn om tweets te vinden die de
   pluriformiteit verbreden"), in een van vijf soorten:
   - `invalshoek`: een kijk op het nieuws die bij geen outlet staat (een ander belang, een andere groep, een
     ander land, een andere uitleg of kritiek), met een argument erbij. Dezelfde mening in andere woorden is
     geen nieuwe invalshoek. Zo'n tweet hoort in "Wie vindt wat?" en bij de invalshoeken, nooit in de
     reconstructie;
   - `stem`: een betrokkene, ooggetuige, deskundige of organisatie die geen outlet aan het woord laat;
   - `feit`: een document, beeld, cijfer of detail van het verloop;
   - `weerspreking`: iemand spreekt met naam en onderbouwing een bewering uit de artikelen tegen;
   - `officieel`: wat een instantie zelf meldt (politie-eenheid, veiligheidsregio, gemeente, burgemeester,
     ministerie, OM, rechtbank).

   Af valt: wie al spreker is in de artikelen (behalve `officieel`, als de tweet zelf iets nieuws geeft), een
   tweet die een artikel doorstuurt, een mening zonder inhoud, een retweet, een account van een outlet of van
   een journalist die naar het eigen artikel linkt.

2. **Zoeken doet Grok, de tekst en het oordeel niet.** Drie stappen:
   - Zoeken: één aanroep per item met `x_search`. Grok krijgt de titel, de reconstructie, de sprekers en de
     outlets die er al zijn, en geeft hoogstens 10 tweets terug met link, soort en één zin waarom.
   - Controleren, zonder AI: de app haalt elke tweet zelf op (zie Gemeten). Tekst, schrijver en tijd komen
     daar vandaan. Een tweet die niet bestaat, buiten het venster valt (24 uur vóór het eerste artikel tot nu)
     of onder "af valt" hoort, vervalt.
   - Oordelen: het eigen model (stap `x_match`, `llm_config.provider_x_match`, anders dat van de
     eventtoewijzing) krijgt de samenvatting en de tekst van de tweet: is dit hetzelfde nieuws, en wat staat
     hier dat in geen artikel staat? Eerst één zin wat het ziet, dan het oordeel (`VERDICT_FORMAT`, de les van
     2026-11-18). "Niets nieuws" = weg.

3. **Wie is de schrijver.** Een functie ("burgemeester van …") schrijft de app alleen als het account
   aantoonbaar van die persoon of instantie is: het staat in Wikidata (eigenschap P2002) of in
   `backend/app/data/x_accounts.yaml`. Dat bestand houdt de officiële accounts (gebouwd met
   `scripts/build_x_accounts.py` uit Wikidata voor de afzenders van `release_sites.py`, politie-eenheden,
   veiligheidsregio's, gemeenten en ministeries; met de hand aan te vullen). Een blauw vinkje bewijst niets.
   Elk ander account staat er met de naam die het zelf geeft en "@account op X", zonder functie.

4. **Anonieme accounts.** Een account zonder herkenbare naam telt alleen met een stuk of beeld dat zelf te
   controleren is (soort `feit`). Een bewering over een persoon van een anoniem account wordt nooit bron.
   De eigenaar kan dit omgooien; hij heeft er nog niets over gezegd.

5. **Een tweet is een bron zoals een talkshow.** Een artikel met `source_metadata.tweet` (id, account, naam,
   tijd, tekst, soort, wat het toevoegt, officieel ja/nee, links), `url` = de tweet, bij één bron "X". Geen
   embedding; centroid, clustering en `last_updated_at` blijven. Een tweet start nooit een item en nooit een
   analyse. De tekst is kort en wordt opgeslagen en gepubliceerd; beeld niet, alleen de link (opslagregel).

6. **"X" telt nergens als outlet mee.** Niet als hoofdbron, niet in het aantal Nederlandse outlets (voorpagina,
   keuze van de lead), niet in `outlet_patterns`, `event_coverage`, Zelfde tekst, de kaart en de
   invalshoeken. Eén clausule zoals `not_talkshow_clause` (`backend/app/services/talkshow_flags.py`); de
   bouwer zoekt elke plek waar die staat en elke telling van outlets na.

7. **In de analyse.** Schakelaar `x_reanalyse` in `llm_config` (Beheer, zoals `talkshow_reanalyse`), uit tot
   de drempel gehaald is. Aan: de analyse leest hoogstens 5 tweets van het item, met `TWEET_NOTE` in
   `prompt_builder.py`: een tweet is een uitspraak van die persoon op X, geen feit; in de reconstructie met
   "volgens … op X" en "zou"; een officieel account is de lezing van de afzender (zoals `RELEASE_NOTE`);
   iets is niet meer "ontbrekend" als een tweet het geeft, maar de samenvatting zegt dat alleen X het heeft.
   De databaseprompt en de templates blijven gelijk (zie CLAUDE.md, "LLM Prompts Updaten").

8. **Op de website.** In "Wie zegt wat?" één bron "X" met de schrijvers als sprekers; in het artikelpaneel de
   tweet woordelijk, met schrijver, tijd, soort en een link. In de Tijdlijn op zijn tijd. Geen ingesloten
   tweet: geen scripts van X in de browser van de lezer. Erbij: "Gevonden met AI op X" (AI Act, zie
   `ai-disclosure`). Een regel in `SOURCE_LOGOS` (`frontend/lib/format.ts`).

9. **Wanneer en hoeveel.** Taak "X Sources", elke 15 minuten, in `PAUSED_JOB_IDS`. Een item wordt één keer
   gezocht: het heeft een analyse, een artikel van een hoofdbron, minstens 3 Nederlandse outlets en is 2 tot
   24 uur oud (X heeft tijd nodig; klein nieuws levert naar verwachting niets, fase 0 meet dat). Hoogstens
   `X_SOURCES_DAILY_ITEMS` (30) items per dag en 10 tweets per item: hoogstens 300 tweets = $1,50 per dag,
   plus tokens. `X_SOURCES_ENABLED=false` tot de drempel. Elke aanroep staat in "AI-gebruik" met zijn kosten.

10. **Verwijderde tweets.** Eén keer per dag (in Event Maintenance) leest de app de tweets van actieve items
    opnieuw. Is er een weg, dan gaat de tekst weg en blijft staan dat de schrijver hem verwijderde.

11. **Privépersonen.** Namen uit tweets gaan niet naar "Wie is dit?" (Entity Research), tenzij Wikidata het
    account kent. Geen profielfoto's.

12. **Bluesky en social.overheid.nl erbij, gratis.** Fase 0 zoekt dezelfde items ook op Bluesky (trefwoorden
    uit de titel, Nederlands, zelfde venster) en leest de berichten van social.overheid.nl van die dagen. Ze
    gaan door dezelfde controle en hetzelfde oordeel (stap 2 en 3 van beslissing 2; de tekst komt uit hun
    eigen API) en worden apart geteld. Leveren ze iets op, dan worden het bronnen "Bluesky" en "Mastodon"
    naast "X", met dezelfde regels. Leveren ze niets op, dan vervallen ze.

## Fase 0: de proef (beslist of de rest gebouwd wordt)

`scripts/measure_x_sources.py`, zonder backend: leest de 29 items met de nieuwe samenvatting uit de lokale
database, doet de drie stappen van beslissing 2 en schrijft een blad voor twee blinde beoordelaars (zoals
`scripts/measure_talkshows.py`). Nodig: `XAI_API_KEY` in `.env` (console.x.ai, $10 tegoed is genoeg).

Per behouden tweet beoordelen: gaat hij over dit nieuws, staat wat hij toevoegt echt in geen artikel, klopt
de soort. Per soort apart tellen. Ook tellen: hoeveel links van Grok niet bestaan, en wat een item kost.

Drempel:
- minstens 90 % van de behouden tweets hoort bij het nieuws en voegt toe wat erbij staat;
- geen tweet met een functie die het account niet bewijst;
- minstens één behouden tweet bij 30 % van de items met 3 of meer outlets. Lager: niet bouwen, of alleen de
  soort die wel iets oplevert (waarschijnlijk `officieel`, dat ook zonder Grok kan: de accounts uit
  `x_accounts.yaml` met `allowed_x_handles`).

## Bouw (na een gehaalde drempel)

1. `backend/app/llm/xai_search.py`: de aanroep achter `providers.py` (`llm_config.provider_x_search`:
   `grok-x[:model]`), gebruik naar `llm_usage`. `XAI_API_KEY`, `X_SOURCES_*` in `config.py` en `.env.example`.
2. `backend/app/services/x_sources.py`: kiezen, zoeken, controleren, oordelen, opslaan. Het lezen van een
   tweet in een eigen functie met tests op opgeslagen antwoorden.
3. Migratie 031, alleen lokaal: `x_searches` (item, tijd, gevraagd, teruggekregen, behouden, kosten) en de
   afgewezen tweets met reden (voor de meting; na 30 dagen weg). Een bronrij "X" in `news_sources`.
4. De clausule van beslissing 6 op elke plek.
5. Taak in `scheduler.py` (`PAUSED_JOB_IDS`), trigger
   `POST /admin/trigger/x-sources?dry_run=true&limit=5` en `/x-sources/{event_id}`.
6. `TWEET_NOTE` en de schakelaar `x_reanalyse`; een item met een nieuwe tweet gaat de weg van "een outlet die
   later bijkwam" (Insight Backfill).
7. Frontend: `Speaker.onX`, het artikelpaneel, de Tijdlijn, het logo, de schakelaar in Beheer.
8. `scripts/build_x_accounts.py` en `x_accounts.yaml`.
9. De dagelijkse controle op verwijderde tweets.
10. Meten op lopend nieuws met `dry_run`, dan aan. CLAUDE.md en `epic-14-een-beeld.md` bijwerken.

## Risico's

- **Grok kiest.** Wat Grok niet teruggeeft, ziet de app niet, en X' eigen model weegt mogelijk niet neutraal.
  De website zegt daarom dat dit gevonden is, niet dat dit is wat X ervan vindt; nooit aantallen of "X
  reageert".
- **Een onjuiste bewering als bron.** De toets is "nieuw en over dit nieuws", niet "waar". Daarom nooit als
  feit in de reconstructie, altijd met de schrijver, en anoniem alleen met een stuk.
- **De leesdienst is niet gedocumenteerd.** Valt hij weg, dan staat de taak stil en logt hij
  `x_sources_reader_down`; er komt niets ongecontroleerd binnen.
- **Geld.** De eerste betaalde dienst sinds DeepSeek. Het dagplafond is hard; een leeg tegoed stopt de taak
  en raakt niets anders.

## Open voor de eigenaar

- De xAI-sleutel (nodig voor fase 0).
- Anonieme accounts: de regel van beslissing 4, of ruimer.

## Proef (2026-12-06, eerste ronde)

`scripts/measure_x_sources.py` op 21 verschillende nieuwsitems van 10–19 november, Grok `grok-4.3`, oordeel door
Haiku. Uitkomsten in `data/x-pilot/` (niet in git). Nog niet blind beoordeeld: de oordelen hieronder zijn van
de bouwer zelf.

| Wat | Uitkomst |
|---|---|
| Kosten | $2,23 voor 20 items: $0,05–0,17 per item, gemiddeld $0,11. xAI rekent elke tweet die Grok ophaalt (7–30 per item), niet wat hij teruggeeft. Met de tests erbij $3,25 uitgegeven |
| Links van Grok | 35, allemaal bestaande tweets (0 verzonnen) |
| Grok kiest zelf | Bij 14 van de 21 items haalde hij tweets op en gaf er geen door, ook na een ruimere opdracht |
| Behouden (toets op nieuw feit of bredere pluriformiteit) | 13 berichten bij 8 van de 21 items: X 8 (4 invalshoek, 2 stem, 1 feit, 1 weerspreking), Bluesky 5 |
| Naar grootte | Items met 5 of meer outlets: 5 van de 9 hadden iets. Kleiner: 3 van de 12, waarvan één (sport) alleen fout |
| Kwaliteit van het oordeel | Ongeveer 8 van de 13 verdedigbaar (X 6 van 8, Bluesky 2 van 5). Fout: een nieuwsbot, een latere ontwikkeling als "feit", een navertelling van een anoniem account, en twee keer las Haiku de schrijver of het land verkeerd (Bas Paternotte als D66-Kamerlid; een Belgische politica over België gelezen als over Nederland). Ver onder de drempel van 90 % |
| Wisselend oordeel | Een tweet van een Fins Europarlementariër over de Rwanda-hub bleef in de ene ronde en viel af in de volgende |
| Eigen model met zoeken op het web | Geen enkele tweet (zoekmachines geven geen x.com), wel ngo-verklaringen en een buitenlandse site over hetzelfde nieuws |

Stand: de techniek werkt en bij groot politiek nieuws staat er iets op X dat het beeld verbreedt. De drempel
is niet gehaald: het oordeel is te los en Grok gooit weg waar voor betaald is. Volgende ronde: de variant
`--wide` (Grok geeft alles door, twee zoekopdrachten), een strengere toets (geen bots, geen latere
ontwikkeling, geen navertelling; wie de schrijver is niet raden) en alleen items met 5 of meer outlets.

## Gebouwd (2026-12-06/07)

Na de proef vroeg de eigenaar geen tweede ronde ("ik wil gewoon een paar goeie voorbeelden en zien hoe ze
in de events passen") maar: "Bouw het in.. behandel het als bron", "misschien iets kleinere bron … als de
kranten", "ook in de visualisatie gesprek iets kleiner maken". Dat is gebouwd; het zoeken niet.

**Wat een bericht is.** Een bericht van X of Bluesky is een rij in `event_documents` (bron `x` of
`bluesky`, `doc_type` "Bericht op X", `location` de naam van het account, `details.post`: account, tekst,
wat het account over zichzelf schrijft, volgers, het bericht waarop het reageert, soort, wie het vond). Dus
geen artikel, anders dan beslissing 5 zei: een bericht telt nergens als outlet of in een aantal artikelen
(voorpagina, hoofdbronnen, dekking, zelfde tekst, kaart, latere outlet) zonder dat daar iets voor hoeft te
veranderen, en dat is wat "kleinere bron" vraagt. Geen migratie: de tabel bestaat, is gepubliceerd en heeft
RLS. De taak Achtergrondstukken laat deze rijen staan (`OTHER_JOB_SOURCES`).

**Lezen.** `backend/app/services/social_posts.py` leest elk bericht zelf van zijn adres: X via het
embed-adres zonder sleutel (van een lang bericht alleen het begin), de rest van een lang bericht en de
profieltekst via FxTwitter (alleen als die tekst begint zoals die van X zelf, anders blijft het bericht
"ingekort"), Bluesky via de publieke API. Geen zoekopdracht, geen LLM. Erbij zetten:
`scripts/add_post.py add --event … --url … [--publish]` (werkt zonder backend) of
`POST /admin/trigger/event-post/{event_id}?url=…`; weghalen met `remove` of `DELETE` op hetzelfde adres.

**In de analyse.** Onder de artikelen en de persberichten staan hoogstens vijf berichten, elk tot 1.500
tekens, met `POST_NOTE` (`backend/app/llm/prompt_builder.py`, in de code, niet in `llm_config`): geen
artikel en geen medium, niet in invalshoeken, tijdlijn, tegenstrijdigheden of de kritische analyse; alleen
in de samenvatting, een mening onder "Wie vindt wat?" en een feit in de reconstructie met voorbehoud. Wat
de schrijver is, komt alleen uit de profieltekst ("die zich politicoloog noemt"), anders "het account …
op X". Geen schakelaar: zonder berichten verandert de prompt niet.

**Op de website.** In "Wie zegt wat?" (weergave Gesprek) staat een bericht in de invalshoek waarvan het
de kijk deelt, als lage ballon in kleine letter onder de outlets van die invalshoek (naam, begin van de
tekst). Brengt het een kijk die geen outlet heeft, dan krijgt die kijk een eigen groep met als naam die
kijk ("Kritiek op Zembla: feiten en beweringen door elkaar"), na de invalshoeken van de outlets. Het platform
is geen invalshoek (eigenaar 2026-12-07: "'op x' is geen viewpoint", "in gesprek"): een groep "Op X" is er
niet meer. Een bericht zonder indeling staat onder "Nog niet ingedeeld"; met één groep per bron (één
Nederlandse outlet) is een bericht een bron van zichzelf met de naam van de schrijver. Een tik opent het
hele bericht met waarop het reageert, wat het account over zichzelf zegt, de link en "Gevonden met AI."
Onder "Wie praat?" een kaart met de berichten na de outlets, in de Tijdlijn een rij op het uur van het
bericht ("Bericht op X · SGP"), onder "Alle bronnen en artikelen" een lijst en het aantal ("1 bericht op
X"). De tekst staat er zoals hij geschreven is, zonder ingesloten scripts van X.
`frontend/lib/explore/posts.ts`, `figure.ts`, `components/explore/map/Posts.tsx`.

**Indelen.** Welke kijk een bericht deelt, beslist het model van de feitenanalyse in één kleine aanroep na
elke analyse van een item met berichten (stap `post_angles`, `backend/app/llm/post_angles.py`, net als het
samenvoegen van invalshoeken): het leest de invalshoeken met hun bronnen en de berichten, en geeft per
bericht een invalshoek of een korte naam van een eigen kijk. Het antwoord wordt per bericht nagekeken (een
bestaande invalshoek, of een naam van hoogstens tien woorden zonder platform); wat niet klopt, blijft
ongedeeld. Het staat bij het bericht (`details.post.angle`). Zonder nieuwe analyse:
`scripts/add_post.py place --event … --publish` of `POST /admin/trigger/place-posts/{event_id}`.
Ingedeeld op 2026-12-07 (Haiku, 4–6 s per item): Kroeger, Van der Galien en de SGP bij een invalshoek van
de outlets, Oudenampsen ("Peilingen: D66 is net zo kwetsbaar als VVD") en Annelies met een eigen kijk.

**De vijf voorbeelden** (uit de proef, 2026-12-06 toegevoegd en gepubliceerd; de analyse van elk item is
opnieuw gedaan, de oude staat in `data/x-pilot/insights-before-posts*.json`):

| Item | Bericht | In de samenvatting |
| --- | --- | --- |
| 11353 Coalitie nog niet uit de crisis | Merijn Oudenampsen, Bluesky | "…die in zijn profiel politicoloog aan de UvA is, schrijft op Bluesky dat D66 in ongeveer hetzelfde schuitje zit als de VVD…" |
| 11770 Trump, Xi en Poetin in Shenzhen | PG Kroeger, Bluesky | "Op Bluesky schrijft het account van PG Kroeger, dat zichzelf historicus en podcaster van Betrouwbare Bronnen noemt, dat de top 'Wenen 1814 2.0' is…" |
| 12088 Krimbrug | Michael van der Galien, X | "…schrijft op X dat de omwonenden opdraaien voor de 'reclame' van het bedrijf." |
| 12301 Kabinet-Jetten gaat door | SGP, X | "Op X schrijft het account SGP dat het kabinet te veel eigen inschattingen maakte…" |
| 13036 FvD royeert zes leden | Annelies (@annstrikje), X | "Op X schrijft het account @annstrikje, dat in het profiel zichzelf 'Opiniedelinquent' noemt, dat…" |

In geen van de vijf analyses staat het bericht buiten de samenvatting (invalshoeken, tijdlijn,
tegenstrijdigheden, kritische analyse: nagekeken op naam en adres).

**Let op bij uitrollen.** De rijen staan al in Supabase. De website van vóór deze story kent de bronnen
`x` en `bluesky` niet en noemt zo'n rij in de Tijdlijn "Overheidsstuk · <naam>"; dat is weg zodra deze
code live staat.

**Niet gebouwd.** De taak die zelf zoekt (beslissing 9), de controle op verwijderde berichten (10),
social.overheid.nl (12) en de schakelaar in Beheer. Het zoeken wacht op een toets die de drempel haalt
(90 %): in de proef hield het eigen model 8 van 13 berichten terecht. Tot dan komt een bericht er alleen
bij met de hand of uit een proefronde.

**Gratis zoeken via Google (2026-12-07).** Eigenaar: "maak naast de grok twitter zoeker ook iets wat op een
gratis manier naar x berichten zoekt", "een andere zoekmachine", "je kan via google op twitterberichten zoeken
en erop komen zonder ingelogd te zijn". `backend/app/services/x_web_search.py` vraagt Google in de
Playwright-browser `site:x.com <woorden van de kop>` (drie vragen per item: drie en twee woorden met
`after:`/`before:`, vier woorden zonder datum; 4 s ertussen) en geeft de adressen van de berichten terug.
Google verstopt het adres achter een eigen doorverwijzing; de app vraagt alleen waar die heen gaat. Het
nummer van een bericht bevat de tijd, dus wat buiten het venster valt (een dag voor tot vier dagen na het
eerste artikel) vervalt zonder iets te lezen. Het bericht zelf leest `social_posts.read_post`, zoals altijd.
Geen sleutel, geen LLM, geen kosten.

Gemeten 2026-12-07: gewone HTTP krijgt bij elke zoekmachine een captcha (DuckDuckGo, Bing, Brave, Startpage,
Yandex, Mojeek), ook in de browser; alleen Google antwoordt de browser. De Nitter-spiegels zijn dicht (X
stuurde in augustus en september 2026 sommaties; xcancel is opgeschort). Op drie items van de proef
(11682, 12301, 13036): 13 adressen, alle 13 bestaande berichten binnen het venster, 2 afgevallen als
doorgestuurd artikel, en de toets van de proef (Haiku) hield er 5 van de 11 (onder meer Mona Keijzer en
MinPres bij 12301, een Belgisch en een Rwandees account bij 11682). Grok gaf op dezelfde drie items 2–4
links per item voor $0,05–0,17. De toets is dezelfde als in de proef en haalt de drempel van 90 % dus nog
niet: het zoeken is gratis, het kiezen niet beter. Google kent van een nieuwsitem maar een handvol
berichten (wat het geïndexeerd heeft, vooral bekende accounts), en vraagt een script dat veel zoekt om een
captcha: dan stopt de ronde (`SearchBlockedError`). Proef:
`scripts/measure_x_sources.py --events … --search google` (antwoorden bewaard in `data/x-pilot/google-<id>.json`).
Een gevonden bericht komt er nog steeds met de hand bij (`scripts/add_post.py … --found-by google`).

**Gratis zoeken op Bluesky (2026-12-08).** Eigenaar: "ik wil net zoals x ook dat er op bluesky naar relevante
berichten wordt gezocht". `backend/app/services/bluesky_search.py` vraagt de openbare zoekfunctie van Bluesky
(`app.bsky.feed.searchPosts` op api.bsky.app, geen sleutel) om Nederlandstalige berichten van een dag voor tot
vier dagen na het eerste artikel, gesorteerd op "top". Een zoekvraag eist al haar woorden: de oude ene vraag van
drie kopwoorden vond 46 berichten bij de 21 items van de proef, en "EU-landen Rwanda terugkeerhub" vond op
2026-12-08 niets waar "Rwanda terugkeerhub" er 23 vond. Daarom drie vragen per item: drie woorden, twee woorden,
en het eerste met het derde (samen 131 berichten na het filter bij dezelfde 21 items, en 335 ervoor). De berichten
gaan op volgorde van het aantal kopwoorden in hun tekst, dan likes; de beste 10 gaan door. Weg: antwoorden op
een ander bericht, teksten korter dan 60 tekens, wat buiten het venster valt, het eigen account van een nieuwssite
(een handle die haar domein is, zoals trouw.nl) en een tekst die een ander gevonden bericht al heeft (een kop
die meer accounts delen). Bluesky geeft het bericht zelf (tekst, schrijver, tijd, links), dus er hoeft niets
opnieuw gelezen te worden. Een zoekvraag die mislukt, wordt gemeld (`BlueskySearchError`) en nooit gelezen als
"geen berichten". De Google-ronde van 2026-12-07 kreeg van Bluesky niets bij items waar het een dag eerder 4 tot
8 berichten vond; waarom is niet meer na te gaan. Geen LLM, geen kosten.

Proef: `scripts/measure_x_sources.py --search geen` zoekt alleen op Bluesky. Welke links een doorgestuurd
artikel zijn, bepaalt een lijst van nieuwssites. Die komt nu ook uit `source_profiles.yaml` en uit de artikelen
van de laatste 60 dagen, zonder platforms als Substack en Facebook. NRC had nog geen rij in `news_sources`,
dus een bericht dat een NRC-artikel doorstuurde, bleef eerst staan.

Gemeten 2026-12-08 op 6 items (11353, 11682, 11770, 11965, 12301, 13036): 58 berichten gevonden, 16 afgevallen
als doorgestuurd artikel, 42 naar Haiku, 4 behouden. Met de nieuwe lijst van nieuwssites valt er nog 1 af (Jan
Leune, die een NRC-stuk doorstuurt), dus blijven er 3:
- Merijn Oudenampsen bij 11353, dezelfde als in de eerste proef. Goed.
- Elise Bouman bij 12301: het proces met Buma komt uit bij JA21. Verdedigbaar, maar Klaver vroeg hetzelfde.
- Piet Lekkerkerk bij 13036: de fightclubs als intimidatie, en Jetten negeert dat. Verdedigbaar.

De eerste proef hield op dezelfde 6 items 3 Bluesky-berichten, waarvan 2 goed. PG Kroeger (11770) stond nu weer
bij de kandidaten, maar Haiku zei dit keer "niets". Het zoeken vindt nu veel meer. Het kiezen gebeurt met dezelfde
toets, en die haalt de drempel van 90 % nog steeds niet.

**Andere platforms (2026-12-08).** Eigenaar: "En wellicht ook op andere relevante vergelijkbare platforms".
Gemeten zonder account of sleutel:

| Platform | Gratis te doorzoeken? | Besluit |
|---|---|---|
| Mastodon | Op woorden niet: een server zoekt berichten alleen voor wie ingelogd is, en alleen als de schrijver dat toestaat (`/api/v2/search` gaf niets op mastodon.social, mastodon.nl, mastodon.online en todon.nl). De tijdlijn van een hashtag is wel open, met de berichten van andere servers die de server kent | Gebouwd |
| social.overheid.nl (Mastodon van de overheid) | De lokale tijdlijn is open, met alleen officiële accounts (CBS, provincies, RWS-verkeersinfo, ACM, WODC, ministeries) | Niet gebouwd. Van 827 berichten in de vensters van de 6 proefitems had er geen twee kopwoorden, en Officiële bronnen leest de persberichten van die afzenders al |
| Reddit | Nee: elke vraag zonder account krijgt 403. Kan wel met een eigen Reddit-app (OAuth, gratis voor niet-commercieel gebruik), maar de schrijvers zijn bijna allemaal anoniem | Keuze van de eigenaar |
| Threads | Nee: zoeken vraagt een inlog. De Threads API zoekt op trefwoord, met een app van Meta, goedkeuring en een account | Keuze van de eigenaar |
| Lemmy (feddit.nl) | Ja, maar het zijn vooral doorgestuurde artikelen | Niet gebouwd |
| LinkedIn, Facebook, Instagram, TikTok | Geen open zoekfunctie; uitlezen gaat tegen hun voorwaarden in | Niet |

`backend/app/services/mastodon_search.py` vraagt de drie meest kenmerkende kopwoorden als hashtag
(`#rwanda`, `#terugkeerhub`) op mastodon.social, de grootste server die de meeste andere kent, en op mastodon.nl,
de grootste Nederlandse. Het nummer van een bericht bevat de tijd, dus het venster (een dag voor tot vier dagen
na het eerste artikel) wordt direct gevraagd, hoogstens 3 pagina's van 40 per hashtag. Een hashtag is één woord,
dus een bericht telt alleen met minstens twee kopwoorden in de tekst. Daarna komen de berichten op volgorde van
het aantal kopwoorden, dan favorieten en boosts, en de beste 10 gaan door.

Weg valt:
- wat niet Nederlands is;
- antwoorden en boosts;
- accounts die zichzelf bot noemen;
- teksten korter dan 60 tekens;
- een account op de eigen server van een nieuwssite;
- een adres dat geen Mastodon-bericht is;
- een tekst die een ander gevonden bericht al heeft.

`social_posts.py` kent Mastodon als derde platform: adressen `https://<server>/@<naam>/<nummer>`, lezen via
`/api/v1/statuses/<nummer>` van de server in het adres, maar alleen als dat een openbare server is
(`is_public_host`) en zonder doorverwijzing te volgen. Het bericht wordt opgeslagen onder het adres op de eigen
server van de schrijver.

Mastodon zit ook in de rest van de app:
- in `x_sources.py` (Vind meer, na Bluesky);
- in de analyse (`POST_NOTE` noemt Mastodon);
- in `post_angles` (Mastodon is geen invalshoek);
- in de taak Achtergrondstukken (`OTHER_JOB_SOURCES`, die anders Mastodon-rijen zou weggooien);
- op de website (`posts.ts`: "@naam@server", "X, Bluesky en Mastodon").

Proef: `scripts/measure_x_sources.py --search geen --no-bluesky` doet alleen Mastodon, `--no-mastodon` laat het
weg.

Gemeten 2026-12-08 op dezelfde 6 items: 53 berichten, 21 afgevallen als doorgestuurd artikel, 32 naar Haiku,
5 behouden:
- AFA Nederland, dat een verklaring van Migreat doorgeeft, als stem bij 11682. Verdedigbaar.
- De Piratenpartij met een peiling zonder bron bij 11965. Zwak.
- Paul Vermast bij 12301: België als voorbeeld in plaats van een "onderkoning". Een mening, verdedigbaar.
- Touaregtweet (11353) en Caro S. (11965) halen alleen een stuk van Joop aan. Dat hoort "niets" te zijn, maar
  bnnvara.nl staat niet in de lijst van nieuwssites, omdat Joop geen bron van de app is. Eigenaar 2026-12-08:
  "Joop mag erbij". Joop staat nu bij de nieuwssites die geen bron zijn (`OTHER_NEWS_SITES` in `x_sources.py`:
  bnnvara.nl, waar de artikelen van Joop staan, en joop.nl, het Bluesky-account; plus de naam Joop voor het
  account op X). Een bericht dat alleen naar Joop linkt, valt dus af als doorgestuurd artikel, en ook een link
  naar een ander programma van BNNVARA telt zo.

Ongeveer 2 van de 5 zijn dus goed, minder dan bij Bluesky. Het Nederlandse deel van Mastodon is klein, en wat het
geeft is vooral mening.

**Alle nieuwssites (2026-12-08).** Eigenaar: "staan de anderen er ook bij". Nee: de zoeker kende 17
Nederlandse sites, namelijk de bronnen met een rij in `news_sources` of artikelen van de laatste 60 dagen.
NRC en de tijdschriften ontbraken, want door de pauze sinds 19 november hadden ze nog nooit opgehaald, en
buitenlandse media telden alleen als ze in het item zelf stonden. Daarbij stond xcancel.com erop (een bron
leest een X-account via die kopie van X), en `site()` maakte van bbc.co.uk "co.uk", zodat elke Britse site
meetelde. Nu (`x_sources.py`):
- elke bron uit `source_profiles.yaml` telt, ook vóór zijn eerste ophaalronde (`configured_sites`);
- buitenlandse media van de laatste 60 dagen tellen met hun site, niet met hun naam ("Metro", "People");
- `OTHER_NEWS_SITES` heeft de Nederlandse en Vlaamse nieuws- en opiniesites die de app niet leest:
  landelijke kranten, omroepen en opiniesites, regionale kranten en omroepen, en Vlaamse media;
  `OTHER_OUTLET_NAMES` heeft hun accounts op X (zonder namen die ook een gewoon woord zijn);
- nooit een nieuwssite (`news_sites_of`): platforms (xcancel, nitter, Threads, Reddit, TikTok, Mastodon-servers),
  een overheid, universiteit of leger (gov, edu, mil; een buitenlandse lijst van Google News had nasa.gov en
  gov.uk) en de Nederlandse overheden van `public_body`: een link daarheen geeft een bron, geen doorgestuurd
  artikel;
- `site()` neemt drie delen bij co.uk, com.au en dergelijke, zoals de proef al deed.

Voor item 11965 kent de zoeker nu 1.048 sites. Op de berichten van de twee metingen van vandaag: bij Bluesky
vallen 13 van de 42 gecontroleerde berichten nu vooraf af als doorgestuurd artikel (FD, VRT, De Morgen, Knack,
NRC, De Groene, AP, Pravda, Joop, Metro, NPO). Haiku had er daarvan één gehouden: Jan Leune, die een stuk in
NRC aanhaalt; NRC is nu een hoofdbron, dus dat stuk komt zelf binnen. Bij Mastodon vallen 4 van de 32 af,
waaronder de twee Joop-berichten die Haiku had gehouden. Minder controles betekent ook minder aanroepen van
het model.

**Zo goedkoop en volledig mogelijk (2026-12-08).** Eigenaar: "maak het zo goedkoop en volledig mogelijk",
"Ik wil dingen die geld kosten in en uit kunnen schakelen", "misschien ook een optie maken, net zoals met
die ongehoorde stemmen zoeken voor betalende klanten.. vind meer op X".

- *Volledig.* De zoeker liet de meeste resultaten van Google liggen: Google stuurt een script na twee links
  niet meer door ("Je verzoek wordt geverifieerd") en een browsertab na een paar seconden wel. Elke link gaat
  nu door een eigen tab (drie tegelijk, X zelf wordt nooit geladen). Zes zoekvragen per item in plaats van
  drie: de kop (drie en twee woorden), de twee belangrijkste namen van het nieuws elk met een woord van de
  kop, de woorden die de koppen van de outlets delen, en de kop zonder datum. Gemeten per soort vraag op drie
  items: elke soort bracht accounts die de andere niet brachten; `site:twitter.com` en één woord alleen
  brachten niets. Item 13036: 34 berichten binnen het venster (was 4), in ruim vijf minuten.
- *Eén dienst.* `backend/app/services/x_sources.py` (`PostFinder.find`): gratis zoeken (Google, Bluesky via
  `bluesky_search.py`), elk bericht zelf lezen, laten vallen wat buiten het venster valt, een artikel
  doorstuurt, van een outlet is (naam of account gelijk aan een outlet, ook outlets zonder rij in
  `news_sources`), een retweet is of er al bij staat, dan de toets (`backend/app/llm/post_check.py`, stap
  `post_check`, provider `provider_post_check`, anders die van de feitenanalyse; 12 berichten per aanroep, het
  account over zichzelf erbij, strenger dan de proef: geen nieuwsaccounts, geen bewering van een anoniem
  account die niet na te gaan is, geen ingekort bericht waarvan het oordeel van de rest afhangt), en wat
  iets toevoegt opslaan (hoogstens 8 per zoektocht, `found_by` google/bluesky/grok) en in een invalshoek
  zetten. `POST /admin/trigger/find-posts/{event_id}?dry_run=true`, zonder backend
  `scripts/find_posts.py <id> [--store --publish]`.
- *Goedkoop, met een schakelaar.* Beheer heeft een blok "Wat geld kost" met de schakelaar "Betaald zoeken op
  X (Grok)" (`llm_config` `x_search_paid`, standaard uit, bij elke zoektocht gelezen). Uit: er wordt nooit
  betaald. Aan: Grok zoekt alleen mee als het gratis zoeken minder dan vier berichten voor de toets
  overlaat (`GROK_WHEN_FEWER`), tot $1 per dag (`GROK_DAILY_USD`, stand in `data/x_sources_state.json`).
  Een nieuwe dienst die per gebruik geld kost krijgt zijn schakelaar in hetzelfde blok
  (`frontend/components/admin/PaidSwitches.tsx`).
- *Droog gedraaid op 13036* (niets opgeslagen): 36 gevonden (Google 26, Bluesky 10), 18 afgevallen (12
  sturen een artikel door, 6 accounts van outlets), 18 getoetst, 5 behouden: de partij zelf (stem), Ralf
  Dekker die de NOS om correctie vraagt, twee accounts met kritiek op de toon van tegenstanders en op de rol
  van een bewindspersoon, en een Bluesky-bericht. $0. Of die vijf terecht zijn is niet blind gemeten; de
  drempel van 90 % staat nog.

**"Vind meer op X" voor betalende klanten (gebouwd 2026-12-08).** Eigenaar: "doe maar meteen bij nieuws voor
iedereen": wat de zoektocht houdt staat meteen bij het nieuws en elke lezer ziet het, zonder goedkeuring
door de admin (zoals de gekleurde zinnen, niet zoals Zoek met AI). De knop zelf is voor een code met rol
admin of pro. Naar het voorbeeld van Gekleurde zinnen op verzoek (Story 10.7):

1. Migratie 032, alleen Supabase (gedraaid 2026-12-08): tabel `post_searches` (event_id, requested_by,
   status wachtrij/bezig/klaar/fout, found, kept, tijden), RLS aan zonder beleid, functies
   `request_post_search(p_code, p_event_id)` (rol admin of pro; dezelfde aanvraag terug als er een loopt of
   korter dan een dag geleden klaar was, een mislukte mag opnieuw; 10 per code per dag, 40 in totaal: een
   zoektocht duurt minuten en Google weigert bij te veel), `post_search_for_event(p_event_id)` voor elke
   lezer (ook hoeveel berichten Supabase van het nieuws heeft), `access_code_role` geeft ook
   `can_search_posts`, `pg_notify('post_search', …)`.
2. `backend/app/services/post_search_requests.py`: één aanvraag tegelijk, `PostFinder.find`, de uitkomst
   (gevonden, geplaatst, of de fout) in de rij; een aanvraag die 40 minuten loopt geldt als afgebroken. Taak
   "Post Searches" (elke 5 s, `SupabaseListener("post_search")`, anders elke 5 minuten; `POST_SEARCH_*`),
   niet in `PAUSED_JOB_IDS` (iemand vraagt met een knop). `POST /admin/trigger/post-searches`. Een aanvraag
   houdt een oud item niet in Supabase (niet in `PINNED_EVENTS_SQL`): de rij verdwijnt met het item mee.
   Grok doet alleen mee met de schakelaar "Betaald zoeken op X" aan.
3. Website: `frontend/lib/post-search.ts` en `components/explore/map/PostSearch.tsx`: onder de berichten in
   "Wie praat?" een blok "Vind meer op X" met de knop "Zoek berichten op X, Bluesky en Mastodon" (alleen
   met een code met rol admin of pro). Elke lezer ziet dat er gezocht wordt ("Dit duurt een paar minuten");
   de houder van de code ziet daarna een dag de uitkomst ("3 berichten gevonden.", "Niets gevonden dat iets
   toevoegt.", "Geen berichten gevonden.") in plaats van de knop. De pagina laadt het nieuws opnieuw zodra
   Supabase meer berichten heeft dan zij toont. Een gevonden bericht draagt "Gevonden met AI."
4. Open: de toets is niet blind gemeten (proef 8 van 13, drempel 90 %). De eigenaar koos toch voor meteen
   tonen; een bericht weghalen kan met `DELETE /admin/trigger/event-post/{id}?url=…`. De taak werkt pas na
   een herstart van de backend, en de knop staat pas op de site na een push.

**Tests.** `backend/tests/integration/test_post_search_requests.py` (wie mag vragen, dezelfde aanvraag terug,
daglimiet, de backend noteert wat hij hield of de fout), `frontend/__tests__/post-search.test.ts`,
`backend/tests/unit/test_x_sources.py` (wat naar de toets gaat, het antwoord van de toets, de
schakelaar: uit vraagt Grok nooit, aan alleen bij weinig gratis vondsten, het dagbudget),
`backend/tests/unit/test_x_web_search.py` (zoekvragen, adressen, tijd uit het nummer, venster),
`backend/tests/unit/test_bluesky_search.py` (zoekvragen, wat wegvalt, de volgorde, een geweigerde zoekvraag),
`backend/tests/unit/test_mastodon_search.py` (adres, lezen alleen van een openbare server, opslaan onder het eigen
adres, hashtags, wat wegvalt, een server die faalt),
`backend/tests/unit/test_social_posts.py` (adressen, lezen van X en Bluesky met nagemaakte
antwoorden, het blok voor de analyse, het nakijken van de indeling), `frontend/__tests__/explore/posts.test.ts`
(uit de documenten, in de invalshoek die het deelt, een eigen kijk als eigen groep, nooit een groep van het
platform, nummers en outlets ongewijzigd, Tijdlijn).
