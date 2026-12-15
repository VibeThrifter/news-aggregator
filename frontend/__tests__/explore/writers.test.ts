import type { ExploreInput } from "@/lib/explore/types";
import { behindParties } from "@/lib/explore/why";
import {
  formWriters,
  isPersonName,
  mergePaths,
  newsWriters,
  writerCandidates,
  writerFor,
  writerLabel,
  writerOutlets,
  writerPeople,
  writerRoutes,
  type NewsWriter,
} from "@/lib/explore/writers";
import type { PmEntity, PmMatch, PmNeighborhood, PmRelation } from "@/lib/types";

const rel = (id: number, source_id: number, target_id: number, relation_type: string, extra: Partial<PmRelation> = {}): PmRelation => ({
  id,
  source_id,
  target_id,
  relation_type,
  source_count: 1,
  ...extra,
});
const entity = (id: number, name: string, type: string, degree = 5): PmEntity => ({ id, name, type, degree });

// The owner's example: a NOS article by two writers (2026-12-15)
const input = {
  outlets: [
    { key: "nos", name: "NOS", profile: { pmEntityId: 11 } },
    { key: "geenstijl", name: "GeenStijl", profile: {} },
    { key: "nrc", name: "NRC", profile: { pmEntityId: 10 } },
  ],
  articles: [
    { id: 1, outletKey: "nos", outletName: "NOS" },
    { id: 2, outletKey: "geenstijl", outletName: "GeenStijl" },
    { id: 3, outletKey: "nos", outletName: "NOS" },
    { id: 4, outletKey: "nrc", outletName: "NRC" },
  ],
  entities: [],
  coverage: {
    voices: [],
    details: [],
    articles: {
      "1": {
        author: "Boris van der Spek",
        authors: [
          { name: "Boris van der Spek", role: "correspondent Mexico en Midden-Amerika", url: "https://nos.nl/auteur/boris" },
          { name: "Victoria Lamers Bocaranda", role: "redacteur Online" },
        ],
      },
      "2": { author: "Zorro" },
      "3": { authors: [{ name: "Boris van der Spek" }] },
      "4": { author: "Binnenlandredactie" },
    },
  },
} as unknown as ExploreInput;

describe("a writer's name (Story 14.60)", () => {
  it("is a person's name only when it can be one", () => {
    for (const name of ["Boris van der Spek", "Victoria Lamers Bocaranda", "A. Bakker", "Ap Dijksterhuis", "Jan-Peter de Groot"]) {
      expect([name, isPersonName(name)]).toEqual([name, true]);
    }
    const none = [
      "Zorro",
      "Binnenlandredactie",
      "onze Telesportredactie",
      "Redactie Dagelijkse Standaard",
      "ANP",
      "Reuters Staff",
      "Jan Jansen en Piet Pietersen",
      "Jan Jansen, Piet Pietersen",
      "door Jan Jansen",
      "Jan Jansen (ANP)",
      "Team 2026",
    ];
    for (const name of none) expect([name, isPersonName(name)]).toEqual([name, false]);
    // The outlet's own name is nobody
    expect(isPersonName("NOS Nieuws", "NOS")).toBe(false);
  });

  it("reads the writers of a form, a pen name as text, a bad link dropped", () => {
    expect(
      formWriters({
        authors: [
          { name: "Zorro" },
          { name: " Boris  van der Spek ", role: "correspondent", url: "javascript:alert(1)" },
          { name: "Boris van der Spek" },
          { name: "" },
        ],
      }),
    ).toEqual([
      { name: "Zorro", role: null, url: null, key: null },
      { name: "Boris van der Spek", role: "correspondent", url: null, key: "person:boris-van-der-spek" },
    ]);
    expect(formWriters({ words: 10 })).toEqual([]);
    expect(formWriters(undefined)).toEqual([]);
  });

  it("gathers every writer of the news who can be looked up, with his outlets and articles", () => {
    const writers = newsWriters(input);
    expect(writers.map((writer) => [writer.key, writer.role, writer.articleIds, writer.outlets.map((outlet) => [outlet.key, outlet.pmId])])).toEqual([
      ["person:boris-van-der-spek", "correspondent Mexico en Midden-Amerika", [1, 3], [["nos", 11]]],
      ["person:victoria-lamers-bocaranda", "redacteur Online", [1], [["nos", 11]]],
    ]);
    expect(writerLabel(writers[0])).toBe("Correspondent Mexico en Midden-Amerika bij NOS");
    expect(writerLabel({ role: null, outlets: [{ key: "nos", name: "NOS", pmId: 11 }] })).toBe("Schreef voor NOS");
  });

  it("knows when a panel is about the writer and when about the name in the text", () => {
    const writers = newsWriters(input);
    // Tapped in the NOS article's line
    expect(writerFor(writers, "person:boris-van-der-spek", "nos", true)?.name).toBe("Boris van der Spek");
    // Another outlet's line cannot open him
    expect(writerFor(writers, "person:boris-van-der-spek", "nrc", false)).toBeNull();
    // A shared link: the writer, unless the text names someone of that name
    expect(writerFor(writers, "person:boris-van-der-spek", null, false)?.key).toBe("person:boris-van-der-spek");
    expect(writerFor(writers, "boris-van-der-spek", null, true)).toBeNull();
    expect(writerFor(writers, "org:boris-van-der-spek", "nos", false)).toBeNull();
  });
});

describe("a writer in the propaganda model (Story 14.60)", () => {
  const boris = newsWriters(input)[0];
  const matches: PmMatch[] = [
    { alias: "boris-van-der-spek", entity_id: 500, name: "Boris van der Spek", type: "persoon", degree: 2 },
    { alias: "boris-van-der-spek", entity_id: 501, name: "Boris van der Spek BV", type: "bedrijf", degree: 1 },
    { alias: "van-der-spek", entity_id: 502, name: "M. van der Spek (wethouder Vijfheerenlanden)", type: "persoon", degree: 4 },
  ];
  const entities = [entity(11, "NOS", "omroep", 112), entity(88, "RTL Nieuws", "omroep", 13), entity(500, "Boris van der Spek", "persoon", 2), entity(502, "M. van der Spek (wethouder Vijfheerenlanden)", "persoon", 4)];
  const tie = (from: number, to: number) => ({ from, to, rank: 1, hops: 1, nodes: [from, to], relations: [1], historic: false, shared_with: [] });

  it("looks him up by his full name, never his surname, and takes what research linked", () => {
    expect(writerCandidates(boris, matches)).toEqual([500]);
    // Research may have linked a namesake: it is a candidate, the tie decides
    expect(writerCandidates(boris, matches, { pm_entity_id: 502 })).toEqual([500, 502]);
  });

  it("is the person only when that person has a tie with the outlet he wrote for", () => {
    const candidates = new Map([[boris.key, [500, 502]]]);
    expect(writerPeople([boris], candidates, { routes: [tie(11, 500)], entities }).get(boris.key)).toEqual({
      key: boris.key,
      personId: 500,
      name: "Boris van der Spek",
      degree: 2,
      outletIds: [11],
    });
    // No tie with the NOS: the name alone links nobody (the wethouder stays out)
    expect(writerPeople([boris], candidates, { routes: [], entities }).size).toBe(0);
    // A tie with another outlet than the one he wrote for
    expect(writerPeople([boris], candidates, { routes: [tie(88, 500)], entities }).size).toBe(0);
    // Two persons of his name at his outlet: the model cannot tell them apart from here
    expect(writerPeople([boris], candidates, { routes: [tie(11, 500), tie(11, 502)], entities }).size).toBe(0);
    // Without the lookup (database function missing) nobody
    expect(writerPeople([boris], candidates, null).size).toBe(0);
  });
});

describe("a writer under 'Wie zit erachter?' (Story 14.60)", () => {
  const writer = { key: "person:boris-van-der-spek", personId: 500, name: "Boris van der Spek", degree: 9, outletIds: [11] };
  const all = [
    entity(11, "NOS", "omroep", 112),
    entity(88, "RTL Nieuws", "omroep", 13),
    entity(500, "Boris van der Spek", "persoon", 9),
    entity(53, "VVD", "partij", 120),
    entity(600, "Stichting Mexico Nu", "stichting", 4),
    entity(601, "Gemeente Utrecht", "overheidsinstelling", 30),
    entity(602, "Lobbyclub", "lobbygroep", 8),
    entity(603, "Fonds Bijzondere Journalistieke Projecten", "fonds", 20),
    entity(604, "Ministerie van Buitenlandse Zaken", "overheidsinstelling", 60),
  ];
  const job = rel(1, 11, 500, "dienstverband");
  const hood = (relations: PmRelation[]): PmNeighborhood => ({ center: all[2], entities: all, relations: [job, ...relations], total: relations.length + 1, truncated: false });
  const lines = (relations: PmRelation[], writers: Map<number, number[]> | undefined = writerOutlets([writer])) =>
    behindParties(writerRoutes([writer], new Map([[500, hood(relations)]])), [11], undefined, undefined, writers).flatMap((party) =>
      party.lines.map((line) => [party.partyId, ...[...line.lead, ...line.last].map((step) => step.relation.id)]),
    );

  it("leaves out the writer with only newsroom jobs: he brings the news", () => {
    expect(lines([])).toEqual([]);
    // An earlier job at RTL Nieuws is a newsroom job too
    expect(lines([rel(2, 500, 88, "personeel", { active_until: "2020" })])).toEqual([]);
    // Contact is no tie: a ministry that is his source
    expect(lines([rel(3, 604, 500, "bron_van")])).toEqual([]);
  });

  it("shows his ties outside the newsroom under his outlet, the way a person with a place there stands", () => {
    // A board seat: "Stichting Mexico Nu heeft als bestuurder Boris van der Spek ↳ hij is in dienst van NOS"
    expect(lines([rel(4, 500, 600, "bestuurder")])).toEqual([[600, 4, 1]]);
    // A party membership, a lobby job
    expect(lines([rel(5, 500, 53, "lidmaatschap"), rel(6, 500, 602, "personeel")])).toEqual([
      [53, 5, 1],
      [602, 6, 1],
    ]);
  });

  it("counts every office and money of a writer, which for other persons say nothing", () => {
    const council = rel(7, 500, 601, "ambt", { functie: "gemeenteraadslid" });
    const fund = rel(8, 603, 500, "financiering");
    expect(lines([council, fund])).toEqual([
      [601, 7, 1],
      [603, 8, 1],
    ]);
    // The same person when he is not a writer of this news: one of many seats, money is no belonging
    expect(lines([council, fund], new Map())).toEqual([[500, 1]]);
  });

  it("shows his own place in the outlet when it is more than a newsroom job", () => {
    expect(lines([rel(9, 500, 11, "bestuurder")])).toEqual([[500, 9]]);
  });

  it("merges the writers' routes with the routes of the news", () => {
    const own = writerRoutes([writer], new Map([[500, hood([rel(4, 500, 600, "bestuurder")])]]));
    const news = { routes: [{ from: 11, to: 53, rank: 1, hops: 1, nodes: [11, 53], relations: [99], historic: false, shared_with: [] }], relations: [rel(99, 53, 11, "eigendom"), job], entities: all.slice(0, 4) };
    const merged = mergePaths(news, own);
    expect(merged?.routes).toHaveLength(news.routes.length + own.routes.length);
    expect(new Set(merged?.relations.map((relation) => relation.id))).toEqual(new Set([99, 1, 4]));
    expect(merged?.relations).toHaveLength(3);
    expect(mergePaths(news, { routes: [], relations: [], entities: [] })).toBe(news);
    expect(mergePaths(null, own)).toBe(own);
  });

  it("does nothing without his neighbourhood", () => {
    expect(writerRoutes([writer], new Map()).routes).toEqual([]);
    expect(writerRoutes([writer], new Map([[500, null]])).routes).toEqual([]);
  });

  it("keeps the order of the outlets a writer wrote for", () => {
    const two: NewsWriter = { key: "person:a-b", name: "A B", role: null, url: null, articleIds: [1, 2], outlets: [{ key: "nos", name: "NOS", pmId: 11 }, { key: "nrc", name: "NRC", pmId: 10 }] };
    expect(writerLabel(two)).toBe("Schreef voor NOS en NRC");
  });
});
