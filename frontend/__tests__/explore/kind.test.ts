import { claimKind } from "@/lib/explore/kind";
import { splitOpinions } from "@/lib/explore/summary";

describe("claimKind", () => {
  it("reads the label of the analysis in two kinds", () => {
    expect(claimKind("feit")).toBe("feit");
    expect(claimKind(" Feit ")).toBe("feit");
    expect(claimKind("mening")).toBe("mening");
    expect(claimKind("voorspelling")).toBe("mening");
    expect(claimKind("advies")).toBe("mening");
  });

  it("takes the careful label when the analysis gives two", () => {
    expect(claimKind("voorspelling/feit")).toBe("mening");
    expect(claimKind("feit/mening")).toBe("mening");
    expect(claimKind("mening, als feit gebracht")).toBe("mening");
  });

  it("has no kind without a label", () => {
    expect(claimKind(null)).toBeNull();
    expect(claimKind("  ")).toBeNull();
  });
});

describe("splitOpinions", () => {
  it("splits a summary at the fixed heading", () => {
    const summary = "**De top**\n\nJetten zei nee.\n\nPoetin nodigde uit.\n\n**Wie vindt wat?**\n\nDuk vindt dat Europa geen rol speelt.\n\nNOS legt de nadruk elders.";
    expect(splitOpinions(summary)).toEqual({
      story: "**De top**\n\nJetten zei nee.\n\nPoetin nodigde uit.",
      opinions: "Duk vindt dat Europa geen rol speelt.\n\nNOS legt de nadruk elders.",
    });
  });

  it("leaves a summary without the heading as one story", () => {
    const summary = "**De top**\n\nJetten zei nee. Wie vindt wat? Dat vroeg niemand.";
    expect(splitOpinions(summary)).toEqual({ story: summary, opinions: null });
  });

  it("has no block when nothing stands under the heading", () => {
    expect(splitOpinions("Jetten zei nee.\n\n**Wie vindt wat?**\n")).toEqual({ story: "Jetten zei nee.", opinions: null });
  });
});
