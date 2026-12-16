"use client";

import { useMemo, useState } from "react";
import { ChevronDown } from "lucide-react";

import { ConflictLabelsProvider } from "@/components/conflicts/ConflictLabels";
import { PILL } from "@/components/explore/ui/primitives";
import { groupByDay, pickTopStories, type FeedOrder, type NewsDay } from "@/lib/front-page";
import type { EventListItem } from "@/lib/types";

import { FrontConflicts } from "./FrontConflicts";
import { FrontTopics } from "./FrontTopics";
import { LooseItems } from "./LooseItems";
import { LeadStory, StoryCard, TopStory } from "./StoryCards";

/** News items per day before "Nog n nieuwsitems" */
const PER_DAY = 6;

/**
 * The front page: the lead with "Wie zegt wat?", two more top stories, then the news per day.
 * `leadPool`: where the top stories come from (the first page, so loading more keeps the lead).
 * `order`: the news of a day newest first, or most outlets first (the reader's choice).
 */
export function FrontPage({
  events,
  leadPool = events,
  order = "tijd",
  loose = false,
}: {
  events: EventListItem[];
  leadPool?: EventListItem[];
  order?: FeedOrder;
  /** Show "Nog niet in de krant" under the top stories (the plain front page, no search or filter) */
  loose?: boolean;
}) {
  const { top, days } = useMemo(() => {
    const top = pickTopStories(leadPool, leadPool.length >= 6 ? 3 : 1);
    const topIds = new Set(top.map((event) => event.id));
    return { top, days: groupByDay(events.filter((event) => !topIds.has(event.id)), new Date(), order) };
  }, [events, leadPool, order]);
  const [lead, ...next] = top;
  // The conflicts of every item on the page, in one request (Story 14.61)
  const ids = useMemo(() => [...events, ...top].map((event) => event.id), [events, top]);

  return (
    <ConflictLabelsProvider eventIds={ids}>
      <div className="space-y-12">
        <section aria-label="Topverhalen" className="space-y-5">
          {lead ? <LeadStory event={lead} /> : null}
          {next.length ? (
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              {next.map((event) => (
                <TopStory key={event.id} event={event} />
              ))}
            </div>
          ) : null}
        </section>
        {loose ? <LooseItems /> : null}
        {loose ? <FrontTopics /> : null}
        {loose ? <FrontConflicts /> : null}
        {days.map((day) => (
          <DaySection key={day.key} day={day} />
        ))}
      </div>
    </ConflictLabelsProvider>
  );
}

function DaySection({ day }: { day: NewsDay<EventListItem> }) {
  const [all, setAll] = useState(false);
  // One card per story (Story 14.54): PER_DAY counts cards, "Nog n" the news items behind them
  const shown = all ? day.entries : day.entries.slice(0, PER_DAY);
  const rest = day.entries
    .slice(shown.length)
    .reduce((sum, entry) => sum + 1 + entry.more.length, 0);
  return (
    <section aria-labelledby={`dag-${day.key}`}>
      <h2 id={`dag-${day.key}`} className="mb-4 font-serif text-2xl font-bold text-ink-900">
        {day.label}
      </h2>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {shown.map((entry) => (
          <StoryCard key={entry.event.id} event={entry.event} more={entry.more} />
        ))}
      </div>
      {rest > 0 ? (
        <button type="button" onClick={() => setAll(true)} className={`${PILL} mt-4`}>
          Nog {rest} {rest === 1 ? "nieuwsitem" : "nieuwsitems"}{" "}
          <ChevronDown size={16} aria-hidden="true" />
        </button>
      ) : null}
    </section>
  );
}
