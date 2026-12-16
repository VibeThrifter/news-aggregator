"use client";

import Link from "next/link";
import { createContext, useContext, useMemo, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import useSWR from "swr";

import { conflictHref, fetchConflicts, getEventConflicts, type ConflictLabel } from "@/lib/conflicts/data";

const Labels = createContext<Map<number, ConflictLabel[]>>(new Map());

const BADGE = "rounded-full border border-[#d8c4ba] bg-[#fbf1ec] px-2 py-0.5 font-semibold text-[#6b2a10]";

/**
 * The conflicts of the news items on a page (Story 14.61), fetched in one request for all of them;
 * a card asks its own with `useConflictLabel`. Without labels the cards keep their category.
 */
export function ConflictLabelsProvider({ eventIds, children }: { eventIds: number[]; children: ReactNode }) {
  const key = useMemo(() => [...new Set(eventIds)].sort((a, b) => a - b).join(","), [eventIds]);
  const { data: conflicts } = useSWR("conflicts", () => fetchConflicts(false), {
    revalidateOnFocus: false,
    dedupingInterval: 10 * 60 * 1000,
  });
  const { data } = useSWR(key && Array.isArray(conflicts) ? ["event-conflicts", key] : null, () => getEventConflicts(key.split(",").map(Number), conflicts), {
    revalidateOnFocus: false,
    dedupingInterval: 5 * 60 * 1000,
  });
  return <Labels.Provider value={data instanceof Map ? data : EMPTY}>{children}</Labels.Provider>;
}

const EMPTY = new Map<number, ConflictLabel[]>();

/** The first conflict of a news item (the one with the most news), or null. */
export function useConflictLabel(eventId: number): ConflictLabel | null {
  return useContext(Labels).get(eventId)?.[0] ?? null;
}

/**
 * The label of a conflict where the category stood. Inside a card that is itself a link it is no
 * link of its own (a link in a link is invalid): a tap on it goes to the conflict.
 */
export function ConflictBadge({ conflict, inLink = false }: { conflict: ConflictLabel; inLink?: boolean }) {
  const router = useRouter();
  if (!inLink) {
    return (
      <Link href={conflictHref(conflict.id)} data-testid="conflict-badge" className={`${BADGE} hover:underline`}>
        {conflict.label}
      </Link>
    );
  }
  return (
    <span
      data-testid="conflict-badge"
      title={`Alles over ${conflict.label}`}
      className={`${BADGE} cursor-pointer hover:underline`}
      onClick={(event) => {
        event.preventDefault();
        event.stopPropagation();
        router.push(conflictHref(conflict.id));
      }}
    >
      {conflict.label}
    </span>
  );
}
