import { randomUUID } from 'node:crypto';
import { test, expect, signIn, signOut, signInApi, layout, accessibility } from './fixture';

test('leader searches June equipment, inspects evidence and returns with filters', async ({ page }) => {
  await signIn(page, 'pm_leader');
  await expect(page.locator('app-availability-summary').first()).toBeVisible();
  const calls: string[] = [];
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (url.pathname === '/api/v1/pm/alerts' && url.searchParams.get('limit') === '1') return;
    calls.push(url.pathname);
  });
  await page.goto('/pm/models');
  await expect(page.getByRole('heading', { name: 'Models', exact: true })).toBeVisible();
  expect(
    calls.filter((url) => url.startsWith('/api/v1/pm/') && !url.startsWith('/api/v1/pm/models')),
  ).toEqual([]);
  await page.getByRole('link', { name: 'Equipment', exact: true }).press('Enter');
  await expect(page.getByText('12 total')).toBeVisible();
  await expect(page.locator('app-simulation-status')).toContainText('Simulation paused');
  await expect(page.getByRole('link', { name: 'Open Playback' })).toHaveCount(0);
  await expect(page.getByRole('group', { name: 'Speed' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Master data' })).toHaveCount(0);
  await layout(page);
  await accessibility(page);
  const tag = page.getByLabel('Asset tag');
  await tag.fill('LV-05');
  await page.getByRole('button', { name: /Component and profile filters/i }).press('Enter');
  await page.getByLabel('Revision').fill('0');
  await page.getByRole('button', { name: 'Search', exact: true }).press('Enter');
  await expect(page.getByText(/Use a positive whole number/)).toBeVisible();
  await page.getByLabel('Revision').fill('1');
  await page.getByLabel('Profile', { exact: true }).fill('L01');
  await tag.press('Enter');
  await expect(page.getByText('1 total')).toBeVisible();
  await page.getByRole('link', { name: 'LV-05' }).press('Enter');
  await page.getByRole('button', { name: /L01/ }).press('Enter');
  await expect(page.getByRole('heading', { name: 'LV-05', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Equipment briefing' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Current evidence' })).toContainText(/missing|stale/i);
  await expect(
    page.getByRole('region', { name: 'Current evidence' }).getByRole('row', { name: /temperature/i }),
  ).toContainText(/missing|stale/i);
  await page.getByRole('tab', { name: 'Sensor history' }).click();
  const history = page.getByRole('region', { name: 'Signal readings' });
  await expect(history).toBeVisible();
  await expect(page.locator('app-signal-history canvas').first()).toBeVisible();
  await layout(page);
  await accessibility(page);
  await page.getByText('Change date range', { exact: true }).click();
  await page.getByLabel('From', { exact: true }).fill('2026-06-01T06:00');
  await page.getByLabel('To', { exact: true }).fill('2026-05-31T06:00');
  await page.getByRole('button', { name: 'Show period' }).click();
  await expect(page.getByText('From must be earlier than To.')).toBeVisible();
  await page.getByRole('button', { name: 'Latest 24 hours' }).click();
  await expect(history).toBeVisible();
  await page.goBack();
  await expect(tag).toHaveValue('LV-05');
  await expect(page.getByLabel('Profile', { exact: true })).toHaveValue('L01');
  await expect(page.getByText('1 total')).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await expect(page.getByText('12 total')).toBeVisible();
  await page.goto('/admin/master-data');
  await expect(page.getByRole('heading', { name: 'Access denied' })).toBeVisible();
  expect(calls.some((url) => url.includes('/pm/master'))).toBe(false);
});

test('equipment refresh retries failed loads and displays authorized equipment', async ({ page }) => {
  await signIn(page, 'pm_reviewer');
  const path = (url: URL) => url.pathname === '/api/v1/pm/assets';
  await page.route(path, (r) => r.abort('failed'));
  await page.getByRole('link', { name: 'Equipment', exact: true }).click();
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await expect(page.getByRole('link', { name: 'LV-05' })).toHaveCount(0);
  await page.unroute(path);
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  await expect(page.getByRole('link', { name: 'LV-05' })).toBeVisible();
  await page.route(path, (r) => r.abort('failed'));
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await expect(page.getByRole('link', { name: 'LV-05' })).toHaveCount(0);
  await page.unroute(path);
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  await expect(page.getByRole('link', { name: 'LV-05' })).toBeVisible();
  await signOut(page);
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'LV-05' })).toHaveCount(0);
});

test('platform administrator edits isolated configuration and cancels a minimal reset', async ({ page }) => {
  const calls: string[] = [];
  page.on('request', (r) => calls.push(new URL(r.url()).pathname));
  await signIn(page, 'platform_admin');
  await page.getByRole('link', { name: 'Master data' }).press('Enter');
  await expect(page.getByText('Protected').first()).toBeVisible();
  await page.getByLabel('Resource').selectOption('fleets');
  await page.getByRole('button', { name: 'New record' }).click();
  await page.getByRole('button', { name: 'Save record' }).press('Enter');
  await expect(page.getByText('Required.').first()).toBeVisible();
  const code = 'UI-' + randomUUID().slice(0, 8);
  await page.getByLabel(/^Code/).fill(code);
  await page.getByLabel(/^Name/).fill('New fleet');
  await page.getByRole('button', { name: 'Save record' }).press('Enter');
  await page.keyboard.press('Escape');
  await expect(page.getByLabel(/^Name/)).toHaveValue('New fleet');
  await page.getByRole('button', { name: 'Save record' }).press('Enter');
  await page.getByRole('button', { name: 'Confirm record' }).click();
  const edit = page.getByRole('button', { name: new RegExp('Edit ' + code) });
  await edit.click();
  await page.getByLabel(/^Name/).fill('Edited fleet');
  await page.getByRole('button', { name: 'Save record' }).click();
  await page.getByRole('button', { name: 'Confirm record' }).click();
  await expect(page.getByText(/Record saved.*Edited fleet/)).toBeVisible();
  await layout(page);
  await accessibility(page);
  await page.getByRole('link', { name: 'Settings' }).click();
  await page.getByRole('button', { name: 'Check reset status' }).click();
  await page.getByRole('button', { name: 'Reset demo' }).click();
  await expect(page.getByRole('dialog')).toContainText('signs everyone out');
  await page.getByRole('button', { name: 'Cancel', exact: true }).last().press('Enter');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.goto('/pm/assets');
  await expect(page.getByRole('heading', { name: 'Access denied' })).toBeVisible();
  expect(
    calls.filter(
      (url) => url.startsWith('/api/v1/pm/') && !url.includes('/master/') && url !== '/api/v1/pm/feed',
    ),
  ).toEqual([]);
});

test('planner controls playback while Equipment keeps its filter draft', async ({
  page,
}) => {
  await signIn(page, 'pm_planner');
  await page.getByRole('link', { name: 'Equipment', exact: true }).press('Enter');
  await expect(page.locator('app-simulation-status')).toContainText('Simulation paused');
  await expect(page.getByRole('heading', { name: 'Equipment simulation' })).toHaveCount(0);
  await page.getByRole('link', { name: 'Open Playback' }).press('Enter');
  const panel = page.getByRole('region', { name: 'Equipment simulation' });
  await expect(panel.getByText(/^paused$/i)).toBeVisible();
  await panel.getByText('Simulation settings', { exact: true }).press('Enter');
  for (const n of [2, 4, 1]) {
    const speed = panel.getByRole('button', { name: n + '×', exact: true });
    if ((await speed.getAttribute('aria-pressed')) !== 'true') await speed.click();
    await expect(speed).toHaveAttribute('aria-pressed', 'true');
  }
  const toggle = panel.getByRole('button', { name: /Pause at story steps/ });
  const original = await toggle.getAttribute('aria-pressed');
  await toggle.press('Enter');
  await expect(toggle).not.toHaveAttribute('aria-pressed', original!);
  await toggle.press('Enter');
  await expect(toggle).toHaveAttribute('aria-pressed', original!);
  await panel.getByText('Reset or switch dataset').press('Enter');
  await panel.getByRole('button', { name: 'Reset demo' }).press('Enter');
  await expect(page.getByRole('dialog')).toContainText('five most recent');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await layout(page);
  const equipment = await page.context().newPage();
  await equipment.goto('/pm/assets');
  const draft = equipment.getByLabel('Asset tag');
  await draft.fill('unsubmitted text');
  const clock = panel.locator('app-clock');
  const initial = await clock.textContent();
  const processed = equipment.waitForResponse(
    async (r) =>
      r.url().includes('/pm/updates?') &&
      r.ok() &&
      (await r.json()).items.some((item: { topic: string }) => item.topic === 'condition'),
    { timeout: 35000 },
  );
  const visible = equipment.waitForResponse(
    (r) => new URL(r.url()).pathname === '/api/v1/pm/assets' && r.request().headers()['x-background-refresh'] === '1',
    { timeout: 40000 },
  );
  await panel.getByRole('button', { name: /^(Start|Resume) sensor feed$/ }).click();
  await equipment.bringToFront();
  await Promise.all([processed, visible]);
  await page.bringToFront();
  await expect(clock).not.toHaveText(initial!);
  await expect(draft).toHaveValue('unsubmitted text');
  const pause = panel.getByRole('button', { name: 'Pause simulation', exact: true });
  await pause.click();
  await expect
    .poll(
      async () => {
        if (await panel.getByText(/^paused$/i).isVisible()) return true;
        if (
          (await page
            .getByText(/The run changed/)
            .first()
            .isVisible()) &&
          (await pause.isEnabled())
        ) {
          await pause.click();
        }
        return false;
      },
      { timeout: 25000 },
    )
    .toBe(true);
  await expect(panel.getByText(/^paused$/i)).toBeVisible({ timeout: 25000 });
  await expect(draft).toHaveValue('unsubmitted text');
});

test('administrator changes refresh an open planner list without submitting the draft', async ({
  page,
  request,
}) => {
  test.skip(
    !process.env['AIMI_TEST_HOME'] || process.env['AIMI_TEST_RESET'] !== 'yes',
    'Requires an isolated disposable home.',
  );
  const csrf = await signInApi(request, 'platform_admin');
  const path = '/api/v1/pm/master/assets';
  const catalog = await request.get(path);
  expect(catalog.ok()).toBe(true);
  const template = (await catalog.json()).items.find((item: { values: { tag: string } }) => item.values.tag === 'LV-05').values;
  await signIn(page, 'pm_planner');
  const initial = page.waitForResponse((r) => r.url().endsWith('/pm/updates') && r.ok());
  await page.goto('/pm/assets');
  await initial;
  await expect(page.getByRole('link', { name: 'LV-05' })).toBeVisible();
  const draft = page.getByLabel('Asset tag');
  await draft.fill('Unsaved filter');
  const tag = 'AQA-' + randomUUID().slice(0, 8);
  const headers = () => ({ 'X-CSRF-Token': csrf, 'Idempotency-Key': randomUUID() });
  const created = await request.post(path, {
    headers: headers(),
    data: { values: { ...template, tag, name: 'New test asset', in_scope: 0 } },
  });
  expect(created.status()).toBe(201);
  const { id, version } = await created.json();
  const row = page.getByRole('row').filter({ hasText: tag });
  await expect(row).toContainText('New test asset');
  await expect(draft).toHaveValue('Unsaved filter');
  const renamed = await request.patch(path, {
    headers: { ...headers(), 'If-Match': '"' + version + '"' },
    data: { id, values: { name: 'Renamed test asset' } },
  });
  expect(renamed.status()).toBe(200);
  await expect(row).toContainText('Renamed test asset');
  await expect(draft).toHaveValue('Unsaved filter');
});

test('confirmed reset discards sessions and scoped IDs', async ({ page }) => {
  test.skip(
    !process.env['AIMI_TEST_HOME'] || process.env['AIMI_TEST_RESET'] !== 'yes',
    'Requires a disposable reset-enabled test home.',
  );
  await signIn(page, 'platform_admin');
  await page.getByRole('link', { name: 'Settings' }).click();
  await page.getByRole('button', { name: 'Check reset status' }).click();
  await page.getByLabel('Fixture for reset').selectOption('june');
  await page.getByRole('button', { name: 'Reset demo' }).click();
  await expect(page.getByRole('dialog')).toContainText('June fleet');
  await page.getByRole('button', { name: 'Confirm reset' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible({ timeout: 60000 });
  await page.goBack();
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
});
