import { deathsLastYear, deathsSummary, sortConflicts, toConflict } from "@/lib/conflicts/data";
import { FIXTURE_CONFLICTS } from "@/lib/conflicts/fixture";

const base = toConflict(FIXTURE_CONFLICTS[0]);

function withDeaths(deaths: Record<string, number>, until: string | null, names: string[] = ["A - B"]) {
  return { ...base, deaths, deathsUntil: until, deathsNames: names };
}

describe("deathsSummary", () => {
  it("gives last year in full, this year so far and the last twelve months", () => {
    const deaths: Record<string, number> = {};
    for (let m = 1; m <= 12; m += 1) deaths[`2025-${String(m).padStart(2, "0")}`] = 100;
    for (let m = 1; m <= 10; m += 1) deaths[`2026-${String(m).padStart(2, "0")}`] = 10;
    const summary = deathsSummary(withDeaths(deaths, "2026-10"));
    expect(summary?.lastYear).toEqual({ year: 2025, total: 1200 });
    expect(summary?.thisYear).toEqual({ year: 2026, total: 100, until: "2026-10" });
    expect(summary?.months).toHaveLength(12);
    expect(summary?.months[0].month).toBe("2025-11");
    expect(summary?.months[11].month).toBe("2026-10");
  });

  it("leaves out a year it does not have whole and the placeholder names", () => {
    const summary = deathsSummary(withDeaths({ "2025-12": 5, "2026-01": 7 }, "2026-01", ["XXX475", "Nigeria: Islamic State"]));
    expect(summary?.lastYear).toBeNull();
    expect(summary?.names).toEqual(["Nigeria: Islamic State"]);
    expect(summary?.unattributed).toBe(true);
  });

  it("is null without deaths", () => {
    expect(deathsSummary(withDeaths({}, null))).toBeNull();
    expect(deathsSummary(withDeaths({ "2026-01": 0 }, "2026-01"))).toBeNull();
  });

  it("sorts the heaviest by deaths within a class", () => {
    const a = { ...withDeaths({ "2026-01": 10 }, "2026-01"), id: "a", intensity: 1 as const, position: 1 };
    const b = { ...withDeaths({ "2026-01": 90 }, "2026-01"), id: "b", intensity: 1 as const, position: 2 };
    expect(deathsLastYear(b)).toBe(90);
    expect(sortConflicts([a, b], "hevigst").map((c) => c.id)).toEqual(["b", "a"]);
  });
});
