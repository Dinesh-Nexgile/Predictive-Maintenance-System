import { test as base, expect, APIRequestContext, Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { readFileSync } from 'node:fs';

import { resolve } from 'node:path';

const home = process.env['AIMI_TEST_HOME'] || '../.wave1/e2e';
const credentials = new Map(
  readFileSync(resolve(home, 'demo-accounts.txt'), 'utf8')
    .trim()
    .split(/\r?\n/)
    .map((line) => line.split('\t') as [string, string]),
);

export const sidebarPaths = {
  pm_technician: ['/pm/jobs', '/pm/assets', '/pm/schedule'],
  pm_planner: [
    '/pm/dashboard', '/pm/categories', '/pm/alerts', '/pm/assets', '/pm/readiness', '/pm/continuity',
    '/pm/schedule', '/pm/planning-inputs', '/pm/resources', '/pm/what-if', '/pm/costs',
    '/pm/decisions', '/pm/recurring', '/pm/forecast-review', '/pm/models', '/pm/playback',
  ],
  pm_leader: ['/pm/readiness', '/pm/assets', '/pm/alerts', '/pm/schedule', '/pm/costs', '/pm/recurring'],
  pm_reviewer: [
    '/pm/forecast-review', '/pm/decisions', '/pm/recurring', '/pm/models',
    '/pm/assets', '/pm/alerts', '/pm/continuity',
  ],
  platform_admin: ['/admin/users', '/admin/settings', '/admin/master-data', '/pm/models'],
  security_auditor: ['/admin/audit'],
  ingest_service: [],
} as const;

export const test = base.extend<{ observed: void }>({
  observed: [
    async ({ page, baseURL, browser }, use) => {
      const issues: string[] = [];
      page.on('pageerror', (e) => issues.push(e.message));
      page.on('console', (m) => {
        if (m.type() === 'error' && !/Failed to load resource|NetworkError/.test(m.text()))
          issues.push(m.text().slice(0, 120));
      });
      page.on('request', (r) => {
        if (new URL(r.url()).origin !== baseURL) issues.push('external request');
      });
      page.on('response', (r) => {
        if (r.status() >= 400 && ![401, 403, 409, 429].includes(r.status()))
          issues.push(r.status() + ' ' + new URL(r.url()).pathname);
      });
      console.log('Engine version', browser.version());
      await use();
      expect(issues).toEqual([]);
      // A failure during API setup may leave an opaque about:blank page.
      if (!page.isClosed() && page.url() !== 'about:blank')
        expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);
    },
    { auto: true },
  ],
});
export async function signInApi(request: APIRequestContext, username: string): Promise<string> {
  const response = await request.post('/api/v1/auth/login', {
    data: { username, password: credentials.get(username) },
  });
  expect(response.status()).toBe(200);
  return (await response.json()).csrf_token;
}
export async function signIn(page: Page, username: string) {
  await page.goto('/login');
  const input = page.getByLabel('Username', { exact: true });
  await input.focus();
  await page.keyboard.type(username);
  await page.keyboard.press('Tab');
  await expect(page.getByLabel('Password', { exact: true })).toBeFocused();
  await page.keyboard.insertText(credentials.get(username)!);
  await page.keyboard.press('Enter');
  await expect(page).not.toHaveURL(/\/login$/);
  await expect(page.locator('main h1')).toBeVisible();
  await expect(page.getByRole('banner')).toBeVisible();
}
export async function signOut(page: Page) {
  await page.locator('button[aria-controls="profile-actions"]').click();
  await page.getByRole('button', { name: 'Sign out', exact: true }).click();
}
export async function layout(page: Page) {
  for (const width of [1366, 683, 320]) {
    await page.setViewportSize({ width, height: width === 683 ? 384 : 768 });
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth))
      .toBeLessThanOrEqual(1);
  }
  await page.setViewportSize({ width: 1366, height: 768 });
}
export async function accessibility(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(results.violations.map((v) => [v.id, v.nodes.map((n) => n.target)])).toEqual([]);
}

export { expect };
