import type { Metadata } from "next";
import { Suspense } from "react";

import { ConflictPage } from "@/components/conflicts/ConflictPage";

export const metadata: Metadata = {
  title: "Conflict · Pluriformiteit",
  description: "Een conflict met het verloop en al het nieuws erover.",
};

export default function Conflict({ params }: { params: { id: string } }) {
  return (
    <Suspense fallback={null}>
      <ConflictPage id={decodeURIComponent(params.id)} />
    </Suspense>
  );
}
