import { looseNotes, sourcesLine } from "@/lib/loose-items";

describe("Nog niet in de krant", () => {
  it("names who brings it", () => {
    expect(sourcesLine([])).toBe("");
    expect(sourcesLine(["Politie"])).toBe("Politie");
    expect(sourcesLine(["De Dagelijkse Standaard", "NieuwRechts"])).toBe("De Dagelijkse Standaard en NieuwRechts");
    expect(sourcesLine(["Politie", "GeenStijl", "Buitenhof"])).toBe("Politie, GeenStijl en Buitenhof");
  });

  it("keeps only the items that count, with their sources", () => {
    const notes = looseNotes([
      { id: 1, loose_since: "2026-11-19T10:00:00Z", loose_sources: ["CBS", "NieuwRechts", 3] },
      { id: 2, loose_since: null, loose_sources: ["NOS"] },
      { id: 3, loose_since: "2026-11-19T11:00:00Z", loose_sources: null },
    ]);
    expect([...notes.keys()]).toEqual([1, 3]);
    expect(notes.get(1)?.sources).toEqual(["CBS", "NieuwRechts"]);
    expect(notes.get(3)?.sources).toEqual([]);
  });
});
