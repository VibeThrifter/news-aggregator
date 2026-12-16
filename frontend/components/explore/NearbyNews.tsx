"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ChevronDown, ChevronRight } from "lucide-react";
import useSWR from "swr";

import { getNearbyRelations } from "@/lib/api";
import { fetchEventTopic } from "@/lib/atlas/data";
import { conflictHref, getEventConflicts } from "@/lib/conflicts/data";
import { newsStart, storyThread } from "@/lib/explore/chronology";
import { nearbyNews, type NearbyItem } from "@/lib/explore/nearby";

import { EventThumb, useEventImages } from "./EventThumb";
import { useExplore } from "./ExploreContext";
import { dayLabel } from "./map/TijdlijnTab";
import { PILL } from "./ui/primitives";

/** Items of the same days shown before "Nog …" */
const NEAR_SHOWN = 5;
/** The picture against the start of a title, as in "Dit verhaal" */
const THUMB = "h-10 w-10 rounded-md";

/**
 * Dichtbij dit nieuws, at the foot of the event page: other news items close to this news that are
 * not in its story (the related events of this item and of every item of its story), so the reader
 * can dig through the whole affair. Loaded in the browser after the page; nothing when nothing is close.
 */
export function NearbyNews() {
  const { exploration } = useExplore();
  const { input } = exploration;
  const [loaded, setLoaded] = useState<Awaited<ReturnType<typeof getNearbyRelations>> | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [showFurther, setShowFurther] = useState(false);
  const [topic, setTopic] = useState<{ id: number; label: string } | null>(null);

  // Atlas (Story 14.55): the door to the whole topic this news belongs to
  useEffect(() => {
    if (input.event.isDemo) return;
    let live = true;
    setTopic(null);
    fetchEventTopic(input.event.id)
      .then((found) => {
        if (live) setTopic(found);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [input.event.id, input.event.isDemo]);

  // Conflicten (Story 14.61): the door to every item of its conflict (the same request as the header's)
  const { data: conflicts } = useSWR(input.event.isDemo ? null : ["event-conflicts", String(input.event.id)], () => getEventConflicts([input.event.id]), {
    revalidateOnFocus: false,
  });
  const conflict = conflicts?.get(input.event.id)?.[0] ?? null;

  // This item and its story; what already stands on the page is left out
  const { eventIds, exclude, span } = useMemo(() => {
    const story = (input.story ?? []).filter((item) => item.eventId !== input.event.id);
    const own = [input.event.id, ...story.map((item) => item.eventId)];
    const thread = storyThread(input);
    const episodes = [...thread.earlier, ...thread.alongside, ...thread.later].map((item) => item.eventId);
    const times = [newsStart(input), ...story.map((item) => (item.firstSeenAt ? Date.parse(item.firstSeenAt) : Number.NaN))].filter(
      (t) => !Number.isNaN(t),
    );
    return {
      eventIds: own,
      exclude: new Set([...own, ...episodes]),
      span: times.length ? { start: Math.min(...times), end: Math.max(...times) } : { start: Number.NaN, end: Number.NaN },
    };
  }, [input]);
  const idsKey = eventIds.join(",");

  useEffect(() => {
    if (input.event.isDemo) return;
    let live = true;
    setLoaded(null);
    getNearbyRelations(idsKey.split(",").map(Number)).then((result) => {
      if (live) setLoaded(result);
    });
    return () => {
      live = false;
    };
  }, [idsKey, input.event.isDemo]);

  const nearby = useMemo(() => (loaded ? nearbyNews(loaded.relations, { exclude, span, existing: loaded.existing }) : null), [loaded, exclude, span]);
  const images = useEventImages(nearby ? [...nearby.near, ...nearby.further].map((item) => item.eventId) : []);
  const empty = !nearby || (nearby.near.length === 0 && nearby.further.length === 0);
  // A topic with the same name as the conflict is a part of it: the conflict's door is the whole
  const topicDoor = topic && topic.label.toLowerCase() !== conflict?.label.toLowerCase() ? (
    <Link href={`/onderwerpen?onderwerp=${topic.id}&item=${input.event.id}`} className={PILL}>
      Alles over {topic.label} <ChevronRight size={16} aria-hidden="true" />
    </Link>
  ) : null;
  const conflictDoor = conflict ? (
    <Link href={conflictHref(conflict.id)} className={PILL}>
      Alles over {conflict.label} <ChevronRight size={16} aria-hidden="true" />
    </Link>
  ) : null;
  const door =
    topicDoor || conflictDoor ? (
      <>
        {conflictDoor}
        {topicDoor}
      </>
    ) : null;
  if (empty || !nearby) {
    return door ? (
      <section aria-label="Onderwerp" className="flex flex-wrap gap-2 pt-1">
        {door}
      </section>
    ) : null;
  }

  const near = showAll ? nearby.near : nearby.near.slice(0, NEAR_SHOWN);
  const hiddenNear = nearby.near.length - near.length;
  const further = showFurther || near.length === 0 ? nearby.further : [];

  return (
    <section aria-labelledby="nearby-title" className="space-y-2">
      <h2 id="nearby-title" className="font-serif text-xl font-bold text-ink-900">
        Dichtbij dit nieuws
      </h2>
      {near.length ? (
        <ul className="divide-y divide-paper-200 rounded-2xl border border-paper-300 bg-paper-50 px-4">
          {near.map((item) => (
            <NearbyRow key={item.eventId} item={item} image={images.get(item.eventId)} withPictures={images.size > 0} />
          ))}
        </ul>
      ) : null}
      {further.length ? (
        <>
          {near.length ? <p className="pt-2 text-sm font-semibold text-ink-600">Eerder of later</p> : null}
          <ul className="divide-y divide-paper-200 rounded-2xl border border-paper-300 bg-paper-50 px-4">
            {further.map((item) => (
              <NearbyRow key={item.eventId} item={item} image={images.get(item.eventId)} withPictures={images.size > 0} />
            ))}
          </ul>
        </>
      ) : null}
      {hiddenNear > 0 || (nearby.further.length && !further.length) || door ? (
        <div className="flex flex-wrap gap-2 pt-1">
          {door}
          {hiddenNear > 0 ? (
            <button type="button" aria-expanded={false} onClick={() => setShowAll(true)} className={PILL}>
              Nog {hiddenNear} <ChevronDown size={16} aria-hidden="true" />
            </button>
          ) : null}
          {nearby.further.length && !further.length ? (
            <button type="button" aria-expanded={false} onClick={() => setShowFurther(true)} className={PILL}>
              Eerder of later ({nearby.further.length}) <ChevronDown size={16} aria-hidden="true" />
            </button>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

function NearbyRow({ item, image, withPictures }: { item: NearbyItem; image?: string; withPictures: boolean }) {
  const t = item.firstSeenAt ? Date.parse(item.firstSeenAt) : Number.NaN;
  return (
    <li>
      <Link href={`/event/${encodeURIComponent(item.slug ?? String(item.eventId))}`} className="group flex min-h-[44px] items-start gap-2.5 py-2.5">
        <span className="w-14 shrink-0 pt-0.5 text-xs text-ink-500">{Number.isNaN(t) ? null : dayLabel(t)}</span>
        {/* The picture against the start of the title; without one the room stays, so titles line up */}
        {withPictures ? image ? <EventThumb src={image} className={THUMB} /> : <span className={`shrink-0 ${THUMB}`} aria-hidden="true" /> : null}
        <span className="min-w-0 flex-1 text-sm leading-5 text-ink-800 group-hover:text-ink-900 group-hover:underline">{item.title}</span>
        <ChevronRight size={16} className="mt-0.5 shrink-0 text-ink-400" aria-hidden="true" />
      </Link>
    </li>
  );
}
