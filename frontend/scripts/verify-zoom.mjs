/** Run only against a disposable local test instance with fresh synthetic accounts. */
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { chromium, firefox } from '@playwright/test';

const home = resolve(process.env.AIMI_TEST_HOME || '');
const port = Number(process.env.AIMI_TEST_PORT);
assert(process.env.AIMI_TEST_HOME && Number.isInteger(port) && port > 0 && port <= 65535);
const origin = 'http://127.0.0.1:' + port;
const accounts = Object.fromEntries(
  readFileSync(join(home, 'demo-accounts.txt'), 'utf8').trim().split(/\r?\n/).map((line) => line.split('\t')),
);

async function launch(channel) {
  // Use an empty profile unique to this run. Never edit a user's profile.
  if (channel === 'firefox') {
    const browser = await firefox.launch({
      headless: true,
      firefoxUserPrefs: {
        'browser.zoom.full': true,
        'zoom.minPercent': 200,
        'zoom.maxPercent': 300,
        'toolkit.zoomManager.zoomValues': '2,2.5,3',
      },
    });
    return browser.newContext({ viewport: { width: 1366, height: 768 } });
  }
  const profile = mkdtempSync(join(home, 'zoom-'));
  mkdirSync(join(profile, 'Default'));
  const zoom = Math.log(2) / Math.log(1.2);
  writeFileSync(
    join(profile, 'Default', 'Preferences'),
    JSON.stringify({ partition: { default_zoom_level: { x: zoom } } }),
  );
  return chromium.launchPersistentContext(profile, {
    channel,
    headless: true,
    viewport: null,
    args: ['--window-size=1366,768', '--force-device-scale-factor=1', '--disable-background-networking'],
  });
}

for (const channel of ['chrome', 'msedge', 'firefox']) {
  const context = await launch(channel);
  try {
    const page = context.pages()[0] ?? await context.newPage();
    // Load a blank, local document first so Firefox initializes full-page
    // zoom for the new tab before the first application navigation.
    if (channel === 'firefox') await page.goto('data:text/html,<title>Zoom check</title>');
    page.setDefaultTimeout(30000);
    const errors = [];
    page.on('pageerror', (err) => errors.push(err.name));
    page.on('request', (req) => {
      const url = new URL(req.url());
      if (url.protocol.startsWith('http') && url.origin !== origin) errors.push('External request');
    });
    console.log(channel, context.browser().version());
    async function check(label) {
      await page.getByRole('heading', { name: label, exact: true }).waitFor();
      await page.evaluate(() => document.fonts.ready.then(() => null));
      const [dpr, width, height, scrollWidth] = await page.evaluate(() => [
        devicePixelRatio, innerWidth, innerHeight, document.documentElement.scrollWidth,
      ]);
      console.log(channel, label, width, height, scrollWidth);
      // Playwright's fixed Firefox viewport overrides DPR. Full zoom must
      // halve its CSS layout width. Chromium uses the native window here.
      if (channel === 'firefox') assert.equal(width, 683);
      else assert.ok(Math.abs(dpr - 2) < 0.01 && width <= 690 && width >= 660);
      assert.ok(scrollWidth <= width);
    }
    async function signIn(role) {
      await page.getByLabel('Username', { exact: true }).fill(role);
      await page.getByLabel('Password', { exact: true }).fill(accounts[role]);
      await page.keyboard.press('Enter');
      await check('My account');
    }
    async function signOut() {
      const button = page.getByRole('button', { name: 'Sign out' });
      if (channel === 'firefox') {
        // Firefox full-page zoom halves the layout width. The Playwright
        // mouse still takes coordinates in the original viewport.
        const target = await button.evaluate((el) => {
          el.scrollIntoView({ block: 'center' });
          const r = el.getBoundingClientRect();
          const x = r.left + r.width / 2;
          const y = r.top + r.height / 2;
          return { x, y, width: innerWidth, visible: document.elementFromPoint(x, y) === el };
        });
        assert.ok(target.visible, 'Sign out is obscured');
        const scale = page.viewportSize().width / target.width;
        await page.mouse.click(target.x * scale, target.y * scale);
      } else {
        await button.click();
      }
      await check('Sign in');
    }
    await page.goto(origin);
    await check('Sign in');
    await signIn('platform_admin');
    for (const label of ['Change password', 'Users & roles', 'Settings']) {
      await page.getByRole('link', { name: label, exact: true }).first().press('Enter');
      if (label === 'Users & roles') await page.getByRole('button', { name: 'New user' }).waitFor();
      if (label === 'Settings') await page.getByLabel('Reason for change').waitFor();
      await check(label);
    }
    await page.getByLabel('Reason for change').fill('Temporary keyboard draft');
    await page.getByRole('link', { name: 'Skip to content' }).press('Enter');
    await page.waitForFunction(() => document.activeElement.tagName === 'MAIN');
    assert.equal(await page.getByLabel('Reason for change').inputValue(), 'Temporary keyboard draft');
    await page.getByRole('link', { name: 'Master data' }).press('Enter');
    await page.getByText('Protected').first().waitFor();
    await check('Master data');
    await page.getByRole('button', { name: 'New record' }).press('Enter');
    await page.getByLabel(/^Code/).waitFor();
    await check('Master data');
    await signOut();
    await signIn('pm_planner');
    await page.getByRole('link', { name: 'Equipment', exact: true }).press('Enter');
    await page.getByText('12 total').waitFor();
    await page.getByRole('group', { name: 'Speed' }).waitFor();
    await check('Equipment');
    await page.getByLabel('Asset tag').fill('LV-05');
    await page.getByLabel('Asset tag').press('Enter');
    await page.getByText('1 total').waitFor();
    await page.getByRole('link', { name: 'LV-05' }).press('Enter');
    await page.getByRole('button', { name: /L01/ }).press('Enter');
    await page.getByRole('region', { name: 'Signal readings' }).waitFor();
    await check('LV-05');
    await signOut();
    await signIn('security_auditor');
    await page.getByRole('link', { name: 'Audit trail' }).press('Enter');
    await page.getByRole('heading', { name: /events/ }).waitFor();
    await check('Audit trail');
    await signOut();
    assert.deepEqual(errors, []);
  } finally {
    await context.browser().close();
  }
}
