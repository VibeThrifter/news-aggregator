"use client";

import { useState } from "react";
import useSWR from "swr";

import { useAccess } from "@/lib/explore/access";
import { moderateSourceSuggestion, sourceSuggestionsAdmin, type SourceSuggestionAdmin, type SuggestionAction } from "@/lib/source-suggestions";

import { AdminCard, BUTTON_SECONDARY } from "./ui";

/** Under this many words the newest article is probably behind a paywall or only an intro. */
const READABLE_WORDS = 150;

const STATUS: Record<SourceSuggestionAdmin["status"], { label: string; className: string }> = {
  open: { label: "open", className: "border-paper-300 bg-paper-100 text-ink-700" },
  toegevoegd: { label: "toegevoegd", className: "border-emerald-200 bg-emerald-50 text-emerald-800" },
  afgewezen: { label: "afgewezen", className: "border-red-200 bg-red-50 text-red-800" },
};

/** What the backend found on the site, in one line. */
export function checkLine(item: SourceSuggestionAdmin): string {
  if (!item.checked_at) return "Nog niet gecontroleerd (de backend kijkt elke paar minuten)";
  if (!item.reachable) return item.check_note ?? "De site antwoordt niet";
  if (!item.feed_url) return "De site antwoordt, geen feed gevonden: vraagt een eigen lezer";
  const feed = `Feed met ${item.feed_items ?? 0} ${item.feed_items === 1 ? "artikel" : "artikelen"}`;
  if (item.text_words === null) return `${feed}; ${item.check_note ?? "tekst niet gelezen"}`;
  return item.text_words >= READABLE_WORDS
    ? `${feed}; tekst leesbaar (${item.text_words} woorden)`
    : `${feed}; weinig tekst (${item.text_words} woorden): betaalmuur of alleen een inleiding`;
}

/**
 * The newspapers and websites readers miss (Story 14.42), most asked first, with what the backend
 * found there. Adding a source stays a line in source_profiles.yaml; "Toegevoegd" tells the readers
 * who asked. Admin code only.
 */
export function SourceSuggestions() {
  const access = useAccess();
  const admin = access.role === "admin" && access.code;
  const { data, mutate, isLoading } = useSWR(admin ? ["source-suggestions-admin", access.code] : null, () => sourceSuggestionsAdmin(access.code as string), {
    revalidateOnFocus: false,
  });
  const [busy, setBusy] = useState<string | null>(null);
  if (!admin) return null;

  const act = async (domain: string, action: SuggestionAction) => {
    setBusy(domain);
    try {
      await moderateSourceSuggestion(access.code as string, domain, action);
      await mutate();
    } finally {
      setBusy(null);
    }
  };

  return (
    <AdminCard id="source-suggestions-title" title="Voorgestelde bronnen" subtitle="Kranten en websites die lezers missen, de meest gevraagde eerst">
      {isLoading ? <p className="text-sm text-ink-500">Laden…</p> : null}
      {data && data.length === 0 ? <p className="text-sm text-ink-500">Nog niets voorgesteld.</p> : null}
      {data?.length ? (
        <ul className="divide-y divide-paper-200 rounded-xl border border-paper-200">
          {data.map((item) => {
            const disabled = busy === item.domain;
            return (
              <li key={item.domain} className="space-y-2 p-4">
                <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                  <a href={`https://${item.domain}`} target="_blank" rel="noopener noreferrer" className="font-semibold text-ink-900 underline-offset-2 hover:underline">
                    {item.domain}
                  </a>
                  <span className="text-ink-500">
                    {item.votes} {item.votes === 1 ? "lezer" : "lezers"}
                  </span>
                  <span className={`rounded-full border px-2 py-0.5 text-xs font-semibold ${STATUS[item.status].className}`}>{STATUS[item.status].label}</span>
                </p>
                <p className="text-sm text-ink-600">{checkLine(item)}</p>
                {item.feed_url ? <p className="break-all text-xs text-ink-500">{item.feed_url}</p> : null}
                {item.notes.length ? (
                  <ul className="space-y-0.5 text-sm text-ink-700">
                    {item.notes.map((note, index) => (
                      <li key={index}>“{note}”</li>
                    ))}
                  </ul>
                ) : null}
                <div className="flex flex-wrap gap-2">
                  {item.status !== "toegevoegd" ? (
                    <button type="button" disabled={disabled} onClick={() => act(item.domain, "toegevoegd")} className={BUTTON_SECONDARY}>
                      Toegevoegd
                    </button>
                  ) : null}
                  {item.status !== "afgewezen" ? (
                    <button type="button" disabled={disabled} onClick={() => act(item.domain, "afgewezen")} className={BUTTON_SECONDARY}>
                      Wijs af
                    </button>
                  ) : null}
                  {item.status !== "open" ? (
                    <button type="button" disabled={disabled} onClick={() => act(item.domain, "open")} className={BUTTON_SECONDARY}>
                      Weer open
                    </button>
                  ) : null}
                  <button type="button" disabled={disabled} onClick={() => act(item.domain, "opnieuw")} className={BUTTON_SECONDARY}>
                    Controleer opnieuw
                  </button>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => act(item.domain, "verwijder")}
                    className="inline-flex min-h-[40px] items-center justify-center rounded-full border border-red-200 bg-paper-50 px-4 text-sm font-semibold text-red-700 transition-colors hover:bg-red-50 disabled:opacity-40"
                  >
                    Verwijder
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      ) : null}
    </AdminCard>
  );
}
