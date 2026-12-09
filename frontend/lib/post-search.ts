/**
 * Vind meer op X (Story 14.50): a paying user or the admin lets the backend search posts about one
 * news item on X, Bluesky and Mastodon (minutes, one AI step). An access code with role admin or
 * pro, checked by the database (migration 032).
 *
 * The app queues a request in Supabase (request_post_search); the local backend runs it (job
 * "Post Searches"). What it keeps is published with the news, so every reader sees it at once;
 * every reader also sees that a search runs (post_search_for_event).
 */

import { rpcOrNull as rpc } from './rpc';

export type PostSearchStatus = 'wachtrij' | 'bezig' | 'klaar' | 'fout';

export interface PostSearch {
  id: number;
  event_id: number;
  status: PostSearchStatus;
  status_reason: string | null;
  /** Posts the search brought up (null until it is done) */
  found: number | null;
  /** Posts it put with the news */
  kept: number | null;
  /** Posts of this news that readers can see now */
  posts: number;
  created_at: string;
  finished_at: string | null;
}

export type PostSearchResult =
  | { ok: true; request: PostSearch }
  | { ok: false; reason: 'geen_toegang' | 'onbekend_event' | 'limiet' | 'druk' | 'niet_beschikbaar' };

export async function requestPostSearch(code: string, eventId: number): Promise<PostSearchResult> {
  const data = await rpc<{ ok: boolean; reason: string | null; request: PostSearch | null }>('request_post_search', {
    p_code: code,
    p_event_id: eventId,
  });
  if (!data) return { ok: false, reason: 'niet_beschikbaar' };
  return data.ok && data.request
    ? { ok: true, request: data.request }
    : { ok: false, reason: (data.reason as Exclude<PostSearchResult, { ok: true }>['reason']) ?? 'niet_beschikbaar' };
}

/** The latest search of this news, for every reader; null when there is none (or no migration). */
export async function postSearchForEvent(eventId: number): Promise<PostSearch | null> {
  return rpc<PostSearch>('post_search_for_event', { p_event_id: eventId });
}

/** A finished search counts for a day: the database gives it back instead of starting a new one */
export const POST_SEARCH_FRESH_MS = 24 * 60 * 60_000;

export const postSearchRunning = (request: PostSearch | null | undefined) =>
  request?.status === 'wachtrij' || request?.status === 'bezig';

export function postSearchFresh(request: PostSearch | null | undefined, now: number = Date.now()): boolean {
  return request?.status === 'klaar' && request.finished_at !== null && now - Date.parse(request.finished_at) < POST_SEARCH_FRESH_MS;
}

/** What a finished search brought, in the reader's words */
export function postSearchOutcome(request: PostSearch): string {
  const kept = request.kept ?? 0;
  if (kept > 0) return `${kept} ${kept === 1 ? 'bericht' : 'berichten'} gevonden.`;
  return (request.found ?? 0) > 0 ? 'Niets gevonden dat iets toevoegt.' : 'Geen berichten gevonden.';
}
