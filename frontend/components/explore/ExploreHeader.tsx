"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import { ArrowLeft, ChevronDown, ChevronUp, FolderOpen } from "lucide-react";
import useSWR from "swr";

import { ConflictBadge } from "@/components/conflicts/ConflictLabels";
import { getCategoryForEventType } from "@/lib/categories";
import { getEventConflicts } from "@/lib/conflicts/data";
import { originLine, sourceChain } from "@/lib/explore/chain";
import { newsStart, storyThread } from "@/lib/explore/chronology";
import { useFocusStore } from "@/lib/explore/focus";
import { useExploreStore } from "@/lib/explore/store";
import { formatEventTimeframe, getCountryFlag, getCountryName, outletsLine } from "@/lib/format";

import { useExplore } from "./ExploreContext";
import { EntityText } from "./entity/EntityText";
import { ShareButton } from "./ShareButton";
import { clock } from "./map/TijdlijnTab";
import { StoryStrip } from "./StoryStrip";
import { FullStory } from "./summary/FullStory";
import { Balloon } from "./ui/Balloon";
import { PILL } from "./ui/primitives";

export function ExploreHeader() {
  const { exploration, panel, dossierCount } = useExplore();
  const { input } = exploration;
  const setPref = useExploreStore((state) => state.setPref);
  const focus = useFocusStore((state) => state.focus);

  const category = getCategoryForEventType(input.event.eventType);
  // Conflicten (Story 14.61): the label of its conflict stands where the category stood
  const { data: conflicts } = useSWR(input.event.isDemo ? null : ["event-conflicts", String(input.event.id)], () => getEventConflicts([input.event.id]), {
    revalidateOnFocus: false,
  });
  const conflict = conflicts?.get(input.event.id)?.[0] ?? null;
  const dutch = input.outlets.filter((outlet) => !outlet.isInternational).map((outlet) => outlet.name);
  const foreign = input.outlets.filter((outlet) => outlet.isInternational).length;
  const thread = useMemo(() => storyThread(input), [input]);
  const sameStory = thread.earlier.length + thread.alongside.length + thread.later.length;
  // Its own story (Story 14.54): the items of the story under the title instead of the button
  const storyItems = input.story ?? [];
  const ownStory = storyItems.some((item) => item.eventId !== input.event.id);
  const first = exploration.findings.find((finding) => finding.body.type === "first");
  // Van bron tot krant (Story 14.59): the origin and who had it first, under the title
  const chainLine = useMemo(() => originLine(sourceChain(input)), [input]);
  const firstName = chainLine.first ? input.outlets.find((outlet) => outlet.key === chainLine.first?.outletKeys[0])?.name : null;
  const openChain = () => {
    setPref("findingsTab", "tijdlijn");
    window.setTimeout(() => document.getElementById("van-bron-tot-krant")?.scrollIntoView({ block: "start", behavior: "smooth" }), 50);
  };
  const countries = (input.insight?.involved_countries ?? []).filter((country) => country.iso_code);
  // From the first Dutch article: an old foreign article can make the event's own start far too early
  const startMs = newsStart(input);
  const start = Number.isNaN(startMs) ? input.event.firstSeenAt : new Date(startMs).toISOString();

  // "Lees alles" unfolds the whole summary here, downwards from the first paragraph
  const { firstParagraph, body } = input.summary;
  // The whole first paragraph stands under the title (it was cut after 320 characters, mid-sentence, in
  // four of five summaries); "Lees alles" unfolds the rest
  const hasMore = body.split(/\n\s*\n/).filter((part) => part.trim()).length > 1;
  const [readAll, setReadAll] = useState(false);
  const teaser = useRef<HTMLDivElement | null>(null);
  const story = useRef<HTMLDivElement | null>(null);
  const [teaserHeight, setTeaserHeight] = useState<number | null>(null);
  // Links to the old story sheet (?p=samenvatting) open the story here
  const storyLink = panel.panel === "samenvatting";
  const closePanel = panel.close;
  useEffect(() => {
    if (!storyLink) return;
    setReadAll(true);
    closePanel();
  }, [storyLink, closePanel]);
  const toggleStory = () => {
    if (!readAll) {
      setTeaserHeight(teaser.current?.offsetHeight ?? null);
      setReadAll(true);
      return;
    }
    setReadAll(false);
    // Back to the start of the story when its end was read far down the page
    window.requestAnimationFrame(() => {
      const top = story.current?.getBoundingClientRect().top ?? 0;
      if (top < 0) story.current?.scrollIntoView({ block: "start", behavior: "smooth" });
    });
  };

  return (
    <header className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <Link href="/" className={PILL}>
          <ArrowLeft size={16} /> Nieuws
        </Link>
        <div className="flex items-center gap-2">
          <ShareButton title={input.event.title} />
          <button type="button" onClick={() => panel.open("dossier")} className={PILL}>
            <FolderOpen size={16} /> Bewaard
            {dossierCount ? <span className="rounded-full bg-ink-900 px-1.5 text-xs text-white">{dossierCount}</span> : null}
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-500">
        {conflict ? (
          <ConflictBadge conflict={conflict} />
        ) : input.event.eventType && input.event.eventType !== "other" ? (
          <span className={`rounded-full border px-2 py-0.5 font-semibold ${category.color} ${category.bgColor} ${category.borderColor}`}>{category.label}</span>
        ) : null}
        <span>{formatEventTimeframe(start, input.event.lastUpdatedAt)}</span>
        {outletsLine(dutch, foreign) ? (
          <>
            <span aria-hidden="true">·</span>
            <span>{outletsLine(dutch, foreign)}</span>
          </>
        ) : null}
        <span aria-hidden="true">·</span>
        <span>
          {input.articles.length} {input.articles.length === 1 ? "artikel" : "artikelen"}
        </span>
      </div>

      <h1 className="font-serif text-2xl font-bold leading-tight text-ink-900 sm:text-3xl">{input.event.title}</h1>

      {chainLine.origin || (firstName && chainLine.first?.t) ? (
        <button type="button" onClick={openChain} className="block text-left text-sm text-ink-600 hover:text-ink-900">
          {chainLine.origin ? <span>Oorsprong: {chainLine.origin}</span> : null}
          {chainLine.origin && firstName ? <span aria-hidden="true"> · </span> : null}
          {firstName && chainLine.first?.t ? (
            <span>
              {chainLine.origin ? "eerst" : "Eerst"} in Nederland bij {firstName}, {clock.format(new Date(chainLine.first.t))}
            </span>
          ) : null}
          <span aria-hidden="true"> ›</span>
        </button>
      ) : null}

      {ownStory ? (
        <StoryStrip story={storyItems} currentId={input.event.id} />
      ) : sameStory ? (
        <button
          type="button"
          onClick={() => {
            setPref("findingsTab", "tijdlijn");
            if (first) focus("finding", first.id);
            else window.setTimeout(() => document.querySelector('[aria-label="Bevindingen"]')?.scrollIntoView({ block: "start" }), 50);
          }}
          className="inline-flex min-h-[36px] items-center rounded-full border border-paper-300 bg-paper-50 px-3 text-xs font-semibold text-ink-700 hover:bg-paper-100"
        >
          {sameStory} {sameStory === 1 ? "ander nieuwsitem" : "andere nieuwsitems"} over dit verhaal ›
        </button>
      ) : null}

      {firstParagraph ? (
        <div ref={story} className="scroll-mt-4">
          {readAll ? (
            <motion.section
              aria-label="Het hele verhaal"
              initial={teaserHeight !== null ? { height: teaserHeight } : false}
              animate={{ height: "auto" }}
              transition={{ duration: 0.4, ease: [0.16, 1, 0.3, 1] }}
              className="overflow-hidden"
            >
              <FullStory markdown={body} />
              <p className="mt-4 text-xs text-ink-500">Samenvatting door AI.</p>
            </motion.section>
          ) : (
            <div ref={teaser}>
              <p className="font-serif text-[17px] leading-relaxed text-ink-800">
                <EntityText text={firstParagraph} />
              </p>
            </div>
          )}
          {hasMore ? (
            <button
              type="button"
              aria-expanded={readAll}
              onClick={toggleStory}
              className="mt-1 inline-flex min-h-[40px] items-center gap-1 text-sm font-semibold text-accent-blue"
            >
              {readAll ? "Minder" : "Lees alles"}
              {readAll ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
            </button>
          ) : null}
        </div>
      ) : null}

      {countries.length ? (
        <div className="-mx-1 flex flex-wrap gap-1.5 px-1" aria-label="Landen in dit verhaal">
          {countries.map((country) => (
            <Balloon
              key={country.iso_code}
              label={getCountryName(country.iso_code)}
              placement="top"
              width={280}
              content={
                <div className="space-y-1">
                  <p className="font-semibold text-ink-900">
                    {getCountryFlag(country.iso_code)} {getCountryName(country.iso_code)}
                  </p>
                  {country.relevance ? (
                    <p className="text-sm text-ink-700">
                      <EntityText text={country.relevance} />
                    </p>
                  ) : null}
                </div>
              }
            >
              {({ ref, props }) => (
                <button
                  ref={ref}
                  {...props}
                  type="button"
                  className="inline-flex min-h-[32px] items-center gap-1 rounded-full border border-paper-300 bg-paper-50 px-2.5 text-xs font-medium text-ink-700 hover:bg-paper-100"
                >
                  <span aria-hidden="true">{getCountryFlag(country.iso_code)}</span>
                  {getCountryName(country.iso_code)}
                </button>
              )}
            </Balloon>
          ))}
        </div>
      ) : null}
    </header>
  );
}
