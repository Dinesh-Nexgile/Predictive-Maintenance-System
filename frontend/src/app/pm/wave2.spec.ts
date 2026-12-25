import { HttpErrorResponse, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { clientHeaders } from '../core/api';
import { Session, SessionStore, Types } from '../core/session';
import { MasterDataPageComponent } from '../admin/master-data';
import { AssetListPageComponent } from './asset-list';
import { ConditionBadgeComponent, CoverageNoticeComponent, ScopedQuery } from './assets';
import { FeedControlComponent, FeedService } from './feed';
import { SignalHistoryChartComponent, historyOptions, observed } from './history';
import { PmUpdateService } from './updates';

const base = '/api/v1/pm/';
const at = '2026-06-01T00:30:00.000Z';
const later = '2026-06-01T03:30:00.000Z';
const feed: Types['FeedView'] = {
  run_id: 'demo',
  state: 'paused',
  clock: at,
  version: 1,
  speed: 1,
  can_control: true,
  can_reset: true,
  data_origin: 'synthetic',
};
const event = { topic: 'asset', object_id: 'target' };
const updates = { after: 'opaque', items: [], reload: false, run_id: 'demo', feed, data_origin: 'synthetic' };
const p: Types['HistoryPoint'] = {
  value: 0,
  observed_at: at,
  received_at: later,
  context: { mode: 'slow' },
  expected_low: 0,
  expected_high: 10,
  freshness: 'stale',
  reason: null,
};
const chart: Types['HistoryView'] = {
  data_origin: 'synthetic',
  component_id: 'id',
  events: [{ at, kind: 'inspection', label: 'Check' }],
  series: [
    {
      id: 'a',
      code: 'P',
      name: 'Pressure',
      unit: 'bar',
      interval_min: 60,
      reduced: false,
      points: [p, { ...p, observed_at: later, value: 3 }],
    },
    {
      id: 'b',
      code: 'T',
      name: 'Temperature',
      unit: '°C',
      interval_min: 60,
      reduced: true,
      points: [{ ...p, value: null, freshness: 'missing' }],
    },
  ],
};
function session(...permissions: string[]): Session {
  const end = new Date(Date.now() + 3600000).toISOString();
  return {
    data_origin: 'synthetic',
    user: {
      id: 'a',
      username: 'operator',
      display_name: 'Operator',
      status: 'active',
      version: 1,
      must_change_password: false,
      assignments: [],
      data_origin: 'synthetic',
    },
    permissions,
    csrf_token: 'token',
    expires_at: end,
    idle_expires_at: end,
    scopes: {},
  };
}
async function settle() {
  for (let i = 0; i < 8; i++) await Promise.resolve();
}

describe('Equipment and simulation', () => {
  let http: HttpTestingController;
  let store: SessionStore;
  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(withInterceptors([clientHeaders])),
        provideHttpClientTesting(),
        FeedService,
        PmUpdateService,
      ],
    });
    http = TestBed.inject(HttpTestingController);
    store = TestBed.inject(SessionStore);
    store.accept(session('pm.asset.read', 'pm.feed.control'));
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    http.verify({ ignoreCancelled: true });
  });
  it('separates units, keeps observation time, leaves gaps and includes paired times in the table', () => {
    const options = historyOptions(chart);
    expect(options['yAxis']).toHaveLength(2);
    expect(options['xAxis']).toMatchObject([
      { min: Date.parse(at), max: Date.parse(later) },
      { min: Date.parse(at), max: Date.parse(later) },
    ]);
    expect(observed(chart.series[0])).toEqual([
      [Date.parse(at), 0],
      [Date.parse(at) + 3600000, null],
      [Date.parse(later), 3],
    ]);
    const fixture = TestBed.createComponent(SignalHistoryChartComponent);
    fixture.componentRef.setInput('data', chart);
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    for (const label of [
      '0 bar',
      'Stale',
      'Gap',
      'Observed',
      'Received',
      '06:00',
      '09:00',
      'Asia/Kolkata',
      'Temperature',
      'Reduced',
      'Check',
      'mode · slow',
    ])
      expect(text).toContain(label);
    const opened = vi.fn();
    fixture.componentInstance.inspect.subscribe(opened);
    fixture.nativeElement.querySelector('li button').click();
    expect(opened).toHaveBeenCalledWith(at);
  });
  it('reports the last known condition and names unsupported or missing inputs', () => {
    const item = {
      condition: 'critical',
      basis: 'last_known',
      age_min: 61,
      is_incomplete: true,
      signals: [
        {
          id: 'a',
          name: 'Heat',
          freshness: 'missing',
          assessable: false,
          reason: 'Unsupported range',
          observed_at: null,
        },
      ],
    };
    const badge = TestBed.createComponent(ConditionBadgeComponent);
    badge.componentRef.setInput('item', item);
    badge.detectChanges();
    for (const text of ['Critical', 'Incomplete', 'Last known', '1 h 1 min'])
      expect(badge.nativeElement.textContent).toContain(text);
    const coverage = TestBed.createComponent(CoverageNoticeComponent);
    coverage.componentRef.setInput('item', item);
    coverage.detectChanges();
    for (const text of ['Heat', 'Missing', 'Unsupported range'])
      expect(coverage.nativeElement.textContent).toContain(text);
  });
  it('aborts obsolete selections and ignores late signals even if the transport does not cancel', async () => {
    const result = TestBed.runInInjectionContext(() => new ScopedQuery<string>());
    let resolve!: (value: string) => void;
    let signal!: AbortSignal;
    const slow = result.read((s) => {
      signal = s;
      return new Promise<string>((r) => (resolve = r));
    });
    await result.read(async () => 'LV-05');
    expect(signal.aborted).toBe(true);
    resolve('LV-07');
    expect(await slow).toBe(false);
    expect(result.data()).toBe('LV-05');
    const late = result.read(async () => 'private');
    store.end('expired');
    await late;
    expect(result.data()).toBeNull();
  });
  it('advances a cursor only after a successful scoped load, coalesces changes, marks drafts and catches up', async () => {
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
    const updatesService = TestBed.inject(PmUpdateService);
    const refetch = vi.fn().mockResolvedValueOnce(false).mockResolvedValue(true),
      clear = vi.fn();
    updatesService.subscribe({ topics: ['asset'], editing: () => event.object_id, refetch, clear });
    const first = http.expectOne(base + 'updates');
    expect(first.request.headers.get('X-Background-Refresh')).toBe('1');
    first.flush(updates);
    await settle();
    const poll = updatesService.poll();
    http
      .expectOne(base + 'updates?after=opaque')
      .flush({ ...updates, after: 'next', items: [event, event, { ...event, topic: 'other' }] });
    await poll;
    expect(refetch).toHaveBeenCalledWith([event], false);
    expect(updatesService.edited().has('target')).toBe(true);
    updatesService.acknowledge('target');
    expect(updatesService.edited().size).toBe(0);
    hidden.mockReturnValue(true);
    document.dispatchEvent(new Event('visibilitychange'));
    await updatesService.poll();
    http.expectNone((req) => req.url === base + 'updates');
    hidden.mockReturnValue(false);
    document.dispatchEvent(new Event('visibilitychange'));
    http.expectOne(base + 'updates?after=opaque').flush({ ...updates, reload: true, after: 'latest' });
    await settle();
    expect(refetch).toHaveBeenLastCalledWith([], true);
    const redirect = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    const next = updatesService.poll();
    http.expectOne(base + 'updates?after=latest').flush({ ...updates, run_id: 'changed' });
    await next;
    expect(clear).toHaveBeenCalled();
    expect(store.current()).toBeNull();
    expect(redirect).toHaveBeenCalledWith('/login', { replaceUrl: true });
  });
  it('does not poll for metadata-only users or send background reads that extend an idle session', async () => {
    store.end('anonymous');
    store.accept(session('pm.model.read'));
    TestBed.inject(PmUpdateService).subscribe({ topics: ['asset'], clear: vi.fn(), refetch: vi.fn() });
    http.expectNone((req) => req.url === base + 'updates');
  });
  it('polls every three seconds while visible and keeps the cursor across a transport failure', async () => {
    vi.useFakeTimers();
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
    const service = TestBed.inject(PmUpdateService);
    const touch = vi.spyOn(store, 'touch');
    service.subscribe({ topics: ['asset'], clear: vi.fn(), refetch: vi.fn() });
    http.expectOne(base + 'updates').flush(updates);
    await settle();
    vi.advanceTimersByTime(2999);
    http.expectNone((req) => req.url === base + 'updates');
    vi.advanceTimersByTime(1);
    http.expectOne(base + 'updates?after=opaque').error(new ProgressEvent('error'));
    await settle();
    const status = TestBed.inject(FeedService);
    expect(status.view()?.version).toBe(1);
    expect(status.problem()).toBeTruthy();
    vi.advanceTimersByTime(3000);
    http.expectOne(base + 'updates?after=opaque').flush({ ...updates, after: 'next' });
    await settle();
    expect(status.problem()).toBeNull();
    expect(touch).not.toHaveBeenCalled();
  });
  it('retains a filter draft on automatic updates, resets the cursor on search and cancels requests on route departure', async () => {
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
    const fixture = TestBed.createComponent(AssetListPageComponent);
    const component = fixture.componentInstance;
    const empty = {
      items: [],
      total: 0,
      next_cursor: null,
      groups: [],
      sites: [],
      equipment_types: [],
      data_origin: 'synthetic',
    };
    http.expectOne(base + 'updates').flush(updates);
    http.expectOne(base + 'assets').flush(empty);
    await settle();
    component.next('last');
    http.expectOne(base + 'assets?cursor=last').flush(empty);
    await settle();
    component.assets.filters.patchValue({ tag: 'LV-05', site: 'site', revision: '2' });
    const tick = component.updates.poll();
    http.expectOne(base + 'updates?after=opaque').flush({ ...updates, items: [event] });
    await settle();
    const query = http.expectOne(base + 'assets?cursor=last');
    expect(query.request.headers.get('X-Background-Refresh')).toBe('1');
    query.flush(empty);
    await tick;
    expect(component.assets.filters.controls.tag.value).toBe('LV-05');
    component.search();
    const selected = http.expectOne(base + 'assets?tag=LV-05&site=site&revision=2');
    fixture.destroy();
    expect(selected.cancelled).toBe(true);
  });
  it('warns at ten seconds only for running feeds and never shows whole-run controls to a partial planner', () => {
    const fixture = TestBed.createComponent(FeedControlComponent);
    const api = fixture.componentInstance.feed;
    const current = Date.now();
    api.accept({
      ...feed,
      state: 'running',
      last_contact: new Date(current).toISOString(),
      can_control: false,
      can_reset: false,
    });
    api.now.set(current + 9999);
    expect(api.lost()).toBe(false);
    api.now.set(current + 10000);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Feed not responding');
    expect(fixture.nativeElement.textContent).not.toContain('Pause at story steps');
    api.accept({ ...feed, version: 2 });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).not.toContain('Feed not responding');
  });
  it('prevents double submits, preserves the server value while pending and refreshes a conflict', async () => {
    const status = TestBed.inject(FeedService);
    status.accept(feed);
    const pending = status.command('speed', 4);
    await status.command('speed', 4);
    const speed = http.expectOne(base + 'feed/speed');
    expect(speed.request.headers.get('If-Match')).toBe('"1"');
    expect(speed.request.body).toEqual({ run_id: 'demo', expected_version: 1, speed: 4 });
    expect(status.view()?.speed).toBe(1);
    speed.flush(
      { code: 'VERSION_CONFLICT', title: 'Changed', data_origin: 'synthetic' },
      { status: 409, statusText: 'Conflict' },
    );
    await settle();
    http.expectOne(base + 'feed').flush({ ...feed, version: 2, speed: 2 });
    await pending;
    expect(status.commandError()?.code).toBe('VERSION_CONFLICT');
    expect(status.view()?.speed).toBe(2);
    status.accept(feed);
    expect(status.view()?.version).toBe(2);
  });
  it('keeps the old fixture on interrupted reset and uses the same key only for identical retries', async () => {
    const status = TestBed.inject(FeedService);
    status.accept({ ...feed, fixture: 'active' });
    const send = async () => {
      const pending = status.command('reset', 'candidate');
      const request = http.expectOne(base + 'feed/reset');
      request.error(new ProgressEvent('error'));
      await settle();
      http.expectOne(base + 'feed').flush({ ...feed, fixture: 'active' });
      await pending;
      return request.request.headers.get('Idempotency-Key');
    };
    const first = await send();
    expect(first).toBeTruthy();
    expect(await send()).toBe(first);
    expect(status.view()?.fixture).toBe('active');
    expect(status.commandError()).toBeTruthy();
    status.fail(new HttpErrorResponse({ status: 403 }));
    expect(status.view()).toBeNull();
  });
  it('blocks edits to referenced rows and retains authorized administrative input on a version change', async () => {
    store.end('anonymous');
    store.accept(session('pm.master.manage'));
    const fixture = TestBed.createComponent(MasterDataPageComponent);
    const row: Types['MasterRow'] = {
      id: 'site',
      version: 1,
      frozen: false,
      values: { name: 'Original' },
      data_origin: 'synthetic',
    };
    const page = {
      items: [row],
      total: 1,
      next_cursor: null,
      fields: [{ name: 'name', type: 'text', required: true, resource: null, choices: [] }],
    };
    http.expectOne(base + 'master/sites').flush(page);
    await settle();
    const editor = fixture.componentInstance;
    editor.open({ ...row, frozen: true });
    expect(editor.editing()).toBe(false);
    editor.open(row);
    editor.form.controls['name'].setValue('Draft');
    const refreshing = editor.refresh();
    http
      .expectOne(base + 'master/sites')
      .flush({ ...page, items: [{ ...row, version: 2, values: { name: 'Updated' } }] });
    await refreshing;
    fixture.detectChanges();
    expect(editor.conflict()).toBe(true);
    expect(fixture.nativeElement.textContent).toContain('Server Updated');
    expect(editor.form.controls['name'].value).toBe('Draft');
    editor.review(editor.current()!);
    expect(editor.conflict()).toBe(false);
    http.expectNone((req) => req.url.includes('updates') || req.url.includes('history'));
  });
});
