/**
 * Onderwerpen: de atlas van het nieuws (Story 14.55).
 *
 * The backend makes the topics once (a strict graph of the news, checked and named by a small AI
 * model, `backend/app/services/event_atlas.py`) and gives every news item a fixed place on the map.
 * This module fetches the map in one request (`atlas_points`), the topics, the items of one topic,
 * and searches. Pure helpers below the fetchers.
 */

import { getSupabase } from "@/lib/supabase";
import { rpcOrNull } from "@/lib/rpc";

/** One dot: [event_id, x, y, topic_id, day (yyyymmdd), outlet_count] */
export type AtlasPointRow = [number, number, number, number | null, number, number];

export interface AtlasPoint {
  id: number;
  x: number;
  y: number;
  topic: number | null;
  day: number;
  outlets: number;
}

export interface AtlasTopic {
  id: number;
  level: 1 | 2;
  parentId: number | null;
  label: string;
  kind: string | null;
  names: string[];
  count: number;
  firstSeenAt: string | null;
  lastSeenAt: string | null;
  x: number | null;
  y: number | null;
  near: { id: number; score: number }[];
}

export interface AtlasItem {
  id: number;
  title: string;
  slug: string | null;
  firstSeenAt: string;
  outlets: string[];
  outletCount: number;
  followsId: number | null;
  /** The picture of its first Dutch article (a link) */
  imageUrl: string | null;
  /** The item still has its page on the website (news of the last weeks) */
  online: boolean;
}

export interface Atlas {
  points: AtlasPoint[];
  topics: AtlasTopic[];
}

interface TopicRow {
  id: number;
  level: number;
  parent_id: number | null;
  label: string;
  kind: string | null;
  names: string[] | null;
  item_count: number;
  first_seen_at: string | null;
  last_seen_at: string | null;
  x: number | null;
  y: number | null;
  near: { id: number; score: number }[] | null;
}

export function toPoint(row: AtlasPointRow): AtlasPoint {
  return { id: row[0], x: row[1], y: row[2], topic: row[3], day: row[4], outlets: row[5] };
}

export function toTopic(row: TopicRow): AtlasTopic {
  return {
    id: row.id,
    level: row.level === 1 ? 1 : 2,
    parentId: row.parent_id,
    label: row.label,
    kind: row.kind,
    names: row.names ?? [],
    count: row.item_count,
    firstSeenAt: row.first_seen_at,
    lastSeenAt: row.last_seen_at,
    x: row.x,
    y: row.y,
    near: row.near ?? [],
  };
}

/** The whole map; null when the atlas is not there (migration not run, or nothing built). */
export async function fetchAtlas(): Promise<Atlas | null> {
  const [rows, topics] = await Promise.all([
    rpcOrNull<AtlasPointRow[]>("atlas_points", {}),
    getSupabase()
      .from("atlas_topics")
      .select("id, level, parent_id, label, kind, names, item_count, first_seen_at, last_seen_at, x, y, near"),
  ]);
  if (!rows || !rows.length || topics.error) return null;
  return { points: rows.map(toPoint), topics: (topics.data as TopicRow[]).map(toTopic) };
}

/** The items of one topic, oldest first, with whether they still have a page. */
export async function fetchTopicItems(topicId: number): Promise<AtlasItem[]> {
  const { data, error } = await getSupabase()
    .from("event_atlas")
    .select("event_id, title, slug, first_seen_at, outlets, outlet_count, follows_event_id, image_url")
    .eq("topic_id", topicId)
    .order("first_seen_at", { ascending: true })
    .limit(1000);
  if (error) throw new Error(error.message);
  const rows = (data ?? []) as {
    event_id: number;
    title: string;
    slug: string | null;
    first_seen_at: string;
    outlets: string[] | null;
    outlet_count: number;
    follows_event_id: number | null;
    image_url: string | null;
  }[];
  const online = await onlineIds(rows.map((row) => row.event_id));
  return rows.map((row) => ({
    id: row.event_id,
    title: row.title,
    slug: row.slug,
    firstSeenAt: row.first_seen_at,
    outlets: row.outlets ?? [],
    outletCount: row.outlet_count,
    followsId: row.follows_event_id,
    imageUrl: row.image_url ?? null,
    online: online.has(row.event_id),
  }));
}

/** One item of the map (a tap on a grey dot). */
export async function fetchAtlasItem(eventId: number): Promise<AtlasItem | null> {
  const { data, error } = await getSupabase()
    .from("event_atlas")
    .select("event_id, title, slug, first_seen_at, outlets, outlet_count, follows_event_id, image_url")
    .eq("event_id", eventId)
    .maybeSingle();
  if (error || !data) return null;
  const online = await onlineIds([eventId]);
  return {
    id: data.event_id,
    title: data.title,
    slug: data.slug,
    firstSeenAt: data.first_seen_at,
    outlets: data.outlets ?? [],
    outletCount: data.outlet_count,
    followsId: data.follows_event_id,
    imageUrl: data.image_url ?? null,
    online: online.has(eventId),
  };
}

async function onlineIds(ids: number[]): Promise<Set<number>> {
  const out = new Set<number>();
  for (let start = 0; start < ids.length; start += 200) {
    const { data } = await getSupabase().from("events").select("id").in("id", ids.slice(start, start + 200));
    for (const row of (data ?? []) as { id: number }[]) out.add(row.id);
  }
  return out;
}

/** The topic of a news item (the door from the event page), or null. */
export async function fetchEventTopic(eventId: number): Promise<{ id: number; label: string } | null> {
  const { data, error } = await getSupabase()
    .from("event_atlas")
    .select("topic_id")
    .eq("event_id", eventId)
    .maybeSingle();
  if (error || !data?.topic_id) return null;
  const topic = await getSupabase().from("atlas_topics").select("id, label").eq("id", data.topic_id).maybeSingle();
  return topic.data ? { id: topic.data.id, label: topic.data.label } : null;
}

/** The topics with the most news in the last week of the map, for the front page. */
export async function fetchRecentTopics(): Promise<{ id: number; label: string; count: number }[]> {
  const { data, error } = await getSupabase()
    .from("event_atlas")
    .select("topic_id, first_seen_at")
    .not("topic_id", "is", null)
    .order("first_seen_at", { ascending: false })
    .limit(500);
  if (error || !data?.length) return [];
  const recent = recentTopics(data as { topic_id: number; first_seen_at: string }[]);
  if (!recent.length) return [];
  const topics = await getSupabase()
    .from("atlas_topics")
    .select("id, label")
    .in(
      "id",
      recent.map((row) => row.id),
    );
  const labels = new Map(((topics.data ?? []) as { id: number; label: string }[]).map((row) => [row.id, row.label]));
  return recent.filter((row) => labels.has(row.id)).map((row) => ({ ...row, label: labels.get(row.id)! }));
}

/**
 * Topics by their items in the `days` days up to the newest topic item (not up to today: while the
 * news is paused the newest item is older), most first; at least `min` items, at most `max` topics.
 */
export function recentTopics(
  rows: { topic_id: number; first_seen_at: string }[],
  days = 7,
  min = 2,
  max = 8,
): { id: number; count: number }[] {
  if (!rows.length) return [];
  const newest = Math.max(...rows.map((row) => new Date(row.first_seen_at).getTime()));
  const from = newest - days * 86400000;
  const counts = new Map<number, number>();
  for (const row of rows) {
    if (new Date(row.first_seen_at).getTime() >= from) counts.set(row.topic_id, (counts.get(row.topic_id) ?? 0) + 1);
  }
  return [...counts.entries()]
    .filter(([, count]) => count >= min)
    .sort((a, b) => b[1] - a[1] || a[0] - b[0])
    .slice(0, max)
    .map(([id, count]) => ({ id, count }));
}

/** Whether the atlas has topics (the link in the masthead). */
export async function atlasExists(): Promise<boolean> {
  const { count, error } = await getSupabase()
    .from("atlas_topics")
    .select("id", { count: "exact", head: true })
    .eq("level", 2);
  return !error && (count ?? 0) > 0;
}

/** Item ids whose title holds the query. */
export async function searchAtlas(query: string): Promise<Set<number>> {
  const q = fold(query).trim();
  if (q.length < 2) return new Set();
  const result = await rpcOrNull<{ items: number[] }>("atlas_search", { q });
  return new Set(result?.items ?? []);
}

// ------------------------------------------------------------------ pure helpers

/** Lower case without accents: "Oekraïne" -> "oekraine". */
export function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
}

/** Topics whose name holds the query. */
export function matchTopics(topics: AtlasTopic[], query: string): AtlasTopic[] {
  const q = fold(query).trim();
  if (q.length < 2) return [];
  return topics.filter((topic) => topic.level === 2 && fold(topic.label).includes(q));
}

/** Topics ordered by the number of hits among their items, most first. */
export function topicsByHits(points: AtlasPoint[], hits: Set<number>): { topic: number; hits: number }[] {
  const counts = new Map<number, number>();
  for (const point of points) {
    if (point.topic !== null && hits.has(point.id)) counts.set(point.topic, (counts.get(point.topic) ?? 0) + 1);
  }
  return [...counts.entries()].map(([topic, n]) => ({ topic, hits: n })).sort((a, b) => b.hits - a.hits);
}

export function dayToDate(day: number): Date {
  return new Date(Date.UTC(Math.floor(day / 10000), (Math.floor(day / 100) % 100) - 1, day % 100));
}

export function dateToDay(date: Date): number {
  return date.getUTCFullYear() * 10000 + (date.getUTCMonth() + 1) * 100 + date.getUTCDate();
}

/**
 * The periods worth a place on the time bar: at least `minShare` of all items (a few items carry a
 * wrong old date, 2014-2025, and would each make a period).
 */
export function mainPeriods(days: number[], minShare = 0.01): { from: number; to: number; count: number }[] {
  const min = Math.max(1, days.length * minShare);
  return periods(days).filter((span) => span.count >= min);
}

/** The stretches of days with news; a gap of more than `gapDays` days starts a new period. */
export function periods(days: number[], gapDays = 2): { from: number; to: number; count: number }[] {
  const sorted = [...new Set(days)].sort((a, b) => a - b);
  const counts = new Map<number, number>();
  for (const day of days) counts.set(day, (counts.get(day) ?? 0) + 1);
  const out: { from: number; to: number; count: number }[] = [];
  for (const day of sorted) {
    const last = out[out.length - 1];
    if (last && (dayToDate(day).getTime() - dayToDate(last.to).getTime()) / 86400000 <= gapDays) {
      last.to = day;
      last.count += counts.get(day) ?? 0;
    } else {
      out.push({ from: day, to: day, count: counts.get(day) ?? 0 });
    }
  }
  return out;
}

/** The topic with the most items in the last `days` days of the map (the topic shown first). */
export function busiestRecent(points: AtlasPoint[], days = 7): number | null {
  const inTopic = points.filter((point) => point.topic !== null);
  if (!inTopic.length) return null;
  // the last week with topics (loose news may be newer)
  const last = Math.max(...inTopic.map((point) => point.day));
  const from = dateToDay(new Date(dayToDate(last).getTime() - days * 86400000));
  const counts = new Map<number, number>();
  for (const point of points) {
    if (point.topic !== null && point.day > from) counts.set(point.topic, (counts.get(point.topic) ?? 0) + 1);
  }
  let best: number | null = null;
  let bestCount = 0;
  for (const [topic, count] of counts) {
    if (count > bestCount || (count === bestCount && best !== null && topic < best)) {
      best = topic;
      bestCount = count;
    }
  }
  return best;
}

/**
 * The days of a topic without the strays at its start: a few items carry a wrong old date (an old
 * page read again) and would stretch the time line over years. A leading item more than
 * `gapDays` before the next one is left out, as long as at least three stay.
 */
export function mainSpan<T>(items: T[], day: (item: T) => number, gapDays = 90): T[] {
  const sorted = [...items].sort((a, b) => day(a) - day(b));
  while (
    sorted.length > 3 &&
    (dayToDate(day(sorted[1])).getTime() - dayToDate(day(sorted[0])).getTime()) / 86400000 > gapDays
  ) {
    sorted.shift();
  }
  return sorted;
}

const MONTHS = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];

/** "18 nov 2026" */
export function dayLabel(day: number, withYear = true): string {
  const date = dayToDate(day);
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]}${withYear ? ` ${date.getUTCFullYear()}` : ""}`;
}

/** "3 okt – 18 nov 2026", "18 nov 2026" */
export function spanLabel(from: number, to: number): string {
  if (from === to) return dayLabel(from);
  const sameYear = Math.floor(from / 10000) === Math.floor(to / 10000);
  return `${dayLabel(from, !sameYear)} – ${dayLabel(to)}`;
}

export function isoToDay(iso: string): number {
  const date = new Date(iso);
  const local = new Date(date.toLocaleString("en-US", { timeZone: "Europe/Amsterdam" }));
  return local.getFullYear() * 10000 + (local.getMonth() + 1) * 100 + local.getDate();
}
