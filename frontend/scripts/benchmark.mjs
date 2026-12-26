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

async function signIn(user, link) {
  const page = await browser.newPage({
    viewport: { width: 1366, height: 768 },
    reducedMotion: "reduce",
    serviceWorkers: "block",
  });
  await page.route("**/*", (route) => {
    if (new URL(route.request().url()).origin === origin)
      return route.continue();
    invalid = true;
    return route.abort();
  });
  page.on("pageerror", () => (invalid = true));
  await page.goto(origin + "/login");
  await page.getByLabel("Username", { exact: true }).fill(user);
  const password = page.getByLabel("Password", { exact: true });
  await password.fill(accounts.get(user));
  await password.press("Enter");
  await page.getByRole("link", { name: link, exact: true }).click();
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

async function observe(page, name) {
  const selector =
    name === "equipment"
      ? "app-asset-list tbody tr td:nth-child(5)"
      : "app-availability-summary small";
  await page.locator(selector).first().waitFor();
  await page.exposeFunction("observedTime", (end) =>
    emit({ type: "visible", name, end }),
  );
  await page.evaluate(
    ({ name, selector }) => {
      let last = 0;
      const sample = () => {
        if (document.hidden) return;
        const cells = [...document.querySelectorAll(selector)].filter(
          (el) =>
            el.getClientRects().length &&
            (name === "equipment" ||
              el.innerText.trim().startsWith("Assessment times")),
        );
        if (cells.length !== (name === "equipment" ? 12 : 2)) return;
        const times = cells.flatMap((el) =>
          [
            ...el.innerText.matchAll(
              /\d{2} [a-zA-Z]{3,4} \d{4}, \d{2}:\d{2}:\d{2}/g,
            ),
          ].map(([text]) => Date.parse(text.replace(",", "") + " GMT+0530")),
        );
        // The slowest displayed assessment, not a synthetic clock advanced
        // before the worker completed. Observe only after Angular renders.
        if (times.length !== (name === "equipment" ? 12 : 4)) return;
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
    { name, selector },
  );
}

try {
  emit({ type: "browser", version: browser.version() });
  if (mode === "reset") await reset();
  else if (mode === "observe") {
    await observe(await signIn("pm_planner", "Equipment"), "equipment");
    await observe(await signIn("pm_reviewer", "Readiness"), "readiness");
    emit({ type: "ready" });
    await new Promise((resolve) => {
      process.stdin.once("data", resolve);
      process.stdin.once("end", resolve);
    });
    process.stdin.pause();
  } else throw Error("Unknown benchmark mode");
  if (invalid) throw Error("Unexpected browser activity");
} catch {
  emit({ type: "error" });
  process.exitCode = 1;
} finally {
  await browser.close();
}
