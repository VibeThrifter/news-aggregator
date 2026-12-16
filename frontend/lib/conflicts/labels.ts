/**
 * Conflicten (Story 14.61): the words and colours of the pages.
 *
 * The class (`intensity`) is that of Wikipedia's "List of ongoing armed conflicts": deaths in this or
 * last year, four steps. One hue, dark = heavy (validated as one rising series; the lightest is 2.1:1
 * on white, so it always stands beside a word). Blue is our news, as on /kaart.
 */

export type ConflictKind = "oorlog" | "burgeroorlog" | "opstand" | "bende" | "grens";
export type Intensity = 1 | 2 | 3 | 4;
export type Facet = "gevechten" | "diplomatie" | "steun" | "burgers" | "recht" | "nederland" | "gevolgen" | "overig";

export const KINDS: { key: ConflictKind; label: string }[] = [
  { key: "oorlog", label: "Oorlog" },
  { key: "burgeroorlog", label: "Burgeroorlog" },
  { key: "opstand", label: "Opstand" },
  { key: "bende", label: "Bendes en drugs" },
  { key: "grens", label: "Grens en grondgebied" },
];

export function kindLabel(kind: string): string {
  return KINDS.find((entry) => entry.key === kind)?.label ?? kind;
}

/** The class as a heading (the list ordered "Hevigst") */
export const INTENSITY_LONG: Record<Intensity | 0, string> = {
  1: "10.000 of meer doden per jaar",
  2: "1.000 tot 9.999 doden per jaar",
  3: "100 tot 999 doden per jaar",
  4: "Minder dan 100 doden per jaar",
  0: "Spanning om grondgebied",
};

/** The class as a pill or a tooltip line */
export const INTENSITY_SHORT: Record<Intensity, string> = {
  1: "10.000+ doden per jaar",
  2: "1.000–9.999 doden per jaar",
  3: "100–999 doden per jaar",
  4: "minder dan 100 doden per jaar",
};

/** The legend under the globe */
export const INTENSITY_LEGEND: { key: Intensity | 0; label: string }[] = [
  { key: 1, label: "10.000+ doden per jaar" },
  { key: 2, label: "1.000+" },
  { key: 3, label: "100+" },
  { key: 4, label: "minder" },
  { key: 0, label: "spanning" },
];

export const INTENSITY_COLOR: Record<Intensity | 0, string> = {
  1: "#782809",
  2: "#b8461a",
  3: "#e06a38",
  4: "#ee9d7c",
  0: "#b9b4ab",
};

/** Our news on the globe and in the bars */
export const NEWS_BLUE = "#1F75CE";
/** Land without a conflict */
export const LAND = "#ebebeb";

export const FACETS: { key: Facet; label: string }[] = [
  { key: "gevechten", label: "Gevechten" },
  { key: "diplomatie", label: "Diplomatie" },
  { key: "steun", label: "Wapens en sancties" },
  { key: "burgers", label: "Burgers" },
  { key: "recht", label: "Recht" },
  { key: "nederland", label: "Nederland" },
  { key: "gevolgen", label: "Gevolgen" },
  { key: "overig", label: "Overig" },
];

export function facetLabel(facet: string | null | undefined): string | null {
  if (!facet) return null;
  return FACETS.find((entry) => entry.key === facet)?.label ?? null;
}

export function intensityColor(intensity: number | null | undefined): string {
  return INTENSITY_COLOR[(intensity && intensity >= 1 && intensity <= 4 ? intensity : 0) as Intensity | 0];
}
