import type { Metadata } from "next";
import { Suspense } from "react";

import { AtlasPage } from "@/components/atlas/AtlasPage";

export const metadata: Metadata = {
  title: "Onderwerpen · Pluriformiteit",
  description: "Kaart van de onderwerpen in het nieuws: een oorlog, een crisis, een affaire, door de tijd.",
};

export default function Onderwerpen() {
  return (
    <Suspense fallback={null}>
      <AtlasPage />
    </Suspense>
  );
}
