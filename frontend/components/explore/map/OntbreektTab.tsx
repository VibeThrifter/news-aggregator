"use client";

import { useId, type ReactNode } from "react";

import { isContextGap } from "@/lib/explore/missing";
import { ownEntryOf } from "@/lib/explore/own";
import type { Finding } from "@/lib/explore/types";
import { questionsOfKinds, type QuestionKind } from "@/lib/research";

import { EntityText } from "../entity/EntityText";
import { numberLines, outletByName, type CoverageDetail } from "@/lib/explore/texts";

import { useExplore } from "../ExploreContext";
import { Favicon, SubHeading } from "../ui/primitives";
import { FindingActions, FindingRow } from "./FindingRow";
import { useFocusRing } from "./Markers";
import { Researched, useQuestions } from "./Researched";
import { ResearchPanel, useResearch } from "./ResearchPanel";

/** A white card, like the cards under "Wie praat?" */
const CARD = "rounded-2xl border border-paper-300 bg-paper-50 px-4";

const RESEARCHED_KINDS: readonly QuestionKind[] = ["stem", "context"];

/**
 * "Wat ontbreekt?": who does not get the word (the empty balloons of the picture, also the ones
 * you added), the context that is missing, and the debate the news leaves out. Each in its own
 * card; `rows` in display order.
 */
export function OntbreektTab({ rows }: { rows: Finding[] }) {
  const voices = rows.filter((finding) => (finding.body.type === "gap" && !isContextGap(finding.body.gap)) || ownEntryOf(finding)?.kind === "gap");
  const context = rows.filter((finding) => finding.body.type === "gap" && isContextGap(finding.body.gap));
  const science = rows.find((finding) => finding.body.type === "science");
  const { exploration } = useExplore();
  const numbers = numberLines(exploration.input);
  // Nagezocht (Story 14.53): the parties and the context that were looked up, and the button for a next round
  const looked = questionsOfKinds(useQuestions(), RESEARCHED_KINDS).length;
  const research = useResearch();
  if (voices.length === 0 && context.length === 0 && !science && numbers.length === 0 && looked === 0 && !research.show) return null;
  return (
    <div className="space-y-3">
      <Group title="Wie komt niet aan het woord?" findings={voices} />
      <Group title="Welke context ontbreekt?" findings={context} />
      {science ? <DebateCard finding={science} /> : null}
      <NumbersCard lines={numbers} />
      <Researched kinds={RESEARCHED_KINDS} />
      {research.show ? <ResearchPanel state={research} /> : null}
    </div>
  );
}

/** Numbers some outlets give and others, with a full text, do not (read from the texts, no AI). */
function NumbersCard({ lines }: { lines: CoverageDetail[] }) {
  const id = useId();
  const { exploration } = useExplore();
  if (lines.length === 0) return null;
  const icons = (names: string[]) =>
    names.map((name) => {
      const outlet = outletByName(exploration.input.outlets, name);
      return <Favicon key={name} name={name} domain={outlet?.domain ?? null} size={16} />;
    });
  return (
    <section className={CARD} aria-labelledby={id}>
      <SubHeading className="py-3">
        <span id={id}>Welk cijfer noemt wie?</span>
      </SubHeading>
      <ul className="divide-y divide-paper-200 border-t border-paper-200">
        {lines.map((line) => (
          <li key={line.label} className="space-y-1.5 py-2.5 text-sm">
            <p className="font-semibold text-ink-900">{line.label}</p>
            <p className="flex flex-wrap items-center gap-1.5 text-xs text-ink-600" title={line.outlets.join(", ")}>
              <span className="w-10 shrink-0">wel</span>
              {icons(line.outlets)}
            </p>
            <p className="flex flex-wrap items-center gap-1.5 text-xs text-ink-600" title={line.without.join(", ")}>
              <span className="w-10 shrink-0">niet</span>
              {icons(line.without)}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Group({ title, findings }: { title: string; findings: Finding[] }) {
  const id = useId();
  if (findings.length === 0) return null;
  return (
    <section className={CARD} aria-labelledby={id}>
      <SubHeading className="py-3">
        <span id={id}>{title}</span>
      </SubHeading>
      <ul className="divide-y divide-paper-200 border-t border-paper-200">
        {findings.map((finding) => (
          <FindingRow key={finding.id} finding={finding} />
        ))}
      </ul>
    </section>
  );
}

function Part({ label, children }: { label: string; children: ReactNode }) {
  if (!children) return null;
  return (
    <div className="space-y-0.5 py-2.5">
      <p className="text-sm font-semibold text-ink-900">{label}</p>
      <div className="text-sm leading-relaxed text-ink-700">{typeof children === "string" ? <EntityText text={children} /> : children}</div>
    </div>
  );
}

/** The scientific debate (`scientific_plurality`): how the news brings it and what the discussion is about. */
function DebateCard({ finding }: { finding: Finding }) {
  const id = useId();
  const { ref, ringing } = useFocusRing<HTMLElement>("finding", finding.id);
  if (finding.body.type !== "science") return null;
  const plurality = finding.body.plurality;
  const debates = (plurality.known_debates ?? []).filter((item) => item?.trim());
  return (
    <section
      ref={ref}
      id={`finding-${finding.id}`}
      aria-labelledby={id}
      className={`${CARD} scroll-mt-28 transition-shadow ${ringing ? "ring-4 ring-amber-300 ring-offset-2" : ""}`}
    >
      <div className="space-y-1 py-3">
        <SubHeading>
          <span id={id}>Welk debat ontbreekt?</span>
        </SubHeading>
        <p className="text-sm leading-relaxed text-ink-600">
          <EntityText text={plurality.topic} />
        </p>
      </div>
      <div className="divide-y divide-paper-200 border-t border-paper-200">
        <Part label="Zo gebracht">{plurality.presented_view}</Part>
        <Part label="Waarover discussie is">
          {debates.length ? (
            <ul className="list-disc space-y-1 pl-5">
              {debates.map((item) => (
                <li key={item}>
                  <EntityText text={item} />
                </li>
              ))}
            </ul>
          ) : null}
        </Part>
        <Part label="Andere visies">{plurality.notable_dissenters}</Part>
        <Part label="Oordeel">{plurality.assessment}</Part>
        <div className="py-3">
          <FindingActions finding={finding} />
        </div>
      </div>
    </section>
  );
}
