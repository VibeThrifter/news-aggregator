import {
  amsterdamDay,
  archiveGaps,
  byDay,
  byIntensity,
  conflictHref,
  conflictOfTopic,
  countryName,
  facetCounts,
  fetchConflictItems,
  fetchConflicts,
  getEventConflicts,
  labelsByEvent,
  lastWeek,
  meta,
  sortConflicts,
  toConflict,
  weekOf,
  weekSeries,
  type Conflict,
  type ConflictRow,
} from "@/lib/conflicts/data";
import { FACETS, intensityColor, kindLabel } from "@/lib/conflicts/labels";
import { FIXTURE_CONFLICTS, FIXTURE_ITEMS } from "@/lib/conflicts/fixture";

function row(overrides: Partial<ConflictRow>): ConflictRow {
  return {
    id: "x",
    label: "X",
    kind: "oorlog",
    intensity: 1,
    intensity_of_row: false,
    since_year: 2014,
    current_since: 2022,
    until_year: null,
    region: "Europa",
    countries: ["UA"],
    involved: [],
    fronts: [],
    source: "wikipedia",
    source_page: "Page",
    source_row: "Row",
    position: 1,
    item_count: 0,
    recent_count: 0,
    first_item_at: null,
    last_item_at: null,
    last_item_title: null,
    last_item_slug: null,
    weeks: {},
    facets: {},
    topics: [],
    ...overrides,
  };
}

function conflict(overrides: Partial<ConflictRow>): Conflict {
  return toConflict(row(overrides));
}

describe("toConflict", () => {
  it("maps the row and keeps an unknown class empty", () => {
    const c = conflict({ id: "taiwan", intensity: null, source: "hand", weeks: null, facets: null, topics: null });
    expect(c.intensity).toBeNull();
    expect(c.source).toBe("hand");
    expect(c.weeks).toEqual({});
    expect(c.facets).toEqual({});
    expect(c.topics).toEqual([]);
    expect(conflict({ intensity: 7 }).intensity).toBeNull();
  });
});

describe("sortConflicts and byIntensity", () => {
  const list = [
    conflict({ id: "a", intensity: 2, item_count: 5, position: 1 }),
    conflict({ id: "b", intensity: 1, item_count: 0, position: 2 }),
    conflict({ id: "c", intensity: 1, item_count: 50, position: 3 }),
    conflict({ id: "d", intensity: null, item_count: 7, position: 4 }),
  ];

  it("orders by news, then by weight", () => {
    expect(sortConflicts(list, "nieuws").map((c) => c.id)).toEqual(["c", "d", "a", "b"]);
  });

  it("orders by class, the heaviest first, hand additions last", () => {
    expect(sortConflicts(list, "hevigst").map((c) => c.id)).toEqual(["c", "b", "a", "d"]);
  });

  it("groups per class", () => {
    const groups = byIntensity(list);
    expect(groups.map((group) => group.intensity)).toEqual([1, 2, 0]);
    expect(groups[0].conflicts.map((c) => c.id)).toEqual(["c", "b"]);
  });
});

describe("meta and names", () => {
  it("says kind, continent and since when", () => {
    expect(meta(conflict({}), kindLabel)).toBe("Oorlog · Europa · sinds 2014, deze oorlog sinds 2022");
    expect(meta(conflict({ kind: "bende", region: null, since_year: null, current_since: null }), kindLabel)).toBe("Bendes en drugs");
  });

  it("names countries in Dutch, Kosovo by hand", () => {
    expect(countryName("XK")).toBe("Kosovo");
    expect(countryName("UA")).toMatch(/Oekra/);
  });

  it("gives every class its colour and a neutral without one", () => {
    expect(intensityColor(1)).toBe("#782809");
    expect(intensityColor(4)).toBe("#ee9d7c");
    expect(intensityColor(null)).toBe("#b9b4ab");
  });

  it("keeps the demo in the address", () => {
    expect(conflictHref("oekraine")).toBe("/conflicten/oekraine");
    expect(conflictHref("oekraine", true)).toBe("/conflicten/oekraine?demo=1");
  });
});

describe("weeks", () => {
  it("finds the Monday of a week", () => {
    expect(weekOf("2026-11-19T10:00:00Z")).toBe("2026-11-16");
    expect(weekOf("2026-11-16T00:30:00Z")).toBe("2026-11-16");
    expect(weekOf("2026-11-22T23:00:00Z")).toBe("2026-11-16");
  });

  it("marks weeks without news of any conflict as gaps and ends at the newest week", () => {
    const list = [
      conflict({ id: "a", weeks: { "2026-10-12": 3, "2026-11-09": 2 } }),
      conflict({ id: "b", weeks: { "2026-10-19": 1 } }),
    ];
    expect(lastWeek(list)).toBe("2026-11-09");
    expect([...archiveGaps(list)].sort()).toEqual(["2026-10-26", "2026-11-02"]);
    const series = weekSeries(list[1], lastWeek(list), archiveGaps(list), 5);
    expect(series.map((bar) => bar.week)).toEqual(["2026-10-12", "2026-10-19", "2026-10-26", "2026-11-02", "2026-11-09"]);
    expect(series.map((bar) => bar.count)).toEqual([0, 1, 0, 0, 0]);
    expect(series.map((bar) => bar.gap)).toEqual([false, false, true, true, false]);
    expect(weekSeries(list[0], null)).toEqual([]);
  });
});

describe("facets, days, topics, labels", () => {
  it("lists the kinds of piece with items, in the fixed order", () => {
    const c = conflict({ facets: { diplomatie: 2, gevechten: 5, overig: 0 } });
    expect(facetCounts(c, FACETS.map((f) => f.key))).toEqual([
      { key: "gevechten", count: 5 },
      { key: "diplomatie", count: 2 },
    ]);
    expect(facetCounts(conflict({}), FACETS.map((f) => f.key))).toEqual([]);
  });

  it("groups items by their Dutch day", () => {
    const items = [{ firstSeenAt: "2026-11-19T23:30:00Z" }, { firstSeenAt: "2026-11-19T22:00:00Z" }, { firstSeenAt: "2026-11-19T10:00:00Z" }];
    expect(amsterdamDay("2026-11-19T23:30:00Z")).toBe("2026-11-20");
    expect(byDay(items).map((group) => [group.day, group.items.length])).toEqual([
      ["2026-11-20", 1],
      ["2026-11-19", 2],
    ]);
  });

  it("finds the conflict of a topic", () => {
    const list = [conflict({ id: "a", topics: [{ id: 5, label: "T", n: 3 }] }), conflict({ id: "b", topics: [] })];
    expect(conflictOfTopic(list, 5)?.id).toBe("a");
    expect(conflictOfTopic(list, 6)).toBeNull();
  });

  it("gives per item its conflicts, the one with most news first", () => {
    const list = [conflict({ id: "gaza", label: "Gaza", item_count: 100 }), conflict({ id: "iran", label: "Iran", item_count: 300 })];
    const labels = labelsByEvent(
      [
        { event_id: 1, conflict_id: "gaza" },
        { event_id: 1, conflict_id: "iran" },
        { event_id: 2, conflict_id: "unknown" },
      ],
      list,
    );
    expect(labels.get(1)?.map((label) => label.id)).toEqual(["iran", "gaza"]);
    expect(labels.has(2)).toBe(false);
  });
});

describe("the fixture", () => {
  it("has the counts that match its items", async () => {
    const conflicts = await fetchConflicts(true);
    const ukraine = conflicts.find((c) => c.id === "oekraine")!;
    expect(ukraine.count).toBe(FIXTURE_ITEMS.filter((item) => item.conflict_id === "oekraine").length);
    expect(Object.values(ukraine.weeks).reduce((a, b) => a + b, 0)).toBe(ukraine.count);
    expect(conflicts.filter((c) => c.count === 0).length).toBeGreaterThan(0);
    expect(FIXTURE_CONFLICTS.length).toBe(conflicts.length);
  });

  it("pages the items of a conflict, newest first, and filters on the kind of piece", async () => {
    const first = await fetchConflictItems("oekraine", 0, null, true);
    expect(first.items).toHaveLength(60);
    expect(first.more).toBe(true);
    expect(first.items[0].firstSeenAt >= first.items[59].firstSeenAt).toBe(true);
    const last = await fetchConflictItems("oekraine", 2, null, true);
    expect(last.more).toBe(false);
    const fights = await fetchConflictItems("oekraine", 0, "gevechten", true);
    expect(fights.items.every((item) => item.facet === "gevechten")).toBe(true);
  });

  it("labels the items of a page", async () => {
    const id = FIXTURE_ITEMS.find((item) => item.conflict_id === "haiti")!.event_id;
    const labels = await getEventConflicts([id, 1], undefined, true);
    expect(labels.get(id)).toEqual([{ id: "haiti", label: "Bendeoorlog in Haïti" }]);
    expect(labels.has(1)).toBe(false);
  });
});
