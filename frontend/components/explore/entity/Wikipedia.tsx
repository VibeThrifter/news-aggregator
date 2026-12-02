"use client";

import { useMemo, useState } from "react";
import useSWR from "swr";

import { getWikidataSitelink, getWikipediaSummary, searchWikipedia } from "@/lib/api";
import {
  contextWords,
  fitEvidence,
  isNamePage,
  isOneWordName,
  isSameTitle,
  isWikidataId,
  wikiSearchPageUrl,
  wikiTitleCandidates,
  type WikiCandidate,
  type WikiContext,
  type WikiSummary,
} from "@/lib/explore/wikipedia";
import { wikipediaSwrOptions } from "@/lib/swr-config";

import { Chip } from "../ui/primitives";

interface WikiResult {
  summary: WikiSummary | null;
  /** Only for disambiguation and surname pages: "Bedoel je…?" */
  candidates: WikiCandidate[];
  /** Found through the Wikidata item the propaganda model links: certainly the same one */
  linked: boolean;
}

/**
 * Find the Wikipedia page for a name: through the Wikidata item when the propaganda model knows it,
 * else the exact title (and the parts of "X (Y)") on nl, then an nl search hit with the same title,
 * then en. A page about the name itself (surname, disambiguation) gives candidates, never a summary.
 * Found by name only, the caller still checks that the page fits what the app knows (`fitEvidence`).
 */
export async function loadWikipedia(name: string, wikidata?: string | null): Promise<WikiResult> {
  if (isWikidataId(wikidata)) {
    const link = await getWikidataSitelink(wikidata).catch(() => null);
    const linked = link ? await getWikipediaSummary(link.title, link.lang).catch(() => null) : null;
    if (linked && !linked.disambiguation) return { summary: linked, candidates: [], linked: true };
  }
  const titles = wikiTitleCandidates(name);
  for (const title of titles) {
    const nl = await getWikipediaSummary(title, "nl").catch(() => null);
    if (nl && isNamePage(nl)) {
      const hits = await searchWikipedia(title, "nl").catch(() => []);
      return { summary: null, candidates: hits.filter((hit) => hit.title !== nl.title), linked: false };
    }
    if (nl) return { summary: nl, candidates: [], linked: false };
  }
  const hits = await searchWikipedia(name, "nl").catch(() => []);
  const same = hits.find((hit) => isSameTitle(hit.title, name));
  if (same) {
    const nl = await getWikipediaSummary(same.title, "nl").catch(() => null);
    if (nl && !isNamePage(nl)) return { summary: nl, candidates: [], linked: false };
  }
  const en = await getWikipediaSummary(titles[0] ?? name, "en").catch(() => null);
  if (en && !isNamePage(en)) return { summary: en, candidates: [], linked: false };
  return { summary: null, candidates: [], linked: false };
}

export function useWikipedia(name: string | null | undefined, wikidata?: string | null) {
  return useSWR(
    name ? ["wikipedia", name, wikidata ?? ""] : null,
    () => loadWikipedia(name as string, wikidata),
    wikipediaSwrOptions,
  );
}

interface WikiProps {
  name: string;
  /**
   * What the app knows about this person or organisation (its role in the propaganda model, the news
   * it is in). A page found by name is only shown when it shares words with it.
   */
  context: WikiContext;
  /** Wikidata item of the propaganda-model entity (Q…): links the page without guessing */
  wikidata?: string | null;
  /** A person: one word ("Demi") gets no page */
  person?: boolean;
  /** The triage of "Wie is dit?" calls them a private person: no page */
  privatePerson?: boolean;
}

/** No page at all: a private person, or a person named with one word (owner 2026-11-21). */
function noPage({ name, wikidata, person, privatePerson }: WikiProps): boolean {
  if (isWikidataId(wikidata)) return false;
  return Boolean(privatePerson) || (Boolean(person) && isOneWordName(name));
}

/** The page fits: linked through Wikidata, or found by name and sharing words with the context. */
function useFit(name: string, context: WikiContext, person: boolean | undefined, data: WikiResult | undefined): boolean {
  const { about, news } = context;
  const words = useMemo(() => contextWords({ about, news }, name, Boolean(person)), [about, news, name, person]);
  if (!data?.summary) return false;
  return data.linked || fitEvidence(data.summary, words, name).length > 0;
}

/** One line from Wikipedia ("Nederlands journaliste") for compact places like network tooltips. */
export function WikiDescription(props: WikiProps) {
  const { name, context, wikidata, person } = props;
  const skip = noPage(props);
  const { data } = useWikipedia(skip ? null : name, wikidata);
  const fits = useFit(name, context, person, data);
  const summary = data?.summary;
  if (!summary?.description || !fits) return null;
  return (
    <p className="text-xs text-ink-500">
      {summary.description}{" "}
      <a href={summary.url} target="_blank" rel="noopener noreferrer" className="underline" aria-label={`${summary.title} op Wikipedia`}>
        (Wikipedia)
      </a>
    </p>
  );
}

/** Wikipedia background (extract, thumbnail, attribution) that loads by itself. */
export function WikipediaBlock(props: WikiProps) {
  const { name, context, wikidata, person } = props;
  // A title the reader picked ("Bedoel je…?") or a page they asked to see anyway: shown as it is
  const [chosen, setChosen] = useState<string | null>(null);
  const [anyway, setAnyway] = useState(false);
  const skip = noPage(props) && !chosen;
  const { data, error, isLoading } = useWikipedia(skip ? null : chosen ?? name, chosen ? null : wikidata);
  const fits = useFit(name, context, person, data);

  if (skip) {
    return (
      <p className="text-sm text-ink-500">
        Geen Wikipedia-pagina gevonden.{" "}
        <a href={wikiSearchPageUrl(name)} target="_blank" rel="noopener noreferrer" className="underline">
          Zelf zoeken
        </a>
      </p>
    );
  }
  if (isLoading) {
    return <div className="h-24 animate-pulse rounded-xl bg-paper-200" aria-label="Wikipedia laden" />;
  }
  if (error) {
    return <p className="text-sm text-ink-500">Wikipedia is nu niet bereikbaar.</p>;
  }
  if (data?.summary && !(fits || chosen || anyway)) {
    const summary = data.summary;
    return (
      <div className="space-y-2">
        <p className="text-sm text-ink-600">
          Wikipedia heeft een pagina over {summary.title}
          {summary.description ? `, ${summary.description},` : ""} maar niets wijst erop dat het dezelfde is.
        </p>
        <div className="flex flex-wrap items-center gap-1.5">
          <Chip onClick={() => setAnyway(true)}>Toch tonen</Chip>
          <a href={wikiSearchPageUrl(name)} target="_blank" rel="noopener noreferrer" className="px-2 text-sm underline">
            Zelf zoeken
          </a>
        </div>
      </div>
    );
  }
  if (data?.summary) {
    const summary = data.summary;
    const how = data.linked ? "gekoppeld via Wikidata" : chosen || anyway ? "zelf gekozen" : "gevonden op naam";
    return (
      <div className="space-y-2 rounded-xl border border-paper-300 bg-paper-100 p-3">
        <div className="flex gap-3">
          {summary.thumbnail ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={summary.thumbnail} alt="" className="h-16 w-16 shrink-0 rounded-lg object-cover" loading="lazy" />
          ) : null}
          <div>
            <p className="font-semibold text-ink-900">{summary.title}</p>
            {summary.description ? <p className="text-xs text-ink-500">{summary.description}</p> : null}
          </div>
        </div>
        <p className="text-sm leading-relaxed text-ink-800">{summary.extract}</p>
        <p className="text-[11px] text-ink-500">
          Bron:{" "}
          <a href={summary.url} target="_blank" rel="noopener noreferrer" className="underline">
            Wikipedia{summary.lang !== "nl" ? ` (${summary.lang})` : ""}
          </a>{" "}
          · CC BY-SA 4.0 · {how}
        </p>
      </div>
    );
  }
  if (data?.candidates.length) {
    return (
      <div className="space-y-2">
        <p className="text-sm text-ink-600">Bedoel je…?</p>
        <div className="flex flex-wrap gap-1.5">
          {data.candidates.map((candidate) => (
            <Chip key={candidate.title} onClick={() => setChosen(candidate.title)}>
              {candidate.title}
            </Chip>
          ))}
        </div>
      </div>
    );
  }
  return (
    <p className="text-sm text-ink-500">
      Geen Wikipedia-pagina gevonden.{" "}
      <a href={wikiSearchPageUrl(name)} target="_blank" rel="noopener noreferrer" className="underline">
        Zelf zoeken
      </a>
    </p>
  );
}
