/**
 * Parsing of Wikipedia REST responses (the fetching lives in lib/api.ts).
 * Only plain-text extracts are used, never extract_html.
 */

import { slugify } from "./normalize";
import type { ExploreInput } from "./types";

export interface WikiSummary {
  lang: string;
  title: string;
  description: string | null;
  extract: string;
  thumbnail: string | null;
  url: string;
  disambiguation: boolean;
}

export interface WikiCandidate {
  title: string;
  description: string | null;
  url: string;
}

export function wikiSummaryUrl(title: string, lang = "nl"): string {
  return `https://${lang}.wikipedia.org/api/rest_v1/page/summary/${encodeURIComponent(title.trim().replace(/ /g, "_"))}`;
}

export function wikiSearchUrl(query: string, lang = "nl"): string {
  const params = new URLSearchParams({
    action: "opensearch",
    search: query,
    limit: "5",
    namespace: "0",
    format: "json",
    origin: "*",
  });
  return `https://${lang}.wikipedia.org/w/api.php?${params.toString()}`;
}

export function parseWikiSummary(json: unknown, lang = "nl"): WikiSummary | null {
  if (!json || typeof json !== "object") return null;
  const data = json as Record<string, any>;
  if (typeof data.title !== "string" || typeof data.extract !== "string") return null;
  const url =
    data.content_urls?.mobile?.page ??
    data.content_urls?.desktop?.page ??
    `https://${lang}.wikipedia.org/wiki/${encodeURIComponent(String(data.title).replace(/ /g, "_"))}`;
  return {
    lang,
    title: data.title,
    description: typeof data.description === "string" ? data.description : null,
    extract: data.extract,
    thumbnail: typeof data.thumbnail?.source === "string" ? data.thumbnail.source : null,
    url,
    disambiguation: data.type === "disambiguation",
  };
}

/** Opensearch returns [query, titles[], descriptions[], urls[]]. */
export function parseWikiSearch(json: unknown): WikiCandidate[] {
  if (!Array.isArray(json) || json.length < 4) return [];
  const [, titles, descriptions, urls] = json as [string, string[], string[], string[]];
  if (!Array.isArray(titles)) return [];
  return titles.map((title, i) => ({
    title,
    description: descriptions?.[i] || null,
    url: urls?.[i] ?? `https://nl.wikipedia.org/wiki/${encodeURIComponent(title.replace(/ /g, "_"))}`,
  }));
}

/**
 * Titles to try for a name, most specific first:
 * "AD (Algemeen Dagblad)" -> ["AD (Algemeen Dagblad)", "Algemeen Dagblad", "AD"].
 */
export function wikiTitleCandidates(name: string): string[] {
  const clean = name.replace(/\s+/g, " ").trim();
  const titles = [clean];
  const paren = clean.match(/^(.*?)\s*\((.+)\)$/);
  if (paren) titles.push(paren[2].trim(), paren[1].trim());
  return Array.from(new Set(titles.filter((title) => title.length >= 2))).slice(0, 3);
}

/** A search hit is the same thing when its title (without a "(…)" qualifier) equals the name. */
export function isSameTitle(title: string, name: string): boolean {
  const norm = (value: string) => slugify(value.replace(/\(.*?\)/g, " "));
  return norm(title) !== "" && norm(title) === norm(name);
}

export function wikiSearchPageUrl(query: string, lang = "nl"): string {
  return `https://${lang}.wikipedia.org/w/index.php?${new URLSearchParams({ search: query, ns0: "1" }).toString()}`;
}

// --- Is it the same one? ---------------------------------------------------------------------
// A name alone finds namesakes: "Michael de Jong", the klusjesman of the Deventer moordzaak, got the
// page of a blues guitarist who died in 2018, and "De Jong" the page about the surname (2026-11-21);
// Philip Young (50, a British councillor) the page of an American ambassador (1910-1987; Story 14.43).
// Measured 2026-11-21 on 240 names of six days of news (116 with a page by name, 20 of them wrong;
// one judge): the rule below keeps 74 of the 96 right pages and shows 2 wrong ones (websites named
// after a word), no wrong person; Michael de Jong and Philip Young fall away. A page that does not
// fit is one tap away ("Toch tonen"). Measure again before changing it.

/** The Wikipedia page of a Wikidata item (the propaganda model knows the item of some entities). */
export function wikidataSitelinksUrl(qid: string): string {
  const params = new URLSearchParams({
    action: "wbgetentities",
    ids: qid,
    props: "sitelinks",
    sitefilter: "nlwiki|enwiki",
    format: "json",
    origin: "*",
  });
  return `https://www.wikidata.org/w/api.php?${params.toString()}`;
}

/** The nl (else en) Wikipedia title of a Wikidata item, or null. */
export function parseWikidataSitelink(json: unknown, qid: string): { lang: string; title: string } | null {
  const sitelinks = (json as any)?.entities?.[qid]?.sitelinks;
  if (!sitelinks || typeof sitelinks !== "object") return null;
  for (const lang of ["nl", "en"]) {
    const title = sitelinks[`${lang}wiki`]?.title;
    if (typeof title === "string" && title) return { lang, title };
  }
  return null;
}

export function isWikidataId(value: string | null | undefined): value is string {
  return typeof value === "string" && /^Q\d+$/.test(value);
}

const NAME_PAGE =
  /\b(achternaam|familienaam|voornaam|jongensnaam|meisjesnaam|doorverwijspagina|surname|given name|family name|name list|disambiguation|referred to by the same term)\b/i;

/** A page about the name itself (a surname, a first name) or a list of meanings: never the person or organisation. */
export function isNamePage(summary: Pick<WikiSummary, "description" | "disambiguation">): boolean {
  return summary.disambiguation || NAME_PAGE.test(summary.description ?? "");
}

/** A name of one word ("Demi", "Taghi", "Masako"): for a person the page is about the name, not about them (owner 2026-11-21). */
export function isOneWordName(name: string): boolean {
  return name.trim().split(/\s+/).length < 2;
}

/** Words that say nothing about who or what a page is about: function words, months, nationalities. */
const GENERIC_WORDS = new Set(
  (
    "aan af al als alles alleen andere ander anders bij binnen dan dat de den der des deze die dit door een eens en enige er " +
    "haar heb hebben heeft hem het hier hij hoe hun ik in is je jij kan kon komt maar me meer men met mij mijn na naar niet niets nog nu " +
    "of om omdat ons ook op over reeds te tegen toch toen tot twee u uit van veel voor waar was wat we wel werd werden wie wij wil worden " +
    "wordt zal ze zei zelf zich zij zijn zo zonder zou zoals sinds onder tussen tijdens waarin waarbij waarna daarna daarnaast daarbij " +
    "echter eerder later eerste tweede derde jaar jaren dag dagen keer vooral steeds verder via vanaf rond ruim bijna " +
    "geboren overleden bekend bekende grote groot nieuwe nieuw oud oude eigen enkele verschillende diverse " +
    "januari februari maart april mei juni juli augustus september oktober november december " +
    "the and for with from into over that this are was were has have its his her their they will been not but also who which when " +
    "born died known first second year years since january february march april may june july august october november december " +
    "nederland nederlands nederlandse nederlander nederlanders holland hollands " +
    "amerikaans amerikaanse amerikaan brits britse engels engelse schots schotse iers ierse welsh duits duitse duitser frans franse fransman " +
    "belgisch belgische vlaams vlaamse waals italiaans italiaanse spaans spaanse portugees portugese russisch russische rus oekraiens oekraiense " +
    "pools poolse zweeds zweedse noors noorse deens deense fins finse grieks griekse turks turkse marokkaans marokkaanse surinaams surinaamse " +
    "chinees chinese japans japanse koreaans koreaanse indiaas indiase iraans iraanse israelisch israelische palestijns palestijnse " +
    "canadees canadese mexicaans mexicaanse braziliaans braziliaanse argentijns argentijnse australisch australische oostenrijks oostenrijkse " +
    "zwitsers zwitserse hongaars hongaarse tsjechisch tsjechische roemeens roemeense servisch servische kroatisch kroatische afrikaans afrikaanse " +
    "egyptisch egyptische saoedisch saoedische syrisch syrische iraaks iraakse afghaans afghaanse pakistaans pakistaanse europees europese " +
    "american british english scottish irish german french belgian italian spanish portuguese russian ukrainian polish swedish norwegian " +
    "danish finnish greek turkish chinese japanese korean indian iranian israeli canadian mexican brazilian australian austrian swiss european"
  ).split(/\s+/),
);

/**
 * Stems that stand in at least a fifth of the news (title, headlines and analysis of 1,517 news items
 * of 2026-10-12 to 11-13): the words of the analysis itself ("bron", "framing"), not of one person.
 */
const COMMON_IN_NEWS = new Set(
  (
    "aandacht aankondiging aanleiding aantal aantall aard achter achtergrond agenda aldu algeme algemen alle " +
    "alternatiev analys anoniem argument artikel autoriteit baseert basi bedoeld bedrag beeld beid belang beleid " +
    "benadrukt benoemd benoemt beoordeeld beoordeelt beoordel beoordeling bepaald bepaalt bepal beperkt bericht " +
    "berichtgeving beschikbaar beschikbar beschrev beschrijft beschrijving besluit besprok bestaan bestaat betekeni " +
    "betekent betreft betrokk betrokken bevat bevestig bevestigd bevestiging bevestigt bewering bewij bewust " +
    "bijvoorbeeld binn blijft blijkt blijv bod breder brengt broadcaster bron bronn bronvermelding buit buitenlands " +
    "centraal cijfer citaat citat citeert claim commercial commercieel commerciel conclusi concreet concret " +
    "conflict context control critici daadwerkelijk daar daardoor daarme daarom daarvan data datum debat deel " +
    "definiti deskundig detail dezelfd direct discussi document doen doet doordat drie duidelijk duiding dus echt " +
    "economisch eenzijdig eerst effect elkaar enig enkel ernstig ervan ervar ervaring eventuel exact expert " +
    "expertis expliciet extern feit feitelijk financiel financiering fram framing functi gaan gaat gebaseerd " +
    "gebeurd gebeurteni gebied gebracht gebruik gebruikt geciteerd gecontroleerd gedaan gedeeld gedrag geeft geen " +
    "gefinancierd gegev gegeven gekoppeld geld geldt gemaakt gemeld gemet genoemd gepresenteerd gepubliceerd " +
    "geraadpleegd getoetst geven geverifieerd gevolg gevraagd geweest gezegd gezi ging goed groep grondslag grot " +
    "had hebb hele hen herkomst hetzelfd historisch hoeveel hoog huidig human hyperbool iets impliciet incident " +
    "individuel indruk informati inhoud inhoudelijk inschatt instanti interest international interpretati interview " +
    "intro journalist journalistiek juist juridisch kader kant kenni kern keuz kiest klein klopt komen kop kopp " +
    "koppeling koppelt kort kost krant krijg krijgt kritiek kritisch kunn kwam laag laat land lang laten legg legt " +
    "leid leidt levert lezer lezing ligg ligt lijkt lijn link lokal maakt maatregel maatschappelijk mainstream " +
    "maken media medium mee meerder meest meld meldt mening mens metafoor middel minder ministeri moeilijk moet " +
    "mogelijk moment moraliteit naam naast nader nadruk namen narratief national neemt neergezet nemen news niemand " +
    "nodig noem noemt officiel omvang onafhankelijk onafhankelijkheid onbekend onderbouw onderbouwd onderbouwing " +
    "onderbouwt onderdeel onderscheid onderwerp onderzocht onderzoek onderzoeker onduidelijk ongeveer onjuist onlin " +
    "ontbreekt ontbrek onterecht ontstaat oordeel oorzaak open openbaar opgenom opvallend opzicht organisati " +
    "overgenom overheid overzicht partij pas past patroon per period persbericht persoon persoonlijk perspectief " +
    "plaat plaats plaatst politi politiek positi positief praktijk preci preciez present presenteert primair " +
    "probleem profiteert publicati publiek raakt reacti reageert recht redacti reden regel relati relevant reputati " +
    "richt risico rol rtl ruimt rust samen samenvatting schad schrijft selecti sensationeel sind situati " +
    "slachtoffer slecht sluit social specifiek speelt spel sprak spreekt staan staat stand standpunt statu stell " +
    "stelling stelt stem stemm sterk steun strategisch suggereert tegelijk tegenover tekst ten term terug terwijl " +
    "tijd tijden timing titel toe toegelicht toegeschrev toelichting toepassing toets toetsing toon toont tuss " +
    "tweed uitgelegd uitkomst uitleg uitsluitend uitspraak uitsprak vaak valt vanuit vast vastgesteld vaststaand " +
    "veiligheid verantwoordelijk verantwoordelijkheid verband vergelijk vergelijkbar vergelijking verhaal verhoudt " +
    "verificati verkeerd verklar verklaring vermeld vermelding vermeldt verschijnt verschil verschill verschillend " +
    "verslag verslaggeving versterkt verwacht verwijst verwijzing vind volg volgen volgt volledig voorbeeld voordat " +
    "voorspelling vorm vraag vraagt vrag vrijwel waardoor waarom waarop waarvan wanneer waren weer weergav " +
    "weergegev weet weg wegen weinig welk werk werkelijk werkt weten wijst woord woordvoerder word zaak zaken zegg " +
    "zegt zet zett zichtbaar zien ziet zin zit zoal zoud zowel"
  ).split(/\s+/),
);

function fold(text: string): string {
  return text.normalize("NFKD").replace(/\p{Mn}/gu, "").toLowerCase();
}

/** Crude Dutch/English stemming: zangers → zanger, partijen → partij, politicus stays. */
function stem(word: string): string {
  for (const suffix of ["eren", "ingen", "en", "es", "s", "e"]) {
    if (word.endsWith(suffix) && word.length - suffix.length >= 4) return word.slice(0, -suffix.length);
  }
  return word;
}

/** Content words of a text (stemmed), without generic words and the words of the name itself. */
export function contentWords(text: string, name = "", { rare = false } = {}): Set<string> {
  const nameWords = new Set(fold(name).split(/[^a-z0-9]+/));
  const out = new Set<string>();
  for (const word of fold(text).split(/[^a-z0-9]+/)) {
    if (word.length < 3 || /^\d+$/.test(word) || GENERIC_WORDS.has(word) || nameWords.has(word)) continue;
    const stemmed = stem(word);
    if (GENERIC_WORDS.has(stemmed) || (rare && COMMON_IN_NEWS.has(stemmed))) continue;
    out.add(stemmed);
  }
  return out;
}

/** Below this length a word only counts when it is the same word, not part of a compound. */
const COMPOUND_MIN = 6;

/** Words of `page` that are in `other`; a compound counts ("peiler" in "opiniepeiler", "gitarist" in "bluesgitarist"). */
export function sharedWords(page: Set<string>, other: Set<string>): string[] {
  const long = Array.from(other).filter((word) => word.length >= COMPOUND_MIN);
  const shared: string[] = [];
  page.forEach((word) => {
    if (other.has(word)) shared.push(word);
    else if (word.length >= COMPOUND_MIN && long.some((item) => item.includes(word) || word.includes(item))) shared.push(word);
  });
  return shared;
}

function wordPattern(value: string, flags: string): RegExp {
  const escaped = value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`(^|[^\\p{L}])${escaped}($|[^\\p{L}])`, flags);
}

/** The lines and sentences of `text` that name `name` (a person also by surname, capitalised). */
export function sentencesNaming(text: string, name: string, person = false): string {
  const parts = name.trim().split(/\s+/);
  if (!parts[0]) return "";
  const full = wordPattern(parts.join(" "), "iu");
  const surname = person && parts.length > 1 ? wordPattern(parts[parts.length - 1], "u") : null;
  return text
    .split(/(?<=[.!?])\s+|\n+/)
    .filter((sentence) => full.test(sentence) || (surname !== null && surname.test(sentence)))
    .join("\n");
}

/** What the app knows to check a page against. */
export interface WikiContext {
  /** About this name itself: its role or description in the propaganda model. Counts as near. */
  about?: string;
  /** The news it is in (titles, headlines, analysis): near where it names it; the rest needs more. */
  news?: string;
}

/** The context as word sets, computed once per context. */
export interface ContextWords {
  near: Set<string>;
  far: Set<string>;
}

export function contextWords(context: WikiContext, name: string, person = false): ContextWords {
  const news = context.news ?? "";
  const about = context.about ?? "";
  return {
    near: contentWords(`${about}\n${sentencesNaming(news, name, person)}`, name),
    far: contentWords(`${about}\n${news}`, name, { rare: true }),
  };
}

/** One word of the page near the name, or this many words elsewhere that are rare in the news. */
export const NEAR_MIN = 1;
export const FAR_MIN = 3;

/**
 * The words a page found by name shares with what the app knows; empty = it does not fit (probably a
 * namesake), and a page about the name itself never fits.
 */
export function fitEvidence(summary: WikiSummary, words: ContextWords, name: string): string[] {
  if (isNamePage(summary)) return [];
  const text = `${summary.description ?? ""} ${summary.extract}`;
  const near = sharedWords(contentWords(text, name), words.near);
  if (near.length >= NEAR_MIN) return near;
  const far = sharedWords(contentWords(text, name, { rare: true }), words.far);
  return far.length >= FAR_MIN ? far : [];
}

/** Every text of a value (strings of nested arrays and objects), links left out. */
export function textsOf(value: unknown, out: string[] = []): string[] {
  if (typeof value === "string") {
    if (!/^https?:\/\//.test(value)) out.push(value);
  } else if (Array.isArray(value)) {
    value.forEach((item) => textsOf(item, out));
  } else if (value && typeof value === "object") {
    Object.entries(value as Record<string, unknown>).forEach(([key, item]) => {
      if (!/url/i.test(key)) textsOf(item, out);
    });
  }
  return out;
}

/** What the news says, to check a Wikipedia page against: its title, headlines, gists and analysis. */
export function newsText(input: Pick<ExploreInput, "event" | "articles" | "insight">): string {
  return [
    input.event.title,
    ...input.articles.map((article) => article.title),
    ...input.articles.map((article) => article.digest?.text ?? ""),
    ...textsOf(input.insight),
  ]
    .filter(Boolean)
    .join("\n");
}
