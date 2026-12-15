"use client";

import { useMemo } from "react";
import useSWR from "swr";

import { getEntityResearch, pmMatch, pmNeighborhood, pmPaths } from "@/lib/api";
import { exploreAuxSwrOptions } from "@/lib/swr-config";
import {
  newsWriters,
  writerAliases,
  writerCandidates,
  writerOutletIds,
  writerPeople,
  type NewsWriter,
  type WriterPerson,
} from "@/lib/explore/writers";
import type { PmNeighborhood } from "@/lib/types";

import { useExplore } from "../ExploreContext";

/** Writers looked up at once (entity_research_status takes 50 keys, pm_paths 40 targets) */
const MAX_WRITERS = 40;
/** Writers in the model whose other ties are read for "Wie zit erachter?" */
const MAX_TIES = 8;

async function findWriterPeople(writers: NewsWriter[], demo: boolean): Promise<Map<string, WriterPerson>> {
  const [matches, research] = await Promise.all([
    pmMatch(writers.flatMap(writerAliases), { demo }),
    getEntityResearch(
      writers.map((writer) => writer.key),
      { demo },
    ).catch(() => null),
  ]);
  const candidates = new Map(
    writers.map((writer) => [writer.key, writerCandidates(writer, matches, research?.find((row) => row.entity_key === writer.key))] as const),
  );
  const ids = Array.from(new Set(Array.from(candidates.values()).flat())).slice(0, 40);
  const outlets = Array.from(new Set(writers.flatMap(writerOutletIds))).slice(0, 12);
  if (ids.length === 0 || outlets.length === 0) return new Map();
  // One step from the outlets to the candidates: is the person tied to the outlet he wrote for?
  const ties = await pmPaths(outlets, ids, { demo, maxHops: 1, limit: 1 });
  return writerPeople(writers, candidates, ties);
}

/**
 * Story 14.60: the writers of this news item that are a person of the propaganda model (a person of
 * that name with a tie to the outlet he wrote for; never on the name alone). One lookup per news item,
 * shared by "Wie is dit?" and "Wie zit erachter?".
 */
export function useWriterPeople(enabled = true) {
  const { exploration } = useExplore();
  const { input } = exploration;
  const demo = input.event.isDemo;
  const writers = useMemo(() => newsWriters(input).filter((writer) => writerOutletIds(writer).length > 0).slice(0, MAX_WRITERS), [input]);
  const key = writers.map((writer) => `${writer.key}@${writerOutletIds(writer).join(".")}`).join("|");
  const found = useSWR(enabled && writers.length ? ["pm-writers", input.event.id, demo, key] : null, () => findWriterPeople(writers, demo), exploreAuxSwrOptions);
  return {
    writers,
    people: found.data ?? EMPTY_PEOPLE,
    loading: enabled && writers.length > 0 && found.isLoading,
    /** The lookup is done (or there is nothing to look up) */
    settled: !enabled || writers.length === 0 || found.data !== undefined || Boolean(found.error),
  };
}

const EMPTY_PEOPLE: ReadonlyMap<string, WriterPerson> = new Map();

/** The ties of the writers that are in the model (their neighbourhood), for "Wie zit erachter?". */
export function useWriterTies(people: ReadonlyMap<string, WriterPerson>, enabled = true) {
  const { exploration } = useExplore();
  const demo = exploration.input.event.isDemo;
  const ids = useMemo(() => Array.from(new Set(Array.from(people.values()).map((person) => person.personId))).sort((a, b) => a - b).slice(0, MAX_TIES), [people]);
  const found = useSWR(
    enabled && ids.length ? ["pm-writer-ties", demo, ids.join(",")] : null,
    async () => {
      const hoods = new Map<number, PmNeighborhood | null>();
      await Promise.all(ids.map(async (id) => hoods.set(id, await pmNeighborhood(id, { demo, limit: 60 }).catch(() => null))));
      return hoods;
    },
    exploreAuxSwrOptions,
  );
  return { hoods: found.data ?? EMPTY_HOODS, loading: enabled && ids.length > 0 && found.isLoading };
}

const EMPTY_HOODS: ReadonlyMap<number, PmNeighborhood | null> = new Map();
