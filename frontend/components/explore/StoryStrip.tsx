"use client";

import { useEffect, useId, useRef } from "react";
import Link from "next/link";

import type { Episode } from "@/lib/explore/chronology";
import { storyStripRows } from "@/lib/explore/story-strip";

import { EventThumb, useEventImages } from "./EventThumb";
import { clock, dayLabel } from "./map/TijdlijnTab";
import { ScrollRow } from "./ui/ScrollRow";
import { SubHeading } from "./ui/primitives";

/** Width of one item on the strip: about two and a half fit on a phone */
const CARD = "w-[9.5rem] sm:w-44";

/**
 * Dit verhaal (Story 14.54): the news items of this item's story side by side on one time line
 * under the title. Each item has its day and time over a dot on the line, its picture (when one of
 * its articles has one) and its title; this one is marked and stands in view when the page opens.
 * The strip scrolls sideways (ScrollRow: no scrollbar, an arrow on desktop).
 */
export function StoryStrip({ story, currentId }: { story: Episode[]; currentId: number }) {
  const headingId = useId();
  const images = useEventImages(story.map((item) => item.eventId));
  const row = useRef<HTMLDivElement | null>(null);
  const current = useRef<HTMLLIElement | null>(null);
  const strip = storyStripRows(story, currentId, { before: true, after: true });

  // This item in the middle of the strip, without moving the page
  useEffect(() => {
    const element = row.current;
    const item = current.current;
    if (!element || !item) return;
    element.scrollLeft = Math.max(0, item.offsetLeft - (element.clientWidth - item.offsetWidth) / 2);
  }, [currentId, story.length]);

  if (!strip) return null;
  const last = strip.rows.length - 1;

  return (
    <nav aria-labelledby={headingId} className="rounded-2xl border border-paper-300 bg-paper-50 pb-3 pt-3">
      <SubHeading className="px-4">
        <span id={headingId}>Dit verhaal</span>
      </SubHeading>
      <ScrollRow ref={row} fade="paper-50" className="mt-2 snap-x snap-mandatory scroll-px-4 px-4">
        <ol className="flex">
          {strip.rows.map((episode, i) => {
            const isCurrent = i === strip.current;
            const picture = images.get(episode.eventId);
            const body = (
              <>
                {picture ? (
                  <EventThumb
                    src={picture}
                    className={`aspect-[16/9] w-full rounded-xl ${isCurrent ? "ring-2 ring-ink-900 ring-offset-2 ring-offset-paper-50" : ""}`}
                  />
                ) : (
                  <span className="block aspect-[16/9] w-full rounded-xl bg-paper-200" aria-hidden="true" />
                )}
                <span
                  className={`mt-2 block text-sm leading-5 line-clamp-3 ${
                    isCurrent ? "font-bold text-ink-900" : "text-ink-800 group-hover:text-ink-900 group-hover:underline"
                  }`}
                >
                  {episode.title}
                </span>
              </>
            );
            return (
              <li key={episode.eventId} ref={isCurrent ? current : undefined} className={`${CARD} shrink-0 snap-start pr-3`}>
                <When at={episode.firstSeenAt} strong={isCurrent} />
                {/* The time line: from the first dot to the last, through every item */}
                <div className="relative my-2 h-3" aria-hidden="true">
                  {last > 0 ? (
                    <span
                      className={`absolute top-1/2 h-px -translate-y-1/2 bg-ink-200 ${i === 0 ? "left-1.5" : "left-0"} ${
                        i === last ? "w-1.5" : "-right-3"
                      }`}
                    />
                  ) : null}
                  <span className={`absolute left-0 top-0 h-3 w-3 rounded-full ${isCurrent ? "bg-ink-900" : "border-2 border-ink-300 bg-paper-50"}`} />
                </div>
                {isCurrent ? (
                  <div aria-current="step">{body}</div>
                ) : (
                  <Link href={`/event/${encodeURIComponent(episode.slug ?? String(episode.eventId))}`} className="group block">
                    {body}
                  </Link>
                )}
              </li>
            );
          })}
        </ol>
      </ScrollRow>
    </nav>
  );
}

/** "17 nov 09:26" on one line */
function When({ at, strong }: { at: string | null; strong: boolean }) {
  const t = at ? Date.parse(at) : Number.NaN;
  if (Number.isNaN(t)) return <span className="block h-4" />;
  return (
    <span className={`block text-xs leading-4 ${strong ? "font-semibold text-ink-900" : "text-ink-500"}`}>
      {dayLabel(t)} {clock.format(new Date(t))}
    </span>
  );
}
