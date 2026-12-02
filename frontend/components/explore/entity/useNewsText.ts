"use client";

import { useMemo } from "react";

import { newsText, type WikiContext } from "@/lib/explore/wikipedia";

import { useExplore } from "../ExploreContext";

/**
 * What this news says (title, headlines, gists, analysis), plus what else the app knows about the
 * name (its role or description in the propaganda model): the context a Wikipedia page must fit.
 */
export function useNewsText(...about: Array<string | null | undefined>): WikiContext {
  const { exploration } = useExplore();
  const news = useMemo(() => newsText(exploration.input), [exploration.input]);
  return { about: about.filter(Boolean).join("\n"), news };
}
