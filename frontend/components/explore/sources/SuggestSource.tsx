"use client";

import { useState, type FormEvent } from "react";
import { Check, Plus } from "lucide-react";
import useSWR from "swr";

import { sourceSuggestions, suggestSource, suggestionDomain, unsuggestSource, type SourceSuggestion, type SuggestFailure } from "@/lib/source-suggestions";

import { Favicon } from "../ui/primitives";

const FAILURES: Record<SuggestFailure, string> = {
  geen_apparaat: "Dit apparaat kan niets bewaren, dus een voorstel lukt hier niet.",
  ongeldig: "Geef het webadres van de krant of website, bijvoorbeeld ftm.nl.",
  volgen_we_al: "Die bron lezen we al.",
  limiet: "Je hebt vandaag al tien bronnen voorgesteld.",
  druk: "Er zijn vandaag al veel bronnen voorgesteld. Probeer het morgen weer.",
  niet_beschikbaar: "Voorstellen lukt nu niet.",
};

const BUTTON =
  "inline-flex min-h-[40px] items-center justify-center gap-1.5 rounded-full bg-ink-900 px-4 text-sm font-semibold text-white transition-colors hover:bg-ink-700 disabled:cursor-not-allowed disabled:opacity-40";

/** One site readers asked for: a tap joins them, a second tap takes it back. */
function Suggested({ suggestion, busy, onToggle }: { suggestion: SourceSuggestion; busy: boolean; onToggle: () => void }) {
  const added = suggestion.status === "toegevoegd";
  const label = added
    ? `${suggestion.domain} is toegevoegd`
    : suggestion.mine
      ? `${suggestion.domain}: jij stelde dit voor, tik om het terug te nemen`
      : `${suggestion.domain}: ${suggestion.votes} keer voorgesteld, tik om mee te doen`;
  return (
    <button
      type="button"
      disabled={busy || added || suggestion.status === "afgewezen"}
      aria-pressed={suggestion.mine}
      aria-label={label}
      onClick={onToggle}
      className={`inline-flex min-h-[36px] items-center gap-1.5 rounded-full border px-3 text-sm transition-colors disabled:cursor-default ${
        suggestion.mine || added ? "border-ink-900 bg-paper-100 text-ink-900" : "border-paper-300 bg-paper-50 text-ink-700 hover:bg-paper-200"
      }`}
    >
      <Favicon name={suggestion.domain} domain={suggestion.domain} size={14} className="rounded-sm" />
      <span className="font-medium">{suggestion.domain}</span>
      {added ? (
        <span className="text-xs text-ink-500">toegevoegd</span>
      ) : (
        <span className="flex items-center gap-0.5 text-xs text-ink-500">
          {suggestion.mine ? <Check size={12} aria-hidden="true" /> : null}
          {suggestion.votes}
        </span>
      )}
    </button>
  );
}

/**
 * "Mis je een krant of website?" (Story 14.42): one field for a web address, and the sites other
 * readers asked for, most asked first. No reason is asked in public and none is shown.
 */
export function SuggestSource() {
  const { data, mutate } = useSWR("source-suggestions", sourceSuggestions, { revalidateOnFocus: false });
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  // The database cannot do this yet (migration 027): show nothing
  if (data === null) return null;

  const ask = async (value: string) => {
    const result = await suggestSource(value);
    if (result.ok) {
      setMessage({ tone: "ok", text: `${result.suggestion.domain} staat op de lijst.` });
      await mutate();
    } else {
      setMessage({ tone: "error", text: FAILURES[result.reason] ?? FAILURES.niet_beschikbaar });
    }
    return result.ok;
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!suggestionDomain(input)) {
      setMessage({ tone: "error", text: FAILURES.ongeldig });
      return;
    }
    setBusy("form");
    try {
      if (await ask(input)) setInput("");
    } catch {
      setMessage({ tone: "error", text: FAILURES.niet_beschikbaar });
    } finally {
      setBusy(null);
    }
  };

  const toggle = async (suggestion: SourceSuggestion) => {
    setBusy(suggestion.domain);
    setMessage(null);
    try {
      if (suggestion.mine) {
        await unsuggestSource(suggestion.domain);
        await mutate();
      } else {
        await ask(suggestion.domain);
      }
    } catch {
      setMessage({ tone: "error", text: FAILURES.niet_beschikbaar });
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-3">
      <h3 className="font-serif text-sm font-semibold text-ink-900">Mis je een krant of website?</h3>
      <form onSubmit={submit} className="flex flex-wrap gap-2">
        <input
          type="text"
          inputMode="url"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          maxLength={300}
          value={input}
          onChange={(event) => {
            setInput(event.target.value);
            setMessage(null);
          }}
          placeholder="bijv. ftm.nl"
          aria-label="Webadres van de krant of website die je mist"
          className="min-w-0 flex-1 rounded-xl border border-paper-300 bg-paper-50 px-3.5 py-2 text-base text-ink-900 placeholder-ink-400 focus:border-ink-400 focus:outline-none sm:text-sm"
        />
        <button type="submit" disabled={busy !== null || !input.trim()} className={BUTTON}>
          <Plus size={16} aria-hidden="true" /> Stel voor
        </button>
      </form>
      {message ? (
        <p role={message.tone === "error" ? "alert" : "status"} className={`text-sm ${message.tone === "error" ? "text-red-700" : "text-ink-600"}`}>
          {message.text}
        </p>
      ) : null}
      {data?.length ? (
        <div className="space-y-1.5">
          <p className="text-xs text-ink-500">Al voorgesteld</p>
          <div className="flex flex-wrap gap-1.5">
            {data.map((suggestion) => (
              <Suggested key={suggestion.domain} suggestion={suggestion} busy={busy !== null} onToggle={() => toggle(suggestion)} />
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}
