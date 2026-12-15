/**
 * What the article texts of a news item show, read by the backend without AI (Story 14.49,
 * `backend/app/services/event_coverage.py`, table `event_coverage`): who speaks at which outlet
 * and who is only named there, the numbers per outlet, and length, kind and author per article.
 * `outlet_patterns` holds what an outlet's news of the last weeks adds up to.
 */

import { getSupabase } from "@/lib/supabase";

import { slugify } from "./normalize";
import type { ExploreInput, ExploreOutlet } from "./types";
import { articleWriters, writerText } from "./writers";

export interface CoverageCell {
  outlet: string;
  speaks: boolean;
  /** Lemma of the verb the outlet brings the statement with ("zeggen", "eisen", "volgens") */
  verb?: string;
  /** Where in the text the voice first speaks, 0 (start) .. 1 (end) */
  position?: number;
  article_ids: number[];
}

export interface CoverageVoice {
  key: string;
  name: string;
  kind: "person" | "org";
  outlets: CoverageCell[];
}

export interface CoverageDetail {
  label: string;
  outlets: string[];
  without: string[];
}

/** A writer of an article as the page names him (Story 14.60, backend/app/ingestion/bylines.py) */
export interface ArticleAuthor {
  name: string;
  /** The function as the outlet gives it ("correspondent Mexico en Midden-Amerika") */
  role?: string;
  /** His author page at the outlet */
  url?: string;
}

export interface ArticleForm {
  words?: number;
  kind?: string;
  /** The first writer's name (older rows have only this) */
  author?: string;
  /** Every writer with his function (Story 14.60); missing on older rows */
  authors?: ArticleAuthor[];
  /** What the article names as its source (Story 14.59, backend/app/nlp/sourcing.py) */
  via?: SourceReading[];
}

/** One sentence in which an article names where it has (part of) its news from */
export interface SourceReading {
  kind: "persbureau" | "medium" | "eigen" | "anoniem";
  /** As the article names it ("NOS", "AT5", "ingewijden"); the outlet itself for "eigen" */
  name?: string;
  /** The outlet of this news item it is, when it is one (source_name) */
  outlet?: string;
  sentence: string;
  /** Index of the sentence in the text; -1 for "door ANP" at the end */
  at: number;
  /** The sentence tells older reporting: background, no step of this news */
  earlier?: boolean;
  /** A dateline: the whole text is the agency's */
  whole?: boolean;
  /** "Amerikaanse media": a medium without a name */
  unnamed?: boolean;
}

export interface EventCoverage {
  voices: CoverageVoice[];
  details: CoverageDetail[];
  articles: Record<string, ArticleForm>;
}

export interface OutletPattern {
  days: number;
  items: number;
  speakers: { key: string; name: string; items: number }[];
  verbs: Record<string, number>;
  kinds: Record<string, number>;
  words: number | null;
}

/** How a verb colours a statement; a verb that is not here is plain ("zegt", "volgens"). */
export const VERB_COLOUR: Record<string, { present: string; colour: string }> = {
  beweren: { present: "beweert", colour: "twijfel" },
  claimen: { present: "claimt", colour: "twijfel" },
  erkennen: { present: "erkent", colour: "toegeven" },
  toegeven: { present: "geeft toe", colour: "toegeven" },
  ontkennen: { present: "ontkent", colour: "ontkennen" },
  waarschuwen: { present: "waarschuwt", colour: "nadruk" },
  benadrukken: { present: "benadrukt", colour: "nadruk" },
  eisen: { present: "eist", colour: "aanval" },
  hekelen: { present: "hekelt", colour: "aanval" },
  verwijten: { present: "verwijt", colour: "aanval" },
  beschuldigen: { present: "beschuldigt", colour: "aanval" },
  bekritiseren: { present: "bekritiseert", colour: "aanval" },
  uithalen: { present: "haalt uit", colour: "aanval" },
};

const PLAIN: Record<string, string> = {
  zeggen: "zegt", volgens: "volgens", aldus: "aldus", stellen: "stelt", vinden: "vindt", melden: "meldt",
  schrijven: "schrijft", noemen: "noemt", vertellen: "vertelt", reageren: "reageert", verklaren: "verklaart",
  concluderen: "concludeert", aankondigen: "kondigt aan", bevestigen: "bevestigt", pleiten: "pleit",
  oproepen: "roept op", uitleggen: "legt uit", aangeven: "geeft aan", beloven: "belooft",
  "laten weten": "laat weten", "wijzen op": "wijst erop", "spreken van": "spreekt van",
}; // prettier-ignore

/** "eist", "zegt": the verb as a reader would say it. */
export function verbWord(lemma: string): string {
  return VERB_COLOUR[lemma]?.present ?? PLAIN[lemma] ?? lemma;
}

/** The outlet of this news with that name (coverage holds names, the picture keys). */
export function outletByName(outlets: ExploreOutlet[], name: string): ExploreOutlet | undefined {
  const slug = slugify(name);
  return outlets.find((outlet) => slugify(outlet.name) === slug);
}

export interface VoiceRow {
  key: string;
  name: string;
  kind: "person" | "org";
  /** outlet key -> the cell */
  cells: Map<string, CoverageCell>;
  speaking: number;
}

/**
 * The matrix of "Wie praat?": voices that speak somewhere, per outlet whether they speak or are
 * only named. Most interesting first: a voice one outlet lets speak and another only names.
 */
export function voiceRows(input: ExploreInput): VoiceRow[] {
  const outlets = input.outlets.filter((outlet) => !outlet.isInternational && !outlet.talkshow && !outlet.release);
  const rows: VoiceRow[] = [];
  for (const voice of input.coverage?.voices ?? []) {
    const cells = new Map<string, CoverageCell>();
    for (const cell of voice.outlets) {
      const outlet = outletByName(outlets, cell.outlet);
      if (outlet) cells.set(outlet.key, cell);
    }
    const speaking = Array.from(cells.values()).filter((cell) => cell.speaks).length;
    if (speaking > 0) rows.push({ key: voice.key, name: voice.name, kind: voice.kind, cells, speaking });
  }
  return rows.sort((a, b) => b.cells.size - a.cells.size || b.speaking - a.speaking || a.name.localeCompare(b.name, "nl"));
}

export interface VerbLine {
  name: string;
  /** Every outlet that lets this voice speak, with its verb */
  outlets: { outlet: ExploreOutlet; verb: string; coloured: boolean }[];
}

/** Voices that an outlet brings with a verb that colours, next to how the others bring them. */
export function verbLines(input: ExploreInput): VerbLine[] {
  const lines: VerbLine[] = [];
  for (const voice of input.coverage?.voices ?? []) {
    const outlets = voice.outlets
      .filter((cell) => cell.speaks && cell.verb)
      .map((cell) => ({ outlet: outletByName(input.outlets, cell.outlet), verb: cell.verb as string, coloured: (cell.verb as string) in VERB_COLOUR }))
      .filter((cell): cell is VerbLine["outlets"][number] => Boolean(cell.outlet));
    if (outlets.some((cell) => cell.coloured)) lines.push({ name: voice.name, outlets });
  }
  return lines.sort((a, b) => b.outlets.length - a.outlets.length);
}

/** Numbers that some outlets give and others, with a full text, do not. */
export function numberLines(input: ExploreInput): CoverageDetail[] {
  return (input.coverage?.details ?? []).filter((detail) => detail.outlets.length > 0 && detail.without.length > 0);
}

/** "opinie · 540 woorden" (kind and length, without the writers), or null when neither is known. */
export function articleFormHead(input: Pick<ExploreInput, "coverage">, articleId: number): string | null {
  const form = input.coverage?.articles?.[String(articleId)];
  if (!form) return null;
  const parts = [form.kind, form.words ? `${form.words.toLocaleString("nl-NL")} woorden` : null].filter(Boolean);
  return parts.length ? parts.join(" · ") : null;
}

/**
 * "opinie · 540 woorden · Alexander Bakker", every writer with his function (Story 14.60: "Boris van
 * der Spek, correspondent Mexico en Midden-Amerika"), or null when nothing is known.
 */
export function articleFormLine(input: Pick<ExploreInput, "coverage" | "articles">, articleId: number): string | null {
  const parts = [articleFormHead(input, articleId), ...articleWriters(input, articleId).map(writerText)].filter(Boolean);
  return parts.length ? parts.join(" · ") : null;
}

const patterns = new Map<string, Promise<OutletPattern | null>>();

/** What an outlet's news of the last weeks adds up to (table `outlet_patterns`), or null. */
export function getOutletPattern(name: string): Promise<OutletPattern | null> {
  let pending = patterns.get(name);
  if (!pending) {
    pending = Promise.resolve(getSupabase().from("outlet_patterns").select("days, data").eq("outlet", name).maybeSingle()).then(
      ({ data, error }) => {
        if (error || !data) return null;
        const row = data as { days: number; data: Omit<OutletPattern, "days"> };
        return { ...row.data, days: row.days };
      },
      () => null,
    );
    patterns.set(name, pending);
  }
  return pending;
}
