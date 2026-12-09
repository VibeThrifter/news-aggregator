import { filterGroups, groupSummary, parseNumber, sourceKindCounts, withSettingValue } from "@/lib/admin-settings";
import type { AdminSetting, AdminSettingsGroup, SourceListItem } from "@/lib/api";

function setting(over: Partial<AdminSetting>): AdminSetting {
  return {
    key: "job_talkshows",
    label: "Talkshows lezen",
    description: "Leest de nieuwe video's van de programma's.",
    kind: "switch",
    cost: "tokens",
    value: true,
    default: true,
    editable: true,
    advanced: false,
    ...over,
  };
}

function group(key: string, settings: AdminSetting[]): AdminSettingsGroup {
  return { key, title: key, subtitle: null, settings };
}

const PAID = setting({ key: "x_search_paid", label: "Betaald zoeken op X", description: "Grok van xAI.", cost: "geld", value: false });

const GROUPS: AdminSettingsGroup[] = [
  group("nieuws", [
    setting({}),
    setting({ key: "job_foreign_feeds", label: "Buitenlandse feeds", description: "Al Jazeera.", value: false }),
    setting({ key: "job_hidden", label: "Verborgen", description: "", value: true, advanced: true }),
    setting({ key: "foreign_max_asks", label: "Oordelen per ronde", description: "", kind: "number", value: 30 }),
  ]),
  group("items", [setting({ key: "event_llm_top_n", label: "Kandidaten voor de LLM", description: "", kind: "number", value: 2 })]),
  group("rond", [PAID]),
  group("geld", [PAID]),
];

describe("Instellingen", () => {
  it("counts the switches of a group, without the advanced ones", () => {
    expect(groupSummary(GROUPS[0])).toBe("1 van 2 aan");
  });

  it("counts the settings of a group without switches", () => {
    expect(groupSummary(GROUPS[1])).toBe("1 instelling");
    expect(groupSummary(group("x", [GROUPS[1].settings[0], GROUPS[0].settings[3]]))).toBe("2 instellingen");
    expect(groupSummary(group("leeg", []))).toBe("");
  });

  it("keeps every group without a search", () => {
    expect(filterGroups(GROUPS, "  ")).toBe(GROUPS);
  });

  it("finds a setting by label, description or key, in every group it stands in", () => {
    expect(filterGroups(GROUPS, "talkshow").map((item) => [item.key, item.settings.map((entry) => entry.key)])).toEqual([["nieuws", ["job_talkshows"]]]);
    expect(filterGroups(GROUPS, "jazeera")[0].settings[0].key).toBe("job_foreign_feeds");
    expect(filterGroups(GROUPS, "top_n").map((item) => item.key)).toEqual(["items"]);
    expect(filterGroups(GROUPS, "zoeken BETAALD").map((item) => item.key)).toEqual(["rond", "geld"]);
    expect(filterGroups(GROUPS, "video s")).toHaveLength(1);
    expect(filterGroups(GROUPS, "bestaat niet")).toEqual([]);
  });

  it("changes a setting in every group it stands in", () => {
    const changed = withSettingValue({ groups: GROUPS }, "x_search_paid", true);
    expect(changed.groups[2].settings[0].value).toBe(true);
    expect(changed.groups[3].settings[0].value).toBe(true);
    expect(changed.groups[0]).toBe(GROUPS[0]);
    expect(GROUPS[2].settings[0].value).toBe(false);
  });

  it("reads a typed number within its limits", () => {
    const limits = { minimum: 1, maximum: 10, integer: true };
    expect(parseNumber(" 4 ", limits)).toEqual({ value: 4 });
    expect(parseNumber("0,5", { minimum: 0, maximum: 1 })).toEqual({ value: 0.5 });
    expect(parseNumber("", limits).error).toBe("Vul een getal in.");
    expect(parseNumber("vier", limits).error).toBe("Vul een getal in.");
    expect(parseNumber("2.5", limits).error).toBe("Vul een heel getal in.");
    expect(parseNumber("0", limits).error).toBe("Niet lager dan 1.");
    expect(parseNumber("11", limits).error).toBe("Niet hoger dan 10.");
    expect(parseNumber("11", {})).toEqual({ value: 11 });
  });

  it("counts the sources per kind", () => {
    const source = (kind: SourceListItem["kind"]): SourceListItem => ({
      key: `${kind}:x`,
      kind,
      kind_label: kind,
      name: "X",
      enabled: true,
      is_main_source: null,
      counts_loose: true,
      spectrum: null,
      feed_url: null,
    });
    expect(sourceKindCounts([source("outlet"), source("outlet"), source("platform")])).toEqual({ outlet: 2, persbericht: 0, talkshow: 0, platform: 1 });
  });
});
