"use client";

import { useEffect, useMemo, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";

import { ScrollRow } from "@/components/explore/ui/ScrollRow";
import {
  busiestRecent,
  fetchAtlas,
  fetchAtlasItem,
  matchTopics,
  searchAtlas,
  topicsByHits,
  type AtlasTopic,
} from "@/lib/atlas/data";

import { AtlasMap } from "./AtlasMap";
import { TimeBar } from "./TimeBar";
import { ItemRow, TopicPanel } from "./TopicPanel";

function pillClass(active: boolean): string {
  return `inline-flex min-h-[40px] shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-3.5 text-sm font-semibold transition-colors ${
    active ? "border-ink-900 bg-ink-900 text-paper-50" : "border-paper-300 bg-paper-50 text-ink-800 hover:bg-paper-200"
  }`;
}

function parseId(value: string | null): number | null {
  const number = value ? Number.parseInt(value, 10) : NaN;
  return Number.isFinite(number) ? number : null;
}

function parseRange(van: string | null, tot: string | null): [number, number] | null {
  const from = parseId(van);
  const to = parseId(tot);
  return from !== null && to !== null && from <= to ? [from, to] : null;
}

export function AtlasPage() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const { data: atlas, error, isLoading } = useSWR("atlas", fetchAtlas, {
    revalidateOnFocus: false,
    dedupingInterval: 10 * 60 * 1000,
  });

  const [query, setQuery] = useState(params.get("q") ?? "");
  const [debounced, setDebounced] = useState(query);
  const urlTopic = parseId(params.get("onderwerp"));
  const marked = parseId(params.get("item"));
  const range = parseRange(params.get("van"), params.get("tot"));

  const topics = useMemo(() => atlas?.topics ?? [], [atlas]);
  const byId = useMemo(() => new Map(topics.map((topic) => [topic.id, topic])), [topics]);
  const fallback = useMemo(() => (atlas ? busiestRecent(atlas.points) : null), [atlas]);
  const selected = urlTopic !== null && byId.has(urlTopic) ? urlTopic : fallback;
  const topic = selected !== null ? byId.get(selected) ?? null : null;
  const nearTopics = useMemo(
    () => (topic ? topic.near.map((n) => byId.get(n.id)).filter((t): t is AtlasTopic => Boolean(t)) : []),
    [topic, byId],
  );
  const nearIds = useMemo(() => new Set(nearTopics.map((t) => t.id)), [nearTopics]);

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(query), 250);
    return () => clearTimeout(timer);
  }, [query]);

  const { data: hits } = useSWR(debounced.trim().length >= 2 ? ["atlas-search", debounced.trim()] : null, () =>
    searchAtlas(debounced),
  );
  // The item whose dot was tapped, in a topic or loose: shown with its picture under the map
  const { data: markedItem } = useSWR(marked !== null && atlas ? ["atlas-item", marked] : null, () =>
    fetchAtlasItem(marked as number),
  );

  const searchTopics = useMemo(() => {
    if (!atlas || debounced.trim().length < 2) return [];
    const named = matchTopics(topics, debounced).map((t) => t.id);
    const counted = hits ? topicsByHits(atlas.points, hits).map((entry) => entry.topic) : [];
    return [...new Set([...named, ...counted])].map((id) => byId.get(id)).filter((t): t is AtlasTopic => Boolean(t)).slice(0, 10);
  }, [atlas, topics, hits, debounced, byId]);

  const update = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(params.toString());
    for (const [key, value] of Object.entries(changes)) {
      if (value === null || value === "") next.delete(key);
      else next.set(key, value);
    }
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  };

  const chooseTopic = (id: number) => update({ onderwerp: String(id), item: null });
  const chooseItem = (id: number) => update({ item: String(id) });

  useEffect(() => {
    const timer = setTimeout(() => {
      if ((params.get("q") ?? "") !== debounced) update({ q: debounced || null });
    }, 400);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debounced]);

  return (
    <div className="mx-auto w-full max-w-6xl pb-12 pt-2 lg:pt-4">
      <h1 className="font-serif text-[28px] font-bold leading-tight text-ink-900 sm:text-3xl">Onderwerpen</h1>

      <form
        className="mt-4"
        role="search"
        onSubmit={(event) => {
          event.preventDefault();
          if (searchTopics[0]) chooseTopic(searchTopics[0].id);
        }}
      >
        <label htmlFor="atlas-search" className="sr-only">
          Zoek een onderwerp of nieuwsitem
        </label>
        <input
          id="atlas-search"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Zoek, bijvoorbeeld Oekraïne of box 3"
          className="min-h-[44px] w-full rounded-full border border-paper-300 bg-paper-50 px-4 text-[15px] text-ink-900 placeholder:text-ink-400 focus:border-ink-500 focus:outline-none"
        />
      </form>

      {searchTopics.length ? (
        <ScrollRow className="mt-2 gap-2" aria-label="Onderwerpen bij je zoekopdracht">
          {searchTopics.map((item) => (
            <button key={item.id} type="button" className={pillClass(item.id === selected)} onClick={() => chooseTopic(item.id)}>
              {item.label}
            </button>
          ))}
        </ScrollRow>
      ) : debounced.trim().length >= 2 && hits ? (
        <p className="mt-2 text-sm text-ink-500">
          {hits.size ? `${hits.size} nieuwsitems, oranje op de kaart` : "Niets gevonden"}
        </p>
      ) : null}

      <div className="mt-4">
        {atlas ? (
          <AtlasMap
            points={atlas.points}
            topics={topics}
            selected={selected}
            nearIds={nearIds}
            hits={hits && debounced.trim().length >= 2 ? hits : null}
            range={range}
            marked={marked}
            focusKey={`${selected ?? "all"}`}
            onTopic={chooseTopic}
            onItem={chooseItem}
          />
        ) : (
          <div className="flex h-[clamp(340px,60vh,580px)] items-center justify-center rounded-2xl border border-paper-300 bg-paper-50 text-sm text-ink-500">
            {isLoading ? "Laden…" : error ? "De kaart kon niet laden." : "Er zijn nog geen onderwerpen."}
          </div>
        )}
        {atlas ? (
          <TimeBar
            points={atlas.points}
            selected={selected}
            range={range}
            onRange={(next) => update({ van: next ? String(next[0]) : null, tot: next ? String(next[1]) : null })}
          />
        ) : null}
      </div>

      {markedItem && markedItem.id === marked ? (
        <ul className="mt-4 rounded-2xl border border-paper-300 bg-paper-50 px-4">
          <ItemRow key={markedItem.id} item={markedItem} />
        </ul>
      ) : null}

      {topic ? (
        <TopicPanel
          topic={topic}
          area={topic.parentId !== null ? byId.get(topic.parentId) ?? null : null}
          near={nearTopics}
          marked={marked}
          onTopic={chooseTopic}
        />
      ) : null}
    </div>
  );
}
