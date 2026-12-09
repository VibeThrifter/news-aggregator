import {
  questionsOfKinds,
  researchFresh,
  researchLine,
  researchOutcome,
  researchRounds,
  researchRunning,
  roundLine,
  routeLabel,
  type EventQuestion,
  type ResearchFind,
  type ResearchRequest,
  type RouteTry,
} from "@/lib/research";

const NOW = Date.parse("2026-12-09T12:00:00Z");

function request(over: Partial<ResearchRequest>): ResearchRequest {
  return {
    id: 1,
    event_id: 7,
    status: "klaar",
    status_reason: null,
    questions: 0,
    found: 0,
    searched: 0,
    created_at: "2026-12-09T11:00:00Z",
    finished_at: "2026-12-09T11:05:00Z",
    ...over,
  };
}

const tried = (route: RouteTry["route"], found = 0): RouteTry => ({ route, found, at: "2026-12-09T11:02:00Z" });

const find = (source: string, over: Partial<ResearchFind> = {}): ResearchFind => ({
  route: "own",
  url: `https://example.nl/${source}`,
  title: "Een kop",
  source,
  note: "",
  kind: "artikel",
  added: false,
  ...over,
});

function question(over: Partial<EventQuestion>): EventQuestion {
  return {
    id: 1,
    event_id: 7,
    kind: "stem",
    question: "De vakbond",
    details: null,
    priority: 1,
    status: "niets",
    round: 1,
    routes: [],
    found: [],
    searched_at: "2026-12-09T11:02:00Z",
    ...over,
  };
}

describe("Doorzoeken in rondes", () => {
  it("runs while queued or busy", () => {
    expect(researchRunning(request({ status: "wachtrij" }))).toBe(true);
    expect(researchRunning(request({ status: "bezig" }))).toBe(true);
    expect(researchRunning(request({}))).toBe(false);
    expect(researchRunning(null)).toBe(false);
  });

  it("a finished round counts for a day, a failed one never", () => {
    expect(researchFresh(request({}), NOW)).toBe(true);
    expect(researchFresh(request({ finished_at: "2026-12-08T11:00:00Z" }), NOW)).toBe(false);
    expect(researchFresh(request({ status: "fout" }), NOW)).toBe(false);
  });

  it("says what the round brought", () => {
    expect(researchOutcome(request({ questions: 6, found: 2 }))).toBe("6 vragen nagezocht, 2 met een vondst.");
    expect(researchOutcome(request({ questions: 1, found: 0 }))).toBe("1 vraag nagezocht, 0 met een vondst.");
    expect(researchOutcome(request({ questions: 0, found: 0 }))).toBe("Er stond niets meer open.");
    expect(researchOutcome(request({ questions: null, found: null }))).toBe("Er stond niets meer open.");
  });

  it("names the places", () => {
    expect(routeLabel("own")).toBe("eigen artikelen");
    expect(routeLabel("documents")).toBe("stukken en persberichten");
    expect(routeLabel("posts")).toBe("X, Bluesky en Mastodon");
    expect(routeLabel("gemini")).toBe("Google");
    expect(routeLabel("iets nieuws")).toBe("iets nieuws");
  });

  it("says where something was found, every source once", () => {
    expect(researchLine(question({ status: "gevonden", found: [find("NOS")] }))).toBe("Nagezocht: gevonden bij NOS");
    expect(researchLine(question({ status: "gevonden", found: [find("NOS"), find("AD"), find("NOS")] }))).toBe("Nagezocht: gevonden bij NOS en AD");
    expect(researchLine(question({ status: "beantwoord", found: [find("NOS"), find("AD"), find("Rijksoverheid")] }))).toBe(
      "Nagezocht: gevonden bij NOS, AD en Rijksoverheid",
    );
  });

  it("falls back on the place when a find names no source", () => {
    expect(researchLine(question({ status: "gevonden", found: [find("")], routes: [tried("own"), tried("documents", 1)] }))).toBe(
      "Nagezocht: gevonden bij stukken en persberichten",
    );
    expect(researchLine(question({ status: "gevonden" }))).toBe("Nagezocht: gevonden");
  });

  it("counts the distinct places that brought nothing", () => {
    expect(researchLine(question({ routes: [tried("own"), tried("documents"), tried("gemini")] }))).toBe("Nagezocht op 3 plekken, niets gevonden");
    expect(researchLine(question({ routes: [tried("own"), tried("own")] }))).toBe("Nagezocht op 1 plek, niets gevonden");
    expect(researchLine(question({ routes: [] }))).toBe("Nagezocht, niets gevonden");
    expect(researchLine(question({ status: "open" }))).toBe("");
  });

  it("keeps the looked-up questions of the asked kinds", () => {
    const rows = [
      question({ id: 1, kind: "stem" }),
      question({ id: 2, kind: "bewering" }),
      question({ id: 3, kind: "context", status: "open" }),
      question({ id: 4, kind: "context", status: "gevonden" }),
      question({ id: 5, kind: "tegenspraak" }),
    ];
    expect(questionsOfKinds(rows, ["stem", "context"]).map((row) => row.id)).toEqual([1, 4]);
    expect(questionsOfKinds(rows, ["bewering", "tegenspraak"]).map((row) => row.id)).toEqual([2, 5]);
    expect(questionsOfKinds([], ["stem"])).toEqual([]);
  });

  it("gives one row per round at its latest moment", () => {
    const rounds = researchRounds([
      question({ id: 1, round: 2, searched_at: "2026-12-09T15:00:00Z", status: "gevonden" }),
      question({ id: 2, round: 1, searched_at: "2026-12-09T11:02:00Z" }),
      question({ id: 3, round: 1, searched_at: "2026-12-09T11:04:00Z", status: "beantwoord" }),
      question({ id: 4, round: 1, searched_at: "2026-12-09T11:03:00Z", status: "gevonden" }),
      question({ id: 5, round: 2, status: "open", searched_at: null }),
      question({ id: 6, round: 3, searched_at: null }),
    ]);
    expect(rounds).toEqual([
      { round: 1, t: Date.parse("2026-12-09T11:04:00Z"), questions: 3, found: 2 },
      { round: 2, t: Date.parse("2026-12-09T15:00:00Z"), questions: 1, found: 1 },
    ]);
    expect(roundLine(rounds[0])).toBe("Nagezocht: 3 vragen, 2 met een vondst");
    expect(roundLine(rounds[1])).toBe("Nagezocht: 1 vraag, 1 met een vondst");
    expect(researchRounds([])).toEqual([]);
  });
});
