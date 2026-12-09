/**
 * Doorzoeken in rondes (Story 14.53): what the analysis leaves open (a party that does not speak,
 * a claim without support, missing context, a contradiction) is a question the backend looks up:
 * in the own articles, in documents and press releases, in posts and on Google. Every reader sees
 * what was looked up and what it brought (`event_questions`, read-only for the website).
 *
 * A paying user or the admin starts a round for one news item (request_research); the local
 * backend runs it, and every reader sees that it runs (research_request_for_event).
 */

import { rpcOrNull as rpc } from './rpc';
import { getSupabase } from './supabase';

export type QuestionKind = 'stem' | 'bewering' | 'context' | 'tegenspraak';
export type QuestionStatus = 'open' | 'gevonden' | 'niets' | 'beantwoord';
export type ResearchRoute = 'own' | 'documents' | 'posts' | 'gemini';

export interface RouteTry {
  route: ResearchRoute;
  found: number;
  at: string;
  note?: string;
}

export interface ResearchFind {
  route: ResearchRoute;
  url: string;
  title: string;
  source: string;
  note: string;
  kind: 'artikel' | 'stuk' | 'bericht';
  /** It became a source of the news item */
  added: boolean;
}

export interface EventQuestion {
  id: number;
  event_id: number;
  kind: QuestionKind;
  /** The missing party, the claim, the missing context or the contradiction's topic, as the analysis words it */
  question: string;
  details: Record<string, unknown> | null;
  priority: number;
  status: QuestionStatus;
  round: number;
  routes: RouteTry[];
  found: ResearchFind[];
  searched_at: string | null;
}

const list = <T,>(value: unknown): T[] => (Array.isArray(value) ? (value as T[]) : []);

/** The questions of this news that were looked up, the most important first; none when the table is not there. */
export async function questionsForEvent(eventId: number): Promise<EventQuestion[]> {
  try {
    const { data, error } = await getSupabase()
      .from('event_questions')
      .select('id, event_id, kind, question, details, priority, status, round, routes, found, searched_at')
      .eq('event_id', eventId)
      .neq('status', 'open')
      .order('priority', { ascending: false })
      .order('id', { ascending: true });
    if (error || !data) return [];
    return (data as EventQuestion[]).map((row) => ({ ...row, routes: list<RouteTry>(row.routes), found: list<ResearchFind>(row.found) }));
  } catch {
    return [];
  }
}

export type ResearchStatus = 'wachtrij' | 'bezig' | 'klaar' | 'fout';

export interface ResearchRequest {
  id: number;
  event_id: number;
  status: ResearchStatus;
  status_reason: string | null;
  /** Questions the round looked up (null until it is done) */
  questions: number | null;
  /** Questions it found something for */
  found: number | null;
  /** Looked-up questions of this news that readers can see now */
  searched: number;
  created_at: string;
  finished_at: string | null;
}

export type ResearchResult =
  | { ok: true; request: ResearchRequest }
  | { ok: false; reason: 'geen_toegang' | 'onbekend_event' | 'limiet' | 'druk' | 'niet_beschikbaar' };

export async function requestResearch(code: string, eventId: number): Promise<ResearchResult> {
  const data = await rpc<{ ok: boolean; reason: string | null; request: ResearchRequest | null }>('request_research', {
    p_code: code,
    p_event_id: eventId,
  });
  if (!data) return { ok: false, reason: 'niet_beschikbaar' };
  return data.ok && data.request
    ? { ok: true, request: data.request }
    : { ok: false, reason: (data.reason as Exclude<ResearchResult, { ok: true }>['reason']) ?? 'niet_beschikbaar' };
}

/** The latest round of this news, for every reader; null when there is none (or no migration). */
export async function researchRequestForEvent(eventId: number): Promise<ResearchRequest | null> {
  try {
    return await rpc<ResearchRequest>('research_request_for_event', { p_event_id: eventId });
  } catch {
    return null;
  }
}

/** A finished round counts for a day */
export const RESEARCH_FRESH_MS = 24 * 60 * 60_000;

export const researchRunning = (request: ResearchRequest | null | undefined) =>
  request?.status === 'wachtrij' || request?.status === 'bezig';

export function researchFresh(request: ResearchRequest | null | undefined, now: number = Date.now()): boolean {
  return request?.status === 'klaar' && request.finished_at !== null && now - Date.parse(request.finished_at) < RESEARCH_FRESH_MS;
}

const questionCount = (n: number) => `${n} ${n === 1 ? 'vraag' : 'vragen'}`;

/** What a finished round brought, in the reader's words */
export function researchOutcome(request: Pick<ResearchRequest, 'questions' | 'found'>): string {
  const questions = request.questions ?? 0;
  if (questions === 0) return 'Er stond niets meer open.';
  return `${questionCount(questions)} nagezocht, ${request.found ?? 0} met een vondst.`;
}

/** Where a question is looked up */
export const ROUTE_LABELS: Record<ResearchRoute, string> = {
  own: 'eigen artikelen',
  documents: 'stukken en persberichten',
  posts: 'X, Bluesky en Mastodon',
  gemini: 'Google',
};

export const routeLabel = (route: string): string => ROUTE_LABELS[route as ResearchRoute] ?? route;

/** "NOS", "NOS en AD", "NOS, AD en Trouw" */
function join(names: readonly string[]): string {
  if (names.length <= 1) return names[0] ?? '';
  return `${names.slice(0, -1).join(', ')} en ${names[names.length - 1]}`;
}

const distinct = (values: readonly (string | null | undefined)[]): string[] =>
  Array.from(new Set(values.map((value) => value?.trim() ?? '').filter(Boolean)));

/** A question with something found for it */
export const hasFind = (question: Pick<EventQuestion, 'status'>): boolean =>
  question.status === 'gevonden' || question.status === 'beantwoord';

/**
 * The places a question was looked up, each once, in the order they were tried. A place that
 * could not be searched (a day limit, a failure: it carries a note) is not one.
 */
export const routesTried = (question: Pick<EventQuestion, 'routes'>): string[] =>
  distinct((question.routes ?? []).filter((entry) => !(entry as { note?: string } | null)?.note).map((entry) => entry?.route));

/** What looking up a question brought, in one line; empty for a question that is still open. */
export function researchLine(question: Pick<EventQuestion, 'status' | 'routes' | 'found'>): string {
  if (hasFind(question)) {
    const sources = distinct((question.found ?? []).map((find) => find?.source));
    // A find without a named source: where it was found
    const places = sources.length ? sources : distinct((question.routes ?? []).filter((entry) => entry?.found > 0).map((entry) => routeLabel(entry.route)));
    return places.length ? `Nagezocht: gevonden bij ${join(places)}` : 'Nagezocht: gevonden';
  }
  if (question.status !== 'niets') return '';
  const tried = routesTried(question).length;
  if (tried === 0) return 'Nagezocht, niets gevonden';
  return `Nagezocht op ${tried} ${tried === 1 ? 'plek' : 'plekken'}, niets gevonden`;
}

/** The looked-up questions of these kinds, in the order given */
export function questionsOfKinds(questions: readonly EventQuestion[], kinds: readonly QuestionKind[]): EventQuestion[] {
  return questions.filter((question) => question.status !== 'open' && kinds.includes(question.kind));
}

export interface ResearchRound {
  round: number;
  /** When its last question was looked up */
  t: number;
  questions: number;
  found: number;
}

/** One row per round for the Tijdlijn, the earliest first; a question without a moment counts in no round. */
export function researchRounds(questions: readonly EventQuestion[]): ResearchRound[] {
  const rounds = new Map<number, ResearchRound>();
  for (const question of questions) {
    if (question.status === 'open' || !question.searched_at) continue;
    const t = Date.parse(question.searched_at);
    if (Number.isNaN(t)) continue;
    const row = rounds.get(question.round) ?? { round: question.round, t, questions: 0, found: 0 };
    row.t = Math.max(row.t, t);
    row.questions += 1;
    if (hasFind(question)) row.found += 1;
    rounds.set(question.round, row);
  }
  return Array.from(rounds.values()).sort((a, b) => a.t - b.t || a.round - b.round);
}

export const roundLine = (round: Pick<ResearchRound, 'questions' | 'found'>): string =>
  `Nagezocht: ${questionCount(round.questions)}, ${round.found} met een vondst`;
