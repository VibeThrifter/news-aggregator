"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { useEffect, useState } from "react";

import { atlasExists } from "@/lib/atlas/data";

const KEY = "atlas-exists";

/** "Onderwerpen" in the masthead, only when the atlas has topics (asked once an hour). */
export function AtlasNavLink({ className, children }: { className: string; children: ReactNode }) {
  const [show, setShow] = useState(false);

  useEffect(() => {
    let live = true;
    try {
      const cached = JSON.parse(sessionStorage.getItem(KEY) ?? "null") as { at: number; value: boolean } | null;
      if (cached && Date.now() - cached.at < 3600_000) {
        setShow(cached.value);
        return;
      }
    } catch {
      // no storage: ask
    }
    atlasExists()
      .then((value) => {
        if (!live) return;
        setShow(value);
        try {
          sessionStorage.setItem(KEY, JSON.stringify({ at: Date.now(), value }));
        } catch {
          // no storage
        }
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);

  if (!show) return null;
  return (
    <Link href="/onderwerpen" className={className} aria-label="Onderwerpen">
      {children}
    </Link>
  );
}
