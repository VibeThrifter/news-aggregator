"use client";

import { useEffect, useState } from "react";
import Image from "next/image";

import { getEventImages } from "@/lib/api";

/** The picture of each of these news items (when one of its articles has one), loaded in the browser */
export function useEventImages(eventIds: number[]): Map<number, string> {
  const [images, setImages] = useState<Map<number, string>>(() => new Map());
  const key = Array.from(new Set(eventIds)).sort((a, b) => a - b).join(",");
  useEffect(() => {
    if (!key) return;
    let live = true;
    getEventImages(key.split(",").map(Number)).then((result) => {
      if (live) setImages(result);
    });
    return () => {
      live = false;
    };
  }, [key]);
  return images;
}

/** A small picture of a news item beside its title; nothing when there is none or it does not load */
export function EventThumb({ src, className = "h-12 w-16" }: { src?: string | null; className?: string }) {
  const [failed, setFailed] = useState(false);
  if (!src || failed) return null;
  return (
    <span className={`relative block shrink-0 overflow-hidden rounded-lg bg-paper-200 ${className}`}>
      <Image src={src} alt="" fill sizes="96px" className="object-cover" onError={() => setFailed(true)} />
    </span>
  );
}
