"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { useEffect, useState } from "react";

import { conflictsExist } from "@/lib/conflicts/data";

const KEY = "conflicts-exist";

/** "Conflicten" in the masthead, only when a conflict has news (asked once an hour; Story 14.61). */
export function ConflictsNavLink({ className, children }: { className: string; children: ReactNode }) {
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
    conflictsExist()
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
    <Link href="/conflicten" className={className} aria-label="Conflicten">
      {children}
    </Link>
  );
}
