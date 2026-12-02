/**
 * Talk shows about the news (Story 14.46): a part is an AI piece from the automatic captions with
 * the statements and the moment they are made. A talk show is a source like the others. Pure.
 */

import type { TalkshowQuote } from "@/lib/types";

/** Under every piece (AI Act 50(4)): never leave it out */
export const TALKSHOW_AI_NOTE = "Geschreven door AI uit de automatische ondertiteling.";

/** The moment in the video: "https://youtu.be/<id>?t=<seconds>" */
export function videoMoment(videoId: string, seconds: number): string {
  const t = Math.max(0, Math.floor(seconds));
  return `https://youtu.be/${encodeURIComponent(videoId)}${t > 0 ? `?t=${t}` : ""}`;
}

/** "4:05", "1:02:09" */
export function clockLabel(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

/** Who says it: the name, else the role ("de presentator"), else "een gast". */
export function speakerLabel(quote: Pick<TalkshowQuote, "speaker" | "role">): string {
  return quote.speaker?.trim() || quote.role?.trim() || "een gast";
}
