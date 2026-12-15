"use client";

import { useId, useMemo, useState } from "react";
import Link from "next/link";

import { sourceChain, type ChainStep } from "@/lib/explore/chain";
import type { ExploreInput } from "@/lib/explore/types";

import { useExplore } from "../ExploreContext";
import { Favicon, SubHeading } from "../ui/primitives";
import { ScrollRow } from "../ui/ScrollRow";
import { clock, dayLabel } from "./TijdlijnTab";

/** What a step rests on, in the reader's words */
const EVIDENCE: Record<ChainStep["evidence"], string> = {
  "staat er": "Staat in het artikel",
  gemeten: "Gemeten",
  afgeleid: "Afgeleid uit de tijden",
};

/**
 * Van bron tot krant (Story 14.59): on top of the Tijdlijn, the steps from the origin of this news
 * to every outlet. A tap shows what the step rests on: the sentence with its outlet, or what was
 * measured. A step that only the times point to has a dashed edge.
 */
export function ChainStrip() {
  const { exploration } = useExplore();
  const { input } = exploration;
  const steps = useMemo(() => sourceChain(input), [input]);
  const [open, setOpen] = useState<string | null>(null);
  const headingId = useId();
  if (!steps.length) return null;
  const chosen = steps.find((step) => step.key === open) ?? null;

  return (
    <section id="van-bron-tot-krant" aria-labelledby={headingId} className="scroll-mt-28 rounded-2xl border border-paper-300 bg-paper-50 pb-3 pt-3">
      <SubHeading className="px-4">
        <span id={headingId}>Van bron tot krant</span>
      </SubHeading>
      <ScrollRow fade="paper-50" className="mt-2 px-4">
        <ol className="flex gap-2">
          {steps.map((step, i) => (
            <li key={step.key} className="flex shrink-0 items-stretch gap-2">
              {i > 0 ? (
                <span aria-hidden="true" className="self-center text-ink-300">
                  →
                </span>
              ) : null}
              <button
                type="button"
                aria-pressed={open === step.key}
                onClick={() => setOpen(open === step.key ? null : step.key)}
                className={`flex w-40 flex-col items-start gap-1 rounded-xl border px-3 py-2 text-left transition-colors ${
                  step.evidence === "afgeleid" ? "border-dashed" : ""
                } ${open === step.key ? "border-ink-900 bg-paper-100" : "border-paper-300 bg-white hover:bg-paper-100"}`}
              >
                <span className="text-xs text-ink-500">{when(step)}</span>
                <span className="text-sm font-semibold leading-5 text-ink-900 line-clamp-3">{step.title}</span>
                <Outlets input={input} keys={step.outletKeys} />
              </button>
            </li>
          ))}
        </ol>
      </ScrollRow>
      {chosen ? <StepDetail input={input} step={chosen} /> : null}
    </section>
  );
}

function when(step: ChainStep): string {
  if (step.t === null || Number.isNaN(step.t)) return step.kind === "oorsprong" ? "De oorsprong" : "Eerder";
  return `${dayLabel(step.t)} ${clock.format(new Date(step.t))}`;
}

function Outlets({ input, keys }: { input: ExploreInput; keys: string[] }) {
  if (!keys.length) return null;
  const shown = keys.slice(0, 6);
  return (
    <span className="mt-auto flex flex-wrap items-center gap-1 pt-1">
      {shown.map((key) => {
        const outlet = input.outlets.find((item) => item.key === key);
        return outlet ? <Favicon key={key} name={outlet.name} domain={outlet.domain} size={16} /> : null;
      })}
      {keys.length > shown.length ? <span className="text-xs text-ink-500">+{keys.length - shown.length}</span> : null}
    </span>
  );
}

function StepDetail({ input, step }: { input: ExploreInput; step: ChainStep }) {
  const names = step.outletKeys.map((key) => input.outlets.find((outlet) => outlet.key === key)?.name ?? key);
  return (
    <div className="mx-4 mt-3 space-y-2 rounded-xl border border-paper-300 bg-white px-3 py-2 text-sm text-ink-800">
      <p>{step.note}</p>
      {step.quotes.map((quote, i) => (
        <blockquote key={i} className="border-l-2 border-paper-300 pl-2 text-ink-700">
          “{quote.sentence}”{quote.outletName ? <span className="text-ink-500"> — {quote.outletName}</span> : null}
        </blockquote>
      ))}
      {names.length ? <p className="text-xs text-ink-500">Bij deze stap: {names.join(", ")}</p> : null}
      {step.outside?.length ? <p className="text-xs text-ink-500">Niet in dit nieuws: {step.outside.join(", ")}</p> : null}
      {step.eventId ? (
        <Link href={`/event/${encodeURIComponent(step.slug ?? String(step.eventId))}`} className="text-xs font-semibold text-ink-700 underline">
          Naar dat nieuwsitem
        </Link>
      ) : null}
      <p className="text-xs text-ink-500">{EVIDENCE[step.evidence]}</p>
    </div>
  );
}
