import { articleFormHead, articleFormLine, numberLines, verbLines, verbWord, voiceRows, type EventCoverage } from "@/lib/explore/texts";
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

describe("the writers' line (Story 14.60)", () => {
  const nos = { id: 7, outletName: "NOS", outletKey: "nos" };
  const lineOf = (form: Record<string, unknown>) =>
    articleFormLine({ articles: [nos], coverage: { voices: [], details: [], articles: { "7": form } } } as unknown as ExploreInput, 7);

  it("gives every writer with his function", () => {
    expect(
      lineOf({
        words: 812,
        kind: "nieuws",
        author: "Boris van der Spek",
        authors: [
          { name: "Boris van der Spek", role: "correspondent Mexico en Midden-Amerika", url: "https://nos.nl/auteur/boris-van-der-spek" },
          { name: "Victoria Lamers Bocaranda", role: "redacteur Online" },
        ],
      }),
    ).toBe("nieuws · 812 woorden · Boris van der Spek, correspondent Mexico en Midden-Amerika · Victoria Lamers Bocaranda, redacteur Online");
  });

  it("reads an older row with only the first name, and a row with neither", () => {
    expect(lineOf({ words: 300, author: "Jan Jansen" })).toBe("300 woorden · Jan Jansen");
    expect(lineOf({ words: 300 })).toBe("300 woorden");
    expect(lineOf({ authors: [] })).toBeNull();
    // An empty list next to an older name: the name still stands
    expect(lineOf({ author: "Jan Jansen", authors: [] })).toBe("Jan Jansen");
  });

  it("keeps the head without the writers for the tappable line", () => {
    const withWriters = { articles: [nos], coverage: { voices: [], details: [], articles: { "7": { kind: "column", words: 640, author: "A. Bakker" } } } } as unknown as ExploreInput;
    expect(articleFormHead(withWriters, 7)).toBe("column · 640 woorden");
    expect(articleFormHead(withWriters, 8)).toBeNull();
  });
});
