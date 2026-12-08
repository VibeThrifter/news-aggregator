import { chronology, documentLabel } from "@/lib/explore/chronology";
import { buildExploration } from "@/lib/explore/exploration";
import { buildFigure } from "@/lib/explore/figure";
import { DEMO_EVENT } from "@/lib/explore/fixtures/demo-event";
import type { RawExploration } from "@/lib/explore/input";
import { isOutletShown } from "@/lib/explore/layout/bubbles";
import { isPostDocument, postAnchor, postCountLabel, postHandle, postPlatforms, postsOf } from "@/lib/explore/posts";
import type { EventDocument } from "@/lib/types";

function clone(raw: RawExploration): RawExploration {
  return JSON.parse(JSON.stringify(raw));
}

const X_POST: EventDocument = {
  term: "",
  source: "x",
  doc_type: "Bericht op X",
  title: "Kabinet, ga de oppositie nu niet wéér vertellen hoe het moet!",
  url: "https://x.com/SGPnieuws/status/2122972135354253411",
  published_at: "2026-09-28T09:36:14+00:00",
  location: "SGP",
  details: {
    post: {
      platform: "x",
      handle: "SGPnieuws",
      name: "SGP",
      text: 'Te veel eigen inschattingen…\n"Kabinet, ga de oppositie nu niet wéér vertellen hoe het moet!"',
      bio: "Politiek bij een open Bijbel.",
      followers: 26896,
      kind: "stem",
      found_by: "grok",
    },
  },
};

const BLUESKY_POST: EventDocument = {
  term: "",
  source: "bluesky",
  doc_type: "Bericht op Bluesky",
  title: "Ik weet niet hoor. D66 zit ongeveer in hetzelfde schuitje.",
  url: "https://bsky.app/profile/merijnoudenampsen.org/post/3n2g7dieqvc2t?x=1",
  published_at: "2026-09-28T08:22:59+00:00",
  location: "Merijn Oudenampsen",
  details: {
    post: {
      platform: "bluesky",
      handle: "merijnoudenampsen.org",
      name: "Merijn Oudenampsen",
      text: "Ik weet niet hoor. D66 zit ongeveer in hetzelfde schuitje.",
      quoted: { name: "Kaj Leers", handle: "kajleers.eurosky.social", text: "Dit alles is voor de VVD existentieel." },
      clipped: true,
      found_by: "admin",
    },
  },
};

const MASTODON_POST: EventDocument = {
  term: "",
  source: "mastodon",
  doc_type: "Bericht op Mastodon",
  title: "Ik snap dat Buma zich verantwoordelijk voelt voor dit kabinet.",
  url: "https://mastodon.nl/@paulvermast/117630356256000480",
  published_at: "2026-09-28T10:02:00+00:00",
  location: "Paul Vermast",
  details: {
    post: {
      platform: "mastodon",
      handle: "paulvermast@mastodon.nl",
      name: "Paul Vermast",
      text: "Ik snap dat Buma zich verantwoordelijk voelt voor dit kabinet.",
      found_by: "mastodon",
    },
  },
};

const MOTION: EventDocument = {
  term: "windpark",
  source: "officielebekendmakingen",
  doc_type: "Motie",
  title: "Motie over het windpark",
  url: "https://zoek.officielebekendmakingen.nl/kst-1.html",
  published_at: "2026-09-20T00:00:00+00:00",
  location: "Tweede Kamer",
};

function withPosts(...documents: EventDocument[]): RawExploration {
  const raw = clone(DEMO_EVENT);
  raw.documents = documents;
  return raw;
}

describe("posts on X and Bluesky (Story 14.50)", () => {
  it("reads the posts from the documents of the news, the earliest first", () => {
    const { input } = buildExploration(withPosts(MOTION, X_POST, BLUESKY_POST));
    const posts = postsOf(input);
    expect(posts.map((post) => post.name)).toEqual(["Merijn Oudenampsen", "SGP"]);
    const [bluesky, x] = posts;
    expect(x).toMatchObject({ key: "x-2122972135354253411", platform: "x", bio: "Politiek bij een open Bijbel.", followers: 26896, clipped: false, quoted: null, foundWithAi: true });
    expect(bluesky).toMatchObject({ key: "bluesky-3n2g7dieqvc2t", clipped: true, quoted: { name: "Kaj Leers", text: "Dit alles is voor de VVD existentieel." }, foundWithAi: false });
    expect(postHandle(x)).toBe("@SGPnieuws");
    expect(postHandle(bluesky)).toBe("merijnoudenampsen.org");
    expect(isPostDocument(MOTION)).toBe(false);
  });

  it("names the platforms that are there", () => {
    const { input } = buildExploration(withPosts(X_POST, BLUESKY_POST));
    expect(postPlatforms(postsOf(input))).toBe("X en Bluesky");
    expect(postCountLabel(postsOf(input))).toBe("2 berichten op X en Bluesky");
    expect(postCountLabel(postsOf(buildExploration(withPosts(X_POST)).input))).toBe("1 bericht op X");
  });

  it("reads a post on Mastodon with its handle on its server", () => {
    const { input } = buildExploration(withPosts(X_POST, BLUESKY_POST, MASTODON_POST));
    const posts = postsOf(input);
    const mastodon = posts.find((post) => post.platform === "mastodon");
    expect(mastodon).toMatchObject({ key: "mastodon-117630356256000480", name: "Paul Vermast", foundWithAi: true });
    expect(postHandle(mastodon!)).toBe("@paulvermast@mastodon.nl");
    expect(postCountLabel(posts)).toBe("3 berichten op X, Bluesky en Mastodon");
    expect(documentLabel(MASTODON_POST)).toBe("Bericht op Mastodon · Paul Vermast");
  });

  it("leaves out a row without a text or a writer", () => {
    const empty: EventDocument = { ...X_POST, url: "https://x.com/a/status/1", title: "", location: null, details: null };
    expect(postsOf(buildExploration(withPosts(empty)).input)).toEqual([]);
  });

  const perspectiveLabels = (raw: RawExploration) =>
    buildExploration(raw).findings.flatMap((finding) => (finding.body.type === "perspective" ? [finding.body.cluster.label] : []));
  const shown = (outlet: Parameters<typeof isOutletShown>[0]) => isOutletShown(outlet);
  const angled = (document: EventDocument, angle: { label: string; own?: boolean } | null): EventDocument => ({
    ...document,
    details: { post: { ...(document.details?.post as NonNullable<NonNullable<EventDocument["details"]>["post"]>), angle } },
  });

  it("stands in the angle whose view it shares, after its outlets, never as a group of the platform", () => {
    const labels = perspectiveLabels(DEMO_EVENT);
    const exploration = buildExploration(withPosts(angled(X_POST, { label: labels[1] })));
    const figure = buildFigure(exploration, shown);
    expect(figure.groups.some((group) => group.kind === "social")).toBe(false);
    expect(figure.groups.some((group) => /\b(X|Bluesky)\b/.test(group.label))).toBe(false);
    const home = figure.groups.find((group) => group.label === labels[1]);
    expect(home?.kind).toBe("perspective");
    expect(home?.posts?.map((post) => post.name)).toEqual(["SGP"]);
    expect(home?.outlets.length).toBeGreaterThan(0);
  });

  it("gives a view no outlet has a group named after that view, after the angles of the outlets", () => {
    const exploration = buildExploration(withPosts(angled(X_POST, { label: "Kritiek van de oppositie op het kabinet", own: true }), angled(BLUESKY_POST, { label: "Kritiek van de oppositie op het kabinet", own: true })));
    const figure = buildFigure(exploration, shown);
    const kinds = figure.groups.map((group) => group.kind);
    const view = figure.groups.find((group) => group.kind === "social");
    expect(view?.label).toBe("Kritiek van de oppositie op het kabinet");
    expect(view?.posts?.map((post) => post.name)).toEqual(["Merijn Oudenampsen", "SGP"]);
    expect(view?.writer).toBeUndefined();
    expect(kinds.lastIndexOf("perspective")).toBeLessThan(kinds.indexOf("social"));
    expect(kinds[kinds.length - 1]).toBe("missing");
  });

  it("puts a post without an angle, or with an angle the analysis no longer has, under Nog niet ingedeeld", () => {
    const exploration = buildExploration(withPosts(X_POST, angled(BLUESKY_POST, { label: "Een invalshoek van een oude analyse" })));
    const figure = buildFigure(exploration, shown);
    const rest = figure.groups.find((group) => group.kind === "unclassified");
    expect(rest?.label).toBe("Nog niet ingedeeld");
    expect(rest?.posts?.map((post) => post.name)).toEqual(["Merijn Oudenampsen", "SGP"]);
  });

  it("leaves outlets, articles and numbers as they were", () => {
    const plain = buildExploration(DEMO_EVENT);
    const exploration = buildExploration(withPosts(angled(X_POST, { label: perspectiveLabels(DEMO_EVENT)[0] }), BLUESKY_POST));
    expect(exploration.input.outlets.map((outlet) => outlet.key)).toEqual(plain.input.outlets.map((outlet) => outlet.key));
    expect(exploration.input.articles).toHaveLength(plain.input.articles.length);
    expect(Array.from(buildFigure(exploration, shown).numbers)).toEqual(Array.from(buildFigure(plain, shown).numbers));
    expect(buildFigure(plain, shown).groups.some((group) => group.posts?.length)).toBe(false);
  });

  it("with one group per source, is a source of its own named after its writer", () => {
    const raw = withPosts(angled(X_POST, { label: "Wat dan ook", own: true }));
    raw.articles = raw.articles.filter((article) => article.source_name === "De Telegraaf" || article.is_international);
    const figure = buildFigure(buildExploration(raw), shown);
    expect(figure.mode).toBe("perBron");
    const post = figure.groups.find((group) => group.kind === "social");
    expect(post).toMatchObject({ label: "SGP", writer: true });
    expect(post?.posts?.map((item) => item.name)).toEqual(["SGP"]);
  });

  it("stands in the Tijdlijn at its own time, as a post of its writer", () => {
    const { input } = buildExploration(withPosts(X_POST));
    const chrono = chronology(input);
    const rows = [...chrono.before, ...chrono.rows, ...chrono.after].filter((row) => row.kind === "document");
    expect(rows).toHaveLength(1);
    expect(documentLabel(X_POST)).toBe("Bericht op X · SGP");
  });
});
