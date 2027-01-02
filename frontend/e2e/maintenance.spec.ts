import { randomUUID } from 'node:crypto';
import { Browser, Page, type Route } from '@playwright/test';
import { test, expect, signIn, signInApi, signOut, layout, accessibility } from './fixture';

const link = (page: Page, name: string) =>
  page.getByRole('navigation').getByRole('link', { name, exact: true }).press('Enter');
const button = (page: Page, name: string | RegExp) =>
  page.getByRole('button', { name, exact: typeof name === 'string' });

test('a live assignment hands the technician report back to the planner on the same unit', async ({ page, browser, baseURL }) => {
  await signInApi(page.request, 'pm_technician');
  const session = randomUUID();
  const assigned = 'CNC-01';
  const automatic = 'CNC-02';
  const outOfScope = 'SEA-03';
  let stage: 'assigned' | 'working' | 'verifying' | 'ready' | 'released' | null = null;
  let hour = 148;
  const liveView = /\/api\/v1\/pm\/live(\?|$)/;
  const report = { finding: 'confirmed', notes: 'Replaced a worn spindle bearing.', repaired: true, check: 'passed' };
  const serveLive = (route: Route, planner: boolean) => {
    const unit = new URL(route.request().url()).searchParams.get('unit') ?? automatic;
    const inService = unit === automatic || (unit === assigned && stage === 'working');
    const reported = stage === 'verifying' || stage === 'ready' || stage === 'released';
    const job = stage && { assigned: 'Assigned', working: 'In service', verifying: 'Verifying',
      ready: 'Awaiting planner release', released: 'Released' }[stage];
    const units = [assigned, automatic, outOfScope].map(key => ({
      key, profile: key === outOfScope ? 'N01' : 'M01', name: key === outOfScope ? 'Seawater pump' : 'CNC spindle',
      usage: 150, cycle: 0, incident: 1,
      status: key === automatic || (key === assigned && stage === 'working') ? 'Service'
        : key === assigned && reported ? 'Healthy' : 'Warning',
      job: key === automatic ? 'In service' : key === outOfScope ? 'Assigned' : job,
      workflow: key === automatic ? null : key === outOfScope ? 'assigned' : stage,
    }));
    return route.fulfill({ json: {
      status: 'online', hour: hour++, received: new Date().toISOString(), speed: 1, at: Date.now(),
      session, technician: !planner && unit !== outOfScope, planner, units,
      detail: {
        key: unit, group: unit === outOfScope ? 'VESSELS' : 'FACTORY', load: inService ? 'maintenance' : 'low load',
        sensor: 0, samples: stage === 'verifying' ? 16 : 72, last: null, check_at: null, outside: null,
        history: [[147, 2.6, 35]], predictions: [], events: [],
        message: 'Vibration rising', task: 'Inspect spindle bearing', check: 'Review vibration',
        order: unit === assigned && stage ? 'WO-1042' : null, due: unit === automatic ? hour + 6 : null,
        workflow: unit === assigned && stage ? {
          stage,
          inspection: {
            condition: 'Warning', signal: 'vibration', unit: 'mm/s', value: 2.6, observed_at: 147,
            assessed_at: 147, fresh: true, outside: 3, other_channels: [], suspected_fault: 'Bearing wear',
          },
          assignment: { task: 'repair', priority: 'high', due_in: 24 }, due_at: 172,
          report: reported ? report : null,
        } : null,
        signals: [
          { id: 'v', name: 'vibration', code: 'V', value: inService ? null : 2.6, unit: 'mm/s', low: 0.5, high: 2, limit: 6 },
          { id: 't', name: 'temperature', code: 'T', value: 35, unit: '°C', low: 25, high: 45, limit: 70 },
        ],
      },
    } });
  };
  await page.route(liveView, route => serveLive(route, false));
  await page.route('**/api/v1/pm/live/work', route => {
    const command = stage === 'assigned' ? 'start' : 'complete';
    expect(route.request().postDataJSON()).toEqual({
      session, id: assigned, cycle: 0, incident: 1, command, ...(command === 'complete' ? { report } : {}),
    });
    stage = command === 'start' ? 'working' : 'verifying';
    return route.fulfill({ json: { accepted: true } });
  });

  await page.goto('/pm/jobs');
  const live = page.getByRole('region', { name: 'Live assignments' });
  const link = live.getByRole('link', { name: `Open assignment for ${assigned}` });
  await expect(live.getByText('Live jobs appear here when the planner assigns them to you.')).toBeVisible();
  stage = 'assigned';
  await expect(link).toBeVisible();
  await expect(live.getByRole('listitem')).toHaveCount(1);
  await expect(live.getByText('Inspect spindle bearing')).toBeVisible();
  await link.click();
  await expect(page).toHaveURL(`/pm/jobs/live/${assigned}`);
  await expect(page.getByRole('heading', { name: 'Technician work order' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Equipment inspection' })).toBeVisible();
  const inspection = page.getByRole('region', { name: 'Equipment inspection' });
  await expect(inspection.getByRole('paragraph').filter({ hasText: 'CNC-01 · CNC spindle' })).toBeVisible();
  await expect(page.getByLabel('Equipment category')).toHaveCount(0);
  await expect(page.getByRole('region', { name: 'Equipment trend chart' })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'AI monitoring' })).toHaveCount(0);
  const readings = inspection.getByRole('group', { name: 'Sensor readings' });
  await expect(readings.getByText('Flagged at inspection')).toBeVisible();
  await expect(readings.getByText('Upper limit 6 mm/s')).toBeVisible();
  const workOrder = page.getByRole('region', { name: 'Evaluate and repair' });
  await expect(workOrder.getByText('Bearing wear is suspected.')).toBeVisible();
  await expect(button(page, 'Inspection view')).toHaveAttribute('aria-pressed', 'true');
  const model = inspection.getByRole('button', { name: 'Inspect 3D model of CNC spindle' });
  await expect(model).toBeVisible();
  const inspector = inspection.getByRole('region', { name: 'Model part inspector' });
  await inspector.getByLabel('Model part').selectOption('Bearing housing');
  await expect(inspector.getByText('Linked temperature sensor')).toBeVisible();
  await expect(inspector.getByText('35.0 °C')).toBeVisible();
  await expect(inspection.getByRole('button', { name: 'Locate temperature sensor' })).toHaveAttribute('aria-pressed', 'true');
  await button(page, 'Zoom in').click();
  await expect(inspection.getByRole('group', { name: 'Model zoom' }).getByText('120%')).toBeVisible();
  await button(page, 'Reset view').click();
  await expect(inspection.getByRole('group', { name: 'Model zoom' }).getByText('100%')).toBeVisible();
  await model.press('Escape');
  await expect(inspector.getByLabel('Model part')).toHaveValue('');
  await button(page, 'Operating view').click();
  await expect(button(page, 'Operating view')).toHaveAttribute('aria-pressed', 'true');
  const plannerContext = await browser.newContext({ baseURL });
  await signInApi(plannerContext.request, 'pm_planner');
  const planner = await plannerContext.newPage();
  let manuallyRefreshedUnit: string | null = null;
  await planner.route(liveView, route => {
    if (!route.request().headers()['x-background-refresh'])
      manuallyRefreshedUnit = new URL(route.request().url()).searchParams.get('unit');
    return serveLive(route, true);
  });
  await planner.route('**/api/v1/pm/live/plan', route => {
    expect(route.request().postDataJSON()).toEqual({ session, id: assigned, cycle: 0, incident: 1, command: 'release' });
    stage = 'released';
    return route.fulfill({ json: { accepted: true } });
  });
  await planner.goto('/pm/live?view=alerts');
  const plannerUnit = planner.getByRole('heading', { name: 'CNC-01 · CNC spindle' });
  await planner.getByRole('button', { name: /^CNC-01\b/ }).click();
  await expect(plannerUnit).toBeVisible();
  await expect(button(planner, 'Degradation')).toBeVisible();
  await expect(button(planner, 'RUL history')).toBeVisible();
  await expect(planner.getByRole('heading', { name: 'AI monitoring' })).toBeVisible();
  await button(planner, 'Refresh').click();
  await expect(planner.getByText(/^Refreshed /)).toBeVisible();
  expect(manuallyRefreshedUnit).toBe(assigned);
  await expect(plannerUnit).toBeVisible();

  await button(page, 'Start repair').click();
  await expect(page.getByText('Last measured', { exact: true })).toBeVisible();
  await page.getByLabel('What did you find?').selectOption(report.finding);
  await page.getByLabel('Findings and work performed').fill(report.notes);
  await page.getByLabel('Repair completed').check();
  await page.getByLabel('Check result').selectOption(report.check);
  await button(page, 'Send technician report').click();
  await expect(page.getByRole('heading', { name: 'Technician report' })).toBeVisible();
  await expect(page.getByText(report.notes, { exact: true })).toBeVisible();
  await expect(workOrder.getByText('Submitted', { exact: true })).toBeVisible();
  await expect(workOrder.getByText('Verification run in progress')).toBeVisible();
  await expect(workOrder.getByText('16 / 72')).toBeVisible();
  const workflow = planner.getByRole('region', { name: 'Maintenance workflow' });
  await expect(workflow.getByText(report.notes, { exact: true })).toBeVisible();
  await expect(plannerUnit).toBeVisible();
  await expect(workflow.getByText('WO-1042', { exact: true })).toBeVisible();
  await expect(workflow.getByText('16 / 72')).toBeVisible();
  await expect(button(planner, 'Confirm return to service')).toHaveCount(0);
  await page.getByRole('link', { name: 'Back to My jobs', exact: true }).click();
  await expect(link).toBeVisible();
  await expect(live.getByText('Verifying', { exact: true })).toBeVisible();

  await planner.goto('/pm/live');
  const reports = button(planner, /Technician reports 1/);
  await reports.click();
  await expect(reports).toHaveAttribute('aria-pressed', 'true');
  await expect(plannerUnit).toBeVisible();
  await expect(workflow.getByText(report.notes, { exact: true })).toBeVisible();
  stage = 'ready';
  await button(planner, 'Confirm return to service').click();
  await expect(workflow.getByText('Returned to service', { exact: true })).toBeVisible();
  await expect(workflow.getByText(report.notes, { exact: true })).toBeVisible();
  await plannerContext.close();
});

test('a completed job returns to the full schedule from the calendar and job details', async ({ page }) => {
  await signIn(page, 'pm_planner');
  const job = {
    id: 'completed-1', asset_id: 'asset-1', code: 'JOB-101', tag: 'A-01', status: 'completed',
    action_name: 'Inspect cooler', component_name: 'Cooler', duration_min: 30,
    alert_id: 'alert-1', alert: { state: 'closed' },
  };
  const items = [job, { ...job, id: 'completed-2', asset_id: 'asset-2', tag: 'A-02', code: 'JOB-102' }];
  await page.route(/\/api\/v1\/pm\/jobs(\?.*)?$/, route =>
    route.fulfill({ json: { items, total: items.length, next_cursor: null } }));
  await page.route('**/api/v1/pm/jobs/completed-1', route => route.fulfill({ json: job }));
  await page.goto('/pm/schedule');
  const back = page.getByRole('link', { name: 'Back to schedule', exact: true });
  const open = button(page, /JOB-101.*Completed/);
  const other = button(page, /JOB-102.*Completed/);
  await expect(other).toBeVisible();
  await expect(back).toHaveCount(0);
  await open.click();
  await expect(other).toHaveCount(0);
  await back.click();
  await expect(page).toHaveURL(/\/pm\/schedule$/);
  await expect(other).toBeVisible();
  await open.click();
  await page.getByRole('link', { name: job.code, exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Work history' })).toBeVisible();
  await page.reload();
  await back.press('Enter');
  await expect(page).toHaveURL(/\/pm\/schedule$/);
  await expect(other).toBeVisible();
  await expect(page.getByRole('combobox', { name: 'Equipment', exact: true })).toHaveValue('');
  await page.goto('/pm/jobs/completed-1?status=completed');
  await expect(page.getByRole('link', { name: /Back to jobs/ })).toHaveAttribute('href', '/pm/jobs?status=completed');
  await expect(back).toHaveCount(0);
  await signOut(page);
});

test('reviewer reads alert, scheduling and job queues through first-load and refresh failures', async ({
  page,
}) => {
  await signIn(page, 'pm_reviewer');
  await expect(page.getByRole('link', { name: 'Planning inputs' })).toHaveCount(0);
  for (const [screen, path, heading] of [
    ['alerts', 'alerts', /^Active alerts$/],
    ['schedule', 'bookings', /Calendar by equipment/],
    ['jobs', 'jobs', /\d+ jobs/],
  ] as const) {
    const pattern = '**/api/v1/pm/' + path + '{,?*}';
    await page.route(pattern, (route) => route.abort('failed'));
    await page.goto('/pm/' + screen);
    await expect(page.getByText(/Cannot reach the local service/).first()).toBeVisible();
    const section = page.getByRole('heading', { name: heading });
    await expect(section).toHaveCount(0);
    await page.unroute(pattern);
    await button(page, 'Refresh').press('Enter');
    await expect(section).toBeVisible();
    const refresh = button(page, 'Refresh');
    await expect(refresh).toBeEnabled();
    await page.route(pattern, (route) => route.abort('failed'));
    const outage = page.waitForEvent('requestfailed', {
      predicate: (request) => new URL(request.url()).pathname === '/api/v1/pm/' + path,
    });
    await Promise.all([outage, refresh.click()]);
    await expect(page.getByText(/Cannot reach the local service/).first()).toBeVisible();
    await expect(section).toHaveCount(0);
    await page.unroute(pattern);
    await refresh.press('Enter');
    await expect(section).toBeVisible();
    await layout(page);
    await accessibility(page);
    await expect(button(page, /Manage alert|Compare windows|Assign technician|Start job/)).toHaveCount(0);
  }
});

test('planning inputs show five records per page and reset when changing categories', async ({ page }) => {
  await signIn(page, 'pm_planner');
  const items = Array.from({ length: 12 }, (_, index) => ({
    id: 'window-' + index, version: 1, asset_id: 'equipment-1', note: 'Window ' + (index + 1),
    start_at: '2026-08-18T02:30:00Z', end_at: '2026-08-18T10:30:00Z',
  }));
  await page.route(/\/api\/v1\/pm\/planning\/windows(\?|$)/, route =>
    route.fulfill({ json: { items, total: items.length, next_cursor: null } }));
  await page.goto('/pm/planning-inputs');
  const rows = page.getByRole('table', { name: 'Windows' }).locator('tbody tr');
  const pager = page.getByRole('group', { name: 'Constraints pagination' });
  await expect(rows).toHaveCount(5);
  await expect(pager).toContainText('1–5 of 12');
  await expect(button(page, 'Previous page')).toBeDisabled();
  await button(page, 'Next page').click();
  await expect(rows).toHaveCount(5);
  await expect(rows.first()).toContainText('Window 6');
  await rows.first().getByRole('button', { name: 'Edit' }).click();
  await expect(page.getByRole('dialog').getByLabel('Note')).toHaveValue('Window 6');
  await button(page, 'Cancel').click();
  await button(page, 'Last page').click();
  await expect(rows).toHaveCount(2);
  await expect(pager).toContainText('11–12 of 12');
  await expect(button(page, 'Next page')).toBeDisabled();
  await button(page, /^Minimums/).click();
  await expect(rows).toHaveCount(0);
  await button(page, /^Windows/).click();
  await expect(pager).toContainText('1–5 of 12');
  await signOut(page);
});

test('planner can validate and cancel input changes and navigate by keyboard', async ({ page }) => {
  await signIn(page, 'pm_planner');
  await link(page, 'Planning inputs');
  await expect(page.getByRole('heading', { name: /Constraints/ })).toBeVisible();
  await layout(page);
  await accessibility(page);
  for (const label of ['Downtime', 'Minimums', 'Commitments', 'Windows']) {
    await button(page, new RegExp('^' + label + ' ·')).press('Enter');
    await button(page, 'Add planning input').press('Enter');
    const editor = page.getByRole('dialog');
    await editor.getByRole('button', { name: 'Save planning input' }).press('Enter');
    await expect(editor.getByText('Required.').first()).toBeVisible();
    if (label === 'Windows') {
      await editor.getByLabel('Start time').fill('2026-06-13T10:00');
      await editor.getByLabel('End time').fill('2026-06-13T09:00');
      await editor.getByLabel('Note').fill('Retain across failed validation');
      await editor.getByRole('button', { name: 'Save planning input' }).press('Enter');
      await expect(editor.getByText('End must be after start.')).toBeVisible();
      await expect(editor.getByLabel('Note')).toHaveValue('Retain across failed validation');
    }
    await editor.getByRole('button', { name: 'Cancel' }).press('Enter');
    await expect(editor).toHaveCount(0);
  }
  await page.getByRole('combobox', { name: 'Equipment', exact: true }).selectOption({ index: 1 });
  await button(page, 'New usage plan').press('Enter');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await link(page, 'Schedule');
  // The keyboard event is dispatched before Angular finishes the lazy navigation.
  await expect(page.getByRole('heading', { name: /Calendar by equipment/ })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole('heading', { name: /Constraints/ })).toBeVisible();
});

const independentSession = async (
  { browser, baseURL }: { browser: Browser; baseURL: string | undefined },
  use: (page: Page) => Promise<void>,
) => {
  const context = await browser.newContext({ baseURL, reducedMotion: 'reduce' });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(30000);
    const issues: string[] = [];
    page.on('pageerror', (error) => issues.push(error.message));
    page.on('console', (message) => {
      if (message.type() === 'error' && !/Failed to load resource/.test(message.text()))
        issues.push(message.text().slice(0, 120));
    });
    page.on('request', (request) => {
      if (new URL(request.url()).origin !== baseURL) issues.push('external request');
    });
    page.on('response', (response) => {
      if (response.status() >= 400 && ![401, 409].includes(response.status()))
        issues.push(response.status() + ' ' + new URL(response.url()).pathname);
    });
    await use(page);
    if (!page.isClosed() && page.url() !== 'about:blank')
      expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);
    expect(issues).toEqual([]);
  } finally {
    await context.close();
  }
};

const june = test.extend<{ technician: Page; leader: Page }>({
  technician: independentSession,
  leader: independentSession,
});

// This scenario changes the run. Only register it for a dedicated disposable
// June snapshot initialized by the rehearsal procedure in maintenance-ui.md.
const withParts = process.env['AIMI_JUNE_BROWSER'] === 'parts';
if (withParts || process.env['AIMI_JUNE_BROWSER'] === 'yes') {
  const variant = withParts ? 'parts, leader review and savings' : 'unknown costs';
  june('June rehearsal through service, corrections and closure with ' + variant, async ({
    page,
    request,
    technician,
    leader,
  }) => {
    test.setTimeout(660000);
    page.setDefaultTimeout(30000);
    const csrf = await signInApi(request, 'pm_planner');
    const feed = async () => await (await request.get('/api/v1/pm/feed')).json();
    const initial = await feed();
    expect(initial.state).toBe('paused');
    expect(initial.clock).toBe('2026-06-10T02:30:00.000Z');
    const change = async (action: string, speed?: number) => {
      const current = await feed();
      const response = await request.fetch('/api/v1/pm/feed/' + action, {
        method: speed ? 'PUT' : 'POST',
        headers: {
          'X-CSRF-Token': csrf,
          'Idempotency-Key': randomUUID(),
          'If-Match': '"' + current.version + '"',
        },
        data: { run_id: current.run_id, expected_version: current.version, ...(speed ? { speed } : {}) },
      });
      if (action === 'pause' && response.status() === 409) return;
      expect(response.ok()).toBeTruthy();
    };
    const advance = async (clock: string, stopManually = false) => {
      await change('start');
      await expect
        .poll(
          async () => {
            const state = await feed();
            if (state.state === 'paused' && state.processed_seq === state.committed_seq) {
              if (state.clock >= clock) return stopManually || state.clock === clock;
              await change('start');
            } else if (stopManually && state.state === 'running' && state.clock >= clock) {
              // Only the start is a scheduled pause. Completion is recorded by
              // the technician, so stop the feed before entering that record.
              await change('pause');
            }
            return false;
          },
          { timeout: 180000, intervals: [250, 500] },
        )
        .toBe(true);
    };
    await signIn(page, 'pm_planner');
    await link(page, 'Alerts');
    await button(page, 'Filters').press('Enter');
    await page.getByLabel('Group code').fill('FLEET-NORTH');
    await button(page, 'Apply filters').press('Enter');
    await page.getByRole('link', { name: /LV-07/ }).first().press('Enter');
    await expect(page.getByRole('heading', { name: /LV-07 · Alert details/ })).toBeVisible();
    const detail = page.url();
    await expect(page.getByText(/First detection/).first()).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Detected change' })).toHaveCount(1);
    await expect(page.getByRole('heading', { name: 'Estimated remaining life' })).toHaveCount(1);
    await layout(page);
    await accessibility(page);
    await page
      .getByRole('link', { name: /Open .* readings/ })
      .first()
      .press('Enter');
    await expect(page.getByRole('heading', { name: 'Observations' })).toBeVisible();
    await expect(button(page, 'Show all signals')).toBeVisible();
    await page.goBack();
    await expect(page).toHaveURL(detail);
    await page.getByText('Alert activity and settings', { exact: true }).press('Enter');
    await button(page, 'Close alert').press('Enter');
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('Closure reason').selectOption('other');
    await dialog.getByLabel('Note').fill('    ');
    await button(page, 'Confirm closure').press('Enter');
    await expect(dialog.getByText('Add an explanation.')).toBeVisible();
    await button(page, 'Cancel').press('Enter');
    await button(page, 'Manage alert').press('Enter');
    await dialog.getByLabel('Alert owner').selectOption({ index: 1 });
    await dialog.getByLabel('Review date').fill('2026-06-11');
    await dialog.getByLabel('Acknowledge alert').check();
    await button(page, 'Save alert').press('Enter');
    await expect(page.getByText('Acknowledged', { exact: true })).toBeVisible();
    await button(page, 'Review action').press('Enter');
    await expect(dialog.getByLabel('Job owner')).not.toHaveValue('');
    await dialog.getByRole('button', { name: /^Approve / }).press('Enter');
    const jobLink = page.getByRole('link', { name: /^JOB-/ });
    await expect(jobLink).toBeVisible({ timeout: 30000 });
    const code = (await jobLink.innerText()).trim();
    await button(page, 'Assign technician').press('Enter');
    await dialog.getByRole('combobox', { name: 'Technician', exact: true }).selectOption({ index: 1 });
    await button(page, 'Save assignment').press('Enter');
    await expect(page.getByText('Assigned to Pm Technician.')).toBeVisible();
    await expect(button(page, 'Change technician')).toBeVisible();
    await jobLink.press('Enter');
    await page.getByRole('link', { name: 'View schedule' }).press('Enter');
    await expect(page.getByRole('heading', { name: 'Compatible shared stops' })).toBeVisible();
    await expect(page.getByText(/Technician · Pm Technician/).first()).toBeVisible();
    await expect(button(page, 'Compare windows')).toBeEnabled();
    await button(page, 'Compare windows').press('Enter');
    await expect(page.getByRole('heading', { name: 'Window comparison' })).toBeVisible();
    await expect(page.getByText(/Pass\s*· Selected/)).toHaveCount(1);
    await expect(page.getByText('Conflict', { exact: true }).first()).toBeVisible();
    const windows = page.locator('app-window-comparison').getByRole('article');
    const earlier = windows.filter({ has: page.getByRole('heading', { name: /9 Jun 2026/ }) });
    const selected = windows.filter({ has: page.getByRole('heading', { name: /11 Jun 2026/ }) });
    const later = windows.filter({ has: page.getByRole('heading', { name: /16 Jun 2026/ }) });
    await expect(earlier).toContainText('Window has already started.');
    await expect(earlier).toContainText('Minimum margin · -1');
    await expect(selected).toContainText(/Pass\s*· Selected/);
    await expect(selected.getByRole('row').filter({ hasText: /Preparation/ })).toContainText('Pass');
    const minimum = selected.getByRole('row').filter({ has: page.getByRole('rowheader', { name: /Minimum/ }) });
    await expect(minimum.getByRole('cell', { name: '8', exact: true })).toHaveCount(2);
    await expect(later).toContainText('Start after act-by.');
    await expect(later).toContainText('2026-06-14');
    await layout(page);
    await accessibility(page);
    await button(page, 'Reserve parts and crew').first().press('Enter');
    await button(page, 'Confirm reservation').press('Enter');
    await expect(page.getByText('Parts and crew reserved.')).toBeVisible();
    await button(page, 'Book window').press('Enter');
    await expect(dialog).toContainText('11 Jun 2026');
    await button(page, /Confirm booking/).press('Enter');
    await expect(page.getByRole('heading', { name: 'Approved booking' })).toBeVisible();
    await page.getByRole('link', { name: 'Review alert' }).press('Enter');
    await expect(page.getByText('Planned', { exact: true })).toBeVisible();
    await signIn(leader, 'pm_leader');
    await link(leader, 'Readiness');
    const group = leader.locator('app-availability-summary').filter({ hasText: 'Fleet North' });
    await expect(group).toBeVisible();
    const population = leader.getByLabel('Show population', { exact: true });
    if (await population.isVisible()) await population.selectOption({ label: 'Fleet North' });
    const available = group.getByRole('heading');
    await expect(available).toContainText('9/10 available');
    const capacity = leader.locator('section.panel').filter({ has: group })
      .locator('app-capacity-projection-chart');
    const nextDates = capacity.getByRole('button', { name: 'Next', exact: true });
    await nextDates.press('Enter');
    await nextDates.press('Enter');
    const projected = capacity.getByRole('row').filter({ hasText: '2026-06-11' });
    await expect(projected).toContainText('8 / 8');
    await projected.getByRole('button', { name: '2026-06-11' }).press('Enter');
    const dailyDetails = capacity.locator('.day-details');
    await expect(dailyDetails.locator('dl > div').filter({ hasText: 'Capacity margin' }).locator('dd')).toHaveText('0');
    await expect(dailyDetails).toContainText('LV-07');
    await advance('2026-06-11T02:30:00.000Z');
    await change('speed', 1);
    const work = technician.getByRole('dialog');
    await signIn(technician, 'pm_technician');
    await link(technician, 'My jobs');
    await technician.getByRole('link', { name: code }).press('Enter');
    await button(technician, 'Start job').press('Enter');
    await button(technician, 'Confirm start job').press('Enter');
    await expect(technician.getByText('In progress', { exact: true })).toBeVisible();
    // Current availability follows the feed's stop observation. A job start
    // alone does not constitute an observed change in equipment status.
    await advance('2026-06-11T05:30:00.000Z', true);
    await button(leader, 'Refresh').press('Enter');
    await expect(available).toContainText('8/10 available');
    await button(technician, 'Refresh').press('Enter');
    await button(technician, 'Complete job').press('Enter');
    await work.getByText('Optional details', { exact: true }).press('Enter');
    await work.getByLabel('Enter a different finish time').check();
    await work.getByLabel(/Finish time/).fill('2026-06-11T11:00');
    await work.getByRole('combobox', { name: 'Finding', exact: true }).selectOption('suspected_confirmed');
    await work.getByLabel('Work performed').fill('Bearing replaced');
    if (withParts) await work.getByLabel('parts (INR)').fill('1250');
    await work.getByRole('button', { name: 'Complete job', exact: true }).press('Enter');
    await expect(technician.getByText('Awaiting evidence', { exact: true })).toBeVisible();
    if (withParts) await expect(technician.getByText(/INR\s*1,250\.00/).first()).toBeVisible();
    else await expect(technician.getByText('Not recorded', { exact: true }).first()).toBeVisible();
    await button(technician, 'Correct finding').press('Enter');
    await work.getByLabel('Correction reason').fill('Bench check now available');
    await work.getByLabel('Include check evidence').check();
    await work.getByLabel('Check reference').fill('Bench check');
    await work.getByLabel('Check result').selectOption('passed');
    await button(technician, 'Review work').press('Enter');
    const confirm = button(technician, 'Confirm correction');
    const review = button(technician, 'I reviewed the changes');
    // A worker assessment can publish between the completion and correction.
    // Exercise the retained draft if that version fence wins the race.
    for (let attempt = 0; attempt < 3 && await work.isVisible(); attempt++) {
      if (await review.isVisible()) {
        await expect(work.getByLabel('Correction reason')).toHaveValue('Bench check now available');
        await expect(work.getByLabel('Check reference')).toHaveValue('Bench check');
        await review.press('Enter');
      }
      await expect(confirm).toBeEnabled();
      await confirm.press('Enter');
      await expect.poll(async () => !(await work.isVisible()) || await review.isVisible()).toBe(true);
    }
    await expect(work).toHaveCount(0);
    await expect(technician.getByText(/Bench check now available/)).toBeVisible();
    await expect(technician.getByText(/Original$/).first()).toBeVisible();
    await layout(technician);
    await accessibility(technician);
    await change('start');
    await expect
      .poll(
        async () => {
          const state = await feed();
          const paused = state.state === 'paused' && state.processed_seq === state.committed_seq;
          if (await technician.getByText('Resolved', { exact: true }).isVisible()) {
            if (paused) return true;
            if (state.state === 'running') await change('pause');
          } else if (paused) {
            await change('start');
          }
          return false;
        },
        { timeout: 180000, intervals: [1000, 2000] },
      )
      .toBe(true);
    await button(leader, 'Refresh').press('Enter');
    await expect(available).toContainText('9/10 available');
    await group.getByText('Equipment records and checks').press('Enter');
    const asset = group.getByRole('row').filter({ hasText: 'LV-07' });
    await expect(asset).toContainText('healthy');
    await expect(asset).toContainText('180 min recorded');

    await page.goto(detail);
    await expect(page.getByRole('heading', { name: 'Technician report' })).toBeVisible();
    await button(page, 'Confirm closure').press('Enter');
    await expect(page.getByText('Closed', { exact: true })).toBeVisible();
    await page.getByRole('link', { name: 'Back to alerts' }).press('Enter');
    await expect(page.getByLabel('Group code')).toHaveValue('FLEET-NORTH');
    await expect(page.getByRole('link', { name: /LV-07/ })).toHaveCount(0);
    if (!withParts) return;

    const title = 'June breakdown comparison';
    await link(page, 'Cost impact');
    await button(page, 'New assumptions').press('Enter');
    const form = page.locator('app-assumption-form');
    await form.getByLabel('Name', { exact: true }).fill(title);
    await form.getByLabel('Equipment type').selectOption({ label: 'Fleet North · Logistics vehicle' });
    await form.getByRole('combobox', { name: /^Alternative/ }).selectOption('breakdown');
    await form.getByLabel('Alternative downtime (min)').fill('600');
    await form.getByLabel('Reason for version').fill('Compare observed and assumed outages.');
    await button(page, 'Save assumption version').press('Enter');
    await expect(form).toHaveCount(0);
    await page.getByRole('checkbox', { name: 'LV-07', exact: true }).check();
    await page.getByLabel('From', { exact: true }).fill('2026-06-01');
    await page.getByLabel('Through', { exact: true }).fill('2026-06-30');
    await button(page, 'Save comparison').press('Enter');
    await expect(page.locator('app-cost-breakdown')).toContainText('Saved comparison · ' + title + ' v1');

    await link(leader, 'Cost impact');
    await expect(button(leader, 'New assumptions')).toHaveCount(0);
    await leader.getByRole('button', { name: 'Open ' + title + ' v1' }).press('Enter');
    const report = leader.locator('app-cost-breakdown');
    await expect(report).toContainText('2026-06-01 through 2026-06-30 · LV-07');
    await expect(report).toContainText(/Observed\s*180 min/);
    await expect(report).toContainText(/Assumption\s*600 min/);
    await expect(report).toContainText(/Estimate\s*420 min\s*·\s*Not available/);
    await expect(report).toContainText('Partial');
    await expect(report.getByRole('row').filter({ hasText: /parts.*1,250\.00/ })).toHaveCount(1);
    await layout(leader);
    await accessibility(leader);
    await leader.goto('/pm/decisions');
    await leader.getByLabel('Asset tag or ID').fill('LV-07');
    await leader.getByLabel('Job code or ID').fill(code);
    await leader.getByLabel('Action contains').fill('job.corrected');
    await button(leader, 'Apply filters').press('Enter');
    await expect(leader.getByText('1 entry shown', { exact: true })).toBeVisible();
    await leader.getByText('Job completion corrected', { exact: true }).click();
    await expect(leader.getByText('job.corrected', { exact: true })).toBeVisible();
    await expect(leader.getByText(/Bench check now available/).first()).toBeVisible();
    await expect(leader.getByRole('link', { name: /Superseded completion/ })).toBeVisible();
  });
}
