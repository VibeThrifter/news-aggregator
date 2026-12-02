import {
  RULES,
  hearingGroups,
  ownVoiceLines,
  sameParty,
  standardsByArticle,
  standardsMarks,
} from "@/lib/explore/standards";
import type { ArticleStandards } from "@/lib/types";

const telegraaf: ArticleStandards = {
  article_id: 1,
  article_url: "https://www.telegraaf.nl/nieuws/1",
  source: "De Telegraaf",
  soort: "nieuws",
  wederhoor: [
    { zin: "Oud-medewerkers beschuldigen directeur Jan de Vries van intimidatie", wie: "Jan de Vries", door: "oud-medewerkers", reactie: "nee" },
  ],
  mening_eigen_stem: [{ zin: "Het is een schandalige gang van zaken", oordeel: "schandalig" }],
};

const nos: ArticleStandards = {
  article_id: 2,
  article_url: "https://nos.nl/artikel/2",
  source: "NOS",
  soort: "nieuws",
  wederhoor: [
    {
      zin: "De Vries wordt intimidatie verweten",
      wie: "De Vries",
      door: "oud-medewerkers",
      reactie: "ja",
      reactie_zin: "De Vries noemt de verwijten volstrekt onjuist",
    },
  ],
  mening_eigen_stem: [],
  rectificatie: "In een eerdere versie van dit artikel stond een verkeerde datum.",
};

describe("standardsByArticle", () => {
  it("keeps well-formed entries by article id and drops broken findings", () => {
    const map = standardsByArticle({
      maatstaven: [
        telegraaf,
        { ...nos, wederhoor: [{ zin: "", wie: "X", reactie: "ja" }, ...nos.wederhoor] },
        // nothing left after the checks
        { article_id: 3, article_url: "x", soort: "nieuws", wederhoor: [{ zin: "a b c d", wie: "Y", reactie: "misschien" as never }], mening_eigen_stem: [] },
        { article_url: "no id" } as never,
      ],
    });
    expect([...map.keys()]).toEqual([1, 2]);
    expect(map.get(2)?.wederhoor).toHaveLength(1);
    expect(map.get(2)?.rectificatie).toMatch(/eerdere versie/);
  });

  it("handles an analysis without maatstaven", () => {
    expect(standardsByArticle(null).size).toBe(0);
    expect(standardsByArticle({}).size).toBe(0);
  });
});

describe("sameParty", () => {
  it("matches a short form of a name, not another person", () => {
    expect(sameParty("Jan de Vries", "De Vries")).toBe(true);
    expect(sameParty("De Vries", "Jan de Vries")).toBe(true);
    expect(sameParty("Jan de Vries", "Piet de Jong")).toBe(false);
    expect(sameParty("de", "de")).toBe(false);
  });
});

describe("standardsMarks", () => {
  it("names what the text shows, with the reaction elsewhere for a missing one", () => {
    const marks = standardsMarks(telegraaf, [telegraaf, nos]);
    expect(marks.map((mark) => [mark.kind, mark.ok, mark.label])).toEqual([
      ["wederhoor", false, "Geen reactie van Jan de Vries"],
      ["mening", false, "Mening in eigen stem"],
    ]);
    expect(marks[0].elsewhere).toEqual({
      source: "NOS",
      wie: "De Vries",
      accusation: "De Vries wordt intimidatie verweten",
      sentence: "De Vries noemt de verwijten volstrekt onjuist",
      reactie: "ja",
    });
    expect(marks[1].sentences).toEqual(["Het is een schandalige gang van zaken"]);
  });

  it("shows a reaction and a correction as met, with their sentences", () => {
    const marks = standardsMarks(nos, [telegraaf, nos]);
    expect(marks.map((mark) => [mark.kind, mark.ok, mark.label])).toEqual([
      ["wederhoor", true, "De Vries reageert"],
      ["rectificatie", true, "Rectificeert"],
    ]);
    expect(marks[0].sentences).toHaveLength(2);
    expect(marks[0].elsewhere).toBeUndefined();
  });

  it("does not take a reaction from the same outlet as elsewhere", () => {
    const sameOutlet = { ...nos, article_id: 5, source: "De Telegraaf" };
    expect(standardsMarks(telegraaf, [telegraaf, sameOutlet])[0].elsewhere).toBeUndefined();
  });
});

describe("hearingGroups", () => {
  it("groups the accused over the outlets, missing reactions first", () => {
    const other: ArticleStandards = {
      article_id: 4,
      article_url: "https://ad.nl/4",
      source: "AD",
      soort: "nieuws",
      wederhoor: [{ zin: "Het ministerie wist ervan", wie: "het ministerie", reactie: "weigert", reactie_zin: "Het ministerie wil niet reageren" }],
      mening_eigen_stem: [],
    };
    const groups = hearingGroups([other, telegraaf, nos]);
    expect(groups.map((group) => [group.wie, group.missing, group.lines.map((line) => line.source)])).toEqual([
      ["Jan de Vries", 1, ["De Telegraaf", "NOS"]],
      ["het ministerie", 0, ["AD"]],
    ]);
  });
});

describe("ownVoiceLines", () => {
  it("lists the judgements with their outlet", () => {
    expect(ownVoiceLines([telegraaf, nos])).toEqual([
      { articleId: 1, source: "De Telegraaf", zin: "Het is een schandalige gang van zaken", oordeel: "schandalig" },
    ]);
  });
});

describe("RULES", () => {
  it("quotes the Leidraad word for word", () => {
    expect(RULES.wederhoor.text).toContain("bij voorkeur in dezelfde publicatie");
    expect(RULES.mening.code).toBe("C");
  });
});
