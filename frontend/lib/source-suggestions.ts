/**
 * Bron voorstellen (Story 14.42): a reader who misses a newspaper or website gives its web address;
 * others who miss it too join with one tap. No AI and no accounts: the random token of this device
 * (lib/shared.ts) makes a request its own. Only the domain is public, never a reason. The database
 * decides the rest (migration 027): limits, what counts as a web address, and that others only see
 * a site the backend reached.
 */

import { rpcOrNull as rpc } from './rpc';
import { deviceToken } from './shared';

export interface SourceSuggestion {
  domain: string;
  /** How many readers asked for it */
  votes: number;
  status: 'open' | 'toegevoegd' | 'afgewezen';
  /** Asked for from this device */
  mine: boolean;
}

/** What the admin sees: the readers' reasons and what the backend found on the site. */
export interface SourceSuggestionAdmin {
  domain: string;
  votes: number;
  status: SourceSuggestion['status'];
  checked_at: string | null;
  reachable: boolean | null;
  feed_url: string | null;
  feed_items: number | null;
  /** Words of the newest article's text (a paywall leaves few) */
  text_words: number | null;
  check_note: string | null;
  created_at: string;
  notes: string[];
}

export type SuggestFailure = 'geen_apparaat' | 'ongeldig' | 'volgen_we_al' | 'limiet' | 'druk' | 'niet_beschikbaar';
export type SuggestResult = { ok: true; suggestion: SourceSuggestion } | { ok: false; reason: SuggestFailure };
export type SuggestionAction = 'toegevoegd' | 'afgewezen' | 'open' | 'opnieuw' | 'verwijder';

/** The domain in what a reader typed ("https://www.FTM.nl/artikelen" → "ftm.nl"); null when it is no web address. */
export function suggestionDomain(input: string): string | null {
  const domain = input
    .trim()
    .toLowerCase()
    .replace(/^[a-z][a-z0-9+.-]*:\/\//, '')
    .replace(/[/?#].*$/, '')
    .replace(/^[^@]*@/, '')
    .replace(/:\d+$/, '')
    .replace(/^www\./, '')
    .replace(/\.$/, '');
  return domain.length <= 100 && /^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$/.test(domain) ? domain : null;
}

/** Ask for a site, or join who asked for it. */
export async function suggestSource(input: string, note?: string): Promise<SuggestResult> {
  const device = deviceToken();
  if (!device) return { ok: false, reason: 'geen_apparaat' };
  const data = await rpc<{ ok: boolean; reason: string | null; suggestion: SourceSuggestion | null }>('suggest_source', {
    p_device: device,
    p_input: input,
    p_note: note?.trim() || null,
  });
  if (!data) return { ok: false, reason: 'niet_beschikbaar' };
  return data.ok && data.suggestion ? { ok: true, suggestion: data.suggestion } : { ok: false, reason: (data.reason as SuggestFailure) ?? 'ongeldig' };
}

export async function unsuggestSource(domain: string): Promise<boolean> {
  const device = deviceToken(false);
  if (!device) return false;
  const data = await rpc<{ ok: boolean }>('unsuggest_source', { p_device: device, p_domain: domain });
  return Boolean(data?.ok);
}

/** What readers asked for, most asked first; null when the database cannot do this yet. */
export async function sourceSuggestions(): Promise<SourceSuggestion[] | null> {
  return rpc<SourceSuggestion[]>('source_suggestions_list', { p_device: deviceToken(false) });
}

/** Admin: every site readers asked for, with their reasons and what the backend found. */
export async function sourceSuggestionsAdmin(code: string): Promise<SourceSuggestionAdmin[]> {
  return (await rpc<SourceSuggestionAdmin[]>('source_suggestions_admin', { p_code: code })) ?? [];
}

/** Admin: mark a site as added or rejected, open it again, have it checked again or delete it. */
export async function moderateSourceSuggestion(code: string, domain: string, action: SuggestionAction): Promise<{ ok: boolean; reason: string | null }> {
  const data = await rpc<{ ok: boolean; reason: string | null }>('moderate_source_suggestion', { p_code: code, p_domain: domain, p_action: action });
  return data ?? { ok: false, reason: 'niet_beschikbaar' };
}
