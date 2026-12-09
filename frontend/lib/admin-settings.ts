import type { AdminSetting, AdminSettingsGroup, AdminSettingsResponse, AdminSettingValue, SourceListItem, SourceListKind } from "@/lib/api";

/** Instellingen (INFRA-4): what the settings screen works out itself, apart from drawing it. */

/** One line under a closed group: how many of its switches are on, else how many settings it has. */
export function groupSummary(group: AdminSettingsGroup): string {
  const switches = group.settings.filter((setting) => setting.kind === "switch" && !setting.advanced);
  if (switches.length > 0) {
    const on = switches.filter((setting) => setting.value === true).length;
    return `${on} van ${switches.length} aan`;
  }
  const count = group.settings.length;
  if (count === 0) return "";
  return count === 1 ? "1 instelling" : `${count} instellingen`;
}

function fold(text: string): string {
  return text
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "");
}

/** Every word of the search stands in the label, the description or the key. */
export function settingMatches(setting: AdminSetting, query: string): boolean {
  const words = fold(query).split(/\s+/).filter(Boolean);
  if (words.length === 0) return true;
  const text = fold(`${setting.label} ${setting.description} ${setting.key}`);
  return words.every((word) => text.includes(word));
}

/** The groups with only the settings the search finds; a group without a hit is left out. No search = all groups. */
export function filterGroups(groups: AdminSettingsGroup[], query: string): AdminSettingsGroup[] {
  if (!query.trim()) return groups;
  return groups
    .map((group) => ({ ...group, settings: group.settings.filter((setting) => settingMatches(setting, query)) }))
    .filter((group) => group.settings.length > 0);
}

/** A setting can stand in two groups: a new value goes to every place its key stands. */
export function withSettingValue(data: AdminSettingsResponse, key: string, value: AdminSettingValue): AdminSettingsResponse {
  return {
    ...data,
    groups: data.groups.map((group) =>
      group.settings.some((setting) => setting.key === key)
        ? { ...group, settings: group.settings.map((setting) => (setting.key === key ? { ...setting, value } : setting)) }
        : group,
    ),
  };
}

function plain(value: number): string {
  return String(value).replace(".", ",");
}

/** What was typed in a number field, as the number to send or the reason it cannot be one. */
export function parseNumber(
  raw: string,
  limits: Pick<AdminSetting, "minimum" | "maximum" | "integer">,
): { value: number; error?: undefined } | { value?: undefined; error: string } {
  const text = raw.trim().replace(",", ".");
  const value = text === "" ? Number.NaN : Number(text);
  if (!Number.isFinite(value)) return { error: "Vul een getal in." };
  if (limits.integer && !Number.isInteger(value)) return { error: "Vul een heel getal in." };
  if (typeof limits.minimum === "number" && value < limits.minimum) return { error: `Niet lager dan ${plain(limits.minimum)}.` };
  if (typeof limits.maximum === "number" && value > limits.maximum) return { error: `Niet hoger dan ${plain(limits.maximum)}.` };
  return { value };
}

export const SOURCE_KINDS: { kind: SourceListKind; label: string }[] = [
  { kind: "outlet", label: "Outlets" },
  { kind: "persbericht", label: "Persberichten" },
  { kind: "talkshow", label: "Talkshows" },
  { kind: "platform", label: "Platforms" },
];

/** How many sources there are of every kind, for the filter pills. */
export function sourceKindCounts(sources: SourceListItem[]): Record<SourceListKind, number> {
  const counts: Record<SourceListKind, number> = { outlet: 0, persbericht: 0, talkshow: 0, platform: 0 };
  for (const source of sources) {
    if (source.kind in counts) counts[source.kind] += 1;
  }
  return counts;
}
