import { createHash, randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import {
  accessibility,
  expect,
  layout,
  signIn,
  signInApi,
  test,
} from "./fixture";

test("playback is absent for a reviewer", async ({ page }) => {
  await signIn(page, "pm_reviewer");
  await expect(page.getByRole("link", { name: /playback/i })).toHaveCount(0);
  await page.goto("/pm/playback");
  await expect(
    page.getByRole("heading", { name: "Supervised playback" }),
  ).toHaveCount(0);
});

test("a planner can retry cold and failed refreshes with the keyboard", async ({
  page,
}) => {
  await signIn(page, "pm_planner");
  const route = "**/api/v1/pm/runs/*/playback";
  await page.route(route, (r) => r.abort("failed"));
  await page.goto("/pm/playback");
  await expect(page.getByRole("alert").first()).toBeVisible();
  await expect(
    page.getByText("Run, signed script and named actors"),
  ).toHaveCount(0);
  await page.unroute(route);
  const refresh = page.getByRole("button", { name: "Refresh status" });
  await refresh.press("Enter");
  await expect(page.getByText(/Processed interval/)).toBeVisible();
  await page.route(route, (r) => r.abort("failed"));
  await refresh.press("Enter");
  await expect(page.getByText(/Showing previous data/)).toBeVisible();
  await page.unroute(route);
  await refresh.press("Enter");
  await expect(page.getByText(/Showing previous data/)).toHaveCount(0);
  await layout(page);
  await accessibility(page);
});

// This opt-in suite consumes a complete disposable instance with its feed and
// worker running. Keep it out of suites that share the same working records.
const timed =
  process.env["AIMI_PLAYBACK_TIMED"] === "1" && !!process.env["AIMI_TEST_HOME"];
if (timed)
  test.describe("June wall clock", () => {
    // Resolve each case independently. Failed timing must not erase later trials.
    const seen = new Set<string>();
    const digests = new Map<string, string>();
    for (const [mode, seconds] of [
      ["quick", 180],
      ["standard", 300],
      ["technical", 900],
    ] as const) {
      for (const round of [1, 2]) {
        test(
          mode + " presentation " + round,
          async ({ browser, page, request }, info) => {
            test.setTimeout((seconds * 1.5 + 150) * 1000);
            const csrf = await signInApi(request, "platform_admin");
            const pm = "/api/v1/pm";
            const feed = await (
              await request.get(pm + "/feed?admin=true")
            ).json();
            // The generic 15-second action timeout is shorter than the #82
            // reset budget. Keep reset evidence separate from script timing.
            const resetting = performance.now();
            const reset = await request.post(pm + "/feed/reset", {
              timeout: 20_000,
              headers: {
                "X-CSRF-Token": csrf,
                "If-Match": '"' + feed.version + '"',
                "Idempotency-Key": randomUUID(),
              },
              data: {
                fixture: "june",
                run_id: feed.run_id,
                expected_version: feed.version,
                confirm: true,
              },
            });
            const resetSeconds = (performance.now() - resetting) / 1000;
            expect(reset.ok()).toBeTruthy();
            expect(resetSeconds).toBeLessThanOrEqual(20);
            await signIn(page, "pm_planner");
            await page.goto("/pm/playback");
            const account = readFileSync(
              resolve(process.env["AIMI_TEST_HOME"]!, "demo-accounts.txt"),
              "utf8",
            )
              .split(/\r?\n/)
              .find((row) => row.startsWith("pm_technician\t"))!
              .split("\t")[1];
            await page.getByLabel("Presentation").selectOption(mode);
            await page.getByLabel("Technician password").fill(account);
            await page
              .getByRole("checkbox", { name: /authorize this script/ })
              .press("Space");
            const at = performance.now();
            await page
              .getByRole("button", { name: "Start playback" })
              .press("Enter");
            await expect(
              page
                .locator("app-playback-page")
                .getByText(/done · Summary|paused · |stopped · /),
            ).toBeVisible({
              timeout: seconds * 1400,
            });
            const elapsed = (performance.now() - at) / 1000;
            const run = await (await page.request.get(pm + "/feed")).json();
            const evidence = await (
              await page.request.get(pm + "/runs/" + run.run_id + "/playback")
            ).json();
            const eligible = elapsed - evidence.held_ms / 1000;
            await info.attach("June playback record", {
              body: JSON.stringify({
                elapsed,
                eligible,
                resetSeconds,
                browser: browser.version(),
                keyboard: "Space to consent, Enter to start and download",
                mode,
                round,
                role: "pm_planner",
                viewport: page.viewportSize(),
                evidence,
              }),
              contentType: "application/json",
            });
            expect(evidence).toMatchObject({
              state: "done",
              phase: "Summary",
              mode,
              outcome: "resolved",
              readiness: "9/10",
              stop_readiness: "8/10",
              actual_minutes: 180,
              estimated_minutes: 420,
              verification_samples: 5,
              held_ms: 0,
            });
            expect(evidence.run_id).not.toBe(feed.run_id);
            expect(seen.has(evidence.run_id)).toBe(false);
            seen.add(evidence.run_id);
            expect(evidence.result_digest).toBeTruthy();
            if (digests.has(mode))
              expect(evidence.result_digest).toBe(digests.get(mode));
            digests.set(mode, evidence.result_digest);
            expect(evidence.report_id).toBeTruthy();
            const response = await page.request.get(
              pm + "/reports/" + evidence.report_id,
            );
            const report = await response.json();
            expect(report).toMatchObject({
              run_id: run.run_id,
              kind: "summary",
              format: "pdf",
              state: "ready",
            });
            const download = page.waitForEvent("download");
            await page
              .getByRole("button", { name: "Download PDF" })
              .press("Enter");
            const bytes = readFileSync(await (await download).path());
            expect(bytes.subarray(0, 5).toString()).toBe("%PDF-");
            expect(createHash("sha256").update(bytes).digest("hex")).toBe(
              report.digest,
            );
            expect(eligible).toBeGreaterThanOrEqual(seconds * 0.8);
            expect(eligible).toBeLessThanOrEqual(seconds * 1.2);
          },
        );
      }
    }
  });
