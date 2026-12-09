"use client";

import { useMemo } from "react";

import { mainPeriods, spanLabel, type AtlasPoint } from "@/lib/atlas/data";

interface Props {
  points: AtlasPoint[];
  selected: number | null;
  range: [number, number] | null;
  onRange: (range: [number, number] | null) => void;
}

/**
 * Items per day, the periods with news side by side (the gaps between them are left out and
 * marked), the chosen topic in blue over it. A tap on a period chooses it.
 */
export function TimeBar({ points, selected, range, onRange }: Props) {
  const spans = useMemo(() => mainPeriods(points.map((point) => point.day)), [points]);
  const perDay = useMemo(() => {
    const all = new Map<number, number>();
    const topic = new Map<number, number>();
    for (const point of points) {
      all.set(point.day, (all.get(point.day) ?? 0) + 1);
      if (selected !== null && point.topic === selected) topic.set(point.day, (topic.get(point.day) ?? 0) + 1);
    }
    return { all, topic };
  }, [points, selected]);
  const max = Math.max(1, ...perDay.all.values());
  const topicMax = Math.max(1, ...perDay.topic.values());

  if (!spans.length) return null;
  const isActive = (span: { from: number; to: number }) => range !== null && range[0] === span.from && range[1] === span.to;

  return (
    <div className="mt-3">
      <div className="flex h-16 items-end gap-1.5" role="group" aria-label="Periodes met nieuws">
        {spans.map((span) => {
          const days = [...perDay.all.keys()].filter((day) => day >= span.from && day <= span.to).sort((a, b) => a - b);
          const faded = range !== null && !isActive(span);
          const hasTopic = selected !== null && days.some((day) => perDay.topic.has(day));
          return (
            <button
              key={span.from}
              type="button"
              onClick={() => onRange(isActive(span) ? null : [span.from, span.to])}
              title={`${spanLabel(span.from, span.to)}: ${span.count} nieuwsitems`}
              aria-label={`${spanLabel(span.from, span.to)}, ${span.count} nieuwsitems`}
              aria-pressed={isActive(span)}
              className={`flex h-full items-end gap-px rounded-md border px-1 pt-1 transition-colors ${
                isActive(span) ? "border-ink-900 bg-paper-200" : "border-transparent hover:bg-paper-200"
              } ${faded ? "opacity-40" : ""}`}
              style={{ flexGrow: days.length, flexBasis: 0, minWidth: 18 }}
            >
              {days.map((day) => (
                <span key={day} className="relative flex h-full flex-1 items-end">
                  <span
                    className="block w-full rounded-t-sm bg-ink-200"
                    style={{ height: `${Math.max(4, ((perDay.all.get(day) ?? 0) / max) * 100)}%` }}
                  />
                  {hasTopic && perDay.topic.has(day) ? (
                    <span
                      className="absolute bottom-0 left-0 block w-full rounded-t-sm bg-accent-blue"
                      style={{ height: `${Math.max(8, ((perDay.topic.get(day) ?? 0) / topicMax) * 70)}%` }}
                    />
                  ) : null}
                </span>
              ))}
            </button>
          );
        })}
      </div>
      <div className="mt-1 flex items-center justify-between gap-3 text-xs text-ink-500">
        <span>
          {range ? spanLabel(range[0], range[1]) : spanLabel(spans[0].from, spans[spans.length - 1].to)}
          {spans.length > 1 && !range ? ` · ${spans.length} periodes` : ""}
        </span>
        {range ? (
          <button type="button" onClick={() => onRange(null)} className="font-semibold text-ink-800 underline-offset-2 hover:underline">
            Hele periode
          </button>
        ) : null}
      </div>
    </div>
  );
}
