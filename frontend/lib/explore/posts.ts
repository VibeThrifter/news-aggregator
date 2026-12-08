/**
 * Op X, Bluesky en Mastodon (Story 14.50): posts about this news that someone wrote themselves, a
 * small source next to the outlets. They come as documents of the news item (source "x", "bluesky" or "mastodon",
 * `backend/app/services/social_posts.py`) and are never an outlet or an article: they count in no
 * number of sources. The picture draws them smaller, in the angle whose view they share, or in a
 * group named after their own view; the platform is no view (owner 2026-12-07). Pure.
 */

import type { EventDocument } from "@/lib/types";

import type { ExploreInput } from "./types";

export const POST_PLATFORMS = {
  x: { name: "X", domain: "x.com" },
  bluesky: { name: "Bluesky", domain: "bsky.app" },
  mastodon: { name: "Mastodon", domain: "joinmastodon.org" },
} as const;

export type PostPlatform = keyof typeof POST_PLATFORMS;

export interface SocialPost {
  /** Stable per post: platform and the post's own number */
  key: string;
  platform: PostPlatform;
  url: string;
  /** The name of the account */
  name: string;
  handle: string | null;
  text: string;
  publishedAt: string | null;
  /** What the account says about itself */
  bio: string | null;
  followers: number | null;
  /** Only the start of the text could be read */
  clipped: boolean;
  /** The post it reacts to */
  quoted: { name: string; text: string } | null;
  /** Found by a search and judged by AI (not given by hand) */
  foundWithAi: boolean;
  /** The angle whose view it shares (`own`: a view no outlet has), as the analysis placed it */
  angle: { label: string; own: boolean } | null;
}

export const isPostDocument = (document: Pick<EventDocument, "source">): boolean =>
  Object.prototype.hasOwnProperty.call(POST_PLATFORMS, document.source);

export const postAnchor = (key: string) => `post:${key}`;

const text = (value: unknown): string | null => (typeof value === "string" && value.trim() ? value.trim() : null);

/** The posts of this news, the earliest first; a row without a writer or a text is left out. */
export function postsOf(input: Pick<ExploreInput, "documents">): SocialPost[] {
  const posts: SocialPost[] = [];
  for (const document of input.documents ?? []) {
    if (!isPostDocument(document)) continue;
    const body = document.details?.post;
    const name = text(body?.name) ?? text(document.location);
    const words = text(body?.text) ?? text(document.title);
    if (!name || !words) continue;
    const platform = document.source as PostPlatform;
    const id = document.url.split(/[?#]/)[0].replace(/\/+$/, "").split("/").pop() ?? document.url;
    const quoted = body?.quoted && text(body.quoted.text) ? { name: text(body.quoted.name) ?? "een ander", text: body.quoted.text.trim() } : null;
    posts.push({
      key: `${platform}-${id}`,
      platform,
      url: document.url,
      name,
      handle: text(body?.handle),
      text: words,
      publishedAt: document.published_at,
      bio: text(body?.bio),
      followers: typeof body?.followers === "number" ? body.followers : null,
      clipped: Boolean(body?.clipped),
      quoted,
      foundWithAi: Boolean(body?.found_by) && body?.found_by !== "admin",
      angle: body?.angle && text(body.angle.label) ? { label: body.angle.label.trim(), own: Boolean(body.angle.own) } : null,
    });
  }
  const at = (post: SocialPost) => (post.publishedAt ? Date.parse(post.publishedAt) : Number.POSITIVE_INFINITY);
  return posts.sort((a, b) => at(a) - at(b) || a.name.localeCompare(b.name, "nl"));
}

/** "X", "X en Bluesky" or "X, Bluesky en Mastodon": the platforms these posts stand on */
export function postPlatforms(posts: Pick<SocialPost, "platform">[]): string {
  const names = (Object.keys(POST_PLATFORMS) as PostPlatform[]).filter((platform) => posts.some((post) => post.platform === platform)).map((platform) => POST_PLATFORMS[platform].name);
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} en ${names[names.length - 1]}` : names.join("");
}

/** "1 bericht op X", "3 berichten op X en Bluesky" */
export function postCountLabel(posts: Pick<SocialPost, "platform">[]): string {
  return `${posts.length} ${posts.length === 1 ? "bericht" : "berichten"} op ${postPlatforms(posts)}`;
}

/** "@SGPnieuws" on X, "@user@server" on Mastodon, the handle as it is on Bluesky (a domain there) */
export function postHandle(post: Pick<SocialPost, "platform" | "handle">): string | null {
  if (!post.handle) return null;
  return post.platform === "bluesky" ? post.handle : `@${post.handle}`;
}
