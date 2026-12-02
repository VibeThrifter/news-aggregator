import { checkLine } from "@/components/admin/SourceSuggestions";
import { suggestionDomain, type SourceSuggestionAdmin } from "@/lib/source-suggestions";

function item(overrides: Partial<SourceSuggestionAdmin> = {}): SourceSuggestionAdmin {
  return {
    domain: "ftm.nl",
    votes: 3,
    status: "open",
    checked_at: "2026-11-20T10:00:00Z",
    reachable: true,
    feed_url: "https://www.ftm.nl/feed",
    feed_items: 20,
    text_words: 900,
    check_note: null,
    created_at: "2026-11-20T09:00:00Z",
    notes: [],
    ...overrides,
  };
}

describe("suggestionDomain", () => {
  it("takes the domain out of what a reader typed", () => {
    expect(suggestionDomain("ftm.nl")).toBe("ftm.nl");
    expect(suggestionDomain("  https://www.FTM.nl/artikelen?x=1 ")).toBe("ftm.nl");
    expect(suggestionDomain("http://nieuws.example.co.uk:443/")).toBe("nieuws.example.co.uk");
    expect(suggestionDomain("de-correspondent.nl.")).toBe("de-correspondent.nl");
  });

  it("refuses what is no web address", () => {
    expect(suggestionDomain("Follow the Money")).toBeNull();
    expect(suggestionDomain("localhost")).toBeNull();
    expect(suggestionDomain("127.0.0.1")).toBeNull();
    expect(suggestionDomain("-krant.nl")).toBeNull();
    expect(suggestionDomain("")).toBeNull();
    expect(suggestionDomain(`${"a".repeat(120)}.nl`)).toBeNull();
  });
});

describe("checkLine", () => {
  it("says what the backend found", () => {
    expect(checkLine(item())).toBe("Feed met 20 artikelen; tekst leesbaar (900 woorden)");
    expect(checkLine(item({ text_words: 60 }))).toContain("betaalmuur");
    expect(checkLine(item({ feed_url: null, feed_items: null, text_words: null }))).toContain("geen feed gevonden");
    expect(checkLine(item({ reachable: false, check_note: "de site antwoordt niet" }))).toBe("de site antwoordt niet");
    expect(checkLine(item({ checked_at: null }))).toContain("Nog niet gecontroleerd");
    expect(checkLine(item({ text_words: null, check_note: "het nieuwste artikel antwoordt niet", feed_items: 1 }))).toBe(
      "Feed met 1 artikel; het nieuwste artikel antwoordt niet",
    );
  });
});
