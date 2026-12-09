"use client";

import useSWR from "swr";

import { getLooseNote, sourcesLine } from "@/lib/loose-items";

/**
 * Nog niet in de krant (Story 14.52), on the event page: no main source wrote about this news.
 * States what is so, with the day it was last so; no judgement about why.
 */
export function LooseNote({ eventId }: { eventId: number }) {
  const { data } = useSWR(Number.isFinite(eventId) ? ["loose-note", eventId] : null, () => getLooseNote(eventId), { revalidateOnFocus: false });
  if (!data) return null;
  const line = sourcesLine(data.sources);
  return (
    <p className="rounded-2xl border border-paper-300 bg-paper-100 px-4 py-3 text-sm text-ink-700">
      <strong className="font-semibold text-ink-900">Nog niet in de krant.</strong> Geen van de hoofdbronnen schreef hierover
      {line ? <>; wel {line}</> : null}.
    </p>
  );
}
