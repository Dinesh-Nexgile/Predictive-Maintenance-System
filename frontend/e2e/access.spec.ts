import { expect, test, Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { randomUUID } from 'node:crypto';
import { accessibility, layout, sidebarPaths, signOut } from './fixture';

const file = resolve(process.env['AIMI_TEST_HOME'] || '../.wave1/e2e', 'demo-accounts.txt');
const accounts = new Map(
  readFileSync(file, 'utf8')
    .trim()
    .split(/\r?\n/)
    .map((row) => row.split('\t') as [string, string]),
);
async function login(page: Page, name: string, password = accounts.get(name)!) {
  await page.getByLabel('Username', { exact: true }).fill(name);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
}

test('all seven roles see their approved sidebar and can reload a protected route', async ({
  browser,
  baseURL,
}) => {
  const homes: Record<keyof typeof sidebarPaths, string> = {
    platform_admin: '/admin/users',
    pm_reviewer: '/pm/alerts',
    pm_technician: '/pm/jobs',
    pm_leader: '/pm/readiness',
    pm_planner: '/pm/dashboard',
    security_auditor: '/admin/audit',
    ingest_service: '/account',
  };

  for (const role of Object.keys(sidebarPaths) as (keyof typeof sidebarPaths)[]) {
    const landing = homes[role];
    const context = await browser.newContext({ baseURL });
    try {
      const page = await context.newPage();
      await page.goto('/login');
      await login(page, role);
      await expect(page).toHaveURL(new RegExp(landing + '$'));
      const nav = page.getByRole('navigation', { name: 'Workspace' });
      const topbar = page.locator('header.topline');
      const profile = topbar.locator('button[aria-controls="profile-actions"]');
      const signOutButton = topbar.getByRole('button', { name: 'Sign out', exact: true });
      await expect(page.locator('aside [aria-controls="profile-actions"]')).toHaveCount(0);
      const account = page.getByRole('link', { name: 'My account', exact: true });
      await expect(profile).toContainText(role);
      await expect(profile).toHaveAttribute('aria-expanded', 'false');
      await expect(account).toHaveCount(0);
      await page.reload();
      await expect(page).toHaveURL(new RegExp(landing + '$'));
      await expect(page.locator('main h1')).toBeVisible();
      const expected = sidebarPaths[role];
      await expect(nav).toHaveCount(expected.length ? 1 : 0);
      await expect(nav.getByRole('link')).toHaveCount(expected.length);
      const items = await nav.getByRole('link').evaluateAll(
        (links) => links.map((link) => link.getAttribute('href')),
      );
      expect(items).toEqual([...expected]);
      if (role === 'pm_planner') {
        await expect(nav.getByRole('group', { name: 'Demo' }).getByRole('link', { name: 'Playback' })).toBeVisible();
      }
      await profile.click();
      await expect(account).toBeVisible();
      await expect(signOutButton).toBeVisible();
      await page.locator('main h1').click();
      await expect(account).toHaveCount(0);
      await expect(signOutButton).toHaveCount(0);
      await profile.click();
      await account.click();
      await expect(profile).toHaveAttribute('aria-expanded', 'false');
      await expect(page).toHaveURL(/\/account$/);
      const security = page.getByRole('region', { name: 'Security' });
      await security.getByText('Change password', { exact: true }).click();
      const editor = security.locator('app-password-form');
      await editor.getByLabel('New password').fill('short');
      await editor.getByRole('button', { name: 'Change password' }).click();
      await expect(editor.getByText('Enter at least 10 characters.')).toBeVisible();
      await security.locator('summary').click();
      await expect(editor).toHaveCount(0);
      await signOut(page);
      await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
    } finally {
      await context.close();
    }
  }
});

test('planner dashboard uses scoped equipment counts and displays recorded sensor history', async ({ page }, info) => {
  await page.goto('/login');
  await login(page, 'pm_planner');
  await expect(page).toHaveURL(/\/pm\/dashboard$/);
  await expect(page.getByRole('heading', { name: 'Planner dashboard' })).toBeVisible();

  const response = await page.request.get('/api/v1/pm/assets?limit=200');
  expect(response.ok()).toBe(true);
  const data = (await response.json()) as { total: number; items: { asset_class: string; availability: string }[] };
  expect(data.items).toHaveLength(data.total);
  const summary = page.getByRole('table');
  for (const [category, domain] of [['Land', 'land'], ['Factory', 'factory'], ['Aviation', 'air'], ['Marine', 'marine']]) {
    const row = summary.getByRole('row').filter({ has: page.getByRole('link', { name: category, exact: true }) });
    const assets = data.items.filter((item) => item.asset_class === domain);
    await expect(row.getByRole('cell').nth(0)).toHaveText(String(assets.length));
    await expect(row.getByRole('cell').nth(1)).toHaveText(String(assets.filter((item) => item.availability === 'known_available').length));
    await expect(row.getByRole('link')).toHaveAttribute('href', `/pm/assets?domain=${domain}`);
  }
  await expect(summary.getByRole('row')).toHaveCount(5);

  const trend = page.getByRole('region', { name: 'Sensor trend' });
  await expect(trend.locator('canvas').first()).toBeVisible();
  const history = page.waitForResponse((reply) => reply.ok() && /\/components\/[^/]+\/history\?/.test(reply.url()));
  await trend.getByLabel('Reading period').selectOption('168');
  const readings = await history;
  const window = new URL(readings.url()).searchParams;
  expect(Date.parse(window.get('to')!) - Date.parse(window.get('from')!)).toBe(168 * 3_600_000);
  await expect(trend.getByRole('link', { name: 'Open full equipment history' })).toHaveAttribute('href', /\/pm\/assets\//);
  if (process.env['AIMI_DASHBOARD_VERIFIED'] === 'yes') {
    const verified = page.getByRole('region', { name: 'Latest verified maintenance' });
    await expect(verified.getByText('Verified', { exact: true })).toBeVisible();
    await expect(verified.getByText('LV-07', { exact: false })).toBeVisible();
    await expect(verified.getByText('180 min')).toBeVisible();
    await expect(trend.getByText('Before service')).toBeVisible();
    await expect(trend.getByText('After service')).toBeVisible();
  }
  if (process.env['AIMI_DASHBOARD_PREVIEW'] === '1') {
    await page.screenshot({ path: info.outputPath('dashboard-desktop.png'), fullPage: true });
  }
  await layout(page);
  await accessibility(page);
  await page.setViewportSize({ width: 390, height: 844 });
  const equipment = page.getByRole('region', { name: 'Equipment counts by category' });
  await expect.poll(() => equipment.evaluate((table) => table.scrollWidth - table.clientWidth)).toBeLessThanOrEqual(1);
  if (process.env['AIMI_DASHBOARD_PREVIEW'] === '1') {
    await page.screenshot({ path: info.outputPath('dashboard-mobile.png'), fullPage: true });
  }
});

test('Categories links each equipment category to its filter', async ({ page }) => {
  await page.goto('/login');
  await login(page, 'pm_planner');
  await page.getByRole('link', { name: 'Categories', exact: true }).click();
  await expect(page).toHaveURL(/\/pm\/categories$/);
  const heading = page.getByRole('heading', { name: 'Categories', exact: true });
  await expect(heading).toBeVisible();
  await expect(heading).toHaveCSS('font-family', /IBM Plex Sans/);
  await expect(page.getByRole('heading', { name: 'Equipment categories' })).toHaveCSS('font-size', '17px');
  const categories = page.getByRole('region', { name: 'Equipment categories' });
  const cardFor = (name: string) => categories.getByRole('article', { name, exact: true });
  const previews = new Set<string>();
  for (const [name, code, equipment] of [
    ['Land', 'land', 'Vehicle cooling pump'],
    ['Factory', 'factory', 'CNC spindle assembly'],
    ['Aviation', 'air', 'Turbofan engine'],
    ['Marine', 'marine', 'Seawater pump'],
  ]) {
    const card = cardFor(name);
    await expect(card.getByRole('link')).toHaveAttribute('href', `/pm/assets?domain=${code}`);
    await expect(card.locator('.category-art')).toHaveCSS('background-image', /category-equipment\.webp/);
    await expect(card.getByText(equipment, { exact: true })).toBeVisible();
    await expect(card.getByRole('heading', { name })).toBeVisible();
    await expect(card.locator('.category-summary')).toContainText(/\S+/);
    await expect(card.getByRole('list', { name: 'Equipment examples' }).getByRole('listitem')).toHaveCount(3);
    await expect(card.getByText(/Simulated sample|Latest readings/)).toHaveCount(0);
    if (await card.getByRole('link', { name: `Preview ${name} equipment` }).isVisible()) previews.add(name);
  }
  for (const [name, count] of [['Factory', 5], ['Aviation', 5], ['Marine', 3]] as const) {
    if (previews.has(name)) {
      await expect(cardFor(name).locator('.category-count')).toHaveText(`${count} assets available`);
    }
  }
  const active = categories.locator('.active-category');
  const activeNames = await active.locator('.category-title').allTextContents();
  const loadedCounts = await active.locator('.category-number').allTextContents();
  await expect(page.locator('.equipment-total')).toHaveText(String(loadedCounts.reduce((total, value) => total + Number(value), 0)));
  await expect(page.getByRole('link', { name: 'Review alerts' })).toHaveAttribute('href', '/pm/alerts');
  await expect(page.getByRole('link', { name: 'Open schedule' })).toHaveAttribute('href', '/pm/schedule');
  await expect(page.getByRole('region', { name: 'Assets', exact: true })).toHaveCount(0);
  if (process.env['AIMI_DASHBOARD_PREVIEW'] === '1') {
    await page.mouse.move(1, 1);
    await page.screenshot({ path: test.info().outputPath('planner-dashboard-desktop.png') });
  }
  await page.setViewportSize({ width: 1024, height: 600 });
  await expect(cardFor('Marine')).toBeInViewport({ ratio: 1 });
  if (process.env['AIMI_DASHBOARD_PREVIEW'] === '1') {
    await page.screenshot({ path: test.info().outputPath('planner-dashboard-compact-desktop.png') });
  }
  await page.setViewportSize({ width: 1366, height: 768 });
  const picked = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return url.pathname === '/api/v1/pm/assets' && url.searchParams.get('domain') === 'factory';
  });
  await cardFor('Factory').getByRole('link').click();
  expect((await picked).ok()).toBe(true);
  await expect(page).toHaveURL(/\/pm\/assets\?domain=factory$/);
  if (previews.has('Factory')) {
    const factory = page.getByRole('region', { name: 'Factory equipment' });
    await expect(factory.getByRole('rowheader')).toHaveCount(5);
    await expect(factory.getByRole('cell', { name: /Spindle bearing/ }).first()).toBeVisible();
    await factory.getByRole('button', { name: 'Compare readings' }).click();
    const readings = factory.getByRole('table', { name: 'Factory equipment sample readings' });
    await expect(readings.locator('tbody .value')).toHaveCount(10);
    await expect(readings.locator('tbody .value').first()).toContainText('mm/s');
  }
  const equipment = page.getByRole('navigation', { name: 'Equipment categories' });
  if (activeNames.length === 1) {
    await expect(equipment.getByRole('link', { name: activeNames[0], exact: true })).toHaveCount(0);
  }
  for (const [name, count] of [['Aviation', 5], ['Marine', 3]] as const) {
    if (previews.has(name)) {
      await equipment.getByRole('link', { name, exact: true }).click();
      await expect(page.getByRole('region', { name: `${name} equipment` }).getByRole('rowheader')).toHaveCount(count);
    }
  }
  await equipment.getByRole('link', { name: 'Current equipment', exact: true }).click();
  await expect(page).toHaveURL(/\/pm\/assets$/);
  await page.getByRole('link', { name: 'Categories', exact: true }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(categories.getByText(/^assets? (loaded|available)$/)).toHaveCount(4);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  const marine = cardFor('Marine');
  await marine.evaluate((card) => card.scrollIntoView({ block: 'center' }));
  await expect(marine).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  if (process.env['AIMI_DASHBOARD_PREVIEW'] === '1') {
    await page.screenshot({ path: test.info().outputPath('planner-dashboard-mobile.png'), fullPage: true });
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
  await expect(page.getByRole('heading', { name: 'Audit trail' })).toBeVisible();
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

  const replacement = randomUUID();
  const security = page.getByRole('region', { name: 'Security' });
  await security.getByText('Change password', { exact: true }).click();
  const editor = security.locator('app-password-form');
  await editor.getByLabel('Current password').fill(next);
  await editor.getByLabel('New password').fill(replacement);
  await editor.getByRole('button', { name: 'Change password' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await login(page, name, replacement);
  await expect(page.getByRole('heading', { name: 'My account' })).toBeVisible();
});
