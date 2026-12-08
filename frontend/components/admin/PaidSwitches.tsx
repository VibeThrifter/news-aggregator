"use client";

import { type ConfigSwitch, SwitchCard } from "./SwitchCard";

/** What costs money per use (llm_config, read by the backend at every use, no restart). Off = never paid */
const SWITCHES: ConfigSwitch[] = [
  {
    key: "x_search_paid",
    label: "Betaald zoeken op X (Grok)",
    description:
      "“Vind meer op X” zoekt gratis via Google en Bluesky. Aan: vindt dat minder dan vier bruikbare berichten, dan zoekt ook Grok van xAI op X. Dat kost ongeveer $0,11 per nieuwsitem, hoogstens $1 per dag. Uit: er wordt nooit betaald gezocht.",
  },
];

/** Wat geld kost (owner 2026-12-08: "Ik wil dingen die geld kosten in en uit kunnen schakelen") */
export function PaidSwitches() {
  return (
    <SwitchCard
      id="paid-title"
      title="Wat geld kost"
      subtitle="Diensten die per gebruik geld kosten. Uit is gratis."
      switches={SWITCHES}
    />
  );
}
