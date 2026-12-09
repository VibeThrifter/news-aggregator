/**
 * Tijdlijn (Epic 14): one time axis for this news. Background and earlier episodes of the same story
 * → this news (first article per outlet, moments from the analysis) → later episodes and what is
 * still to come.
 *
 * "Same story" replaces "Volg het spoor": a related event counts only when it shares people or
 * organisations; relations that are related by theme, category or country alone are dropped
 * (62% of all relations, and they mostly led to unrelated news). Other news that shares one name is
 * not followed here: the name itself opens "Ook in ander nieuws". Government and party documents
 * about the news stand at their own date: found in Bron (Story 14.29) or officielebekendmakingen.nl,
 * or linked by the articles (Story 14.31), with the outlets that link to them. Pure.
 */

import type { EventDocument, EventRelation, RelationReason } from "@/lib/types";

import { outletsLinking } from "./links";
import { headlineChanges, togetherClusters, type HeadlineChangeRow } from "./official";
import { firstReporters, parseTimelineTime } from "./timeline";
import { stripMarkdown } from "./summary";
import type { ExploreInput } from "./types";

/** A related event shares at least this many names (one a person or organisation) to be the same story */
export const SAME_STORY_MIN_SHARED = 2;
/** …and starts at most this far from this news */
export const SAME_STORY_MAX_DAYS = 14;
const DAY = 86_400_000;
/** A moment this long before the first or after the last article is not part of this news */
const NEWS_MARGIN = DAY;

const time = (value: string | null | undefined) => (value ? Date.parse(value) : Number.NaN);

export interface Episode {
  eventId: number;
  slug: string | null;
  title: string;
  firstSeenAt: string | null;
  articleCount: number | null;
}

export interface StoryThread {
  earlier: Episode[];
  /** Same story, around the same time (often the same news at another outlet) */
  alongside: Episode[];
  later: Episode[];
}

type EntityReason = Extract<RelationReason, { type: "entity" }>;

function isActor(reason: EntityReason): boolean {
  return reason.kind === "person" || reason.kind === "org" || reason.kind === "group";
}

/** People and organisations a relation shares (places only count towards "same story") */
function sharedEntities(relation: EventRelation): EntityReason[] {
  return (relation.reasons ?? []).filter((reason): reason is EntityReason => reason.type === "entity" && isActor(reason));
}

function sharedNames(relation: EventRelation): EntityReason[] {
  return (relation.reasons ?? []).filter((reason): reason is EntityReason => reason.type === "entity" && reason.kind !== "country");
}

/**
 * When this news started: its first Dutch article. The event's own start can be far off when an old
 * foreign article was attached to it.
 */
export function newsStart(input: Pick<ExploreInput, "event" | "articles">): number {
  const dutch = input.articles
    .filter((article) => !article.isInternational && article.publishedAt)
    .map((article) => Date.parse(article.publishedAt as string))
    .filter((t) => !Number.isNaN(t));
  return dutch.length ? Math.min(...dutch) : time(input.event.firstSeenAt);
}

function episode(relation: EventRelation): Episode {
  return {
    eventId: relation.related_event_id,
    slug: relation.related_slug ?? null,
    title: stripMarkdown(relation.related_title ?? ""),
    firstSeenAt: relation.related_first_seen_at ?? null,
    articleCount: relation.related_article_count ?? null,
  };
}

/** The other news items of this item's story (`events.story_id`, Story 14.54), each with a time */
function otherStoryItems(input: Pick<ExploreInput, "event" | "story">): Episode[] {
  return (input.story ?? []).filter((item) => item.eventId !== input.event.id && !Number.isNaN(time(item.firstSeenAt)));
}

/**
 * Earlier, simultaneous and later episodes of the same story. With a story of its own (Story 14.54)
 * these are the other items of that story; else related events that share people or organisations.
 */
export function storyThread(input: Pick<ExploreInput, "event" | "relations" | "articles" | "story">): StoryThread {
  const start = newsStart(input);
  const thread: StoryThread = { earlier: [], alongside: [], later: [] };
  const story = otherStoryItems(input);

  for (const item of story) {
    const t = time(item.firstSeenAt);
    const days = Number.isNaN(start) ? Number.POSITIVE_INFINITY : Math.abs(t - start) / DAY;
    if (days <= 1) thread.alongside.push(item);
    else if (t < start) thread.earlier.push(item);
    else thread.later.push(item);
  }

  for (const relation of story.length ? [] : (input.relations ?? [])) {
    // Theme, category, place or country alone, or one shared name: not the same story
    if (sharedEntities(relation).length === 0 || sharedNames(relation).length < SAME_STORY_MIN_SHARED) continue;
    const item = episode(relation);
    const t = time(item.firstSeenAt);
    const days = Number.isNaN(t) || Number.isNaN(start) ? Number.POSITIVE_INFINITY : Math.abs(t - start) / DAY;
    if (days > SAME_STORY_MAX_DAYS) continue;
    if (days <= 1) thread.alongside.push(item);
    else if (t < start) thread.earlier.push(item);
    else thread.later.push(item);
  }
  const byTime = (a: Episode, b: Episode) => (time(a.firstSeenAt) || 0) - (time(b.firstSeenAt) || 0);
  thread.earlier.sort(byTime);
  thread.alongside.sort(byTime);
  thread.later.sort(byTime);
  return thread;
}

/**
 * A row of this news: the first article of an outlet, a moment from the analysis, outlets that
 * published within two minutes (Story 14.35), an article that got another headline (Story 14.32),
 * or another episode or a document dated between the first and the last article
 */
export type ChronologyRow =
  | { kind: "publication"; t: number; outletKey: string; lagMinutes: number }
  | { kind: "moment"; t: number; headline: string; timelineIndex: number }
  | { kind: "together"; t: number; outletKeys: string[] }
  | { kind: "headline"; t: number; change: HeadlineChangeRow }
  | { kind: "talkshow"; t: number; articleId: number }
  | { kind: "episode"; t: number; episode: Episode }
  | { kind: "document"; t: number; document: EventDocument; linkedBy: string[] };

/**
 * A row before or after this news: a moment from the analysis, another episode of the story, a
 * document, or a headline changed later
 */
export type StoryRow =
  | { kind: "moment"; t: number; yearOnly: boolean; headline: string; timelineIndex: number }
  | { kind: "episode"; t: number; episode: Episode }
  | { kind: "document"; t: number; document: EventDocument; linkedBy: string[] }
  | { kind: "headline"; t: number; change: HeadlineChangeRow };

/** Rows at the same minute: a moment, then the outlets together, their articles, a new headline */
const ROW_ORDER: Record<ChronologyRow["kind"], number> = { moment: 0, document: 1, together: 2, publication: 3, talkshow: 4, episode: 5, headline: 6 };

/** What kind of document it is, by Bron's collection */
const DOCUMENT_KIND: Record<string, string> = {
  openbesluitvorming: "Raadsstuk",
  poliflw: "Partijnieuws",
  woogle: "Woo-stuk",
  oor: "Woo-stuk",
  cvdr: "Regelgeving",
  obk: "Bekendmaking",
};

/**
 * Rows that carry their own kind (doc_type): Kamerstukken, documents the articles link to,
 * Kamervragen that cite an article (Story 14.33), press releases (Story 14.34) and posts on X,
 * Bluesky and Mastodon (Story 14.50: "Bericht op X · SGP")
 */
const OWN_KIND = new Set(["officielebekendmakingen", "link", "kamervragen", "persbericht", "x", "bluesky", "mastodon"]);

/** "Raadsstuk · Rotterdam", "Motie · Tweede Kamer", "Rijksoverheid" (a page an article links to) */
export function documentLabel(document: Pick<EventDocument, "source" | "location" | "doc_type">): string {
  const kind = DOCUMENT_KIND[document.source] ?? (OWN_KIND.has(document.source) ? document.doc_type?.trim() : "Overheidsstuk");
  return [kind, document.location?.trim()].filter(Boolean).join(" · ") || "Overheidsstuk";
}

export interface Chronology {
  /** Background and earlier episodes of the story, oldest first */
  before: StoryRow[];
  /** This news: first article per outlet and moments from the analysis, in time order */
  rows: ChronologyRow[];
  /** Later episodes and moments after this news (also the ones still to come), oldest first */
  after: StoryRow[];
  /** From the first to the last article of this news */
  span: { start: number; end: number };
}

/** Where a moment goes on the axis: before this news, in it, or after it. */
export function partOf(t: number, span: Chronology["span"]): "before" | "news" | "after" {
  if (t < span.start - NEWS_MARGIN) return "before";
  if (t > span.end + NEWS_MARGIN) return "after";
  return "news";
}

/**
 * This news on one axis: the story before it (background moments, earlier episodes), its
 * publications (with delay) and moments, and the story after it (later episodes, what is to come).
 * Every moment at its own date, also the ones after the last article.
 */
export function chronology(input: ExploreInput): Chronology {
  const published = input.articles.map((article) => time(article.publishedAt)).filter((t) => !Number.isNaN(t));
  const first = published.length ? Math.min(...published) : time(input.event.firstSeenAt);
  const span = { start: first, end: published.length ? Math.max(...published) : first };
  const result: Chronology = {
    before: [],
    rows: firstReporters(input, { includeInternational: true }).map((entry) => ({
      kind: "publication",
      t: Date.parse(entry.publishedAt as string),
      outletKey: entry.outletKey,
      lagMinutes: entry.lagMinutes,
    })),
    after: [],
    span,
  };

  (input.insight?.timeline ?? []).forEach((item, timelineIndex) => {
    if (!item.headline?.trim()) return;
    const parsed = parseTimelineTime(item.time, item.headline);
    if (!parsed.date) return;
    const t = parsed.date.getTime();
    const part = partOf(t, span);
    // A year alone ("2019") is never a moment of this news
    if (part === "news" && !parsed.yearOnly) result.rows.push({ kind: "moment", t, headline: item.headline, timelineIndex });
    else result[part === "after" ? "after" : "before"].push({ kind: "moment", t, yearOnly: parsed.yearOnly, headline: item.headline, timelineIndex });
  });

  // Before the first Dutch article, between it and the last article (on the black line, in time
  // order with the publications), or after the last article
  const thread = storyThread(input);
  const newsAt = newsStart(input);
  const place = (row: Extract<StoryRow, { kind: "episode" | "document" }>) => {
    if (row.t < newsAt) result.before.push(row);
    else if (row.t > span.end) result.after.push(row);
    else result.rows.push(row);
  };
  for (const episode of [...thread.earlier, ...thread.alongside, ...thread.later]) {
    place({ kind: "episode", t: time(episode.firstSeenAt), episode });
  }
  // A document without a date has no place on the axis
  for (const document of input.documents ?? []) {
    const t = time(document.published_at);
    if (!Number.isNaN(t)) place({ kind: "document", t, document, linkedBy: outletsLinking(input.articles, document.url) });
  }

  // Outlets that published within two minutes (Story 14.35)
  for (const cluster of togetherClusters(input)) {
    result.rows.push({ kind: "together", t: cluster.t, outletKeys: cluster.outletKeys });
  }
  // A talk show discusses this news (Story 14.46): when its video was published
  for (const article of input.articles) {
    const t = article.talkshow ? time(article.publishedAt) : NaN;
    if (!Number.isNaN(t)) result.rows.push({ kind: "talkshow", t, articleId: article.id });
  }
  // A new headline above an article (Story 14.32): in this news, or after it
  for (const change of headlineChanges(input.articles)) {
    if (partOf(change.t, span) === "after") result.after.push({ kind: "headline", t: change.t, change });
    else result.rows.push({ kind: "headline", t: change.t, change });
  }

  const byTime = (a: { t: number }, b: { t: number }) => a.t - b.t;
  result.before.sort(byTime);
  result.after.sort(byTime);
  // A moment before the article that reports it
  result.rows.sort((a, b) => a.t - b.t || ROW_ORDER[a.kind] - ROW_ORDER[b.kind]);
  return result;
}
