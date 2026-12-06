import { articleFormLine, numberLines, verbLines, verbWord, voiceRows, type EventCoverage } from "@/lib/explore/texts";
import type { ExploreInput, ExploreOutlet } from "@/lib/explore/types";

const outlet = (key: string, name: string): ExploreOutlet =>
  ({ key, name, domain: null, isInternational: false, articleIds: [] }) as unknown as ExploreOutlet;

const coverage: EventCoverage = {
  voices: [
    {
      key: "dilan yesilgoz",
      name: "Dilan Yeşilgöz",
      kind: "person",
      outlets: [
        { outlet: "Trouw", speaks: true, verb: "eisen", article_ids: [1] },
        { outlet: "NOS", speaks: true, verb: "zeggen", article_ids: [2] },
        { outlet: "De Telegraaf", speaks: false, article_ids: [3] },
      ],
    },
    { key: "kabinet", name: "kabinet", kind: "org", outlets: [{ outlet: "NOS", speaks: false, article_ids: [2] }] },
  ],
  details: [
    { label: "45 miljard euro", outlets: ["NOS"], without: ["Trouw"] },
    { label: "3 procent", outlets: ["NOS", "Trouw"], without: [] },
  ],
  articles: { "1": { words: 540, kind: "opinie", author: "A. Bakker" }, "2": {} },
};

const input = {
  outlets: [outlet("trouw", "Trouw"), outlet("nos", "NOS"), outlet("telegraaf", "De Telegraaf")],
  coverage,
} as unknown as ExploreInput;

describe("what the texts show (Story 14.49)", () => {
  it("lists only voices that speak somewhere, with a cell per outlet", () => {
    const rows = voiceRows(input);
    expect(rows.map((row) => row.name)).toEqual(["Dilan Yeşilgöz"]);
    expect(rows[0].speaking).toBe(2);
    expect(rows[0].cells.get("telegraaf")?.speaks).toBe(false);
  });

  it("shows a voice an outlet brings with a word that colours, next to the plain ones", () => {
    const [line] = verbLines(input);
    expect(line.outlets.map((cell) => [cell.outlet.key, verbWord(cell.verb), cell.coloured])).toEqual([
      ["trouw", "eist", true],
      ["nos", "zegt", false],
    ]);
  });

  it("keeps a number only when an outlet leaves it out", () => {
    expect(numberLines(input).map((line) => line.label)).toEqual(["45 miljard euro"]);
  });

  it("says what kind of piece an article is", () => {
    expect(articleFormLine(input, 1)).toBe("opinie · 540 woorden · A. Bakker");
    expect(articleFormLine(input, 2)).toBeNull();
  });

  it("is empty without coverage", () => {
    expect(voiceRows({ ...input, coverage: null })).toEqual([]);
  });
});
