"use client";

import { type ConfigSwitch, SwitchCard } from "./SwitchCard";

/** The two switches of Story 14.46 "Aan tafel" (llm_config, read by the backend every round, no restart) */
const SWITCHES: ConfigSwitch[] = [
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

/** Talkshows (Story 14.46): whether a topic without a news item starts its own, and whether a talk show part makes the analysis run again. */
export function TalkshowSwitches() {
  return (
    <SwitchCard
      id="talkshows-title"
      title="Talkshows"
      subtitle="Wat talkshows over het nieuws zeggen: een bron bij het nieuwsitem, tussen de kranten"
      switches={SWITCHES}
    />
  );
}
