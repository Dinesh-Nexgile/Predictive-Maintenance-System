// P12. Cold navigation through the production SPA with a real local session.
// Keep identity and the bundle reachable while the requested data API is down.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, layout, sidebarPaths, signIn, test } from './fixture';

const routes = Object.keys(
  JSON.parse(readFileSync(resolve('../docs/traceability.json'), 'utf8')).routes,
).filter((path) => path.startsWith('/pm/') || path.startsWith('/admin/'));

const plannerOnly = ['/pm/planning-inputs', '/pm/what-if', '/pm/playback', '/pm/playback/supervised', '/pm/playback/visualization'];
const roles = [
  'pm_planner',
  'pm_technician',
  'pm_leader',
  'pm_reviewer',
  'platform_admin',
  'security_auditor',
  'ingest_service',
] as const;

function allowed(user: string, path: string) {
  if (path === '/admin/audit') return user === 'security_auditor';
  if (path.startsWith('/admin/')) return user === 'platform_admin';
  if (plannerOnly.includes(path)) return user === 'pm_planner';
  if (path === '/pm/models' && user === 'platform_admin') return true;
  return user.startsWith('pm_');
}

function headerAlertCount(url: URL) {
  return url.pathname === '/api/v1/pm/alerts' && url.searchParams.get('limit') === '1';
}

if (process.env['AIMI_SCREEN_REVIEW'] === 'yes') {
  test('a signed-out deep link never fetches protected records', async ({ page }) => {
    test.setTimeout(180000);
    const paths: string[] = [];
    page.on('request', (request) => {
      const path = new URL(request.url()).pathname;
      if (/^\/api\/v1\/(admin|pm)\//.test(path)) paths.push(path);
    });
    for (const path of routes) {
      await test.step(path, async () => {
        await page.goto(path.replace(/:\w+/, '00000000-0000-4000-8000-000000000001'));
        await expect(page).toHaveURL(/\/login$/);
        await expect(page.getByLabel('Username', { exact: true })).toBeVisible();
        await expect(page.locator('main tbody tr')).toHaveCount(0);
      });
    }
    expect(paths).toEqual([]);
  });

  for (const user of roles) {
    test('cold access and data failure for ' + user, async ({ page }, info) => {
      test.setTimeout(300000);
      await signIn(page, user);
      const links = await page.getByRole('navigation', { name: 'Workspace' }).getByRole('link').evaluateAll(
        (items) => items.map((link) => link.getAttribute('href')),
      );
      expect(links).toEqual([...sidebarPaths[user]]);
      const results: { path: string; user: string; permitted: boolean; dataRequests: number }[] = [];
      let blocked = 0;
      const dataApi = /\/api\/v1\/(admin|pm)\//;
      await page.route(dataApi, (route) => {
        if (headerAlertCount(new URL(route.request().url()))) return route.continue();
        blocked++;
        return route.abort('failed');
      });
      for (const path of routes) {
        const permitted = allowed(user, path);
        await test.step(path, async () => {
          const before = blocked;
          const url = path.replace(/:\w+/, '00000000-0000-4000-8000-000000000001');
          await page.goto(url);
          await expect(page.getByText('SYNTHETIC DATA · DEMONSTRATION')).toHaveCount(0);
          if (permitted) {
            const errors = page.getByRole('main').getByRole('alert').filter({ hasText: 'Cannot reach the local service' });
            await expect(errors.first()).toBeVisible();
            expect(blocked).toBeGreaterThan(before);
          } else {
            await expect(page.getByRole('heading', { name: 'Access denied' })).toBeVisible();
            await expect(page).toHaveURL(/\/denied$/);
            expect(blocked).toBe(before);
          }
          await expect(page.locator('main tbody tr')).toHaveCount(0);
          expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
          results.push({ path, user, permitted, dataRequests: blocked - before });
        });
      }
      await info.attach('screen access', { body: JSON.stringify(results), contentType: 'application/json' });
      await page.unroute(dataApi);
      const recovered: string[] = [];
      // Drill-downs need real object IDs from their individual workflow tests.
      for (const path of routes.filter((url) => !url.includes(':') && allowed(user, url))) {
        await test.step('reconnect ' + path, async () => {
          // Release the previous screen and its live polling before listening
          // for a successful response from the new document.
          await page.goto('about:blank');
          const response = page.waitForResponse((r) =>
            dataApi.test(r.url()) && !headerAlertCount(new URL(r.url())) && r.request().method() === 'GET' && r.ok(),
          );
          await page.goto(path);
          const data = await response;
          expect((await data.json()).data_origin).toBe('synthetic');
          await expect(page.getByRole('main').getByRole('heading').first()).toBeVisible();
          await expect(page.getByRole('main').getByRole('alert').filter({ hasText: 'Cannot reach the local service' })).toHaveCount(0);
          await page.getByRole('link', { name: 'Skip to content' }).press('Enter');
          await expect(page.getByRole('main')).toBeFocused();
          await layout(page);
          recovered.push(path);
        });
      }
      await info.attach('restored data', { body: JSON.stringify(recovered), contentType: 'application/json' });
    });
  }
}
