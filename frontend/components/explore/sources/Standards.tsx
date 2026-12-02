"use client";

import { useMemo, useState } from "react";

import {
  LEIDRAAD_NAME,
  LEIDRAAD_URL,
  RULES,
  hearingGroups,
  ownVoiceLines,
  reactionWords,
  standardsByArticle,
  standardsMarks,
  type StandardsKind,
  type StandardsMark,
} from "@/lib/explore/standards";
import type { ArticleStandards } from "@/lib/types";

import { useExplore } from "../ExploreContext";
import { Favicon, SubHeading } from "../ui/primitives";

/** A white card, like the others under "Wie praat?" */
const CARD = "rounded-2xl border border-paper-300 bg-paper-50 px-4";

/** The standards of this news item's analysis (Story 14.44), by article id and as a list. */
export function useStandards(): { byArticle: Map<number, ArticleStandards>; all: ArticleStandards[] } {
  const { exploration } = useExplore();
  const insight = exploration.input.insight;
  return useMemo(() => {
    const byArticle = standardsByArticle(insight);
    return { byArticle, all: [...byArticle.values()] };
  }, [insight]);
}

/** The rule of the Leidraad, word for word, and that AI found it. */
function RuleNote({ kind }: { kind: StandardsKind }) {
  const rule = RULES[kind];
  return (
    <span className="block text-xs leading-4 text-ink-500">
      <a href={LEIDRAAD_URL} target="_blank" rel="noopener noreferrer" className="underline-offset-2 hover:text-ink-800 hover:underline" title={LEIDRAAD_NAME}>
        Leidraad {rule.code} ↗
      </a>
      : “{rule.text}” Door AI gevonden.
    </span>
  );
}

/** A sentence of the article, as a quote (a line before it: the sentence may hold quotes itself). */
function Quote({ children, tone = "text-ink-800" }: { children: string; tone?: string }) {
  return <span className={`block border-l-2 border-paper-300 pl-2 italic ${tone}`}>{children}</span>;
}

function MarkPill({ mark, open, onClick }: { mark: StandardsMark; open: boolean; onClick: () => void }) {
  const tone = mark.ok ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-orange-200 bg-orange-50 text-orange-800";
  return (
    <button
      type="button"
      aria-expanded={open}
      onClick={onClick}
      className={`inline-flex min-h-[28px] max-w-full items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${tone}`}
    >
      <span aria-hidden="true">{mark.ok ? "✓" : "–"}</span>
      <span className="truncate">{mark.label}</span>
    </button>
  );
}

function MarkDetail({ mark }: { mark: StandardsMark }) {
  return (
    <span className="mt-1 block space-y-1 rounded-xl bg-paper-100 px-3 py-2 text-xs leading-5">
      {mark.sentences.map((sentence) => (
        <Quote key={sentence}>{sentence}</Quote>
      ))}
      {mark.elsewhere ? (
        <span className="block space-y-1 pt-1 text-ink-700">
          <span className="block">Bij {mark.elsewhere.source || "een ander medium"} reageert {mark.elsewhere.wie} wel, op:</span>
          <Quote tone="text-ink-600">{mark.elsewhere.accusation}</Quote>
          <Quote>{mark.elsewhere.sentence}</Quote>
        </span>
      ) : null}
      <RuleNote kind={mark.kind} />
    </span>
  );
}

/**
 * Under an article in "Alle bronnen en artikelen": what its text shows against the Leidraad, as
 * pills (met ✓, not met –). A tap shows the sentences it rests on and the rule.
 */
export function ArticleStandardsMarks({ articleId }: { articleId: number }) {
  const { byArticle, all } = useStandards();
  const [open, setOpen] = useState<string | null>(null);
  const entry = byArticle.get(articleId);
  if (!entry) return null;
  const marks = standardsMarks(entry, all);
  if (!marks.length) return null;
  const shown = marks.find((mark) => mark.key === open);
  return (
    <span className="mt-1 block">
      <span className="flex flex-wrap gap-1">
        {marks.map((mark) => (
          <MarkPill key={mark.key} mark={mark} open={mark.key === open} onClick={() => setOpen((value) => (value === mark.key ? null : mark.key))} />
        ))}
      </span>
      {shown ? <MarkDetail mark={shown} /> : null}
    </span>
  );
}

/** The outlet of an article in this news item (name and site). */
function useOutletOf() {
  const { exploration } = useExplore();
  const { index, input } = exploration;
  return (articleId: number, fallback: string) => {
    const article = index.article(articleId);
    const outlet = article ? input.outlets.find((candidate) => candidate.key === article.outletKey) : undefined;
    return { name: outlet?.name ?? article?.outletName ?? fallback, domain: outlet?.domain };
  };
}

/** Number of accused parties with a hearing finding (for the count of "Wie praat?"). */
export function useHearingCount(): number {
  const { all } = useStandards();
  return useMemo(() => hearingGroups(all).length, [all]);
}

/** Number of judgements in the own voice (for the count of "Hoe gebracht?"). */
export function useOwnVoiceCount(): number {
  const { all } = useStandards();
  return useMemo(() => ownVoiceLines(all).length, [all]);
}

/**
 * "Wie praat?": per accused party the articles that accuse it and whether it answers there
 * (Leidraad B.3). Articles of all outlets side by side: one gives the reaction, another not.
 */
export function HearingCard() {
  const { all } = useStandards();
  const outletOf = useOutletOf();
  const groups = useMemo(() => hearingGroups(all), [all]);
  if (!groups.length) return null;
  return (
    <section className={`${CARD} py-3`} aria-labelledby="hearing-title">
      <SubHeading>
        <span id="hearing-title">Wederhoor</span>
      </SubHeading>
      <ul className="mt-1 divide-y divide-paper-200">
        {groups.map((group) => (
          <li key={group.wie} className="space-y-1.5 py-2.5">
            <p className="text-sm font-semibold text-ink-900">{group.wie}</p>
            <ul className="space-y-1.5">
              {group.lines.map((line) => {
                const outlet = outletOf(line.articleId, line.source);
                const ok = line.reactie !== "nee";
                return (
                  <li key={`${line.articleId}-${line.zin}`} className="flex gap-2 text-sm">
                    <Favicon name={outlet.name} domain={outlet.domain} size={16} className="mt-0.5 shrink-0" />
                    <span className="min-w-0 flex-1 space-y-1">
                      <span className={`block text-xs font-semibold ${ok ? "text-emerald-800" : "text-orange-800"}`}>
                        {ok ? "✓" : "–"} {outlet.name}: {reactionWords(line.reactie)}
                        {line.door ? <span className="font-normal text-ink-500"> · verwijt van {line.door}</span> : null}
                      </span>
                      <span className="block text-xs leading-5">
                        <Quote tone="text-ink-600">{line.zin}</Quote>
                      </span>
                      {ok && line.reactieZin ? (
                        <span className="block text-xs leading-5">
                          <Quote>{line.reactieZin}</Quote>
                        </span>
                      ) : null}
                    </span>
                  </li>
                );
              })}
            </ul>
          </li>
        ))}
      </ul>
      <RuleNote kind="wederhoor" />
    </section>
  );
}

/** "Hoe gebracht?": sentences in which an outlet gives a judgement in its own voice (Leidraad C). */
export function OwnVoiceCard() {
  const { all } = useStandards();
  const outletOf = useOutletOf();
  const lines = useMemo(() => ownVoiceLines(all), [all]);
  if (!lines.length) return null;
  return (
    <section className={`${CARD} mt-3 py-3`} aria-labelledby="own-voice-title">
      <SubHeading>
        <span id="own-voice-title">Mening in eigen stem</span>
      </SubHeading>
      <ul className="mt-1 divide-y divide-paper-200">
        {lines.map((line) => {
          const outlet = outletOf(line.articleId, line.source);
          return (
            <li key={`${line.articleId}-${line.zin}`} className="flex gap-2 py-2 text-sm">
              <Favicon name={outlet.name} domain={outlet.domain} size={16} className="mt-0.5 shrink-0" />
              <span className="min-w-0 flex-1">
                <span className="text-xs font-semibold text-ink-700">
                  {outlet.name}
                  {line.oordeel ? <span className="font-normal text-ink-500"> · {line.oordeel}</span> : null}
                </span>
                <span className="mt-1 block text-xs leading-5">
                  <Quote>{line.zin}</Quote>
                </span>
              </span>
            </li>
          );
        })}
      </ul>
      <RuleNote kind="mening" />
    </section>
  );
}
