/**
 * Nog niet in de krant (Story 14.52): news no newspaper or news site brings, big or small, with
 * two independent other sources about it (the government and a talk show, a talk show and the
 * writer of a post). The backend
 * decides without AI (`backend/app/services/loose_items.py`) and sets `events.loose_since` and
 * `events.loose_sources`; with the switch in Beheer off no item has them and the block is gone.
 */

import useSWR from "swr";

import { listEvents, type EventListItem } from "@/lib/api";
import { getSupabase } from "@/lib/supabase";

/** Items in the block on the front page */
export const LOOSE_BLOCK_SIZE = 5;
/** The rule keeps an item at most a week; the list asks no more */
const LOOSE_DAYS = 8;

export interface LooseNote {
  since: string;
  sources: string[];
}

/** "De Dagelijkse Standaard en NieuwRechts", "Politie, GeenStijl en Buitenhof" */
export function sourcesLine(sources: string[]): string {
  const names = sources.filter((name) => name.trim());
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} en ${names[names.length - 1]}`;
}

export function looseNotes(rows: { id: number; loose_since: string | null; loose_sources: unknown }[]): Map<number, LooseNote> {
  const notes = new Map<number, LooseNote>();
  for (const row of rows) {
    if (!row.loose_since) continue;
    const sources = Array.isArray(row.loose_sources) ? row.loose_sources.filter((name): name is string => typeof name === "string") : [];
    notes.set(row.id, { since: row.loose_since, sources });
  }
  return notes;
}

export interface LooseItems {
  events: EventListItem[];
  notes: Map<number, LooseNote>;
}

/** The newest items that are not in the papers yet, with who brings each. */
export async function listLooseItems(limit = LOOSE_BLOCK_SIZE): Promise<LooseItems> {
  const since = new Date(Date.now() - LOOSE_DAYS * 86_400_000).toISOString();
  const { data, error } = await getSupabase()
    .from("events")
    .select("id, loose_since, loose_sources")
    .not("loose_since", "is", null)
    .is("archived_at", null)
    .gte("first_seen_at", since)
    .order("loose_since", { ascending: false })
    .limit(40);
  // Before migration 034 the column is not there: no block
  if (error || !data?.length) return { events: [], notes: new Map() };
  const notes = looseNotes(data as { id: number; loose_since: string | null; loose_sources: unknown }[]);
  const page = await listEvents({ looseOnly: true, startDate: since.slice(0, 10), limit: 40 });
  const events = (page.data ?? []).filter((event) => notes.has(event.id)).slice(0, limit);
  return { events, notes };
}

export function useLooseItems() {
  return useSWR("loose-items", () => listLooseItems(), { revalidateOnFocus: false, dedupingInterval: 60_000 });
}

/** Whether one news item is not in the papers yet (the event page). */
export async function getLooseNote(eventId: number): Promise<LooseNote | null> {
  const { data, error } = await getSupabase().from("events").select("id, loose_since, loose_sources").eq("id", eventId).limit(1);
  if (error || !data?.length) return null;
  return looseNotes(data as { id: number; loose_since: string | null; loose_sources: unknown }[]).get(eventId) ?? null;
}
