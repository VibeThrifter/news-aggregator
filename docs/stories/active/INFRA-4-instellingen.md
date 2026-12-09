# INFRA-4 — Alle instellingen in één systeem

Status: gebouwd 2026-12-08, niet gecommit. Nog niet gezien tegen een draaiende backend (die staat uit, het nieuws staat op pauze).

## Vraag van de eigenaar

> "en ook alle instellingen sowieso in 1 overzichtelijk systeem"

## Waar instellingen nu staan

| Plek | Wat | Wijzigen |
|---|---|---|
| Beheer, losse kaarten | Pauze, Talkshows (2), Overheidsstukken (1), Wat geld kost (1) | direct |
| Beheer, bronnenlijst | Aan en Hoofdbron per outlet | direct |
| `/admin/llm-config` | provider per stap, drempels, prompts (27 sleutels) | direct |
| `.env` | 25 `*_ENABLED`-vlaggen en ruim 150 getallen | herstart |
| yaml | talkshows, buitenlandse feeds (`enabled` per blok) | herstart |
| `data/scheduler_state.json` | pauze | direct |

Een nieuwe schakelaar vraagt nu een eigen React-bestand en staat los van de rest.

## Ontwerp

### Eén register in de backend

`backend/app/core/settings_registry.py`: per instelling één regel.

```python
Setting(key="talkshow_start_items", group="talkshows", kind="switch", default=True,
        label="Eigen nieuwsitem beginnen", description="…", cost="tokens")
```

- `kind`: `switch`, `number`, `choice` (provider), `text` (prompt).
- `cost`: `gratis`, `tokens`, `geld`: het scherm toont het als etiket.
- `source`: `llm_config` (standaard), `env` (alleen lezen, "herstart nodig") of `state` (pauze).
- Opslag blijft `llm_config`; de backend leest per ronde, dus geen herstart.
- `GET /admin/settings` geeft alles per groep met de huidige waarde; `PATCH /admin/settings/{key}` controleert
  soort en grenzen. De bestaande `/admin/llm-config`-routes blijven voor de prompts.

### Vlaggen uit `.env` naar het register

De 25 `*_ENABLED`-vlaggen die een job aan of uit zetten krijgen een sleutel in `llm_config`; `.env` blijft de
startwaarde. De job leest de schakelaar aan het begin van elke ronde (zoals de talkshows nu). Sleutels,
wachtwoorden en paden blijven in `.env`.

### Eén scherm

`/admin` wordt één pagina met vaste groepen, getekend uit het register (één component, `SwitchCard` blijft):

1. **Nieuws ophalen** — pauze, feeds, buitenlandse feeds, internationale verrijking
2. **Bronnen** — één lijst voor alles wat een bron is (zie hieronder)
3. **Nieuwsitems** — drempels van de toewijzing, Nog niet in de krant (Story 14.52)
   **Doorzoeken** — per soort item het niveau Uit / Zuinig / Normaal / Diep, daaronder de getallen
   (Story 14.53)
4. **Analyse** — talkshow in de analyse, overheidsstukken, maatstaven, model per stap
5. **Rond het nieuws** — achtergrondstukken, persberichten, Zelfde tekst, kaart
6. **Voor lezers** — toegangscodes, voorgestelde bronnen, gemelde bijdragen
7. **Wat geld kost** — betaald zoeken op X; elke instelling met `cost="geld"` staat ook hier
8. **AI-gebruik**

Elke groep is ingeklapt met een samenvatting ("3 van 5 aan"). Bovenaan een zoekveld. `/admin/llm-config` blijft
alleen voor de prompts en is vanuit Analyse te bereiken.

### Eén bronnenlijst

Nu staan alleen outlets met een feed in de lijst. Erbij: de 17 afzenders van persberichten, de
talkshowprogramma's, de buitenlandse outlets en de platforms (X, Bluesky, Mastodon), elk met een soort.

| Kolom | Betekenis | Voor |
|---|---|---|
| Aan | wordt gelezen | alles |
| Hoofdbron | telt voor de voorpagina | outlets |
| Mag een item beginnen | anders sluit het alleen aan | aanvullende bladen, talkshows |
| Telt mee voor Nog niet in de krant | Story 14.52 | alles behalve hoofdbronnen |

Opslag: `news_sources` krijgt `kind` en de twee nieuwe kolommen (migratie 035, beide databases); de afzenders
en programma's krijgen bij de start hun rij uit `release_sites.py` en `talkshows.yaml` (zoals een nieuwe lezer
nu zijn rij krijgt). De yaml blijft de plek voor het adres en de regels, de lijst voor aan/uit.

## Volgorde

1. Register + `GET/PATCH /admin/settings` + het scherm uit het register, met de bestaande schakelaars.
2. De `*_ENABLED`-vlaggen erin, per job.
3. De bronnenlijst met soorten en kolommen.
4. Story 14.52 hangt aan stap 1 en 3.

## Tests

- Elke sleutel in het register heeft een label, een groep en een geldige standaard.
- `PATCH` weigert een verkeerde soort of een waarde buiten de grenzen.
- Een job met de schakelaar uit doet niets en logt dat één keer.
- Playwright: een schakelaar omzetten, herladen, staat nog zo.

## Afronding (2026-12-08)

Gebouwd:

- Register `backend/app/core/settings_registry.py`, `GET /admin/settings`, `PATCH /admin/settings/{key}`.
- Jobs aan en uit met `job_<id>`: de job Settings Watch (30 s) pauzeert of hervat de job. Een job die `.env`
  weglaat blijft weg en toont "Staat uit in .env". De `.env`-vlaggen zelf zijn niet verplaatst.
- Eén bronnenlijst: outlets in `news_sources` (kolom `counts_loose`), afzenders, talkshows en platforms in de
  lokale tabel `other_sources` (migratie 035, beide databases). Een afzender, programma of platform dat uit
  staat wordt niet gelezen.
- `/admin` tekent zijn groepen uit het register (`SettingsPanel.tsx`, `SourceList.tsx`); de vier losse
  schakelaarbestanden zijn weg.

Anders dan het plan:

- `news_sources` kreeg geen `kind`: andere code leest alle rijen als outlet. De andere soorten staan in
  `other_sources`.
- De kolom "Mag een item beginnen" is er niet (wacht op Story 14.54).
- Buitenlandse outlets staan niet per stuk in de lijst (wel de job).
- Geen Playwright-test; wel unit-tests voor register, bronnenlijst en het scherm.
