"use client";

import { type ConfigSwitch, SwitchCard } from "./SwitchCard";

/** The switch of Story 14.51 (llm_config, read by the backend every round, no restart) */
const SWITCHES: ConfigSwitch[] = [
  {
    key: "documents_in_analysis",
    label: "Analyse leest overheidsstukken",
    description:
      "De analyse leest de tekst van stukken waar een artikel naar linkt (een Kamerbrief, een motie, een uitspraak, een wetsartikel) en van Kamervragen die een artikel noemen, hoogstens drie per item. Komt zo’n stuk na de analyse, dan krijgt het item één extra analyse (binnen 72 uur, hoogstens tien per dag). Uit: de stukken staan alleen in de Tijdlijn.",
  },
];

/** Overheidsstukken in de analyse (Story 14.51) */
export function DocumentSwitches() {
  return (
    <SwitchCard
      id="documents-title"
      title="Overheidsstukken"
      subtitle="Kamerbrieven, moties, Kamervragen, uitspraken en wetsartikelen bij het nieuws"
      switches={SWITCHES}
    />
  );
}
