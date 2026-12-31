import { DecimalPipe } from '@angular/common';
import { Component, computed, inject, Injectable, input, signal } from '@angular/core';
import { ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';
import { MatSelectModule } from '@angular/material/select';
import { RouterLink } from '@angular/router';
import { ApiClient, Problem, ProblemHandler } from '../core/api';
import { GlyphComponent } from '../core/login-machine';
import { Types } from '../core/session';
import { PageRefreshDirective } from '../shared/page-refresh';
import {
  BasisLabelComponent,
  DurationPipe,
  FieldErrorComponent,
  LoadStateComponent,
  ProblemPanelComponent,
  SiteDatePipe,
} from '../shared/display';
import { ScopedQuery, words } from './assets';
import { around } from './forecast-service';
import { Completion, confirmPermission, findings, JobAssignmentComponent, JobDetail, JobTarget, PmJobService } from './job-service';
import { display, measure } from './model-metrics';
import {
  AlertTarget,
  ApprovalDialogComponent,
  PmRecommendationService,
} from './recommendations';
import {
  collect,
  EditStatusComponent,
  live,
  Queue,
  ReadOptions,
  required,
  WorkEditor,
  WorkPage,
  WorkStatusComponent,
} from './work';

type Alert = Types['Alert'];
type Detail = Types['AlertDetail'];
type RelatedJob = Pick<Types['Job'], 'id' | 'code' | 'status'>;
type Change = { change: string; occurred_at: string };
type AlertReading = {
  signal_id: string;
  code: string;
  unit: string;
  value: number | null;
  low: number | null;
  high: number | null;
  freshness: string;
  observed_at: string | null;
};
type AlertEvidence = {
  signals?: AlertReading[];
  formula?: { signal_id?: string | null };
  remaining_hours?: [number, number, number] | null;
};
const signalNames: Readonly<Record<string, string>> = {
  T: 'Temperature', P: 'Pressure', V: 'Vibration', D: 'Deviation index',
  H: 'Heat index', I: 'Current', Q: 'Inspection error', W: 'Wear index',
};
const manage = 'pm.alert.manage';
const approve = 'pm.action.approve';
const topics = ['alert', 'recommendation', 'job', 'action_decision', 'outcome'];
const repairLabels: Record<Types['RepairReview']['status'], string> = {
  ready_to_close: 'Verified · ready to close',
  awaiting_verification: 'Awaiting verification',
  follow_up: 'Follow-up required',
};

@Injectable({ providedIn: 'root' })
export class PmAlertService {
  private readonly api = inject(ApiClient);
  private readonly revisions = inject(PmRecommendationService);
  list(query: Record<string, string>, options: ReadOptions) {
    return this.api.get('/api/v1/pm/alerts', { query, ...options });
  }
  async detail(id: string, options: ReadOptions) {
    const detail = await this.api.get('/api/v1/pm/alerts/{id}', { id, ...options });
    if (detail.recommendations.length >= 50)
      detail.recommendations = await this.revisions.versions(id, options);
    return detail;
  }
  assign(id: string, body: Types['AssignAlert'], version: number, key: string) {
    return this.api.patch('/api/v1/pm/alerts/{id}', body, { id, version, key });
  }
  close(id: string, body: Types['CloseAlert'], version: number, key: string) {
    return this.api.post('/api/v1/pm/alerts/{id}/close', body, { id, version, key });
  }
  confirmRepair(id: string, body: Types['ConfirmRepair'], version: number) {
    return this.api.post('/api/v1/pm/alerts/{id}/confirm-repair', body, { id, version });
  }
}

@Component({
  selector: 'app-urgency-reason',
  imports: [BasisLabelComponent, SiteDatePipe],
  styles: [
    `
      .urgent {
        color: #862234;
        background: #ffeff1;
      }
      .high {
        color: #75460a;
        background: #fff1cc;
      }
      .medium {
        color: #174e6a;
        background: #e6f4fa;
      }
      .flag-text {
        color: #862234;
        font-weight: 600;
      }
    `,
  ],
  template: `
    @let row = alert(); @let reason = row.urgency_reasons;
    <span [class]="'tag ' + row.urgency">{{ words(row.urgency) }} · {{ row.urgency_score }}</span>
    @for (flag of row.flags; track flag) {
      <small class="flag-text">{{ words(flag) }}</small>
    }
    <details [open]="expanded()">
      <summary>Ranking reasons</summary>
      <p>Time {{ display(reason['T']) }} · {{ reason['time'] }}</p>
      <p>Availability {{ display(reason['A']) }} · {{ reason['availability'] }}</p>
      <p>Importance {{ display(reason['I']) }} · {{ reason['importance'] }}</p>
      <p><app-basis-label basis="projected" /> Uncertainty · {{ display(reason['uncertainty']) }}</p>
      <p>Evidence age · {{ measure(reason['age_hours'], 'h') }}</p>
      @if (row.first_overdue_act_by_date) {
        <p>First overdue · {{ row.first_overdue_act_by_date | siteDate }}</p>
      }
    </details>
  `,
})
export class UrgencyReasonComponent {
  readonly alert = input.required<Alert>();
  readonly expanded = input(false);
  readonly words = words;
  readonly display = display;
  readonly measure = measure;
}

@Component({
  selector: 'app-alert-worklist',
  imports: [
    PageRefreshDirective,
    ReactiveFormsModule,
    MatSelectModule,
    RouterLink,
    WorkStatusComponent,
    GlyphComponent,
    UrgencyReasonComponent,
    SiteDatePipe,
    BasisLabelComponent,
  ],
  providers: live,
  templateUrl: './alert-worklist.html',
  styleUrl: './alert-worklist.css',
})
export class AlertWorklistPageComponent extends Queue<Types['RankedAlert']> {
  private readonly service = inject(PmAlertService);
  readonly words = words;
  readonly repairLabels = repairLabels;
  readonly filters = this.formBuilder.group({ group: '', urgency: '', owner: '', state: '' });
  readonly priorities = ['urgent', 'high', 'medium', 'low'];
  readonly selections = [
    { key: 'owner', all: 'Anyone', options: ['me', 'unassigned'] },
    { key: 'state', all: 'All active', options: ['open', 'acknowledged', 'planned'] },
  ] as const;
  readonly expanded = signal(false);
  readonly otherTotal = signal<number | null>(null);
  private readonly selectedId = signal<string | null>(null);
  readonly selected = computed(() => {
    const rows = this.data()?.items;
    return rows?.find(row => row.id === this.selectedId()) ?? rows?.[0];
  });

  constructor() {
    super();
    this.expanded.set(this.hasExtraFilters(this.route.snapshot.queryParams));
    this.start(this.filters, topics, (query, options) => {
      // The other tab shares the applied filters, never this tab's cursor or active substate.
      const { cursor, state, ...shared } = query;
      if (!options.background) this.otherTotal.set(null);
      const other = { ...shared, ...(state === 'closed' ? {} : { state: 'closed' }), limit: '1' };
      void this.service.list(other, { ...options, background: true }).then(
        page => { if (!options.signal.aborted) this.otherTotal.set(page.total); },
        () => { if (!options.signal.aborted) this.otherTotal.set(null); },
      );
      return this.service.list(query, options);
    });
  }

  get closed() { return this.query['state'] === 'closed'; }

  hasExtraFilters(query: Record<string, string>) {
    return !!(query['group'] || query['owner'] || (query['state'] && query['state'] !== 'closed'));
  }

  switchTab(closed: boolean) {
    if (closed === this.closed) return;
    this.filters.controls.state.setValue(closed ? 'closed' : '');
    this.apply();
  }

  clearFilters() {
    this.filters.reset({ state: this.closed ? 'closed' : '' });
    this.apply();
  }

  select(id: string, preview: HTMLElement) {
    this.selectedId.set(id);
    if (preview.getBoundingClientRect().top > window.innerHeight - 180) {
      preview.focus();
    }
  }
}

@Component({
  selector: 'app-alert-assign',
  imports: [MatDialogModule, ReactiveFormsModule, EditStatusComponent, FieldErrorComponent],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>Manage alert · {{ data.alert().tag }}</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this">
          <p>
            Current state · {{ data.alert().state }} · {{ data.alert().owner_name || 'Unassigned' }} ·
            {{ data.alert().review_date || 'No review date' }} · {{ data.alert().next_action }}
          </p>
        </app-edit-status>
        <label
          >Alert owner<select formControlName="owner_user_id">
            <option value="">Unassigned</option>
            @for (person of data.alert().owners; track person.id) {
              <option [value]="person.id">{{ person.name }}</option>
            }
          </select></label
        ><app-field-error [control]="form.controls.owner_user_id" />
        <label>Review date<input type="date" formControlName="review_date" /></label
        ><app-field-error [control]="form.controls.review_date" />
        <label>Next action<textarea formControlName="next_action" maxlength="2000"></textarea></label
        ><app-field-error [control]="form.controls.next_action" />
        @if (data.alert().state === 'open') {
          <label><input type="checkbox" formControlName="acknowledge" /> Acknowledge alert</label>
        }
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button class="primary" [disabled]="blocked()">Save alert</button>
      </mat-dialog-actions>
    </form>
  `,
})
export class AlertAssignDialogComponent extends WorkEditor {
  readonly data = inject<AlertTarget>(MAT_DIALOG_DATA);
  private readonly service = inject(PmAlertService);
  readonly form = this.fb.group({
    owner_user_id: this.data.alert().owner_user_id ?? '',
    review_date: this.data.alert().review_date ?? '',
    next_action: [this.data.alert().next_action ?? '', Validators.pattern(/\S/)],
    acknowledge: false,
  });
  constructor() {
    super();
    this.track(this.data, this.form);
  }
  save() {
    const { owner_user_id, review_date, next_action, acknowledge } = this.form.getRawValue();
    const row = this.data.alert();
    const body: Types['AssignAlert'] = {
      owner_user_id: owner_user_id || null,
      review_date: review_date || null,
      next_action: next_action.trim() || null,
      ...(acknowledge && row.state === 'open' ? { state: 'acknowledged' } : {}),
    };
    void this.commit(body, (key) => this.service.assign(row.id, body, row.version, key));
  }
}

@Component({
  selector: 'app-alert-close',
  imports: [
    MatDialogModule,
    ReactiveFormsModule,
    EditStatusComponent,
    FieldErrorComponent,
    LoadStateComponent,
    SiteDatePipe,
  ],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>Close alert · {{ data.alert().tag }}</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this">
          <p>
            Current state · {{ data.alert().state }} · {{ data.alert().next_action }} ·
            {{ data.alert().urgency }}
          </p>
        </app-edit-status>
        <p>Closing this alert also resolves its anomaly.</p>
        <label
          >Closure reason<select required formControlName="reason" (change)="loadTargets()">
            <option value="">Choose a reason</option>
            @for (reason of reasons; track reason) {
              <option [value]="reason">{{ words(reason) }}</option>
            }
          </select></label
        ><app-field-error [control]="form.controls.reason" />
        @if (form.controls.reason.value === 'duplicate') {
          <app-load-state [state]="targets" />
          <label
            >Original alert<select formControlName="duplicate_of_id" required>
              <option value="">Choose another alert</option>
              @for (row of targets.data(); track row.id) {
                <option [value]="row.id">
                  {{ row.tag }} · {{ row.component_name }} · {{ row.first_identified_at | siteDate }} ·
                  {{ row.state }}
                </option>
              }
            </select></label
          ><app-field-error
            [control]="form.controls.duplicate_of_id"
            message="Choose a distinct original alert."
          />
          @if (targets.data()?.length === 0) {
            <p>No eligible original alerts in this group.</p>
          }
        }
        <label
          >Note{{ form.controls.reason.value === 'other' ? ' (required)' : ''
          }}<textarea formControlName="note" maxlength="2000"></textarea>
        </label>
        <app-field-error [control]="form.controls.note" message="Add an explanation." />
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button class="danger" [disabled]="blocked()">Confirm closure</button>
      </mat-dialog-actions>
    </form>
  `,
})
export class AlertCloseDialogComponent extends WorkEditor {
  readonly data = inject<AlertTarget>(MAT_DIALOG_DATA);
  private readonly service = inject(PmAlertService);
  readonly words = words;
  readonly reasons: Types['CloseAlert']['reason'][] = [
    'confirmed_resolution',
    'expected_behaviour',
    'duplicate',
    'other',
  ];
  readonly form = this.fb.group({
    reason: this.fb.control<Types['CloseAlert']['reason'] | ''>('', Validators.required),
    note: '',
    duplicate_of_id: '',
  });
  readonly targets = new ScopedQuery<Alert[]>();
  constructor() {
    super();
    this.track(this.data, this.form);
    this.loadTargets();
    this.owner.onDestroy(() => this.targets.clear());
  }
  loadTargets() {
    if (this.form.controls.reason.value !== 'duplicate') return;
    const row = this.data.alert();
    void this.targets.read(async (signal) => {
      const lists = await Promise.all(
        [{}, { state: 'closed' }].map((state) =>
          collect((query) =>
            this.service.list({ ...query, group: row.group, ...state } as Record<string, string>, {
              signal,
              background: false,
            }),
          ),
        ),
      );
      return lists.flat().filter((a) => a.id !== row.id && !a.duplicate_of_id);
    });
  }
  save() {
    const { reason, note, duplicate_of_id } = this.form.getRawValue();
    const { note: description, duplicate_of_id: duplicate } = this.form.controls;
    description.setValidators(reason === 'other' ? required : []);
    description.updateValueAndValidity();
    duplicate.setErrors(
      reason === 'duplicate' && !this.targets.data()?.some((row) => row.id === duplicate_of_id)
        ? { original: true }
        : null,
    );
    if (!this.valid() || !reason) return;
    const row = this.data.alert();
    const body = {
      reason,
      note: note.trim() || null,
      duplicate_of_id: reason === 'duplicate' ? duplicate_of_id : null,
    };
    void this.commit(body, (key) => this.service.close(row.id, body, row.version, key));
  }
}

@Component({
  selector: 'app-alert-detail',
  imports: [
    PageRefreshDirective,
    RouterLink,
    WorkStatusComponent,
    SiteDatePipe,
    DecimalPipe,
    DurationPipe,
    ProblemPanelComponent,
  ],
  providers: live,
  styleUrl: './alert-detail.css',
  template: `
    <header class="page-header alert-header">
      <div class="page-header-heading">
        <a routerLink="/pm/alerts" queryParamsHandling="preserve">‹ Back to alerts</a>
        <h1>{{ data()?.tag || 'Alert' }} · Alert details</h1>
      </div>
      <button type="button" appPageRefresh>Refresh</button>
    </header>
    <app-work-status [page]="this" />
    @if (data(); as row) {
      <section class="panel alert-panel" aria-labelledby="component-heading">
        <div class="line alert-panel-heading">
          <h2 id="component-heading">{{ row.component_name }}</h2>
          <div class="alert-badges">
            <span class="tag" [class]="row.urgency">{{ words(row.urgency) }} priority</span>
            <span class="tag">{{ words(row.state) }}</span>
          </div>
        </div>
        <div class="alert-summary">
          <div class="alert-fact">
            <h3>Detected change</h3>
            @if (reading(); as sample) {
              <p class="fact-value">{{ signalName(sample.code) }} {{ sample.direction }} expected range</p>
              <p class="fact-note">
                {{ sample.value | number: '1.0-2' }} {{ sample.unit }} observed ·
                {{ sample.low | number: '1.0-2' }}–{{ sample.high | number: '1.0-2' }} {{ sample.unit }} expected
              </p>
            } @else {
              <p class="fact-value">{{ row.anomaly_id ? 'Unusual operating readings' : 'Equipment condition needs review' }}</p>
            }
            @if (revision()?.failure_mode_id) {
              <p class="fact-note">Suspected issue · {{ revision()?.suspected_condition }}</p>
            }
          </div>
          <div class="alert-fact">
            <h3>Estimated remaining life</h3>
            @if (remaining(); as hours) {
              <p class="fact-value">{{ hours[1] | number: '1.0-1' }} operating hours</p>
              <p class="fact-note">Estimate range · {{ hours[0] | number: '1.0-1' }}–{{ hours[2] | number: '1.0-1' }} hours</p>
            } @else {
              <p class="fact-value">Estimate unavailable</p>
              <p class="fact-note">The last assessment did not provide a remaining-life estimate.</p>
            }
          </div>
          <div class="alert-fact">
            <h3>{{ row.state === 'closed' ? 'Closed on' : 'Act by' }}</h3>
            <p class="fact-value">
              @if (row.state === 'closed') {
                <time [attr.datetime]="row.closed_at">{{ row.closed_at | siteDate }}</time>
              } @else {
                {{ row.act_by_date ?? 'No date set' }}
              }
            </p>
            @if (row.flags.includes('act_by_passed')) {
              <p class="fact-note overdue">Action date has passed.</p>
            }
          </div>
        </div>
        <div class="line alert-links">
          <small>First detection · <time [attr.datetime]="row.first_identified_at">{{ row.first_identified_at | siteDate }}</time></small>
          <a [routerLink]="['/pm/assets', row.asset_id]" [queryParams]="readingParams()">Open equipment readings</a>
        </div>
      </section>

      <section class="panel alert-panel" aria-labelledby="work-heading">
        <div class="line alert-panel-heading">
          <h2 id="work-heading">Maintenance action</h2>
          @if (currentJob(); as linked) {
            <span class="tag" [class]="linked.status">{{ words(linked.status) }}</span>
          }
        </div>
        @if (currentJob(); as linked) {
          <div class="line maintenance-action">
            <div>
              @if (job(); as work) {
                <p class="fact-value">{{ work.action_name }}</p>
                <p class="fact-note">Technician · {{ work.technician_name || 'Unassigned' }}</p>
                <p class="fact-note">Estimated work time · {{ work.duration_min | minutes }}</p>
              } @else if (jobDetail.loading()) {
                <p class="fact-note" role="status">Loading job details…</p>
              } @else {
                <p class="fact-note">Open the job to view its details.</p>
              }
            </div>
            <div class="alert-badges">
              <a [routerLink]="['/pm/jobs', linked.id]">{{ linked.code }}</a>
              @if (assignable()) {
                <button class="primary" type="button" (click)="assignTechnician()">
                  {{ job()?.technician_user_id ? 'Change technician' : 'Assign technician' }}
                </button>
              }
            </div>
          </div>
        }
        @if (row.repair_review; as review) {
          <section class="technician-review" aria-labelledby="technician-report-heading">
            <div class="line">
              <h3 id="technician-report-heading">Technician report</h3>
              @if (row.state !== 'closed') { <span class="tag">{{ repairLabels[review.status] }}</span> }
            </div>
            @if (completion(); as report) {
              <p><strong>{{ findings[report.finding] }}</strong></p>
              <p>{{ report.work_performed }}</p>
            }
            @if (row.state !== 'closed') {
              <p class="fact-note">{{ review.explanation }}</p>
              <app-problem [problem]="closureProblem()" />
              @if (manageable()) {
                <div class="alert-badges report-actions">
                  @if (review.status === 'ready_to_close') {
                    <button class="primary" type="button" [disabled]="closing()" (click)="confirmRepair()">
                      {{ closing() ? 'Closing…' : 'Confirm closure' }}
                    </button>
                  } @else {
                    <button type="button" (click)="edit('close')">Close after manual review</button>
                    @if (review.status === 'awaiting_verification') {
                      <a routerLink="/pm/playback">Open Playback</a>
                    }
                  }
                </div>
              }
            }
          </section>
        }
        @if (approvable() && (!row.repair_review || row.repair_review.status === 'follow_up')) {
          <div class="line maintenance-action">
            <div>
              <p class="fact-value">{{ recommended()?.name || 'Review the recommendation' }}</p>
              <p class="fact-note">Approve the action to create a job, then choose a technician here.</p>
            </div>
            <button class="primary" type="button" (click)="edit('approve')">Review action</button>
          </div>
        } @else if (!currentJob()) {
          <p class="fact-note maintenance-action">
            {{ revision() && row.state !== 'closed' ? 'Awaiting approval.' : 'No maintenance job was created.' }}
          </p>
        }
        @if (currentJob()?.status === 'planned' && previousCompletion(); as earlier) {
          <p class="fact-note maintenance-action">A newer job is still planned. <a [routerLink]="['/pm/jobs', earlier.id]">View earlier technician report</a></p>
        }
      </section>

      <details class="panel alert-secondary">
        <summary>Alert activity and settings</summary>
        <div class="line alert-settings">
          <div>
            <p>Alert owner · {{ row.owner_name || 'Unassigned' }}</p>
            @if (row.review_date) { <p>Review date · {{ row.review_date | siteDate }}</p> }
            @if (row.state === 'closed' && row.closure_reason) {
              <p>{{ words(row.closure_reason) }}{{ row.closure_note ? ' · ' + row.closure_note : '' }}</p>
            }
          </div>
          @if (manageable()) {
            <div class="alert-badges">
              <button type="button" (click)="edit('assign')">Manage alert</button>
              @if (!row.repair_review) {
                <button class="danger" type="button" (click)="edit('close')">Close alert</button>
              }
              @if (approvable() && row.repair_review && row.repair_review.status !== 'follow_up') {
                <button type="button" (click)="edit('approve')">Review another action</button>
              }
            </div>
          }
        </div>
        @if (row.previous_alert_id || row.duplicate_of_id || otherJobs().length) {
          <div class="alert-badges">
            @if (row.previous_alert_id) {
              <a [routerLink]="['/pm/alerts', row.previous_alert_id]">Previous alert</a>
            }
            @if (row.duplicate_of_id) {
              <a [routerLink]="['/pm/alerts', row.duplicate_of_id]">Original alert</a>
            }
            @for (linked of otherJobs(); track linked.id) {
              <a [routerLink]="['/pm/jobs', linked.id]">{{ linked.code }} · {{ words(linked.status) }}</a>
            }
          </div>
        }
        @if (changes().length) {
          <details>
            <summary>Alert history</summary>
            <ul>
              @for (event of changes(); track $index) {
                <li>{{ words(event.change) }} · <time [attr.datetime]="event.occurred_at">{{ event.occurred_at | siteDate }}</time></li>
              }
            </ul>
          </details>
        }
      </details>
    }
  `,
})
export class AlertDetailPageComponent extends WorkPage<Detail> {
  readonly words = words;
  readonly findings = findings;
  readonly repairLabels = repairLabels;
  private readonly service = inject(PmAlertService);
  private readonly jobService = inject(PmJobService);
  private readonly errors = inject(ProblemHandler);
  private id = '';
  readonly closing = signal(false);
  readonly closureProblem = signal<Problem | null>(null);
  readonly jobDetail = new ScopedQuery<JobDetail>();
  readonly jobs = computed(() => (this.data()?.jobs ?? []) as unknown as RelatedJob[]);
  readonly currentJob = computed(() => this.jobs().find((job) => job.status !== 'completed') ?? this.jobs()[0]);
  readonly otherJobs = computed(() => this.jobs().filter((job) => job.id !== this.currentJob()?.id));
  readonly previousCompletion = computed(() => this.otherJobs().find((job) => job.status === 'completed'));
  readonly job = computed(() => {
    const job = this.jobDetail.data();
    return job?.id === this.currentJob()?.id ? job : null;
  });
  readonly completion = computed(() => {
    const records = this.job()?.completions as unknown as Completion[] | undefined;
    const review = this.data()?.repair_review;
    return records?.find((record) => record.id === review?.completion_id);
  });
  readonly changes = computed(() => (this.data()?.history ?? []) as unknown as Change[]);
  readonly revision = computed(() => this.data()?.recommendations[0]);
  readonly recommended = computed(() => {
    const revision = this.revision();
    return revision?.options.find((option) => option.id === revision.action_option_id);
  });
  private readonly evidence = computed(() => this.revision()?.what_changed as AlertEvidence | undefined);
  readonly remaining = computed(() => {
    const hours = this.evidence()?.remaining_hours;
    return hours?.length === 3 && hours.every((value) => Number.isFinite(value) && value >= 0) ? hours : null;
  });
  readonly reading = computed(() => {
    const evidence = this.evidence();
    const sample = evidence?.signals?.find((signal) => signal.signal_id === evidence.formula?.signal_id);
    if (!sample || sample.freshness !== 'current' || sample.value === null || sample.low === null || sample.high === null)
      return null;
    const direction = sample.value > sample.high ? 'above' : sample.value < sample.low ? 'below' : null;
    return direction ? { ...sample, direction } : null;
  });
  readonly readingParams = computed(() => {
    const row = this.data();
    if (!row) return {};
    const sample = this.reading();
    return {
      component: row.component_id,
      signal: sample?.signal_id,
      ...around(sample?.observed_at ?? row.first_identified_at),
    };
  });
  readonly manageable = computed(
    () => this.data()?.state !== 'closed' && this.can(manage, this.data()?.asset_group_id ?? ''),
  );
  readonly approvable = computed(
    () =>
      this.data()?.state !== 'closed' &&
      !!this.data()?.recommendations.length &&
      !this.jobs().some((job) => job.status !== 'completed') &&
      this.can(approve, this.data()?.asset_group_id ?? ''),
  );
  readonly assignable = computed(() => {
    const job = this.job();
    return !!job && this.data()?.state !== 'closed' && job.status === 'planned' &&
      this.currentJob()?.status === 'planned' && !this.jobDetail.problem() &&
      this.can(confirmPermission, job.asset_group_id);
  });
  constructor() {
    super();
    this.watch(
      topics,
      (opts) => this.service.detail(this.id, opts),
      (item) => item.topic !== 'alert' || item.object_id === this.id,
    );
    this.routeChanged(() => {
      this.id = this.route.snapshot.paramMap.get('id')!;
      this.jobDetail.clear();
      this.closureProblem.set(null);
    });
    this.owner.onDestroy(() => this.jobDetail.clear());
  }
  override async refresh(background = false) {
    const ok = await super.refresh(background);
    if (!ok) return false;
    const job = this.currentJob();
    if (this.jobDetail.data()?.id !== job?.id) this.jobDetail.clear();
    return job ? this.jobDetail.read((signal) => this.jobService.detail(job.id, { signal, background })) : true;
  }
  signalName(code: string) {
    return signalNames[code] ?? code;
  }
  async confirmRepair() {
    const row = this.data();
    const review = row?.repair_review;
    if (!row || review?.status !== 'ready_to_close' || !this.manageable() || this.closing()) return;
    this.closing.set(true);
    this.closureProblem.set(null);
    try {
      await this.service.confirmRepair(row.id, { job_id: review.job_id, completion_id: review.completion_id }, row.version);
      if (!this.owner.destroyed && this.id === row.id) this.notice.set('Alert closed.');
    } catch (error) {
      if (!this.owner.destroyed && this.id === row.id) this.closureProblem.set(this.errors.parse(error));
    } finally {
      if (!this.owner.destroyed && this.id === row.id) await this.refresh();
      this.closing.set(false);
    }
  }
  assignTechnician() {
    const job = this.job();
    if (!job || !this.assignable()) return;
    const data: JobTarget = {
      technicianOnly: true,
      permission: confirmPermission,
      draftId: 'alert-technician' + job.id,
      job: () => this.job() ?? job,
      version: () => this.job()?.version,
      available: () => this.job()?.id === job.id && this.assignable(),
      refresh: () => this.refresh(),
    };
    this.dialog
      .open<JobAssignmentComponent, JobTarget, JobDetail>(JobAssignmentComponent, { data, width: '32rem' })
      .afterClosed()
      .subscribe((saved) => {
        if (saved && !this.owner.destroyed && this.currentJob()?.id === saved.id) {
          this.jobDetail.clear();
          this.jobDetail.data.set(saved);
          this.notice.set(saved.technician_name ? 'Assigned to ' + saved.technician_name + '.' : 'Technician assignment cleared.');
          void this.refresh();
        }
      });
  }
  edit(kind: 'assign' | 'close' | 'approve') {
    const isApproval = kind === 'approve';
    const row = this.data();
    if (!row || !(isApproval ? this.approvable() : this.manageable())) return;
    const data: AlertTarget = {
      draftId: kind + row.id,
      permission: isApproval ? approve : manage,
      version: () => (isApproval ? this.data()?.recommendations[0]?.id : this.data()?.version),
      alert: () => this.data() ?? row,
      available: () => this.data()?.id === row.id && (isApproval ? this.approvable() : this.manageable()),
      refresh: () => this.refresh(),
    };
    const component =
      kind === 'assign'
        ? AlertAssignDialogComponent
        : kind === 'close'
          ? AlertCloseDialogComponent
          : ApprovalDialogComponent;
    this.dialog
      .open<WorkEditor, AlertTarget>(component, { data, width: '36rem' })
      .afterClosed()
      .subscribe((saved) => {
        if (saved && !this.owner.destroyed) {
          this.notice.set(
            isApproval ? 'Approved. Planned job ' + saved.code + ' created.' : kind === 'close' ? 'Alert closed.' : 'Alert updated.',
          );
          void this.refresh();
        }
      });
  }
}
