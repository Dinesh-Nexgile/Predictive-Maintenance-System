import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { MAT_DIALOG_DATA, MatDialog, MatDialogRef } from '@angular/material/dialog';
import { NEVER, of } from 'rxjs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { clientHeaders } from '../core/api';
import { SessionStore, Session, Types } from '../core/session';
import { ActivationDialogComponent, ModelPageComponent, VersionDetailComponent } from './models';
import { ModelExplanationComponent, rankImpacts } from './model-explanation';
import { ForecastPanelComponent, ForecastHistoryComponent } from './forecast-panel';
import { AnomalyTimelineComponent, markers } from './anomaly-timeline';
import { canPlan, UsagePlanDialogComponent, UsagePlanData } from './usage-plan';

const base = '/api/v1/pm/';
const at = '2026-03-01T00:30:00.000Z';
const later = '2026-03-01T08:30:00.000Z';
const origin = { data_origin: 'synthetic' } as const;
function session(...permissions: string[]): Session {
  const end = new Date(Date.now() + 3600000).toISOString();
  return {
    ...origin,
    user: {
      id: 'operator',
      username: 'operator',
      display_name: 'Operator',
      status: 'active',
      version: 1,
      must_change_password: false,
      assignments: [],
      ...origin,
    },
    permissions,
    csrf_token: 'token',
    expires_at: end,
    idle_expires_at: end,
    scopes: { 'pm.planning.manage': ['north'] },
  };
}
async function settle() {
  for (let i = 0; i < 12; i++) await Promise.resolve();
}
const record: Types['ForecastView'] = {
  ...origin,
  id: 'revision',
  component_id: 'c',
  version_no: 2,
  issued_at: at,
  revised_at: later,
  status: 'available',
  unavailable_reason: null,
  next_review_action: null,
  threshold_id: 'limit',
  threshold: 100,
  threshold_version: 3,
  direction: 'above',
  lead_time_days: 5,
  signal_id: 'channel',
  unit: 'bar',
  issued_usage: 20,
  consumed_usage: 8,
  remaining_early: 120,
  remaining_expected: 150,
  remaining_late: 180,
  early_date: '2026-03-08',
  expected_date: null,
  late_date: null,
  early_reason: null,
  expected_reason: 'plan_exhausted',
  late_reason: 'plan_exhausted',
  conservative_finish_at: null,
  act_by_date: '2026-03-03',
  first_overdue_act_by_date: '2026-03-02',
  overdue: true,
  observed_limit: false,
  timing_review: false,
  unconfirmed: true,
  formula_early: 112,
  formula_early_date: '2026-03-07',
  formula_act_by_date: '2026-03-02',
  is_incomplete: true,
  uncertainty: 'calibrated',
  q: 30,
  assumptions: '16 h/day',
  change_cause: 'usage',
  method: 'model',
  model_result_id: 'result',
  epoch: 1,
  revision: 1,
  evidence_ids: [1, 2],
  evidence_from: at,
  evidence_to: later,
};
const version: Types['ModelVersion'] = {
  ...origin,
  id: 'version',
  profile_id: 'profile',
  code: 'L01',
  revision: 1,
  version: 2,
  status: 'registered',
  qualified: true,
  health: 'verified',
  bundle: 'release',
  trained_at: at,
  counts: { train: 240, validation: 40, test: 80, healthy: 0 },
  metrics: { coverage: 0.82, mae: 4, unavailable: 0 },
  formula: { coverage: null, mae: 6 },
  calibration: { q: 2, n: 80 },
  limits: { maximum: 5 },
  failures: [],
  shared: { passed: true },
  thresholds: { known_cutoff: 0.98 },
  training: { gates: { coverage_low: { value: 0.82, target: 0.75, operator: '>=', passed: true } } },
};
const blocked: Types['ModelVersion'] = {
  ...version,
  id: 'blocked',
  code: 'L02',
  profile_id: 'second',
  qualified: false,
  health: 'blocked',
  failures: ['Insufficient crossing support'],
};
const active: Types['ModelVersion'] = {
  ...version,
  id: 'existing',
  version: 1,
  status: 'active',
  bundle: 'older',
};
const metadata: Types['ModelPage'] = {
  ...origin,
  active_digest: 'before',
  total: 3,
  next_cursor: null,
  items: [blocked, version, active],
};
const decision: Types['Decision'] = {
  ...origin,
  id: 'result',
  component_id: 'c',
  assessed_at: later,
  origin: 'classifier',
  method: 'formula',
  reason: 'unsupported regime',
  model_version_id: 'registered',
  problem_class: 'Unknown pattern',
  score: 0.75,
  novelty: 0.33,
  scores: { normal: 0.25 },
  decision: 'review',
  issued_at: at,
  issued_usage: 0,
  consumed: 3,
  hours: [1, 3, 7],
  q: null,
  formula: {
    level: 4,
    unit: 'bar',
    threshold: 8,
    direction: 'above',
    slopes: [0.1, 0.2, 0.3],
    usage: 23,
    hours: [1, 3, 7],
  },
  evidence_ids: [1, 3],
  inputs: { epoch: 2 },
  explanation: { streak: 1 },
  impacts: [
    { signal: 'T', unit: '°C', novelty: -0.5, score: 0.1, hours: null, reason: 'No eligible range' },
    { signal: 'P', unit: 'bar', novelty: 0.3, score: -0.4, hours: 0, reason: null },
    { signal: 'V', unit: 'mm/s', novelty: null, score: 0.1, hours: 2, reason: 'Invalid replacement' },
  ],
};

describe('Anomalies, operating plans and model metadata', () => {
  let http: HttpTestingController;
  let store: SessionStore;
  const close = vi.fn();
  let plans: ReturnType<typeof signal<Types['UsageView'][]>>;
  const existing: Types['UsageView'] = {
    ...origin,
    id: 'plan',
    asset_id: 'asset',
    version: 1,
    from_date: '2026-03-05',
    to_date: '2026-03-06',
    daily_usage: 6,
    is_reliable: true,
  };
  beforeEach(() => {
    plans = signal([existing]);
    const data: UsagePlanData = {
      assetId: 'asset',
      groupId: 'north',
      label: 'Asset',
      zone: 'Asia/Kolkata',
      plans,
      unavailable: signal(false),
      refresh: async () => true,
    };
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([clientHeaders])),
        provideHttpClientTesting(),
        { provide: MAT_DIALOG_DATA, useValue: data },
        { provide: MatDialogRef, useValue: { close, beforeClosed: () => NEVER } },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    store = TestBed.inject(SessionStore);
  });
  afterEach(() => {
    vi.restoreAllMocks();
    close.mockClear();
    http.verify({ ignoreCancelled: true });
  });
  it('keeps independent warning markers, deduplicates event replay and opens scoped observed time', () => {
    const event: Types['AnomalyEvent'] = {
      id: 'e',
      occurred_at: later,
      change: 'confirmation',
      severity: 'critical',
      deviation: 0.5,
      method: 'classifier',
      epoch: 1,
      signal_ids: ['s'],
      model_result_id: 'r',
    };
    const anomaly: Types['AnomalyView'] = {
      ...origin,
      id: 'id',
      asset_id: 'a',
      component_id: 'c',
      issue_group: 'heat',
      status: 'active',
      severity: 'critical',
      change_began_at: at,
      detected_at: later,
      deviation: 0.5,
      method: 'statistical',
      model_result_id: 'r',
      signal_ids: ['s'],
      history: [event, event, { ...event, id: 'e2', change: 'improvement', severity: 'watch' }],
    };
    expect(markers(anomaly).map((e) => e.label)).toEqual([
      'Change began',
      'First detection',
      'Confirmation',
      'Improvement',
    ]);
    expect(
      markers({ ...anomaly, history: [event, { ...event, id: 'e3', epoch: 2 }] }).map((e) => e.label),
    ).toContain('Service boundary recorded');
    const fixture = TestBed.createComponent(AnomalyTimelineComponent);
    fixture.componentRef.setInput('issue', anomaly);
    fixture.componentRef.setInput('channels', [{ id: 's', name: 'Heat', unit: '°C' }]);
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    for (const label of [
      'Statistical',
      'Classifier',
      'Change began',
      'First detection',
      'Heat (°C)',
      'Improvement',
    ])
      expect(text).toContain(label);
    const selected = vi.fn();
    fixture.componentInstance.inspect.subscribe(selected);
    fixture.nativeElement.querySelector('button').click();
    expect(selected).toHaveBeenCalledWith({
      from: '2026-02-28T23:30:00.000Z',
      to: '2026-03-01T01:30:00.000Z',
    });
  });
  it('preserves partial dates, consumed hours and original model issue time beside earlier formula constraints', () => {
    const fixture = TestBed.createComponent(ForecastPanelComponent);
    fixture.componentRef.setInput('record', record);
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    for (const label of [
      '120 h',
      '180 h',
      'Pooled radius 30 h',
      'Plan exhausted',
      '8 h',
      '2026-03-08',
      '2026-03-02',
      'Overdue',
      'Incomplete evidence',
      '06:00:00',
      '14:00:00',
      'Asia/Kolkata',
      'Earlier independent statistical constraint',
      'Trained model',
      '100 bar',
    ])
      expect(text).toContain(label);
    const selected = vi.fn();
    fixture.componentInstance.inspect.subscribe(selected);
    fixture.nativeElement.querySelector('button').click();
    expect(selected).toHaveBeenCalledWith({ from: at, to: later });
  });
  it('does not invent a breach for a zero lower bound or replace an unavailable prediction with zeros', () => {
    const fixture = TestBed.createComponent(ForecastPanelComponent);
    const render = (values: Partial<Types['ForecastView']>) => {
      fixture.componentRef.setInput('record', { ...record, ...values });
      fixture.detectChanges();
      return fixture.nativeElement.textContent;
    };
    expect(render({ remaining_early: 0 })).toContain('Timing review required');
    expect(render({ remaining_early: 0 })).not.toContain('Observed limit crossing');
    expect(
      render({ observed_limit: true, remaining_early: 0, remaining_late: 0, remaining_expected: 0 }),
    ).toContain('Immediate inspection');
    const unavailable = render({
      status: 'unavailable',
      remaining_early: null,
      remaining_expected: null,
      remaining_late: null,
      unavailable_reason: 'too_little_history',
      next_review_action: 'inspect',
    });
    expect(unavailable).toContain('Forecast Unavailable');
    expect(unavailable).toContain('Too little history');
    expect(unavailable).toContain('Inspect');
    expect(fixture.nativeElement.querySelector('.bounds')).toBeNull();
    expect(fixture.nativeElement.querySelector('app-life-gauge')).toBeNull();
  });
  it('renders remaining life against the issued estimate or a labeled late bound', () => {
    const fixture = TestBed.createComponent(ForecastPanelComponent);
    const life = (values: Partial<Types['ForecastView']> = {}) => {
      fixture.componentRef.setInput('record', { ...record, ...values });
      fixture.detectChanges();
      return fixture.nativeElement.querySelector('app-life-gauge');
    };
    expect(life().querySelector('.result-value').textContent.trim()).toBe('142 hours');
    expect(life().querySelector('.life-ring').textContent.trim()).toBe('94.7%');
    expect(life().textContent).toContain('150 h expected at issue');
    expect(life({ consumed_usage: null }).textContent).toContain('83.3%');
    expect(life({ consumed_usage: null }).textContent).toContain('late estimate (180 h)');
    expect(life({ consumed_usage: 180 }).querySelector('.life-ring').textContent.trim()).toBe('0%');
    expect(life({ remaining_expected: 0 }).querySelector('.life-ring')).toBeNull();
  });
  it('compares preserved versions with equal hours but different preparation deadlines', () => {
    const fixture = TestBed.createComponent(ForecastHistoryComponent);
    fixture.componentRef.setInput('items', [
      record,
      {
        ...record,
        id: 'prior',
        version_no: 1,
        early_date: '2026-03-16',
        late_date: '2026-03-24',
        act_by_date: '2026-03-11',
        assumptions: '8 h/day',
        change_cause: 'first',
      },
    ]);
    fixture.componentRef.setInput('channels', []);
    fixture.componentRef.setInput('total', 2);
    fixture.detectChanges();
    fixture.nativeElement.querySelector('button').click();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelectorAll('app-forecast-panel').length).toBe(2);
    const text = fixture.nativeElement.textContent;
    for (const label of ['8 h/day', '16 h/day', '2026-03-03', '2026-03-11', 'Usage'])
      expect(text).toContain(label);
    expect(text.match(/180 h/g)).toHaveLength(2);
  });
  it('limits usage controls to the planner grant for the displayed asset group', () => {
    store.accept(session('pm.asset.read', 'pm.planning.manage'));
    expect(canPlan(store, 'north')).toBe(true);
    expect(canPlan(store, 'south')).toBe(false);
    store.end('expired');
    expect(canPlan(store, 'north')).toBe(false);
  });
  it('rejects overlapping inclusive periods, out-of-range usage and reverse dates without a command', async () => {
    store.accept(session('pm.planning.manage'));
    const fixture = TestBed.createComponent(UsagePlanDialogComponent);
    const editor = fixture.componentInstance;
    editor.form.setValue({
      from_date: '2026-03-05',
      to_date: '2026-03-04',
      daily_usage: 25,
      reliability: 'yes',
    });
    await editor.save();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('End date must');
    expect(fixture.nativeElement.textContent).toContain('Use a number from 0 to 24');
    editor.form.patchValue({ to_date: '2026-03-05', daily_usage: 24 });
    await editor.save();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('period overlaps');
    expect(close).not.toHaveBeenCalled();
  });
  it('keeps an operating draft across a concurrent plan, displays field errors and accepts explicit zero hours', async () => {
    store.accept(session('pm.planning.manage'));
    const fixture = TestBed.createComponent(UsagePlanDialogComponent);
    const editor = fixture.componentInstance;
    const input = {
      from_date: '2026-03-09',
      to_date: '2026-03-10',
      daily_usage: 0,
      reliability: 'no',
    } as const;
    editor.form.setValue(input);
    plans.set([{ ...existing, version: 2 }]);
    await editor.save();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Another plan changed');
    expect(editor.form.getRawValue()).toEqual(input);
    editor.review();
    fixture.detectChanges();
    expect(document.activeElement).toBe(fixture.nativeElement.querySelector('[formControlName="from_date"]'));
    const post = editor.save();
    const first = http.expectOne(base + 'assets/asset/usage-plans');
    expect(first.request.headers.get('Idempotency-Key')).toBeTruthy();
    expect(first.request.body).toEqual({
      from_date: input.from_date,
      to_date: input.to_date,
      daily_usage: 0,
      is_reliable: false,
    });
    first.flush(
      {
        ...origin,
        title: 'Invalid',
        code: 'VALIDATION_FAILED',
        errors: [{ field: 'from_date', message: 'Overlap from server' }],
      },
      { status: 422, statusText: 'Invalid' },
    );
    await post;
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Overlap from server');
    expect(close).not.toHaveBeenCalled();
    editor.form.controls.from_date.setValue('2026-03-10');
    const retry = editor.save();
    const second = http.expectOne(base + 'assets/asset/usage-plans');
    expect(second.request.headers.get('Idempotency-Key')).not.toEqual(
      first.request.headers.get('Idempotency-Key'),
    );
    second.flush({ ...existing, ...second.request.body }, { status: 201, statusText: 'Created' });
    await retry;
    expect(close).toHaveBeenCalledOnce();
  });
  it('keeps detector, lifetime method and non-additive ranked effects independent', () => {
    expect(rankImpacts(decision.impacts, 'novelty')[0].signal).toBe('T');
    expect(rankImpacts(decision.impacts, 'score')[0].signal).toBe('P');
    expect(rankImpacts(decision.impacts, 'hours')[0].signal).toBe('V');
    const fixture = TestBed.createComponent(ModelExplanationComponent);
    fixture.componentRef.setInput('record', decision);
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    for (const value of [
      'Classifier',
      'Statistical forecast',
      'Unsupported regime',
      '0 h',
      '-0.5',
      '+0.3',
      'No eligible range',
      'Invalid replacement',
      'per operating hour',
      'cannot establish a cause',
    ])
      expect(text).toContain(value);
    fixture.componentRef.setInput('record', {
      ...decision,
      hours: null,
      problem_class: null,
      score: null,
      novelty: null,
      reason: 'missing bundle',
      impacts: [],
      scores: {},
    });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Missing bundle');
    expect(fixture.nativeElement.textContent).toContain('Signed effects unavailable');
    expect(fixture.nativeElement.textContent).not.toContain('0 / 0 / 0 h');
  });
  it('draws each detector on its own scale with the applicable recorded cutoff', () => {
    const fixture = TestBed.createComponent(ModelExplanationComponent);
    const render = (values: Partial<Types['Decision']>) => {
      fixture.componentRef.setInput('record', { ...decision, ...values });
      fixture.detectChanges();
      return [...fixture.nativeElement.querySelectorAll('app-detection-gauge')] as HTMLElement[];
    };
    const [novelty, classifier, statistical] = render({
      inputs: { policy: { novelty_cutoff: 0.35, known_cutoff: 0.7 } },
      novelty: 0.12,
      formula: { ...decision.formula, direction: 'below' },
    });
    expect(novelty.textContent).toContain('Threshold 0.35');
    expect(novelty.textContent).toContain('Within threshold');
    expect(novelty.querySelector('.dial-needle')?.getAttribute('style')).toContain('-68.4deg');
    expect(classifier.textContent).toContain('Threshold 0.7');
    expect(classifier.textContent).toContain('Above threshold');
    expect(statistical.textContent).toContain('Signal limit 8 bar');
    expect(statistical.textContent).toContain('Limit reached');
    expect(statistical.querySelector('.dial-arc')?.classList.contains('lower-limit')).toBe(true);
    const [legacyScore, normalScore] = render({
      inputs: { policy: { known_cutoff: 0.7 } },
      problem_class: 'normal',
    });
    expect(legacyScore.querySelector('.dial-limit')).toBeNull();
    expect(normalScore.querySelector('.dial-limit')).toBeNull();
  });
  it('compares method metrics and nested gates without changing missing predictions to zero', () => {
    const fixture = TestBed.createComponent(VersionDetailComponent);
    fixture.componentRef.setInput('version', blocked);
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    for (const item of [
      'Blocked',
      'Insufficient crossing support',
      'Unavailable predictions',
      'Unavailable',
      'Coverage low',
      'Passed',
      'Healthy',
      '0.82',
      '0.75',
    ])
      expect(text).toContain(item);
  });
  it('uses only metadata endpoints for read-only users and cancels obsolete version details', async () => {
    store.accept(session('pm.model.read'));
    const fixture = TestBed.createComponent(ModelPageComponent);
    http.expectOne(base + 'models?limit=200').flush(metadata);
    await settle();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelectorAll('input').length).toBe(0);
    const page = fixture.componentInstance;
    void page.inspect(blocked);
    const old = http.expectOne(base + 'models/blocked');
    const current = page.inspect(version);
    expect(old.cancelled).toBe(true);
    http.expectOne(base + 'models/version').flush(version);
    await current;
    expect(page.detail.data()).toEqual(version);
    expect(page.result.data()?.items[0].code).toBe('L01');
  });
  it('shows five model versions per page and keeps selections across pages and refreshes', async () => {
    store.accept(session('pm.model.read', 'pm.model.activate'));
    const fixture = TestBed.createComponent(ModelPageComponent);
    const items = Array.from({ length: 7 }, (_, i) => {
      const code = 'L0' + (i + 1);
      return { ...version, code, id: code, profile_id: code };
    });
    const catalog = { ...metadata, items, total: items.length };
    http.expectOne(base + 'models?limit=200').flush(catalog);
    await settle();
    fixture.detectChanges();
    const root: HTMLElement = fixture.nativeElement;
    const page = fixture.componentInstance;
    const buttons = root.querySelectorAll<HTMLButtonElement>('.revision-pagination button');
    const [previous, next] = buttons;
    const rows = () => root.querySelectorAll('tbody tr');
    const checkbox = () => root.querySelector<HTMLInputElement>('tbody input')!;

    expect(rows()).toHaveLength(5);
    expect(previous.disabled).toBe(true);
    checkbox().click();
    next.click();
    fixture.detectChanges();
    expect(rows()).toHaveLength(2);
    expect(rows()[0].textContent).toContain('L06');
    expect(next.disabled).toBe(true);
    checkbox().click();
    expect(page.chosen().map((row) => row.id)).toEqual(['L01', 'L06']);

    const refresh = page.refresh();
    http.expectOne(base + 'models?limit=200').flush(catalog);
    await refresh;
    fixture.detectChanges();
    expect(page.currentPage()).toBe(2);
    expect(checkbox().checked).toBe(true);
    previous.click();
    fixture.detectChanges();
    expect(rows()).toHaveLength(5);
    expect(checkbox().checked).toBe(true);
    next.click();

    const shrink = page.refresh();
    http.expectOne(base + 'models?limit=200').flush({ ...catalog, items: items.slice(0, 5), total: 5 });
    await shrink;
    fixture.detectChanges();
    expect(page.currentPage()).toBe(1);
    expect(rows()).toHaveLength(5);
    expect(root.querySelector('.revision-pagination')).toBeNull();
  });
  it('blocks failed or mixed releases, preserves drafts and requires a digest review after a conflict', async () => {
    store.accept(session('pm.model.read', 'pm.model.activate'));
    const fixture = TestBed.createComponent(ModelPageComponent);
    http.expectOne(base + 'models?limit=200').flush(metadata);
    await settle();
    fixture.detectChanges();
    const page = fixture.componentInstance;
    const toggle = { target: { checked: true } } as unknown as Event;
    page.choose(blocked, toggle);
    expect(page.checked().size).toBe(0);
    page.choose(version, toggle);
    expect(page.incompatible(active)).toBe(true);
    page.reason.setValue('Reviewed candidate');
    vi.spyOn(TestBed.inject(MatDialog), 'open').mockReturnValue({
      afterClosed: () => of(page.reason.value),
    } as MatDialogRef<ActivationDialogComponent>);
    const command = page.confirm();
    await settle();
    const sent = http.expectOne(base + 'models/version/activate');
    expect(sent.request.body).toEqual({
      version_ids: ['version'],
      reason: 'Reviewed candidate',
      expected_digest: 'before',
    });
    expect(sent.request.headers.get('X-CSRF-Token')).toBe('token');
    sent.flush(
      { ...origin, title: 'Targets missed', code: 'MODEL_TARGETS_MISSED' },
      { status: 409, statusText: 'Conflict' },
    );
    await settle();
    http.expectOne(base + 'models?limit=200').flush({ ...metadata, active_digest: 'other' });
    await command;
    expect(page.stale()).toBe(true);
    expect(page.problem()?.code).toBe('MODEL_TARGETS_MISSED');
    expect(page.reason.value).toBe('Reviewed candidate');
    expect(page.checked().has('version')).toBe(true);
    expect(page.active().get('profile')?.id).toBe(active.id);
    page.review();
    expect(page.stale()).toBe(false);
    const check = page.refresh(true);
    const request = http.expectOne(base + 'models?limit=200');
    expect(request.request.headers.get('X-Background-Refresh')).toBe('1');
    request.flush({ ...metadata, active_digest: 'newer' });
    await check;
    expect(page.stale()).toBe(true);
  });
});
