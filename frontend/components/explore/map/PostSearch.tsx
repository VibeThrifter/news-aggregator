"use client";

import { useEffect, useState } from "react";
import useSWR, { mutate as revalidate } from "swr";
import { Loader2, Sparkles } from "lucide-react";

import { useAccess, type Access } from "@/lib/explore/access";
import { postsOf } from "@/lib/explore/posts";
import {
  postSearchForEvent,
  postSearchFresh,
  postSearchOutcome,
  postSearchRunning,
  requestPostSearch,
  type PostSearch,
  type PostSearchResult,
} from "@/lib/post-search";

import { useExplore } from "../ExploreContext";
import { SubHeading } from "../ui/primitives";

const REASONS: Record<Exclude<PostSearchResult, { ok: true }>["reason"], string> = {
  geen_toegang: "Deze toegangscode mag dit niet.",
  onbekend_event: "Dit nieuwsitem staat niet in de database.",
  limiet: "De daglimiet van deze code is bereikt.",
  druk: "Het is te druk, probeer het later nog eens.",
  niet_beschikbaar: "De database kent dit nog niet (migratie 032).",
};

/** After the backend is done its posts reach the website through the publisher (every 10 s) */
const PUBLISH_WAIT_MS = 60_000;
/** A request this long in the queue: the backend may not run */
const WAITING_MS = 60_000;

function justFinished(request: PostSearch | null | undefined) {
  return request?.status === "klaar" && request.finished_at !== null && Date.now() - Date.parse(request.finished_at) < PUBLISH_WAIT_MS;
}

export interface PostSearchState {
  access: Access;
  request: PostSearch | null;
  /** Something to show under "Wie praat?" */
  show: boolean;
}

/** The latest search for posts of this news, for every reader: looked at often while one runs. */
export function usePostSearch(): PostSearchState {
  const { exploration, eventId } = useExplore();
  const access = useAccess();
  const demo = exploration.input.event.isDemo;
  const shown = postsOf(exploration.input).length;

  const { data } = useSWR(demo ? null : ["post-search", eventId], () => postSearchForEvent(eventId), {
    refreshInterval: (latest) => (postSearchRunning(latest) || justFinished(latest) ? 3000 : 0),
    revalidateOnFocus: false,
  });
  const request = data ?? null;

  // What the backend kept and Supabase has now joins the page
  const published = request?.posts ?? 0;
  useEffect(() => {
    if (published > shown) void revalidate((key) => Array.isArray(key) && key[0] === "explore");
  }, [published, shown]);

  const show = !demo && (postSearchRunning(request) || access.canSearchPosts);
  return { access, request, show };
}

/**
 * Under "Wie praat?": a paying user or the admin lets the backend look for posts about this news
 * on X, Bluesky and Mastodon (Story 14.50); every reader sees that it runs, and what it keeps
 * stands with the news at once.
 */
export function PostSearchPanel({ state }: { state: PostSearchState }) {
  const { eventId } = useExplore();
  const { access, request } = state;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const start = async () => {
    if (!access.code) return;
    setBusy(true);
    setError(null);
    try {
      const result = await requestPostSearch(access.code, eventId);
      if (!result.ok) setError(REASONS[result.reason]);
      await revalidate(["post-search", eventId]);
    } catch {
      setError("Dat kon niet starten.");
    } finally {
      setBusy(false);
    }
  };

  const active = postSearchRunning(request);
  const fresh = postSearchFresh(request);
  if (active && request) {
    const waiting = access.canSearchPosts && request.status === "wachtrij" && Date.now() - Date.parse(request.created_at) > WAITING_MS;
    return (
      <p role="status" className="flex items-center gap-1.5 px-1 text-sm text-ink-700">
        <Loader2 size={14} className="animate-spin" aria-hidden="true" />
        {request.status === "wachtrij" ? "Berichten zoeken: in de wachtrij" : "Berichten zoeken op X, Bluesky en Mastodon. Dit duurt een paar minuten."}
        {waiting ? <span className="text-ink-500">· draait de backend?</span> : null}
      </p>
    );
  }
  if (!access.canSearchPosts) return null;
  return (
    <section aria-label="Berichten zoeken met AI" className="space-y-2 rounded-2xl border border-teal-200 bg-teal-50/40 p-3">
      <SubHeading className="flex items-center gap-1.5" tone="text-teal-800">
        <Sparkles size={14} aria-hidden="true" /> Vind meer op X · {access.role === "pro" ? "pro" : "admin"}
      </SubHeading>
      {fresh && request ? <p className="text-sm text-ink-700">{postSearchOutcome(request)}</p> : null}
      {request?.status === "fout" ? <p className="text-sm text-red-800">Dat lukte niet{request.status_reason ? `: ${request.status_reason}` : "."}</p> : null}
      {fresh ? null : (
        <button
          type="button"
          onClick={() => void start()}
          disabled={busy}
          className="inline-flex min-h-[40px] items-center gap-1.5 rounded-full bg-teal-700 px-4 text-sm font-semibold text-white hover:bg-teal-800 disabled:opacity-60"
        >
          {busy ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Sparkles size={16} aria-hidden="true" />}
          Zoek berichten op X, Bluesky en Mastodon
        </button>
      )}
      {error ? <p className="text-xs font-semibold text-red-700">{error}</p> : null}
    </section>
  );
}
