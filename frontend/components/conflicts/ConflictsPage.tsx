"use client";

import Link from "next/link";
import { useMemo } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";

import { ScrollRow } from "@/components/explore/ui/ScrollRow";
import {
  byIntensity,
  conflictHref,
  demoAllowed,
  fetchConflicts,
  meta,
  sortConflicts,
  type Conflict,
  type ConflictOrder,
} from "@/lib/conflicts/data";
import { INTENSITY_LEGEND, INTENSITY_LONG, KINDS, NEWS_BLUE, intensityColor, kindLabel } from "@/lib/conflicts/labels";

import { ConflictGlobe } from "./ConflictGlobe";

export function pillClass(active: boolean): string {
  return `inline-flex min-h-[40px] shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-3.5 text-sm font-semibold transition-colors ${
    active ? "border-ink-900 bg-ink-900 text-paper-50" : "border-paper-300 bg-paper-50 text-ink-800 hover:bg-paper-200"
  }`;
}

const dayShort = new Intl.DateTimeFormat("nl-NL", { day: "numeric", month: "short", timeZone: "Europe/Amsterdam" });

export function shortDay(iso: string): string {
  return dayShort.format(new Date(iso)).replace(".", "");
}

/** The dot of a conflict's class; a ring when it is not on the list (a hand addition). */
export function ClassDot({ intensity, className = "" }: { intensity: number | null; className?: string }) {
  return intensity ? (
    <span aria-hidden="true" className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${className}`} style={{ backgroundColor: intensityColor(intensity) }} />
  ) : (
    <span
      aria-hidden="true"
      className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full bg-paper-50 ${className}`}
      style={{ boxShadow: `inset 0 0 0 2px ${intensityColor(null)}` }}
    />
  );
}

/** /conflicten: every conflict in the world on a globe and in a list, by our news or by deaths. */
export function ConflictsPage() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const demo = params.get("demo") === "1" && demoAllowed();
  const kind = params.get("soort");
  const order: ConflictOrder = params.get("volgorde") === "hevigst" ? "hevigst" : "nieuws";
  const { data: conflicts, error, isLoading } = useSWR(["conflicts", demo], () => fetchConflicts(demo), {
    revalidateOnFocus: false,
    dedupingInterval: 10 * 60 * 1000,
  });

  const all = useMemo(() => conflicts ?? [], [conflicts]);
  const activeKind = kind && KINDS.some((entry) => entry.key === kind) ? kind : null;
  const filtered = useMemo(() => (activeKind ? all.filter((conflict) => conflict.kind === activeKind) : all), [all, activeKind]);
  const withNews = all.filter((conflict) => conflict.count > 0).length;
  const maxCount = Math.max(1, ...all.map((conflict) => conflict.count));

  const setParam = (key: string, value: string | null) => {
    const next = new URLSearchParams(params.toString());
    if (value) next.set(key, value);
    else next.delete(key);
    const query = next.toString();
    router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
  };

  if (error) {
    return <p className="py-10 text-center text-sm text-ink-500">Conflicten konden niet geladen worden.</p>;
  }
  if (isLoading || !conflicts) {
    return <p className="py-10 text-center text-sm text-ink-500">Laden…</p>;
  }
  if (!all.length) {
    return <p className="py-10 text-center text-sm text-ink-500">Nog geen conflicten.</p>;
  }

  return (
    <div className="pb-10">
      <h1 className="mt-2 font-serif text-[28px] font-black leading-tight tracking-tight text-ink-900 sm:text-[34px]">Conflicten</h1>
      <p className="mb-4 mt-1 text-sm text-ink-500">
        {all.length} conflicten in de wereld, {withNews} in ons nieuws
      </p>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[440px_minmax(0,1fr)] lg:items-start lg:gap-6">
        <section aria-label="Wereldbol met de conflicten" className="rounded-2xl border border-paper-300 bg-paper-50 p-4 lg:sticky lg:top-4">
          <ConflictGlobe
            conflicts={all}
            kind={activeKind}
            onOpen={(id) => router.push(conflictHref(id, demo))}
            className="mx-auto max-w-[440px]"
            label="Wereldbol: de kleur van een land is het aantal doden per jaar, de blauwe stip ons nieuws over het conflict"
          />
          <div className="mt-3 flex flex-wrap gap-x-3.5 gap-y-1.5 text-[12.5px] text-ink-500" aria-label="Legenda">
            {INTENSITY_LEGEND.map((entry) => (
              <span key={entry.key} className="inline-flex items-center gap-1.5">
                <span aria-hidden="true" className="inline-block h-3 w-3 rounded-[3px]" style={{ backgroundColor: intensityColor(entry.key || null) }} />
                {entry.label}
              </span>
            ))}
            <span className="inline-flex items-center gap-1.5">
              <span aria-hidden="true" className="inline-block h-3 w-3 rounded-full" style={{ backgroundColor: NEWS_BLUE }} />
              berichten in ons nieuws
            </span>
          </div>
        </section>

        <section aria-label="Alle conflicten" className="flex min-w-0 flex-col gap-3">
          <ScrollRow className="gap-2 py-0.5 lg:flex-wrap" role="group" aria-label="Soort conflict">
            <button type="button" className={pillClass(!activeKind)} aria-pressed={!activeKind} onClick={() => setParam("soort", null)}>
              Alle <span className={`font-normal ${!activeKind ? "text-paper-300" : "text-ink-400"}`}>{all.length}</span>
            </button>
            {KINDS.map((entry) => {
              const count = all.filter((conflict) => conflict.kind === entry.key).length;
              if (!count) return null;
              const active = activeKind === entry.key;
              return (
                <button
                  key={entry.key}
                  type="button"
                  className={pillClass(active)}
                  aria-pressed={active}
                  data-kind={entry.key}
                  onClick={() => setParam("soort", active ? null : entry.key)}
                >
                  {entry.label} <span className={`font-normal ${active ? "text-paper-300" : "text-ink-400"}`}>{count}</span>
                </button>
              );
            })}
          </ScrollRow>
          <div className="flex gap-2" role="group" aria-label="Volgorde">
            <button type="button" className={pillClass(order === "nieuws")} aria-pressed={order === "nieuws"} onClick={() => setParam("volgorde", null)}>
              Meeste nieuws
            </button>
            <button type="button" className={pillClass(order === "hevigst")} aria-pressed={order === "hevigst"} onClick={() => setParam("volgorde", "hevigst")}>
              Hevigst
            </button>
          </div>
          <div className="rounded-2xl border border-paper-300 bg-paper-50 px-3.5 pb-3 pt-1" data-testid="conflict-list">
            {order === "hevigst" ? (
              byIntensity(filtered).map((group) => {
                const news = group.conflicts.filter((conflict) => conflict.count > 0);
                const quiet = group.conflicts.filter((conflict) => conflict.count === 0);
                return (
                  <div key={group.intensity}>
                    <h2 className="flex items-center gap-2 px-0.5 pb-1.5 pt-4 font-serif text-[15px] font-bold text-ink-900">
                      <ClassDot intensity={group.intensity || null} />
                      {INTENSITY_LONG[group.intensity]}
                    </h2>
                    <Rows conflicts={news} maxCount={maxCount} demo={demo} />
                    {quiet.length ? (
                      <>
                        <p className="px-0.5 pt-2 text-sm text-ink-500">Geen bericht in ons nieuws</p>
                        <Quiet conflicts={quiet} demo={demo} />
                      </>
                    ) : null}
                  </div>
                );
              })
            ) : (
              <NewsOrder conflicts={filtered} maxCount={maxCount} demo={demo} />
            )}
          </div>
        </section>
      </div>
    </div>
  );
}

function NewsOrder({ conflicts, maxCount, demo }: { conflicts: Conflict[]; maxCount: number; demo: boolean }) {
  const sorted = sortConflicts(conflicts, "nieuws");
  const news = sorted.filter((conflict) => conflict.count > 0);
  const quiet = sortConflicts(
    sorted.filter((conflict) => conflict.count === 0),
    "hevigst",
  );
  return (
    <>
      <Rows conflicts={news} maxCount={maxCount} demo={demo} />
      {quiet.length ? (
        <>
          <h2 className="px-0.5 pb-1.5 pt-4 font-serif text-[15px] font-bold text-ink-900">
            {quiet.length} {quiet.length === 1 ? "conflict" : "conflicten"} zonder bericht in ons nieuws
          </h2>
          <Quiet conflicts={quiet} demo={demo} />
        </>
      ) : null}
    </>
  );
}

function Rows({ conflicts, maxCount, demo }: { conflicts: Conflict[]; maxCount: number; demo: boolean }) {
  if (!conflicts.length) return null;
  return (
    <ul className="divide-y divide-paper-300">
      {conflicts.map((conflict) => (
        <li key={conflict.id}>
          <Link
            href={conflictHref(conflict.id, demo)}
            data-testid="conflict-row"
            className="group grid grid-cols-[10px_minmax(0,1fr)_auto] items-start gap-x-3 px-0.5 py-3.5"
          >
            <ClassDot intensity={conflict.intensity} className="mt-[7px]" />
            <span className="min-w-0">
              <span className="block font-serif text-base font-bold leading-snug text-ink-900 group-hover:underline group-hover:underline-offset-[3px]">
                {conflict.label}
              </span>
              <span className="mt-0.5 block text-[13px] text-ink-500">{meta(conflict, kindLabel)}</span>
            </span>
            <span className="text-right text-[15px] font-semibold tabular-nums text-ink-900">{conflict.count}</span>
            <span aria-hidden="true" className="col-start-2 col-end-4 mt-2 block h-2 rounded bg-paper-200">
              <span
                className="block h-2 min-w-[3px] rounded"
                style={{ width: `${Math.max(1.5, (conflict.count / maxCount) * 100)}%`, backgroundColor: NEWS_BLUE }}
              />
            </span>
            {conflict.lastItemTitle && conflict.lastItemAt ? (
              <span className="col-start-2 col-end-4 mt-1.5 block break-words text-[13px] text-ink-700">
                <span className="text-ink-400">{shortDay(conflict.lastItemAt)} ·</span> {conflict.lastItemTitle}
              </span>
            ) : null}
          </Link>
        </li>
      ))}
    </ul>
  );
}

function Quiet({ conflicts, demo }: { conflicts: Conflict[]; demo: boolean }) {
  return (
    <div className="flex flex-wrap gap-2 pb-1 pt-1.5">
      {conflicts.map((conflict) => (
        <Link
          key={conflict.id}
          href={conflictHref(conflict.id, demo)}
          data-testid="conflict-quiet"
          className="inline-flex min-h-[36px] items-center gap-2 rounded-full border border-paper-300 bg-paper-50 px-3 text-[13.5px] text-ink-700 hover:bg-paper-200"
        >
          <ClassDot intensity={conflict.intensity} />
          {conflict.label}
        </Link>
      ))}
    </div>
  );
}
