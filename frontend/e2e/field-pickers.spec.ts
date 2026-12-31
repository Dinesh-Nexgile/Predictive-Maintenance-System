import { test, expect, signIn, signOut } from './fixture';

test('dropdowns separate the field, menu and adjacent choices', async ({ page }) => {
  await signIn(page, 'pm_planner');
  for (const [path, selector, popup] of [
    ['/pm/continuity', '.continuity-filters select', 'app-field-popup'],
    ['/pm/alerts', 'mat-select.priority', '.mat-mdc-select-panel'],
  ]) {
    await page.goto(path);
    const field = page.locator(selector).first();
    await field.click();
    const menu = page.locator(popup);
    await expect(menu.getByRole('option').nth(1)).toBeVisible();
    await expect.poll(async () => {
      const box = await field.boundingBox();
      if (!box) return false;
      return menu.evaluate((panel, field) => {
        const rect = panel.getBoundingClientRect();
        const [first, second] = Array.from(panel.querySelectorAll('[role=option]'), row => row.getBoundingClientRect());
        return Math.max(rect.top - field.y - field.height, field.y - rect.bottom) >= 6
          && second.top - first.bottom >= 3;
      }, box);
    }).toBe(true);
    await page.keyboard.press('Escape');
    await expect(menu).toBeHidden();
  }
  await signOut(page);
});

test('workspace menus and calendars support pointer and keyboard input without submitting', async ({ page }) => {
  await signIn(page, 'pm_planner');
  await page.goto('/pm/readiness');
  const group = page.getByRole('combobox', { name: 'Group by' });
  const picker = page.locator('app-field-popup');
  await group.click();
  await picker.getByRole('option', { name: 'Site', exact: true }).click();
  await expect(group).toHaveValue('site');
  await expect(group).toBeFocused();
  await group.press('Alt+ArrowDown');
  await expect(picker.getByRole('option', { name: 'Site', exact: true })).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect(group).toHaveValue('fleet');
  await expect(picker).toHaveCount(0);

  const from = page.locator('input[type=date][formcontrolname=from]').first();
  await from.fill('2026-06-04');
  await from.press('Alt+ArrowDown');
  const fourth = picker.locator('button[aria-label="June 4, 2026"]');
  await expect(fourth).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect(picker.locator('button[aria-label="June 5, 2026"]')).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(from).toHaveValue('2026-06-05');
  await expect(from).toBeFocused();

  await page.setViewportSize({ width: 320, height: 690 });
  await from.click();
  await expect(picker).toBeInViewport({ ratio: .99 });
  await picker.getByRole('button', { name: 'Next month' }).click();
  await page.keyboard.press('Escape');
  await expect(picker).toHaveCount(0);
  await expect(from).toHaveValue('2026-06-05');
  await page.setViewportSize({ width: 1366, height: 768 });
  await signOut(page);
});

test('a date-time selection keeps the time and Escape only dismisses the calendar', async ({ page }) => {
  await signIn(page, 'pm_planner');
  await page.goto('/pm/planning-inputs');
  await page.getByRole('button', { name: 'Add planning input' }).click();
  const dialog = page.locator('mat-dialog-container');
  const start = dialog.locator('input[type=datetime-local]').first();
  await start.fill('2026-06-04T16:35:18');
  await start.click();
  const picker = dialog.locator('app-field-popup');
  await picker.locator('button[aria-label="June 6, 2026"]').click();
  await picker.getByRole('button', { name: 'Apply', exact: true }).click();
  await expect(start).toHaveValue('2026-06-06T16:35:18');
  await start.click();
  await expect(picker).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(picker).toHaveCount(0);
  await expect(dialog).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await signOut(page);
});
