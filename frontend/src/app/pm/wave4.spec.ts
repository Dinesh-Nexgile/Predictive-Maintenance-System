import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog';
import { NEVER } from 'rxjs';
import { provideRouter } from '@angular/router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { clientHeaders, HealthStore } from '../core/api';
import { Session, SessionStore, Types } from '../core/session';
import { AlertCloseDialogComponent, UrgencyReasonComponent } from './alerts';
import { CompletionFormComponent, costLines } from './completion';
import { JobDetail } from './job-service';
import { JobDetailPageComponent, BeforeAfterChartComponent } from './jobs';
import { ApprovalDialogComponent } from './recommendations';
import { PlanningInputDialogComponent } from './planning-inputs';
import { BookingDialogComponent, WindowComparisonComponent } from './windows';
import { siteInput, toInstant } from './work';
import { Candidate } from './schedule-service';

const api = '/api/v1/pm/';
const at = '2026-06-11T02:30:00.000Z',
  end = '2026-06-11T05:30:00.000Z';
const revision = (id: string) => ({
  id,
  action_option_id: 'repair',
  version_no: id === 'old' ? 1 : 2,
  what_changed: { signals: [], alternatives: [], conflicts: [] },
  options: [
    { id: 'repair', name: 'Repair', parts: {}, skills: {} },
    { id: 'inspect', name: 'Inspect', parts: {}, skills: {} },
  ],
  evidence_gaps: [],
  created_at: at,
  suspected_condition: id === 'old' ? 'Unclassified' : 'Wear',
});
function asSession(): Session {
  const permissions = [
    'pm.asset.read',
    'pm.job.execute',
    'pm.alert.manage',
    'pm.action.approve',
    'pm.schedule.confirm',
    'pm.planning.manage',
  ];
  const deadline = new Date(Date.now() + 3600000).toISOString();
  return {
    user: { id: 'me' },
    csrf_token: 'csrf',
    permissions,
    idle_expires_at: deadline,
    expires_at: deadline,
    scopes: Object.fromEntries(permissions.map((p) => [p, ['north']])),
  } as unknown as Session;
}

describe('Operational work', () => {
  let http: HttpTestingController;
  const draft = {
    version: signal(1),
    permission: 'pm.job.execute',
    draftId: 'edit',
    available: signal(true),
    refresh: vi.fn(async () => true),
  };
  const close = vi.fn();
  let input: Record<string, unknown>;
  const job = signal({} as JobDetail);
  const row = signal({} as Types['AlertDetail']);
  beforeEach(() => {
    close.mockClear();
    draft.version.set(1);
    draft.available.set(true);
    job.set({
      id: 'job',
      asset_group_id: 'north',
      technician_user_id: 'me',
      status: 'in_progress',
      version: 1,
      profile: 'L01',
      action_kind: 'corrective',
      started_at: at,
      completions: [],
      alert: { state: 'planned' },
    } as unknown as JobDetail);
    row.set({
      id: 'alert',
      tag: 'Unit',
      state: 'open',
      version: 1,
      owners: [{ id: 'me', name: 'Me' }],
      owner_user_id: 'me',
      recommendations: [revision('old')],
    } as unknown as Types['AlertDetail']);
    input = { ...draft, job, alert: row };
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(withInterceptors([clientHeaders])),
        provideHttpClientTesting(),
        { provide: MAT_DIALOG_DATA, useValue: input },
        { provide: MatDialogRef, useValue: { beforeClosed: () => NEVER, close } },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    TestBed.inject(SessionStore).accept(asSession());
    TestBed.inject(HealthStore).status.set({ synthetic_at: end } as Types['Health']);
  });
  afterEach(() => http.verify());
  it('renders server rank, missing capacity, and flags without recalculating score', () => {
    const fixture = TestBed.createComponent(UrgencyReasonComponent);
    fixture.componentRef.setInput('alert', {
      urgency: 'high',
      urgency_score: 14,
      flags: ['review_passed', 'level_rose'],
      urgency_reasons: { T: 2, A: null, I: 2, availability: 'No minimum supplied' },
    });
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent;
    for (const expected of [
      'High · 14',
      'Review passed',
      'Level rose',
      'No minimum supplied',
      'Availability Unavailable',
    ])
      expect(text).toContain(expected);
  });
  it('rejects whitespace and self-duplicates before closing an alert', () => {
    const fixture = TestBed.createComponent(AlertCloseDialogComponent);
    fixture.detectChanges();
    const editor = fixture.componentInstance;
    editor.form.patchValue({ reason: 'other', note: '   ' });
    editor.save();
    expect(editor.form.controls.note.invalid).toBe(true);
    editor.form.patchValue({ reason: 'duplicate', duplicate_of_id: 'alert' });
    editor.targets.data.set([]);
    editor.save();
    expect(editor.form.controls.duplicate_of_id.invalid).toBe(true);
    editor.form.patchValue({ reason: 'other', note: 'Reviewed locally' });
    editor.save();
    const req = http.expectOne(api + 'alerts/alert/close');
    expect(req.request.headers.get('If-Match')).toBe('"1"');
    expect(req.request.body.note).toBe('Reviewed locally');
    req.flush(row());
  });
  it('requires a fresh choice and override reason on a newer revision', () => {
    input['version'] = () => row().recommendations[0].id;
    input['permission'] = 'pm.action.approve';
    const fixture = TestBed.createComponent(ApprovalDialogComponent);
    fixture.detectChanges();
    const editor = fixture.componentInstance;
    editor.form.patchValue({ action_option_id: 'inspect', reason: '  ' });
    editor.save();
    expect(editor.form.controls.reason.invalid).toBe(true);
    editor.form.patchValue({ reason: 'Need more readings' });
    row.set({
      ...row(),
      recommendations: [revision('new'), revision('old')] as unknown as Types['Recommendation'][],
    });
    editor.save();
    fixture.detectChanges();
    expect(editor.blocked()).toBe(true);
    expect(fixture.nativeElement.textContent).toContain('Compare the reviewed');
    editor.review();
    expect(editor.form.controls.action_option_id.value).toBe('');
    expect(editor.form.controls.reason.value).toBe('Need more readings');
    editor.form.patchValue({ action_option_id: 'inspect' });
    editor.save();
    const req = http.expectOne(api + 'recommendations/new/decisions');
    expect(req.request.body.reason).toBe('Need more readings');
    req.flush({ code: 'job' });
  });
  it('does not let another technician or a scope in another group execute the job', () => {
    const fixture = TestBed.createComponent(JobDetailPageComponent);
    const screen = fixture.componentInstance;
    screen.data.set(job());
    expect(screen.allowed('complete')).toBe(true);
    screen.data.set({ ...job(), technician_user_id: 'other' });
    expect(screen.allowed('complete')).toBe(false);
    screen.data.set({ ...job(), asset_group_id: 'south' });
    expect(screen.allowed('complete')).toBe(false);
    http.match(() => true).forEach((r) => r.flush({}, { status: 503, statusText: 'Offline' }));
  });
  it('retains edits and blocks duplicate completion on loss of assignment', async () => {
    const fixture = TestBed.createComponent(CompletionFormComponent);
    fixture.detectChanges();
    const editor = fixture.componentInstance;
    editor.form.patchValue({ finding: 'suspected_confirmed', work_performed: '  ' });
    editor.save();
    expect(editor.form.invalid).toBe(true);
    editor.form.patchValue({ work_performed: 'Replaced', manual_end: true, finish_time: siteInput(at) });
    editor.save();
    expect(editor.c.finish_time.invalid).toBe(true);
    editor.c.finish_time.setValue(siteInput(end));
    editor.save();
    editor.save();
    editor.save();
    const req = http.expectOne(api + 'jobs/job/complete');
    expect(req.request.body.costs).toEqual([]);
    expect(req.request.body.downtime_end_at).toEqual(end);
    req.flush(
      { code: 'NOT_ASSIGNED', title: 'Lost assignment', data_origin: 'synthetic' },
      { status: 403, statusText: 'Denied' },
    );
    await fixture.whenStable();
    expect(editor.form.controls.work_performed.value).toBe('Replaced');
    expect(editor.blocked()).toBe(true);
    expect(TestBed.inject(SessionStore).user()?.id).toBe('me');
  });
  it.each(['M03', 'M04', 'A04', 'N05', 'L01'])('sends only applicable %s check evidence', (profile) => {
    job.set({ ...job(), profile });
    input['subsystem'] = () => ({ event_id: 'recorded', observed_at: end, check_id: 'self-test' });
    const fixture = TestBed.createComponent(CompletionFormComponent);
    const editor = fixture.componentInstance;
    editor.form.patchValue({
      include: true,
      finding: 'suspected_confirmed',
      work_performed: 'Check',
      pre_deviation: 12,
      post_deviation: 2,
      reference: 'test',
      inspector: 'inspector',
      sample_id: 'sample',
      measured_Q: 4,
      disposition: 'accepted',
      result: 'passed',
    });
    fixture.detectChanges();
    editor.save();
    const proof = http.expectOne(api + 'jobs/job/complete');
    expect(proof.request.body.downtime_end_at).toBeUndefined();
    const data = proof.request.body.check_evidence;
    expect(data.profile).toBe(profile === 'L01' ? 'general' : profile);
    if (profile === 'M03') expect(data.post_deviation).toBe(2);
    else expect(data.post_deviation).toBeUndefined();
    if (profile === 'M04') expect(data.measured_Q).toBe(4);
    if (profile === 'A04' || profile === 'N05') expect(data.subsystem_event_id).toBe('recorded');
    proof.flush({});
  });
  it('preserves work, actual interval and action when appending corrections', () => {
    job.set({
      ...job(),
      status: 'completed',
      completions: [
        {
          id: 'before',
          work_performed: 'Inspected',
          finding: 'no_issue_found',
          action_kind: 'inspection',
          downtime_end_at: end,
        },
      ],
    });
    const fixture = TestBed.createComponent(CompletionFormComponent);
    fixture.detectChanges();
    const editor = fixture.componentInstance;
    editor.save();
    expect(editor.c.correction_reason.invalid).toBe(true);
    editor.c.correction_reason.setValue('New check');
    editor.save();
    editor.save();
    const req = http.expectOne(api + 'jobs/job/completion-corrections');
    expect(req.request.body).toMatchObject({
      action_kind: 'inspection',
      supersedes_id: 'before',
      work_performed: 'Inspected',
      downtime_start_at: at,
      downtime_end_at: end,
    });
    expect(req.request.body.costs).toBeUndefined();
    req.flush({});
  });
  it('distinguishes missing cost, zero, minutes and shared lines', () => {
    expect(costLines({ labour: '', labour_min: '15', parts: '15.75', other: '0' }, 'stop')).toEqual([
      { kind: 'labour', currency: 'INR', shared_stop_id: 'stop', labour_min: 15, amount_minor: null },
      { kind: 'parts', currency: 'INR', shared_stop_id: 'stop', labour_min: null, amount_minor: 1575 },
      { kind: 'other', currency: 'INR', shared_stop_id: 'stop', labour_min: null, amount_minor: 0 },
    ]);
    expect(toInstant(siteInput(at))).toBe(at);
  });
  it('includes numerical equivalents to bars and explicit missing evidence', () => {
    const fixture = TestBed.createComponent(BeforeAfterChartComponent);
    fixture.componentRef.setInput('basis', {
      before: [{ code: 'V', unit: 'mm/s', value: 9, observed_at: at }],
      after: [],
    });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('9 mm/s');
    expect(fixture.nativeElement.textContent).toContain('No comparable readings');
  });
  const candidate = {
    id: 'window',
    source: 'window',
    start_at: at,
    end_at: end,
    status: 'pass',
    can_book: true,
    conflicts: [],
    unconfirmed: [],
    checks: [],
  } as unknown as Candidate;
  it('prevents missing resources and unconfirmed checks from becoming bookings', () => {
    const fixture = TestBed.createComponent(WindowComparisonComponent);
    fixture.componentRef.setInput('canConfirm', true);
    fixture.componentRef.setInput('evaluation', {
      result: 'recommended',
      selected_id: 'window',
      candidates: [
        candidate,
        { ...candidate, id: 'none', can_book: false, status: 'unconfirmed', unconfirmed: ['Supply missing'] },
        {
          ...candidate,
          id: 'blocked',
          can_book: false,
          status: 'conflict',
          conflicts: ['Crew insufficient'],
        },
      ],
    });
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelectorAll('button')).toHaveLength(1);
    expect(fixture.nativeElement.textContent).toContain('Crew insufficient');
  });
  it('keeps the selected interval unavailable after a reservation conflict', async () => {
    Object.assign(input, {
      job: job(),
      candidate: { ...candidate, exception_allowed: true },
      evaluation: { id: 'review' },
      permission: 'pm.schedule.confirm',
    });
    const fixture = TestBed.createComponent(BookingDialogComponent);
    fixture.detectChanges();
    const editor = fixture.componentInstance;
    editor.save();
    expect(editor.form.invalid).toBe(true);
    editor.form.controls.exception_reason.setValue('Move approved commitment');
    editor.save();
    const req = http.expectOne(api + 'jobs/job/booking');
    expect(req.request.body.candidate_id).toBe(candidate.id);
    req.flush(
      { code: 'INSUFFICIENT_STOCK', title: 'Last kit taken', data_origin: 'synthetic' },
      { status: 409, statusText: 'Conflict' },
    );
    await fixture.whenStable();
    expect(editor.blocked()).toBe(true);
    expect(editor.form.controls.exception_reason.value).toBe('Move approved commitment');
  });
  it('rejects an invalid interval before sending a versioned planning edit', () => {
    const original = { id: 'window', asset_id: 'unit', version: 3, start_at: at, end_at: end };
    Object.assign(input, {
      kind: 'windows',
      row: () => original,
      assets: [],
      version: () => 3,
      permission: 'pm.planning.manage',
    });
    const fixture = TestBed.createComponent(PlanningInputDialogComponent);
    fixture.detectChanges();
    const editor = fixture.componentInstance;
    editor.form.patchValue({ end_at: siteInput(at), note: 'Inspection' });
    editor.save();
    expect(editor.c.end_at.invalid).toBe(true);
    editor.c.end_at.setValue(siteInput(end));
    editor.save();
    const req = http.expectOne(api + 'planning/windows');
    expect(req.request.headers.get('If-Match')).toBe('"3"');
    expect(req.request.body).toEqual({ id: 'window', start_at: at, end_at: end, note: 'Inspection' });
    req.flush(original);
  });
});
