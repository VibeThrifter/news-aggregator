"use client";

import { sourcesLine, useLooseItems } from "@/lib/loose-items";

import { StoryCard } from "./StoryCards";

/**
 * Nog niet in de krant (Story 14.52): news no newspaper brings while two independent other sources
 * do. Each card says who brings it. Nothing without such news (or with the switch in Beheer off).
 */
export function LooseItems() {
  const { data } = useLooseItems();
  if (!data?.events?.length) return null;
  return (
    <section aria-labelledby="nog-niet-in-de-krant">
      <h2 id="nog-niet-in-de-krant" className="mb-4 font-serif text-2xl font-bold text-ink-900">
        Nog niet in de krant
      </h2>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {data.events.map((event) => {
          const line = sourcesLine(data.notes.get(event.id)?.sources ?? []);
          return (
            <div key={event.id} className="flex flex-col gap-1.5">
              {line ? <p className="px-1 text-sm text-ink-600">Bij {line}</p> : null}
              <StoryCard event={event} />
            </div>
          );
        })}
      </div>
    </section>
  );
}
