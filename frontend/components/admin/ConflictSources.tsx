"use client";

import { useState } from "react";
import useSWR from "swr";

import { checkConflictSources, getConflictSources } from "@/lib/api";
import { countryName } from "@/lib/conflicts/data";

import { AdminCard, BUTTON_SECONDARY } from "./ui";

const day = new Intl.DateTimeFormat("nl-NL", { day: "numeric", month: "long", timeZone: "Europe/Amsterdam" });
const number = new Intl.NumberFormat("nl-NL");
const month = new Intl.DateTimeFormat("nl-NL", { month: "long", year: "numeric", timeZone: "UTC" });

function when(stamp: string | null): string {
  return stamp ? day.format(new Date(stamp)) : "nog niet";
}

/**
 * Conflicten (Story 14.61): what the weekly check found. A row of Wikipedia's list the register
 * does not know, a conflict that left it, and UCDP violence no label counts: each is a line in
 * backend/app/data/conflicts.yaml to decide by hand. The class changes are taken over by themselves.
 */
export function ConflictSources() {
  const { data, error, mutate } = useSWR("conflict-sources", getConflictSources, { revalidateOnFocus: false });
  const [busy, setBusy] = useState(false);
  if (error || !data) return null;
  const { list, ucdp } = data;
  const open = list.new.length + list.gone.length + ucdp.unmapped.length;
  return (
    <AdminCard
      id="conflict-sources"
      title="Conflicten: Wikipedia en UCDP"
      subtitle={`Lijst gelezen ${when(list.checked_at)}, UCDP ${when(ucdp.checked_at)}${ucdp.until ? ` (doden tot en met ${month.format(new Date(`${ucdp.until}-15T12:00:00Z`))})` : ""}`}
    >
      {list.class.length ? (
        <div>
          <h3 className="text-sm font-semibold text-ink-900">Andere klasse (overgenomen)</h3>
          <ul className="mt-1 space-y-0.5 text-sm text-ink-700">
            {list.class.map((c) => (
              <li key={c.id}>
                {c.label}: klasse {c.was} → {c.nu}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {list.new.length ? (
        <div>
          <h3 className="text-sm font-semibold text-ink-900">Nieuw op de lijst</h3>
          <ul className="mt-1 space-y-0.5 text-sm text-ink-700">
            {list.new.map((row) => (
              <li key={row.rij}>
                {row.rij} · klasse {row.klasse}
                {row.sinds ? ` · sinds ${row.sinds}` : ""}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {list.gone.length ? (
        <div>
          <h3 className="text-sm font-semibold text-ink-900">Niet meer op de lijst</h3>
          <ul className="mt-1 space-y-0.5 text-sm text-ink-700">
            {list.gone.map((c) => (
              <li key={c.id}>{c.label}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {ucdp.unmapped.length ? (
        <div>
          <h3 className="text-sm font-semibold text-ink-900">Geweld bij UCDP dat geen label telt</h3>
          <ul className="mt-1 space-y-0.5 text-sm text-ink-700">
            {ucdp.unmapped.map((u) => (
              <li key={`${u.ucdp}-${u.country}`}>
                {u.name} ({countryName(u.country)}, nr. {u.ucdp}): {number.format(u.deaths)} doden in {u.year}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {!open && !list.class.length ? <p className="text-sm text-ink-500">Het register past bij de lijst en UCDP.</p> : null}
      <button
        type="button"
        className={BUTTON_SECONDARY}
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          try {
            await checkConflictSources();
            await mutate();
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? "Bezig…" : "Nu nakijken"}
      </button>
    </AdminCard>
  );
}
