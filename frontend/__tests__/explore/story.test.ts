import { chronology, storyThread, type ChronologyRow, type Episode, type StoryRow } from "@/lib/explore/chronology";
import { buildExploration } from "@/lib/explore/exploration";
import { DEMO_EVENT } from "@/lib/explore/fixtures/demo-event";
import { storyEpisodes, type RawExploration, type RawStoryItem } from "@/lib/explore/input";
import { STORY_AROUND, storyStripRows } from "@/lib/explore/story-strip";
import { followMerges, type MergeRow } from "@/lib/merged-event";

function clone(raw: RawExploration): RawExploration {
  return JSON.parse(JSON.stringify(raw));
}

const item = (id: number, firstSeenAt: string, summary: string | null = `Titel ${id}\n\nTekst ${id}.`): RawStoryItem => ({
  id,
  slug: `item-${id}`,
  first_seen_at: firstSeenAt,
  article_count: 2,
  summary,
});

/** The demo (starts 2026-09-28 06:12) in a story of four other items */
function demoInStory(): RawExploration {
  const raw = clone(DEMO_EVENT);
  raw.event.story_id = 7;
  raw.story = [
    item(7, "2026-09-20T09:00:00Z"),
    item(raw.event.id, "2026-09-28T06:12:00Z", null),
    item(8, "2026-09-28T20:00:00Z"),
    item(9, "2026-10-03T08:00:00Z"),
    // Not analysed yet: no title we may show
    item(10, "2026-10-04T08:00:00Z", null),
  ];
  return raw;
}

describe("the items of a story (Story 14.54)", () => {
  it("keeps the items with an analysis title, this one with its own title, oldest first", () => {
    const raw = demoInStory();
    const episodes = storyEpisodes(raw, "Dit item");
    expect(episodes.map((episode) => episode.eventId)).toEqual([7, -1, 8, 9]);
    expect(episodes[0]).toEqual({ eventId: 7, slug: "item-7", title: "Titel 7", firstSeenAt: "2026-09-20T09:00:00Z", articleCount: 2 });
    expect(episodes[1].title).toBe("Dit item");
  });

  it("adds this item when the query did not return it, and is empty without another item", () => {
    const raw = demoInStory();
    raw.story = raw.story!.filter((entry) => entry.id !== raw.event.id);
    expect(storyEpisodes(raw, "Dit item").map((episode) => episode.eventId)).toEqual([7, -1, 8, 9]);
    raw.story = [item(raw.event.id, "2026-09-28T06:12:00Z"), item(10, "2026-10-04T08:00:00Z", null)];
    expect(storyEpisodes(raw, "Dit item")).toEqual([]);
    expect(storyEpisodes({ event: raw.event }, "Dit item")).toEqual([]);
  });

  it("builds the thread from the story instead of the shared names", () => {
    const input = buildExploration(demoInStory()).input;
    expect(input.relations.length).toBeGreaterThan(0);
    const thread = storyThread(input);
    expect(thread.earlier.map((episode) => episode.eventId)).toEqual([7]);
    expect(thread.alongside.map((episode) => episode.eventId)).toEqual([8]);
    expect(thread.later.map((episode) => episode.eventId)).toEqual([9]);
  });

  it("puts the story's items on the Tijdlijn axis, and none of the related events", () => {
    const { before, rows, after } = chronology(buildExploration(demoInStory()).input);
    const episodes = (list: StoryRow[] | ChronologyRow[]) => (list as (StoryRow | ChronologyRow)[]).flatMap((row) => (row.kind === "episode" ? [row.episode.eventId] : []));
    expect(episodes(before)).toEqual([7]);
    expect(episodes(rows)).toEqual([8]);
    expect(episodes(after)).toEqual([9]);
  });

  it("uses the shared names as before when the item has no story", () => {
    const thread = storyThread(buildExploration(clone(DEMO_EVENT)).input);
    expect(thread.earlier.map((episode) => episode.eventId)).toEqual([-2]);
    expect(thread.later.map((episode) => episode.eventId)).toEqual([-3]);
  });
});

describe("Dit verhaal under the title", () => {
  const story: Episode[] = Array.from({ length: 10 }, (_, i) => ({
    eventId: i + 1,
    slug: null,
    title: `Item ${i + 1}`,
    firstSeenAt: `2026-11-${String(10 + i).padStart(2, "0")}T09:00:00Z`,
    articleCount: 1,
  }));
  const ids = (rows: Episode[]) => rows.map((row) => row.eventId);

  it("shows this item with at most three before and three after it", () => {
    expect(STORY_AROUND).toBe(3);
    const strip = storyStripRows(story, 6);
    expect(ids(strip!.rows)).toEqual([3, 4, 5, 6, 7, 8, 9]);
    expect(strip!.current).toBe(3);
    expect(strip!.hiddenBefore).toBe(2);
    expect(strip!.hiddenAfter).toBe(1);
  });

  it("folds nothing at the edges of a short story", () => {
    const strip = storyStripRows(story.slice(0, 3), 1);
    expect(ids(strip!.rows)).toEqual([1, 2, 3]);
    expect(strip).toMatchObject({ current: 0, hiddenBefore: 0, hiddenAfter: 0 });
    expect(storyStripRows(story, 10)).toMatchObject({ current: 3, hiddenBefore: 6, hiddenAfter: 0 });
  });

  it("unfolds the earlier and the later items on request", () => {
    expect(ids(storyStripRows(story, 6, { before: true })!.rows)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(storyStripRows(story, 6, { before: true })!.current).toBe(5);
    expect(ids(storyStripRows(story, 6, { after: true })!.rows)).toEqual([3, 4, 5, 6, 7, 8, 9, 10]);
    expect(storyStripRows(story, 6, { before: true, after: true })).toMatchObject({ hiddenBefore: 0, hiddenAfter: 0 });
  });

  it("shows nothing when this item is alone or not in the story", () => {
    expect(storyStripRows(story.slice(0, 1), 1)).toBeNull();
    expect(storyStripRows(story, 99)).toBeNull();
  });
});

describe("the page of a merged item", () => {
  const rows: Record<string, MergeRow> = {
    "1": { id: 1, slug: "een", merged_into_event_id: 2 },
    "2": { id: 2, slug: null, merged_into_event_id: 3 },
    "3": { id: 3, slug: "drie", merged_into_event_id: null },
    een: { id: 1, slug: "een", merged_into_event_id: 2 },
    "4": { id: 4, slug: "vier", merged_into_event_id: 5 },
    "5": { id: 5, slug: "vijf", merged_into_event_id: 4 },
    "6": { id: 6, slug: "zes", merged_into_event_id: 99 },
    "7": { id: 7, slug: "zeven", merged_into_event_id: null },
  };
  const lookup = async (identifier: string) => rows[identifier] ?? null;

  it("goes to the item at the end of the merges, by slug or id", async () => {
    await expect(followMerges("een", lookup)).resolves.toBe("/event/drie");
    await expect(followMerges("2", lookup)).resolves.toBe("/event/drie");
    await expect(followMerges("1", lookup, 1)).resolves.toBeNull();
  });

  it("stays on the page when it was not merged, the target is gone, the chain loops or a lookup fails", async () => {
    await expect(followMerges("7", lookup)).resolves.toBeNull();
    await expect(followMerges("onbekend", lookup)).resolves.toBeNull();
    await expect(followMerges("6", lookup)).resolves.toBeNull();
    await expect(followMerges("4", lookup)).resolves.toBeNull();
    await expect(followMerges("1", async () => Promise.reject(new Error("timeout")))).resolves.toBeNull();
  });
});
