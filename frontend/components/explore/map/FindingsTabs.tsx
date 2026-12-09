"use client";

import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { Network } from "lucide-react";

import { storyThread } from "@/lib/explore/chronology";
import { useFocusStore } from "@/lib/explore/focus";
import { TABS } from "@/lib/explore/labels";
import { OWN_KINDS, OWN_KINDS_BY_TAB } from "@/lib/explore/own";
import { postsOf } from "@/lib/explore/posts";
import { useExploreStore } from "@/lib/explore/store";
import type { Finding, TabId } from "@/lib/explore/types";
import { questionsOfKinds } from "@/lib/research";

import { useExplore } from "../ExploreContext";
import { BiasRequestPanel, useBiasRequest } from "./BiasRequest";
import { FindingRow } from "./FindingRow";
import { numberLines, verbLines } from "@/lib/explore/texts";
import { OntbreektTab } from "./OntbreektTab";
import { Researched, useQuestions } from "./Researched";
import { useResearch } from "./ResearchPanel";
import { VerbsCard } from "./VerbsCard";
import { OthersSection, useSharedGroups } from "./Others";
import { OwnAdd } from "./OwnForm";
import { StemmenTab } from "./StemmenTab";
import { TijdlijnTab } from "./TijdlijnTab";
import { VragenTab } from "./VragenTab";
import { ScrollRow } from "../ui/ScrollRow";
import { OwnVoiceCard, useHearingCount, useOwnVoiceCount } from "../sources/Standards";

const NONE: never[] = [];

/** Nagezocht under "Klopt het?" (Story 14.53): the claims and contradictions that were looked up */
const KLOPT_RESEARCHED = ["bewering", "tegenspraak"] as const;
const ONTBREEKT_RESEARCHED = ["stem", "context"] as const;

const ROW_ORDER: Partial<Record<TabId, Finding["type"][]>> = {
  klopt: ["claim", "statistic", "fallacy", "contradiction"],
  ontbreekt: ["gap", "science"],
  gebracht: ["frame", "tone", "bias"],
  invalshoeken: ["perspective"],
};

/**
 * The questions under the picture: one tab per question, the findings as rows, and under them
 * what you add yourself.
 */
export function FindingsTabs() {
  const { exploration, numbers, eventId } = useExplore();
  const { input, byTab, speakers } = exploration;
  // What others shared can be the only thing in a tab
  const { groups: others } = useSharedGroups();
  // Coloured sentences on request (Story 10.7): the button, or that it runs, can be all there is
  const bias = useBiasRequest();
  // Nagezocht (Story 14.53): what was looked up, or the button "Zoek verder", can be all there is
  const questions = useQuestions();
  const research = useResearch();
  // Journalistieke maatstaven (Story 14.44): wederhoor under "Wie praat?", opinion under "Hoe gebracht?"
  const hearings = useHearingCount();
  const ownVoice = useOwnVoiceCount();
  const chosen = useExploreStore((state) => state.prefs.findingsTab);
  const setPref = useExploreStore((state) => state.setPref);
  // A popover asks for the form of a tab that may still be empty: that tab stays while it is chosen
  const composing = useFocusStore((state) => (state.compose ? OWN_KINDS[state.compose.kind].tab : null));
  const [forced, setForced] = useState<TabId | null>(null);
  useEffect(() => {
    if (composing) setForced(composing);
  }, [composing]);
  const bar = useRef<HTMLDivElement | null>(null);

  const counts = useMemo(() => {
    const thread = storyThread(input);
    const dutch = input.outlets.filter((outlet) => !outlet.isInternational).length;
    const of = (tab: TabId) => byTab.get(tab)?.length ?? 0;
    const map = new Map<TabId, number>([
      ["invalshoeken", dutch >= 2 ? of("invalshoeken") : 0],
      ["klopt", of("klopt") + questionsOfKinds(questions, KLOPT_RESEARCHED).length],
      // Who speaks, the texts more outlets bring and the sources you added
      [
        "stemmen",
        new Set(speakers.speakers.map((speaker) => speaker.slug)).size +
          (byTab.get("stemmen") ?? []).filter((f) => f.body.type === "copy" || (f.body.type === "own" && f.body.entry.kind === "source")).length +
          hearings +
          // Who wrote about it on X or Bluesky (Story 14.50)
          postsOf(input).length,
      ],
      ["ontbreekt", of("ontbreekt") + numberLines(input).length + questionsOfKinds(questions, ONTBREEKT_RESEARCHED).length],
      ["vragen", of("vragen")],
      ["gebracht", (byTab.get("gebracht") ?? []).filter((finding) => finding.type !== "tone" || finding.outletKeys.length > 0).length + ownVoice + verbLines(input).length],
      [
        "tijdlijn",
        thread.earlier.length +
          thread.alongside.length +
          thread.later.length +
          (byTab.get("tijdlijn") ?? []).filter((f) => f.type !== "first").length +
          // Talk shows that discussed it (Story 14.46)
          input.articles.filter((article) => article.talkshow).length,
      ],
    ]);
    // No speakers, but how an outlet sources the news
    if ((map.get("stemmen") ?? 0) === 0 && (byTab.get("stemmen") ?? []).some((finding) => finding.body.type === "voices" && finding.body.sourcingPattern)) {
      map.set("stemmen", 1);
    }
    return map;
  }, [byTab, input, speakers, hearings, ownVoice, questions]);

  const visible = TABS.filter(
    (tab) =>
      (counts.get(tab.id) ?? 0) > 0 ||
      tab.id === composing ||
      (tab.id === forced && chosen === forced) ||
      (tab.id === "gebracht" && bias.show) ||
      (tab.id === "ontbreekt" && research.show) ||
      others.some((group) => OWN_KINDS[group.lead.kind].tab === tab.id),
  );
  const current = visible.find((tab) => tab.id === chosen)?.id ?? visible[0]?.id ?? null;

  // Keep the chosen tab in view in the scrollable bar (without moving the page)
  useEffect(() => {
    const strip = bar.current;
    const button = strip?.querySelector<HTMLElement>(`[data-tab="${current}"]`);
    if (strip && button) strip.scrollTo({ left: Math.max(0, button.offsetLeft - 16), behavior: "smooth" });
  }, [current]);

  if (!current) return null;
  // "Wie zit erachter?" stands after "Wie praat?" (after the last question without it)
  const speakersAt = visible.findIndex((tab) => tab.id === "stemmen");
  const behindAfter = speakersAt >= 0 ? speakersAt : visible.length - 1;

  const rows = (tab: TabId) => {
    const list = byTab.get(tab) ?? [];
    const order = ROW_ORDER[tab] ?? [];
    const analysis = list
      .filter((finding) => finding.type !== "own")
      .sort(
        (a, b) =>
          order.indexOf(a.type) - order.indexOf(b.type) ||
          (numbers.get(a.id) ?? Number.MAX_SAFE_INTEGER) - (numbers.get(b.id) ?? Number.MAX_SAFE_INTEGER) ||
          a.order - b.order,
      );
    // What you added comes last, in the order you added it
    return [...analysis, ...list.filter((finding) => finding.type === "own").sort((a, b) => a.order - b.order)];
  };

  return (
    <section aria-label="Bevindingen" className="space-y-2">
      <div className="sticky top-0 z-20 -mx-4 bg-paper-100/95 px-4 py-2 backdrop-blur sm:mx-0 sm:px-0">
        <ScrollRow ref={bar} role="tablist" aria-label="Vragen" className="-mx-1 gap-1.5 px-1">
          {visible.map((tab, i) => (
            <Fragment key={tab.id}>
              <button
                data-tab={tab.id}
                type="button"
                role="tab"
                aria-selected={tab.id === current}
                onClick={() => setPref("findingsTab", tab.id)}
                className={`flex min-h-[40px] shrink-0 items-center gap-1.5 rounded-full border px-3.5 text-sm font-semibold transition-colors ${
                  tab.id === current ? "border-ink-900 bg-ink-900 text-white" : "border-paper-300 bg-paper-50 text-ink-700 hover:bg-paper-100"
                }`}
              >
                <span aria-hidden="true" className="h-2 w-2 rounded-full" style={{ backgroundColor: tab.color }} />
                {tab.label}
                <span className={`text-xs ${tab.id === current ? "text-white/70" : "text-ink-400"}`}>{counts.get(tab.id)}</span>
              </button>
              {i === behindAfter ? (
                // Next to "Wie praat?", for every news item: all its people and organisations in the
                // network (the block "Wie zit erachter?" below is gone when nobody is behind an outlet)
                <Link
                  href={`/event/${encodeURIComponent(input.event.slug ?? String(eventId))}/netwerk`}
                  className="flex min-h-[40px] shrink-0 items-center gap-1.5 rounded-full border border-paper-300 bg-paper-50 px-3.5 text-sm font-semibold text-ink-700 transition-colors hover:bg-paper-100"
                >
                  <Network size={15} aria-hidden="true" />
                  Wie zit erachter?
                </Link>
              ) : null}
            </Fragment>
          ))}
        </ScrollRow>
      </div>

      <div role="tabpanel" aria-label={TABS.find((tab) => tab.id === current)?.label}>
        {current === "stemmen" ? (
          <StemmenTab />
        ) : current === "tijdlijn" ? (
          <TijdlijnTab />
        ) : current === "ontbreekt" ? (
          <OntbreektTab rows={rows("ontbreekt")} />
        ) : current === "vragen" ? (
          <VragenTab rows={rows("vragen")} />
        ) : (
          <ul className="divide-y divide-paper-200">
            {rows(current)
              .filter((finding) => !(finding.type === "tone" && finding.outletKeys.length === 0))
              .map((finding) => (
                <FindingRow key={finding.id} finding={finding} />
              ))}
          </ul>
        )}
        {current === "klopt" ? <Researched kinds={KLOPT_RESEARCHED} /> : null}
        {current === "gebracht" ? <VerbsCard /> : null}
        {current === "gebracht" ? <OwnVoiceCard /> : null}
        {current === "gebracht" && bias.show ? <BiasRequestPanel state={bias} /> : null}
        <OwnAdd key={current} kinds={OWN_KINDS_BY_TAB[current] ?? NONE} />
        <OthersSection key={`others-${current}`} tab={current} />
      </div>
    </section>
  );
}
