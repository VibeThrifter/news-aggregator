/**
 * Conflicten (Story 14.61): every conflict in the world is a label.
 *
 * The register is a file of the backend (`backend/app/data/conflicts.yaml`, from Wikipedia's "List of
 * ongoing armed conflicts" plus a few by hand); a small AI model says which news items belong
 * (`backend/app/services/event_conflicts.py`). The backend publishes `conflicts` (one row per
 * conflict, with its counts) and `event_conflicts` (one row per item and conflict, at most two per
 * item). This module fetches them; pure helpers below the fetchers. `demo` answers from a fixed
 * dataset (`fixture.ts`) without Supabase.
 */

import { getSupabase } from "@/lib/supabase";

import type { ConflictKind, Facet, Intensity } from "./labels";

export interface ConflictTopic {
  id: number;
  label: string;
  n: number;
}

export interface Conflict {
  id: string;
  label: string;
  kind: ConflictKind;
  intensity: Intensity | null;
  /** The class is that of the whole row of the list, not of this label alone */
  intensityOfRow: boolean;
  sinceYear: number | null;
  currentSince: number | null;
  untilYear: number | null;
  region: string | null;
  /** Where it is fought (ISO2); these colour the globe */
  countries: string[];
  /** Other countries the list names */
  involved: string[];
  fronts: string[];
  source: "wikipedia" | "hand";
  sourcePage: string | null;
  sourceRow: string | null;
  position: number;
  count: number;
  recent: number;
  firstItemAt: string | null;
  lastItemAt: string | null;
  lastItemTitle: string | null;
  lastItemSlug: string | null;
  /** Items per week: Monday (YYYY-MM-DD) -> count, only weeks with items */
  weeks: Record<string, number>;
  /** Items per kind of piece; empty while that is off */
  facets: Partial<Record<Facet, number>>;
  topics: ConflictTopic[];
  /** Deaths per month from UCDP ("2025-01" -> n), from January of last year; empty without a count */
  deaths: Record<string, number>;
  /** The UCDP conflicts counted, most deaths first */
  deathsNames: string[];
  /** The last month with data ("2026-10") */
  deathsUntil: string | null;
  deathsSource: string | null;
}

export interface ConflictItem {
  id: number;
  conflictId: string;
  facet: Facet | null;
  title: string;
  slug: string | null;
  firstSeenAt: string;
  outlets: string[];
  outletCount: number;
  imageUrl: string | null;
  /** The item still has its page on the website */
  online: boolean;
}

export interface ConflictLabel {
  id: string;
  label: string;
}

export const ITEMS_PER_PAGE = 60;

export interface ConflictRow {
  id: string;
  label: string;
  kind: string;
  intensity: number | null;
  intensity_of_row: boolean | null;
  since_year: number | null;
  current_since: number | null;
  until_year: number | null;
  region: string | null;
  countries: string[] | null;
  involved: string[] | null;
  fronts: string[] | null;
  source: string | null;
  source_page: string | null;
  source_row: string | null;
  position: number | null;
  item_count: number | null;
  recent_count: number | null;
  first_item_at: string | null;
  last_item_at: string | null;
  last_item_title: string | null;
  last_item_slug: string | null;
  weeks: Record<string, number> | null;
  facets: Record<string, number> | null;
  topics: ConflictTopic[] | null;
  deaths?: Record<string, number> | null;
  deaths_names?: string[] | null;
  deaths_until?: string | null;
  deaths_source?: string | null;
}

export interface ConflictItemRow {
  event_id: number;
  conflict_id: string;
  facet: string | null;
  title: string;
  slug: string | null;
  first_seen_at: string;
  outlets: string[] | null;
  outlet_count: number | null;
  image_url: string | null;
}

const CONFLICT_COLUMNS =
  "id, label, kind, intensity, intensity_of_row, since_year, current_since, until_year, region, countries, involved, fronts, source, source_page, source_row, position, item_count, recent_count, first_item_at, last_item_at, last_item_title, last_item_slug, weeks, facets, topics, deaths, deaths_names, deaths_until, deaths_source";
const ITEM_COLUMNS = "event_id, conflict_id, facet, title, slug, first_seen_at, outlets, outlet_count, image_url";

export function toConflict(row: ConflictRow): Conflict {
  const intensity = row.intensity && row.intensity >= 1 && row.intensity <= 4 ? (row.intensity as Intensity) : null;
  return {
    id: row.id,
    label: row.label,
    kind: row.kind as ConflictKind,
    intensity,
    intensityOfRow: Boolean(row.intensity_of_row),
    sinceYear: row.since_year,
    currentSince: row.current_since,
    untilYear: row.until_year,
    region: row.region,
    countries: row.countries ?? [],
    involved: row.involved ?? [],
    fronts: row.fronts ?? [],
    source: row.source === "hand" ? "hand" : "wikipedia",
    sourcePage: row.source_page,
    sourceRow: row.source_row,
    position: row.position ?? 0,
    count: row.item_count ?? 0,
    recent: row.recent_count ?? 0,
    firstItemAt: row.first_item_at,
    lastItemAt: row.last_item_at,
    lastItemTitle: row.last_item_title,
    lastItemSlug: row.last_item_slug,
    weeks: row.weeks ?? {},
    facets: (row.facets ?? {}) as Partial<Record<Facet, number>>,
    topics: row.topics ?? [],
    deaths: row.deaths ?? {},
    deathsNames: row.deaths_names ?? [],
    deathsUntil: row.deaths_until ?? null,
    deathsSource: row.deaths_source ?? null,
  };
}

export function toItem(row: ConflictItemRow, online: boolean): ConflictItem {
  return {
    id: row.event_id,
    conflictId: row.conflict_id,
    facet: (row.facet as Facet | null) ?? null,
    title: row.title,
    slug: row.slug,
    firstSeenAt: row.first_seen_at,
    outlets: row.outlets ?? [],
    outletCount: row.outlet_count ?? (row.outlets ?? []).length,
    imageUrl: row.image_url,
    online,
  };
}

async function fixture() {
  return import("./fixture");
}

/** Every conflict of the register, in register order. */
export async function fetchConflicts(demo = false): Promise<Conflict[]> {
  if (demo) return (await fixture()).FIXTURE_CONFLICTS.map(toConflict);
  const { data, error } = await getSupabase().from("conflicts").select(CONFLICT_COLUMNS).order("position");
  if (error) throw new Error(error.message);
  return ((data ?? []) as ConflictRow[]).map(toConflict);
}

/**
 * One page of the items of a conflict, newest first, with whether each still has its page. `more`:
 * there is a next page.
 */
export async function fetchConflictItems(
  conflictId: string,
  page: number,
  facet: Facet | null = null,
  demo = false,
): Promise<{ items: ConflictItem[]; more: boolean }> {
  const from = page * ITEMS_PER_PAGE;
  if (demo) {
    const rows = (await fixture()).FIXTURE_ITEMS.filter(
      (row) => row.conflict_id === conflictId && (!facet || row.facet === facet),
    ).sort((a, b) => b.first_seen_at.localeCompare(a.first_seen_at));
    const slice = rows.slice(from, from + ITEMS_PER_PAGE);
    // In the fixture every third old item has no page any more
    return {
      items: slice.map((row) => toItem(row, row.event_id % 3 !== 0 || row.first_seen_at >= "2026-11")),
      more: rows.length > from + ITEMS_PER_PAGE,
    };
  }
  let query = getSupabase()
    .from("event_conflicts")
    .select(ITEM_COLUMNS)
    .eq("conflict_id", conflictId)
    .order("first_seen_at", { ascending: false })
    .order("event_id", { ascending: false })
    .range(from, from + ITEMS_PER_PAGE); // one more than a page: is there a next one?
  if (facet) query = query.eq("facet", facet);
  const { data, error } = await query;
  if (error) throw new Error(error.message);
  const rows = (data ?? []) as ConflictItemRow[];
  const slice = rows.slice(0, ITEMS_PER_PAGE);
  const online = await onlineIds(slice.map((row) => row.event_id));
  return { items: slice.map((row) => toItem(row, online.has(row.event_id))), more: rows.length > ITEMS_PER_PAGE };
}

async function onlineIds(ids: number[]): Promise<Set<number>> {
  const out = new Set<number>();
  if (!ids.length) return out;
  const { data } = await getSupabase().from("events").select("id").in("id", ids);
  for (const row of (data ?? []) as { id: number }[]) out.add(row.id);
  return out;
}

/**
 * The conflicts of news items, in one request: per item its labels, the conflict with the most news
 * first. `conflicts` gives the names (else they are fetched).
 */
export async function getEventConflicts(
  eventIds: number[],
  conflicts?: Conflict[],
  demo = false,
): Promise<Map<number, ConflictLabel[]>> {
  const ids = [...new Set(eventIds)].filter((id) => Number.isFinite(id));
  if (!ids.length) return new Map();
  let rows: { event_id: number; conflict_id: string }[];
  if (demo) {
    rows = (await fixture()).FIXTURE_ITEMS.filter((row) => ids.includes(row.event_id));
  } else {
    rows = [];
    for (let start = 0; start < ids.length; start += 300) {
      const { data, error } = await getSupabase()
        .from("event_conflicts")
        .select("event_id, conflict_id")
        .in("event_id", ids.slice(start, start + 300));
      if (error) throw new Error(error.message);
      rows.push(...((data ?? []) as { event_id: number; conflict_id: string }[]));
    }
  }
  if (!rows.length) return new Map();
  const list = conflicts ?? (await fetchConflicts(demo));
  return labelsByEvent(rows, list);
}

/** Whether any conflict has news (the link in the masthead). */
export async function conflictsExist(): Promise<boolean> {
  const { count, error } = await getSupabase()
    .from("conflicts")
    .select("id", { count: "exact", head: true })
    .gt("item_count", 0);
  return !error && (count ?? 0) > 0;
}

// ------------------------------------------------------------------ pure helpers

/** Per item its conflicts, the one with the most news first; unknown conflicts are left out. */
export function labelsByEvent(rows: { event_id: number; conflict_id: string }[], conflicts: Conflict[]): Map<number, ConflictLabel[]> {
  const byId = new Map(conflicts.map((conflict) => [conflict.id, conflict]));
  const out = new Map<number, Conflict[]>();
  for (const row of rows) {
    const conflict = byId.get(row.conflict_id);
    if (!conflict) continue;
    const list = out.get(row.event_id) ?? [];
    if (!list.some((entry) => entry.id === conflict.id)) list.push(conflict);
    out.set(row.event_id, list);
  }
  return new Map(
    [...out.entries()].map(([id, list]) => [
      id,
      list.sort((a, b) => b.count - a.count || a.position - b.position).map((conflict) => ({ id: conflict.id, label: conflict.label })),
    ]),
  );
}

export type ConflictOrder = "nieuws" | "hevigst";

/** Conflicts with news by their number of items, most first; the rest after, heaviest first. */
export function sortConflicts(list: Conflict[], order: ConflictOrder = "nieuws"): Conflict[] {
  const weight = (conflict: Conflict) => conflict.intensity ?? 9;
  return [...list].sort((a, b) =>
    order === "hevigst"
      ? weight(a) - weight(b) || deathsLastYear(b) - deathsLastYear(a) || b.count - a.count || a.position - b.position
      : b.count - a.count || weight(a) - weight(b) || a.position - b.position,
  );
}

export interface DeathsSummary {
  /** Last year, only when UCDP has all its months (the final dataset) */
  lastYear: { year: number; total: number } | null;
  /** This year up to `until` (preliminary) */
  thisYear: { year: number; total: number; until: string } | null;
  /** The last twelve months with data, oldest first */
  months: { month: string; deaths: number }[];
  /** The UCDP names counted, placeholders ("XXX475") left out */
  names: string[];
  /** Some of the deaths are not yet attributed by UCDP (a placeholder name) */
  unattributed: boolean;
}

/** What the page says about the deaths of a conflict, or null when UCDP gives none. */
export function deathsSummary(conflict: Conflict): DeathsSummary | null {
  const entries = Object.entries(conflict.deaths ?? {}).sort(([a], [b]) => a.localeCompare(b));
  if (!entries.length || !entries.some(([, n]) => n > 0) || !conflict.deathsUntil) return null;
  const until = conflict.deathsUntil;
  const year = Number(until.slice(0, 4));
  const sum = (prefix: string) => entries.filter(([m]) => m.startsWith(prefix)).reduce((t, [, n]) => t + n, 0);
  const lastMonths = entries.filter(([m]) => m.startsWith(`${year - 1}-`)).length;
  const end = entries.findIndex(([m]) => m === until);
  const upto = end >= 0 ? entries.slice(0, end + 1) : entries;
  const names = conflict.deathsNames.filter((name) => !/^XXX\d+/.test(name));
  return {
    lastYear: lastMonths === 12 ? { year: year - 1, total: sum(`${year - 1}-`) } : null,
    thisYear: entries.some(([m]) => m.startsWith(`${year}-`)) ? { year, total: sum(`${year}-`), until } : null,
    months: upto.slice(-12).map(([month, deaths]) => ({ month, deaths })),
    names,
    unattributed: names.length < conflict.deathsNames.length,
  };
}

/** Conflicts by deaths in the last twelve months (UCDP), most first; without a count by class. */
export function deathsLastYear(conflict: Conflict): number {
  return deathsSummary(conflict)?.months.reduce((t, m) => t + m.deaths, 0) ?? 0;
}

/** The conflicts per class, heaviest first, those without a class (hand additions) last. */
export function byIntensity(list: Conflict[]): { intensity: Intensity | 0; conflicts: Conflict[] }[] {
  const out: { intensity: Intensity | 0; conflicts: Conflict[] }[] = [];
  for (const intensity of [1, 2, 3, 4, 0] as (Intensity | 0)[]) {
    const group = list.filter((conflict) => (conflict.intensity ?? 0) === intensity);
    if (group.length) out.push({ intensity, conflicts: sortConflicts(group, "nieuws") });
  }
  return out;
}

/** Kind, continent and since when: "Oorlog · Europa · sinds 2014, deze oorlog sinds 2022" */
export function meta(conflict: Conflict, kindName: (kind: string) => string): string {
  const parts: string[] = [kindName(conflict.kind)];
  if (conflict.region) parts.push(conflict.region);
  if (conflict.sinceYear) {
    const current = conflict.currentSince && conflict.currentSince !== conflict.sinceYear ? `, deze oorlog sinds ${conflict.currentSince}` : "";
    parts.push(`sinds ${conflict.sinceYear}${current}`);
  }
  if (conflict.untilYear) parts.push(`tot ${conflict.untilYear}`);
  return parts.join(" · ");
}

let regionNames: Intl.DisplayNames | null | undefined;

/** The Dutch name of a country: "UA" -> "Oekraïne"; Kosovo by hand (no ISO code of its own). */
export function countryName(iso: string): string {
  if (iso === "XK") return "Kosovo";
  if (iso === "EH") return "Westelijke Sahara";
  if (regionNames === undefined) {
    try {
      regionNames = new Intl.DisplayNames(["nl"], { type: "region" });
    } catch {
      regionNames = null;
    }
  }
  try {
    return regionNames?.of(iso) ?? iso;
  } catch {
    return iso;
  }
}

/** The Monday of the week of a moment, as YYYY-MM-DD (UTC, like the backend's weeks). */
export function weekOf(iso: string | Date): string {
  const date = typeof iso === "string" ? new Date(iso) : iso;
  const day = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()));
  const shift = (day.getUTCDay() + 6) % 7;
  day.setUTCDate(day.getUTCDate() - shift);
  return day.toISOString().slice(0, 10);
}

function addWeeks(week: string, n: number): string {
  const date = new Date(`${week}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + 7 * n);
  return date.toISOString().slice(0, 10);
}

/** The newest week with news of any conflict (the end of every "Het verloop"). */
export function lastWeek(conflicts: Conflict[]): string | null {
  let last: string | null = null;
  for (const conflict of conflicts) {
    for (const week of Object.keys(conflict.weeks)) if (!last || week > last) last = week;
  }
  return last;
}

/**
 * Weeks inside the archive without news of any conflict: the app fetched no news then (the war in
 * Ukraine alone has news nearly every week). Shown hatched, never as "no news about this conflict".
 */
export function archiveGaps(conflicts: Conflict[]): Set<string> {
  const weeks = new Set<string>();
  for (const conflict of conflicts) for (const week of Object.keys(conflict.weeks)) weeks.add(week);
  if (!weeks.size) return new Set();
  const sorted = [...weeks].sort();
  const gaps = new Set<string>();
  for (let week = sorted[0]; week <= sorted[sorted.length - 1]; week = addWeeks(week, 1)) {
    if (!weeks.has(week)) gaps.add(week);
  }
  return gaps;
}

export interface WeekBar {
  week: string;
  count: number;
  /** The app fetched no news that week */
  gap: boolean;
}

/** The last `count` weeks up to `end` (the newest week of the archive), oldest first. */
export function weekSeries(conflict: Conflict, end: string | null, gaps: Set<string> = new Set(), count = 26): WeekBar[] {
  if (!end) return [];
  const out: WeekBar[] = [];
  for (let n = count - 1; n >= 0; n -= 1) {
    const week = addWeeks(end, -n);
    const items = conflict.weeks[week] ?? 0;
    out.push({ week, count: items, gap: !items && gaps.has(week) });
  }
  return out;
}

/** The kinds of piece with items, in the fixed order; empty while the kind of piece is off. */
export function facetCounts(conflict: Conflict, order: readonly string[]): { key: Facet; count: number }[] {
  return order
    .filter((key) => (conflict.facets[key as Facet] ?? 0) > 0)
    .map((key) => ({ key: key as Facet, count: conflict.facets[key as Facet] ?? 0 }));
}

/** Items grouped by their day (Europe/Amsterdam), newest day first, keeping their order. */
export function byDay<T extends { firstSeenAt: string }>(items: T[]): { day: string; items: T[] }[] {
  const out: { day: string; items: T[] }[] = [];
  for (const item of items) {
    const day = amsterdamDay(item.firstSeenAt);
    const last = out[out.length - 1];
    if (last && last.day === day) last.items.push(item);
    else out.push({ day, items: [item] });
  }
  return out;
}

const dayParts = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Amsterdam", year: "numeric", month: "2-digit", day: "2-digit" });

/** YYYY-MM-DD in Dutch time */
export function amsterdamDay(iso: string): string {
  return dayParts.format(new Date(iso));
}

/** The conflict whose topics hold this topic of Onderwerpen (the pill in the topic's panel). */
export function conflictOfTopic(conflicts: Conflict[], topicId: number): Conflict | null {
  return (
    sortConflicts(
      conflicts.filter((conflict) => conflict.topics.some((topic) => topic.id === topicId)),
      "nieuws",
    )[0] ?? null
  );
}

/** Where the globe looks for a conflict: its countries, else the countries involved. */
export function focusCountries(conflict: Conflict): string[] {
  return conflict.countries.length ? conflict.countries : conflict.involved.slice(0, 1);
}

/** "/conflicten/oekraine", keeping the demo in the address */
export function conflictHref(id: string, demo = false): string {
  return `/conflicten/${encodeURIComponent(id)}${demo ? "?demo=1" : ""}`;
}

/** The fixed dataset may be asked for with ?demo=1 outside production builds, or with the demo flag. */
export function demoAllowed(): boolean {
  return process.env.NEXT_PUBLIC_ENABLE_DEMO === "true" || process.env.NODE_ENV !== "production";
}
