import { test, expect, Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { randomUUID } from 'node:crypto';
import { signOut } from './fixture';

const file = resolve(process.env['AIMI_TEST_HOME'] || '../.wave1/e2e', 'demo-accounts.txt');
const accounts = Object.fromEntries(
  readFileSync(file, 'utf8')
    .trim()
    .split(/\r?\n/)
    .map((row) => row.split('\t')),
);
async function signIn(page: Page, username = 'platform_admin') {
  await page.getByLabel('Username', { exact: true }).fill(username);
  await page.getByLabel('Password', { exact: true }).fill(accounts[username]);
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/admin\/users$/);
}

test('keyboard skip link targets the current editor without navigating away', async ({ page }) => {
  await page.goto('/login');
  await signIn(page);
  await page.getByRole('link', { name: 'Settings' }).click();
  const reason = page.getByLabel('Reason for change');
  await reason.fill('keep me');
  await page.getByRole('link', { name: 'Skip to content' }).press('Enter');
  await expect(page.getByRole('main')).toBeFocused({ timeout: 3000 });
  await expect(reason).toHaveValue('keep me');
});

test('signing out in a second tab clears the original editor and draft', async ({ page }) => {
  await page.goto('/login');
  await signIn(page);
  await page.getByRole('link', { name: 'Settings' }).click();
  const reason = page.getByLabel('Reason for change');
  await reason.fill('private draft');
  const peer = await page.context().newPage();
  await peer.goto('/account');
  await signOut(peer);
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await peer.close();
  await signIn(page);
  await page.getByRole('link', { name: 'Settings' }).click();
  await expect(reason).toHaveValue('', { timeout: 3000 });
});

test('unavailable logout clears the editor and protected data, including on Back', async ({ page }) => {
  await page.goto('/login');
  await signIn(page);
  await page.getByRole('link', { name: 'Settings' }).click();
  const reason = page.getByLabel('Reason for change');
  await reason.fill('local test draft');
  await page.route('**/api/v1/auth/logout', (r) => r.abort('failed'));
  await signOut(page);
  await expect(page.getByText(/could not confirm/i)).toBeVisible({ timeout: 5000 });
  await expect(reason).toHaveCount(0);
  await page.goBack();
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await signIn(page);
  await page.getByRole('link', { name: 'Settings' }).click();
  await expect(reason).toHaveValue('');
});

test('narrow keyboard editor, invalid account inputs, conflict review, and cancellation', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto('/login');
  await signIn(page);
  const menu = page.getByRole('button', { name: 'Menu', exact: true });
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await menu.press('Enter');
  await expect(menu).toHaveAttribute('aria-expanded', 'true');
  const users = page.getByRole('link', { name: 'Users & roles' });
  await expect(users).toHaveAttribute('aria-current', 'page');
  await users.focus();
  await page.keyboard.press('Escape');
  await expect(menu).toBeFocused();
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await menu.press('Enter');
  await users.press('Enter');
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await expect(page.getByRole('main')).toBeFocused();
  await expect(page.getByRole('button', { name: 'New user' })).toBeEnabled();
  await page.getByRole('button', { name: 'New user' }).press('Enter');
  await page.getByLabel('Username', { exact: true }).fill('bad name');
  await page.getByLabel('Display name').fill('   ');
  await page.getByLabel('Temporary password').fill('short');
  await page.getByRole('button', { name: 'Create account' }).press('Enter');
  await expect(page.getByText(/Use letters, numbers/)).toBeVisible();
  await expect(page.getByText('Enter a name.')).toBeVisible();
  await expect(page.getByText('Enter at least 10 characters.')).toBeVisible();
  await page.getByRole('button', { name: 'Cancel' }).press('Enter');
  const username = 'changed-' + randomUUID().slice(0, 8);
  const me = await (await page.request.get('/api/v1/auth/me')).json();
  const headers = { 'X-CSRF-Token': me.csrf_token, 'Idempotency-Key': randomUUID() };
  const created = await (
    await page.request.post('/api/v1/admin/users', {
      headers,
      data: { username, password: randomUUID(), display_name: username, must_change_password: true },
    })
  ).json();
  await page.getByRole('button', { name: 'Refresh' }).press('Enter');
  await page.getByRole('button', { name: 'Manage ' + username }).press('Enter');
  await page.getByLabel('Display name').fill('Edited name');
  const update = await page.request.patch('/api/v1/admin/users/' + created.id, {
    headers: { ...headers, 'Idempotency-Key': randomUUID(), 'If-Match': '"' + created.version + '"' },
    data: { display_name: 'Concurrent name' },
  });
  expect(update.status()).toBe(200);
  await page.getByRole('button', { name: 'Save name' }).press('Enter');
  await expect(page.getByText('Review account changes')).toBeVisible();
  await expect(page.getByLabel('Display name')).toHaveValue('Edited name');
  await expect(page.getByRole('button', { name: 'Save name' })).toBeDisabled();
  await page.getByRole('button', { name: 'Keep draft on current version' }).press('Enter');
  await expect(page.getByRole('button', { name: 'Save name' })).toBeEnabled();
  await page.getByRole('button', { name: 'Save name' }).press('Enter');
  await expect(page.getByText('Changes saved for ' + username + '.')).toBeVisible();
  const disable = page.getByRole('button', { name: 'Disable account' });
  await expect(disable).toBeEnabled();
  await disable.press('Enter');
  await page.getByRole('dialog').waitFor();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(disable).toBeFocused();
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth))
    .toBeLessThanOrEqual(1);
});

test('the profile opens and dismisses with the keyboard in the narrow header', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto('/login');
  await signIn(page);
  await expect(page.getByRole('main').getByText('Administration', { exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Users & roles', exact: true })).toBeVisible();
  const menu = page.getByRole('button', { name: 'Menu', exact: true });
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  const profile = page.locator('button[aria-controls="profile-actions"]');
  await expect(profile).toBeVisible();
  await expect(profile).toHaveAccessibleName(/Account menu for.*platform_admin/i);
  await expect(profile).toHaveAttribute('aria-expanded', 'false');
  await profile.press('Enter');
  await expect(profile).toHaveAttribute('aria-expanded', 'true');
  const account = page.getByRole('link', { name: 'My account', exact: true });
  await page.keyboard.press('Tab');
  await expect(account).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(profile).toBeFocused();
  await expect(profile).toHaveAttribute('aria-expanded', 'false');
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await profile.press('Enter');
  await expect(account).toBeVisible();
  await page.keyboard.press('Tab');
  await expect(account).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/account$/);
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth))
    .toBeLessThanOrEqual(1);
  await expect(page.getByRole('heading', { name: 'My account', exact: true })).toBeVisible();
});
