import { randomUUID } from 'node:crypto';
import { test, expect, signIn, signOut, layout, accessibility } from './fixture';

test('sign-in, keyboard navigation, shared typography, 200% reflow and authorization', async ({ page }) => {
  const calls: string[] = [];
  page.on('request', (r) => calls.push(new URL(r.url()).pathname));
  await signIn(page, 'platform_admin');
  await page.locator('button[aria-controls="profile-actions"]').press('Enter');
  await page.getByRole('link', { name: 'My account', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'My account', exact: true })).toHaveCSS('font-family', /IBM Plex Sans/);
  await expect(page.getByRole('heading', { name: 'Security', exact: true })).toHaveCSS('font-size', '17px');
  await expect(page.getByRole('heading', { name: 'Assigned roles' })).toHaveCSS('font-size', '14px');
  const account = page.locator('app-account');
  await expect(account.getByRole('link')).toHaveCount(0);
  await expect(account.getByText('Local services')).toHaveCount(0);
  const access = account.getByRole('region', { name: 'Account access' });
  await expect(access.getByText('Global', { exact: true })).toBeVisible();
  await access.getByText('View permissions').press('Enter');
  await expect(access.getByText('Manage user accounts')).toBeVisible();
  await access.getByText('View permissions').press('Enter');
  await layout(page);
  await expect(page.getByRole('link', { name: 'Audit trail' })).toHaveCount(0);
  await page.goto('/admin/audit');
  await expect(page.getByRole('heading', { name: 'Access denied' })).toBeVisible();
  expect(calls).not.toContain('/api/v1/admin/audit');
  expect(calls.some((path) => path.startsWith('/api/v1/pm/'))).toBe(false);
  await signOut(page);
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await expect(page.getByText('Signed out.', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Sign in' })).toHaveCSS('font-family', /IBM Plex Sans/);
  await expect(page.getByRole('heading', { name: 'Stay ahead of downtime.' })).toHaveCSS('font-family', /IBM Plex Sans/);
  await layout(page);
  await accessibility(page);
  expect(calls.some((path) => path.endsWith('/ibm-plex-sans-latin-wght-normal.woff2'))).toBe(true);
});
test('workspace sidebar keeps desktop icons visible and opens a drawer on mobile', async ({ page }) => {
  await signIn(page, 'platform_admin');
  const header = page.getByRole('banner');
  const brand = header.getByRole('link', { name: 'Predictive Maintenance AIMI Labs Home', exact: true });
  const menu = page.getByRole('button', { name: 'Menu', exact: true });
  await expect(brand.getByText('Predictive Maintenance', { exact: true })).toBeVisible();
  await expect(brand.getByText('AIMI Labs', { exact: true })).toBeVisible();
  await expect(header.getByText('Monitor equipment health and plan service')).toBeVisible();
  await expect(header.getByText('Administration', { exact: true })).toHaveCount(0);
  await expect(menu).toHaveText('');
  const navigation = page.getByRole('navigation', { name: 'Workspace' });
  const settings = navigation.getByRole('link', { name: 'Settings', exact: true });
  const main = page.getByRole('main');
  const left = () => main.evaluate((element) => element.getBoundingClientRect().left);

  await expect(menu).toHaveAttribute('aria-expanded', 'true');
  await expect(navigation).toBeVisible();
  const headerBox = await header.boundingBox();
  const sidebarBox = await page.locator('#workspace-menu').boundingBox();
  expect(headerBox?.x).toBe(0);
  expect(sidebarBox?.y).toBe((headerBox?.y ?? 0) + (headerBox?.height ?? 0));
  const openLeft = await left();
  await menu.click();
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await expect(navigation).toBeVisible();
  await expect(settings.locator('.nav-icon')).toBeVisible();
  await expect(settings.locator('.nav-text')).toBeHidden();
  await expect(settings).toHaveAttribute('title', 'Settings');
  await expect(brand).toBeVisible();
  await expect.poll(left).toBeLessThan(openLeft);
  expect(await left()).toBeGreaterThan(0);
  await settings.click();
  await expect(page).toHaveURL(/\/admin\/settings$/);
  await expect(settings).toHaveAttribute('aria-current', 'page');
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await menu.press('Enter');
  await expect(menu).toHaveAttribute('aria-expanded', 'true');
  await expect(settings.locator('.nav-text')).toBeVisible();
  await expect.poll(left).toBe(openLeft);

  // Short laptop windows and the layout viewport at 125–200% zoom.
  for (const [width, height] of [[1092, 480], [910, 512], [780, 439], [683, 384]]) {
    await page.setViewportSize({ width, height });
    await expect(menu).toHaveAttribute('aria-expanded', 'true');
    await expect(settings.locator('.nav-text')).toBeVisible();
    await expect.poll(() => page.evaluate(() => {
      const sidebar = document.querySelector('#workspace-menu')!.getBoundingClientRect();
      const content = document.querySelector('main')!.getBoundingClientRect();
      return sidebar.left === 0 && Math.abs(content.left - sidebar.right) < 1
        && document.documentElement.scrollWidth <= innerWidth;
    })).toBe(true);
  }

  await page.setViewportSize({ width: 320, height: 640 });
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await expect(brand.getByText('Predictive Maintenance', { exact: true })).toBeVisible();
  await expect(navigation).toHaveCount(0);
  await menu.press('Enter');
  const drawer = page.getByRole('dialog', { name: 'Navigation' });
  await expect(drawer).toBeVisible();
  await expect(main).toHaveAttribute('inert', '');
  await expect(page.getByRole('button', { name: 'Close sidebar' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(menu).toBeFocused();
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await menu.press('Enter');
  await navigation.getByRole('link', { name: 'Master data', exact: true }).click();
  await expect(page).toHaveURL(/\/admin\/master-data$/);
  await expect(menu).toHaveAttribute('aria-expanded', 'false');
  await expect(main).toBeFocused();
  await brand.click();
  await expect(page).toHaveURL(/\/admin\/users$/);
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
  await signOut(page);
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
test('audit trail shows ten events per page and resets pagination when filters change', async ({ page }) => {
  const events = Array.from({ length: 23 }, (_, index) => ({
    seq: 23 - index,
    actor: index < 12 ? 'pm_planner' : 'pm_technician',
    action: 'job.completed',
    object_type: 'job',
    occurred_at: '2026-06-01T12:00:00.000Z',
  }));
  await page.route((url) => url.pathname === '/api/v1/admin/audit', async (route) => {
    const query = new URL(route.request().url()).searchParams;
    expect(query.get('limit')).toBe('10');
    const actor = query.get('actor');
    const action = query.get('action');
    const cursor = query.get('cursor');
    const matching = events.filter((event) =>
      (!actor || event.actor === actor) && (!action || event.action.includes(action)),
    );
    const remaining = cursor ? matching.filter((event) => event.seq < Number(cursor)) : matching;
    const items = remaining.slice(0, 10);
    await route.fulfill({
      json: { items, total: matching.length, next_cursor: remaining.length > 10 ? String(items[9].seq) : null },
    });
  });
  await signIn(page, 'security_auditor');
  const pagination = page.getByRole('group', { name: 'Audit trail pagination' });
  const previous = pagination.getByRole('button', { name: 'Previous', exact: true });
  const next = pagination.getByRole('button', { name: 'Next', exact: true });
  const rows = page.locator('main details > summary');
  await expect(rows).toHaveCount(10);
  await expect(previous).toBeDisabled();
  await expect(rows.first()).toContainText('#23');
  await expect(page.getByText(/Partial results/)).toHaveCount(0);
  await next.click();
  await expect(pagination.getByRole('status')).toHaveText('Page 2');
  await expect(rows).toHaveCount(10);
  await expect(rows.first()).toContainText('#13');
  await next.click();
  await expect(pagination.getByRole('status')).toHaveText('Page 3');
  await expect(rows).toHaveCount(3);
  await expect(next).toBeDisabled();
  await previous.click();
  await expect(rows.first()).toContainText('#13');

  await page.getByLabel('Actor username or ID').fill('pm_planner');
  await page.getByLabel('Action', { exact: true }).fill('job.completed');
  await page.getByRole('button', { name: 'Search', exact: true }).click();
  await expect(pagination.getByRole('status')).toHaveText('Page 1');
  await next.click();
  await expect(pagination.getByRole('status')).toHaveText('Page 2');
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText('pm_planner');
  await expect(next).toBeDisabled();
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click();
  await expect(pagination.getByRole('status')).toHaveText('Page 1');
  await expect(rows).toHaveCount(10);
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
  await page.getByLabel('Display name').fill('Renamed ' + name);
  await page.getByRole('button', { name: 'Save name' }).click();
  await expect(page.getByText('Renamed ' + name)).toBeVisible();
  await page.getByRole('button', { name: 'Grant role' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('combobox', { name: 'Role' }).selectOption('PM_REVIEWER');
  await dialog.getByRole('combobox', { name: 'Asset group' }).selectOption({ index: 1 });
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
test('settings refresh reloads and recovers from a failed request', async ({ page }) => {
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
  await expect(page.getByText(/Cannot reach the local service/)).toBeVisible();
  await expect(page.getByLabel('Time', { exact: true })).toHaveCount(0);
  await page.unroute(path);
  await page.getByRole('button', { name: 'Refresh' }).click();
  await expect(page.getByLabel('Time', { exact: true })).toBeVisible();
});
