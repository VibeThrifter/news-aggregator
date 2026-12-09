import { isNearby, nearbyNews, type SourcedRelation } from "@/lib/explore/nearby";
import type { RelationReason } from "@/lib/types";

const person = (name: string): RelationReason => ({ type: "entity", key: `person:${name}`, name, kind: "person" });
const place = (name: string): RelationReason => ({ type: "entity", key: `place:${name}`, name, kind: "place" });
const topic = (similarity: number): RelationReason => ({ type: "topic", similarity });
const country = (iso: string): RelationReason => ({ type: "country", iso });

function relation(from: number, id: number, score: number, title: string, day: string, reasons: RelationReason[]): SourcedRelation {
  return {
    event_id: from,
    related_event_id: id,
    score,
    reasons,
    related_slug: `item-${id}`,
    related_title: title,
    related_first_seen_at: `${day}T09:00:00Z`,
    related_article_count: 3,
  };
}

const span = { start: Date.parse("2026-11-16T08:00:00Z"), end: Date.parse("2026-11-19T20:00:00Z") };

describe("isNearby", () => {
  it("takes a close text with one shared name", () => {
    expect(isNearby(relation(1, 2, 0.6, "Geen details over rol Destinus", "2026-11-18", [place("Krim"), country("RU"), topic(0.77)]))).toBe(true);
  });
  it("takes two shared names with a person", () => {
    expect(isNearby(relation(1, 2, 0.5, "x", "2026-11-18", [person("Poetin"), place("Krim"), topic(0.6)]))).toBe(true);
  });
  it("leaves out countries and theme alone", () => {
    expect(isNearby(relation(1, 2, 0.5, "Oorlog gaat door", "2026-10-18", [country("RU"), country("UA"), topic(0.73)]))).toBe(false);
  });
});

describe("nearbyNews", () => {
  const relations = [
    relation(10, 20, 0.65, "Wapenbedrijf Destinus claimt aanval op Krimbrug", "2026-11-18", [person("Fabian Hoffmann"), place("Valkenburg"), topic(0.82)]),
    relation(10, 21, 0.6, "Geen details bekend over rol Destinus", "2026-11-18", [place("Krim"), topic(0.77)]),
    relation(11, 21, 0.63, "Geen details bekend over rol Destinus", "2026-11-18", [place("Krim"), topic(0.88)]),
    relation(12, 21, 0.5, "Geen details bekend over rol Destinus", "2026-11-18", [place("Krim"), topic(0.8)]),
    relation(10, 30, 0.6, "Rusland vraagt of Nederland meedoet", "2026-11-18", [person("Poetin"), place("Krim"), topic(0.9)]),
    relation(10, 40, 0.57, "Yeşilgöz noemt Rusland 'onze vijand'", "2026-10-08", [person("Yeşilgöz"), place("Rusland"), topic(0.84)]),
    relation(11, 41, 0.56, "Yesilgöz noemt Rusland 'onze vijand'", "2026-10-08", [person("Yesilgöz"), place("Rusland"), topic(0.89)]),
    relation(10, 50, 0.52, "Rusland beschuldigt Oekraïne van aanval op Poetin-woning", "2025-12-29", [person("Poetin"), place("Moskou"), topic(0.76)]),
    relation(10, 60, 0.49, "Oorlog gaat door ondanks vredesgesprekken", "2026-10-18", [country("RU"), topic(0.73)]),
  ];

  it("leaves out the story, ranks what lies near several items first and splits by time", () => {
    const result = nearbyNews(relations, { exclude: new Set([10, 11, 12, 30]), span });
    expect(result.near.map((item) => item.eventId)).toEqual([21, 20]);
    expect(result.further.map((item) => item.eventId)).toEqual([40, 50]);
  });

  it("drops what cannot be opened", () => {
    const result = nearbyNews(relations, { exclude: new Set([10]), span, existing: new Set([20, 30]) });
    expect(result.near.map((item) => item.eventId)).toEqual([20, 30]);
    expect(result.further).toEqual([]);
  });
});
