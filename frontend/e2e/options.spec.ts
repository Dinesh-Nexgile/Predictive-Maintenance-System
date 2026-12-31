import { test, expect, signIn, layout, accessibility } from "./fixture";

test("planner reopens a minimum-only option, tolerates a lost refresh and cancels a draft", async ({
  page,
}) => {
  await signIn(page, "pm_planner");
  const path = "**/api/v1/pm/plan-options{,?*}";
  await page.route(path, (r) => r.abort("failed"));
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "What-if planning" })
    .press("Enter");
  await expect(
    page.getByText(/Cannot reach the local service/).first(),
  ).toBeVisible();
  await page.unroute(path);
  const refresh = page.getByRole("button", { name: "Refresh", exact: true });
  await refresh.press("Enter");
  const create = page.getByRole("button", { name: "New option" });
  await expect(create).toBeEnabled();
  await create.press("Enter");
  const dialog = page.getByRole("dialog");
  const label = "Minimum review " + Date.now();
  await dialog.getByLabel("Option name").fill(label);
  await dialog.getByLabel("From", { exact: true }).fill("2026-06-09");
  await dialog.getByLabel("Through", { exact: true }).fill("2026-06-16");
  await dialog.getByLabel("Change type").selectOption("minimum");
  await expect(dialog.getByLabel("Minimum from", { exact: true })).toHaveValue("2026-06-09");
  await expect(dialog.getByLabel("Minimum through", { exact: true })).toHaveValue("2026-06-16");
  await dialog.getByLabel("Minimum assets").fill("7");
  await dialog.getByRole("button", { name: "Save option" }).press("Enter");
  await expect(page.getByRole("heading", { name: label })).toBeVisible();
  await page
    .getByRole("button", { name: "Evaluate", exact: true })
    .press("Enter");
  await expect(page.getByRole("heading", { name: "Evaluation summary" })).toBeVisible();
  const daily = page.getByRole("region", { name: "Approved versus proposed readiness" });
  await expect(daily).toBeHidden();
  await page.getByText("Daily readiness", { exact: true }).press("Enter");
  await expect(daily).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Apply job dates" }),
  ).toHaveCount(0);
  await page.getByRole("link", { name: "Back to options" }).press("Enter");
  await page.getByRole("link", { name: label }).press("Enter");
  await page.getByRole("button", { name: "Edit option" }).press("Enter");
  await dialog.getByLabel("Option name").fill("Cancelled draft");
  await dialog.getByRole("button", { name: "Cancel" }).press("Enter");
  await expect(page.getByRole("heading", { name: label })).toBeVisible();
  await layout(page);
  await accessibility(page);
  await page.route(path, (r) => r.abort("failed"));
  await refresh.press("Enter");
  await expect(page.getByText(/Cannot reach the local service/).first()).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Evaluate", exact: true }),
  ).toHaveCount(0);
  await page.unroute(path);
  await refresh.press("Enter");
  await expect(page.getByRole("heading", { name: label })).toBeVisible();
});

test("reader sees supply demand but cannot write or access planner options", async ({
  page,
}) => {
  await signIn(page, "pm_reviewer");
  const path = "**/api/v1/pm/resources/conflicts{,?*}";
  const nav = page.getByRole("navigation");
  await expect(nav.getByRole("link", { name: "What-if planning" })).toHaveCount(
    0,
  );
  await page.route(path, (r) => r.abort("failed"));
  await page.goto("/pm/resources");
  await expect(
    page.getByText(/Cannot reach the local service/).first(),
  ).toBeVisible();
  await page.unroute(path);
  const refresh = page.getByRole("button", { name: "Refresh", exact: true });
  await refresh.press("Enter");
  const heading = page.getByRole("heading", { name: "Daily demand" });
  await expect(heading).toBeVisible();
  await expect(
    page.getByRole("button", {
      name: /Add delivery|Add crew|Add stock|Reserve for/,
    }),
  ).toHaveCount(0);
  await layout(page);
  await accessibility(page);
  await page.route(path, (r) => r.abort("failed"));
  await refresh.press("Enter");
  await expect(page.getByText(/Cannot reach the local service/).first()).toBeVisible();
  await page.unroute(path);
  await refresh.press("Enter");
  await expect(heading).toBeVisible();
});

test("planner validates and cancels supply dialogs without changing filters", async ({
  page,
}) => {
  await signIn(page, "pm_planner");
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Resources", exact: true })
    .press("Enter");
  await page.getByLabel("From", { exact: true }).fill("2026-06-01");
  await page.getByLabel("Through", { exact: true }).fill("2026-06-18");
  await page.getByRole("button", { name: "Show demand" }).press("Enter");
  await expect(page.getByRole("status").filter({ hasText: "resource rows" }))
    .toContainText("2026-06-01 through 2026-06-18");
  for (const [name, field] of [
    ["stock", "Units on hand"],
    ["delivery", "Quantity"],
    ["crew", "Capacity in minutes"],
  ]) {
    await page.getByRole("button", { name: "Add " + name }).press("Enter");
    const dialog = page.getByRole("dialog");
    const count = dialog.getByLabel(field);
    await count.fill("-1");
    await dialog.getByRole("button", { name: "Save supply" }).press("Enter");
    await expect(count).toHaveClass(/ng-invalid/);
    await dialog.getByRole("button", { name: "Cancel" }).press("Enter");
    await expect(page.getByLabel("Through", { exact: true })).toHaveValue(
      "2026-06-18",
    );
  }
});
