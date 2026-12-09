/**
 * An item whose articles all moved to another item (events.merged_into_event_id, Story 14.54): its
 * page goes to that item. Pure apart from the lookup it is given.
 */

/** Steps followed from a merged item */
export const MERGE_HOPS = 3;

export interface MergeRow {
  id: number;
  slug: string | null;
  merged_into_event_id: number | null;
}

/** One item by id (digits) or slug, or null when there is none */
export type MergeLookup = (identifier: string) => Promise<MergeRow | null>;

/**
 * The page of the item at the end of the merges, or null: when the item was not merged, the target
 * is gone, the chain loops or is longer than `hops`, or a lookup fails. Only an item that was not
 * merged itself is a target, so two pages never send each other on.
 */
export async function followMerges(identifier: string, lookup: MergeLookup, hops: number = MERGE_HOPS): Promise<string | null> {
  try {
    let row = await lookup(identifier);
    if (!row) return null;
    const seen = new Set<number>([row.id]);
    let steps = 0;
    while (row.merged_into_event_id != null) {
      if (steps >= hops) return null;
      const next: MergeRow | null = await lookup(String(row.merged_into_event_id));
      if (!next || seen.has(next.id)) return null;
      seen.add(next.id);
      row = next;
      steps += 1;
    }
    return steps ? `/event/${encodeURIComponent(row.slug ?? String(row.id))}` : null;
  } catch {
    return null;
  }
}
