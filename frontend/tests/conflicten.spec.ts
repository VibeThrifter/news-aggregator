import { expect, test } from "@playwright/test";

/**
 * Conflicten (Story 14.61) on the fixed dataset (?demo=1, lib/conflicts/fixture.ts): no Supabase.
 * Run against a dev server (demo is allowed outside production builds), e.g.
 *   NEXT_DIST_DIR=.next-test npx next dev -p 3105
 *   PLAYWRIGHT_BASE_URL=http://localhost:3105 npx playwright test tests/conflicten.spec.ts
 */

test.describe("Conflicten", () => {
  test("the overview shows the globe and every conflict", async ({ page }) => {
    await page.goto("/conflicten?demo=1");
    await expect(page.getByRole("heading", { name: "Conflicten", level: 1 })).toBeVisible();
    await expect(page.getByText(/11 conflicten in de wereld, 7 in ons nieuws/)).toBeVisible();
    await expect(page.getByTestId("conflict-globe")).toBeVisible();
    await expect(page.getByTestId("conflict-row")).toHaveCount(7);
    await expect(page.getByTestId("conflict-row").first()).toContainText("Oorlog in Oekraïne");
    await expect(page.getByTestId("conflict-quiet")).toHaveCount(4);
  });

  test("a kind of conflict filters the list and the globe", async ({ page }) => {
    await page.goto("/conflicten?demo=1");
    const globe = page.getByTestId("conflict-globe");
    await expect(globe).toHaveAttribute("data-conflicts", /oekraine/);
    await page.locator('[data-kind="bende"]').click();
    await expect(page).toHaveURL(/soort=bende/);
    await expect(page.getByTestId("conflict-row")).toHaveCount(2);
    await expect(page.getByTestId("conflict-row").first()).toContainText(/Mexico|Haïti/);
    await expect(globe).toHaveAttribute("data-conflicts", "haiti mexico");
  });

  test("Hevigst groups the conflicts per class", async ({ page }) => {
    await page.goto("/conflicten?demo=1&volgorde=hevigst");
    await expect(page.getByRole("heading", { name: "10.000 of meer doden per jaar" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Spanning om grondgebied" })).toBeVisible();
  });

  test("a conflict shows how its news went and its items", async ({ page }) => {
    await page.goto("/conflicten?demo=1");
    await page.getByTestId("conflict-row").first().click();
    await expect(page).toHaveURL(/\/conflicten\/oekraine\?demo=1/);
    await expect(page.getByRole("heading", { name: "Oorlog in Oekraïne", level: 1 })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Het verloop" })).toBeVisible();
    await expect(page.getByTestId("conflict-weeks")).toBeVisible();
    await expect(page.getByTestId("conflict-mini-globe")).toBeVisible();
    await expect(page.getByTestId("conflict-deaths")).toContainText("in 2025");
    await expect(page.getByTestId("conflict-deaths")).toContainText("tot en met oktober");
    await expect(page.getByTestId("conflict-item")).toHaveCount(60);
    await page.getByRole("button", { name: /^Meer/ }).click();
    await expect(page.getByTestId("conflict-item")).toHaveCount(120);
    await page.locator('[data-facet="diplomatie"]').click();
    await expect(page.getByTestId("conflict-item")).toHaveCount(26);
  });

  test("a conflict without news says so", async ({ page }) => {
    await page.goto("/conflicten/somalie?demo=1");
    await expect(page.getByRole("heading", { name: "Burgeroorlog in Somalië", level: 1 })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Geen bericht in ons nieuws" })).toBeVisible();
    await expect(page.getByText(/^Somalië · ook: Kenia/)).toBeVisible();
  });

  test("a phone does not scroll sideways", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    for (const path of ["/conflicten?demo=1", "/conflicten/oekraine?demo=1", "/conflicten/haiti?demo=1"]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, path).toBeLessThanOrEqual(0);
    }
  });
});
