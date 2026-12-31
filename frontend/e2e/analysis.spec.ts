import { randomUUID } from 'node:crypto';
import { Locator, Page } from '@playwright/test';
import { test, expect, signIn, layout, accessibility } from './fixture';

const modelApi = '/api/v1/pm/models';
const controls = (page: Page) => page.getByRole('region', { name: 'Profile qualification' });
const pagination = (page: Page) => page.getByRole('navigation', { name: 'Profile revision pagination' });
async function showRevision(page: Page, item: Locator) {
  const pager = pagination(page);
  if (!(await item.isVisible()) && (await pager.isVisible())) {
    const previous = pager.getByRole('button', { name: 'Previous' });
    const next = pager.getByRole('button', { name: 'Next' });
    const range = pager.getByRole('status');
    const turn = async (button: Locator) => {
      const before = await range.innerText();
      await button.click();
      await expect(range).not.toHaveText(before);
    };
    while (await previous.isEnabled()) await turn(previous);
    while (!(await item.isVisible()) && (await next.isEnabled())) await turn(next);
  }
  await expect(item).toBeVisible();
}
const metadataOnly = (page: Page) => {
  const unrelated: string[] = [];
  page.on('request', (r) => {
    const path = new URL(r.url()).pathname;
    if (path.startsWith('/api/v1/pm/') && !path.startsWith(modelApi)) unrelated.push(path);
  });
  return unrelated;
};
async function models(page: Page) {
  await page.getByRole('link', { name: 'Models' }).press('Enter');
  await expect(page.getByRole('heading', { name: 'Profile revisions 20' })).toBeVisible();
}
async function inspectAsset(page: Page) {
  await page.getByRole('link', { name: 'Equipment', exact: true }).press('Enter');
  await page.getByRole('link', { name: 'LV-05', exact: true }).press('Enter');
  await page.getByRole('button', { name: /L01/ }).press('Enter');
  await page.getByRole('tab', { name: 'Maintenance', exact: true }).click();
}

test('admin reloads Models after a failed request without operational calls', async ({
  page,
}) => {
  const unrelated = metadataOnly(page);
  await signIn(page, 'platform_admin');
  const pattern = '**/api/v1/pm/models?*';
  await page.route(pattern, (route) => route.abort('failed'));
  await page.getByRole('link', { name: 'Models' }).press('Enter');
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await expect(controls(page)).toHaveCount(0);
  await page.unroute(pattern);
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  await expect(controls(page)).toBeVisible();
  await expect(controls(page).locator('tbody tr')).toHaveCount(5);
  for (const code of ['L01', 'N05'])
    await showRevision(page, controls(page).getByText(code, { exact: true }).first());
  await expect(page.getByRole('button', { name: /train/i })).toHaveCount(0);
  await controls(page)
    .getByRole('button', { name: /Inspect/ })
    .first()
    .press('Enter');
  const detail = page.getByRole('region', { name: 'Version details' });
  await expect(detail).toContainText('Artifact');
  await layout(page);
  await detail.evaluate((panel) => panel.scrollIntoView({ block: 'start' }));
  await accessibility(page);
  await detail.getByRole('button', { name: 'Close details' }).press('Enter');
  await page.route(pattern, (route) => route.abort('failed'));
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await expect(controls(page)).toHaveCount(0);
  await page.unroute(pattern);
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  await expect(controls(page)).toBeVisible();
  expect(unrelated).toEqual([]);
});

test('reviewer sees metadata and scoped decision evidence, with no activation or usage rights', async ({
  page,
}) => {
  await signIn(page, 'pm_reviewer');
  await models(page);
  await expect(page.getByRole('checkbox')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /Review activation|Review rollback/ })).toHaveCount(0);
  const forecasts = '**/api/v1/pm/components/*/forecasts?*';
  await page.route(forecasts, (r) => r.abort('failed'));
  await inspectAsset(page);
  const panel = page.getByRole('region', { name: 'Remaining life', exact: true });
  await expect(panel).toContainText(/Cannot reach the local service/);
  await expect(panel.getByText(/Forecast Unavailable/)).toHaveCount(0);
  await page.unroute(forecasts);
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  await page.getByRole('tab', { name: 'Maintenance', exact: true }).click();
  await expect(panel.getByText(/Usage periods/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'New usage plan' })).toHaveCount(0);
  await page.getByRole('tab', { name: 'Technical evidence' }).click();
  await expect(page.getByRole('region', { name: 'Decision evidence', exact: true })).toContainText(
    /Detection ·|No decision/,
  );
  await page.getByRole('tab', { name: 'Maintenance', exact: true }).click();
  await page.route(forecasts, (r) => r.abort('failed'));
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  await page.getByRole('tab', { name: 'Maintenance', exact: true }).click();
  await expect(panel).toContainText(/Cannot reach the local service/);
  await page.unroute(forecasts);
  await page.getByRole('button', { name: 'Refresh', exact: true }).click();
  await page.getByRole('tab', { name: 'Maintenance', exact: true }).click();
  await expect(panel.getByText(/Usage periods/)).toBeVisible();
});

test('planner corrects invalid usage, retains a live draft and submits an accepted plan', async ({
  page,
}) => {
  await signIn(page, 'pm_planner');
  await inspectAsset(page);
  const panel = page.getByRole('region', { name: 'Remaining life', exact: true });
  const newPlan = panel.getByRole('button', { name: 'New usage plan' });
  await newPlan.press('Enter');
  const dialog = page.getByRole('dialog');
  const start = dialog.getByLabel('Start date'),
    end = dialog.getByLabel('End date');
  const usage = dialog.getByLabel(/Daily usage/);
  const submit = dialog.getByRole('button', { name: 'Save plan' });
  await submit.press('Enter');
  await expect(dialog.getByText('Required.').first()).toBeVisible();
  await start.fill('2026-06-02');
  await end.fill('2026-06-01');
  await usage.fill('25');
  await submit.press('Enter');
  await expect(dialog.getByText(/End date must/)).toBeVisible();
  await expect(dialog.getByText(/Use a number/)).toBeVisible();
  await end.fill('2026-06-02');
  await expect(dialog.getByText(/overlaps an existing plan/)).toBeVisible();
  await layout(page);
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await newPlan.click();
  // Choose dates beyond all existing plans, so repeated runs do not remove or reuse a period.
  const id = page.url().split('/').at(-1);
  const asset = await (await page.request.get('/api/v1/pm/assets/' + id)).json();
  const component = asset.components.find((c: { profile: string }) => c.profile === 'L01');
  const endpoint = '/api/v1/pm/components/' + component.id + '/forecasts';
  const before = await (await page.request.get(endpoint)).json();
  const afterLast = Date.parse(before.plans.at(-1).to_date + 'T00:00:00Z');
  const date = (n: number) => new Date(afterLast + n * 86400000).toISOString().slice(0, 10);
  await start.fill(date(2));
  await end.fill(date(3));
  await usage.fill('0');
  await dialog.getByLabel('Reliability').selectOption('yes');
  const csrf = (await (await page.request.get('/api/v1/auth/me')).json()).csrf_token;
  const extra = await page.request.post('/api/v1/pm/assets/' + id + '/usage-plans', {
    headers: { 'X-CSRF-Token': csrf, 'Idempotency-Key': randomUUID() },
    data: { from_date: date(1), to_date: date(1), daily_usage: 6, is_reliable: true },
  });
  expect(extra.status()).toBe(201);
  await expect(dialog.getByText(/Another plan changed/)).toBeVisible({ timeout: 25000 });
  // Wait for the first scoped issue before submitting a second plan, even
  // when this home started without any assessments. Use the live panel.
  await expect(page.locator('app-forecast-panel article').first()).toBeAttached({ timeout: 30000 });
  await expect(usage).toHaveValue('0');
  await expect(start).toHaveValue(date(2));
  await expect(submit).toBeDisabled();
  await dialog.getByRole('button', { name: 'I reviewed the current plans' }).press('Enter');
  await expect(start).toBeFocused();
  await expect(submit).toBeEnabled();
  const saved = page.waitForResponse(
    (r) =>
      r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/v1/pm/assets/' + id + '/usage-plans',
  );
  await submit.press('Enter');
  expect((await saved).status()).toBe(201);
  await expect(dialog).toHaveCount(0);
  await expect(panel.getByText(/Plan accepted/)).toBeVisible();
  const last = (await (await page.request.get(endpoint)).json()).plans.at(-1);
  expect(last).toMatchObject({ from_date: date(2), to_date: date(3), daily_usage: 0, is_reliable: true });
  await panel.getByRole('button', { name: 'Compare versions' }).press('Enter', { timeout: 25000 });
  await expect(panel.getByLabel('Earlier version')).toBeVisible();
  await expect(panel.getByText(/Change · Usage/).first()).toBeVisible();
  await panel
    .getByRole('button', { name: /Open original readings for version/ })
    .first()
    .press('Enter');
  await expect(page.getByRole('heading', { name: 'Observations' })).toBeFocused();
  await expect(page.getByRole('region', { name: 'Signal readings' })).toContainText('Asia/Kolkata');
});

if (process.env['AIMI_TEST_MODEL_ACTIVATION'] === 'yes' && process.env['AIMI_TEST_HOME']) {
  test('administrator activates a verified set and rolls back with a reason using only metadata', async ({
    page,
  }) => {
    const unrelated = metadataOnly(page);
    await signIn(page, 'platform_admin');
    await models(page);
    const versions = controls(page);
    const blocked = versions.getByRole('row').filter({ hasText: 'Blocked' }).first();
    await showRevision(page, blocked);
    await blocked.getByRole('button', { name: /^Inspect/ }).press('Enter');
    const detail = page.getByRole('region', { name: 'Version details' });
    await expect(detail.getByText('Failed checks')).toBeVisible();
    await expect(detail.getByText('Model and statistical comparison', { exact: true })).toBeVisible();
    await detail.getByRole('button', { name: 'Close details' }).press('Enter');
    type ReleaseRow = {
      id: string;
      code: string;
      revision: number;
      version: number;
      bundle: string;
      qualified: boolean;
      health: string;
      status: string;
    };
    const read = async (): Promise<ReleaseRow[]> => {
      const response = await page.request.get(modelApi + '?limit=200');
      expect(response.ok()).toBe(true);
      return (await response.json()).items;
    };
    // Exercise the actual approved profiles for each bundle, even when the two
    // qualification runs passed different subsets of the catalogue.
    const eligible = (await read()).filter((r) => r.qualified && r.health === 'verified');
    const releases = [...new Set(eligible.sort((a, b) => a.version - b.version).map((r) => r.bundle))];
    expect(releases.length).toBeGreaterThanOrEqual(2);
    const checkbox = (row: ReleaseRow) =>
      versions.getByRole('checkbox', {
        name: 'Select ' + row.code + ' · Revision ' + row.revision + ' · Version ' + row.version,
        exact: true,
      });
    const activeIds = async () =>
      (await read())
        .filter((row) => row.status === 'active')
        .map((row) => row.id)
        .sort();
    const activate = async (index: number) => {
      const before = await activeIds();
      const selected = eligible.filter((row) => row.bundle === releases[index]);
      for (const row of selected) {
        await showRevision(page, checkbox(row));
        await checkbox(row).check();
      }
      const other = eligible.find((row) => row.bundle !== releases[index])!;
      await showRevision(page, checkbox(other));
      await expect(checkbox(other)).toBeDisabled();
      const open = page.getByRole('button', { name: /Review activation|Review rollback/ });
      await open.press('Enter');
      const modal = page.getByRole('dialog');
      await modal.getByRole('button', { name: /Confirm activation|Confirm rollback/ }).press('Enter');
      await expect(modal.getByText('Required.')).toBeVisible();
      const reason = 'Verify local release ' + releases[index];
      await modal.getByLabel('Reason for change').fill(reason);
      await modal.getByRole('button', { name: 'Cancel' }).press('Enter');
      await expect(modal).toBeHidden();
      expect(await activeIds()).toEqual(before);
      await open.press('Enter');
      await expect(modal.getByLabel('Reason for change')).toHaveValue(reason);
      await modal.getByRole('button', { name: /Confirm activation|Confirm rollback/ }).press('Enter');
      await expect(page.getByText(/Selection accepted/)).toBeVisible();
      expect(await activeIds()).toEqual(selected.map((row) => row.id).sort());
    };
    await activate(0);
    await activate(1);
    await showRevision(page, versions.getByRole('cell', { name: /^Retired/ }).first());
    await activate(0);
    expect(unrelated).toEqual([]);
  });
}
