import { chronology, documentLabel, partOf, storyThread } from "@/lib/explore/chronology";
import { buildExploration } from "@/lib/explore/exploration";
import { buildFigure, numberFindings } from "@/lib/explore/figure";
import { DEMO_EVENT, DEMO_EVENTS } from "@/lib/explore/fixtures/demo-event";
import { isOutletShown } from "@/lib/explore/layout/bubbles";
import type { RawExploration } from "@/lib/explore/input";
import { outletIndex, speakerIndex } from "@/lib/explore/lens-index";
import type { EventRelation } from "@/lib/types";

function clone(raw: RawExploration): RawExploration {
  return JSON.parse(JSON.stringify(raw));
}

/** The demo reduced to one Dutch outlet: what almost every real event looks like */
function oneOutlet(): RawExploration {
  const raw = clone(DEMO_EVENT);
  const keep = raw.articles.filter((article) => article.source_name === "De Telegraaf" || article.is_international);
  raw.articles = keep;
  return raw;
}

describe("speakers in the demo", () => {
  const exploration = buildExploration(DEMO_EVENT);
  const { speakers } = exploration;

  it("puts an outlet's own claim on the outlet and a quoted person's claim on the person", () => {
    const own = speakers.ownClaims.get("telegraaf") ?? [];
    const ownClaim = exploration.findingById.get(own[0]);
    expect(ownClaim?.body.type === "claim" && ownClaim.body.claim.claim).toContain("miljoenen");
    const verbeek = speakers.speakers.find((speaker) => speaker.name === "Anouk Verbeek");
    expect(verbeek?.outletKey).toBe("telegraaf");
    expect(verbeek?.role).toBe("wethouder");
    expect(verbeek?.claimIds).toHaveLength(1);
    expect(speakers.claimAnchor.get(verbeek!.claimIds[0])).toEqual({ kind: "speaker", id: verbeek!.id });
  });

  it("merges authorities with their role and interests and never lists an outlet as a speaker", () => {
    const nordvind = speakers.speakers.find((speaker) => speaker.name === "NordVind");
    expect(nordvind?.role).toBe("bedrijf");
    expect(nordvind?.interest).toBe(true);
    const outletNames = new Set(exploration.input.outlets.map((outlet) => outlet.name));
    expect(speakers.speakers.some((speaker) => outletNames.has(speaker.name))).toBe(false);
  });
});

describe("figure", () => {
  const exploration = buildExploration(DEMO_EVENT);

  it("groups by perspective with three or more Dutch outlets, and always shows the missing voices", () => {
    const figure = buildFigure(exploration, (outlet) => isOutletShown(outlet));
    expect(figure.mode).toBe("perInvalshoek");
    expect(figure.groups.filter((group) => group.kind === "perspective")).toHaveLength(3);
    const missing = figure.groups.find((group) => group.kind === "missing");
    expect(missing?.ghosts.map((ghost) => ghost.label)).toContain("Boeren op de polder");
    expect(figure.groups.some((group) => group.kind === "foreign")).toBe(false);
    // Speakers are avatars there, so their claim markers move to the outlet balloon
    const telegraaf = figure.markers.get("outlet:telegraaf") ?? [];
    expect(telegraaf.map((marker) => marker.type)).toEqual(expect.arrayContaining(["claim"]));
    expect(telegraaf.length).toBeGreaterThan((numberFindings(exploration).markers.get("outlet:telegraaf") ?? []).length);
  });

  it("puts an outlet once in the picture: in the perspective most of its articles are in", () => {
    // Event 12055: De Dagelijkse Standaard stood in three of six groups, with its numbers at each
    const raw = clone(DEMO_EVENT);
    const [first, second] = raw.insight!.clusters!;
    const telegraaf = first.sources!.find((source) => source.stance?.startsWith("Wie nu nee zegt"))!;
    second.sources!.push({ ...telegraaf, stance: "Ook De Telegraaf noemt de zorgen over het geluid" });
    const once = buildFigure(buildExploration(raw), (outlet) => isOutletShown(outlet));
    const places = (figure: typeof once) =>
      figure.groups.filter((group) => group.kind === "perspective").flatMap((group) => group.outlets.filter((balloon) => balloon.outletKey === "telegraaf").map((balloon) => [group.key, balloon.text]));
    // Two of its articles in the first perspective, one in the second
    expect(places(once)).toEqual([["p:0", "Het omgevingsfonds maakt van Dijkerhoven een winnaar"]]);
    const ids = (once.markers.get("outlet:telegraaf") ?? []).map((marker) => marker.findingId);
    expect(new Set(ids).size).toBe(ids.length);

    // Most of its articles in the second: it stands there, with what it says there
    first.sources = first.sources!.filter((source) => source !== telegraaf);
    second.sources!.push({ ...first.sources.find((source) => source.stance?.startsWith("Het omgevingsfonds"))!, stance: "Het fonds weegt niet op tegen het geluid" });
    const moved = buildFigure(buildExploration(raw), (outlet) => isOutletShown(outlet));
    expect(places(moved)).toEqual([["p:1", "Ook De Telegraaf noemt de zorgen over het geluid"]]);
  });

  it("stands in the first of two perspectives with as many of its articles, and leaves out a perspective without outlets", () => {
    const raw = clone(DEMO_EVENT);
    const clusters = raw.insight!.clusters!;
    const volkskrant = clusters[1].sources!.find((source) => source.stance?.startsWith("Klimaatwinst"))!;
    clusters.push({ ...clusters[1], label: "Lezers oordelen hard", sources: [{ ...volkskrant, stance: "Lezers zijn er klaar mee" }] });
    const figure = buildFigure(buildExploration(raw), (outlet) => isOutletShown(outlet));
    const drawn = figure.groups.filter((group) => group.kind === "perspective");
    expect(drawn.map((group) => group.key)).toEqual(["p:0", "p:1", "p:2"]);
    expect(drawn[1].outlets.map((balloon) => balloon.outletKey)).toContain("volkskrant");
    // The list under the picture still has every perspective
    expect(buildExploration(raw).byTab.get("invalshoeken")).toHaveLength(4);
  });

  it("groups two Dutch outlets by perspective too, named without the outlet", () => {
    const raw = clone(DEMO_EVENT);
    raw.articles = raw.articles.filter((article) => ["De Telegraaf", "de Volkskrant"].includes(article.source_name ?? "") || article.is_international);
    raw.insight!.clusters[0].label = "Telegraaf: economische kans voor het dorp";
    raw.insight!.clusters[1].label = "Berichtgeving de Volkskrant over natuur en gezondheid";
    const figure = buildFigure(buildExploration(raw), (outlet) => isOutletShown(outlet));
    expect(figure.mode).toBe("perInvalshoek");
    const perspectives = figure.groups.filter((group) => group.kind === "perspective");
    expect(perspectives.map((group) => [group.label, group.outlets.map((balloon) => balloon.outletKey)])).toEqual([
      ["Economische kans voor het dorp", ["telegraaf"]],
      ["Berichtgeving over natuur en gezondheid", ["volkskrant"]],
    ]);
    expect(figure.groups.some((group) => group.kind === "outlet")).toBe(false);
  });

  it("draws one group with its speakers for a single Dutch outlet", () => {
    const single = buildExploration(oneOutlet());
    const figure = buildFigure(single, (outlet) => isOutletShown(outlet));
    expect(figure.mode).toBe("perBron");
    const group = figure.groups.find((item) => item.kind === "outlet");
    expect(group?.label).toBe("De Telegraaf");
    expect(group?.meta?.tone).toBe("geruststellend");
    expect(group?.speakers.map((speaker) => speaker.name)).toContain("Anouk Verbeek");
    expect(group?.outlets[0].textKind).toBe("stance");
  });

  it("shows the outlet's own headline when no summary sentence names it", () => {
    // Event 7955: De Telegraaf joined while the analysis ran, so the summary only named AD
    const raw = oneOutlet();
    raw.insight!.clusters = [];
    raw.insight!.summary = "Windpark Dijkerhoven\n\nDe gemeenteraad heeft ingestemd met een windpark.";
    const figure = buildFigure(buildExploration(raw), (outlet) => isOutletShown(outlet));
    const balloon = figure.groups.find((item) => item.kind === "outlet")?.outlets[0];
    expect(balloon).toMatchObject({ textKind: "headline", text: "Windpark levert Dijkerhoven miljoenen op" });
  });

  it("adds foreign outlets with their Dutch gist only when chosen", () => {
    const shown = (outlet: { key: string; isInternational: boolean }) => isOutletShown(outlet, { added: ["dw"], removed: [] });
    const figure = buildFigure(exploration, shown);
    const foreign = figure.groups.find((group) => group.kind === "foreign");
    expect(foreign?.outlets.map((outlet) => outlet.outletKey)).toEqual(["dw"]);
    expect(foreign?.outlets[0].textKind).toBe("digest");
  });

  it("puts a foreign paper the analysis read as a source in its angle, with its stance (Story 14.57)", () => {
    const raw = clone(DEMO_EVENT);
    const dw = raw.articles.find((article) => article.source_name === "DW")!;
    raw.insight!.clusters![0].sources.push({
      title: dw.title,
      url: dw.url,
      spectrum: "internationaal",
      stance: "NordVind breidt uit in Nederland",
    });
    // In the picture without being chosen, like a Dutch outlet
    const figure = buildFigure(buildExploration(raw), (outlet) => isOutletShown(outlet));
    const angle = figure.groups.find((group) => group.kind === "perspective" && group.label === "Economische kans voor het dorp");
    const balloon = angle?.outlets.find((outlet) => outlet.outletKey === "dw");
    expect(balloon).toMatchObject({ textKind: "stance", text: "NordVind breidt uit in Nederland" });
    // After the Dutch outlets, and no longer under "Buitenland"
    expect(angle?.outlets.at(-1)?.outletKey).toBe("dw");
    expect(figure.groups.some((group) => group.kind === "foreign")).toBe(false);
  });

  it("numbers markers once per event, independent of the outlets shown", () => {
    const all = buildFigure(exploration, () => true).numbers;
    const few = buildFigure(exploration, (outlet) => outlet.key === "nos").numbers;
    expect(Array.from(few.entries())).toEqual(Array.from(all.entries()));
    const values = Array.from(all.values());
    expect(new Set(values).size).toBe(values.length);
    expect(Math.min(...values)).toBe(1);
  });

  it("draws contradiction lines only between outlets in the picture", () => {
    expect(buildFigure(exploration, () => true).contradictions.length).toBeGreaterThan(0);
    const one = buildFigure(exploration, (outlet) => outlet.key === "nos");
    expect(one.contradictions).toHaveLength(0);
    expect(one.contradictionNotes.size).toBe(0);
  });

  it("draws a contradiction line only between balloons right next to each other, never across others", () => {
    const figure = buildFigure(exploration, () => true);
    expect(figure.mode).toBe("perInvalshoek");
    for (const line of figure.contradictions) {
      const anchors = figure.groups.find((group) => group.key === line.group)?.outlets.map((balloon) => balloon.anchor) ?? [];
      const [a, b] = [anchors.indexOf(line.from), anchors.indexOf(line.to)];
      expect(a).toBeGreaterThanOrEqual(0);
      expect(b).toBeGreaterThanOrEqual(0);
      // Two columns: side by side in one row, or one under the other
      expect((Math.abs(a - b) === 1 && Math.floor(a / 2) === Math.floor(b / 2)) || Math.abs(a - b) === 2).toBe(true);
    }
    // AD and NOS stand side by side: a line, labelled with who and what
    expect(figure.contradictions).toEqual([
      expect.objectContaining({ group: "p:1", from: "outlet:ad", to: "outlet:nos", between: ["AD", "NOS"], topic: "Hoeveel turbines komen er?", lead: true }),
    ]);
  });

  it("puts a contradiction whose sides stand apart on each balloon, with who it contradicts", () => {
    const figure = buildFigure(exploration, () => true);
    const notes = (key: string) => (figure.contradictionNotes.get(key) ?? []).map((note) => [note.number, note.against]);
    // NU.nl is on the side of NOS about the turbines, a perspective away from AD; and contradicts NOS about the noise study
    const turbines = figure.contradictions[0].number;
    expect(notes("p:0|outlet:nu-nl")).toEqual([
      [turbines, ["AD"]],
      [turbines + 1, ["NOS"]],
    ]);
    expect(notes("p:1|outlet:nos")).toEqual([[turbines + 1, ["NU.nl"]]]);
    // The ends of the line carry no note of their own, and nothing is put on an outlet that is no side
    expect(figure.contradictionNotes.has("p:1|outlet:ad")).toBe(false);
    expect(figure.contradictionNotes.has("p:0|outlet:telegraaf")).toBe(false);
    // The picture scrolls to one place per contradiction
    const leads = [...figure.contradictions, ...Array.from(figure.contradictionNotes.values()).flat()].filter((item) => item.lead);
    expect(leads.map((item) => item.findingId).sort()).toEqual(Array.from(new Set(leads.map((item) => item.findingId))).sort());
    expect(leads).toHaveLength(2);
  });
});

describe("in dit nieuws", () => {
  const exploration = buildExploration(DEMO_EVENT);

  it("gives one line per tab with content for an outlet", () => {
    const lines = outletIndex(exploration, "telegraaf");
    const tabs = lines.map((line) => line.tab);
    expect(tabs).toEqual(expect.arrayContaining(["klopt", "stemmen", "gebracht"]));
    expect(lines.find((line) => line.tab === "klopt")?.text).toMatch(/claim/);
    expect(lines.every((line) => line.text.length > 0)).toBe(true);
  });

  it("lists a speaker's claims and role", () => {
    const nordvind = exploration.speakers.speakers.find((speaker) => speaker.name === "NordVind")!;
    expect(speakerIndex(exploration, nordvind).map((line) => line.tab)).toContain("stemmen");
  });
});

describe("chronology and story thread", () => {
  const relation = (id: number, firstSeen: string, reasons: EventRelation["reasons"]): EventRelation => ({
    related_event_id: id,
    score: 0.5,
    reasons,
    related_title: `**Titel ${id}**`,
    related_first_seen_at: firstSeen,
  });
  const person = (name: string) => ({ type: "entity" as const, key: `person:${name}`, name, kind: "person" as const });
  const place = (name: string) => ({ type: "entity" as const, key: `place:${name}`, name, kind: "place" as const });

  it("splits relations into the same story (earlier, alongside, later); one shared name is not the story", () => {
    const raw = clone(DEMO_EVENT);
    raw.relations = [
      relation(1, "2026-09-20T10:00:00Z", [person("Anouk Verbeek"), place("Dijkerhoven")]),
      relation(2, "2026-09-28T12:00:00Z", [person("Anouk Verbeek"), person("Henk de Boer")]),
      relation(3, "2026-10-05T10:00:00Z", [person("Anouk Verbeek"), place("Dijkerhoven")]),
      relation(4, "2026-03-01T10:00:00Z", [person("Anouk Verbeek")]),
      relation(5, "2026-09-28T12:00:00Z", [{ type: "category", value: "politics" }, { type: "topic", similarity: 0.9 }]),
    ];
    const thread = storyThread(buildExploration(raw).input);
    expect(thread.earlier.map((item) => item.eventId)).toEqual([1]);
    expect(thread.alongside.map((item) => item.eventId)).toEqual([2]);
    expect(thread.later.map((item) => item.eventId)).toEqual([3]);
    expect(thread.earlier[0].title).toBe("Titel 1");
  });

  it("puts the story before, this news and the story after on one axis", () => {
    const { before, rows, after } = chronology(buildExploration(DEMO_EVENT).input);
    // 2019 and March 2025 are background, then the plan of 20 September (an earlier episode)
    expect(before.map((row) => (row.kind === "episode" ? row.episode.eventId : row.kind === "moment" ? row.headline.slice(0, 20) : null))).toEqual([
      "Provincie wijst de p",
      "NordVind presenteert",
      -2,
    ]);
    expect(rows.some((row) => row.kind === "publication")).toBe(true);
    expect(rows.filter((row) => row.kind === "moment")).toHaveLength(4);
    expect(after.map((row) => row.kind === "episode" && row.episode.eventId)).toEqual([-3]);
    for (const list of [before, rows, after]) {
      const times = list.map((row) => row.t);
      expect([...times].sort((a, b) => a - b)).toEqual(times);
    }
  });

  it("puts documents from Bron at their own date, before or after this news (Story 14.29)", () => {
    const raw = clone(DEMO_EVENT);
    raw.documents = [
      { term: "windpark", source: "openbesluitvorming", title: "Raadsvoorstel windpark", url: "https://a.nl/1", published_at: "2025-06-01T09:00:00Z", location: "Hollands Kroon" },
      { term: "windpark", source: "poliflw", title: "Windpark nu stoppen", url: "https://a.nl/2", published_at: "2027-01-10T09:00:00Z", location: null },
      { term: "windpark", source: "oor", title: "Windpark zonder datum", url: "https://a.nl/3", published_at: null },
    ];
    const { before, after } = chronology(buildExploration(raw).input);
    expect(before.filter((row) => row.kind === "document").map((row) => row.kind === "document" && row.document.url)).toEqual(["https://a.nl/1"]);
    expect(after.filter((row) => row.kind === "document").map((row) => row.kind === "document" && row.document.url)).toEqual(["https://a.nl/2"]);
    for (const list of [before, after]) {
      const times = list.map((row) => row.t);
      expect([...times].sort((a, b) => a - b)).toEqual(times);
    }
  });

  it("names where a document comes from", () => {
    expect(documentLabel({ source: "openbesluitvorming", location: "Rotterdam" })).toBe("Raadsstuk · Rotterdam");
    expect(documentLabel({ source: "oor", location: "Ministerie van Justitie en Veiligheid" })).toBe("Woo-stuk · Ministerie van Justitie en Veiligheid");
    expect(documentLabel({ source: "poliflw", location: " " })).toBe("Partijnieuws");
    expect(documentLabel({ source: "iets", location: null })).toBe("Overheidsstuk");
    // Story 14.31: Kamerstukken and linked pages carry their own kind
    expect(documentLabel({ source: "officielebekendmakingen", doc_type: "Motie", location: "Tweede Kamer" })).toBe("Motie · Tweede Kamer");
    expect(documentLabel({ source: "link", doc_type: null, location: "Rijksoverheid" })).toBe("Rijksoverheid");
    expect(documentLabel({ source: "link", doc_type: null, location: null })).toBe("Overheidsstuk");
  });

  it("names the outlets that link to a document (Story 14.31)", () => {
    const raw = clone(DEMO_EVENT);
    const brief = "https://zoek.officielebekendmakingen.nl/kst-32043-628.pdf";
    raw.articles = raw.articles.map((article, i) => (i < 2 ? { ...article, links: [brief] } : article));
    raw.documents = [
      { term: "", source: "officielebekendmakingen", doc_type: "Kamerbrief", title: "Openbaarmaking adviezen", url: brief, published_at: "2023-12-08T00:00:00Z", location: "Tweede Kamer" },
      { term: "windpark", source: "oor", title: "Windpark", url: "https://a.nl/1", published_at: "2025-06-01T09:00:00Z" },
    ];
    const input = buildExploration(raw).input;
    const documents = chronology(input).before.filter((row) => row.kind === "document");
    const linking = [...new Set(input.articles.filter((article) => article.links?.includes(brief)).map((article) => article.outletName))];
    expect(documents.map((row) => row.kind === "document" && row.linkedBy)).toEqual([linking, []]);
    expect(linking.length).toBeGreaterThan(0);
  });

  it("keeps every moment at its own date: what comes after this news goes after it", () => {
    const raw = clone(DEMO_EVENT);
    raw.relations = [];
    raw.insight!.timeline = [
      { time: "2027-04-01", headline: "In april 2027 zijn 7600 plekken nodig", sources: [], spectrum: "mainstream" },
      { time: "2027-01-01", headline: "In januari 2027 zijn 3600 plekken nodig", sources: [], spectrum: "mainstream" },
      { time: "2026-09-28T09:00:00Z", headline: "Stichting Stille Polder kondigt rechtszaak aan", sources: [], spectrum: "mainstream" },
    ];
    const { before, rows, after, span } = chronology(buildExploration(raw).input);
    expect(before).toEqual([]);
    expect(rows.filter((row) => row.kind === "moment").map((row) => row.kind === "moment" && row.headline)).toEqual([
      "Stichting Stille Polder kondigt rechtszaak aan",
    ]);
    expect(after.map((row) => row.kind === "moment" && row.headline)).toEqual([
      "In januari 2027 zijn 3600 plekken nodig",
      "In april 2027 zijn 7600 plekken nodig",
    ]);
    expect(partOf(span.start - 2 * 86_400_000, span)).toBe("before");
    expect(partOf(span.end, span)).toBe("news");
    expect(partOf(span.end + 2 * 86_400_000, span)).toBe("after");
  });
});

describe("the demo story", () => {
  it("links its news items into one story, without the other news of the alderman", () => {
    const thread = storyThread(buildExploration(DEMO_EVENT).input);
    expect(thread.earlier.map((item) => item.eventId)).toEqual([-2]);
    expect(thread.later.map((item) => item.eventId)).toEqual([-3]);
    expect(thread.alongside).toEqual([]);
    const later = storyThread(buildExploration(DEMO_EVENTS["demo-vervolg"]).input);
    expect(later.earlier.map((item) => item.eventId)).toEqual([-2, -1]);
  });

  it("shows the usual case in the later episode: one Dutch outlet with speakers, via, anonymous and old foreign coverage", () => {
    const exploration = buildExploration(DEMO_EVENTS["demo-vervolg"]);
    const figure = buildFigure(exploration, (outlet) => isOutletShown(outlet, { added: ["reuters", "dw"], removed: [] }));
    expect(figure.mode).toBe("perBron");
    const nos = figure.groups.find((group) => group.kind === "outlet");
    const names = nos?.speakers.map((speaker) => speaker.name) ?? [];
    expect(names).toEqual(expect.arrayContaining(["Joost Ravenhorst", "NordVind", "Anonieme bron", "Anouk Verbeek", "RIVM", "Ipsos I&O"]));
    expect(nos?.speakers.find((speaker) => speaker.name === "NordVind")?.via).toBe("ANP");
    expect(nos?.speakers.find((speaker) => speaker.name === "RIVM")?.interest).toBe(false);
    const foreign = figure.groups.find((group) => group.kind === "foreign");
    expect(foreign?.outlets.find((outlet) => outlet.outletKey === "reuters")?.offDate).toBeTruthy();
    expect(foreign?.outlets.find((outlet) => outlet.outletKey === "dw")?.offDate).toBeNull();
  });

  it("has more speakers in the main demo: anonymous, via ANP, a resident and the planning agency", () => {
    const { speakers } = buildExploration(DEMO_EVENT);
    const names = speakers.speakers.map((speaker) => speaker.name);
    expect(names).toEqual(expect.arrayContaining(["Anonieme bron", "Henk de Boer", "Marieke Brand", "RIVM", "Planbureau voor de Leefomgeving"]));
    expect(speakers.via.get("nu-nl")).toContain("ANP");
  });
});
