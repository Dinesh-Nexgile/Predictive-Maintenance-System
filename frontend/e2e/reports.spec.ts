import { readFileSync } from "node:fs";
import { Page } from "@playwright/test";
import { test, expect, signIn, layout, accessibility } from "./fixture";

const visit = async (page: Page, label: string) => {
  await page
    .getByRole("navigation")
    .getByRole("link", { name: label, exact: true })
    .press("Enter");
  // The outgoing host also contains an export control until Angular swaps
  // pages. Wait for the new heading before using that shared control.
  await expect(
    page.getByRole("heading", {
      level: 1,
      name: label === "Readiness" ? "Fleet readiness" : label,
      exact: true,
    }),
  ).toBeVisible();
};
const trigger = (page: Page) =>
  page.locator("app-report-action").getByRole("button", { name: "Export a report", exact: true });
const report = (page: Page) => page.getByRole("dialog", { name: "Export a report", exact: true });
const open = async (page: Page) => {
  await trigger(page).press("Enter");
  await expect(report(page)).toBeVisible();
  await expect(report(page).getByText("Simulation clock", { exact: true })).toHaveCount(0);
};
const button = (page: Page, name: string) =>
  report(page).getByRole("button", { name, exact: true });

test("planner downloads verified paired reports while the search and original selection remain intact", async ({
  page,
}) => {
  await signIn(page, "pm_planner");
  await visit(page, "Equipment");
  const filter = page.getByLabel("Asset tag", { exact: true });
  await filter.fill("LV");
  await open(page);
  await expect(
    report(page).getByLabel("Report kind").locator("option"),
  ).toHaveCount(6);
  await report(page).getByLabel("File format").selectOption("csv");
  await button(page, "Create report").press("Enter");
  const download = async (format: string) => {
    const result = page.waitForEvent("download");
    await button(page, "Download " + format).press("Enter");
    const file = await result;
    expect(file.suggestedFilename()).toBe(
      "synthetic-health." + format.toLowerCase(),
    );
    return readFileSync(await file.path());
  };
  const csv = await download("CSV");
  expect(csv.toString("utf8")).toContain("SYNTHETIC DATA · DEMONSTRATION");
  await report(page).getByLabel("Report kind").selectOption("model");
  await button(page, "Create matching PDF").press("Enter");
  expect((await download("PDF")).subarray(0, 5).toString()).toBe("%PDF-");
  await layout(page);
  await accessibility(page);
  await button(page, "Dismiss and stop checking").press("Enter");
  await expect(page.locator("app-report-download")).toHaveCount(0);
  await button(page, "Close").press("Enter");
  await expect(filter).toHaveValue("LV");
});

test("an empty CSV is labeled and a tampered download is rejected", async ({
  page,
}) => {
  await signIn(page, "pm_reviewer");
  await page.goto("/pm/costs");
  await open(page);
  await report(page).getByLabel("Report kind").selectOption("downtime");
  await report(page).getByLabel("File format").selectOption("csv");
  // A zero-duration interval cannot overlap a stop in any fixture.
  const cutoff = await report(page).getByLabel("Report to").inputValue();
  await report(page).getByLabel("Report from").fill(cutoff);
  await button(page, "Create report").press("Enter");
  const downloads: string[] = [];
  page.on("download", (file) => downloads.push(file.suggestedFilename()));
  const filePath = "**/api/v1/pm/reports/*/file";
  await page.route(filePath, async (route) => {
    const response = await route.fetch();
    const body = Buffer.from(await response.body());
    body[0] ^= 1;
    await route.fulfill({ response, body });
  });
  await button(page, "Download CSV").press("Enter");
  await expect(report(page).getByRole("alert")).toContainText(
    "No file was saved",
  );
  expect(downloads).toEqual([]);
  await page.unroute(filePath);
  const result = page.waitForEvent("download");
  await button(page, "Download CSV").press("Enter");
  const bytes = readFileSync(await (await result).path());
  expect(bytes.toString("utf8")).toContain("No data in this selection");
  expect(downloads).toEqual(["synthetic-downtime.csv"]);
});

test("reviewer can refresh after a failed first load and retain permitted selections on a failed retry", async ({
  page,
}) => {
  await signIn(page, "pm_reviewer");
  await visit(page, "Equipment");
  const scope = "**/api/v1/pm/readiness";
  await page.route(scope, (r) => r.abort("failed"));
  await open(page);
  await expect(
    report(page).getByText(/Report service unavailable/),
  ).toBeVisible();
  await expect(report(page).getByLabel("Report groups")).toHaveCount(0);
  await page.unroute(scope);
  await button(page, "Retry groups").press("Enter");
  const kinds = report(page).getByLabel("Report kind");
  await kinds.selectOption("sensors");
  await page.route(scope, (r) => r.abort("failed"));
  await button(page, "Refresh groups and clock").press("Enter");
  await expect(report(page).getByText(/Last checked/)).toBeVisible();
  await expect(kinds).toHaveValue("sensors");
  await page.unroute(scope);
  await page.keyboard.press("Escape");
  await expect(report(page)).toHaveCount(0);
  await expect(trigger(page)).toBeFocused();
  for (const [host, count] of [
    ["/pm/readiness", 4],
    ["/pm/costs", 2],
    ["/pm/decisions", 1],
  ] as const) {
    await page.goto(host);
    await trigger(page).scrollIntoViewIfNeeded();
    const heading = page.locator("main h1");
    const before = await heading.boundingBox();
    await open(page);
    await expect(report(page).getByLabel("Report kind").locator("option")).toHaveCount(count);
    const after = await heading.boundingBox();
    expect(after?.y).toBeCloseTo(before!.y, 0);
    await page.keyboard.press("Escape");
    await expect(report(page)).toHaveCount(0);
    await expect(trigger(page)).toBeFocused();
  }
});

test("metadata-only administrator has no PM report control or automatic report requests", async ({
  page,
}) => {
  const jobs: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/pm/reports")) jobs.push(request.url());
  });
  await signIn(page, "platform_admin");
  await visit(page, "Models");
  await expect(page).toHaveURL(/\/pm\/models/);
  await expect(trigger(page)).toHaveCount(0);
  await expect(report(page)).toHaveCount(0);
  expect(jobs).toEqual([]);
});
