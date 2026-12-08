"use client";

import { ExternalLink } from "lucide-react";

import { POST_PLATFORMS, postHandle, postPlatforms, postsOf, type SocialPost } from "@/lib/explore/posts";
import { truncate } from "@/lib/explore/summary";

import { useExplore } from "../ExploreContext";
import { Favicon, SubHeading } from "../ui/primitives";

const when = new Intl.DateTimeFormat("nl-NL", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function postedAt(post: SocialPost): string | null {
  const t = post.publishedAt ? Date.parse(post.publishedAt) : NaN;
  return Number.isNaN(t) ? null : when.format(new Date(t));
}

/** The platform's own mark (X, Bluesky) */
export function PlatformMark({ post, size = 14, className = "" }: { post: Pick<SocialPost, "platform">; size?: number; className?: string }) {
  const platform = POST_PLATFORMS[post.platform];
  return <Favicon name={platform.name} domain={platform.domain} size={size} className={className} />;
}

/**
 * A post in full (Story 14.50): who wrote it and what the account says about itself, the post it
 * reacts to, the text as it was written, and the way to the post. Nothing of it is rewritten.
 */
export function PostCard({ post }: { post: SocialPost }) {
  const platform = POST_PLATFORMS[post.platform];
  const handle = postHandle(post);
  const posted = postedAt(post);
  return (
    <div className="space-y-2">
      <div className="flex items-start gap-2">
        <PlatformMark post={post} size={18} className="mt-0.5" />
        <div className="min-w-0">
          <p className="text-sm font-semibold leading-snug text-ink-900">{post.name}</p>
          <p className="text-xs text-ink-500">{[handle, `op ${platform.name}`, posted].filter(Boolean).join(" · ")}</p>
        </div>
      </div>
      {/* What it answers first: without it "Ik weet niet hoor" says nothing */}
      {post.quoted ? (
        <p className="border-l-2 border-paper-300 pl-2 text-xs leading-relaxed text-ink-600">
          Reageert op {post.quoted.name}: “{truncate(post.quoted.text, 160)}”
        </p>
      ) : null}
      <p className="whitespace-pre-line text-sm leading-relaxed text-ink-900">
        {post.text}
        {post.clipped && !post.text.endsWith("…") ? " …" : ""}
      </p>
      {post.bio ? <p className="text-xs leading-relaxed text-ink-500">Over zichzelf: {post.bio}</p> : null}
      <p className="flex flex-wrap items-center gap-x-3 text-xs text-ink-500">
        <a
          href={post.url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex min-h-[36px] items-center gap-1.5 text-sm font-semibold text-accent-blue"
        >
          {post.clipped ? `Lees verder op ${platform.name}` : `Bekijk op ${platform.name}`} <ExternalLink size={14} aria-hidden="true" />
        </a>
        {post.foundWithAi ? <span>Gevonden met AI.</span> : null}
      </p>
    </div>
  );
}

/** A long post shows its start; the whole text is one tap away on its platform */
const LIST_TEXT_CHARS = 420;

/**
 * Under "Wie praat?": who wrote about this news on X or Bluesky, after the outlets. A card of its
 * own: these voices speak in no article.
 */
export function PostsCard() {
  const { exploration } = useExplore();
  const posts = postsOf(exploration.input);
  if (posts.length === 0) return null;
  return (
    <section className="rounded-2xl border border-paper-300 bg-paper-50 px-4" aria-label={`Berichten op ${postPlatforms(posts)}`}>
      <div className="py-3">
        <SubHeading>Op {postPlatforms(posts)}</SubHeading>
      </div>
      <ul className="divide-y divide-paper-200 border-t border-paper-200">
        {posts.map((post) => (
          <li key={post.key} className="py-3">
            <PostCard post={post.text.length > LIST_TEXT_CHARS ? { ...post, text: truncate(post.text, LIST_TEXT_CHARS), clipped: true } : post} />
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Under "Alle bronnen en artikelen": the posts, after the outlets and their articles. */
export function PostRows({ posts }: { posts: SocialPost[] }) {
  return (
    <ul className="space-y-1.5">
      {posts.map((post) => (
        <li key={post.key} className="flex gap-2 text-sm">
          <span className="w-24 shrink-0 pt-0.5 text-xs text-ink-400">{postedAt(post) ?? ""}</span>
          <span className="min-w-0 flex-1">
            <a href={post.url} target="_blank" rel="noopener noreferrer" className="font-medium text-ink-900 underline-offset-2 hover:underline">
              {post.name} op {POST_PLATFORMS[post.platform].name}
            </a>
            <span className="mt-0.5 block text-xs text-ink-600">{truncate(post.text, 180)}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}
