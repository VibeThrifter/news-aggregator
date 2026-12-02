"use client";

import { Play } from "lucide-react";

import { clockLabel, speakerLabel, videoMoment } from "@/lib/explore/talkshow";
import type { TalkshowQuote } from "@/lib/types";

const capitalize = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/**
 * The statements of a talk show part (Story 14.46), each with a link to the moment in the video, so
 * the reader hears in one tap whether it is right.
 */
export function Statements({ quotes, videoId, demo }: { quotes: TalkshowQuote[]; videoId: string; demo: boolean }) {
  if (quotes.length === 0) return null;
  return (
    <ul aria-label="Uitspraken" className="space-y-1.5">
      {quotes.map((quote, i) => (
        <Statement key={`${quote.t}-${i}`} quote={quote} videoId={videoId} demo={demo} />
      ))}
    </ul>
  );
}

/** "4:05 Jan Jansen: kern “kort citaat”": the time opens the video at that moment. */
function Statement({ quote, videoId, demo }: { quote: TalkshowQuote; videoId: string; demo: boolean }) {
  const label = clockLabel(quote.t);
  const time = (
    <span className="inline-flex min-h-[28px] min-w-[3.25rem] items-center justify-center gap-1 rounded-full border border-paper-300 bg-paper-100 px-2 text-xs font-semibold tabular-nums text-ink-800">
      <Play size={10} aria-hidden="true" className="fill-current" />
      {label}
    </span>
  );
  return (
    <li className="flex items-start gap-2 text-sm leading-snug">
      {demo ? (
        time
      ) : (
        <a href={videoMoment(videoId, quote.t)} target="_blank" rel="noopener noreferrer" aria-label={`Bekijk vanaf ${label}`} className="shrink-0 hover:opacity-80">
          {time}
        </a>
      )}
      <span className="min-w-0 flex-1 pt-1 text-ink-800">
        <span className="font-semibold text-ink-900">{capitalize(speakerLabel(quote))}</span>: {quote.gist}
        {quote.quote ? <span className="text-ink-600"> “{quote.quote}”</span> : null}
      </span>
    </li>
  );
}
