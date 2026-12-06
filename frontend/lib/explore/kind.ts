/**
 * Fact or opinion (Story 14.48): how a source brings a statement. "feit" means brought as something
 * that happened or is so, never that it is true; everything else (an opinion, a forecast, advice) is
 * "mening". The analysis labels its claims in four kinds (`presented_as`); only this split in two
 * held up when checked by hand (87 % of 47 claims, the four kinds 77 %).
 */
export type StatementKind = "feit" | "mening";

/** The kind of a claim from its `presented_as`; `null` when the analysis gave no label. */
export function claimKind(presentedAs: string | null | undefined): StatementKind | null {
  const label = (presentedAs ?? "").trim().toLowerCase();
  if (!label) return null;
  // "voorspelling/feit", "mening, als feit gebracht": the careful label wins
  return /^feit\b/.test(label) && !/[/,]/.test(label) ? "feit" : "mening";
}
