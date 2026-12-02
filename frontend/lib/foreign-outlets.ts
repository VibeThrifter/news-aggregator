/**
 * Buitenlandse blik (Story 9.8): a reader picks foreign outlets that the backend reads through
 * their own feed (Al Jazeera, ...). The front page then holds only the news those outlets write
 * about too. The choice stays on this device; nobody else sees it.
 */

import type { EventListItem } from "./types";

const STORAGE_KEY = "newsagg.foreign-outlets";

/** The outlets this device chose (none when storage is blocked or empty). */
export function readForeignOutlets(): string[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((name): name is string => typeof name === "string" && name.trim() !== "") : [];
  } catch {
    return [];
  }
}

export function storeForeignOutlets(names: string[]): void {
  try {
    if (names.length) window.localStorage.setItem(STORAGE_KEY, JSON.stringify(names));
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Private window or blocked storage: the choice holds until the page is closed
  }
}

/** The outlets with a feed of their own among these news items, alphabetical. */
export function feedOutlets(events: EventListItem[]): string[] {
  const names = new Set<string>();
  for (const event of events) {
    for (const entry of event.source_breakdown ?? []) {
      if (entry.from_feed) names.add(entry.source);
    }
  }
  return Array.from(names).sort((a, b) => a.localeCompare(b, "nl"));
}

/** "Al Jazeera", "Al Jazeera of BBC", "Al Jazeera, BBC of DW". */
export function outletList(names: string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} of ${names[names.length - 1]}`;
}
