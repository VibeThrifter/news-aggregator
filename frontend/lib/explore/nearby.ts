/**
 * Dichtbij dit nieuws: other news items close to this news that are not in its story, so a reader
 * can dig through the whole affair. Taken from the related events (`event_relations`, Epic 11) of
 * this item and of every item of its story: what lies near several of them comes first.
 *
 * A related event counts when the text is close and it shares a name (topic ≥ 0.75), or when it
 * shares at least two names, one a person or organisation. Country, category or theme alone is
 * not enough (that mostly led to unrelated news, see `chronology.ts`). Pure.
 */

import type { EventRelation, RelationReason } from "@/lib/types";

import { stripMarkdown } from "./summary";

/** Topic similarity that, with one shared name, makes a related event close */
export const NEARBY_MIN_TOPIC = 0.75;
/** Days around this news (or its story) that count as "the same days" */
export const NEARBY_DAYS = 7;
/** At most this many items further away in time */
export const NEARBY_FURTHER_MAX = 6;
/** Each further item of the story that lies near a related event adds this to its rank */
const SEEN_BONUS = 0.03;
const DAY = 86_400_000;

export interface NearbyItem {
  eventId: number;
  slug: string | null;
  title: string;
  firstSeenAt: string | null;
  articleCount: number | null;
  rank: number;
}

export interface Nearby {
  /** Within `NEARBY_DAYS` of this news or its story, closest first */
  near: NearbyItem[];
  /** Further away in time, closest first */
  further: NearbyItem[];
}

/** A relation with the news item it was computed for (this item or another item of its story) */
export type SourcedRelation = EventRelation & { event_id: number };

type EntityReason = Extract<RelationReason, { type: "entity" }>;

const ACTOR = new Set(["person", "org", "group"]);

function entities(relation: EventRelation): EntityReason[] {
  return (relation.reasons ?? []).filter((reason): reason is EntityReason => reason.type === "entity" && reason.kind !== "country");
}

function topic(relation: EventRelation): number {
  const reason = (relation.reasons ?? []).find((item) => item.type === "topic");
  return reason && reason.type === "topic" ? reason.similarity : 0;
}

/** Close enough to dig into: a close text with a shared name, or two shared names with an actor */
export function isNearby(relation: EventRelation): boolean {
  const names = entities(relation);
  const actors = names.filter((reason) => ACTOR.has(reason.kind)).length;
  return (topic(relation) >= NEARBY_MIN_TOPIC && names.length >= 1) || (actors >= 1 && names.length >= 2);
}

/** "Yeşilgöz noemt Rusland 'onze vijand'" and "Yesilgöz noemt …" are one item for the reader */
function titleKey(title: string): string {
  return title
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

const time = (value: string | null | undefined) => (value ? Date.parse(value) : Number.NaN);

/**
 * The items near this news. `exclude` holds this item, its story and the items that already stand
 * as episodes; `existing`, when given, the items that can be opened (older news is not published).
 * `span` is the time of this news or its story (first to last start).
 */
export function nearbyNews(
  relations: SourcedRelation[],
  options: { exclude: Set<number>; span: { start: number; end: number }; existing?: Set<number> },
): Nearby {
  const byEvent = new Map<number, { relation: EventRelation; best: number; from: Set<number> }>();
  for (const relation of relations) {
    const id = relation.related_event_id;
    if (options.exclude.has(id) || (options.existing && !options.existing.has(id))) continue;
    if (!isNearby(relation)) continue;
    const entry = byEvent.get(id) ?? { relation, best: -1, from: new Set<number>() };
    if (relation.score > entry.best) {
      entry.best = relation.score;
      entry.relation = relation;
    }
    entry.from.add(relation.event_id);
    byEvent.set(id, entry);
  }

  const items: NearbyItem[] = Array.from(byEvent.entries()).map(([eventId, entry]) => ({
    eventId,
    slug: entry.relation.related_slug ?? null,
    title: stripMarkdown(entry.relation.related_title ?? "").trim(),
    firstSeenAt: entry.relation.related_first_seen_at ?? null,
    articleCount: entry.relation.related_article_count ?? null,
    rank: entry.best + SEEN_BONUS * (entry.from.size - 1),
  }));

  items.sort((a, b) => b.rank - a.rank);
  const seen = new Set<string>();
  const near: NearbyItem[] = [];
  const further: NearbyItem[] = [];
  for (const item of items) {
    if (!item.title) continue;
    const key = titleKey(item.title);
    if (seen.has(key)) continue;
    seen.add(key);
    const t = time(item.firstSeenAt);
    const inDays =
      !Number.isNaN(t) &&
      !Number.isNaN(options.span.start) &&
      t >= options.span.start - NEARBY_DAYS * DAY &&
      t <= (Number.isNaN(options.span.end) ? options.span.start : options.span.end) + NEARBY_DAYS * DAY;
    if (inDays) near.push(item);
    else if (further.length < NEARBY_FURTHER_MAX) further.push(item);
  }
  return { near, further };
}
