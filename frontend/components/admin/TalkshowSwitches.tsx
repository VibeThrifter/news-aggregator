"use client";

import { useState } from "react";
import Link from "next/link";
import useSWR from "swr";

import { listLlmConfigs, updateLlmConfig } from "@/lib/api";

import { AdminCard, Toggle } from "./ui";

/** The two switches of Story 14.46 "Aan tafel" (llm_config, read by the backend every round, no restart) */
const SWITCHES: { key: string; label: string; description: string }[] = [
  {
    key: "talkshow_start_items",
    label: "Eigen nieuwsitem beginnen",
    description:
      "Een onderwerp zonder nieuwsitem dat zelf nieuws is (een uitspraak van iemand met een naam), begint een eigen item. Kost meer AI-aanroepen: elke nieuwe video krijgt er een, ook zonder kandidaat.",
  },
  {
    key: "talkshow_reanalyse",
    label: "Analyse opnieuw met de talkshow",
    description:
      "De analyse leest het talkshowstuk en een nieuw stuk start een nieuwe analyse: de talkshow staat dan in de samenvatting, de invalshoeken en “Klopt het?”. Uit: de talkshow staat tussen de bronnen met alleen zijn kop en sprekers. Kost een analyse per nieuw stuk (veel tokens).",
  },
];

/**
 * Talkshows (Story 14.46): whether a topic without a news item starts its own, and whether a talk
 * show part makes the analysis run again. Through the backend: anon cannot read llm_config.
 */
export function TalkshowSwitches() {
  const { data, error, isLoading, mutate } = useSWR("llm-config-parameter", () => listLlmConfigs("parameter"), { revalidateOnFocus: true });
  const [saving, setSaving] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  const change = async (key: string, on: boolean) => {
    setSaving(key);
    setFailed(false);
    try {
      const updated = await updateLlmConfig(key, { value: on ? "true" : "false" });
      await mutate(
        (current) => (current ? { ...current, configs: current.configs.map((config) => (config.key === key ? updated : config)) } : current),
        { revalidate: false },
      );
    } catch {
      setFailed(true);
    } finally {
      setSaving(null);
    }
  };

  return (
    <AdminCard id="talkshows-title" title="Talkshows" subtitle="Wat talkshows over het nieuws zeggen: een bron bij het nieuwsitem, tussen de kranten">
      {isLoading ? <p className="text-sm text-ink-500">Laden…</p> : null}
      {error && !data ? <p className="text-sm text-ink-500">De backend is niet bereikbaar.</p> : null}
      {data ? (
        <ul className="space-y-3">
          {SWITCHES.map((item) => {
            const config = data.configs.find((entry) => entry.key === item.key);
            const on = config?.value.trim().toLowerCase() === "true";
            return (
              <li key={item.key} className="space-y-1">
                <label className="flex items-center gap-3 text-sm font-medium text-ink-800">
                  <Toggle checked={on} onChange={(value) => change(item.key, value)} disabled={!config || saving !== null} label={item.label} />
                  <span>
                    {item.label}
                    <span className="ml-2 text-xs font-normal text-ink-500">{config ? (on ? "aan" : "uit") : "nog niet ingesteld"}</span>
                  </span>
                </label>
                <p className="pl-14 text-sm text-ink-600">{item.description}</p>
              </li>
            );
          })}
        </ul>
      ) : null}
      {data && SWITCHES.some((item) => !data.configs.some((entry) => entry.key === item.key)) ? (
        <p className="text-sm text-ink-600">
          Een schakelaar staat nog niet in de database: kies “Seed defaults” op{" "}
          <Link href="/admin/llm-config" className="font-semibold text-accent-blue underline-offset-2 hover:underline">
            LLM-configuratie
          </Link>
          .
        </p>
      ) : null}
      {failed ? (
        <p role="alert" className="text-sm font-medium text-red-700">
          Wijzigen lukte niet: de backend antwoordt niet.
        </p>
      ) : null}
    </AdminCard>
  );
}
