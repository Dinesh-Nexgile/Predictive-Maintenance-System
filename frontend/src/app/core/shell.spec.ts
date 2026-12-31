import { TestBed } from '@angular/core/testing';
import { Component } from '@angular/core';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { ApiClient, clientHeaders, AuthService, ProblemHandler } from './api';
import { SessionStore, Session } from './session';
import { workspaceSections } from './navigation';
import { LoginPageComponent } from './account';
import { SettingsPageComponent } from '../admin/settings';
import {
  DurationPipe,
  MoneyPipe,
  QuantityPipe,
  SiteDatePipe,
  BasisLabelComponent,
  ClockComponent,
  TimePairComponent,
  LoadState,
  LoadStateComponent,
  FreshnessBadgeComponent,
} from '../shared/display';
import { pmRoutes } from '../pm/routes';
import { adminRoutes } from '../admin/routes';

const at = '2026-06-01T00:30:00.000Z';
const settings = {
  data_origin: 'synthetic',
  key: 'urgency',
  version: 1,
  value: { time_weight: 3, availability_weight: 2, importance_weight: 1, medium: 8, high: 12, urgent: 16 },
};
function session(permissions = ['core.config.manage']): Session {
  return {
    data_origin: 'synthetic',
    user: {
      id: 'a',
      username: 'E2E_PRIVATE_FIXTURE',
      display_name: 'Test user',
      status: 'active',
      version: 1,
      must_change_password: false,
      assignments: [],
      data_origin: 'synthetic',
    },
    permissions,
    scopes: {},
    csrf_token: 'test-only',
    expires_at: new Date(Date.now() + 7200000).toISOString(),
    idle_expires_at: new Date(Date.now() + 3600000).toISOString(),
  };
}

describe('Workspace navigation', () => {
  it('combines assigned role menus, checks permissions and lists shared pages once', () => {
    const view = session(['pm.asset.read', 'pm.model.read', 'pm.history.read', 'core.audit.read']);
    const visible = () => workspaceSections(view).flatMap(({ links }) => links.map((link) => link.path));
    view.user.assignments = [{ id: 'tech', role_code: 'PM_TECHNICIAN', asset_group_id: 'north' }];
    expect(visible()).toEqual(['/pm/jobs', '/pm/assets', '/pm/schedule']);

    view.user.assignments = [
      ...view.user.assignments,
      { id: 'review', role_code: 'PM_REVIEWER', asset_group_id: 'south' },
      { id: 'review-north', role_code: 'PM_REVIEWER', asset_group_id: 'north' },
    ];
    expect(visible()).toEqual([
      '/pm/jobs', '/pm/assets', '/pm/live', '/pm/alerts', '/pm/continuity', '/pm/schedule',
      '/pm/forecast-review', '/pm/decisions', '/pm/recurring', '/pm/models',
    ]);
    view.permissions = view.permissions.filter((permission) => permission !== 'pm.model.read');
    expect(visible()).not.toContain('/pm/models');
    view.user.must_change_password = true;
    expect(visible()).toEqual([]);
  });
});
@Component({
  imports: [
    BasisLabelComponent,
    TimePairComponent,
    QuantityPipe,
    FreshnessBadgeComponent,
    LoadStateComponent,
  ],
  template: ` @for (key of keys; track key) {
      <app-basis-label [basis]="key" />
    }
    <app-time-pair [observed]="time" received="2026-06-01T00:31:00.000Z" />
    <app-freshness-badge state="Not assessed" />
    <app-load-state [state]="state" />
    @for (value of state.data() ?? []; track $index) {
      <span>{{ value | quantity: 'kW' }}</span>
    }`,
})
class DisplayFixture {
  readonly time = at;
  readonly state = new LoadState<(number | null)[]>();
  readonly keys = ['recorded', 'projected', 'estimated', 'assumed'] as const;
}

describe('Local shell', () => {
  let requests: HttpTestingController;
  let store: SessionStore;
  let api: ApiClient;
  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(withInterceptors([clientHeaders])),
        provideHttpClientTesting(),
      ],
    });
    requests = TestBed.inject(HttpTestingController);
    store = TestBed.inject(SessionStore);
    api = TestBed.inject(ApiClient);
  });
  afterEach(() => requests.verify());
  it('has no sample values before the first success and shows stale data only on transient loss', async () => {
    const fixture = TestBed.createComponent(DisplayFixture);
    const { state } = fixture.componentInstance;
    const read = () => {
      fixture.detectChanges();
      return fixture.nativeElement.textContent;
    };
    const attempt = (status: number) =>
      state.load(
        () => Promise.reject(),
        () => ({ title: 'Failed', status, code: 'TEST' }),
        () => true,
      );
    await attempt(503);
    expect(read()).toContain('Failed');
    expect(read()).not.toContain('kW');
    await state.load(
      async () => [0, null, 14.5],
      () => {
        throw Error();
      },
      () => true,
    );
    for (const label of [
      'Observed',
      'Forecast',
      'Estimate',
      'Assumption',
      'Received',
      'Asia/Kolkata',
      'Not assessed',
      '0 kW',
      'Not recorded',
      '14.5 kW',
    ])
      expect(read()).toContain(label);
    await attempt(503);
    expect(read()).toContain('Showing previous data');
    expect(read()).toContain('14.5 kW');
    await attempt(403);
    expect(read()).toContain('Access denied');
    expect(read()).not.toContain('14.5 kW');
    await state.load(
      async () => [24],
      () => {
        throw Error();
      },
      () => false,
    );
    expect(read()).not.toContain('24 kW');
  });
  it('formats zero, missing money, local dates and signed durations', () => {
    expect(new MoneyPipe().transform(null, 'INR')).toBe('Unknown');
    expect(new MoneyPipe().transform(0, 'INR')).toContain('0.00');
    expect(new DurationPipe().transform(-90)).toBe('−1 h 30 min');
    expect(new SiteDatePipe().transform(at)).toContain('06:00:00');
    expect(new SiteDatePipe().transform('2026-06-01')).toBe('2026-06-01');
  });
  it('advances the current clock independently of a paused scenario', () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] });
    const live = '2026-12-29T11:46:00.000Z';
    vi.setSystemTime(new Date(live));
    const fixture = TestBed.createComponent(ClockComponent);
    try {
      fixture.componentRef.setInput('showCurrentTime', true);
      fixture.componentRef.setInput('clock', at);
      fixture.detectChanges();
      const clock = fixture.nativeElement.querySelector('.current-time time');
      expect(clock.getAttribute('datetime')).toBe(live);
      expect(clock.textContent).toContain('17:16:00');
      vi.advanceTimersByTime(2000);
      fixture.detectChanges();
      expect(clock.textContent).toContain('17:16:02');
      expect(fixture.nativeElement.textContent).toContain('Synthetic time · 01 Jun 2026, 06:00:00');
    } finally {
      fixture.destroy();
      vi.useRealTimers();
    }
  });
  it('keeps a command key on retry and attaches version, correlation and CSRF', async () => {
    store.accept(session());
    const update = api.put(
      '/api/v1/admin/settings/{key}',
      { value: settings.value, reason: 'test' },
      { key: 'retry', version: 1, id: 'urgency' },
    );
    const r = requests.expectOne('/api/v1/admin/settings/urgency');
    const headers = r.request.headers;
    expect(headers.get('If-Match')).toBe('"1"');
    expect(headers.get('X-CSRF-Token')).toBe('test-only');
    expect(headers.get('Idempotency-Key')).toBe('retry');
    expect(headers.get('X-Correlation-ID')).toBeTruthy();
    r.flush(settings);
    await update;
  });
  it('discards pending data and prompts sign-in on a CSRF failure', async () => {
    store.accept(session());
    const pending = api.get('/api/v1/admin/users');
    const users = requests.expectOne('/api/v1/admin/users');
    const logout = api.post('/api/v1/auth/logout', undefined);
    requests
      .expectOne('/api/v1/auth/logout')
      .flush({ data_origin: 'synthetic', code: 'CSRF_FAILED' }, { status: 403, statusText: 'Forbidden' });
    await expect(logout).rejects.toBeTruthy();
    expect(store.phase()).toBe('expired');
    expect(store.current()).toBeNull();
    expect(store.message()).toContain('verification');
    users.flush({ items: [{ display_name: 'E2E_PRIVATE_FIXTURE' }] });
    await expect(pending).rejects.toBeTruthy();
  });
  it('warns two minutes before expiry, and restores a draft only with matching user and access', () => {
    const first = session();
    store.accept(first);
    store.remember('core.config.manage', { name: 'pending' });
    const end = Date.parse(first.idle_expires_at);
    store.tick(end - 120000);
    expect(store.phase()).toBe('expiring');
    store.tick(end);
    expect(store.phase()).toBe('expired');
    store.accept(session());
    expect(store.recover('core.config.manage')?.['name']).toBe('pending');
    store.remember('core.config.manage', { name: 'sensitive' });
    store.accept(session([]));
    expect(store.recover('core.config.manage')).toBeUndefined();
  });
  it('shows the same login failure to unknown names and wrong passwords and explains lockout', async () => {
    const page = TestBed.createComponent(LoginPageComponent);
    page.componentInstance.form.setValue({ username: 'absent', password: 'incorrect' });
    for (const status of [401, 401, 429]) {
      const task = page.componentInstance.submit();
      requests
        .expectOne('/api/v1/auth/login')
        .flush(
          { code: 'INVALID', title: 'Locked', data_origin: 'synthetic' },
          { status, statusText: 'Denied' },
        );
      await task;
      page.detectChanges();
      expect(page.nativeElement.textContent).toContain(
        status === 401 ? 'Username or password is incorrect.' : '60 seconds',
      );
    }
  });
  it('keeps dirty settings and requires conflict review before writing a newer version', async () => {
    store.accept(session());
    const fixture = TestBed.createComponent(SettingsPageComponent);
    const page = fixture.componentInstance;
    requests.expectOne('/api/v1/admin/settings/urgency').flush(settings);
    await fixture.whenStable();
    page.form.markAsDirty();
    page.form.patchValue({ time_weight: 7, reason: 'draft' });
    const refresh = page.refresh();
    requests
      .expectOne('/api/v1/admin/settings/urgency')
      .flush({ ...settings, version: 2, value: { ...settings.value, time_weight: 8 } });
    await refresh;
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Time · 3 → 8 · Draft 7');
    expect(page.form.value.reason).toBe('draft');
    expect(fixture.nativeElement.querySelector('button[type=submit]').disabled).toBe(true);
  });
  it('renders inline range errors when the same control becomes invalid', async () => {
    store.accept(session());
    const fixture = TestBed.createComponent(SettingsPageComponent);
    requests.expectOne('/api/v1/admin/settings/urgency').flush(settings);
    await fixture.whenStable();
    fixture.detectChanges();
    const field = fixture.nativeElement.querySelector('input[type=number]');
    field.value = '12';
    field.dispatchEvent(new Event('input', { bubbles: true }));
    await fixture.componentInstance.save();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Use a whole number in range.');
    expect(field.value).toBe('12');
  });
  it('preserves the authenticated session for an incorrect current password', async () => {
    store.accept(session());
    const change = api.post('/api/v1/auth/password', {
      current_password: 'bad',
      new_password: 'test-only-placeholder',
    });
    requests
      .expectOne('/api/v1/auth/password')
      .flush(
        { code: 'PERMISSION_DENIED', data_origin: 'synthetic' },
        { status: 403, statusText: 'Forbidden' },
      );
    await expect(change).rejects.toBeTruthy();
    expect(store.phase()).toBe('active');
  });
  it('guards every feature route, including metadata-only model access', () => {
    for (const path of ['dashboard', 'categories']) {
      expect(pmRoutes.find((r) => r.path === path)?.data?.['permission']).toBe('pm.asset.read');
    }
    for (const path of ['playback', 'playback/supervised']) {
      expect(pmRoutes.find((r) => r.path === path)?.data?.['permission']).toBe('pm.feed.control');
    }
    expect(pmRoutes.find((r) => r.path === 'playback/visualization')?.redirectTo).toBe('playback');
    for (const path of ['decisions', 'history']) {
      expect(pmRoutes.find((r) => r.path === path)?.data?.['permission']).toBe('pm.history.read');
    }
    for (const route of [...pmRoutes, ...adminRoutes].filter((r) => !r.redirectTo)) {
      expect(route.data?.['permission']).toBeTruthy();
      expect(route.canActivate?.length).toBe(1);
    }
    expect(pmRoutes.find((r) => r.path === 'models')?.data?.['permission']).toBe('pm.model.read');
  });
  it('does not keep admin data mounted when a refresh discovers changed access', async () => {
    const auth = TestBed.inject(AuthService);
    for (const replacement of [
      session([]),
      { ...session(), csrf_token: 'new-session' },
      { ...session(), user: { ...session().user, id: 'someone-else' } },
    ]) {
      store.accept(session());
      const pending = auth.refresh();
      requests.expectOne('/api/v1/auth/me').flush(replacement);
      await pending;
      expect(store.current()).toBeNull();
      expect(store.phase()).toBe('expired');
    }
  });
  it('clears privileged controls and draft on logout even during an outage', async () => {
    store.accept(session());
    store.remember('core.config.manage', { name: 'private' });
    const pending = TestBed.inject(AuthService).signOut();
    requests.expectOne('/api/v1/auth/logout').error(new ProgressEvent('error'));
    await pending;
    expect(store.current()).toBeNull();
    expect(store.message()).toContain('could not confirm');
    store.accept(session());
    expect(store.recover('core.config.manage')).toBeUndefined();
  });
  it('restores neither a different user nor the same user with reduced scope', () => {
    const permission = 'pm.asset.read';
    const original = { ...session([permission]), scopes: { [permission]: ['north', 'south'] } };
    for (const replacement of [
      { ...original, user: { ...original.user, id: 'other' } },
      { ...original, scopes: { [permission]: ['north'] } },
    ]) {
      store.accept(original);
      store.remember(permission, { name: 'south-only' });
      store.end('expired');
      store.accept(replacement);
      expect(store.recover(permission)).toBeUndefined();
    }
  });
  it('keeps unrelated account and settings drafts independent during reauthentication', () => {
    const view = session(['core.config.manage', 'core.user.manage']);
    store.accept(view);
    store.remember('core.config.manage', { reason: 'planning' });
    store.remember('core.user.manage', { name: 'a new user' });
    store.end('expired');
    store.accept(view);
    expect(store.recover('core.config.manage')?.['reason']).toBe('planning');
    expect(store.recover('core.user.manage')?.['name']).toBe('a new user');
  });
  it('drops previous data for non-transient server failures and stale responses', async () => {
    const state = new LoadState<string>();
    const parse = () => ({ status: 500, code: 'INTERNAL_ERROR', title: 'Internal error' });
    await state.load(
      async () => 'private',
      parse,
      () => true,
    );
    await state.load(
      async () => {
        throw Error();
      },
      parse,
      () => true,
    );
    expect(state.data()).toBeNull();
    let complete!: (v: string) => void;
    const late = state.load(
      () => new Promise<string>((r) => (complete = r)),
      parse,
      () => true,
    );
    await state.load(
      async () => 'new',
      parse,
      () => true,
    );
    complete('old');
    await late;
    expect(state.data()).toBe('new');
  });
  it('retains server validation messages beside nested invalid fields', async () => {
    store.accept(session());
    const fixture = TestBed.createComponent(SettingsPageComponent);
    requests.expectOne('/api/v1/admin/settings/urgency').flush(settings);
    await fixture.whenStable();
    const page = fixture.componentInstance;
    page.form.controls.reason.setValue('user input');
    const save = api.put(
      '/api/v1/admin/settings/{key}',
      { value: settings.value, reason: 'user input' },
      { id: 'urgency', version: 1 },
    );
    requests.expectOne('/api/v1/admin/settings/urgency').flush(
      {
        title: 'Check values',
        code: 'VALIDATION_FAILED',
        data_origin: 'synthetic',
        errors: [{ field: 'value.medium', message: 'Recheck medium' }],
      },
      { status: 422, statusText: 'Invalid' },
    );
    await save.catch((error) => TestBed.inject(ProblemHandler).show(error, page.form));
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Recheck medium');
    expect(page.form.value.reason).toBe('user input');
  });
});
