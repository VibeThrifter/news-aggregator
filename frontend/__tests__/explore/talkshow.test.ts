import { chronology } from "@/lib/explore/chronology";
import { buildExploration } from "@/lib/explore/exploration";
import { buildFigure } from "@/lib/explore/figure";
import { DEMO_EVENT } from "@/lib/explore/fixtures/demo-event";
import { parseTalkshow, type RawExploration } from "@/lib/explore/input";
import { getSourceFaviconUrl, getSourceLogo } from "@/lib/format";
import { clockLabel, speakerLabel, videoMoment } from "@/lib/explore/talkshow";

const clone = (raw: RawExploration): RawExploration => JSON.parse(JSON.stringify(raw));
const TALKSHOW = -114;

describe("Aan tafel (Story 14.46)", () => {
  it("reads a talk show part and its piece, and skips what is not one", () => {
    const part = parseTalkshow(
      { video_id: "abc123DEF_-", start: 12.7, programme: "Buitenhof", broadcaster: null, quotes: [{ speaker: null, role: null, gist: "Zegt iets.", t: 61 }, { gist: "" }] },
      "Eerste alinea.\n\nTweede alinea.",
    );
    expect(part).toMatchObject({ videoId: "abc123DEF_-", start: 12, programme: "Buitenhof", paragraphs: ["Eerste alinea.", "Tweede alinea."] });
    expect(part?.quotes).toEqual([{ speaker: null, role: null, gist: "Zegt iets.", quote: null, t: 61 }]);
    expect(parseTalkshow({ programme: "Buitenhof" }, null)).toBeNull();
    expect(parseTalkshow(null, "tekst")).toBeNull();
  });

  it("links to the moment and names the speaker, else the role, else a guest", () => {
    expect(videoMoment("abc", 245)).toBe("https://youtu.be/abc?t=245");
    expect(videoMoment("abc", 0)).toBe("https://youtu.be/abc");
    expect(clockLabel(245)).toBe("4:05");
    expect(clockLabel(3729)).toBe("1:02:09");
    expect(speakerLabel({ speaker: "Anouk Verbeek", role: "wethouder" })).toBe("Anouk Verbeek");
    expect(speakerLabel({ speaker: null, role: "de presentator" })).toBe("de presentator");
    expect(speakerLabel({ speaker: null, role: null })).toBe("een gast");
  });

  it("is a source like the others, also before the analysis read it", () => {
    const exploration = buildExploration(DEMO_EVENT);
    const { input } = exploration;
    expect(input.articles.some((article) => article.id === TALKSHOW && article.talkshow)).toBe(true);
    const outlet = input.outlets.find((one) => one.talkshow);
    expect([outlet?.name, outlet?.key]).toEqual(["Pauw & De Wit", "talkshow-pauw-de-wit"]);
    // Its own logo (the picture of its channel), not YouTube's
    expect(getSourceFaviconUrl("Pauw & De Wit")).toMatch(/^https:\/\/yt3\.googleusercontent\.com\//);
    expect(getSourceLogo("NOS")).toBeNull();
    expect(exploration.index.outlet("talkshow-pauw-de-wit")?.name).toBe("Pauw & De Wit");
    // In the picture among the newspapers (no group of its own), with the headline of its piece until
    // the analysis read it, and who spoke at the table (the statements with a name, a speaker once)
    const figure = buildFigure(exploration, () => true);
    const home = figure.groups.find((group) => group.outlets.some((balloon) => balloon.outletKey === "talkshow-pauw-de-wit"));
    expect(["outlet", "perspective", "unclassified"]).toContain(home?.kind);
    const balloon = home?.outlets.find((one) => one.outletKey === "talkshow-pauw-de-wit");
    expect(balloon?.textKind).toBe("headline");
    const table = home?.kind === "outlet" ? home.speakers : (balloon?.speakers ?? []);
    expect(table.map((speaker) => [speaker.name, speaker.role, speaker.quote, speaker.atTable])).toEqual([
      ["Anouk Verbeek", "wethouder", "Het omgevingsfonds levert het dorp jaarlijks miljoenen op.", { articleId: TALKSHOW, videoId: "demoDijker1", at: 132 }],
    ]);
    // Hidden with its outlet, like every other source
    const without = buildFigure(exploration, (one) => !one.talkshow);
    expect(without.groups.some((group) => group.outlets.some((one) => one.outletKey === "talkshow-pauw-de-wit"))).toBe(false);
    // Not a first reporter (it discusses the news), but a row of its own in the Tijdlijn
    const { rows } = chronology(input);
    expect(rows.some((row) => row.kind === "publication" && row.outletKey.startsWith("talkshow-"))).toBe(false);
    expect(rows.filter((row) => row.kind === "talkshow").map((row) => row.kind === "talkshow" && row.articleId)).toEqual([TALKSHOW]);
  });

  it("puts a talk show in the picture when the analysis cites its video", () => {
    const raw = clone(DEMO_EVENT);
    raw.insight!.timeline = [
      ...(raw.insight!.timeline ?? []),
      { time: "2026-09-29T17:30:00Z", headline: "Verbeek verdedigt het park op tv", sources: ["https://www.youtube.com/watch?v=demoDijker1"], spectrum: "mainstream" },
    ];
    const exploration = buildExploration(raw);
    expect(exploration.input.outlets.some((outlet) => outlet.talkshow)).toBe(true);
    // A link to the video without its start still finds the part
    expect(exploration.index.resolveUrl("https://youtu.be/demoDijker1").article?.id).toBe(TALKSHOW);
    const drawn = buildFigure(exploration, () => true).groups.flatMap((group) => group.outlets.map((balloon) => balloon.outletKey));
    expect(drawn.some((key) => key.startsWith("talkshow-"))).toBe(true);
  });
});
