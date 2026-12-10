"use client";

import { useState } from "react";
import useSWR from "swr";

import { ApiClientError, getSourceList, initializeSources, updateSourceListItem, type SourceListItem, type SourceListKind, type SourceListUpdate } from "@/lib/api";
import { SOURCE_KINDS, sourceKindCounts } from "@/lib/admin-settings";
import { getSpectrumLabel, isAlternativeSource } from "@/lib/format";
import { Favicon } from "@/components/explore/ui/primitives";

import { BUTTON_SECONDARY, Notice, Toggle } from "./ui";

const TAG = "inline-flex shrink-0 items-center whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-semibold";
const EMPTY = "Geen bronnen gevonden. Kies “Bronnen initialiseren” om te beginnen.";

type Update = (source: SourceListItem, update: SourceListUpdate) => void;

function SpectrumBadge({ spectrum }: { spectrum: string | number | null }) {
  if (spectrum === null || spectrum === undefined || spectrum === "") return null;

  if (isAlternativeSource(spectrum)) {
    return <span className={`${TAG} border-purple-200 bg-purple-50 text-purple-800`}>Alternatief</span>;
  }

  // Numeric spectrum (0-10 scale): left blue, centre grey, right red (like the spectrum bars)
  const score = typeof spectrum === "number" ? spectrum : Number(spectrum);
  if (!Number.isFinite(score)) {
    return <span className={`${TAG} border-paper-300 bg-paper-100 text-ink-700`}>{spectrum}</span>;
  }
  const style =
    score <= 3 ? "border-blue-200 bg-blue-50 text-blue-800" : score >= 7 ? "border-red-200 bg-red-50 text-red-800" : "border-paper-300 bg-paper-100 text-ink-700";

  return (
    <span className={`${TAG} ${style}`}>
      {getSpectrumLabel(score)} · {score}
    </span>
  );
}

function KindTag({ source }: { source: SourceListItem }) {
  return <span className={`${TAG} border-paper-300 bg-paper-100 text-ink-600`}>{source.kind_label}</span>;
}

/** The part of the key after its kind ("outlet:nos_rss" → "nos_rss"). */
function shortKey(source: SourceListItem): string {
  const at = source.key.indexOf(":");
  return at >= 0 ? source.key.slice(at + 1) : source.key;
}

function SourceRow({ source, onUpdate, busy }: { source: SourceListItem; onUpdate: Update; busy: boolean }) {
  const outlet = source.kind === "outlet";
  return (
    <tr className="border-t border-paper-200 hover:bg-paper-100/60">
      <td className="px-4 py-3">
        <div className="flex items-center gap-3">
          {outlet ? <Favicon name={source.name} size={20} /> : null}
          <div className="min-w-0">
            <p className="flex flex-wrap items-center gap-2 font-semibold text-ink-900" title={source.feed_url ?? undefined}>
              {source.name}
              {outlet ? null : <KindTag source={source} />}
            </p>
            {outlet ? <p className="font-mono text-xs text-ink-400">{shortKey(source)}</p> : null}
          </div>
        </div>
      </td>
      <td className="px-4 py-3">{outlet ? <SpectrumBadge spectrum={source.spectrum} /> : null}</td>
      <td className="px-4 py-3">
        <div className="flex justify-center">
          <Toggle checked={source.enabled} onChange={(enabled) => onUpdate(source, { enabled })} disabled={busy} label={`${source.name} ophalen`} />
        </div>
      </td>
      <td className="px-4 py-3">
        <div className="flex justify-center">
          {source.is_main_source === null ? (
            <span className="text-ink-400">–</span>
          ) : (
            <Toggle
              checked={source.is_main_source}
              onChange={(is_main_source) => onUpdate(source, { is_main_source })}
              disabled={busy}
              label={`${source.name} als hoofdbron`}
            />
          )}
        </div>
      </td>
      <td className="px-4 py-3">
        <div className="flex justify-center">
          {outlet ? (
            <span className="text-ink-400">–</span>
          ) : (
            <Toggle
              checked={source.counts_loose}
              onChange={(counts_loose) => onUpdate(source, { counts_loose })}
              disabled={busy}
              label={`${source.name} telt mee voor Nog niet in de krant`}
            />
          )}
        </div>
      </td>
    </tr>
  );
}

/** On phones a source is a row of its own, with its switches in view. */
function SourceItem({ source, onUpdate, busy }: { source: SourceListItem; onUpdate: Update; busy: boolean }) {
  const outlet = source.kind === "outlet";
  return (
    <li className="flex items-start gap-3 px-4 py-3">
      {outlet ? <Favicon name={source.name} size={20} className="mt-0.5" /> : null}
      <div className="min-w-0 flex-1 space-y-1">
        <p className="font-semibold text-ink-900">{source.name}</p>
        <div className="flex flex-wrap items-center gap-1.5">
          {outlet ? <SpectrumBadge spectrum={source.spectrum} /> : <KindTag source={source} />}
          {outlet ? <span className="break-all font-mono text-xs text-ink-400">{shortKey(source)}</span> : null}
        </div>
      </div>
      <div className="shrink-0 space-y-2 text-xs text-ink-500">
        <label className="flex items-center justify-end gap-2">
          Ophalen
          <Toggle checked={source.enabled} onChange={(enabled) => onUpdate(source, { enabled })} disabled={busy} label={`${source.name} ophalen`} />
        </label>
        {source.is_main_source === null ? null : (
          <label className="flex items-center justify-end gap-2">
            Hoofdbron
            <Toggle
              checked={source.is_main_source}
              onChange={(is_main_source) => onUpdate(source, { is_main_source })}
              disabled={busy}
              label={`${source.name} als hoofdbron`}
            />
          </label>
        )}
        {outlet ? null : (
          <label className="flex items-center justify-end gap-2">
            <span className="max-w-[5.5rem] text-right">Nog niet in de krant</span>
            <Toggle
              checked={source.counts_loose}
              onChange={(counts_loose) => onUpdate(source, { counts_loose })}
              disabled={busy}
              label={`${source.name} telt mee voor Nog niet in de krant`}
            />
          </label>
        )}
      </div>
    </li>
  );
}

/** Bronnen (INFRA-4): one list for everything that is a source: outlets, senders of press releases, talk shows, platforms. */
export function SourceList() {
  const { data, error: loadError, isLoading, mutate } = useSWR("admin-source-list", getSourceList, { revalidateOnFocus: true });
  const [kind, setKind] = useState<SourceListKind | "all">("all");
  const [busy, setBusy] = useState<Set<string>>(new Set());
  const [initializing, setInitializing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const put = (item: SourceListItem) =>
    mutate((current) => (current ? { ...current, sources: current.sources.map((source) => (source.key === item.key ? item : source)) } : current), {
      revalidate: false,
    });

  const update: Update = async (source, change) => {
    setError(null);
    setBusy((current) => new Set(current).add(source.key));
    void put({ ...source, ...change });
    try {
      await put(await updateSourceListItem(source.key, change));
    } catch (err) {
      await put(source);
      setError(err instanceof ApiClientError && err.payload?.message ? err.payload.message : `${source.name} wijzigen lukte niet: de backend antwoordt niet.`);
    } finally {
      setBusy((current) => {
        const next = new Set(current);
        next.delete(source.key);
        return next;
      });
    }
  };

  const initialize = async () => {
    setInitializing(true);
    setError(null);
    try {
      const result = await initializeSources();
      setMessage(`${result.stats.created} nieuwe bronnen, ${result.stats.existing} bestonden al`);
      await mutate();
      setTimeout(() => setMessage(null), 5000);
    } catch {
      setError("Bronnen initialiseren lukte niet: de backend antwoordt niet.");
    } finally {
      setInitializing(false);
    }
  };

  const sources = data?.sources ?? [];
  const counts = sourceKindCounts(sources);
  const shown = kind === "all" ? sources : sources.filter((source) => source.kind === kind);
  const enabledCount = sources.filter((source) => source.enabled).length;
  const mainCount = sources.filter((source) => source.is_main_source === true).length;
  const unreachable = Boolean(loadError) && !data;
  const placeholder = isLoading ? "Laden…" : unreachable ? "De backend is niet bereikbaar." : shown.length === 0 ? EMPTY : null;
  const filters: { kind: SourceListKind | "all"; label: string; count: number }[] = [
    { kind: "all", label: "Alles", count: sources.length },
    ...SOURCE_KINDS.map((item) => ({ ...item, count: counts[item.kind] })),
  ];

  return (
    <section aria-labelledby="sources-title" className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <div>
          <h2 id="sources-title" className="font-serif text-2xl font-bold text-ink-900">
            Bronnen
          </h2>
          {data ? (
            <p className="text-sm text-ink-500">
              {sources.length} bronnen · {enabledCount} worden opgehaald · {mainCount} {mainCount === 1 ? "hoofdbron" : "hoofdbronnen"}
            </p>
          ) : null}
        </div>
        <button type="button" onClick={initialize} disabled={initializing} className={BUTTON_SECONDARY}>
          {initializing ? "Bezig…" : "Bronnen initialiseren"}
        </button>
      </div>

      {error ? <Notice tone="error">{error}</Notice> : null}
      {message ? <Notice tone="ok">{message}</Notice> : null}

      {data ? (
        <div role="group" aria-label="Soort bron" className="flex flex-wrap gap-1.5">
          {filters.map((filter) => {
            const active = kind === filter.kind;
            return (
              <button
                key={filter.kind}
                type="button"
                aria-pressed={active}
                onClick={() => setKind(filter.kind)}
                className={`inline-flex min-h-[36px] items-center gap-1.5 rounded-full border px-3.5 text-sm font-semibold transition-colors ${
                  active ? "border-ink-900 bg-ink-900 text-white" : "border-paper-300 bg-paper-50 text-ink-800 hover:bg-paper-200"
                }`}
              >
                {filter.label}
                <span className={`font-normal ${active ? "text-white/70" : "text-ink-500"}`}>{filter.count}</span>
              </button>
            );
          })}
        </div>
      ) : null}

      <ul className="divide-y divide-paper-200 rounded-2xl border border-paper-300 bg-paper-50 text-sm md:hidden">
        {placeholder ? <li className="px-4 py-8 text-center text-ink-500">{placeholder}</li> : null}
        {shown.map((source) => (
          <SourceItem key={source.key} source={source} onUpdate={update} busy={busy.has(source.key)} />
        ))}
      </ul>

      <div className="hidden overflow-hidden rounded-2xl border border-paper-300 bg-paper-50 md:block">
        <table className="w-full text-left text-sm">
          <thead className="text-xs font-semibold text-ink-500">
            <tr>
              <th className="px-4 py-3 font-semibold">Bron</th>
              <th className="px-4 py-3 font-semibold">Spectrum</th>
              <th className="px-4 py-3 text-center font-semibold">Ophalen</th>
              <th className="px-4 py-3 text-center font-semibold">Hoofdbron</th>
              <th className="px-4 py-3 text-center font-semibold">Nog niet in de krant</th>
            </tr>
          </thead>
          <tbody>
            {placeholder ? (
              <tr className="border-t border-paper-200">
                <td colSpan={5} className="px-4 py-8 text-center text-ink-500">
                  {placeholder}
                </td>
              </tr>
            ) : null}
            {shown.map((source) => (
              <SourceRow key={source.key} source={source} onUpdate={update} busy={busy.has(source.key)} />
            ))}
          </tbody>
        </table>
      </div>

      <div className="space-y-1.5 text-sm text-ink-600">
        <p>
          <strong className="font-semibold text-ink-900">Ophalen:</strong> de feed wordt elke 15 minuten gelezen op nieuwe artikelen. Uitgezette bronnen
          worden niet meer opgehaald.
        </p>
        <p>
          <strong className="font-semibold text-ink-900">Hoofdbron:</strong> de voorpagina toont nieuws van elke krant en nieuwssite die wordt opgehaald,
          hoofdbron of niet. De kaart, de onderwerpen en de topverhalen van het doorzoeken nemen alleen nieuws met een artikel van een hoofdbron.
        </p>
        <p>
          <strong className="font-semibold text-ink-900">Nog niet in de krant:</strong> de bron telt mee als een van de twee onafhankelijke bronnen bij nieuws
          waar geen krant of nieuwssite over schrijft. Een krant telt daar zelf nooit: met een artikel van een krant is het gewoon nieuws.
        </p>
      </div>
    </section>
  );
}
