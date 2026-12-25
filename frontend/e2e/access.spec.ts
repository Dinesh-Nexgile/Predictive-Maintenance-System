import { expect, test, Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { randomUUID } from 'node:crypto';

const file = resolve(process.env['AIMI_TEST_HOME'] || '../.wave1/e2e', 'demo-accounts.txt');
const accounts = new Map(
  readFileSync(file, 'utf8')
    .trim()
    .split(/\r?\n/)
    .map((row) => row.split('\t') as [string, string]),
);
async function login(page: Page, name: string, password = accounts.get(name)!) {
  await expect(page.getByText('SYNTHETIC DATA · DEMONSTRATION')).toBeVisible();
  await page.getByLabel('Username', { exact: true }).fill(name);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
}

test('all seven roles see only their own actions and can reload a protected route', async ({
  browser,
  baseURL,
}) => {
  const roles = [
    'platform_admin',
    'pm_reviewer',
    'pm_technician',
    'pm_leader',
    'pm_planner',
    'security_auditor',
    'ingest_service',
  ];
  for (const role of roles) {
    const context = await browser.newContext({ baseURL });
    try {
      const page = await context.newPage();
      await page.goto('/login');
      await login(page, role);
      await expect(page.getByRole('heading', { name: 'My account' })).toBeVisible();
      await expect(page.getByText(/Synthetic time · .*Asia\/Kolkata/)).toBeVisible();
      await page.reload();
      await expect(page.getByRole('heading', { name: 'My account' })).toBeVisible();
      await expect(page.getByRole('link', { name: 'Users & roles' })).toHaveCount(
        role === 'platform_admin' ? 1 : 0,
      );
      await expect(page.getByRole('link', { name: 'Audit trail' })).toHaveCount(
        role === 'security_auditor' ? 1 : 0,
      );
      await expect(page.getByRole('link', { name: 'Master data' })).toHaveCount(
        role === 'platform_admin' ? 1 : 0,
      );
      await expect(page.getByRole('link', { name: 'Models' })).toHaveCount(
        role.startsWith('pm_') || role === 'platform_admin' ? 1 : 0,
      );
      await expect(page.getByRole('link', { name: 'Equipment', exact: true })).toHaveCount(
        role.startsWith('pm_') ? 1 : 0,
      );
      await page.getByRole('navigation').getByRole('link', { name: 'Change password' }).click();
      await page.getByLabel('New password').fill('short');
      await page.getByRole('button', { name: 'Change password' }).click();
      await expect(page.getByText('Enter at least 10 characters.')).toBeVisible();
      await page.getByRole('button', { name: 'Sign out' }).click();
      await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
    } finally {
      await context.close();
    }
  }
});
test('idle warning, expiry, re-authentication, CSRF rejection and protected draft recovery', async ({
  page,
}) => {
  await page.goto('/login');
  await login(page, 'platform_admin');
  await page.getByRole('link', { name: 'Settings' }).click();
  const reason = page.getByLabel('Reason for change');
  await reason.fill('unsaved in memory');
  const now = Date.now();
  await page.clock.setFixedTime(new Date(now + 59 * 60_000));
  await expect(page.getByText(/Session expires in/)).toBeVisible();
  await page.clock.setFixedTime(new Date(now + 61 * 60_000));
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await expect(reason).toHaveCount(0);
  await page.clock.setFixedTime(new Date(Date.now()));
  await login(page, 'platform_admin');
  await page.getByRole('link', { name: 'Settings' }).click();
  await expect(reason).toHaveValue('unsaved in memory');
  await page.route('**/api/v1/admin/settings/urgency', async (r) => {
    const headers = r.request().headers();
    if (r.request().method() === 'PUT') headers['x-csrf-token'] = 'invalid-test-token';
    await r.continue({ headers });
  });
  await page.getByRole('button', { name: 'Save settings' }).click();
  await page.getByRole('button', { name: 'Confirm settings' }).click();
  await expect(page.getByText(/Session verification failed/)).toBeVisible();
  await expect(reason).toHaveCount(0);
  await login(page, 'security_auditor');
  await expect(page.getByRole('heading', { name: 'My account' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Settings' })).toHaveCount(0);
});
test('must-change account, password reset and revoked credentials', async ({ page }) => {
  const name = 'must-' + randomUUID().slice(0, 8);
  const initial = randomUUID(),
    next = randomUUID();
  const loginResult = await page.request.post('/api/v1/auth/login', {
    data: { username: 'platform_admin', password: accounts.get('platform_admin') },
  });
  const auth = await loginResult.json();
  const headers = { 'X-CSRF-Token': auth.csrf_token, 'Idempotency-Key': randomUUID() };
  const create = await page.request.post('/api/v1/admin/users', {
    headers,
    data: { username: name, display_name: name, password: initial, must_change_password: true },
  });
  expect(create.status()).toBe(201);
  await page.request.post('/api/v1/auth/logout', { headers });
  await page.goto('/login');
  await login(page, name, initial);
  await expect(page.getByText('Choose a new password to continue.')).toBeVisible();
  await page.getByLabel('Current password').fill(initial);
  await page.getByLabel('New password').fill(next);
  await page.getByRole('button', { name: 'Change password' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await login(page, name, initial);
  await expect(page.getByText('Username or password is incorrect.')).toBeVisible();
  await login(page, name, next);
  await expect(page.getByRole('heading', { name: 'My account' })).toBeVisible();
});
