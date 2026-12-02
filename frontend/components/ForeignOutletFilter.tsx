"use client";

import { Check, X } from "lucide-react";

import { Favicon } from "./explore/ui/primitives";
import { outletList } from "@/lib/foreign-outlets";

const PILL =
  "inline-flex min-h-[40px] items-center gap-1.5 rounded-full border px-3.5 text-sm font-semibold transition-colors";

/** Buitenlandse blik (Story 9.8): one pill per foreign outlet; on = only the news it writes about too. */
export function ForeignOutletFilter({
  outlets,
  chosen,
  onChange,
}: {
  outlets: string[];
  chosen: string[];
  onChange: (names: string[]) => void;
}) {
  if (outlets.length === 0) return null;
  const toggle = (name: string) =>
    onChange(chosen.includes(name) ? chosen.filter((n) => n !== name) : [...chosen, name]);
  return (
    <>
      {outlets.map((name) => {
        const on = chosen.includes(name);
        return (
          <button
            key={name}
            type="button"
            aria-pressed={on}
            onClick={() => toggle(name)}
            className={`${PILL} ${on ? "border-ink-900 bg-ink-900 text-white" : "border-paper-300 bg-paper-50 text-ink-800 hover:bg-paper-200"}`}
          >
            {on ? <Check size={14} strokeWidth={3} aria-hidden="true" /> : <Favicon name={name} size={16} />}
            Alleen met {name}
          </button>
        );
      })}
    </>
  );
}

/** Above the feed while the choice is on: what the page holds, and the way back to everything. */
export function ForeignOutletChip({ chosen, onClear }: { chosen: string[]; onClear: () => void }) {
  if (chosen.length === 0) return null;
  return (
    <div className="flex justify-center">
      <button
        type="button"
        onClick={onClear}
        className={`${PILL} border-ink-900 bg-paper-50 text-ink-900 hover:bg-paper-200`}
        aria-label={`Toon weer al het nieuws, niet alleen dat van ${outletList(chosen)}`}
      >
        Nieuws waar ook {outletList(chosen)} over schrijft
        <X size={15} aria-hidden="true" />
      </button>
    </div>
  );
}
