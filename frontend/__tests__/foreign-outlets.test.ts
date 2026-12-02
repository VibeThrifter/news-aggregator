import { feedOutlets, outletList, readForeignOutlets, storeForeignOutlets } from "@/lib/foreign-outlets";
import type { EventListItem } from "@/lib/types";

const event = (sources: Array<{ source: string; from_feed?: boolean }>): EventListItem =>
  ({ id: 1, slug: "x", title: "x", article_count: 1, source_breakdown: sources.map((s) => ({ ...s, article_count: 1 })) }) as unknown as EventListItem;

describe("Buitenlandse blik (Story 9.8)", () => {
  beforeEach(() => window.localStorage.clear());

  it("offers only outlets with a feed of their own", () => {
    const events = [
      event([{ source: "NOS" }, { source: "Al Jazeera", from_feed: true }, { source: "Reuters" }]),
      event([{ source: "BBC News", from_feed: true }, { source: "Al Jazeera", from_feed: true }]),
    ];
    expect(feedOutlets(events)).toEqual(["Al Jazeera", "BBC News"]);
  });

  it("keeps the choice on this device and survives blocked storage", () => {
    expect(readForeignOutlets()).toEqual([]);
    storeForeignOutlets(["Al Jazeera"]);
    expect(readForeignOutlets()).toEqual(["Al Jazeera"]);
    storeForeignOutlets([]);
    expect(window.localStorage.getItem("newsagg.foreign-outlets")).toBeNull();

    window.localStorage.setItem("newsagg.foreign-outlets", "{kapot");
    expect(readForeignOutlets()).toEqual([]);
    const spy = jest.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(readForeignOutlets()).toEqual([]);
    spy.mockRestore();
  });

  it("names the outlets as one choice", () => {
    expect(outletList(["Al Jazeera"])).toBe("Al Jazeera");
    expect(outletList(["Al Jazeera", "BBC News", "DW"])).toBe("Al Jazeera, BBC News of DW");
  });
});
