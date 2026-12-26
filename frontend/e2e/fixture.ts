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
  await expect(page.getByText('SYNTHETIC DATA · DEMONSTRATION')).toBeHidden();
  await page.keyboard.type(username);
  await page.keyboard.press('Tab');
  await expect(page.getByLabel('Password', { exact: true })).toBeFocused();
  await page.keyboard.insertText(credentials.get(username)!);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'My account' })).toBeVisible();
  await expect(page.getByText('SYNTHETIC DATA · DEMONSTRATION')).toBeVisible();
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
