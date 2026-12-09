"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import useSWR from "swr";
import { ChevronDown, SlidersHorizontal } from "lucide-react";

import { useLooseItems } from "@/lib/loose-items";
import { ApiClientError, EventListFilters, listEvents, type EventListItem } from "@/lib/api";
import { DEFAULT_CATEGORY, getCategoryLabel } from "@/lib/categories";
import { feedOutlets, outletList, readForeignOutlets, storeForeignOutlets } from "@/lib/foreign-outlets";
import { readFeedOrder, storeFeedOrder, type FeedOrder } from "@/lib/front-page";
import { eventListSwrOptions } from "@/lib/swr-config";

import CategoryNav from "./CategoryNav";
import DateRangeFilter from "./DateRangeFilter";
import { ForeignOutletChip, ForeignOutletFilter } from "./ForeignOutletFilter";
import { PILL } from "./explore/ui/primitives";
import { FrontPage } from "./front/FrontPage";
import MinSourcesFilter from "./MinSourcesFilter";
import SearchBar from "./SearchBar";
import { SOCIAL_MEDIA_SOURCES, SourceFilter, SourceInfo } from "./SourceFilter";

// Default to last 7 days
function getDefaultDateRange(): { startDate: string; endDate: string } {
  const end = new Date();
  const start = new Date();
  start.setDate(start.getDate() - 7);
  return {
    startDate: start.toISOString().split("T")[0],
    endDate: end.toISOString().split("T")[0],
  };
}

// undated: the default week was empty (the backend was off), so the page holds the newest news of any date
type FeedPage = EventFeedResponse & { undated?: boolean };

// The front page never stays empty only because nothing came in this week: while the reader did not
// choose a period it then shows the newest news there is. defaultPeriod comes from the page, which
// knows the week it opened with: comparing with today's week here left a page that stayed open past
// midnight empty (2026-12-02). A category or a number of sources is no choice of period ("Buitenland"
// was empty while the news was paused, 2026-12-01); a search and a foreign outlet say so themselves
export async function listFeed(filters: EventListFilters, defaultPeriod: boolean): Promise<FeedPage> {
  const page = await listEvents(filters);
  const fallBack = defaultPeriod && !filters.search?.trim() && !filters.foreignOutlets?.length;
  if (page.data.length > 0 || !fallBack) return page;
  return { ...(await listEvents({ ...filters, startDate: "", endDate: "" })), undated: true };
}

function resolveErrorMessage(error: unknown): string {
  if (error instanceof ApiClientError) {
    return error.payload?.message ?? `API-fout (${error.status})`;
  }

  if (error instanceof Error && error.message) {
    return error.message;
  }

  return "Kon de eventfeed niet laden.";
}

/** The shape of the front page while it loads: the lead with "Wie zegt wat?", then cards. */
export function FrontPageSkeleton() {
  const bar = "block animate-pulse rounded-full bg-paper-200";
  return (
    <div className="space-y-12" aria-busy="true" aria-label="Nieuws laden">
      <div className="grid grid-cols-1 gap-6 rounded-3xl border border-paper-300 bg-paper-50 p-3 sm:p-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:gap-8 lg:p-5">
        <div className="space-y-4">
          <span className="block aspect-[16/9] animate-pulse rounded-2xl bg-paper-200" aria-hidden="true" />
          <span className={`${bar} h-3 w-40`} aria-hidden="true" />
          <span className={`${bar} h-7 w-11/12`} aria-hidden="true" />
          <span className={`${bar} h-7 w-2/3`} aria-hidden="true" />
        </div>
        <div className="space-y-4" aria-hidden="true">
          <span className={`${bar} h-6 w-36`} />
          {[1, 2, 3].map((i) => (
            <span key={i} className={`block h-20 w-[92%] animate-pulse rounded-[20px] bg-paper-200 ${i === 2 ? "ml-auto" : ""}`} />
          ))}
        </div>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-hidden="true">
        {[1, 2, 3].map((i) => (
          <div key={i} className="space-y-3 rounded-2xl border border-paper-300 bg-paper-50 p-5">
            <span className={`${bar} h-3 w-24`} />
            <span className={`${bar} h-5 w-11/12`} />
            <span className={`${bar} h-5 w-2/3`} />
            <span className={`${bar} h-7 w-32`} />
          </div>
        ))}
      </div>
    </div>
  );
}

interface ErrorStateProps {
  message: string;
  onRetry: () => void;
  isRetrying: boolean;
}

function ErrorState({ message, onRetry, isRetrying }: ErrorStateProps) {
  return (
    <div className="rounded-2xl border border-red-200 bg-red-50 p-6 text-red-800">
      <p className="text-sm font-semibold">{message}</p>
      <button
        type="button"
        onClick={onRetry}
        disabled={isRetrying}
        className="mt-4 inline-flex min-h-[40px] items-center gap-2 rounded-full border border-red-300 bg-paper-50 px-4 text-sm font-semibold text-red-800 transition-colors hover:bg-red-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
      >
        {isRetrying ? (
          <span aria-hidden="true" className="h-4 w-4 animate-spin rounded-full border-2 border-red-400 border-t-transparent" />
        ) : null}
        Probeer opnieuw
      </button>
    </div>
  );
}

interface EmptyStateProps {
  onRetry: () => void;
  /** Buitenlandse blik: the outlets the reader picked, and the way back to all news */
  foreignLabel?: string;
  onClearForeign?: () => void;
  categoryLabel?: string;
  searchQuery?: string;
  onClearSearch?: () => void;
  onSearchAllPeriods?: () => void;
  isSearchingAllPeriods?: boolean;
}

function EmptyState({
  onRetry,
  foreignLabel,
  onClearForeign,
  categoryLabel,
  searchQuery,
  onClearSearch,
  onSearchAllPeriods,
  isSearchingAllPeriods,
}: EmptyStateProps) {
  let message: string;
  let hint: string;

  if (searchQuery) {
    if (isSearchingAllPeriods) {
      message = `Geen events gevonden voor "${searchQuery}" in alle periodes.`;
      hint = "Probeer een andere zoekterm.";
    } else {
      message = `Geen events gevonden voor "${searchQuery}" in deze periode.`;
      hint = "Zoek in alle periodes of probeer een andere zoekterm.";
    }
  } else if (foreignLabel) {
    message = `Geen nieuws in deze periode waar ook ${foreignLabel} over schrijft.`;
    hint = "Kies een langere periode of toon al het nieuws.";
  } else if (categoryLabel) {
    message = `Geen events in de categorie "${categoryLabel}".`;
    hint = "Probeer een andere categorie of bekijk alle events.";
  } else {
    message = "Er zijn nog geen events beschikbaar.";
    hint = "Controleer later opnieuw of forceer een nieuwe ingest-run.";
  }

  const pill =
    "inline-flex min-h-[40px] items-center justify-center rounded-full border px-4 text-sm font-semibold transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-blue focus-visible:ring-offset-2";

  return (
    <div className="rounded-2xl border border-paper-300 bg-paper-50 px-6 py-10 text-center">
      <p className="font-serif text-lg font-bold text-ink-900">{message}</p>
      <p className="mt-1 text-sm text-ink-500">{hint}</p>
      <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
        {searchQuery && !isSearchingAllPeriods && onSearchAllPeriods && (
          <button type="button" onClick={onSearchAllPeriods} className={`${pill} border-ink-900 bg-ink-900 text-white hover:bg-ink-800`}>
            Zoek in alle periodes
          </button>
        )}
        {foreignLabel && onClearForeign && (
          <button type="button" onClick={onClearForeign} className={`${pill} border-ink-900 bg-ink-900 text-white hover:bg-ink-800`}>
            Toon al het nieuws
          </button>
        )}
        {searchQuery && onClearSearch && (
          <button type="button" onClick={onClearSearch} className={`${pill} border-paper-300 bg-paper-50 text-ink-800 hover:bg-paper-200`}>
            Wis zoekopdracht
          </button>
        )}
        <button type="button" onClick={onRetry} className={`${pill} border-paper-300 bg-paper-50 text-ink-800 hover:bg-paper-200`}>
          Ververs feed
        </button>
      </div>
    </div>
  );
}

type EventFeedResponse = Awaited<ReturnType<typeof listEvents>>;

// Build a stable SWR key from filters
const FEED_ORDERS: { id: FeedOrder; label: string }[] = [
  { id: "tijd", label: "Tijd" },
  { id: "bronnen", label: "Bronnen" },
];

function buildSwrKey(filters: EventListFilters): string {
  const params = new URLSearchParams();
  if (filters.startDate) params.set("startDate", filters.startDate);
  if (filters.endDate) params.set("endDate", filters.endDate);
  if (filters.category && filters.category !== "all") params.set("category", filters.category);
  if (filters.minSources !== undefined && filters.minSources > 1) params.set("minSources", String(filters.minSources));
  if (filters.search?.trim()) params.set("search", filters.search.trim());
  if (filters.searchAllPeriods) params.set("allPeriods", "true");
  if (filters.includeWithoutInsights) params.set("admin", "true");
  if (filters.foreignOutlets?.length) params.set("foreign", [...filters.foreignOutlets].sort().join("|"));
  if (filters.looseOnly) params.set("loose", "true");
  return `/api/events?${params.toString()}`;
}

export default function EventFeed() {
  const searchParams = useSearchParams();
  const activeCategory = searchParams.get("category") ?? DEFAULT_CATEGORY;
  const [searchQuery, setSearchQuery] = useState("");
  const [minSources, setMinSources] = useState(1);
  // The week the page opened with; the period is the reader's choice once it differs
  const [defaultRange] = useState(getDefaultDateRange);
  const [dateRange, setDateRange] = useState(defaultRange);
  const defaultPeriod = dateRange.startDate === defaultRange.startDate && dateRange.endDate === defaultRange.endDate;
  const [searchAllPeriods, setSearchAllPeriods] = useState(false);
  const [adminMode, setAdminMode] = useState(false);
  // The sources the reader chose; null = the default (every source except social media)
  const [chosenSources, setChosenSources] = useState<Set<string> | null>(null);
  // On phones the filters fold away behind one button
  const [filtersOpen, setFiltersOpen] = useState(false);
  // Buitenlandse blik (Story 9.8): foreign outlets the reader picked, kept on this device. Read
  // after the first render: the server has no storage
  const [foreignOutlets, setForeignOutlets] = useState<string[]>([]);
  useEffect(() => {
    setForeignOutlets(readForeignOutlets());
  }, []);
  const chooseForeignOutlets = useCallback((names: string[]) => {
    setForeignOutlets(names);
    storeForeignOutlets(names);
  }, []);
  // Nog niet in de krant (Story 14.52): only news no main source brings; the choice shows only
  // while there is such news
  const [looseOnly, setLooseOnly] = useState(false);
  const looseItems = useLooseItems();
  const hasLoose = (looseItems.data?.events?.length ?? 0) > 0;
  // The news of a day newest first or most outlets first: the reader's choice, kept on this device
  const [order, setOrder] = useState<FeedOrder>("tijd");
  useEffect(() => {
    setOrder(readFeedOrder());
  }, []);
  const chooseOrder = useCallback((next: FeedOrder) => {
    setOrder(next);
    storeFeedOrder(next);
  }, []);

  // Build filters object for server-side query
  const filters: EventListFilters = useMemo(() => ({
    startDate: dateRange.startDate,
    endDate: dateRange.endDate,
    category: activeCategory,
    minSources,
    search: searchQuery,
    searchAllPeriods,
    includeWithoutInsights: adminMode,
    foreignOutlets,
    looseOnly,
  }), [dateRange, activeCategory, minSources, searchQuery, searchAllPeriods, adminMode, foreignOutlets, looseOnly]);

  // SWR key changes when filters change, triggering a new fetch
  const swrKey = useMemo(() => buildSwrKey(filters), [filters]);

  // Story 4 (INFRA): Event list cached for 5 minutes to reduce Supabase egress. This is the first
  // page; "Meer nieuws" adds the next ones (FEED_PAGE_SIZE each).
  const { data, error, isLoading, isValidating, mutate } = useSWR<FeedPage>(
    swrKey,
    () => listFeed(filters, defaultPeriod),
    eventListSwrOptions,
  );

  // The next pages, for the filters they were loaded with
  const [more, setMore] = useState<{ key: string; events: EventListItem[]; nextOffset: number; hasMore: boolean } | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<string | null>(null);
  const extra = more?.key === swrKey ? more : null;
  const loaded = useMemo(() => {
    const firstPage = data?.data ?? [];
    const seen = new Set(firstPage.map((event) => event.id));
    // A page can repeat an item when the list moved in between
    return [...firstPage, ...(extra?.events ?? []).filter((event) => !seen.has(event.id))];
  }, [data?.data, extra]);
  const hasMore = extra ? extra.hasMore : Boolean(data?.meta?.has_more);
  const nextOffset = extra ? extra.nextOffset : Number(data?.meta?.next_offset ?? 0);

  const loadMore = useCallback(async () => {
    setLoadingMore(true);
    setMoreError(null);
    try {
      const pageFilters = data?.undated ? { ...filters, startDate: "", endDate: "" } : filters;
      const page = await listEvents({ ...pageFilters, offset: nextOffset });
      setMore((current) => ({
        key: swrKey,
        events: [...(current?.key === swrKey ? current.events : []), ...page.data],
        nextOffset: Number(page.meta?.next_offset ?? nextOffset),
        hasMore: Boolean(page.meta?.has_more),
      }));
    } catch (err) {
      setMoreError(resolveErrorMessage(err));
    } finally {
      setLoadingMore(false);
    }
  }, [filters, nextOffset, swrKey, data?.undated]);

  // Extract all unique sources from all events for the filter
  const availableSources: SourceInfo[] = useMemo(() => {
    const sourceMap = new Map<string, number>();
    for (const event of loaded) {
      for (const entry of event.source_breakdown ?? []) {
        const current = sourceMap.get(entry.source) ?? 0;
        sourceMap.set(entry.source, current + entry.article_count);
      }
    }
    return Array.from(sourceMap.entries()).map(([name, articleCount]) => ({
      name,
      articleCount,
    }));
  }, [loaded]);

  // The foreign outlets with a feed of their own that the news shown so far holds (they stay in the
  // list while the reader looks at the news of one of them)
  const [seenFeedOutlets, setSeenFeedOutlets] = useState<string[]>([]);
  useEffect(() => {
    const found = feedOutlets(loaded);
    setSeenFeedOutlets((seen) => (found.every((name) => seen.includes(name)) ? seen : Array.from(new Set([...seen, ...found])).sort((a, b) => a.localeCompare(b, "nl"))));
  }, [loaded]);
  const foreignOptions = useMemo(
    () => Array.from(new Set([...seenFeedOutlets, ...foreignOutlets])).sort((a, b) => a.localeCompare(b, "nl")),
    [seenFeedOutlets, foreignOutlets],
  );

  // Until the reader chooses, every source except social media; also the sources that only appear
  // on a later page
  const selectedSources = useMemo(
    () => chosenSources ?? new Set(availableSources.filter((s) => !SOCIAL_MEDIA_SOURCES.has(s.name)).map((s) => s.name)),
    [chosenSources, availableSources],
  );

  // Filter events by selected sources (client-side)
  const events = useMemo(() => {
    // If no sources selected or all sources selected, show all events
    if (selectedSources.size === 0 || selectedSources.size === availableSources.length) {
      return loaded;
    }
    // Filter events that have at least one article from a selected source
    return loaded.filter((event) =>
      (event.source_breakdown ?? []).some((entry) => selectedSources.has(entry.source))
    );
  }, [loaded, selectedSources, availableSources.length]);
  // The top stories come from the first page: loading more does not change the lead
  const leadPool = useMemo(() => {
    const firstPage = new Set((data?.data ?? []).map((event) => event.id));
    return events.filter((event) => firstPage.has(event.id));
  }, [data?.data, events]);

  const errorMessage = error ? resolveErrorMessage(error) : null;
  const filtersChanged =
    order !== "tijd" ||
    minSources > 1 ||
    foreignOutlets.length > 0 ||
    looseOnly ||
    adminMode ||
    // Per source in the news shown, so a search (fewer sources) does not count as a change
    availableSources.some((source) => selectedSources.has(source.name) === SOCIAL_MEDIA_SOURCES.has(source.name)) ||
    !defaultPeriod;

  // Get label for empty state
  const activeCategoryLabel =
    activeCategory !== DEFAULT_CATEGORY ? getCategoryLabel(activeCategory) : undefined;

  const handleRefresh = useCallback(() => {
    void mutate(undefined, { revalidate: true });
  }, [mutate]);

  const handleSearchChange = useCallback((value: string) => {
    setSearchQuery(value);
    // Reset searchAllPeriods when search query changes
    if (searchAllPeriods) {
      setSearchAllPeriods(false);
    }
  }, [searchAllPeriods]);

  const handleSearchAllPeriods = useCallback(() => {
    setSearchAllPeriods(true);
  }, []);

  const handleClearSearch = useCallback(() => {
    setSearchQuery("");
    setSearchAllPeriods(false);
  }, []);

  const handleMinSourcesChange = useCallback((value: number) => {
    setMinSources(value);
  }, []);

  const handleStartDateChange = useCallback((value: string | null) => {
    setDateRange((prev) => ({
      ...prev,
      startDate: value ?? "",
    }));
  }, []);

  const handleEndDateChange = useCallback((value: string | null) => {
    setDateRange((prev) => ({
      ...prev,
      endDate: value ?? "",
    }));
  }, []);

  const handleAdminModeToggle = useCallback(() => {
    setAdminMode((prev) => !prev);
  }, []);

  const handleSourceSelectionChange = useCallback((sources: Set<string>) => {
    setChosenSources(sources);
  }, []);

  return (
    <div className="space-y-5">
      <h1 className="sr-only">Het nieuws</h1>

      {/* Category Navigation */}
      <CategoryNav activeCategory={activeCategory} />

      {/* Search, with the filters folded away behind one pill */}
      <div className="space-y-3">
        <div className="mx-auto flex max-w-2xl items-center gap-2">
          <SearchBar
            value={searchQuery}
            onChange={handleSearchChange}
            placeholder="Zoek in het nieuws"
            className="min-w-0 flex-1"
          />
          <button
            type="button"
            aria-expanded={filtersOpen}
            aria-controls="feed-filters"
            onClick={() => setFiltersOpen((open) => !open)}
            className={`relative inline-flex min-h-[40px] shrink-0 items-center gap-1.5 rounded-full border px-3.5 text-sm font-semibold transition-colors ${
              filtersOpen ? "border-ink-900 bg-ink-900 text-white" : "border-paper-300 bg-paper-50 text-ink-800 hover:bg-paper-200"
            }`}
          >
            <SlidersHorizontal size={15} aria-hidden="true" /> Filters
            {filtersChanged && !filtersOpen ? (
              <span aria-label="aangepast" className="absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full border-2 border-paper-100 bg-accent-blue" />
            ) : null}
          </button>
        </div>
        <div id="feed-filters" className={`${filtersOpen ? "flex" : "hidden"} flex-wrap items-center justify-center gap-2`}>
          <DateRangeFilter
            startDate={dateRange.startDate}
            endDate={dateRange.endDate}
            onStartDateChange={handleStartDateChange}
            onEndDateChange={handleEndDateChange}
          />
          <MinSourcesFilter value={minSources} onChange={handleMinSourcesChange} />
          <div role="group" aria-label="Sorteer het nieuws" className="inline-flex min-h-[40px] items-center gap-1 rounded-full border border-paper-300 bg-paper-50 p-1 text-sm font-semibold">
            <span className="pl-2.5 pr-1 font-normal text-ink-500">Sorteer</span>
            {FEED_ORDERS.map((option) => (
              <button
                key={option.id}
                type="button"
                aria-pressed={order === option.id}
                onClick={() => chooseOrder(option.id)}
                className={`min-h-[32px] rounded-full px-3 transition-colors ${
                  order === option.id ? "bg-ink-900 text-white" : "text-ink-800 hover:bg-paper-200"
                }`}
              >
                {option.label}
              </button>
            ))}
          </div>
          <ForeignOutletFilter outlets={foreignOptions} chosen={foreignOutlets} onChange={chooseForeignOutlets} />
          {hasLoose || looseOnly ? (
            <button
              type="button"
              onClick={() => setLooseOnly((on) => !on)}
              aria-pressed={looseOnly}
              className={`inline-flex min-h-[40px] items-center gap-1.5 rounded-full border px-3.5 text-sm font-semibold transition-colors ${
                looseOnly ? "border-ink-900 bg-ink-900 text-white" : "border-paper-300 bg-paper-50 text-ink-800 hover:bg-paper-200"
              }`}
            >
              Alleen nog niet in de krant
            </button>
          ) : null}
          <SourceFilter
            sources={availableSources}
            selectedSources={selectedSources}
            onSelectionChange={handleSourceSelectionChange}
          />
          <button
            type="button"
            onClick={handleAdminModeToggle}
            aria-pressed={adminMode}
            className={`inline-flex min-h-[40px] items-center gap-1.5 rounded-full border px-3.5 text-sm font-semibold transition-colors ${
              adminMode ? "border-amber-300 bg-amber-50 text-amber-800" : "border-paper-300 bg-paper-50 text-ink-500 hover:text-ink-800"
            }`}
            title="Toon ook events zonder LLM analyse"
          >
            {adminMode ? <span aria-hidden="true" className="h-2 w-2 rounded-full bg-amber-500" /> : null}
            Ook zonder analyse
          </button>
        </div>
      </div>

      <ForeignOutletChip chosen={foreignOutlets} onClear={() => chooseForeignOutlets([])} />

      {/* Event Feed */}
      <div id="event-feed" role="tabpanel" aria-label="Event feed">
        {errorMessage ? (
          <ErrorState message={errorMessage} onRetry={handleRefresh} isRetrying={isValidating} />
        ) : isLoading && !data ? (
          <FrontPageSkeleton />
        ) : events.length === 0 ? (
          <EmptyState
            onRetry={handleRefresh}
            foreignLabel={foreignOutlets.length ? outletList(foreignOutlets) : undefined}
            onClearForeign={() => chooseForeignOutlets([])}
            categoryLabel={activeCategoryLabel}
            searchQuery={searchQuery.trim() || undefined}
            onClearSearch={handleClearSearch}
            onSearchAllPeriods={handleSearchAllPeriods}
            isSearchingAllPeriods={searchAllPeriods}
          />
        ) : (
          <>
            <FrontPage
              events={events}
              leadPool={leadPool}
              order={order}
              loose={!looseOnly && !searchQuery.trim() && !foreignOutlets.length && activeCategory === DEFAULT_CATEGORY}
            />
            {hasMore ? (
              <div className="mt-12 flex flex-col items-center gap-2">
                <button type="button" onClick={() => void loadMore()} disabled={loadingMore} className={`${PILL} disabled:opacity-60`}>
                  {loadingMore ? (
                    <span aria-hidden="true" className="h-4 w-4 animate-spin rounded-full border-2 border-ink-400 border-t-transparent" />
                  ) : (
                    <ChevronDown size={16} aria-hidden="true" />
                  )}
                  Meer nieuws
                </button>
                {moreError ? <p className="text-sm text-red-700">{moreError}</p> : null}
              </div>
            ) : null}
          </>
        )}
      </div>
    </div>
  );
}
