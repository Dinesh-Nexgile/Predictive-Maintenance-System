// Release timing probe. Emit only browser metadata, DOM observations and
// elapsed milliseconds. Never pass a password on the command line or log it.
import { chromium } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const [home, port, mode] = process.argv.slice(2);
const origin = "http://127.0.0.1:" + Number(port);
const accounts = new Map(
  readFileSync(join(home, "demo-accounts.txt"), "utf8")
    .trim()
    .split(/\r?\n/)
    .map((line) => line.split("\t")),
);
const emit = (record) => process.stdout.write(JSON.stringify(record) + "\n");
const browser = await chromium.launch({ channel: "chrome" });
let invalid = false;
let stage = mode;

async function signIn(user, link) {
  const context = await browser.newContext({
    viewport: { width: 1366, height: 768 },
    reducedMotion: "reduce",
    serviceWorkers: "block",
  });
  await context.route("**/*", (route) => {
    if (new URL(route.request().url()).origin === origin)
      return route.continue();
    invalid = true;
    return route.abort();
  });
  context.on("page", (tab) => tab.on("pageerror", () => (invalid = true)));
  const page = await context.newPage();
  await page.goto(origin + "/login");
  await page.getByLabel("Username", { exact: true }).fill(user);
  const password = page.getByLabel("Password", { exact: true });
  await password.fill(accounts.get(user));
  await password.press("Enter");
  const destination = page.getByRole("link", { name: link, exact: true });
  const href = await destination.getAttribute("href");
  await destination.click();
  await page.waitForURL(new URL(href, origin).href);
  return page;
}

async function reset() {
  const page = await signIn("pm_planner", "Equipment");
  await page.getByText("Reset or switch fixture", { exact: true }).click();
  await page.getByRole("button", { name: "Reset demo" }).click();
  const confirm = page.getByRole("button", { name: "Confirm reset" });
  await confirm.waitFor();
  const received = page.waitForResponse(origin + "/api/v1/pm/feed/reset", {
    timeout: 120000,
  });
  const start = performance.now();
  await confirm.click();
  const result = await received;
  if (!result.ok() || !(await result.json()).signed_out)
    throw Error("Reset did not commit");
  await page.getByLabel("Username", { exact: true }).waitFor();
  emit({ type: "reset", seconds: (performance.now() - start) / 1000 });
}

async function observe(page, name, expectedCells, report) {
  const selector =
    name === "equipment"
      ? "app-asset-list tbody tr td:nth-child(5)"
      : "app-availability-summary small";
  await page.locator(selector).first().waitFor();
  await page.exposeFunction("observedTime", report);
  await page.evaluate(
    ({ name, selector, expectedCells }) => {
      let last = 0;
      const sample = () => {
        if (document.hidden) return;
        const cells = [...document.querySelectorAll(selector)].filter(
          (el) =>
            el.getClientRects().length &&
            (name === "equipment" ||
              el.innerText.trim().startsWith("Assessment times")),
        );
        if (cells.length !== expectedCells) return;
        const times = cells.flatMap((el) =>
          [
            ...el.innerText.matchAll(
              /\d{2} [a-zA-Z]{3,4} \d{4}, \d{2}:\d{2}:\d{2}/g,
            ),
          ].map(([text]) => Date.parse(text.replace(",", "") + " GMT+0530")),
        );
        // The slowest displayed assessment, not a synthetic clock advanced
        // before the worker completed. Observe only after Angular renders.
        if (times.length !== expectedCells * (name === "equipment" ? 1 : 2)) return;
        const at = Math.min(...times);
        if (at > last) {
          last = at;
          void window.observedTime(at);
        }
      };
      let pending = false;
      const schedule = () => {
        if (pending) return;
        pending = true;
        requestAnimationFrame(() => {
          pending = false;
          sample();
        });
      };
      new MutationObserver(schedule).observe(document.body, {
        subtree: true,
        characterData: true,
        childList: true,
      });
      schedule();
    },
    { name, selector, expectedCells },
  );
}

async function observeEquipment() {
  stage = "first Equipment page";
  const first = await signIn("pm_planner", "Equipment");
  const pages = [first];
  // Equipment renders five rows at a time. Keep each part of the 12-asset
  // fixture visible so the sample still covers the whole scoped fleet.
  for (const number of [2, 3]) {
    const page = await first.context().newPage();
    await page.goto(first.url());
    const navigation = page.getByRole("group", { name: "Equipment pagination" });
    for (let current = 2; current <= number; current++) {
      stage = `Equipment page ${number}, loading page ${current}`;
      await navigation.getByRole("button", { name: "Next", exact: true }).click();
      await navigation.getByText(`Page ${current} of 3`, { exact: true }).waitFor();
    }
    pages.push(page);
  }
  const counts = [5, 5, 2];
  stage = "watching the three Equipment pages";
  const observed = [0, 0, 0];
  let last = 0;
  await Promise.all(
    pages.map((page, i) =>
      observe(page, "equipment", counts[i], (end) => {
        observed[i] = end;
        const oldest = Math.min(...observed);
        if (oldest > last) {
          last = oldest;
          emit({ type: "visible", name: "equipment", end: oldest });
        }
      }),
    ),
  );
}

try {
  emit({ type: "browser", version: browser.version() });
  if (mode === "reset") await reset();
  else if (mode === "observe") {
    await observeEquipment();
    stage = "watching Readiness";
    await observe(await signIn("pm_leader", "Readiness"), "readiness", 2, (end) =>
      emit({ type: "visible", name: "readiness", end }),
    );
    emit({ type: "ready" });
    await new Promise((resolve) => {
      process.stdin.once("data", resolve);
      process.stdin.once("end", resolve);
    });
    process.stdin.pause();
  } else throw Error("Unknown benchmark mode");
  if (invalid) throw Error("Unexpected browser activity");
} catch (error) {
  emit({ type: "error", stage, error: error.name });
  process.exitCode = 1;
} finally {
  await browser.close();
}
