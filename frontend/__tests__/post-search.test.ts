import { postSearchFresh, postSearchOutcome, postSearchRunning, type PostSearch } from "@/lib/post-search";

const NOW = Date.parse("2026-12-08T12:00:00Z");

function search(over: Partial<PostSearch>): PostSearch {
  return {
    id: 1,
    event_id: 7,
    status: "klaar",
    status_reason: null,
    found: 0,
    kept: 0,
    posts: 0,
    created_at: "2026-12-08T11:00:00Z",
    finished_at: "2026-12-08T11:05:00Z",
    ...over,
  };
}

describe("Vind meer op X", () => {
  it("runs while queued or busy", () => {
    expect(postSearchRunning(search({ status: "wachtrij" }))).toBe(true);
    expect(postSearchRunning(search({ status: "bezig" }))).toBe(true);
    expect(postSearchRunning(search({}))).toBe(false);
    expect(postSearchRunning(null)).toBe(false);
  });

  it("a finished search counts for a day, a failed one never", () => {
    expect(postSearchFresh(search({}), NOW)).toBe(true);
    expect(postSearchFresh(search({ finished_at: "2026-12-07T11:00:00Z" }), NOW)).toBe(false);
    expect(postSearchFresh(search({ status: "fout" }), NOW)).toBe(false);
  });

  it("says what the search brought", () => {
    expect(postSearchOutcome(search({ found: 30, kept: 3 }))).toBe("3 berichten gevonden.");
    expect(postSearchOutcome(search({ found: 30, kept: 1 }))).toBe("1 bericht gevonden.");
    expect(postSearchOutcome(search({ found: 30, kept: 0 }))).toBe("Niets gevonden dat iets toevoegt.");
    expect(postSearchOutcome(search({ found: 0, kept: 0 }))).toBe("Geen berichten gevonden.");
  });
});
