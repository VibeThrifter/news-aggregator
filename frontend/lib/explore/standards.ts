/**
 * Journalistieke maatstaven (Story 14.44). Pure. What an article's text shows against the Leidraad
 * of the Raad voor de Journalistiek (version September 2026): an accusation and whether the
 * accused answers in that article (B.3 wederhoor), a judgement in the journalist's own voice (C),
 * a correction the outlet notes (D).
 *
 * The analysis gives the findings; the backend keeps only those whose sentences stand in the
 * article (`backend/app/services/standards.py`). Every line says what the text shows ("Geen reactie
 * van X"), never a verdict about the journalist ("onzorgvuldig"): the AI sees the text, not whether
 * X was asked.
 */

import type { AggregationResponse, ArticleStandards, StandardsHearing } from "@/lib/types";

export const LEIDRAAD_URL = "https://rvdj.nl/leidraad/sept-2026/";
export const LEIDRAAD_NAME = "Leidraad van de Raad voor de Journalistiek";

export type StandardsKind = "wederhoor" | "mening" | "rectificatie";

/** The rule of the Leidraad, word for word */
export const RULES: Record<StandardsKind, { code: string; text: string }> = {
  wederhoor: {
    code: "B.3",
    text: "Wie beschuldigd wordt, krijgt voldoende gelegenheid om, bij voorkeur in dezelfde publicatie, te reageren op de aantijgingen.",
  },
  mening: {
    code: "C",
    text: "In hun publicaties maken journalisten een duidelijk onderscheid tussen feiten, beweringen en meningen.",
  },
  rectificatie: {
    code: "D",
    text: "Wanneer blijkt, dat een publicatie onjuistheden bevat dan wel verwijtbaar onvolledig is, moeten journalisten op passende wijze en zo snel mogelijk rectificeren.",
  },
};

const REACTIONS = new Set(["ja", "weigert", "niet_bereikbaar", "nee"]);
const KINDS = new Set(["nieuws", "opinie", "verslag"]);

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

/** Article id → its standards; entries of an unexpected shape are left out. */
export function standardsByArticle(insight: Pick<AggregationResponse, "maatstaven"> | null | undefined): Map<number, ArticleStandards> {
  const map = new Map<number, ArticleStandards>();
  for (const raw of insight?.maatstaven ?? []) {
    if (!raw || typeof raw.article_id !== "number") continue;
    const wederhoor = (Array.isArray(raw.wederhoor) ? raw.wederhoor : [])
      .filter((h) => h && text(h.zin) && text(h.wie) && REACTIONS.has(h.reactie))
      .map((h) => ({ zin: text(h.zin), wie: text(h.wie), door: text(h.door), reactie: h.reactie, reactie_zin: text(h.reactie_zin) }));
    const mening = (Array.isArray(raw.mening_eigen_stem) ? raw.mening_eigen_stem : [])
      .filter((o) => o && text(o.zin))
      .map((o) => ({ zin: text(o.zin), oordeel: text(o.oordeel) }));
    const rectificatie = text(raw.rectificatie);
    if (!wederhoor.length && !mening.length && !rectificatie) continue;
    map.set(raw.article_id, {
      article_id: raw.article_id,
      article_url: text(raw.article_url),
      source: text(raw.source),
      soort: KINDS.has(raw.soort) ? raw.soort : "nieuws",
      wederhoor,
      mening_eigen_stem: mening,
      ...(rectificatie ? { rectificatie } : {}),
    });
  }
  return map;
}

// --- Names ---------------------------------------------------------------------------------------

const NAME_STOP = new Set(["de", "het", "een", "van", "der", "den", "ter", "te", "en", "the"]);

function nameTokens(name: string): string[] {
  return name
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter((token) => token.length > 1 && !NAME_STOP.has(token));
}

/** "Jan de Vries" and "De Vries" are one party: the shorter name's words all stand in the longer. */
export function sameParty(a: string, b: string): boolean {
  const ta = nameTokens(a);
  const tb = nameTokens(b);
  if (!ta.length || !tb.length) return false;
  const [short, long] = ta.length <= tb.length ? [ta, tb] : [tb, ta];
  return short.every((token) => long.includes(token));
}

// --- Marks per article ---------------------------------------------------------------------------

export interface StandardsMark {
  key: string;
  kind: StandardsKind;
  /** The text meets the rule (a reaction, a correction) */
  ok: boolean;
  label: string;
  /** The sentences of the article it rests on, in order */
  sentences: string[];
  /** For "no reaction": an article of another outlet in which the accused does answer */
  elsewhere?: { source: string; wie: string; accusation: string; sentence: string; reactie: StandardsHearing["reactie"] };
}

function hearingLabel(hearing: StandardsHearing): string {
  switch (hearing.reactie) {
    case "ja":
      return `${hearing.wie} reageert`;
    case "weigert":
      return `${hearing.wie} wil niet reageren`;
    case "niet_bereikbaar":
      return `${hearing.wie} niet bereikbaar`;
    default:
      return `Geen reactie van ${hearing.wie}`;
  }
}

/** An answer of the accused in an article of another outlet. */
function answeredElsewhere(hearing: StandardsHearing, entry: ArticleStandards, all: Iterable<ArticleStandards>): StandardsMark["elsewhere"] {
  for (const other of all) {
    if (other.article_id === entry.article_id || (other.source && other.source === entry.source)) continue;
    const answer = other.wederhoor.find((h) => h.reactie !== "nee" && h.reactie_zin && sameParty(h.wie, hearing.wie));
    if (answer) {
      return { source: other.source ?? "", wie: answer.wie, accusation: answer.zin, sentence: answer.reactie_zin ?? "", reactie: answer.reactie };
    }
  }
  return undefined;
}

/** The marks of one article: wederhoor per accused, opinion in its own voice, a correction. */
export function standardsMarks(entry: ArticleStandards, all: Iterable<ArticleStandards> = []): StandardsMark[] {
  const marks: StandardsMark[] = entry.wederhoor.map((hearing, i) => {
    const ok = hearing.reactie !== "nee";
    return {
      key: `w${i}`,
      kind: "wederhoor" as const,
      ok,
      label: hearingLabel(hearing),
      sentences: [hearing.zin, ...(ok && hearing.reactie_zin ? [hearing.reactie_zin] : [])],
      ...(ok ? {} : { elsewhere: answeredElsewhere(hearing, entry, all) }),
    };
  });
  if (entry.mening_eigen_stem.length) {
    marks.push({
      key: "m",
      kind: "mening",
      ok: false,
      label: "Mening in eigen stem",
      sentences: entry.mening_eigen_stem.map((opinion) => opinion.zin),
    });
  }
  if (entry.rectificatie) {
    marks.push({ key: "r", kind: "rectificatie", ok: true, label: "Rectificeert", sentences: [entry.rectificatie] });
  }
  return marks;
}

// --- Wederhoor over the outlets ("Wie praat?") ----------------------------------------------------

export interface HearingLine {
  articleId: number;
  source: string;
  /** Who accuses, in this article */
  door: string;
  reactie: StandardsHearing["reactie"];
  zin: string;
  reactieZin: string;
}

export interface HearingGroup {
  /** The longest name the articles give the accused */
  wie: string;
  door: string;
  lines: HearingLine[];
  /** Articles in which the accused does not answer */
  missing: number;
}

/**
 * One group per accused party over all articles: in which articles it answers, in which not.
 * Groups with an article without a reaction first.
 */
export function hearingGroups(entries: Iterable<ArticleStandards>): HearingGroup[] {
  const groups: HearingGroup[] = [];
  for (const entry of entries) {
    for (const hearing of entry.wederhoor) {
      let group = groups.find((candidate) => sameParty(candidate.wie, hearing.wie));
      if (!group) {
        group = { wie: hearing.wie, door: hearing.door ?? "", lines: [], missing: 0 };
        groups.push(group);
      }
      if (hearing.wie.length > group.wie.length) group.wie = hearing.wie;
      if (!group.door && hearing.door) group.door = hearing.door;
      group.lines.push({
        articleId: entry.article_id,
        source: entry.source ?? "",
        door: hearing.door ?? "",
        reactie: hearing.reactie,
        zin: hearing.zin,
        reactieZin: hearing.reactie_zin ?? "",
      });
      if (hearing.reactie === "nee") group.missing += 1;
    }
  }
  return groups.sort((a, b) => Number(b.missing > 0) - Number(a.missing > 0) || b.lines.length - a.lines.length);
}

/** "reageert", "wil niet reageren", "niet bereikbaar", "geen reactie" */
export function reactionWords(reactie: StandardsHearing["reactie"]): string {
  switch (reactie) {
    case "ja":
      return "reageert";
    case "weigert":
      return "wil niet reageren";
    case "niet_bereikbaar":
      return "niet bereikbaar";
    default:
      return "geen reactie";
  }
}

// --- Opinion in the own voice ("Hoe gebracht?") ---------------------------------------------------

export interface OwnVoiceLine {
  articleId: number;
  source: string;
  zin: string;
  oordeel: string;
}

/** The judgements in the journalists' own voice, per article in order. */
export function ownVoiceLines(entries: Iterable<ArticleStandards>): OwnVoiceLine[] {
  const lines: OwnVoiceLine[] = [];
  for (const entry of entries) {
    for (const opinion of entry.mening_eigen_stem) {
      lines.push({ articleId: entry.article_id, source: entry.source ?? "", zin: opinion.zin, oordeel: opinion.oordeel ?? "" });
    }
  }
  return lines;
}
