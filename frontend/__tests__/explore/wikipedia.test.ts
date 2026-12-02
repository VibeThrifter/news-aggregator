import {
  contextWords,
  fitEvidence,
  isNamePage,
  isOneWordName,
  isWikidataId,
  newsText,
  parseWikidataSitelink,
  sentencesNaming,
  textsOf,
  type WikiSummary,
} from "@/lib/explore/wikipedia";

function page(title: string, description: string | null, extract: string, disambiguation = false): WikiSummary {
  return { lang: "nl", title, description, extract, thumbnail: null, url: `https://nl.wikipedia.org/wiki/${title}`, disambiguation };
}

// "OM eist twee maanden cel tegen Maurice de Hond" (2026-11-21): the klusjesman got the page of a namesake
const NEWS = [
  "OM eist twee maanden cel tegen Maurice de Hond",
  "Het Openbaar Ministerie heeft woensdag bij de rechtbank in Amsterdam twee maanden cel geëist tegen opiniepeiler Maurice de Hond (79).",
  "Volgens het OM heeft hij zich schuldig gemaakt aan smaad en smaadschrift in uitlatingen over de zogeheten klusjesman Michael de Jong in de Deventer moordzaak.",
  "Het OM stelt dat De Hond De Jong nog steeds aanwijst als moordenaar. Louwes, de veroordeelde boekhouder, zat acht jaar vast voor de moord op weduwe Wittenberg.",
  "Een Amerikaanse zanger en gitarist trad op in Paradiso.",
].join("\n");

const GUITARIST = page(
  "Michael de Jong",
  "Nederlands zanger",
  "Michael de Jong was een Nederlands-Amerikaanse bluesgitarist, zanger en singer-songwriter.",
);
const PEILER = page("Maurice de Hond", "Nederlands ondernemer", "Maurice de Hond is een Nederlandse opiniepeiler en ondernemer.");
const SURNAME = page("De Jong", "achternaam", "De Jong is de achternaam die het meest voorkomt in Nederland.");
const CASE = page(
  "Deventer moordzaak",
  "moord op weduwe Wittenberg in 1999",
  "De Deventer moordzaak is de strafzaak na de moord op de 60-jarige weduwe Jacqueline Wittenberg in september 1999 te Deventer.",
);

function evidence(summary: WikiSummary, name: string, context = { news: NEWS }, person = true) {
  return fitEvidence(summary, contextWords(context, name, person), name);
}

describe("fitEvidence", () => {
  it("hides a namesake: words elsewhere in the news ('zanger') are not near the name", () => {
    expect(evidence(GUITARIST, "Michael de Jong")).toEqual([]);
  });

  it("shows the page that shares a word near the name (a compound counts)", () => {
    expect(evidence(PEILER, "Maurice de Hond")).toContain("opiniepeiler");
    expect(evidence(CASE, "Ernest Louwes").length).toBeGreaterThan(0);
  });

  it("counts what the propaganda model says about the name as near", () => {
    const about = { about: "Peiler en commentator", news: "" };
    expect(evidence(PEILER, "Maurice de Hond", about)).toContain("opiniepeiler");
  });

  it("does not count the name itself or a nationality", () => {
    const own = page("Michael de Jong", "Amerikaans", "Michael de Jong is een Amerikaanse Michael de Jong.");
    expect(evidence(own, "Michael de Jong", { news: "Michael de Jong, een Amerikaan, zweeg." })).toEqual([]);
  });

  it("needs three words that are rare in the news when none is near the name", () => {
    const far = { news: "Een zanger, gitarist en songwriter trad op.\nMichael de Jong zweeg." };
    expect(evidence(GUITARIST, "Michael de Jong", far).length).toBeGreaterThanOrEqual(3);
    const analysis = { news: "De bron noemt het framing.\nMichael de Jong zweeg." };
    const framed = page("Michael de Jong", null, "Michael de Jong onderzocht framing en bronnen.");
    expect(evidence(framed, "Michael de Jong", analysis)).toEqual([]);
  });

  it("never shows a page about the name or a list of meanings", () => {
    expect(isNamePage(SURNAME)).toBe(true);
    expect(isNamePage(page("De Hond", "Wikimedia-doorverwijspagina", "De Hond kan verwijzen naar:", true))).toBe(true);
    expect(isNamePage(page("Masako", "Name list", "Masako is a feminine Japanese given name."))).toBe(true);
    expect(isNamePage(page("Smith", "surname", "Smith is a surname."))).toBe(true);
    expect(evidence(SURNAME, "De Jong", { news: `${NEWS}\nDe Jong is een achternaam.` })).toEqual([]);
    expect(isNamePage(PEILER)).toBe(false);
  });

  it("knows a name of one word", () => {
    expect(isOneWordName("Demi")).toBe(true);
    expect(isOneWordName(" Taghi ")).toBe(true);
    expect(isOneWordName("Michael de Jong")).toBe(false);
  });
});

describe("sentencesNaming", () => {
  it("finds the full name and, for a person, the capitalised surname as a word", () => {
    const text = "De jonge boer protesteert.\nHet OM stelt dat De Jong loog. Jongeren kijken toe. Michael de Jong zweeg.";
    expect(sentencesNaming(text, "Michael de Jong", true).split("\n")).toEqual(["Het OM stelt dat De Jong loog.", "Michael de Jong zweeg."]);
    expect(sentencesNaming(text, "Michael de Jong", false)).toBe("Michael de Jong zweeg.");
  });
});

describe("Wikidata link", () => {
  it("prefers the nl page, else en", () => {
    const both = { entities: { Q1: { sitelinks: { enwiki: { title: "Mark Rutte" }, nlwiki: { title: "Mark Rutte" } } } } };
    expect(parseWikidataSitelink(both, "Q1")).toEqual({ lang: "nl", title: "Mark Rutte" });
    const en = { entities: { Q2: { sitelinks: { enwiki: { title: "Ursula von der Leyen" } } } } };
    expect(parseWikidataSitelink(en, "Q2")).toEqual({ lang: "en", title: "Ursula von der Leyen" });
    expect(parseWikidataSitelink({ entities: { Q3: { sitelinks: {} } } }, "Q3")).toBeNull();
    expect(parseWikidataSitelink(null, "Q3")).toBeNull();
  });

  it("only takes an item id", () => {
    expect(isWikidataId("Q57792")).toBe(true);
    expect(isWikidataId("57792")).toBe(false);
    expect(isWikidataId(null)).toBe(false);
  });
});

describe("newsText", () => {
  it("reads title, headlines, gists and every text of the analysis, not its links", () => {
    expect(textsOf({ a: ["x", { b: "y", article_url: "z", c: "https://example.org" }] })).toEqual(["x", "y"]);
    const text = newsText({
      event: { title: "Titel" } as never,
      articles: [{ title: "Kop", digest: { text: "Kern", basis: "text" } } as never],
      insight: { summary: "Samenvatting", authority_analysis: [{ actual_role: "Rol", article_url: "https://x" }] } as never,
    });
    expect(text.split("\n")).toEqual(["Titel", "Kop", "Kern", "Samenvatting", "Rol"]);
  });
});
