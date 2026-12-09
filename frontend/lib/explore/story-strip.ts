/**
 * Dit verhaal (Story 14.54): the news items of this item's story under its title. Which of them
 * stand there: this one and at most three before and three after it; the rest unfolds. Pure.
 */

import type { Episode } from "./chronology";

/** Items before and after this one that stand under the title before the rest unfolds */
export const STORY_AROUND = 3;

export interface StoryStripRows {
  rows: Episode[];
  /** Where this item stands in `rows` */
  current: number;
  /** Earlier items that are folded away */
  hiddenBefore: number;
  /** Later items that are folded away */
  hiddenAfter: number;
}

/**
 * The rows of the story, oldest first (`story` is in time order, this item included), or null when
 * this item is not in it or is its only item. `open` unfolds the earlier or the later items.
 */
export function storyStripRows(
  story: Episode[],
  currentId: number,
  open: { before?: boolean; after?: boolean } = {},
  around: number = STORY_AROUND,
): StoryStripRows | null {
  const at = story.findIndex((item) => item.eventId === currentId);
  if (at < 0 || story.length < 2) return null;
  const from = open.before ? 0 : Math.max(0, at - around);
  const to = open.after ? story.length : Math.min(story.length, at + around + 1);
  return { rows: story.slice(from, to), current: at - from, hiddenBefore: from, hiddenAfter: story.length - to };
}
