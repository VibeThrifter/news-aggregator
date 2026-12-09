"use client";

import { useId } from "react";
import useSWR from "swr";
import { ExternalLink } from "lucide-react";

import { questionsForEvent, questionsOfKinds, researchLine, type EventQuestion, type QuestionKind } from "@/lib/research";

import { useExplore } from "../ExploreContext";
import { EntityText } from "../entity/EntityText";
import { SubHeading } from "../ui/primitives";

const NONE: EventQuestion[] = [];

export const questionsKey = (eventId: number) => ["event-questions", eventId] as const;

/** The looked-up questions of this news (Story 14.53); none for a demo or while nothing was looked up. */
export function useQuestions(): EventQuestion[] {
  const { exploration, eventId } = useExplore();
  const demo = exploration.input.event.isDemo;
  const { data } = useSWR(demo ? null : questionsKey(eventId), () => questionsForEvent(eventId), { revalidateOnFocus: false });
  return data ?? NONE;
}

/**
 * "Nagezocht": what the analysis left open and the backend looked up, with what it brought. Under
 * "Wat ontbreekt?" the parties and the context, under "Klopt het?" the claims and contradictions.
 */
export function Researched({ kinds }: { kinds: readonly QuestionKind[] }) {
  const id = useId();
  const questions = questionsOfKinds(useQuestions(), kinds);
  if (questions.length === 0) return null;
  return (
    <section className="rounded-2xl border border-paper-300 bg-paper-50 px-4" aria-labelledby={id}>
      <SubHeading className="py-3">
        <span id={id}>Nagezocht</span>
      </SubHeading>
      <ul className="divide-y divide-paper-200 border-t border-paper-200">
        {questions.map((question) => (
          <li key={question.id} className="space-y-1 py-2.5">
            <p className="text-sm font-semibold leading-snug text-ink-900">
              <EntityText text={question.question} />
            </p>
            <p className="text-xs leading-relaxed text-ink-600">{researchLine(question)}</p>
            {question.found.length ? (
              <ul className="space-y-1 pt-0.5">
                {question.found
                  .filter((find) => find?.url)
                  .map((find) => (
                    <li key={find.url}>
                      <a href={find.url} target="_blank" rel="noopener noreferrer" className="group flex min-h-[36px] items-start gap-2 py-1">
                        <span className="min-w-0 flex-1">
                          <span className="block text-sm leading-5 text-ink-900 group-hover:underline">{find.title || find.url}</span>
                          {find.source ? <span className="block text-xs leading-4 text-ink-500">{find.source}</span> : null}
                        </span>
                        <ExternalLink size={14} className="mt-1 shrink-0 text-ink-400" aria-hidden="true" />
                      </a>
                    </li>
                  ))}
              </ul>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
