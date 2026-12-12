"use client";

import Link from "next/link";
import useSWR from "swr";

import { PILL } from "@/components/explore/ui/primitives";
import { fetchRecentTopics } from "@/lib/atlas/data";

/**
 * Onderwerpen (Story 14.55) on the front page: the topics with the most news of the last week, each
 * a door to its place on the map. Nothing when the atlas has no recent topics.
 */
export function FrontTopics() {
  const { data } = useSWR("front-topics", fetchRecentTopics, {
    revalidateOnFocus: false,
    dedupingInterval: 10 * 60 * 1000,
  });
  if (!data?.length) return null;
  return (
    <section aria-labelledby="onderwerpen-in-het-nieuws">
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 id="onderwerpen-in-het-nieuws" className="font-serif text-2xl font-bold text-ink-900">
          Onderwerpen in het nieuws
        </h2>
        <Link href="/onderwerpen" className="shrink-0 text-sm font-semibold text-ink-700 underline-offset-2 hover:underline">
          Alle onderwerpen
        </Link>
      </div>
      <ul className="flex flex-wrap gap-2">
        {data.map((topic) => (
          <li key={topic.id}>
            <Link href={`/onderwerpen?onderwerp=${topic.id}`} className={PILL}>
              {topic.label}
              <span className="font-normal text-ink-500">{topic.count}</span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
