"use client";

import Link from "next/link";
import useSWR from "swr";

import { PILL } from "@/components/explore/ui/primitives";
import { conflictHref, fetchConflicts, type Conflict } from "@/lib/conflicts/data";
import { intensityColor } from "@/lib/conflicts/labels";

const MAX = 8;

/**
 * The conflicts with news in the 30 days up to the newest item (`recent`, like the week of Onderwerpen),
 * most first; at most `MAX`. The pill shows that number, not all news since the start of the archive.
 */
export function frontConflicts(list: Conflict[]): Conflict[] {
  return list
    .filter((conflict) => conflict.recent > 0)
    .sort((a, b) => b.recent - a.recent || b.count - a.count || a.position - b.position)
    .slice(0, MAX);
}

/**
 * Conflicten (Story 14.61) on the front page, under Onderwerpen: the conflicts with the most recent
 * news, each a door to its page, and the way to all of them. Nothing while no conflict has news.
 */
export function FrontConflicts() {
  const { data } = useSWR("front-conflicts", () => fetchConflicts(false), {
    revalidateOnFocus: false,
    dedupingInterval: 10 * 60 * 1000,
  });
  const shown = Array.isArray(data) ? frontConflicts(data) : [];
  if (!shown.length) return null;
  return (
    <section aria-labelledby="conflicten-in-het-nieuws">
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 id="conflicten-in-het-nieuws" className="font-serif text-2xl font-bold text-ink-900">
          Conflicten in het nieuws
        </h2>
        <Link href="/conflicten" className="shrink-0 text-sm font-semibold text-ink-700 underline-offset-2 hover:underline">
          Alle {Array.isArray(data) ? data.length : ""} conflicten
        </Link>
      </div>
      <ul className="flex flex-wrap gap-2">
        {shown.map((conflict) => (
          <li key={conflict.id}>
            <Link href={conflictHref(conflict.id)} className={PILL}>
              <span
                aria-hidden="true"
                className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
                style={{ backgroundColor: intensityColor(conflict.intensity) }}
              />
              {conflict.label}
              <span className="font-normal text-ink-500">{conflict.recent}</span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
