"use client";

import { useEffect, useState } from "react";
import useSWR, { mutate as revalidate } from "swr";
import { Loader2, Sparkles } from "lucide-react";

import { useAccess, type Access } from "@/lib/explore/access";
import {
  requestResearch,
  researchFresh,
  researchOutcome,
  researchRequestForEvent,
  researchRunning,
  type ResearchRequest,
  type ResearchResult,
} from "@/lib/research";

import { useExplore } from "../ExploreContext";
import { SubHeading } from "../ui/primitives";
import { questionsKey, useQuestions } from "./Researched";

const REASONS: Record<Exclude<ResearchResult, { ok: true }>["reason"], string> = {
  geen_toegang: "Deze toegangscode mag dit niet.",
  onbekend_event: "Dit nieuwsitem staat niet in de database.",
  limiet: "De daglimiet van deze code is bereikt.",
  druk: "Het is te druk, probeer het later nog eens.",
  niet_beschikbaar: "De database kent dit nog niet (migratie 037).",
};

/** After the backend is done its rows reach the website through the publisher (every 10 s) */
const PUBLISH_WAIT_MS = 60_000;
/** A request this long in the queue: the backend may not run */
const WAITING_MS = 60_000;

function justFinished(request: ResearchRequest | null | undefined) {
  return request?.status === "klaar" && request.finished_at !== null && Date.now() - Date.parse(request.finished_at) < PUBLISH_WAIT_MS;
}

export interface ResearchState {
  access: Access;
  request: ResearchRequest | null;
  /** Something to show under "Wat ontbreekt?" */
  show: boolean;
}

/** The latest round of this news, for every reader: looked at often while one runs. */
export function useResearch(): ResearchState {
  const { exploration, eventId } = useExplore();
  const access = useAccess();
  const demo = exploration.input.event.isDemo;
  const shown = useQuestions().length;

  const { data } = useSWR(demo ? null : ["research", eventId], () => researchRequestForEvent(eventId), {
    refreshInterval: (latest) => (researchRunning(latest) || justFinished(latest) ? 3000 : 0),
    revalidateOnFocus: false,
  });
  const request = data ?? null;

  // What the backend looked up and Supabase has now joins the page, with the sources it added
  const published = request?.searched ?? 0;
  useEffect(() => {
    if (published > shown) {
      void revalidate(questionsKey(eventId));
      void revalidate((key) => Array.isArray(key) && key[0] === "explore");
    }
  }, [published, shown, eventId]);

  const show = !demo && (researchRunning(request) || access.canResearch);
  return { access, request, show };
}

/**
 * Under "Wat ontbreekt?": a paying user or the admin lets the backend look up what the analysis
 * leaves open (Story 14.53); every reader sees that it runs, and what it finds stands under
 * "Nagezocht" at once.
 */
export function ResearchPanel({ state }: { state: ResearchState }) {
  const { eventId } = useExplore();
  const { access, request } = state;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const start = async () => {
    if (!access.code) return;
    setBusy(true);
    setError(null);
    try {
      const result = await requestResearch(access.code, eventId);
      if (!result.ok) setError(REASONS[result.reason]);
      await revalidate(["research", eventId]);
    } catch {
      setError("Dat kon niet starten.");
    } finally {
      setBusy(false);
    }
  };

  const active = researchRunning(request);
  const fresh = researchFresh(request);
  if (active && request) {
    const waiting = access.canResearch && request.status === "wachtrij" && Date.now() - Date.parse(request.created_at) > WAITING_MS;
    return (
      <p role="status" className="flex items-center gap-1.5 px-1 text-sm text-ink-700">
        <Loader2 size={14} className="animate-spin" aria-hidden="true" />
        {request.status === "wachtrij" ? "Nazoeken: in de wachtrij" : "Nazoeken wat de analyse openlaat. Dit duurt een paar minuten."}
        {waiting ? <span className="text-ink-500">· draait de backend?</span> : null}
      </p>
    );
  }
  if (!access.canResearch) return null;
  return (
    <section aria-label="Verder zoeken met AI" className="space-y-2 rounded-2xl border border-teal-200 bg-teal-50/40 p-3">
      <SubHeading className="flex items-center gap-1.5" tone="text-teal-800">
        <Sparkles size={14} aria-hidden="true" /> Zoek verder · {access.role === "pro" ? "pro" : "admin"}
      </SubHeading>
      {fresh && request ? <p className="text-sm text-ink-700">{researchOutcome(request)}</p> : null}
      {request?.status === "fout" ? <p className="text-sm text-red-800">Dat lukte niet{request.status_reason ? `: ${request.status_reason}` : "."}</p> : null}
      {fresh ? null : (
        <button
          type="button"
          onClick={() => void start()}
          disabled={busy}
          className="inline-flex min-h-[40px] items-center gap-1.5 rounded-full bg-teal-700 px-4 text-sm font-semibold text-white hover:bg-teal-800 disabled:opacity-60"
        >
          {busy ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Sparkles size={16} aria-hidden="true" />}
          Zoek verder na wat openstaat
        </button>
      )}
      {error ? <p className="text-xs font-semibold text-red-700">{error}</p> : null}
    </section>
  );
}
