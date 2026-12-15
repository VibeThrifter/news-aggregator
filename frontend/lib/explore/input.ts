/**
 * Turn raw API data into the exploration input: resolved outlets, normalised article URLs and
 * a lookup that maps the (LLM) URLs in insights back to articles and outlets.
 */

import type { AggregationResponse, ArticleBiasAnalysis, EventDocument, EventEntity, EventRelation, TalkshowQuote } from "@/lib/types";

import type { Episode } from "./chronology";
import { findOutletByName, findOutletByUrl } from "./media-landscape";
import { normalizeUrl, slugify, urlFingerprint, urlHost } from "./normalize";
import { splitLlmSummary } from "./summary";
import type {
  ArticleCopy,
  ArticleDigest,
  ExploreArticle,
  ExploreAvailability,
  ExploreInput,
  ExploreOutlet,
  ExploreRelease,
  ExploreTalkshow,
  FoundVoice,
  HeadlineChange,
  OutletProfile,
  SponsoredStudy,
} from "./types";

export interface RawExploreArticle {
  id: number;
  title: string;
  url: string;
  source_name: string | null;
  published_at: string | null;
  /** When the app fetched the text (Story 14.59) */
  fetched_at?: string | null;
  is_international: boolean | null;
  source_country: string | null;
  /** source_metadata.spectrum: 0..10, "alternative" or null */
  spectrum: number | string | null;
  /** source_metadata.digest: Dutch gist of a foreign article, written by the backend job */
  digest?: { nl?: unknown; basis?: unknown } | null;
  /** source_metadata.links: pages of other sites the article text links to */
  links?: unknown;
  /** source_metadata.title_history: earlier headlines (Story 14.32) */
  title_history?: unknown;
  /** source_metadata.sponsored: studies whose sponsor the text names (Story 14.36) */
  sponsored?: unknown;
  /** articles.summary: only loaded for talk show parts, whose piece it is (Story 14.46) */
  summary?: string | null;
  /** source_metadata.talkshow: a talk show part about this news (Story 14.46), see TalkshowPart */
  talkshow?: unknown;
  /** source_metadata.press_release: a press release as a source of this news (Story 14.56) */
  release?: unknown;
  /** event_articles.scoring_breakdown.found_voice: added for a missing voice (AI search, approved) */
  found?: { perspective?: unknown; who?: unknown; gist?: unknown; gap_key?: unknown } | null;
  /** event_articles.scoring_breakdown.copy: the same text as other articles (Story 14.27) */
  copy?: {
    group?: unknown;
    share?: unknown;
    match?: unknown;
    probability?: unknown;
    source?: unknown;
    agency?: unknown;
    likely_agency?: unknown;
    publisher?: unknown;
  } | null;
}

/** A news item of the same story (events.story_id, Story 14.54) */
export interface RawStoryItem {
  id: number;
  slug: string | null;
  first_seen_at: string | null;
  article_count: number | null;
  /** Its newest llm_insights.summary: the first line is the only title we may show (copyright) */
  summary: string | null;
}

export interface RawExploration {
  event: {
    id: number;
    slug: string | null;
    event_type: string | null;
    article_count: number | null;
    first_seen_at: string | null;
    last_updated_at: string | null;
    archived_at: string | null;
    /** The story this item belongs to (Story 14.54) */
    story_id?: number | null;
    /** Set when all its articles moved to that item (Story 14.54) */
    merged_into_event_id?: number | null;
  };
  /** The items of its story with articles, this one included, oldest first (Story 14.54) */
  story?: RawStoryItem[];
  articles: RawExploreArticle[];
  insight: AggregationResponse | null;
  entities: EventEntity[];
  relations: EventRelation[];
  /** Government and party documents about this news (Story 14.29) */
  documents?: EventDocument[];
  /** Table event_coverage (Story 14.49) */
  coverage?: import("./texts").EventCoverage | null;
  bias: ArticleBiasAnalysis[];
  availability: ExploreAvailability;
}

function parseSpectrum(value: number | string | null | undefined): number | "alternative" | null {
  if (value === null || value === undefined || value === "") return null;
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (value.trim().toLowerCase() === "alternative" || value.trim().toLowerCase() === "alternatief") {
    return "alternative";
  }
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function parseDigest(value: RawExploreArticle["digest"]): ArticleDigest | null {
  if (!value || typeof value !== "object") return null;
  const text = typeof value.nl === "string" ? value.nl.trim() : "";
  return text ? { text, basis: value.basis === "title" ? "title" : "text" } : null;
}

function parseLinks(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((link): link is string => typeof link === "string" && /^https?:\/\//.test(link)).slice(0, 20);
}

function parseTitleHistory(value: unknown): HeadlineChange[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((entry) => {
    if (!entry || typeof entry !== "object") return [];
    const title = text((entry as { title?: unknown }).title, 512);
    const until = text((entry as { until?: unknown }).until, 40);
    return title && until && !Number.isNaN(Date.parse(until)) ? [{ title, until }] : [];
  });
}

function parseSponsored(value: unknown): SponsoredStudy[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((entry) => {
    if (!entry || typeof entry !== "object") return [];
    const raw = entry as { sponsor?: unknown; researcher?: unknown; sentence?: unknown; self?: unknown };
    const sponsor = text(raw.sponsor, 120);
    const sentence = text(raw.sentence, 300);
    return sponsor && sentence ? [{ sponsor, researcher: text(raw.researcher, 120), sentence, self: raw.self === true }] : [];
  }).slice(0, 3);
}

function text(value: unknown, max: number): string | null {
  return typeof value === "string" && value.trim() ? value.trim().slice(0, max) : null;
}

function parseFoundVoice(value: RawExploreArticle["found"]): FoundVoice | null {
  if (!value || typeof value !== "object") return null;
  const perspective = text(value.perspective, 200);
  if (!perspective) return null;
  const gapKey = text(value.gap_key, 80);
  return {
    perspective,
    who: text(value.who, 160),
    gist: text(value.gist, 600),
    gapKey: gapKey && /^(gap|own):[\w-]+$/.test(gapKey) ? gapKey : null,
  };
}

function share(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : null;
}

function parseCopy(value: RawExploreArticle["copy"]): ArticleCopy | null {
  if (!value || typeof value !== "object") return null;
  const { group, match } = value;
  const part = share(value.share);
  const probability = share(value.probability);
  if (!Number.isInteger(group) || !Number.isInteger(match) || part === null || probability === null) return null;
  return {
    group: group as number,
    share: part,
    match: match as number,
    probability,
    source: value.source === "persbureau" || value.source === "uitgever" ? value.source : null,
    agency: text(value.agency, 40),
    likelyAgency: text(value.likely_agency, 40),
    publisher: text(value.publisher, 120),
  };
}

function seconds(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? Math.floor(value) : 0;
}

/** A talk show part (Story 14.46): its metadata and the piece (articles.summary), or null. */
export function parseTalkshow(value: unknown, summary: string | null | undefined): ExploreTalkshow | null {
  if (!value || typeof value !== "object") return null;
  const raw = value as Record<string, unknown>;
  const videoId = text(raw.video_id, 20);
  const programme = text(raw.programme, 120);
  if (!videoId || !/^[\w-]+$/.test(videoId) || !programme) return null;
  const quotes: TalkshowQuote[] = (Array.isArray(raw.quotes) ? raw.quotes : []).flatMap((entry) => {
    if (!entry || typeof entry !== "object") return [];
    const quote = entry as Record<string, unknown>;
    const gist = text(quote.gist, 600);
    return gist
      ? [{ speaker: text(quote.speaker, 120), role: text(quote.role, 120), gist, quote: text(quote.quote, 300), t: seconds(quote.t) }]
      : [];
  });
  return {
    videoId,
    start: seconds(raw.start),
    programme,
    broadcaster: text(raw.broadcaster, 120),
    videoTitle: text(raw.video_title, 300),
    topic: text(raw.topic, 400),
    paragraphs: (summary ?? "")
      .split(/\n\s*\n/)
      .map((part) => part.trim())
      .filter(Boolean),
    quotes,
  };
}

/** A press release as a source (Story 14.56): its own address and sender, or null. */
export function parseRelease(value: unknown, sourceName: string | null | undefined): ExploreRelease | null {
  if (!value || typeof value !== "object") return null;
  const raw = value as Record<string, unknown>;
  const url = text(raw.url, 2048);
  if (!url || !/^https?:\/\//.test(url)) return null;
  const sender = text(raw.sender, 255) ?? text(sourceName, 255) ?? urlHost(url) ?? "Persbericht";
  return { url, sender };
}

function resolveProfile(article: RawExploreArticle): OutletProfile | null {
  if (article.is_international) {
    return findOutletByUrl(article.url) ?? findOutletByName(article.source_name);
  }
  return findOutletByName(article.source_name) ?? findOutletByUrl(article.url);
}

export function buildExploreInput(raw: RawExploration): ExploreInput {
  const outlets = new Map<string, ExploreOutlet>();
  const articles: ExploreArticle[] = [];

  const sortedArticles = [...raw.articles].sort((a, b) => {
    const ta = a.published_at ? Date.parse(a.published_at) : Number.POSITIVE_INFINITY;
    const tb = b.published_at ? Date.parse(b.published_at) : Number.POSITIVE_INFINITY;
    return ta - tb || a.id - b.id;
  });

  for (const rawArticle of sortedArticles) {
    // A talk show (Story 14.46) is a programme, never a newspaper of the media landscape
    const talkshow = parseTalkshow(rawArticle.talkshow, rawArticle.summary);
    // A press release (Story 14.56) is a source of its sender, never an outlet of the media landscape
    const release = talkshow ? null : parseRelease(rawArticle.release, rawArticle.source_name);
    const profile = talkshow || release ? null : resolveProfile(rawArticle);
    const name = talkshow?.programme ?? release?.sender ?? profile?.name ?? rawArticle.source_name ?? (urlHost(rawArticle.url) || "Onbekende bron");
    const key = talkshow
      ? `talkshow-${slugify(name) || rawArticle.id}`
      : release
        ? `persbericht-${slugify(name) || rawArticle.id}`
        : (profile?.key ?? (slugify(name) || `bron-${rawArticle.id}`));
    const isInternational = Boolean(rawArticle.is_international);
    const spectrum = parseSpectrum(rawArticle.spectrum) ?? profile?.spectrum ?? null;

    let outlet = outlets.get(key);
    if (!outlet) {
      outlet = {
        key,
        name,
        domain: profile?.domains[0] ?? (urlHost(release?.url ?? rawArticle.url) || null),
        isInternational,
        country: rawArticle.source_country ?? profile?.country ?? (isInternational ? null : "NL"),
        spectrum: typeof spectrum === "number" ? spectrum : null,
        isAlternative: spectrum === "alternative",
        x: typeof spectrum === "number" ? spectrum : (profile?.politicalX ?? null),
        establishment: isInternational ? null : (profile?.establishment ?? null),
        articleIds: [],
        firstPublishedAt: rawArticle.published_at ?? null,
        profile,
        ...(talkshow ? { talkshow: true } : {}),
        ...(release ? { release: true } : {}),
      };
      outlets.set(key, outlet);
    }
    outlet.articleIds.push(rawArticle.id);
    const foundVoice = parseFoundVoice(rawArticle.found);
    if (foundVoice) outlet.foundVoice = true;

    articles.push({
      id: rawArticle.id,
      title: rawArticle.title,
      url: release?.url ?? rawArticle.url,
      urlKey: normalizeUrl(rawArticle.url),
      fingerprint: urlFingerprint(rawArticle.url),
      outletKey: key,
      outletName: name,
      publishedAt: rawArticle.published_at ?? null,
      fetchedAt: rawArticle.fetched_at ?? null,
      isInternational,
      sourceCountry: rawArticle.source_country ?? null,
      digest: parseDigest(rawArticle.digest),
      foundVoice,
      copy: parseCopy(rawArticle.copy),
      links: parseLinks(rawArticle.links),
      titleHistory: parseTitleHistory(rawArticle.title_history),
      sponsored: parseSponsored(rawArticle.sponsored),
      ...(talkshow ? { talkshow } : {}),
      ...(release ? { release } : {}),
    });
  }

  // A foreign paper in an angle of the analysis was read as a source (Story 14.57); the old prompt
  // never put one there
  const inAngles = new Set(
    (raw.insight?.clusters ?? []).flatMap((cluster) => (cluster.sources ?? []).map((source) => normalizeUrl(source.url ?? ""))),
  );
  for (const article of articles) {
    if (article.isInternational && inAngles.has(article.urlKey)) {
      const outlet = outlets.get(article.outletKey);
      if (outlet) outlet.asSource = true;
    }
  }

  const bias: Record<number, ArticleBiasAnalysis> = {};
  for (const analysis of raw.bias) {
    const existing = bias[analysis.article_id];
    if (!existing || Date.parse(analysis.analyzed_at) > Date.parse(existing.analyzed_at)) {
      bias[analysis.article_id] = analysis;
    }
  }

  const summary = splitLlmSummary(raw.insight?.summary);

  return {
    event: {
      id: raw.event.id,
      slug: raw.event.slug,
      title: summary.title ?? `Event #${raw.event.id}`,
      eventType: raw.event.event_type,
      articleCount: raw.event.article_count ?? articles.length,
      firstSeenAt: raw.event.first_seen_at,
      lastUpdatedAt: raw.event.last_updated_at,
      archived: Boolean(raw.event.archived_at),
      isDemo: raw.event.id < 0,
    },
    summary,
    articles,
    // A talk show is a source like the others (owner 2026-12-01): one the analysis has not read yet
    // stands where a newspaper that joined later stands
    outlets: Array.from(outlets.values()),
    insight: raw.insight,
    entities: raw.entities,
    relations: raw.relations,
    documents: raw.documents ?? [],
    coverage: raw.coverage ?? null,
    story: storyEpisodes(raw, summary.title ?? `Event #${raw.event.id}`),
    bias,
    availability: raw.availability,
  };
}

/**
 * The items of this item's story as episodes, oldest first, this one included (with its own title).
 * An item without an analysis has no title we may show (copyright) and is left out. Empty when no
 * other item is left.
 */
export function storyEpisodes(raw: Pick<RawExploration, "event" | "story">, title: string): Episode[] {
  const episodes: Episode[] = [];
  for (const item of raw.story ?? []) {
    if (item.id === raw.event.id || episodes.some((episode) => episode.eventId === item.id)) continue;
    const itemTitle = splitLlmSummary(item.summary).title;
    if (!itemTitle) continue;
    episodes.push({ eventId: item.id, slug: item.slug ?? null, title: itemTitle, firstSeenAt: item.first_seen_at ?? null, articleCount: item.article_count ?? null });
  }
  if (episodes.length === 0) return [];
  episodes.push({
    eventId: raw.event.id,
    slug: raw.event.slug,
    title,
    firstSeenAt: raw.story?.find((item) => item.id === raw.event.id)?.first_seen_at ?? raw.event.first_seen_at,
    articleCount: raw.event.article_count,
  });
  const at = (episode: Episode) => (episode.firstSeenAt ? Date.parse(episode.firstSeenAt) : Number.NaN);
  return episodes.sort((a, b) => (at(a) || 0) - (at(b) || 0) || a.eventId - b.eventId);
}

/** The video id of a YouTube link (watch?v=, youtu.be/), or null. */
export function youtubeId(url: string): string | null {
  const match = url.match(/(?:youtube\.com\/watch\?(?:[^#]*&)?v=|youtu\.be\/)([\w-]{6,20})/);
  return match ? match[1] : null;
}

export interface ResolvedUrl {
  article: ExploreArticle | null;
  outletKey: string | null;
}

/** Maps URLs from insights (and outlet names from the LLM) back to articles and outlets. */
export class ArticleIndex {
  private byKey = new Map<string, ExploreArticle>();
  private byFingerprint = new Map<string, ExploreArticle[]>();
  private byId = new Map<number, ExploreArticle>();
  private outletByKey = new Map<string, ExploreOutlet>();
  private outletByDomain = new Map<string, string>();
  private outletByName = new Map<string, string>();
  /** Talk show parts by video id: the first part, for a link to the video without its start */
  private byVideo = new Map<string, ExploreArticle>();

  constructor(input: ExploreInput) {
    for (const article of input.articles) {
      this.byKey.set(article.urlKey, article);
      this.byId.set(article.id, article);
      if (article.talkshow) {
        // Every YouTube link has the same fingerprint ("youtube.com#watch"): by its video instead
        if (!this.byVideo.has(article.talkshow.videoId)) this.byVideo.set(article.talkshow.videoId, article);
      } else {
        const list = this.byFingerprint.get(article.fingerprint) ?? [];
        list.push(article);
        this.byFingerprint.set(article.fingerprint, list);
      }
      const host = urlHost(article.url);
      // Every talk show is on YouTube: its host says nothing about the outlet
      if (host && !article.talkshow && !this.outletByDomain.has(host)) {
        this.outletByDomain.set(host, article.outletKey);
      }
    }
    for (const outlet of input.outlets) {
      this.outletByKey.set(outlet.key, outlet);
      this.outletByName.set(slugify(outlet.name), outlet.key);
      for (const alias of outlet.profile?.aliases ?? []) {
        this.outletByName.set(slugify(alias), outlet.key);
      }
      for (const domain of outlet.profile?.domains ?? []) {
        this.outletByDomain.set(domain, outlet.key);
      }
    }
  }

  article(id: number): ExploreArticle | null {
    return this.byId.get(id) ?? null;
  }

  outlet(key: string | null | undefined): ExploreOutlet | null {
    return key ? (this.outletByKey.get(key) ?? null) : null;
  }

  /** Resolve an insight URL: exact normalised match, then a unique fingerprint match, then the host. */
  resolveUrl(url: string | null | undefined): ResolvedUrl {
    if (!url) return { article: null, outletKey: null };
    const exact = this.byKey.get(normalizeUrl(url));
    if (exact) return { article: exact, outletKey: exact.outletKey };
    const video = this.byVideo.size ? this.byVideo.get(youtubeId(url) ?? "") : undefined;
    if (video) return { article: video, outletKey: video.outletKey };
    const candidates = this.byFingerprint.get(urlFingerprint(url));
    if (candidates && candidates.length === 1) {
      return { article: candidates[0], outletKey: candidates[0].outletKey };
    }
    const host = urlHost(url);
    const fromHost = this.outletByDomain.get(host);
    if (fromHost) return { article: null, outletKey: fromHost };
    const profile = findOutletByUrl(url);
    if (profile && this.outletByKey.has(profile.key)) {
      return { article: null, outletKey: profile.key };
    }
    return { article: null, outletKey: null };
  }

  /** Outlet keys for a list of insight URLs (deduplicated, in order). */
  outletsForUrls(urls: (string | null | undefined)[] | null | undefined): string[] {
    const keys: string[] = [];
    for (const url of urls ?? []) {
      const { outletKey } = this.resolveUrl(url);
      if (outletKey && !keys.includes(outletKey)) {
        keys.push(outletKey);
      }
    }
    return keys;
  }

  /** Outlet key for a name the LLM used (media_analysis.source), falling back to an article URL. */
  outletForName(name: string | null | undefined, articleUrl?: string | null): string | null {
    if (articleUrl) {
      const { outletKey } = this.resolveUrl(articleUrl);
      if (outletKey) return outletKey;
    }
    if (!name) return null;
    const direct = this.outletByName.get(slugify(name));
    if (direct) return direct;
    const profile = findOutletByName(name);
    return profile && this.outletByKey.has(profile.key) ? profile.key : null;
  }
}
