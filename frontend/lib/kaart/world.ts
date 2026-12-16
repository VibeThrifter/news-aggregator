/**
 * The countries of the world for the globes of /kaart and /conflicten: Natural Earth 1:110m (topojson)
 * with the ISO2 code of every country. Loaded once, on first use.
 */

import { feature } from "topojson-client";
import type { Feature, FeatureCollection, Geometry } from "geojson";
import type { GeometryCollection, Topology } from "topojson-specification";

export type Country = Feature<Geometry, { name?: string }> & { iso: string | null };

export interface World {
  countries: Country[];
  byIso: Map<string, Country>;
}

let worldCache: World | null = null;

/** The world when it was loaded before (no flash of an empty globe), else null. */
export function cachedWorld(): World | null {
  return worldCache;
}

export async function loadWorld(): Promise<World> {
  if (worldCache) return worldCache;
  const [topoModule, isoModule] = await Promise.all([import("@/lib/kaart/geo/world-110m.json"), import("@/lib/kaart/geo/iso-numeric.json")]);
  const topology = (topoModule.default ?? topoModule) as unknown as Topology<{ countries: GeometryCollection }>;
  const isoNumeric = (isoModule.default ?? isoModule) as unknown as Record<string, string>;
  const isoOf = new Map(Object.entries(isoNumeric).map(([iso, numeric]) => [numeric, iso]));
  const collection = feature(topology, topology.objects.countries) as FeatureCollection<Geometry, { name?: string }>;
  const countries = collection.features.map((country) => ({
    ...country,
    iso: isoOf.get(String(country.id ?? "").padStart(3, "0")) ?? null,
  }));
  const byIso = new Map<string, Country>();
  for (const country of countries) if (country.iso) byIso.set(country.iso, country);
  worldCache = { countries, byIso };
  return worldCache;
}
