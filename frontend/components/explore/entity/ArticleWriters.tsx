"use client";

import { Fragment } from "react";

import type { ArticleWriter } from "@/lib/explore/writers";

import { useExplore } from "../ExploreContext";
import { INLINE_TARGET } from "./EntityText";

/**
 * Story 14.60: the writers of an article, each with his function ("Boris van der Spek, correspondent
 * Mexico en Midden-Amerika"). A person's name opens "Wie is dit?" like every name of the news, as the
 * writer for this outlet (`s`); a pen name, a desk or an agency stays text.
 */
export function ArticleWriters({ writers, outletKey, onNavigate }: { writers: ArticleWriter[]; outletKey: string; onNavigate?: () => void }) {
  const { panel } = useExplore();
  if (writers.length === 0) return null;
  return (
    <>
      {writers.map((writer, index) => (
        <Fragment key={writer.key ?? writer.name}>
          {index > 0 ? " · " : null}
          {writer.key ? (
            <button
              type="button"
              onClick={(event) => {
                event.stopPropagation();
                onNavigate?.();
                panel.open(`entiteit:${writer.key}`, { n: writer.name, s: outletKey });
              }}
              className={`${INLINE_TARGET} font-semibold text-accent-blue underline decoration-dotted underline-offset-4`}
            >
              {writer.name}
            </button>
          ) : (
            writer.name
          )}
          {writer.role ? `, ${writer.role}` : null}
        </Fragment>
      ))}
    </>
  );
}
