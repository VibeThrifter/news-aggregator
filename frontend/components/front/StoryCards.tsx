"use client";

import { useMemo } from "react";
import Link from "next/link";

import { SubHeading } from "@/components/explore/ui/primitives";
import { parseIsoDate, resolveEventSlug } from "@/lib/format";
import { frontClaim, fullTitle, LEAD_QUOTES, LEAD_TEASER, outletQuotes, storyHook, storySection, teaserOf } from "@/lib/front-page";
import type { EventListItem } from "@/lib/types";

import { ClaimRow, Conversation, HookBox, OutletPills, StoryImage, StoryMeta } from "./StoryParts";

const CARD =
  "group border border-paper-300 bg-paper-50 transition-shadow hover:shadow-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-blue";
const TITLE = "font-serif font-bold text-ink-900 transition-colors duration-150 group-hover:text-accent-blue";

/**
 * The lead (see `pickTopStories`), and next to it the event page in small: "Wie zegt wat?" (what
 * each outlet reported) and "Klopt het?" (a claim without evidence and the question to ask), else
 * the next part of the story.
 */
export function LeadStory({ event }: { event: EventListItem }) {
  const teaser = useMemo(() => teaserOf(event.summary, LEAD_TEASER), [event.summary]);
  const quotes = useMemo(() => outletQuotes(event, { max: LEAD_QUOTES, teaser }), [event, teaser]);
  const claim = useMemo(() => frontClaim(event), [event]);
  const section = useMemo(
    () => (claim ? null : storySection(event.summary, [teaser, ...quotes.map((quote) => quote.text)])),
    [claim, event.summary, teaser, quotes],
  );
  const figure = quotes.length > 0 || claim !== null || section !== null;

  return (
    <Link href={resolveEventSlug(event)} className={`${CARD} block rounded-3xl p-3 sm:p-4 lg:p-5`}>
      <article className={figure ? "grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:gap-8" : ""}>
        <div>
          <StoryImage src={event.featured_image_url} priority sizes="(max-width: 1024px) 100vw, 640px" className="aspect-[16/9] rounded-2xl" />
          <div className="space-y-3 px-1 pt-4 sm:px-2">
            <StoryMeta event={event} full />
            <h2 className={`${TITLE} text-[26px] leading-tight sm:text-3xl`}>{fullTitle(event)}</h2>
            {teaser ? <p className="font-serif text-[17px] leading-relaxed text-ink-800">{teaser}</p> : null}
          </div>
        </div>
        {figure ? (
          <div className="space-y-4 px-1 sm:px-2 lg:px-0 lg:pt-1">
            {quotes.length ? (
              <>
                <h3 className="font-serif text-xl font-bold text-ink-900">Wie zegt wat?</h3>
                <div className="rounded-3xl bg-paper-100 p-3 pb-4 sm:p-4 sm:pb-5">
                  <Conversation quotes={quotes} />
                </div>
              </>
            ) : null}
            {claim ? (
              <>
                <h3 className="font-serif text-xl font-bold text-ink-900">Klopt het?</h3>
                <ClaimRow claim={claim} />
              </>
            ) : null}
            {section ? <HookBox hook={{ kind: "section", section }} /> : null}
          </div>
        ) : null}
      </article>
    </Link>
  );
}

/**
 * A top story next to the lead: photo and headline, then what two outlets reported; with fewer, the
 * start of the story and what makes you read on.
 */
export function TopStory({ event }: { event: EventListItem }) {
  const teaser = useMemo(() => teaserOf(event.summary, 200), [event.summary]);
  const quotes = useMemo(() => outletQuotes(event, { max: 2, length: 150, teaser }), [event, teaser]);
  const hook = useMemo(
    () => (quotes.length < 2 ? storyHook(event, [teaser, ...quotes.map((quote) => quote.text)]) : null),
    [quotes, event, teaser],
  );

  return (
    <Link href={resolveEventSlug(event)} className={`${CARD} flex h-full flex-col gap-4 rounded-3xl p-4 sm:p-5`}>
      <div className="flex gap-4">
        <StoryImage src={event.featured_image_url} sizes="128px" className="h-[84px] w-28 shrink-0 rounded-2xl sm:h-24 sm:w-32" />
        <div className="min-w-0 flex-1 space-y-1.5">
          <StoryMeta event={event} />
          <h2 className={`${TITLE} line-clamp-3 text-lg leading-snug sm:text-xl`}>{fullTitle(event)}</h2>
        </div>
      </div>
      {/* Two outlets say enough; with one, the start of the story comes first */}
      {quotes.length < 2 && teaser ? <p className="line-clamp-3 font-serif text-[15px] leading-relaxed text-ink-700">{teaser}</p> : null}
      {quotes.length ? (
        <div className="rounded-3xl bg-paper-100 p-3 pb-4">
          <Conversation quotes={quotes} />
        </div>
      ) : null}
      <HookBox hook={hook} />
      <div className="mt-auto flex flex-wrap items-center gap-1.5">
        <OutletPills event={event} />
      </div>
    </Link>
  );
}

/**
 * A news item under its day: photo, headline, the start of the story, what makes you read on, who
 * brought it. `more`: the other items of its story that day (Story 14.54), as rows under the card.
 */
export function StoryCard({ event, more = [] }: { event: EventListItem; more?: EventListItem[] }) {
  const teaser = useMemo(() => teaserOf(event.summary, 220), [event.summary]);
  const hook = useMemo(() => storyHook(event, [teaser]), [event, teaser]);
  const analysed = event.has_llm_insights !== false;

  if (more.length) {
    // A link inside a link is invalid: the card's link and the rows of its story are siblings
    return (
      <div className={`${FRAME} flex h-full flex-col overflow-hidden rounded-2xl`}>
        <Link href={resolveEventSlug(event)} className={`${CARD_LINK} flex flex-1 flex-col`}>
          <StoryCardBody event={event} teaser={teaser} hook={hook} analysed={analysed} />
        </Link>
        <StoryMore events={more} />
      </div>
    );
  }
  return (
    <Link href={resolveEventSlug(event)} className={`${CARD} flex h-full flex-col overflow-hidden rounded-2xl`}>
      <StoryCardBody event={event} teaser={teaser} hook={hook} analysed={analysed} />
    </Link>
  );
}

/** The frame of a card with rows of its story, and the card's own link inside it */
const FRAME = "border border-paper-300 bg-paper-50 transition-shadow hover:shadow-card";
const CARD_LINK = "group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent-blue";
/** Rows of the story under a card (the item page lists every item) */
const STORY_MORE_MAX = 5;
const clock = new Intl.DateTimeFormat("nl-NL", { hour: "2-digit", minute: "2-digit" });

/** The other items of a card's story that day (Story 14.54): time and headline, each its own link */
function StoryMore({ events }: { events: EventListItem[] }) {
  return (
    <div className="border-t border-paper-200 px-4 pb-1.5 pt-3 sm:px-5">
      <SubHeading>Verder in dit verhaal</SubHeading>
      <ul className="mt-0.5">
        {events.slice(0, STORY_MORE_MAX).map((item) => {
          const moment = parseIsoDate(item.last_updated_at);
          return (
            <li key={item.id}>
              <Link
                href={resolveEventSlug(item)}
                className="group/row flex min-h-[40px] items-baseline gap-3 py-2 text-sm leading-5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-blue"
              >
                <span className="w-10 shrink-0 text-xs tabular-nums text-ink-500">{moment ? clock.format(moment) : null}</span>
                <span className="min-w-0 flex-1 text-ink-800 group-hover/row:text-accent-blue group-hover/row:underline">{fullTitle(item)}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function StoryCardBody({ event, teaser, hook, analysed }: { event: EventListItem; teaser: string; hook: ReturnType<typeof storyHook>; analysed: boolean }) {
  return (
    <>
      <StoryImage src={event.featured_image_url} sizes="(max-width: 1024px) 50vw, 400px" className="hidden aspect-[16/9] sm:block" />
      <article className="flex flex-1 flex-col gap-2.5 p-4 sm:p-5">
        <div className="flex gap-3">
          <div className="min-w-0 flex-1 space-y-1.5">
            <StoryMeta event={event} timeOnly />
            {analysed ? (
              <h3 className={`${TITLE} line-clamp-3 text-[17px] leading-snug sm:text-lg`}>{fullTitle(event)}</h3>
            ) : (
              <p className="flex items-center gap-2 text-sm text-ink-500">
                <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-xs font-semibold text-amber-800">Wacht op analyse</span>
                Nieuwsitem {event.id}
              </p>
            )}
          </div>
          <StoryImage src={event.featured_image_url} sizes="96px" className="h-[72px] w-24 shrink-0 rounded-xl sm:hidden" />
        </div>
        {teaser ? <p className="line-clamp-3 font-serif text-[15px] leading-relaxed text-ink-700">{teaser}</p> : null}
        <HookBox hook={hook} />
        <div className="mt-auto flex flex-wrap items-center gap-1.5 pt-1">
          <OutletPills event={event} />
        </div>
      </article>
    </>
  );
}
