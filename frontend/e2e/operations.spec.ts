import { randomUUID } from "node:crypto";
import { test, expect, signIn, signOut, layout, accessibility } from "./fixture";

test("leader reloads readiness and costs while reviewer retains decision history filters", async ({
  page,
}) => {
  await signIn(page, "pm_leader");
  const route = "**/api/v1/pm/readiness/projection?*";
  await page.route(route, (r) => r.abort("failed"));
  await page.goto("/pm/readiness");
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await page.unroute(route);
  const reload = page.getByRole("button", { name: "Refresh", exact: true });
  await reload.press("Enter");
  const groups = page.locator("app-availability-summary");
  await expect(groups.first()).toBeVisible();
  await expect(groups.first().getByRole("heading", { name: "Recorded availability" })).toBeVisible();
  await page.getByLabel("Group by").selectOption("site");
  const siteProjection = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return response.ok() && url.pathname === "/api/v1/pm/readiness/projection" && url.searchParams.get("by") === "site";
  });
  await page.getByRole("button", { name: "Apply range" }).press("Enter");
  const { items } = await (await siteProjection).json();
  const sites = items.filter((site: { total: number }) => site.total > 0);
  await expect(groups.first().getByRole("heading", { name: sites[0].name, exact: true })).toBeVisible();
  if (sites.length > 1)
    await page.getByRole("button", { name: `View details for ${sites[0].name}`, exact: true }).first().press("Enter");
  const chart = page.locator("app-capacity-projection-chart").first();
  await expect(chart.getByRole("table")).toBeVisible();
  await expect(chart.getByRole("rowheader").first()).toContainText(
    "2026-06-01",
  );
  const date = chart.getByRole("button", { name: "2026-06-01", exact: true });
  await date.press("Enter");
  await expect(date).toHaveAttribute("aria-pressed", "true");
  await expect(
    page
      .getByRole("heading", { name: "Maintenance through 2026-06-01" })
      .first(),
  ).toBeVisible();
  if (sites.length > 1) {
    await groups.first().getByRole("button", { name: "Back to overview", exact: true }).press("Enter");
    await expect(groups).toHaveCount(sites.length);
    await expect(page.getByLabel("Group by")).toHaveValue("site");
    const details = page.getByRole("button", { name: `View details for ${sites[0].name}`, exact: true }).first();
    await details.press("Enter");
    await expect(chart.getByRole("button", { name: "2026-06-01", exact: true })).toHaveAttribute("aria-pressed", "false");
  }
  await layout(page);
  await page.route(route, (r) => r.abort("failed"));
  await reload.press("Enter");
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await expect(chart).toHaveCount(0);
  await page.unroute(route);
  const costs = "**/api/v1/pm/cost-assumptions";
  await page.route(costs, (r) => r.abort("failed"));
  await page
    .getByRole("link", { name: "Cost impact", exact: true })
    .press("Enter");
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await page.unroute(costs);
  await reload.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Cost impact" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "New assumptions" }),
  ).toHaveCount(0);
  // The heading is present while the fresh request is in flight. Wait for
  // the authorized library before simulating a failed subsequent refresh.
  await expect(
    page.getByText(
      /No assumptions have been saved|Compare the same parents and period/,
    ),
  ).toBeVisible();
  await page.route(costs, (r) => r.abort("failed"));
  await reload.press("Enter");
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await page.unroute(costs);
  await expect(page.getByRole("link", { name: "Decision history", exact: true })).toHaveCount(0);
  await signOut(page);
  await expect(page).toHaveURL(/\/login$/);
  await signIn(page, "pm_reviewer");
  const audit = "**/api/v1/pm/history*";
  await page.route(audit, (r) => r.abort("failed"));
  await page
    .getByRole("link", { name: "Decision history", exact: true })
    .press("Enter");
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await page.unroute(audit);
  await reload.press("Enter");
  await expect(
    page.getByText(/^\d+ entr(?:y|ies) shown$/),
  ).toBeVisible();
  await page.getByLabel("Action contains").fill("no_matching_action");
  await page.getByRole("button", { name: "Apply filters" }).press("Enter");
  await expect(
    page.getByText("No authorized records match these filters."),
  ).toBeVisible();
  await page.route(audit, (r) => r.abort("failed"));
  await reload.click();
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await page.unroute(audit);
  await expect(page.getByLabel("Action contains")).toHaveValue(
    "no_matching_action",
  );
  await page.getByRole("button", { name: "Clear filters" }).click();
  await page.getByRole("list", { name: "Maintenance decisions" })
    .locator("li > details > summary")
    .first()
    .press("Enter");
  await page
    .getByText("Compare previous and new values")
    .first()
    .press("Enter");
  await expect(
    page.getByRole("columnheader", { name: "Previous" }).first(),
  ).toBeVisible();
});

test("planner saves an assumption, compares a common period and reopens its pinned version", async ({
  page,
}) => {
  await signIn(page, "pm_planner");
  const name = "Review " + randomUUID().slice(0, 7);
  await page
    .getByRole("link", { name: "Cost impact", exact: true })
    .press("Enter");
  await page.getByRole("button", { name: "New assumptions" }).press("Enter");
  const form = page.locator("app-assumption-form");
  await form.getByLabel("Name", { exact: true }).fill(name);
  await form.getByLabel("Alternative downtime (min)").fill("480");
  await form.getByLabel("Downtime per hour").fill("1000");
  await form
    .getByRole("button", { name: "Save assumption version" })
    .press("Enter");
  await expect(form.getByRole("alert")).toBeVisible();
  await form
    .getByLabel("Reason for version")
    .fill("Check observed against assumed costs");
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(form.getByLabel("Name", { exact: true })).toHaveValue(name);
  await form
    .getByRole("button", { name: "Save assumption version" })
    .press("Enter");
  await expect(form).toHaveCount(0);
  await page.getByRole("checkbox").first().check();
  await page.getByRole("button", { name: "Save comparison" }).click();
  const breakdown = page.locator("app-cost-breakdown");
  await expect(breakdown).toContainText(name + " v1");
  await expect(breakdown).toContainText("Partial");
  await expect(breakdown).toContainText("Not available");
  await page.getByRole("button", { name: "Revise selected version" }).click();
  await form.getByLabel("Downtime per hour").fill("2000");
  await form.getByLabel("Reason for version").fill("Change of rate only");
  await form.getByRole("button", { name: "Save assumption version" }).click();
  await expect(form).toHaveCount(0);
  await page
    .getByRole("button", { name: "Open " + name + " v1", exact: false })
    .click();
  await expect(breakdown).toContainText(name + " v1");
  await expect(page.getByRole("checkbox").first()).toBeChecked();
  await layout(page);
  await accessibility(page);
});

test("administrator has no planning, readiness, financial or operational history access", async ({
  page,
}) => {
  await signIn(page, "platform_admin");
  for (const path of [
    "readiness",
    "cost-assumptions",
    "cost-comparisons",
    "history",
    "alerts",
    "jobs",
  ]) {
    expect((await page.request.get("/api/v1/pm/" + path)).status()).toBe(403);
  }
  for (const name of ["Readiness", "Cost impact", "Decision history"]) {
    await expect(page.getByRole("link", { name, exact: true })).toHaveCount(0);
  }
});
