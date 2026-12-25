import { test as base, expect, Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { readFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { resolve } from 'node:path';

const home = process.env['AIMI_TEST_HOME'] || '../.wave1/e2e';
const credentials = new Map(
  readFileSync(resolve(home, 'demo-accounts.txt'), 'utf8')
    .trim()
    .split(/\r?\n/)
    .map((line) => line.split('\t') as [string, string]),
);
const test = base.extend<{ observed: void }>({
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
      if (!page.isClosed())
        expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);
    },
    { auto: true },
  ],
});
async function signIn(page: Page, username: string) {
  await page.goto('/login');
  await expect(page.getByText('SYNTHETIC DATA · DEMONSTRATION')).toBeVisible();
  const input = page.getByLabel('Username', { exact: true });
  await input.focus();
  await page.keyboard.type(username);
  await page.keyboard.press('Tab');
  await expect(page.getByLabel('Password', { exact: true })).toBeFocused();
  await page.keyboard.insertText(credentials.get(username)!);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'My account' })).toBeVisible();
}
async function layout(page: Page) {
  for (const width of [1366, 683, 320]) {
    await page.setViewportSize({ width, height: width === 683 ? 384 : 768 });
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth))
      .toBeLessThanOrEqual(1);
  }
  await page.setViewportSize({ width: 1366, height: 768 });
}
async function accessibility(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(results.violations.map((v) => [v.id, v.nodes.map((n) => n.target)])).toEqual([]);
}

test('sign-in, keyboard navigation, offline fonts, 200% reflow and authorization', async ({ page }) => {
  const calls: string[] = [];
  page.on('request', (r) => calls.push(new URL(r.url()).pathname));
  await signIn(page, 'platform_admin');
  await expect(page.getByText('Method · Statistical fallback')).toBeVisible();
  await layout(page);
  await expect(page.getByRole('link', { name: 'Audit trail' })).toHaveCount(0);
  await page.goto('/admin/audit');
  await expect(page.getByRole('heading', { name: 'Access denied' })).toBeVisible();
  expect(calls).not.toContain('/api/v1/admin/audit');
  expect(calls.some((path) => path.startsWith('/api/v1/pm/'))).toBe(false);
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await layout(page);
  await accessibility(page);
  expect(calls.some((path) => path.endsWith('.woff2'))).toBe(true);
});
test('administrator edits settings, keeps invalid text, and auditor sees before and after', async ({
  page,
}) => {
  await signIn(page, 'platform_admin');
  await page.getByRole('link', { name: 'Settings' }).click();
  const field = page.getByLabel('Time', { exact: true });
  const previous = await field.inputValue();
  await field.fill('12');
  await page.getByRole('button', { name: 'Save settings' }).click();
  await expect(page.getByText('Use a whole number in range.')).toBeVisible();
  await expect(field).toHaveValue('12');
  await field.fill(previous === '8' ? '7' : '8');
  const reason = 'Check ' + randomUUID();
  await page.getByLabel('Reason for change').fill(reason);
  await page.getByRole('button', { name: 'Save settings' }).click();
  await page.getByRole('button', { name: 'Confirm settings' }).click();
  await expect(page.getByText('Settings saved and recorded in the audit trail.')).toBeVisible();
  await layout(page);
  await accessibility(page);
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  const users: string[] = [];
  page.on('request', (r) => {
    if (r.url().includes('/api/v1/admin/users')) users.push('users');
  });
  await signIn(page, 'security_auditor');
  await page.goto('/admin/users');
  await expect(page.getByRole('heading', { name: 'Access denied' })).toBeVisible();
  expect(users).toEqual([]);
  await page.getByRole('link', { name: 'Audit trail' }).click();
  await page.getByLabel('Actor username or ID').fill('platform_admin');
  await page.getByRole('button', { name: 'Search' }).click();
  const row = page.locator('details').filter({ hasText: reason }).first();
  await row.locator('summary').click();
  await expect(row.getByText('Previous values')).toBeVisible();
  await expect(row.getByText('New values')).toBeVisible();
  await expect(row.getByRole('button')).toHaveCount(0);
  await layout(page);
});
test('create and edit a user, grant and revoke a scoped role, disable the account', async ({ page }) => {
  await signIn(page, 'platform_admin');
  await page.getByRole('link', { name: 'Users & roles' }).click();
  await page.getByRole('button', { name: 'New user' }).click();
  const name = 'e2e-' + randomUUID().slice(0, 8);
  await page.getByLabel('Username', { exact: true }).fill(name);
  await page.getByLabel('Display name').fill('Temporary account');
  await page.getByLabel('Temporary password').fill(randomUUID());
  await page.getByRole('button', { name: 'Create account' }).click();
  await page.getByRole('button', { name: 'Manage ' + name }).click();
  await page.getByLabel('Display name').fill('Renamed '+name);
  await page.getByRole('button', { name: 'Save name' }).click();
  await expect(page.getByText('Renamed '+name)).toBeVisible();
  await page.getByRole('button', { name: 'Grant role' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('combobox',{name:'Role'}).selectOption('PM_REVIEWER');
  await dialog.getByRole('combobox',{name:'Asset group'}).selectOption({ index: 1 });
  await dialog.getByRole('button', { name: 'Grant role' }).click();
  await page.getByRole('button', { name: 'Revoke' }).click();
  await dialog.getByLabel('Reason').fill('End of test');
  await dialog.getByRole('button', { name: 'Revoke role' }).click();
  await expect(page.getByText('No assigned roles.')).toBeVisible();
  await page.getByRole('button', { name: 'Disable account' }).click();
  await dialog.getByRole('button', { name: 'Disable account' }).click();
  await expect(page.getByRole('button', { name: 'Enable account' })).toBeVisible();
  await layout(page);
});
test('transient loss keeps previous data only after a successful refresh', async ({ page }) => {
  await signIn(page, 'platform_admin');
  const path = '**/api/v1/admin/settings/urgency';
  await page.route(path, (r) => r.abort('failed'));
  await page.getByRole('link', { name: 'Settings' }).click();
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await expect(page.getByLabel('Time', { exact: true })).toHaveCount(0);
  await page.unroute(path);
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByLabel('Time', { exact: true })).toBeVisible();
  await page.route(path, (r) => r.abort('failed'));
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByText(/Showing previous data/)).toBeVisible();
  await expect(page.getByLabel('Time', { exact: true })).toBeVisible();
});
