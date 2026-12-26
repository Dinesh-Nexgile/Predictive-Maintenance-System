import { Page } from "@playwright/test";
import { test, expect, signIn, layout, accessibility } from "./fixture";

async function visit(page: Page, label: string) {
  await page
    .getByRole("navigation")
    .getByRole("link", { name: label, exact: true })
    .press("Enter");
}
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const pages = [
  [
    "Recurring issues",
    "comparison-groups",
    "Comparison group",
    "Define comparison",
  ],
  [
    "Forecast review",
    "reviews/warnings",
    "Independent faults",
    "Record independent fault",
  ],
  ["Continuity", "reporting-groups", "Contact shows when records arrived", "Import site file"],
] as const;

for (const [label, endpoint, ready, restricted] of pages) {
  test(
    "read-only " + label + " recovers from first load and interrupted refresh",
    async ({ page }) => {
      await signIn(page, "pm_reviewer");
      const url = "**/api/v1/pm/" + endpoint;
      await page.route(url, (route) => route.abort("failed"));
      await visit(page, label);
      await expect(
        page.getByText(/Cannot reach the local service/).first(),
      ).toBeVisible();
      await page.unroute(url);
      await button(page, "Refresh").press("Enter");
      await expect(
        page.getByText(ready, { exact: false }).first(),
      ).toBeVisible();
      await expect(page.getByText(restricted, { exact: true })).toHaveCount(0);
      await page.route(url, (route) => route.abort("failed"));
      await button(page, "Refresh").press("Enter");
      await expect(
        page.getByText(/Refresh failed. Showing previous/).first(),
      ).toBeVisible();
      await expect(
        page.getByText(ready, { exact: false }).first(),
      ).toBeVisible();
      await page.unroute(url);
      await button(page, "Refresh").press("Enter");
      await expect(
        page.getByText(/Refresh failed. Showing previous/),
      ).toHaveCount(0);
      await layout(page);
      await accessibility(page);
    },
  );
}

test("planner checks an empty comparison period, filters reviews and keeps an open draft", async ({
  page,
}) => {
  await signIn(page, "pm_planner");
  await visit(page, "Recurring issues");
  await page.getByText("Define comparison", { exact: true }).press("Enter");
  await page.getByLabel("Name", { exact: true }).fill("Future inspection");
  await page.getByLabel("Asset groups").selectOption({ index: 0 });
  await page.getByLabel("Component type").selectOption({ index: 1 });
  await page.getByLabel("From", { exact: true }).fill("2030-01-02");
  await page.getByLabel("Through", { exact: true }).fill("2030-01-01");
  await expect(button(page, "Create comparison")).toBeDisabled();
  await page.getByLabel("Through", { exact: true }).fill("2030-01-02");
  await button(page, "Create comparison").press("Enter");
  await expect(
    page.getByText(/Insufficient comparable evidence/),
  ).toBeVisible();
  await visit(page, "Forecast review");
  await page.getByLabel("Lifetime method").selectOption("formula");
  await button(page, "Apply filters").press("Enter");
  await expect(page.getByText("0 eligible").first()).toBeVisible();
  await button(page, "Record independent fault").press("Enter");
  await page
    .getByLabel("Description", { exact: true })
    .fill("Inspection draft");
  await expect(button(page, "Record fault")).toBeDisabled();
  await page.keyboard.press("Escape");
  await button(page, "Refresh").press("Enter");
  await button(page, "Record independent fault").press("Enter");
  await expect(page.getByLabel("Description", { exact: true })).toHaveValue(
    "Inspection draft",
  );
  await page.keyboard.press("Escape");
});

test("planner imports a delayed local finding once with file errors, retry and lookup", async ({
  page,
}, info) => {
  await signIn(page, "pm_planner");
  const response = page.waitForResponse(
    (r) => r.url().endsWith("/pm/reporting-groups") && r.ok(),
  );
  await visit(page, "Continuity");
  const data = await (await response).json();
  const south = data.items.find(
    (g: { name: string }) => g.name === "FLEET-SOUTH",
  );
  await page
    .getByRole("combobox", { name:"Reporting group", exact: true })
    .selectOption(south.code);
  await button(page, "Import site file").press("Enter");
  const file = page.locator("dialog input[type=file]");
  await file.setInputFiles({
    name: "bad.json",
    mimeType: "application/json",
    buffer: Buffer.from("invalid"),
  });
  await expect(page.getByText("Use a valid UTF-8 JSON file.")).toBeVisible();
  const envelope = {
    version: 1,
    site: south.site,
    reporting_group: south.code,
    records: [
      {
        kind: "finding",
        asset_tag: "LV-11",
        component_code: "L01",
        external_ref: south.site + "-inspection-" + info.project.name,
        occurred_at: "2026-06-01T00:00:00Z",
        body: "Inspection recorded offline",
      },
    ],
  };
  await file.setInputFiles({
    name: "site.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(envelope)),
  });
  const checksum = page.getByLabel("Expected SHA-256 (optional)");
  const submit = button(page, "Submit file");
  await checksum.fill("0".repeat(64));
  await expect(page.getByText(/The checksum does not match/)).toBeVisible();
  await expect(submit).toBeDisabled();
  await checksum.fill("");
  // A key press can reach a still-disabled button before Angular updates it.
  await expect(submit).toBeEnabled();
  const uploaded = page.waitForResponse((r) =>
    r.url().endsWith("/pm/site-imports") && r.request().method() === "POST"
  );
  await submit.press("Enter");
  const imported = await uploaded;
  expect(imported.ok()).toBeTruthy();
  expect(await imported.json()).toMatchObject({ accepted_count: 1 });
  const results = page.getByRole("region", { name: "Import results" });
  await expect(results.getByText(/1 accepted/)).toBeVisible();
  await expect(results.getByText(/Visible centrally/)).toBeVisible();
  const first = await results.locator("code").first().textContent();
  await expect(button(page, "Import site file")).toBeEnabled();
  await button(page, "Import site file").press("Enter");
  const retry = page.waitForResponse((r) =>
    r.url().endsWith("/pm/site-imports") && r.request().method() === "POST"
  );
  await expect(submit).toBeEnabled();
  await submit.press("Enter");
  expect(await (await retry).json()).toMatchObject({ id: first, accepted_count: 1 });
  await expect(results.locator("code").first()).toHaveText(first!);
  await page
    .getByText("Look up a previous import", { exact: true })
    .press("Enter");
  await expect(button(page, "View import")).toBeEnabled();
  const lookupPath = "**/pm/site-imports/" + first;
  // Keep the request in flight while checking the actual disabled controls.
  let resume!: () => void;
  const pending = new Promise<void>((resolve) => { resume = resolve; });
  await page.route(lookupPath, async (route) => {
    await pending;
    await route.continue();
  }, { times: 1 });
  const lookup = page.waitForResponse(lookupPath);
  await button(page, "View import").press("Enter");
  try {
    for (const label of ["Import site file", "View import"]) {
      const control = button(page, label);
      await expect(control).toBeDisabled();
      await expect(control).toHaveCSS("opacity", "1");
      await expect(control).toHaveCSS("color", "rgb(72, 97, 113)");
      await expect(control).toHaveCSS("background-color", "rgb(230, 239, 243)");
    }
  } finally {
    resume();
  }
  expect((await lookup).ok()).toBeTruthy();
  await expect(button(page, "View import")).toBeEnabled();
  await expect(results.getByText("Inspection recorded offline")).toBeVisible();
  await expect(page.getByRole("combobox", { name:"Reporting group", exact: true })).toHaveValue(
    south.code,
  );
  await layout(page);
  await accessibility(page);
});
