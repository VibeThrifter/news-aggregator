import { frontConflicts } from "@/components/front/FrontConflicts";
import { toConflict } from "@/lib/conflicts/data";
import { FIXTURE_CONFLICTS } from "@/lib/conflicts/fixture";

describe("frontConflicts", () => {
  it("shows conflicts with news of the last 30 days, most first, at most eight", () => {
    const list = FIXTURE_CONFLICTS.map(toConflict);
    const shown = frontConflicts(list);
    expect(shown.length).toBeGreaterThan(0);
    expect(shown.length).toBeLessThanOrEqual(8);
    expect(shown.every((c) => c.recent > 0)).toBe(true);
    for (let i = 1; i < shown.length; i += 1) {
      expect(shown[i - 1].recent).toBeGreaterThanOrEqual(shown[i].recent);
    }
  });

  it("is empty while no conflict has recent news", () => {
    const list = FIXTURE_CONFLICTS.map(toConflict).map((c) => ({ ...c, count: 0, recent: 0 }));
    expect(frontConflicts(list)).toEqual([]);
  });
});
