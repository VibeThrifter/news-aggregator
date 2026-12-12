import {
  busiestRecent,
  mainPeriods,
  mainSpan,
  dayLabel,
  fold,
  matchTopics,
  periods,
  spanLabel,
  toPoint,
  topicsByHits,
  type AtlasTopic,
} from "@/lib/atlas/data";
import { core, fitTo, nearest, placeLabels, toScreen, zoomAt } from "@/lib/atlas/view";

function topic(id: number, label: string, level: 1 | 2 = 2): AtlasTopic {
  return { id, level, parentId: null, label, kind: null, names: [label], count: 10, firstSeenAt: null, lastSeenAt: null, x: 0.5, y: 0.5, near: [] };
}

describe("Atlas data", () => {
  it("folds accents and matches topic names", () => {
    expect(fold("Oekraïne")).toBe("oekraine");
    const topics = [topic(1, "Oorlog in Oekraïne"), topic(2, "Box 3-hervorming Heinen"), topic(3, "Oekraïne", 1)];
    expect(matchTopics(topics, "oekraine").map((t) => t.id)).toEqual([1]);
    expect(matchTopics(topics, "o")).toEqual([]);
  });

  it("splits the days into periods at gaps", () => {
    const spans = periods([20261010, 20261011, 20261011, 20261013, 20261120, 20261121]);
    expect(spans).toEqual([
      { from: 20261010, to: 20261013, count: 4 },
      { from: 20261120, to: 20261121, count: 2 },
    ]);
    expect(periods([20261231, 20270101])).toHaveLength(1);
    const days = [20140310, ...Array.from({ length: 200 }, () => 20261010)];
    expect(mainPeriods(days)).toEqual([{ from: 20261010, to: 20261010, count: 200 }]);
  });

  it("finds the busiest topic of the last week and orders topics by hits", () => {
    const points = [
      [1, 0, 0, 7, 20261101, 2],
      [2, 0, 0, 8, 20261118, 2],
      [3, 0, 0, 8, 20261119, 2],
      [4, 0, 0, 7, 20261119, 2],
      [5, 0, 0, null, 20261119, 1],
      [6, 0, 0, null, 20261209, 1],
    ].map((row) => toPoint(row as [number, number, number, number | null, number, number]));
    expect(busiestRecent(points)).toBe(8);
    expect(topicsByHits(points, new Set([1, 4, 2]))).toEqual([
      { topic: 7, hits: 2 },
      { topic: 8, hits: 1 },
    ]);
    expect(busiestRecent([])).toBeNull();
  });

  it("leaves strays with a wrong old date out of a topic's time line", () => {
    const days = [20220324, 20261001, 20261005, 20261118];
    expect(mainSpan(days, (d) => d)).toEqual([20261001, 20261005, 20261118]);
    expect(mainSpan([20220324, 20261001, 20261005], (d) => d)).toHaveLength(3);
  });

  it("writes days in Dutch", () => {
    expect(dayLabel(20261118)).toBe("18 nov 2026");
    expect(spanLabel(20261003, 20261118)).toBe("3 okt – 18 nov 2026");
    expect(spanLabel(20251230, 20260102)).toBe("30 dec 2025 – 2 jan 2026");
    expect(spanLabel(20261118, 20261118)).toBe("18 nov 2026");
  });
});

describe("Atlas view", () => {
  it("fits a box and zooms round a point", () => {
    const view = fitTo({ x0: 0, y0: 0, x1: 1, y1: 1 }, 400, 300, 20);
    const [x0, y0] = toScreen(view, 0, 0);
    const [x1, y1] = toScreen(view, 1, 1);
    expect(y0).toBeCloseTo(20);
    expect(y1).toBeCloseTo(280);
    expect((x0 + x1) / 2).toBeCloseTo(200);
    const zoomed = zoomAt(view, 200, 150, 2, 1, 10000);
    expect(zoomed.scale).toBeCloseTo(view.scale * 2);
    const [cx] = toScreen(zoomed, 0.5, 0.5);
    expect(cx).toBeCloseTo(200);
  });

  it("leaves a straggler out of the core", () => {
    const points = [...Array.from({ length: 9 }, (_, i) => ({ x: 0.5 + i * 0.001, y: 0.5 })), { x: 0.95, y: 0.95 }];
    const box = core(points)!;
    expect(box.x1).toBeLessThan(0.6);
    expect(core([])).toBeNull();
  });

  it("picks the nearest point within the radius", () => {
    const view = { scale: 100, ox: 0, oy: 0 };
    const points = [
      { id: 1, x: 0.1, y: 0.1 },
      { id: 2, x: 0.5, y: 0.5 },
    ];
    expect(nearest(points, view, 12, 11)?.id).toBe(1);
    expect(nearest(points, view, 30, 30)).toBeNull();
  });

  it("places labels without overlap, heaviest first, the pinned one always", () => {
    const view = { scale: 400, ox: 0, oy: 0 };
    const labels = [
      { id: 1, text: "Oorlog in Oekraïne", x: 0.5, y: 0.5, weight: 10 },
      { id: 2, text: "Oorlog in Gaza", x: 0.51, y: 0.5, weight: 50 },
      { id: 3, text: "Kabinetscrisis", x: 0.2, y: 0.2, weight: 5 },
    ];
    expect(placeLabels(labels, view, 400, 400).map((l) => l.id)).toEqual([2, 3]);
    expect(placeLabels(labels, view, 400, 400, 7.2, 26, 1).map((l) => l.id)).toEqual([1, 3]);
  });
});

describe("recentTopics", () => {
  it("counts the week up to the newest topic item, not up to today", async () => {
    const { recentTopics } = await import("@/lib/atlas/data");
    const rows = [
      { topic_id: 1, first_seen_at: "2026-11-19T10:00:00Z" },
      { topic_id: 1, first_seen_at: "2026-11-15T10:00:00Z" },
      { topic_id: 1, first_seen_at: "2026-11-14T10:00:00Z" },
      { topic_id: 2, first_seen_at: "2026-11-18T10:00:00Z" },
      { topic_id: 2, first_seen_at: "2026-11-17T10:00:00Z" },
      { topic_id: 3, first_seen_at: "2026-11-18T10:00:00Z" },
      { topic_id: 4, first_seen_at: "2026-10-01T10:00:00Z" },
      { topic_id: 4, first_seen_at: "2026-10-02T10:00:00Z" },
    ];
    expect(recentTopics(rows)).toEqual([
      { id: 1, count: 3 },
      { id: 2, count: 2 },
    ]);
    expect(recentTopics([])).toEqual([]);
  });
});
