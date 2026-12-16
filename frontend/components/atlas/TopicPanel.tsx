"use client";

import Link from "next/link";

import { useMemo, useState } from "react";
import { ChevronRight } from "lucide-react";
import useSWR from "swr";

import {
  dayLabel,
  fetchTopicItems,
  isoToDay,
  mainSpan,
  spanLabel,
  type AtlasItem,
  type AtlasTopic,
} from "@/lib/atlas/data";
import { conflictHref, conflictOfTopic, fetchConflicts } from "@/lib/conflicts/data";

interface Props {
  topic: AtlasTopic;
  area: AtlasTopic | null;
  near: AtlasTopic[];
  marked: number | null;
  onTopic: (id: number) => void;
}

type Tab = "grootste" | "ernaast";

function pillClass(active: boolean): string {
  return `inline-flex min-h-[40px] shrink-0 items-center whitespace-nowrap rounded-full border px-3.5 text-sm font-semibold transition-colors ${
    active
      ? "border-ink-900 bg-ink-900 text-paper-50"
      : "border-paper-300 bg-paper-50 text-ink-800 hover:bg-paper-200"
  }`;
}

export function TopicPanel({ topic, area, near, marked, onTopic }: Props) {
  const [tab, setTab] = useState<Tab>("grootste");
  const { data: items } = useSWR(["atlas-topic", topic.id], () => fetchTopicItems(topic.id), {
    revalidateOnFocus: false,
    dedupingInterval: 5 * 60 * 1000,
  });

  // Conflicten (Story 14.61): the conflict at least half of this topic's items carry
  const { data: conflicts } = useSWR("conflicts", () => fetchConflicts(false), {
    revalidateOnFocus: false,
    dedupingInterval: 10 * 60 * 1000,
  });
  const conflict = useMemo(() => (conflicts ? conflictOfTopic(conflicts, topic.id) : null), [conflicts, topic.id]);

  const shown = useMemo(() => mainSpan(items ?? [], (item) => isoToDay(item.firstSeenAt)), [items]);
  const days = useMemo(() => shown.map((item) => isoToDay(item.firstSeenAt)), [shown]);
  const biggest = useMemo(
    () =>
      [...(items ?? [])]
        .sort((a, b) => b.outletCount - a.outletCount || b.firstSeenAt.localeCompare(a.firstSeenAt))
        .slice(0, 12),
    [items],
  );

  return (
    <section
      className="mt-5 rounded-2xl border border-paper-300 bg-paper-50 p-4 sm:p-5"
      aria-live="polite"
    >
      <h2 className="font-serif text-2xl font-bold leading-tight text-ink-900">{topic.label}</h2>
      <p className="mt-1 text-sm text-ink-500">
        {topic.count} nieuwsitems
        {days.length ? ` · ${spanLabel(Math.min(...days), Math.max(...days))}` : ""}
        {area ? ` · ${area.label}` : ""}
      </p>
      {conflict ? (
        <Link
          href={conflictHref(conflict.id)}
          className="mt-3 inline-flex min-h-[40px] items-center gap-1.5 rounded-full border border-paper-300 bg-paper-50 px-3.5 text-sm font-semibold text-ink-800 transition-colors hover:bg-paper-200"
        >
          Conflict: {conflict.label}
          <span className="font-normal text-ink-500">{conflict.count}</span>
          <ChevronRight size={16} aria-hidden="true" />
        </Link>
      ) : null}

      {shown.length > 1 ? <Verloop items={shown} marked={marked} /> : null}

      <div className="mt-4 flex gap-2">
        <button
          type="button"
          className={pillClass(tab === "grootste")}
          onClick={() => setTab("grootste")}
        >
          Grootste items
        </button>
        {near.length ? (
          <button
            type="button"
            className={pillClass(tab === "ernaast")}
            onClick={() => setTab("ernaast")}
          >
            Ernaast
          </button>
        ) : null}
      </div>

      {tab === "grootste" ? (
        <ul className="mt-4 grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-3 lg:grid-cols-4">
          {biggest.map((item) => (
            <ItemCard key={item.id} item={item} marked={item.id === marked} />
          ))}
          {!items ? <li className="col-span-full text-sm text-ink-500">Laden…</li> : null}
        </ul>
      ) : (
        <ul className="mt-3 flex flex-wrap gap-2">
          {near.map((other) => (
            <li key={other.id}>
              <button type="button" className={pillClass(false)} onClick={() => onTopic(other.id)}>
                {other.label}
                <span className="ml-1.5 font-normal text-ink-500">{other.count}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function itemHref(item: AtlasItem): string {
  return `/event/${encodeURIComponent(item.slug ?? String(item.id))}`;
}

function itemMeta(item: AtlasItem, outlets: number): string {
  const names = item.outlets.slice(0, outlets).join(", ");
  const more = item.outlets.length > outlets ? ` en ${item.outlets.length - outlets} meer` : "";
  return `${dayLabel(isoToDay(item.firstSeenAt))} · ${names}${more}`;
}

/** A news item of a topic as a small card: its picture on top, the headline under it. */
function ItemCard({ item, marked }: { item: AtlasItem; marked: boolean }) {
  const [broken, setBroken] = useState(false);
  const body = (
    <>
      {item.imageUrl && !broken ? (
        <span className="relative mb-2 block aspect-[16/10] overflow-hidden rounded-xl bg-paper-200">
          {/* A plain img: an old picture link can be dead, and then the card goes on without it */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={item.imageUrl}
            alt=""
            loading="lazy"
            onError={() => setBroken(true)}
            className="absolute inset-0 h-full w-full object-cover transition-transform duration-500 ease-out motion-safe:group-hover:scale-[1.03]"
          />
        </span>
      ) : null}
      <span
        className={`block font-serif text-[15px] font-bold leading-snug ${item.online ? "text-ink-900 group-hover:underline" : "text-ink-700"}`}
      >
        {item.title}
      </span>
      <span className="mt-1 block text-xs text-ink-500">{itemMeta(item, 2)}</span>
    </>
  );
  return (
    <li className={marked ? "-m-1.5 rounded-2xl bg-paper-200 p-1.5" : ""}>
      {item.online ? (
        <Link href={itemHref(item)} className="group block">
          {body}
        </Link>
      ) : (
        <div>{body}</div>
      )}
    </li>
  );
}

/** The news item whose dot was tapped on the map: its picture beside the headline. */
export function ItemRow({ item }: { item: AtlasItem }) {
  const [broken, setBroken] = useState(false);
  const body = (
    <>
      {item.imageUrl && !broken ? (
        <span className="relative block aspect-[16/10] w-28 shrink-0 overflow-hidden rounded-xl bg-paper-200 sm:w-40">
          {/* A plain img: an old picture link can be dead, and then the line goes on without it */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={item.imageUrl}
            alt=""
            onError={() => setBroken(true)}
            className="absolute inset-0 h-full w-full object-cover"
          />
        </span>
      ) : null}
      <span className="min-w-0">
        <span
          className={`block font-serif text-[15.5px] font-bold leading-snug sm:text-lg ${item.online ? "text-ink-900 group-hover:underline" : "text-ink-700"}`}
        >
          {item.title}
        </span>
        <span className="mt-0.5 block text-xs text-ink-500">{itemMeta(item, 4)}</span>
      </span>
    </>
  );
  return (
    <li>
      {item.online ? (
        <Link href={itemHref(item)} className="group flex min-h-[44px] items-center gap-3 py-3">
          {body}
        </Link>
      ) : (
        <div className="flex items-center gap-3 py-3">{body}</div>
      )}
    </li>
  );
}

/** One dot per item on its day, bigger = more outlets; a line joins the items of one story. */
function Verloop({ items, marked }: { items: AtlasItem[]; marked: number | null }) {
  const width = 640;
  const height = 92;
  const times = items.map((item) => new Date(item.firstSeenAt).getTime());
  const t0 = Math.min(...times);
  const t1 = Math.max(...times);
  const span = Math.max(t1 - t0, 86400000);
  const maxOutlets = Math.max(1, ...items.map((item) => item.outletCount));
  // stack items of the same day upwards
  const stack = new Map<number, number>();
  const placed = items.map((item, index) => {
    const day = isoToDay(item.firstSeenAt);
    const level = stack.get(day) ?? 0;
    stack.set(day, level + 1);
    return {
      item,
      x: 14 + ((times[index] - t0) / span) * (width - 28),
      y: height - 16 - Math.min(level, 5) * 11,
      r: 3 + (item.outletCount / maxOutlets) * 4,
    };
  });
  const byId = new Map(placed.map((p) => [p.item.id, p]));
  return (
    <figure className="mt-4">
      <figcaption className="text-sm font-semibold text-ink-800">Het verloop</figcaption>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="mt-1 h-auto w-full"
        role="img"
        aria-label="Nieuwsitems van dit onderwerp door de tijd"
      >
        <line
          x1={8}
          x2={width - 8}
          y1={height - 8}
          y2={height - 8}
          stroke="#eeeeee"
          strokeWidth={1}
        />
        {placed.map((p) => {
          const from = p.item.followsId !== null ? byId.get(p.item.followsId) : undefined;
          return from ? (
            <line
              key={`l${p.item.id}`}
              x1={from.x}
              y1={from.y}
              x2={p.x}
              y2={p.y}
              stroke="#1F75CE"
              strokeOpacity={0.45}
              strokeWidth={1.5}
            />
          ) : null;
        })}
        {placed.map((p) => (
          <circle
            key={p.item.id}
            cx={p.x}
            cy={p.y}
            r={p.r}
            fill="#1F75CE"
            stroke="#ffffff"
            strokeWidth={1.5}
          >
            <title>{`${dayLabel(isoToDay(p.item.firstSeenAt))}: ${p.item.title}`}</title>
          </circle>
        ))}
        {marked !== null && byId.get(marked) ? (
          <circle
            cx={byId.get(marked)!.x}
            cy={byId.get(marked)!.y}
            r={byId.get(marked)!.r + 4}
            fill="none"
            stroke="#1a1a1a"
            strokeWidth={2}
          />
        ) : null}
      </svg>
      <div className="flex justify-between text-xs text-ink-500">
        <span>{dayLabel(isoToDay(new Date(t0).toISOString()))}</span>
        <span>{dayLabel(isoToDay(new Date(t1).toISOString()))}</span>
      </div>
    </figure>
  );
}
