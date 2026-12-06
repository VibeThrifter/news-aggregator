"use client";

import { verbLines, verbWord } from "@/lib/explore/texts";

import { useExplore } from "../ExploreContext";
import { Favicon, SubHeading } from "../ui/primitives";

/**
 * "Hoe gebracht?": the word an outlet brings a statement with. "Eist", "beweert" or "erkent" says
 * more than "zegt"; next to it how the other outlets bring the same voice (read from the texts,
 * no AI; Story 14.49).
 */
export function VerbsCard() {
  const { exploration } = useExplore();
  const lines = verbLines(exploration.input);
  if (lines.length === 0) return null;
  return (
    <section className="mt-3 rounded-2xl border border-paper-300 bg-paper-50 px-4 py-3" aria-labelledby="verbs-title">
      <SubHeading>
        <span id="verbs-title">Zegt, eist of beweert?</span>
      </SubHeading>
      <ul className="mt-1 divide-y divide-paper-200">
        {lines.slice(0, 10).map((line) => (
          <li key={line.name} className="space-y-1.5 py-2.5 text-sm">
            <p className="font-semibold text-ink-900">{line.name}</p>
            <p className="flex flex-wrap gap-1.5">
              {line.outlets.map(({ outlet, verb, coloured }) => (
                <span
                  key={outlet.key}
                  title={outlet.name}
                  className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs ${
                    coloured ? "bg-orange-100 font-semibold text-orange-900" : "bg-paper-200 text-ink-700"
                  }`}
                >
                  <Favicon name={outlet.name} domain={outlet.domain} size={14} />
                  {verbWord(verb)}
                </span>
              ))}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}
