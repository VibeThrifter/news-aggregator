/**
 * Story 14.60 "Schrijvers in het netwerk": the writers of the articles of a news item, as the backend
 * reads them from the page (`event_coverage`: every article's form has `authors`, older rows only
 * `author`). A writer's name can be tapped like every name of the news ("Wie is dit?"). He is a person
 * of the propaganda model only when that person has a tie with the outlet he wrote for, never on the
 * name alone: the model holds "M. van der Spek (wethouder Vijfheerenlanden)", the NOS writer is Boris
 * van der Spek. Pure: the caller does the lookups.
 */

import type { EntityResearch, PmMatch, PmNeighborhood, PmPathRoute, PmPaths, PmRelation } from "@/lib/types";

import { hasEnded } from "./labels";
import { actorKeys, slugify } from "./normalize";
import { keySlug } from "./research";
import type { ArticleForm } from "./texts";
import type { ExploreInput } from "./types";

/** One writer of one article, as the outlet names him */
export interface ArticleWriter {
  name: string;
  /** The function as the outlet gives it ("correspondent Mexico en Midden-Amerika"), or null */
  role: string | null;
  /** His page at the outlet, or null */
  url: string | null;
  /** "person:<slug>" when the name is a person's name that can be looked up; null for a pen name, a desk or an agency */
  key: string | null;
}

/** A desk or the outlet itself: no person (the backend leaves them out, older rows may hold them) */
const DESK = /redactie|\bdesk\b|nieuwsdienst|persbureau|nieuwsbureau/i;
/** A press agency (the abbreviations only in capitals: "Ap" is a first name) */
const AGENCY = /\b(ANP|AFP|AP|DPA|dpa)\b|\b(Belga|Reuters|Bloomberg|Novum|Associated Press)\b/;

function cleanText(value: unknown, max: number): string | null {
  if (typeof value !== "string") return null;
  const text = value.replace(/\s+/g, " ").trim();
  return text && text.length <= max ? text : null;
}

function cleanUrl(value: unknown): string | null {
  const text = cleanText(value, 500);
  if (!text) return null;
  try {
    const url = new URL(text);
    return url.protocol === "http:" || url.protocol === "https:" ? url.toString() : null;
  } catch {
    return null;
  }
}

/**
 * Whether a writer's name is a person's name that can be looked up: two to six words that start with
 * a capital, no digits, no desk or agency, not the outlet, and one person (not "A en B", "A, B").
 * A pen name or a single word ("Zorro") stays a writer on the page but is never looked up.
 */
export function isPersonName(name: string, outletName?: string | null): boolean {
  const text = name.trim();
  if (text.length < 4 || text.length > 80) return false;
  if (/\d|[,&/|:;()@]|\s(en|and|und|et)\s/i.test(text)) return false;
  if (DESK.test(text) || AGENCY.test(text)) return false;
  const words = text.split(/\s+/);
  if (words.length < 2 || words.length > 6) return false;
  if (!/^\p{Lu}/u.test(words[0])) return false;
  const slug = slugify(text);
  if (!slug || !slug.includes("-")) return false;
  const outlet = slugify(outletName ?? "");
  return !(outlet && (slug === outlet || slug.startsWith(`${outlet}-`)));
}

/**
 * The writers of one article from its form: the list the backend read (`authors`), else the older
 * single name (`author`); once per name. The order is the outlet's.
 */
export function formWriters(form: ArticleForm | null | undefined, outletName?: string | null): ArticleWriter[] {
  if (!form) return [];
  const listed = Array.isArray(form.authors) ? form.authors : [];
  const raw = listed.length
    ? listed.map((author) => ({ name: cleanText(author?.name, 120), role: cleanText(author?.role, 160), url: cleanUrl(author?.url) }))
    : [{ name: cleanText(form.author, 120), role: null, url: null }];
  const seen = new Set<string>();
  const writers: ArticleWriter[] = [];
  for (const writer of raw) {
    if (!writer.name) continue;
    const id = slugify(writer.name) || writer.name.toLowerCase();
    if (seen.has(id)) continue;
    seen.add(id);
    const person = isPersonName(writer.name, outletName);
    writers.push({ name: writer.name, role: writer.role, url: writer.url, key: person ? `person:${slugify(writer.name)}` : null });
  }
  return writers;
}

/** The writers of an article of this news item */
export function articleWriters(input: Pick<ExploreInput, "coverage" | "articles">, articleId: number): ArticleWriter[] {
  const form = input.coverage?.articles?.[String(articleId)];
  const outletName = (input.articles ?? []).find((article) => article.id === articleId)?.outletName ?? null;
  return formWriters(form, outletName);
}

/** "Boris van der Spek, correspondent Mexico en Midden-Amerika" */
export function writerText(writer: Pick<ArticleWriter, "name" | "role">): string {
  return writer.role ? `${writer.name}, ${writer.role}` : writer.name;
}

/** A writer of this news item who can be looked up, with everything he wrote in it */
export interface NewsWriter {
  /** "person:<slug>": the key of his "Wie is dit?" research */
  key: string;
  name: string;
  role: string | null;
  url: string | null;
  /** The outlets he wrote for in this news, with their model id when the model has the outlet */
  outlets: { key: string; name: string; pmId: number | null }[];
  articleIds: number[];
}

/** Every writer of this news item whose name can be looked up, who wrote most first. */
export function newsWriters(input: Pick<ExploreInput, "coverage" | "articles" | "outlets">): NewsWriter[] {
  if (!input.coverage?.articles) return [];
  const byKey = new Map<string, NewsWriter>();
  for (const article of input.articles) {
    for (const writer of articleWriters(input, article.id)) {
      if (!writer.key) continue;
      const known = byKey.get(writer.key) ?? { key: writer.key, name: writer.name, role: null, url: null, outlets: [], articleIds: [] };
      known.role = known.role ?? writer.role;
      known.url = known.url ?? writer.url;
      if (!known.articleIds.includes(article.id)) known.articleIds.push(article.id);
      if (!known.outlets.some((outlet) => outlet.key === article.outletKey)) {
        const outlet = input.outlets.find((candidate) => candidate.key === article.outletKey);
        known.outlets.push({ key: article.outletKey, name: outlet?.name ?? article.outletName, pmId: outlet?.profile?.pmEntityId ?? null });
      }
      byKey.set(writer.key, known);
    }
  }
  return Array.from(byKey.values()).sort((a, b) => b.articleIds.length - a.articleIds.length || a.name.localeCompare(b.name, "nl"));
}

/**
 * The writer a "Wie is dit?" panel is about. `outletKey` is the outlet whose line was tapped (the
 * panel's `s`); without it (a shared link) the key is a writer only when no name of the news has it:
 * then the name in the text is meant, and the writer rule does not apply.
 */
export function writerFor(writers: readonly NewsWriter[], panelKey: string, outletKey: string | null, isEntity: boolean): NewsWriter | null {
  if (/^(org|actor|place|country|group|event):/.test(panelKey)) return null;
  const key = `person:${keySlug(panelKey)}`;
  const writer = writers.find((candidate) => candidate.key === key);
  if (!writer) return null;
  if (outletKey) return writer.outlets.some((outlet) => outlet.key === outletKey) ? writer : null;
  return isEntity ? null : writer;
}

/** "Correspondent Mexico en Midden-Amerika bij NOS", or "Schreef voor NOS" without a function */
export function writerLabel(writer: Pick<NewsWriter, "role" | "outlets">): string {
  const names = writer.outlets.map((outlet) => outlet.name);
  const outlets = names.length <= 1 ? names[0] ?? "" : `${names.slice(0, -1).join(", ")} en ${names[names.length - 1]}`;
  if (!writer.role) return `Schreef voor ${outlets}`;
  return `${writer.role.charAt(0).toUpperCase()}${writer.role.slice(1)} bij ${outlets}`;
}

/** The aliases to look a writer up by in the model: his full name only, never a surname */
export function writerAliases(writer: Pick<NewsWriter, "name">): string[] {
  return Array.from(new Set([slugify(writer.name), actorKeys(writer.name).slug].filter(Boolean)));
}

/** Model ids of the writers' outlets */
export function writerOutletIds(writer: Pick<NewsWriter, "outlets">): number[] {
  return Array.from(new Set(writer.outlets.map((outlet) => outlet.pmId).filter((id): id is number => typeof id === "number")));
}

/**
 * Persons of the model who may be this writer: the persons with his full name, and the one his
 * "Wie is dit?" research linked. Each still has to have a tie with his outlet (writerPeople).
 */
export function writerCandidates(writer: Pick<NewsWriter, "name">, matches: readonly PmMatch[], research?: Pick<EntityResearch, "pm_entity_id"> | null): number[] {
  const aliases = writerAliases(writer);
  const ids = matches.filter((match) => match.type === "persoon" && aliases.includes(match.alias)).map((match) => match.entity_id);
  if (research?.pm_entity_id) ids.push(research.pm_entity_id);
  return Array.from(new Set(ids));
}

/** A writer of this news who is a person of the model */
export interface WriterPerson {
  /** The writer's key ("person:<slug>") */
  key: string;
  personId: number;
  name: string;
  /** His relations in the model (pm_entities.degree), when known */
  degree: number | null;
  /** Model ids of the outlets he wrote for in this news */
  outletIds: number[];
}

/**
 * Which writers are persons of the model: of his candidates exactly one has a direct tie with an
 * outlet he wrote for (`ties`: pm_paths of one step from those outlets to the candidates). None, or
 * two persons of that name at his outlet: he is no person of the model, his name is researched.
 */
export function writerPeople(
  writers: readonly NewsWriter[],
  candidates: ReadonlyMap<string, readonly number[]>,
  ties: Pick<PmPaths, "routes" | "entities"> | null | undefined,
): Map<string, WriterPerson> {
  const people = new Map<string, WriterPerson>();
  if (!ties) return people;
  const entities = new Map(ties.entities.map((entity) => [entity.id, entity]));
  for (const writer of writers) {
    const outletIds = writerOutletIds(writer);
    const tied = (candidates.get(writer.key) ?? []).filter(
      (id) => entities.get(id)?.type === "persoon" && ties.routes.some((route) => route.hops === 1 && route.to === id && outletIds.includes(route.from)),
    );
    if (tied.length !== 1) continue;
    const person = entities.get(tied[0]);
    people.set(writer.key, { key: writer.key, personId: tied[0], name: person?.name ?? writer.name, degree: person?.degree ?? null, outletIds });
  }
  return people;
}

/** Per person of the model the outlets of this news he wrote for (for behindRoute) */
export function writerOutlets(people: Iterable<WriterPerson>): Map<number, number[]> {
  const outlets = new Map<number, number[]>();
  for (const person of Array.from(people)) {
    outlets.set(person.personId, Array.from(new Set([...(outlets.get(person.personId) ?? []), ...person.outletIds])));
  }
  return outlets;
}

/**
 * Routes in the shape of pm_paths for "Wie zit erachter?": from an outlet over the writer who has a
 * place there to each of his other ties, and his own ties with the outlet. Which of them say who is
 * behind the outlet decides behindRoute, the rule of every route (Story 14.25: only a newsroom job is
 * no line); one place in the outlet per route, a current one first.
 */
export function writerRoutes(people: Iterable<WriterPerson>, hoods: ReadonlyMap<number, PmNeighborhood | null>): Pick<PmPaths, "routes" | "relations" | "entities"> {
  const routes: PmPathRoute[] = [];
  const relations = new Map<number, PmRelation>();
  const entities = new Map<number, PmNeighborhood["entities"][number]>();
  const done = new Set<number>();
  for (const person of Array.from(people)) {
    const hood = hoods.get(person.personId);
    if (!hood?.center || done.has(person.personId)) continue;
    done.add(person.personId);
    entities.set(hood.center.id, hood.center);
    hood.entities.forEach((entity) => entities.set(entity.id, entity));
    hood.relations.forEach((relation) => relations.set(relation.id, relation));
    const me = person.personId;
    const other = (relation: PmRelation) => (relation.source_id === me ? relation.target_id : relation.source_id);
    const own = hood.relations.filter((relation) => relation.source_id === me || relation.target_id === me);
    for (const outletId of person.outletIds) {
      const places = own
        .filter((relation) => other(relation) === outletId)
        .sort((a, b) => Number(hasEnded(a.active_until)) - Number(hasEnded(b.active_until)) || a.id - b.id);
      if (places.length === 0) continue;
      for (const place of places) {
        routes.push({ from: outletId, to: me, rank: 1, hops: 1, nodes: [outletId, me], relations: [place.id], historic: hasEnded(place.active_until), shared_with: [] });
      }
      const place = places[0];
      for (const tie of own) {
        const party = other(tie);
        if (party === outletId || party === me) continue;
        routes.push({
          from: outletId,
          to: party,
          rank: 1,
          hops: 2,
          nodes: [outletId, me, party],
          relations: [place.id, tie.id],
          historic: hasEnded(place.active_until) || hasEnded(tie.active_until),
          shared_with: [],
        });
      }
    }
  }
  return { routes, relations: Array.from(relations.values()), entities: Array.from(entities.values()) };
}

/** Two sets of routes as one (relations and entities once) */
export function mergePaths(
  a: Pick<PmPaths, "routes" | "relations" | "entities"> | null | undefined,
  b: Pick<PmPaths, "routes" | "relations" | "entities"> | null | undefined,
): Pick<PmPaths, "routes" | "relations" | "entities"> | null {
  if (!b || b.routes.length === 0) return a ?? null;
  if (!a) return b;
  const relations = new Map([...a.relations, ...b.relations].map((relation) => [relation.id, relation]));
  const entities = new Map([...a.entities, ...b.entities].map((entity) => [entity.id, entity]));
  return { routes: [...a.routes, ...b.routes], relations: Array.from(relations.values()), entities: Array.from(entities.values()) };
}
