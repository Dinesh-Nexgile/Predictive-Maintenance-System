import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { resolve } from 'node:path';

test('a newer settings version requires review and an administrator grant revokes the old browser session', async ({
  page,
  browser,
  baseURL,
}) => {
  const accounts = Object.fromEntries(
    readFileSync(resolve(process.env['AIMI_TEST_HOME'] || '../.wave1/e2e', 'demo-accounts.txt'), 'utf8')
      .trim()
      .split(/\r?\n/)
      .map((row) => row.split('\t')),
  );
  const signIn = await page.request.post('/api/v1/auth/login', {
    data: { username: 'platform_admin', password: accounts.platform_admin },
  });
  expect(signIn.status()).toBe(200);
  const auth = await signIn.json();
  const headers = () => ({ 'X-CSRF-Token': auth.csrf_token as string, 'Idempotency-Key': randomUUID() });
  const settingsPath = '/api/v1/admin/settings/urgency';
  await page.goto('/admin/settings');
  const draft = page.getByLabel('Reason for change');
  await draft.fill('Retain this draft');
  const current = await (await page.request.get(settingsPath)).json();
  const time = current.value.time_weight === 3 ? 4 : 3;
  const newer = await page.request.put(settingsPath, {
    headers: { ...headers(), 'If-Match': '"' + current.version + '"' },
    data: { value: { ...current.value, time_weight: time }, reason: 'Parallel editor' },
  });
  expect(newer.status()).toBe(200);
  await page.getByRole('button', { name: 'Save settings' }).click();
  await page.getByRole('button', { name: 'Confirm settings' }).click();
  await expect(page.getByText('Review changes before saving')).toBeVisible();
  await expect(draft).toHaveValue('Retain this draft');
  await expect(page.getByRole('button', { name: 'Save settings' })).toBeDisabled();
  await page.getByRole('button', { name: 'Use server values' }).click();
  await expect(page.getByLabel('Time', { exact: true })).toHaveValue(String(time));
  const username = 'scope-' + randomUUID().slice(0, 8);
  const password = randomUUID();
  const added = await page.request.post('/api/v1/admin/users', {
    headers: headers(),
    data: { username, password, display_name: username, must_change_password: false },
  });
  expect(added.status()).toBe(201);
  const other = await browser.newContext({ baseURL });
  try {
    const tab = await other.newPage();
    await tab.goto('/login');
    await tab.getByLabel('Username', { exact: true }).fill(username);
    await tab.getByLabel('Password', { exact: true }).fill(password);
    await tab.getByRole('button', { name: 'Sign in' }).click();
    await expect(tab.getByRole('heading', { name: 'My account' })).toBeVisible();
    await page.getByRole('link', { name: 'Users & roles' }).click();
    await page.getByRole('button', { name: 'Manage ' + username }).click();
    await page.getByRole('button', { name: 'Grant role' }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByRole('combobox', { name: 'Role' }).selectOption('PM_REVIEWER');
    await dialog.getByRole('combobox', { name: 'Asset group' }).selectOption({ index: 1 });
    await dialog.getByRole('button', { name: 'Grant role' }).click();
    await expect(page.getByRole('button', { name: 'Revoke' })).toBeVisible();
    await tab.reload();
    await expect(tab.getByRole('heading', { name: 'Sign in' })).toBeVisible();
    await expect(tab.getByRole('link', { name: 'Change password' })).toHaveCount(0);
  } finally {
    await other.close();
  }
});
