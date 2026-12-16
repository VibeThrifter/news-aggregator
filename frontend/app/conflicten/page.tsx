import type { Metadata } from "next";
import { Suspense } from "react";

import { ConflictsPage } from "@/components/conflicts/ConflictsPage";

export const metadata: Metadata = {
  title: "Conflicten · Pluriformiteit",
  description: "Elk conflict in de wereld, hoe hevig het is en hoeveel nieuws wij erover hebben.",
};

export default function Conflicten() {
  return (
    <Suspense fallback={null}>
      <ConflictsPage />
    </Suspense>
  );
}
