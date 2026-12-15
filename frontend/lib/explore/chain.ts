/**
 * Van bron tot krant (Story 14.59): where a news item comes from and how it was retold.
 *
 * Every step is a stored fact with its time and what it rests on:
 * - "staat er": a sentence of an article says it (the origin of the analysis, checked by the backend;
 *   what an article names as its source, read without AI: `event_coverage.articles[id].via`);
 * - "gemeten": the same text, a quote that stands word for word in a press release, a time;
 * - "afgeleid": only the times point to it. The step says what is seen ("7 outlets binnen 6
 *   minuten"), never why (no "embargo").
 *
 * A text is the text as the app read it (`fetchedAt`): "had it before the release was online" is
 * said only when the app read the article before that moment. Pure; no AI.
 */

import type { EventDocument } from "@/lib/types";

import { copyGroups } from "./copies";
import { normalizeUrl } from "./normalize";
import { PERSBERICHT_SOURCE, pressQuotesByArticle } from "./official";
import type { SourceReading } from "./texts";
import { firstReporters } from "./timeline";
import type { ExploreArticle, ExploreInput } from "./types";

export type ChainEvidence = "staat er" | "gemeten" | "afgeleid";

export type ChainKind =
  | "oorsprong"
  | "eerder"
  | "buitenland"
  | "eerst"
  | "persbericht"
  | "tegelijk"
  | "persbureau"
  | "doorverteld"
  | "eigen"
  | "anoniem";

export interface ChainQuote {
  sentence: string;
  articleId: number | null;
  outletName: string | null;
}

export interface ChainStep {
  key: string;
  kind: ChainKind;
  /** Epoch ms; null when the step has no time of its own (the origin) */
  t: number | null;
  title: string;
  /** One sentence: what is seen */
  note: string;
  outletKeys: string[];
  evidence: ChainEvidence;
  /** The sentences it rests on, at most a few */
  quotes: ChainQuote[];
  /** Outside the circle: a medium or item that is not in this news ("AT5", an earlier item) */
  outside?: string[];
  /** A news item of the story this step points to */
  eventId?: number;
  slug?: string | null;
}

/** Each next outlet within this many minutes of the one before, all of them within the span */
export const BURST_GAP_MINUTES = 3;
export const BURST_SPAN_MINUTES = 15;
export const BURST_MIN_OUTLETS = 3;
/** An article that shares this much text with an agency text is that text */
export const AGENCY_SHARE = 0.6;
const QUOTES_SHOWN = 3;

const time = (value: string | null | undefined): number => {
  const t = value ? Date.parse(value) : Number.NaN;
  return Number.isNaN(t) ? Number.NaN : t;
};

/** Dutch written articles of outlets: no talk show, no release, no foreign paper */
function dutchArticles(input: Pick<ExploreInput, "articles">): ExploreArticle[] {
  return input.articles.filter((article) => !article.isInternational && !article.talkshow && !article.release);
}

/** Article id → what it names as its source */
export function readingsByArticle(input: Pick<ExploreInput, "coverage">): Map<number, SourceReading[]> {
  const map = new Map<number, SourceReading[]>();
  for (const [id, form] of Object.entries(input.coverage?.articles ?? {})) {
    const via = Array.isArray(form?.via) ? form.via.filter((reading) => reading && typeof reading.kind === "string") : [];
    if (via.length) map.set(Number(id), via);
  }
  return map;
}

const joinDutch = (names: string[]): string =>
  names.length <= 1 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} en ${names[names.length - 1]}`;

function outletNames(input: Pick<ExploreInput, "outlets">, keys: string[]): string[] {
  return keys.map((key) => input.outlets.find((outlet) => outlet.key === key)?.name ?? key);
}

function uniq<T>(values: T[]): T[] {
  return Array.from(new Set(values));
}

/** The agency texts of this news: per agency the articles that are its text (dateline or same text) */
function agencyTexts(input: ExploreInput, readings: Map<number, SourceReading[]>): Map<string, ExploreArticle[]> {
  const map = new Map<string, ExploreArticle[]>();
  const add = (agency: string, article: ExploreArticle) => {
    const list = map.get(agency) ?? [];
    if (!list.some((item) => item.id === article.id)) list.push(article);
    map.set(agency, list);
  };
  for (const article of dutchArticles(input)) {
    for (const reading of readings.get(article.id) ?? []) {
      if (reading.kind === "persbureau" && reading.whole && reading.name) add(reading.name, article);
    }
  }
  for (const group of copyGroups(input.articles)) {
    if (group.source !== "persbureau") continue;
    const agency = group.agency ?? group.likelyAgency ?? "een persbureau";
    for (const member of group.articles) {
      if (member.article.isInternational || member.article.release || member.article.talkshow) continue;
      if (member.share >= AGENCY_SHARE || member.article.id === group.key) add(agency, member.article);
    }
  }
  for (const list of map.values()) list.sort((a, b) => time(a.publishedAt) - time(b.publishedAt));
  return map;
}

/** Bursts of first articles: each next outlet within 3 minutes, all within 15, at least 3 outlets */
export function bursts(input: ExploreInput): { t: number; end: number; outletKeys: string[] }[] {
  const firsts = firstReporters(input).map((entry) => ({ outletKey: entry.outletKey, t: Date.parse(entry.publishedAt as string) }));
  const result: { t: number; end: number; outletKeys: string[] }[] = [];
  let i = 0;
  while (i < firsts.length) {
    let j = i;
    while (
      j + 1 < firsts.length &&
      firsts[j + 1].t - firsts[j].t <= BURST_GAP_MINUTES * 60_000 &&
      firsts[j + 1].t - firsts[i].t <= BURST_SPAN_MINUTES * 60_000
    ) {
      j++;
    }
    if (j - i + 1 >= BURST_MIN_OUTLETS) {
      result.push({ t: firsts[i].t, end: firsts[j].t, outletKeys: firsts.slice(i, j + 1).map((entry) => entry.outletKey) });
      i = j + 1;
    } else {
      i++;
    }
  }
  return result;
}

function quoteOf(sentence: string, article: ExploreArticle | undefined): ChainQuote {
  return { sentence, articleId: article?.id ?? null, outletName: article?.outletName ?? null };
}

/** The steps from the origin to the outlets, in time; empty when nothing is known */
export function sourceChain(input: ExploreInput): ChainStep[] {
  const readings = readingsByArticle(input);
  const dutch = dutchArticles(input);
  const byId = new Map(input.articles.map((article) => [article.id, article]));
  const keyOfName = new Map(input.articles.map((article) => [article.outletName, article.outletKey]));
  const firstDutch = dutch.map((article) => time(article.publishedAt)).filter((t) => !Number.isNaN(t));
  const start = firstDutch.length ? Math.min(...firstDutch) : Number.NaN;
  const steps: ChainStep[] = [];

  // The origin, as the analysis found it in an article (the backend checked the sentence)
  const origin = input.insight?.origin;
  if (origin?.zin && origin.wie) {
    const article = input.articles.find((item) => item.urlKey === normalizeUrl(origin.article_url));
    steps.push({
      key: "oorsprong",
      kind: "oorsprong",
      t: null,
      title: origin.wie,
      note: origin.hoe,
      outletKeys: [],
      evidence: "staat er",
      quotes: [quoteOf(origin.zin, article)],
    });
  }

  // Earlier: the item before this one in its story, and a medium the origin says had it first
  const here = time(input.event.firstSeenAt);
  const earlierItems = (input.story ?? []).filter(
    (episode) => episode.eventId !== input.event.id && !Number.isNaN(time(episode.firstSeenAt)) && time(episode.firstSeenAt) < here,
  );
  const previous = earlierItems[earlierItems.length - 1];
  if (previous) {
    steps.push({
      key: `eerder-${previous.eventId}`,
      kind: "eerder",
      t: time(previous.firstSeenAt),
      title: "Eerder in dit verhaal",
      note: previous.title,
      outletKeys: [],
      evidence: "gemeten",
      quotes: [],
      eventId: previous.eventId,
      slug: previous.slug,
    });
  }
  if (origin?.eerder_bij) {
    steps.push({
      key: "eerder-bij",
      kind: "eerder",
      t: null,
      title: `Eerder bij ${origin.eerder_bij}`,
      note: "Een artikel zegt dat dit medium het nieuws al bracht.",
      outletKeys: [],
      evidence: "staat er",
      quotes: origin.zin ? [quoteOf(origin.zin, input.articles.find((item) => item.urlKey === normalizeUrl(origin.article_url)))] : [],
      outside: [origin.eerder_bij],
    });
  }

  // Foreign papers with a real time before the first Dutch article
  const foreign = input.articles.filter(
    (article) => article.isInternational && !Number.isNaN(time(article.publishedAt)) && time(article.publishedAt) < start,
  );
  if (foreign.length) {
    const keys = uniq(foreign.sort((a, b) => time(a.publishedAt) - time(b.publishedAt)).map((article) => article.outletKey));
    steps.push({
      key: "buitenland",
      kind: "buitenland",
      t: time(foreign[0].publishedAt),
      title: "Eerst in de buitenlandse pers",
      note: `${keys.length} buitenlandse ${keys.length === 1 ? "krant" : "kranten"} vóór het eerste Nederlandse artikel`,
      outletKeys: keys,
      evidence: "gemeten",
      quotes: [],
    });
  }

  // The first Dutch outlet and what its first article names
  const firstEntry = firstReporters(input)[0];
  if (firstEntry) {
    const article = dutch
      .filter((item) => item.outletKey === firstEntry.outletKey)
      .sort((a, b) => time(a.publishedAt) - time(b.publishedAt))[0];
    const named = (article ? readings.get(article.id) : undefined)?.filter((reading) => !reading.earlier) ?? [];
    const via = named.find((reading) => reading.whole) ?? named.find((reading) => reading.kind === "medium" || reading.kind === "persbureau");
    steps.push({
      key: "eerst",
      kind: "eerst",
      t: Date.parse(firstEntry.publishedAt as string),
      title: `Eerst in Nederland: ${article?.outletName ?? firstEntry.outletKey}`,
      note: via?.whole
        ? `Een tekst van ${via.name}.`
        : via?.name
          ? `Het artikel noemt ${via.name} als bron.`
          : "Het eerste artikel van een Nederlandse outlet.",
      outletKeys: [firstEntry.outletKey],
      evidence: via ? "staat er" : "gemeten",
      quotes: via ? [quoteOf(via.sentence, article)] : [],
    });
  }

  // Press releases: when online, who has passages word for word
  const quotes = pressQuotesByArticle(input.documents);
  for (const document of (input.documents ?? []).filter((item: EventDocument) => item.source === PERSBERICHT_SOURCE)) {
    const online = time(document.published_at);
    const quoting = dutch.filter((article) => (quotes.get(article.id) ?? []).some((quote) => quote.document.url === document.url));
    if (Number.isNaN(online) || !quoting.length) continue;
    const before = quoting.filter(
      (article) => time(article.fetchedAt) < online && time(article.publishedAt) < online,
    );
    const sender = document.location?.trim() || "de afzender";
    steps.push({
      key: `persbericht-${document.url}`,
      kind: "persbericht",
      t: online,
      title: `Persbericht van ${sender} online`,
      note: before.length
        ? `${joinDutch(uniq(before.map((a) => a.outletName)))} had passages eruit al vóór het online stond.`
        : `${joinDutch(uniq(quoting.map((a) => a.outletName)))} ${uniq(quoting.map((a) => a.outletKey)).length === 1 ? "heeft" : "hebben"} passages er woordelijk uit.`,
      outletKeys: uniq(quoting.map((article) => article.outletKey)),
      evidence: "gemeten",
      quotes: [],
    });
  }

  // Many outlets at once: only what is seen
  for (const burst of bursts(input)) {
    const minutes = Math.round((burst.end - burst.t) / 60_000);
    steps.push({
      key: `tegelijk-${burst.t}`,
      kind: "tegelijk",
      t: burst.t,
      title: `${burst.outletKeys.length} outlets tegelijk`,
      note: minutes ? `${burst.outletKeys.length} outlets binnen ${minutes} ${minutes === 1 ? "minuut" : "minuten"}.` : `${burst.outletKeys.length} outlets in dezelfde minuut.`,
      outletKeys: burst.outletKeys,
      evidence: "afgeleid",
      quotes: [],
    });
  }

  // Agency texts
  agencyTexts(input, readings).forEach((articles, agency) => {
    const keys = uniq(articles.map((article) => article.outletKey));
    const first = articles[0];
    steps.push({
      key: `persbureau-${agency}`,
      kind: "persbureau",
      t: time(first.publishedAt),
      title: `Persbureau ${agency}`,
      note:
        articles.length > keys.length
          ? `${joinDutch(outletNames(input, keys))} plaatsen ${articles.length} teksten van ${agency}.`
          : `${joinDutch(outletNames(input, keys))} ${keys.length === 1 ? "plaatst" : "plaatsen"} de tekst van ${agency}.`,
      outletKeys: keys,
      evidence: "gemeten",
      quotes: [],
    });
  });

  // Retold: outlets naming a medium (inside this news or not), own contact, anonymous sources
  const named = new Map<string, { articles: ExploreArticle[]; readings: SourceReading[]; inside: string | null }>();
  const own: { article: ExploreArticle; reading: SourceReading }[] = [];
  const anonymous: { article: ExploreArticle; reading: SourceReading }[] = [];
  for (const article of dutch) {
    for (const reading of readings.get(article.id) ?? []) {
      if (reading.earlier) continue;
      if (reading.kind === "eigen") own.push({ article, reading });
      else if (reading.kind === "anoniem") anonymous.push({ article, reading });
      else if (reading.kind === "medium" && reading.name) {
        if (reading.outlet && keyOfName.get(reading.outlet) === article.outletKey) continue;
        const key = reading.unnamed ? "andere media" : reading.name;
        const entry = named.get(key) ?? { articles: [], readings: [], inside: reading.outlet ?? null };
        entry.articles.push(article);
        entry.readings.push(reading);
        named.set(key, entry);
      }
    }
  }
  named.forEach((entry, name) => {
    const keys = uniq(entry.articles.map((article) => article.outletKey));
    const insideKey = entry.inside ? keyOfName.get(entry.inside) : undefined;
    const t = Math.min(...entry.articles.map((article) => time(article.publishedAt)).filter((v) => !Number.isNaN(v)));
    steps.push({
      key: `via-${name}`,
      kind: "doorverteld",
      t: Number.isFinite(t) ? t : null,
      title: name === "andere media" ? "Volgens andere media" : `Via ${name}`,
      note: `${joinDutch(outletNames(input, keys))} ${keys.length === 1 ? "noemt" : "noemen"} ${name === "andere media" ? entry.readings[0].name ?? name : name} als bron.`,
      outletKeys: insideKey ? uniq([insideKey, ...keys]) : keys,
      evidence: "staat er",
      quotes: entry.readings.slice(0, QUOTES_SHOWN).map((reading, i) => quoteOf(reading.sentence, entry.articles[i])),
      ...(insideKey ? {} : { outside: [name === "andere media" ? entry.readings[0].name ?? name : name] }),
    });
  });
  const group = (
    kind: "eigen" | "anoniem",
    title: string,
    items: { article: ExploreArticle; reading: SourceReading }[],
    verb: [string, string],
  ) => {
    if (!items.length) return;
    const keys = uniq(items.map((item) => item.article.outletKey));
    const t = Math.min(...items.map((item) => time(item.article.publishedAt)).filter((v) => !Number.isNaN(v)));
    steps.push({
      key: kind,
      kind,
      t: Number.isFinite(t) ? t : null,
      title,
      note: `${joinDutch(outletNames(input, keys))} ${keys.length === 1 ? verb[0] : verb[1]}.`,
      outletKeys: keys,
      evidence: "staat er",
      quotes: items.slice(0, QUOTES_SHOWN).map((item) => quoteOf(item.reading.sentence, item.article)),
    });
  };
  group("eigen", "Eigen navraag", own, ["sprak zelf met betrokkenen", "spraken zelf met betrokkenen"]);
  group("anoniem", "Anonieme bronnen", anonymous, ["noemt anonieme bronnen", "noemen anonieme bronnen"]);

  // In time; a step without a time of its own (the origin, "eerder bij") goes first
  const rank = (step: ChainStep) => (step.kind === "oorsprong" ? 0 : step.kind === "eerder" ? 1 : 2);
  return steps.sort((a, b) => {
    if (a.t === null || b.t === null) return rank(a) - rank(b) || (a.t === null ? -1 : 1);
    return a.t - b.t || rank(a) - rank(b);
  });
}

export interface Intake {
  kind: "persbureau" | "persbericht" | "medium" | "eigen" | "anoniem";
  /** "via ANP", "via persbericht", "via NOS", "eigen navraag", "anonieme bronnen" */
  label: string;
}

/** How one outlet got this news, the strongest thing known; null when nothing is known */
export function intake(input: ExploreInput, outletKey: string): Intake | null {
  const readings = readingsByArticle(input);
  const own = dutchArticles(input).filter((article) => article.outletKey === outletKey);
  if (!own.length) return null;
  for (const [agency, articles] of agencyTexts(input, readings)) {
    if (articles.some((article) => article.outletKey === outletKey)) return { kind: "persbureau", label: `via ${agency}` };
  }
  const quotes = pressQuotesByArticle(input.documents);
  const release = own.flatMap((article) => quotes.get(article.id) ?? [])[0];
  if (release) return { kind: "persbericht", label: "via persbericht" };
  const all = own.flatMap((article) => (readings.get(article.id) ?? []).filter((reading) => !reading.earlier));
  const agency = all.find((reading) => reading.kind === "persbureau" && reading.name);
  if (agency) return { kind: "persbureau", label: `via ${agency.name}` };
  const medium = all.find((reading) => reading.kind === "medium" && reading.name && !reading.unnamed);
  if (medium) return { kind: "medium", label: `via ${medium.name}` };
  if (all.some((reading) => reading.kind === "eigen")) return { kind: "eigen", label: "eigen navraag" };
  if (all.some((reading) => reading.kind === "anoniem")) return { kind: "anoniem", label: "anonieme bronnen" };
  return null;
}

/** Per article the sources it names, as pills ("noemt de NOS", "tekst van ANP"); empty when none */
export function articleVia(input: Pick<ExploreInput, "coverage">, articleId: number): string[] {
  const labels: string[] = [];
  for (const reading of readingsByArticle(input).get(articleId) ?? []) {
    const label =
      reading.whole && reading.name
        ? `tekst van ${reading.name}`
        : reading.kind === "eigen"
          ? "eigen navraag"
          : reading.kind === "anoniem"
            ? "anonieme bronnen"
            : reading.name
              ? `${reading.earlier ? "eerder: " : "noemt "}${reading.name}`
              : null;
    if (label && !labels.includes(label)) labels.push(label);
  }
  return labels;
}

/** The line under the title: the origin and who had it first in the Netherlands */
export function originLine(steps: ChainStep[]): { origin: string | null; first: ChainStep | null } {
  const origin = steps.find((step) => step.kind === "oorsprong");
  return {
    origin: origin ? `${origin.title}, ${origin.note}` : null,
    first: steps.find((step) => step.kind === "eerst") ?? null,
  };
}
