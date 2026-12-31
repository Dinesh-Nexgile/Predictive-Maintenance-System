import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, signIn, test } from './fixture';

// This journey writes a real approval, booking, completion and scoped report.
// Register only for the separate disposable home supplied by verify_recovery.py.
const log = process.env['AIMI_RECOVERY_LOG'];
const home = process.env['AIMI_TEST_HOME'];
if (log && home) {
  test('offline June journey uses only this loopback origin', async ({
    page,
    browser,
    context,
    baseURL,
  }) => {
    test.setTimeout(480_000);
    const requests: { method: string; origin: string; path: string }[] = [];
    let result = {};
    expect(new URL(baseURL!).hostname).toBe('127.0.0.1');
    await context.route('**/*', (route) => {
      const request = route.request();
      const url = new URL(request.url());
      // Deliberately omit query strings, headers, credentials and payloads.
      requests.push({
        method: request.method(),
        origin: url.origin,
        path: url.origin === baseURL ? url.pathname : '[external]',
      });
      return url.origin === baseURL ? route.continue() : route.abort('blockedbyclient');
    });
    try {
      await signIn(page, 'pm_planner');
      await page.goto('/pm/playback/supervised');
      const account = readFileSync(resolve(home, 'demo-accounts.txt'), 'utf8')
        .split(/\r?\n/)
        .find((line) => line.startsWith('pm_technician\t'))!
        .split('\t')[1];
      await page.getByLabel('Presentation').selectOption('quick');
      await page.getByLabel('Technician password').fill(account);
      await page.getByRole('checkbox', { name: /authorize this script/ }).press('Space');
      await page.getByRole('button', { name: 'Start playback' }).press('Enter');
      await expect(
        page.locator('app-playback-timeline').getByRole('heading', {
          name: /^(Equipment returned to service|Playback paused|Playback stopped)$/,
        }),
      ).toBeVisible({ timeout: 420_000 });
      const { run_id } = await (await page.request.get('/api/v1/pm/feed')).json();
      const state = await (
        await page.request.get('/api/v1/pm/runs/' + run_id + '/playback')
      ).json();
      result = {
        run_id,
        state: state.state,
        method: state.method,
        forecast_method: state.forecast_method,
        outcome: state.outcome,
        fixture: state.fixture,
        fixture_digest: state.fixture_digest,
        processed_seq: state.processed_seq,
        result_digest: state.result_digest,
      };
      expect(state).toMatchObject({
        journey: 'J1',
        state: 'done',
        phase: 'Summary',
        outcome: 'resolved',
        stop_readiness: '8/10',
        readiness: '9/10',
        actual_minutes: 180,
        estimated_minutes: 420,
      });
      expect(state.result_digest).toBeTruthy();
      expect(state.report_id).toBeTruthy();
      const report = await (await page.request.get('/api/v1/pm/reports/' + state.report_id)).json();
      expect(report).toMatchObject({ run_id, kind: 'summary', format: 'pdf', state: 'ready' });
      const download = page.waitForEvent('download');
      await page.getByRole('button', { name: 'Download PDF' }).press('Enter');
      const bytes = readFileSync(await (await download).path());
      expect(bytes.subarray(0, 5).toString()).toBe('%PDF-');
      const digest = createHash('sha256').update(bytes).digest('hex');
      expect(digest).toBe(report.digest);
      result = { ...result, pdf_sha256: digest };
      expect(requests.some((r) => r.method === 'POST' && r.path.endsWith('/playback'))).toBe(true);
      expect(requests.filter((r) => r.origin !== baseURL)).toEqual([]);
    } finally {
      writeFileSync(
        log,
        JSON.stringify(
          {
            browser: browser.version(),
            viewport: page.viewportSize(),
            role: 'pm_planner',
            baseURL,
            requests,
            result,
          },
          null,
          2,
        ),
        { flag: 'wx' },
      );
    }
  });
}
