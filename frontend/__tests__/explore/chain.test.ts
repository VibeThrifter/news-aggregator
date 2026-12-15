import { articleVia, bursts, intake, originLine, sourceChain } from "@/lib/explore/chain";
import { buildExploration } from "@/lib/explore/exploration";
import type { RawExploration } from "@/lib/explore/input";

import RWANDA from "./fixtures/rwanda-11682.json";

const raw = (): RawExploration => JSON.parse(JSON.stringify(RWANDA)) as RawExploration;
const input = (r: RawExploration = raw()) => buildExploration(r).input;
const keyOf = (name: string) => input().outlets.find((outlet) => outlet.name === name)?.key;

describe("Van bron tot krant (Story 14.59), item 11682", () => {
  it("puts the steps in time, each with its evidence", () => {
    const steps = sourceChain(input());
    // The foreign press had it in the morning (Euronews 07:00), before the first Dutch article
    expect(steps[0].kind).toBe("buitenland");
    expect(steps[1].kind).toBe("eerst");
    expect(steps[1].title).toBe("Eerst in Nederland: De Dagelijkse Standaard");
    // Its own piece naming the NOS, no agency text
    expect(steps[1].note).toBe("Het artikel noemt NOS als bron.");
    expect(steps[1].evidence).toBe("staat er");
    for (let i = 1; i < steps.length; i++) {
      if (steps[i].t !== null && steps[i - 1].t !== null) expect(steps[i].t!).toBeGreaterThanOrEqual(steps[i - 1].t!);
    }
  });

  it("finds the seven outlets of 16:00-16:06 as one burst, the AD included", () => {
    const [burst] = bursts(input());
    expect(burst.outletKeys).toHaveLength(7);
    expect(burst.outletKeys).toContain(keyOf("AD"));
    const step = sourceChain(input()).find((item) => item.kind === "tegelijk");
    expect(step?.note).toBe("7 outlets binnen 6 minuten.");
    expect(step?.evidence).toBe("afgeleid");
    expect(step?.note).not.toMatch(/embargo/i);
  });

  it("names the release with who quotes it, and never claims the NOS had it before it was online", () => {
    const step = sourceChain(input()).find((item) => item.kind === "persbericht");
    expect(step?.title).toBe("Persbericht van Ministerie van Justitie en Veiligheid online");
    expect(step?.outletKeys).toEqual([keyOf("NOS")]);
    // The NOS article is of 16:00, but the app read it at 16:14, after the release (16:06)
    expect(step?.note).toBe("NOS heeft passages er woordelijk uit.");
  });

  it("says it was earlier only when the app read the text before the release", () => {
    const r = raw();
    const nos = r.articles.find((article) => article.id === 110187)!;
    nos.fetched_at = "2026-11-16T15:02:00+00:00";
    const step = sourceChain(input(r)).find((item) => item.kind === "persbericht");
    expect(step?.note).toBe("NOS had passages eruit al vóór het online stond.");
  });

  it("shows the ANP text, the NOS as a source, own contact and anonymous sources", () => {
    const steps = sourceChain(input());
    const agency = steps.find((step) => step.kind === "persbureau" && step.title === "Persbureau ANP");
    expect(agency?.outletKeys).toContain(keyOf("De Dagelijkse Standaard"));
    const nos = steps.find((step) => step.key === "via-NOS");
    expect(nos?.outletKeys).toEqual(expect.arrayContaining([keyOf("NOS"), keyOf("De Dagelijkse Standaard")]));
    expect(nos?.outside).toBeUndefined();
    expect(steps.find((step) => step.kind === "eigen")?.outletKeys).toContain(keyOf("NU.nl"));
    expect(steps.find((step) => step.kind === "anoniem")?.outletKeys).toEqual(expect.arrayContaining([keyOf("AD"), keyOf("Het Parool")]));
    // Older reporting (the VRT in September) is background, no step
    expect(steps.some((step) => step.key === "via-VRT")).toBe(false);
  });

  it("gives every outlet its strongest intake", () => {
    expect(intake(input(), keyOf("NOS")!)).toEqual({ kind: "persbericht", label: "via persbericht" });
    expect(intake(input(), keyOf("NU.nl")!)).toEqual({ kind: "eigen", label: "eigen navraag" });
    // "zei eerder tegen RTL Nieuws" is older contact: nothing known about how RTL got this news
    expect(intake(input(), keyOf("RTL Nieuws")!)).toBeNull();
    expect(intake(input(), keyOf("AD")!)).toEqual({ kind: "anoniem", label: "anonieme bronnen" });
    expect(intake(input(), keyOf("De Dagelijkse Standaard")!)?.label).toBe("via ANP");
  });

  it("puts the checked origin and the earlier item of the story first", () => {
    const r = raw();
    const nu = r.articles.find((article) => article.source_name === "NU.nl")!;
    r.insight = {
      query: "",
      generated_at: "2026-11-16T20:00:00Z",
      timeline: [],
      clusters: [],
      fallacies: [],
      frames: [],
      contradictions: [],
      origin: { wie: "Vijf regeringen en Rwanda", hoe: "persconferentie", zin: "In Wenen maakten de landen het bekend.", article_url: nu.url },
    };
    r.story = [
      { id: 11531, slug: null, summary: "Top in Wenen over terugkeerhub", first_seen_at: "2026-11-15T21:00:00+00:00", article_count: 2 },
      { id: 11682, slug: null, summary: "Rwanda", first_seen_at: r.event.first_seen_at, article_count: 29 },
    ];
    const steps = sourceChain(input(r));
    expect(steps[0].kind).toBe("oorsprong");
    expect(steps[0].quotes[0].outletName).toBe("NU.nl");
    expect(steps[1]).toMatchObject({ kind: "eerder", eventId: 11531 });
    expect(originLine(steps).origin).toBe("Vijf regeringen en Rwanda, persconferentie");
  });

  it("gives per article the pills of what it names", () => {
    expect(articleVia(input(), 110234)).toContain("noemt NOS");
    expect(articleVia(input(), 110234)).toContain("eerder: VRT");
  });

  it("is empty without articles", () => {
    const r = raw();
    r.articles = [];
    r.documents = [];
    expect(sourceChain(input(r))).toEqual([]);
  });
});
