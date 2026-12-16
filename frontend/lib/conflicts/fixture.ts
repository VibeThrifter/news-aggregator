/**
 * A fixed dataset for /conflicten?demo=1 (tests and screenshots, no Supabase), like /event/demo.
 * The conflicts are rows of the real register; the news items are made up.
 */

import type { ConflictItemRow, ConflictRow } from "./data";

type Base = Omit<
  ConflictRow,
  "item_count" | "recent_count" | "first_item_at" | "last_item_at" | "last_item_title" | "last_item_slug" | "weeks" | "facets"
>;

const BASE: Base[] = [
  {
    id: "oekraine", label: "Oorlog in Oekraïne", kind: "oorlog", intensity: 1, intensity_of_row: false, since_year: 2014, current_since: 2022,
    until_year: null, region: "Europa", countries: ["UA"], involved: ["RU", "BY", "KP"],
    fronts: ["Aanvallen in Rusland", "Bezet gebied", "Wit-Rusland", "Noord-Koreaanse troepen"], source: "wikipedia",
    source_page: "Russo-Ukrainian war", source_row: "Russo-Ukrainian war", position: 1, topics: [{ id: 1, label: "Oorlog in Oekraïne", n: 75 }],
    deaths: Object.fromEntries(
      Array.from({ length: 22 }, (_, i) => [`${2025 + Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`, 6000 + ((i * 937) % 3000)]),
    ),
    deaths_names: ["Russia - Ukraine", "Government of Russia (Soviet Union) - Civilians"],
    deaths_until: "2026-10",
    deaths_source: "UCDP GED 26.1, Candidate 26.0.1–26.0.10",
  },
  {
    id: "gaza", label: "Oorlog in Gaza", kind: "oorlog", intensity: 1, intensity_of_row: true, since_year: 1948, current_since: 2023,
    until_year: null, region: "Azië", countries: ["PS", "IL"], involved: [], fronts: ["Gazastrook", "Westelijke Jordaanoever"],
    source: "wikipedia", source_page: "Gaza war", source_row: "Arab–Israeli conflict", position: 2, topics: [{ id: 2, label: "Oorlog in Gaza", n: 26 }],
  },
  {
    id: "iran", label: "Oorlog met Iran", kind: "oorlog", intensity: 1, intensity_of_row: true, since_year: 2026, current_since: null,
    until_year: null, region: "Azië", countries: ["IR", "IL"], involved: ["US", "QA", "BH"], fronts: ["Straat van Hormuz"],
    source: "wikipedia", source_page: "2026 Iran war", source_row: "Arab–Israeli conflict", position: 4, topics: [],
  },
  {
    id: "sudan", label: "Burgeroorlog in Sudan", kind: "burgeroorlog", intensity: 1, intensity_of_row: true, since_year: 1955, current_since: 2023,
    until_year: null, region: "Afrika", countries: ["SD"], involved: ["TD", "EG"], fronts: ["Kordofan", "Darfur"],
    source: "wikipedia", source_page: "Sudanese civil war (2023–present)", source_row: "Sudanese Civil War", position: 6, topics: [],
  },
  {
    id: "somalie", label: "Burgeroorlog in Somalië", kind: "burgeroorlog", intensity: 1, intensity_of_row: false, since_year: 1978, current_since: 2009,
    until_year: null, region: "Afrika", countries: ["SO"], involved: ["KE", "ET"], fronts: ["Al-Shabaab"],
    source: "wikipedia", source_page: "Somali Civil War", source_row: "Somali Civil War", position: 10, topics: [],
  },
  {
    id: "mexico", label: "Drugsoorlog in Mexico", kind: "bende", intensity: 1, intensity_of_row: false, since_year: 2006, current_since: null,
    until_year: null, region: "Noord-Amerika", countries: ["MX"], involved: ["US"], fronts: ["Sinaloa-kartel"],
    source: "wikipedia", source_page: "Mexican drug war", source_row: "Mexican drug war", position: 12, topics: [],
  },
  {
    id: "haiti", label: "Bendeoorlog in Haïti", kind: "bende", intensity: 2, intensity_of_row: false, since_year: 2018, current_since: null,
    until_year: null, region: "Noord-Amerika", countries: ["HT"], involved: [], fronts: [],
    source: "wikipedia", source_page: "Haitian crisis", source_row: "Haitian crisis", position: 25, topics: [],
  },
  {
    id: "nigeria", label: "Geweld in Nigeria", kind: "opstand", intensity: 2, intensity_of_row: false, since_year: 1998, current_since: null,
    until_year: null, region: "Afrika", countries: ["NG"], involved: ["NE", "CM"], fronts: ["Boko Haram"],
    source: "wikipedia", source_page: "Communal conflicts in Nigeria", source_row: "Communal conflicts in Nigeria", position: 19, topics: [],
  },
  {
    id: "kasjmir", label: "Kasjmir", kind: "grens", intensity: 3, intensity_of_row: false, since_year: 1947, current_since: null,
    until_year: null, region: "Azië", countries: ["IN", "PK"], involved: ["CN"], fronts: [],
    source: "wikipedia", source_page: "Kashmir conflict", source_row: "Kashmir conflict", position: 28, topics: [],
  },
  {
    id: "westelijke-sahara", label: "Westelijke Sahara", kind: "grens", intensity: 4, intensity_of_row: false, since_year: 1970, current_since: 2020,
    until_year: null, region: "Afrika", countries: ["EH"], involved: ["MA"], fronts: [],
    source: "wikipedia", source_page: "Western Sahara conflict", source_row: "Western Sahara conflict", position: 41, topics: [],
  },
  {
    id: "taiwan", label: "Spanning rond Taiwan", kind: "grens", intensity: null, intensity_of_row: false, since_year: null, current_since: null,
    until_year: null, region: "Azië", countries: ["TW"], involved: ["CN"], fronts: [],
    source: "hand", source_page: "Cross-strait relations", source_row: null, position: 54, topics: [],
  },
];

const OUTLETS = ["NOS", "NU.nl", "de Volkskrant", "NRC", "Trouw", "AD", "De Telegraaf", "Het Parool", "RTL Nieuws"];
const UA_TITLES: [string, string][] = [
  ["Russische drones treffen energiecentrale bij Charkiv", "gevechten"],
  ["Vredesoverleg in Genève loopt vast op kwestie van bezet gebied", "diplomatie"],
  ["Kabinet stuurt nieuw pakket luchtafweer naar Oekraïne", "steun"],
  ["Gezinnen in Zaporizja zonder stroom na nachtelijke aanval", "burgers"],
  ["Strafhof onderzoekt ontvoering van Oekraïense kinderen", "recht"],
  ["Oekraïense vluchtelingen in Nederland mogen langer blijven", "nederland"],
  ["Gasprijs stijgt na aanval op pijpleiding in de Zwarte Zee", "gevolgen"],
  ["Zelensky spreekt Europees Parlement toe over winterhulp", "diplomatie"],
  ["Front bij Pokrovsk: Russische troepen rukken kilometers op", "gevechten"],
  ["Europese Unie kondigt twintigste sanctiepakket tegen Rusland aan", "steun"],
];
const GAZA_TITLES: [string, string][] = [
  ["Hulpkonvooi bereikt noorden van Gazastrook na weken blokkade", "burgers"],
  ["Onderhandelaars in Caïro praten over tweede fase van bestand", "diplomatie"],
  ["Israëlische luchtaanval op school in Gaza-Stad", "gevechten"],
  ["Nederland schort export van onderdelen voor F-35 op", "nederland"],
];

function slugOf(title: string, id: number): string {
  const base = title
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
  return `${base}-${id}`;
}

function dayIso(start: Date, offsetDays: number, hour: number): string {
  const date = new Date(start.getTime() + offsetDays * 86400000);
  date.setUTCHours(hour, 15, 0, 0);
  return date.toISOString();
}

function makeItems(): ConflictItemRow[] {
  const out: ConflictItemRow[] = [];
  let id = 90000;
  // Ukraine: 130 items over five months, a gap of two weeks in the archive (late October)
  const start = new Date("2026-07-06T00:00:00Z");
  for (let n = 0; n < 130; n += 1) {
    let offset = Math.floor((n * 163) / 130);
    if (offset >= 112 && offset < 126) offset = 126 + (offset % 3);
    const [title, facet] = UA_TITLES[n % UA_TITLES.length];
    id += 1;
    const outlets = OUTLETS.slice(n % 4, (n % 4) + 1 + (n % 5));
    out.push({
      event_id: id,
      conflict_id: "oekraine",
      facet,
      title: n % UA_TITLES.length === n ? title : `${title} (${Math.floor(n / UA_TITLES.length) + 1})`,
      slug: slugOf(title, id),
      first_seen_at: dayIso(start, offset, 6 + (n % 14)),
      outlets,
      outlet_count: outlets.length,
      image_url: null,
    });
  }
  for (let n = 0; n < 34; n += 1) {
    const [title, facet] = GAZA_TITLES[n % GAZA_TITLES.length];
    id += 1;
    let offset = Math.floor((n * 160) / 34);
    if (offset >= 112 && offset < 126) offset = 127;
    const outlets = OUTLETS.slice(n % 3, (n % 3) + 2);
    out.push({
      event_id: id,
      conflict_id: "gaza",
      facet,
      title: n < GAZA_TITLES.length ? title : `${title} (${Math.floor(n / GAZA_TITLES.length) + 1})`,
      slug: slugOf(title, id),
      first_seen_at: dayIso(start, offset, 9 + (n % 10)),
      outlets,
      outlet_count: outlets.length,
      image_url: null,
    });
  }
  const single: [string, string, number][] = [
    ["iran", "Iran sluit Straat van Hormuz voor tankers uit de Golf", 150],
    ["iran", "Olieprijs schiet omhoog na Iraanse dreiging", 151],
    ["iran", "Israël valt doelen in Teheran aan", 158],
    ["sudan", "Hongersnood in Darfur: VN vraagt om toegang", 140],
    ["sudan", "Strijders van RSF nemen stad in Kordofan in", 155],
    ["mexico", "Kartelgeweld in Sinaloa eist tientallen doden", 132],
    ["haiti", "Bendes nemen wijk in Port-au-Prince over", 146],
    ["nigeria", "Ontvoerde scholieren in Nigeria vrijgelaten", 160],
  ];
  for (const [conflict, title, offset] of single) {
    id += 1;
    out.push({
      event_id: id,
      conflict_id: conflict,
      facet: null,
      title,
      slug: slugOf(title, id),
      first_seen_at: dayIso(start, offset, 12),
      outlets: ["NOS", "NRC"],
      outlet_count: 2,
      image_url: null,
    });
  }
  return out;
}

function weekOf(iso: string): string {
  const date = new Date(iso);
  const day = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()));
  day.setUTCDate(day.getUTCDate() - ((day.getUTCDay() + 6) % 7));
  return day.toISOString().slice(0, 10);
}

export const FIXTURE_ITEMS: ConflictItemRow[] = makeItems();

const NEWEST = Math.max(...FIXTURE_ITEMS.map((row) => Date.parse(row.first_seen_at)));

export const FIXTURE_CONFLICTS: ConflictRow[] = BASE.map((base) => {
  const items = FIXTURE_ITEMS.filter((row) => row.conflict_id === base.id).sort((a, b) => a.first_seen_at.localeCompare(b.first_seen_at));
  const weeks: Record<string, number> = {};
  const facets: Record<string, number> = {};
  for (const row of items) {
    weeks[weekOf(row.first_seen_at)] = (weeks[weekOf(row.first_seen_at)] ?? 0) + 1;
    // Only Ukraine and Gaza show the kind of piece in the demo (it is off while unmeasured)
    if (row.facet) facets[row.facet] = (facets[row.facet] ?? 0) + 1;
  }
  const last = items[items.length - 1];
  return {
    ...base,
    item_count: items.length,
    recent_count: items.filter((row) => NEWEST - Date.parse(row.first_seen_at) <= 30 * 86400000).length,
    first_item_at: items[0]?.first_seen_at ?? null,
    last_item_at: last?.first_seen_at ?? null,
    last_item_title: last?.title ?? null,
    last_item_slug: last?.slug ?? null,
    weeks,
    facets,
  };
});
