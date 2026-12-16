"use client";

import Link from "next/link";
import { useMemo } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import useSWRInfinite from "swr/infinite";
import { ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";

import { Favicon, PILL } from "@/components/explore/ui/primitives";
import { StoryImage } from "@/components/front/StoryParts";
import { ScrollRow } from "@/components/explore/ui/ScrollRow";
import {
  archiveGaps,
  byDay,
  countryName,
  deathsSummary,
  demoAllowed,
  facetCounts,
  fetchConflictItems,
  fetchConflicts,
  lastWeek,
  weekSeries,
  type Conflict,
  type ConflictItem,
  type WeekBar,
} from "@/lib/conflicts/data";
import { FACETS, INTENSITY_SHORT, NEWS_BLUE, facetLabel, intensityColor, kindLabel, type Facet } from "@/lib/conflicts/labels";

import { ConflictGlobe } from "./ConflictGlobe";
import { ClassDot, pillClass, shortDay } from "./ConflictsPage";

const FACET_ORDER = FACETS.map((entry) => entry.key);
const dayLong = new Intl.DateTimeFormat("nl-NL", { weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "Europe/Amsterdam" });
const monthYear = new Intl.DateTimeFormat("nl-NL", { month: "long", year: "numeric", timeZone: "Europe/Amsterdam" });

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** /conflicten/<id>: one conflict with how its news went and every item, newest first. */
export function ConflictPage({ id }: { id: string }) {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const demo = params.get("demo") === "1" && demoAllowed();
  const facetParam = params.get("soort");
  const facet = FACET_ORDER.includes(facetParam as Facet) ? (facetParam as Facet) : null;
  const { data: conflicts, error, isLoading } = useSWR(["conflicts", demo], () => fetchConflicts(demo), {
    revalidateOnFocus: false,
    dedupingInterval: 10 * 60 * 1000,
  });
  const conflict = useMemo(() => conflicts?.find((entry) => entry.id === id) ?? null, [conflicts, id]);
  const back = demo ? "/conflicten?demo=1" : "/conflicten";

  if (error) return <p className="py-10 text-center text-sm text-ink-500">Dit conflict kon niet geladen worden.</p>;
  if (isLoading || !conflicts) return <p className="py-10 text-center text-sm text-ink-500">Laden…</p>;
  if (!conflict) {
    return (
      <div className="py-10 text-center">
        <p className="text-sm text-ink-500">Dit conflict staat niet in de lijst.</p>
        <Link href={back} className={`${PILL} mt-4`}>
          <ChevronLeft size={16} aria-hidden="true" /> Conflicten
        </Link>
      </div>
    );
  }

  const tags: string[] = [kindLabel(conflict.kind)];
  if (conflict.region) tags.push(conflict.region);
  if (conflict.sinceYear) tags.push(`sinds ${conflict.sinceYear}`);
  if (conflict.currentSince && conflict.currentSince !== conflict.sinceYear) tags.push(`deze oorlog sinds ${conflict.currentSince}`);
  if (conflict.untilYear) tags.push(`tot ${conflict.untilYear}`);
  if (conflict.intensity) tags.push(`${INTENSITY_SHORT[conflict.intensity]}${conflict.intensityOfRow ? " (hele rij)" : ""}`);
  const where = conflict.countries.map(countryName).join(", ");
  const also = conflict.involved.map(countryName).join(", ");

  const setFacet = (next: Facet | null) => {
    const query = new URLSearchParams(params.toString());
    if (next) query.set("soort", next);
    else query.delete("soort");
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
  };

  return (
    <div className="flex flex-col gap-4 pb-10">
      <Link href={back} className="-ml-1 inline-flex min-h-[40px] w-fit items-center gap-1 text-sm font-medium text-ink-500 hover:text-ink-900">
        <ChevronLeft size={16} aria-hidden="true" /> Conflicten
      </Link>

      <section className="grid grid-cols-[minmax(0,1fr)] items-center gap-4 md:grid-cols-[minmax(0,1fr)_190px]">
        <div className="min-w-0">
          <h1 className="font-serif text-[28px] font-black leading-tight tracking-tight text-ink-900 sm:text-[34px]">{conflict.label}</h1>
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {tags.map((tag, index) => (
              <span
                key={tag}
                className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border border-paper-300 bg-paper-200 px-2.5 py-0.5 text-[12.5px] font-medium text-ink-700"
              >
                {index === 0 ? <ClassDot intensity={conflict.intensity} /> : null}
                {tag}
              </span>
            ))}
          </div>
          {where || also ? (
            <p className="mt-2.5 text-sm text-ink-700">
              {where}
              {also ? <span className="text-ink-500">{where ? " · ook: " : ""}{also}</span> : null}
            </p>
          ) : null}
          {conflict.fronts.length ? (
            <div className="mt-2.5 flex flex-wrap gap-1.5" aria-label="Fronten">
              {conflict.fronts.map((front) => (
                <span key={front} className="whitespace-nowrap rounded-full border border-paper-300 bg-paper-50 px-2.5 py-0.5 text-[12.5px] font-medium text-ink-700">
                  {front}
                </span>
              ))}
            </div>
          ) : null}
        </div>
        <ConflictGlobe conflicts={conflicts} focus={conflict} className="mx-auto max-w-[150px]" label={`Wereldbol gericht op ${where || conflict.label}`} />
      </section>

      <Deaths conflict={conflict} />

      {conflict.count ? (
        <>
          <Verloop conflict={conflict} conflicts={conflicts} />
          {conflict.topics.length ? (
            <section aria-label="Onderwerpen" className="flex flex-wrap gap-2">
              {conflict.topics.map((topic) => (
                <Link key={topic.id} href={`/onderwerpen?onderwerp=${topic.id}`} className={PILL}>
                  Onderwerp: {topic.label}
                  <span className="font-normal text-ink-500">{topic.n}</span>
                  <ChevronRight size={16} aria-hidden="true" />
                </Link>
              ))}
            </section>
          ) : null}
          <Items conflict={conflict} facet={facet} setFacet={setFacet} demo={demo} />
        </>
      ) : (
        <section className="rounded-2xl border border-paper-300 bg-paper-50 p-4">
          <h2 className="font-serif text-lg font-bold text-ink-900">Geen bericht in ons nieuws</h2>
        </section>
      )}

      {conflict.sourcePage ? (
        <p className="text-[13px] text-ink-500">
          {conflict.source === "hand" ? "Eigen toevoeging, niet op de lijst van gewapende conflicten. Achtergrond: " : "Lijst en klasse: Wikipedia, "}
          <a
            className="underline underline-offset-2 hover:text-ink-900"
            target="_blank"
            rel="noopener noreferrer"
            href={
              conflict.source === "hand"
                ? `https://en.wikipedia.org/wiki/${encodeURIComponent(conflict.sourcePage.replace(/ /g, "_"))}`
                : "https://en.wikipedia.org/wiki/List_of_ongoing_armed_conflicts"
            }
          >
            {conflict.source === "hand" ? conflict.sourcePage : "List of ongoing armed conflicts"}
          </a>
          {conflict.source !== "hand" ? (
            <>
              {" · "}
              <a
                className="underline underline-offset-2 hover:text-ink-900"
                target="_blank"
                rel="noopener noreferrer"
                href={`https://en.wikipedia.org/wiki/${encodeURIComponent(conflict.sourcePage.replace(/ /g, "_"))}`}
              >
                {conflict.sourcePage}
              </a>
            </>
          ) : null}
        </p>
      ) : null}
    </div>
  );
}

/** Items per week over the last half year of the archive; weeks without fetched news hatched. */
const number = new Intl.NumberFormat("nl-NL");
const monthLong = new Intl.DateTimeFormat("nl-NL", { month: "long", timeZone: "UTC" });
const monthShort = new Intl.DateTimeFormat("nl-NL", { month: "short", timeZone: "UTC" });
const monthDate = (month: string) => new Date(`${month}-15T12:00:00Z`);

/** Deaths per month from UCDP (Story 14.61): last year in full, this year so far, the last twelve months. */
function Deaths({ conflict }: { conflict: Conflict }) {
  const summary = useMemo(() => deathsSummary(conflict), [conflict]);
  if (!summary) return null;
  const max = Math.max(1, ...summary.months.map((m) => m.deaths));
  const peak = summary.months.reduce((best, m, i) => (m.deaths > summary.months[best].deaths ? i : best), 0);
  const color = intensityColor(conflict.intensity);
  const counted = summary.names.slice(0, 3).join(", ");
  return (
    <section className="rounded-2xl border border-paper-300 bg-paper-50 p-4" aria-labelledby="doden" data-testid="conflict-deaths">
      <h2 id="doden" className="font-serif text-lg font-bold text-ink-900">
        Doden
      </h2>
      <dl className="mt-2 flex flex-wrap gap-x-8 gap-y-2">
        {summary.lastYear ? (
          <div>
            <dt className="text-[12.5px] text-ink-500">in {summary.lastYear.year}</dt>
            <dd className="font-serif text-2xl font-bold tabular-nums text-ink-900">{number.format(summary.lastYear.total)}</dd>
          </div>
        ) : null}
        {summary.thisYear ? (
          <div>
            <dt className="text-[12.5px] text-ink-500">
              in {summary.thisYear.year} tot en met {monthLong.format(monthDate(summary.thisYear.until))}
            </dt>
            <dd className="font-serif text-2xl font-bold tabular-nums text-ink-900">{number.format(summary.thisYear.total)}</dd>
          </div>
        ) : null}
      </dl>
      <div
        className="relative mt-4 grid h-[96px] auto-cols-[minmax(0,1fr)] grid-flow-col items-end gap-1 border-b border-paper-300"
        role="img"
        aria-label="Doden per maand"
      >
        {summary.months.map((m, i) => {
          const height = Math.round((m.deaths / max) * 74);
          return (
            <div key={m.month} className="relative flex h-full items-end justify-center" title={`${monthLong.format(monthDate(m.month))} ${m.month.slice(0, 4)}: ${number.format(m.deaths)} doden`}>
              {i === peak && m.deaths ? (
                <span className="absolute inset-x-[-8px] text-center text-xs font-semibold tabular-nums text-ink-700" style={{ bottom: height + 4 }}>
                  {number.format(m.deaths)}
                </span>
              ) : null}
              <i className="block w-[72%] max-w-[34px] rounded-t" style={{ height: m.deaths ? Math.max(3, height) : 0, backgroundColor: color }} />
            </div>
          );
        })}
      </div>
      <div className="mt-1.5 grid auto-cols-[minmax(0,1fr)] grid-flow-col gap-1 text-center text-[11px] text-ink-400" aria-hidden="true">
        {summary.months.map((m, i) => (
          <span key={m.month} className="overflow-visible whitespace-nowrap">
            {i % 3 === 0 || i === summary.months.length - 1 ? monthShort.format(monthDate(m.month)).replace(".", "") : ""}
          </span>
        ))}
      </div>
      <p className="mt-2.5 text-[12.5px] leading-relaxed text-ink-500">
        Bron: <a href="https://ucdp.uu.se/" className="underline underline-offset-2 hover:text-ink-900">UCDP</a> (Uppsala), beste schatting
        {summary.thisYear ? `; ${summary.thisYear.year} voorlopig` : ""}
        {counted ? `. Telt: ${counted}${summary.unattributed ? " en geweld dat UCDP nog niet heeft toegeschreven" : ""}` : ""}.
      </p>
    </section>
  );
}

function Verloop({ conflict, conflicts }: { conflict: Conflict; conflicts: Conflict[] }) {
  const end = useMemo(() => lastWeek(conflicts), [conflicts]);
  const gaps = useMemo(() => archiveGaps(conflicts), [conflicts]);
  const bars = useMemo(() => weekSeries(conflict, end, gaps), [conflict, end, gaps]);
  const max = Math.max(1, ...bars.map((bar) => bar.count));
  const peak = bars.reduce((best, bar, index) => (bar.count > bars[best].count ? index : best), 0);
  const inView = bars.reduce((sum, bar) => sum + bar.count, 0);
  const hasGap = bars.some((bar) => bar.gap);
  const since = conflict.firstItemAt ? monthYear.format(new Date(conflict.firstItemAt)) : null;
  return (
    <section className="rounded-2xl border border-paper-300 bg-paper-50 p-4" aria-labelledby="verloop">
      <h2 id="verloop" className="font-serif text-lg font-bold text-ink-900">
        Het verloop
      </h2>
      <p className="mt-1 text-[13px] text-ink-500">
        {plural(conflict.count, "bericht", "berichten")}
        {since ? ` sinds ${since}` : ""}
        {inView && inView !== conflict.count ? `, ${inView} in dit halfjaar` : ""}
      </p>
      {inView ? (
        <>
          <div
            className="relative mt-3.5 grid h-[120px] auto-cols-[minmax(0,1fr)] grid-flow-col items-end gap-0.5 border-b border-paper-300"
            role="img"
            aria-label="Berichten per week"
            data-testid="conflict-weeks"
          >
            {bars.map((bar, index) => (
              <WeekColumn key={bar.week} bar={bar} max={max} peak={index === peak} />
            ))}
          </div>
          <div className="mt-1.5 grid auto-cols-[minmax(0,1fr)] grid-flow-col gap-0.5 text-center text-[11px] text-ink-400" aria-hidden="true">
            {bars.map((bar, index) => (
              <span key={bar.week} className="overflow-visible whitespace-nowrap">
                {index % 4 === 0 ? shortDay(`${bar.week}T12:00:00Z`) : ""}
              </span>
            ))}
          </div>
          {hasGap ? <p className="mt-2 text-[12.5px] text-ink-500">Gearceerd: weken zonder opgehaald nieuws.</p> : null}
        </>
      ) : null}
    </section>
  );
}

function WeekColumn({ bar, max, peak }: { bar: WeekBar; max: number; peak: boolean }) {
  const label = `Week van ${shortDay(`${bar.week}T12:00:00Z`)}`;
  if (bar.gap) {
    return (
      <div className="relative flex h-full items-end justify-center" title={`${label}: geen nieuws opgehaald`}>
        <i className="block h-full w-full" style={{ background: "repeating-linear-gradient(135deg, #f5f5f5 0 6px, #ffffff 6px 12px)" }} />
      </div>
    );
  }
  const height = Math.round((bar.count / max) * 92);
  return (
    <div className="relative flex h-full items-end justify-center" title={`${label}: ${plural(bar.count, "bericht", "berichten")}`}>
      {peak && bar.count ? (
        <span className="absolute inset-x-0 text-center text-xs font-semibold tabular-nums text-ink-700" style={{ bottom: height + 4 }}>
          {bar.count}
        </span>
      ) : null}
      <i className="block w-[72%] max-w-[34px] rounded-t" style={{ height: bar.count ? Math.max(3, height) : 0, backgroundColor: NEWS_BLUE }} />
    </div>
  );
}

function Items({ conflict, facet, setFacet, demo }: { conflict: Conflict; facet: Facet | null; setFacet: (facet: Facet | null) => void; demo: boolean }) {
  const facets = facetCounts(conflict, FACET_ORDER);
  const shownFacet = facets.length ? facet : null;
  const { data, size, setSize, isLoading, isValidating } = useSWRInfinite(
    (page, previous: { more: boolean } | null) => (previous && !previous.more ? null : ["conflict-items", conflict.id, shownFacet, demo, page]),
    (key: [string, string, Facet | null, boolean, number]) => fetchConflictItems(key[1], key[4], key[2], key[3]),
    { revalidateOnFocus: false, revalidateFirstPage: false },
  );
  const items = useMemo(() => (data ?? []).flatMap((page) => page.items), [data]);
  const more = data?.[data.length - 1]?.more ?? false;
  const days = useMemo(() => byDay(items), [items]);
  const total = shownFacet ? conflict.facets[shownFacet] ?? items.length : conflict.count;

  return (
    <section className="flex min-w-0 flex-col gap-3" aria-label="Berichten">
      {facets.length ? (
        <ScrollRow className="gap-2 py-0.5" role="group" aria-label="Soort bericht">
          <button type="button" className={pillClass(!shownFacet)} aria-pressed={!shownFacet} onClick={() => setFacet(null)}>
            Alles <span className={`font-normal ${!shownFacet ? "text-paper-300" : "text-ink-400"}`}>{conflict.count}</span>
          </button>
          {facets.map((entry) => {
            const active = shownFacet === entry.key;
            return (
              <button
                key={entry.key}
                type="button"
                className={pillClass(active)}
                aria-pressed={active}
                data-facet={entry.key}
                onClick={() => setFacet(active ? null : entry.key)}
              >
                {facetLabel(entry.key)} <span className={`font-normal ${active ? "text-paper-300" : "text-ink-400"}`}>{entry.count}</span>
              </button>
            );
          })}
        </ScrollRow>
      ) : null}
      <div className="rounded-2xl border border-paper-300 bg-paper-50 px-4 pb-2.5 pt-0.5" data-testid="conflict-items">
        {days.map((group) => (
          <div key={group.day}>
            <p className="pb-1 pt-3.5 text-[13px] font-semibold text-ink-500">{dayLong.format(new Date(`${group.day}T12:00:00Z`))}</p>
            <ul className="grid grid-cols-[minmax(0,1fr)] sm:grid-cols-2 sm:gap-x-5 sm:gap-y-4 sm:border-t sm:border-paper-300 sm:pb-3 sm:pt-4 lg:grid-cols-3">
              {group.items.map((item) => (
                <ItemRow key={item.id} item={item} showFacet={facets.length > 0 && !shownFacet} demo={demo} />
              ))}
            </ul>
          </div>
        ))}
        {!items.length && !isLoading ? <p className="py-4 text-sm text-ink-500">Geen bericht.</p> : null}
        {isLoading ? <p className="py-4 text-sm text-ink-500">Laden…</p> : null}
      </div>
      {more ? (
        <button type="button" className={`${PILL} w-fit`} disabled={isValidating} onClick={() => setSize(size + 1)}>
          Meer <span className="font-normal text-ink-500">{Math.max(0, total - items.length)}</span> <ChevronDown size={16} aria-hidden="true" />
        </button>
      ) : null}
    </section>
  );
}

function ItemRow({ item, showFacet, demo }: { item: ConflictItem; showFacet: boolean; demo: boolean }) {
  const tag = showFacet && item.facet && item.facet !== "overig" ? facetLabel(item.facet) : null;
  const shown = item.outlets.slice(0, 3);
  const rest = Math.max(0, item.outletCount - shown.length);
  // The demo's items have no page
  const href = item.online && !demo ? `/event/${encodeURIComponent(item.slug ?? String(item.id))}` : null;
  const body = (
    <>
      {item.imageUrl ? (
        <StoryImage
          src={item.imageUrl}
          sizes="(max-width: 640px) 96px, (max-width: 1024px) 50vw, 360px"
          className="order-last h-[72px] w-24 shrink-0 rounded-xl sm:order-first sm:aspect-[16/9] sm:h-auto sm:w-full"
        />
      ) : (
        <div className="hidden aspect-[16/9] w-full items-center justify-center rounded-xl bg-paper-200 sm:order-first sm:flex" aria-hidden="true">
          {shown[0] ? <Favicon name={shown[0]} size={28} className="rounded-md opacity-80" /> : null}
        </div>
      )}
      <div className="min-w-0 flex-1">
        <span className="block break-words font-serif text-[16px] font-bold leading-snug text-ink-900 group-hover:underline">{item.title}</span>
        {tag || shown.length ? (
          <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[12.5px] text-ink-500">
            {tag ? (
              <span className="whitespace-nowrap rounded-full border border-paper-300 bg-paper-200 px-2 py-0.5 text-xs font-medium text-ink-700">{tag}</span>
            ) : null}
            {shown.length ? (
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <span className="flex shrink-0 items-center gap-1" aria-hidden="true">
                  {shown.map((name) => (
                    <Favicon key={name} name={name} size={16} className="rounded-sm" />
                  ))}
                </span>
                <span className="truncate">
                  {shown.join(", ")}
                  {rest ? ` +${rest}` : ""}
                </span>
              </span>
            ) : null}
          </div>
        ) : null}
      </div>
    </>
  );
  const layout = "flex items-start gap-3 py-3 sm:h-full sm:flex-col sm:gap-2.5 sm:py-0";
  return (
    <li className="border-t border-paper-300 sm:border-t-0" data-testid="conflict-item">
      {href ? (
        <Link href={href} className={`group -mx-2 rounded-xl px-2 transition-colors hover:bg-paper-100 sm:-my-1.5 sm:py-1.5 ${layout}`}>
          {body}
        </Link>
      ) : (
        <div className={layout}>{body}</div>
      )}
    </li>
  );
}
