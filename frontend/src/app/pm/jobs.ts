import { PageRefreshDirective } from '../shared/page-refresh';
import { RecordLabelPipe } from '../shared/record-label';
import { Component, computed, inject, input, viewChild } from '@angular/core';
import { ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';
import { RouterLink } from '@angular/router';
import { HealthStore } from '../core/api';
import { Types } from '../core/session';
import {
  BasisLabelComponent,
  DataTableComponent,
  DurationPipe,
  FieldErrorComponent,
  MoneyPipe,
  QuantityPipe,
  SiteDatePipe,
} from '../shared/display';
import { words } from './assets';
import { CompletionFormComponent } from './completion';
import { FeedService } from './feed';
import { LiveAssignmentsComponent } from './live-assignments';
import {
  Completion,
  confirmPermission,
  executePermission,
  findings,
  Job,
  JobAssignmentComponent,
  JobDetail,
  JobTarget,
  Outcome,
  PmJobService,
} from './job-service';
import { RecommendationPanelComponent } from './recommendations';
import { hasSubsystem, SubsystemComponent } from './subsystem';
import {
  EditStatusComponent,
  live,
  Queue,
  required,
  siteInput,
  siteTime,
  toInstant,
  WorkEditor,
  WorkPage,
  WorkStatusComponent,
} from './work';

const topics = ['job', 'outcome', 'action_decision', 'alert', 'booking', 'job_completion'];
type Command = 'start' | 'complete' | 'override' | 'assign';
interface Decision {
  decided_at: string;
  reason: string | null;
  snapshot: { recommendation: Types['Recommendation'] };
}

@Component({
  selector: 'app-outcome-badge',
  template: `
    <span
      class="tag"
      [class.warning]="status() === 'awaiting_evidence'"
      [class.problem]="status() === 'follow_up_required'"
      >{{ words(status() || 'not_assessed') }}</span
    >
  `,
})
export class OutcomeBadgeComponent {
  readonly status = input.required<Job['outcome']>();
  readonly words = words;
}

@Component({
  selector: 'app-before-after',
  imports: [QuantityPipe, SiteDatePipe, BasisLabelComponent],
  styles: [
    `
      .bar {
        display: block;
        background: var(--teal);
        height: 0.5rem;
        border-radius: 0.3rem;
        margin: 0.3rem 0 0.6rem;
      }
      .before {
        background: var(--slate);
      }
      .work-item {
        padding: 0.75rem;
      }
    `,
  ],
  template: `
    <h3>Before and after · <app-basis-label basis="recorded" /></h3>
    <div class="pm-fields">
      @for (series of readings(); track series.code) {
        <div class="work-item">
          <h3>{{ series.code }} · {{ series.unit }}</h3>
          @for (item of series.points; track $index) {
            {{ item.label }} · {{ item.value | quantity: series.unit }}
            <small><time [attr.datetime]="item.observed_at">{{ item.observed_at | siteDate }}</time></small>
            <span
              aria-hidden="true"
              class="bar"
              [class.before]="item.label === 'Before'"
              [style.width.%]="item.width"
            ></span>
          }
          @if (!basis().after.length) {
            <p>No comparable readings after work.</p>
          }
        </div>
      } @empty {
        <p>No comparable readings recorded.</p>
      }
    </div>
  `,
})
export class BeforeAfterChartComponent {
  readonly basis = input.required<Outcome['basis']>();
  readonly readings = computed(() => {
    const basis = this.basis();
    const points = [
      ...(basis.before ?? []).map((row) => ({ ...row, label: 'Before' })),
      ...(basis.after ?? []).flatMap((sample) =>
        sample.signals.map((row) => ({ ...row, label: 'After', observed_at: sample.observed_at })),
      ),
    ];
    return [...new Set(points.map((row) => row.code))].map((code) => {
      const rows = points.filter((row) => row.code === code);
      const peak = Math.max(...rows.map((r) => Math.abs(r.value))) || 1;
      return {
        code,
        unit: rows[0].unit,
        points: rows.map((r) => ({ ...r, width: (100 * Math.abs(r.value)) / peak })),
      };
    });
  });
}

@Component({
  selector: 'app-my-jobs',
  imports: [PageRefreshDirective, RouterLink, ReactiveFormsModule, DataTableComponent, WorkStatusComponent, OutcomeBadgeComponent, LiveAssignmentsComponent],
  providers: live,
  template: `
    <header class="page-header">
      <h1>My jobs</h1>
      <div class="page-header-actions">
        <a class="secondary" routerLink="/pm/live" [queryParams]="{view:'jobs'}">Live jobs</a>
        <button type="button" appPageRefresh>Refresh</button>
      </div>
    </header>
    @if (showLiveAssignments()) {
      <app-live-assignments />
    }
    <form class="panel" [formGroup]="filters" (ngSubmit)="apply()">
      <h2>{{ showLiveAssignments() ? 'Recorded work assignments' : 'Work assignments' }}</h2>
      <div class="pm-fields">
        <label
          >Technician<select formControlName="assigned">
            <option value="me">Assigned to me</option>
            <option value="all">All visible jobs</option>
          </select></label
        >
        <label>Group code<input formControlName="group" maxlength="120" /></label>
        <label
          >Status<select formControlName="status">
            <option value="">Any status</option>
            @for (value of ['planned', 'in_progress', 'completed']; track value) {
              <option [value]="value">{{ words(value) }}</option>
            }
          </select></label
        >
      </div>
      <div class="actions"><button type="submit" class="primary">Apply filters</button></div>
    </form>
    <app-work-status [page]="this" />
    @if (data(); as list) {
      <section class="panel">
        <h2>{{ list.total }} {{ showLiveAssignments() ? 'recorded jobs' : 'jobs' }}</h2>
        @if (list.items.length) {
          <app-data-table label="Work orders"
            ><table class="pm-table">
              <thead>
                <tr>
                  <th>Job</th>
                  <th>Action</th>
                  <th>Owner</th>
                  <th>Technician</th>
                  <th>Status</th>
                  <th>Outcome</th>
                </tr>
              </thead>
              <tbody>
                @for (job of list.items; track job.id) {
                  <tr [class.pm-changed]="updates.changed().has(job.id)">
                    <td>
                      <a [routerLink]="['/pm/jobs', job.id]" queryParamsHandling="preserve">{{ job.code }}</a
                      ><small>{{ job.tag }} · {{ job.component_name }}</small>
                    </td>
                    <td>{{ job.action_name }}</td>
                    <td>{{ job.owner_name }}</td>
                    <td>{{ job.technician_name || 'Unassigned' }}</td>
                    <td>{{ words(job.status) }}</td>
                    <td><app-outcome-badge [status]="job.outcome" /></td>
                  </tr>
                }
              </tbody></table
          ></app-data-table>
        } @else {
          <p>No jobs match this assignment and status.</p>
        }
        <div class="actions">
          @if (query['cursor']) {
            <button (click)="apply()">First page</button>
          }
          @if (list.next_cursor) {
            <button (click)="apply(list.next_cursor)">Next jobs</button>
          }
        </div>
      </section>
    }
  `,
})
export class MyJobsPageComponent extends Queue<Job> {
  private readonly service = inject(PmJobService);
  protected readonly showLiveAssignments = computed(() =>
    this.session.user()?.username === 'pm_technician' && this.session.can(executePermission),
  );
  readonly words = words;
  readonly filters = this.formBuilder.group({
    assigned: this.session.can(executePermission) ? 'me' : 'all',
    status: '',
    group: '',
  });
  constructor() {
    super();
    this.start(this.filters, topics, (query, opts) => {
      const request = { ...query };
      if (request.assigned === 'all') delete request.assigned;
      return this.service.list(request, opts);
    });
  }
}

@Component({
  selector: 'app-job-command',
  imports: [MatDialogModule, ReactiveFormsModule, FieldErrorComponent, EditStatusComponent],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>{{ action }} · {{ job.code }}</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this">
          <p>
            Current state · {{ data.job().status }} · {{ data.job().outcome || 'Not assessed' }} · Technician
            {{ data.job().technician_name || 'Unassigned' }}
          </p>
        </app-edit-status>
        <p>{{ job.tag }} · {{ job.action_name }}</p>
        @if (job.status === 'planned') {
          <label
            >Effective start · Asia/Kolkata<input
              type="datetime-local"
              step="1"
              required
              formControlName="started_at"
          /></label>
          <app-field-error
            [control]="form.controls.started_at"
            message="Choose a time between approval and synthetic now."
          />
        } @else {
          <label
            >Override outcome<select required formControlName="status">
              <option value="">Select outcome</option>
              <option value="resolved">Resolved</option>
              <option value="awaiting_evidence">Awaiting evidence</option>
              <option value="follow_up_required">Follow-up required</option>
            </select></label
          ><app-field-error [control]="form.controls.status" />
          <label>Reason<textarea formControlName="reason" required maxlength="2000"></textarea></label
          ><app-field-error [control]="form.controls.reason" />
        }
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" mat-dialog-close [disabled]="busy()">Cancel</button>
        <button class="primary" [disabled]="blocked()">Confirm {{ action.toLowerCase() }}</button>
      </mat-dialog-actions>
    </form>
  `,
})
class JobCommandComponent extends WorkEditor {
  readonly data = inject<JobTarget>(MAT_DIALOG_DATA);
  readonly job = this.data.job();
  readonly action = this.job.status === 'planned'
    ? this.data.playback ? 'Accept repair' : 'Start job'
    : 'Override outcome';
  private readonly service = inject(PmJobService);
  private readonly health = inject(HealthStore);
  readonly form = this.fb.group({
    started_at: [
      siteInput(this.health.status()?.synthetic_at),
      this.job.status === 'planned' ? [Validators.required, siteTime] : [],
    ],
    status: this.fb.control<NonNullable<Job['outcome']> | ''>(
      '',
      this.job.status === 'completed' ? Validators.required : [],
    ),
    reason: ['', this.job.status === 'completed' ? required : []],
  });
  constructor() {
    super();
    this.track(this.data, this.form);
  }
  save() {
    if (!this.valid()) return;
    const { started_at, status, reason } = this.form.getRawValue();
    if (this.job.status === 'planned') {
      const body = { started_at: toInstant(started_at) };
      const now = this.health.status()?.synthetic_at;
      if ((now && body.started_at > now) || body.started_at < String(this.job.decision['decided_at'])) {
        this.form.controls.started_at.setErrors({ time: true });
        return;
      }
      void this.commit(body, (key) => this.service.start(this.data.job(), body, key));
    } else if (status) {
      const body = { status, reason: reason.trim() };
      void this.commit(body, (key) => this.service.overrideOutcome(this.data.job(), body, key));
    }
  }
}

@Component({
  selector: 'app-job-detail',
  providers: live,
  imports: [
    PageRefreshDirective,
    RouterLink,
    WorkStatusComponent,
    OutcomeBadgeComponent,
    SiteDatePipe,
    RecordLabelPipe,
    DurationPipe,
    MoneyPipe,
    BasisLabelComponent,
    SubsystemComponent,
    BeforeAfterChartComponent,
    RecommendationPanelComponent,
  ],
  template: `
    <header class="page-header">
      @let fromSchedule = route.snapshot.queryParamMap.get('from') === 'schedule';
      <div class="page-header-heading">
        @if (!fromSchedule) {
          <a routerLink="/pm/jobs" queryParamsHandling="preserve">‹ Back to jobs</a>
        }
        <h1>{{ data()?.code || 'Job details' }}</h1>
      </div>
      <div class="page-header-actions">
        @if (fromSchedule) {
          <a class="secondary" routerLink="/pm/schedule"><span aria-hidden="true">←</span> Back to schedule</a>
        }
        <button type="button" appPageRefresh>Refresh</button>
      </div>
    </header>
    <app-work-status [page]="this" />
    @if (data(); as job) {
      <section class="panel">
        <div class="line">
          <h2>{{ job.tag }} · {{ job.component_name }}</h2>
          <span class="tag">{{ words(job.status) }}</span>
        </div>
        <p>
          <a [routerLink]="['/pm/alerts', job.alert_id]">View alert</a> · {{ words(job.alert.state) }} ·
          {{ words(job.alert.issue_group || 'unclassified') }} ·
          <time [attr.datetime]="job.alert.first_identified_at">{{ job.alert.first_identified_at | siteDate }}</time>
        </p>
        <p>{{ job.action_name }} · <app-basis-label basis="estimated" /> {{ job.duration_min | minutes }}</p>
        <p>Owner · {{ job.owner_name }} · Technician · {{ job.technician_name || 'Unassigned' }}</p>
        @if (playback(); as work) {
          @if (work.phase === 'booking_wait' || work.phase === 'advancing') {
            <p role="status">Waiting for the planner to reach the booked repair window.</p>
          } @else if (work.phase === 'servicing') {
            <p role="status">Repair in progress. Playback will pause at the simulated end of the repair so you can record the work.</p>
          } @else if (work.phase === 'review') {
            <p role="status">Repair submitted. The planner can review it and continue verification in Playback.</p>
          }
        }
        @if (job.started_at) {
          <p>Started · <time [attr.datetime]="job.started_at">{{ job.started_at | siteDate }}</time></p>
        }
        <details>
          <summary>Approval and original evidence</summary>
          <p>
            Approved <time [attr.datetime]="decision()?.decided_at">{{ decision()?.decided_at | siteDate }}</time> · {{ decision()?.reason || job.action_name }}
          </p>
          @if (decision()?.snapshot?.recommendation; as revision) {
            <app-recommendation-panel [revision]="revision" [alert]="job.alert" heading="Approved version" />
          }
        </details>
        <div class="actions">
          @if (allowed('assign')) {
            <button (click)="open('assign')">Assign technician</button>
          }
          @if (allowed('start')) {
            <button class="primary" (click)="open('start')">{{ playback() ? 'Accept repair' : 'Start job' }}</button>
          }
          @if (allowed('complete')) {
            <button class="primary" (click)="open('complete')">
              {{ job.status === 'completed' ? 'Correct finding' : playback() ? 'Submit completed repair' : 'Complete job' }}
            </button>
          }
          <a routerLink="/pm/schedule" [queryParams]="{ asset: job.asset_id, job: job.id }">View schedule</a>
        </div>
      </section>
      @if (hasSubsystem(job.profile)) {
        @for (row of [job]; track row.component_id) {
          <app-subsystem [componentId]="row.component_id" [group]="row.asset_group_id" />
        }
      }
      @if (job.status === 'completed') {
        <section class="panel">
          <div class="line">
            <h2>Outcome</h2>
            <app-outcome-badge [status]="job.outcome" />
          </div>
          @if (outcomes()[0]; as row) {
            <p>{{ row.basis.reason }} {{ row.override_reason }}</p>
            <p>
              Healthy samples · {{ row.basis.healthy_samples ?? 'Unknown' }} · Assessed
              <time [attr.datetime]="row.assessed_at">{{ row.assessed_at | siteDate }}</time>
            </p>
            @if (row.basis.check_result) {
              <p>Check · {{ words(row.basis.check_result) }}</p>
            }
            <app-before-after [basis]="row.basis" />
            <details>
              <summary>Outcome history · {{ outcomes().length }}</summary>
              @for (item of outcomes(); track item.id) {
                <p>
                  <time [attr.datetime]="item.assessed_at">{{ item.assessed_at | siteDate }}</time> · {{ words(item.status) }} · {{ item.basis.reason }}
                  {{ item.override_reason }}
                </p>
              }
            </details>
            @if (allowed('override')) {
              <button (click)="open('override')">Override outcome</button>
            }
          } @else {
            <p>No verification recorded.</p>
          }
        </section>
        <section class="panel">
          <h2>Work history</h2>
          @for (item of completions(); track item.id) {
            <article class="work-item" [id]="'completion-' + item.id">
              <h3>{{ findings[item.finding] }} · {{ words(item.action_kind) }}</h3>
              <p>{{ item.finding_detail }} {{ item.work_performed }}</p>
              <p>
                <app-basis-label basis="recorded">
                  Effective downtime <time [attr.datetime]="item.downtime_start_at">{{ item.downtime_start_at | siteDate }}</time> to
                  <time [attr.datetime]="item.downtime_end_at">{{ item.downtime_end_at | siteDate }}</time></app-basis-label
                >
              </p>
              <p>Recorded <time [attr.datetime]="item.recorded_at">{{ item.recorded_at | siteDate }}</time> · {{ item.correction_reason || 'Original' }}</p>
              @if (item.check_evidence; as proof) {
                <p>Check · {{ proof.profile }} · <time [attr.datetime]="proof.observed_at">{{ proof.observed_at | siteDate }}</time></p>
                @switch (proof.profile) {
                  @case ('M03') {
                    <p>
                      Reference {{ proof.reference | recordLabel }} · Deviation {{ proof.pre_deviation }} to
                      {{ proof.post_deviation }} {{ proof.unit }} · {{ proof.inspector }}
                    </p>
                  }
                  @case ('M04') {
                    <p>
                      Sample {{ proof.sample_id | recordLabel }} · Q {{ proof.measured_Q }} {{ proof.unit }} ·
                      {{ proof.disposition }}
                    </p>
                  }
                  @case ('general') {
                    <p>Reference {{ proof.reference | recordLabel }} · {{ proof.result }}</p>
                  }
                  @default {
                    <p>Self-test {{ proof.self_test_reference | recordLabel }}</p>
                  }
                }
              } @else {
                <p>No check recorded.</p>
              }
            </article>
          }
          <h3>Costs · <app-basis-label basis="recorded" /></h3>
          @for (line of lines(); track $index) {
            <p>
              {{ words(line.kind) }} ·
              {{ line.amount_minor == null ? 'Not recorded' : (line.amount_minor | money: line.currency) }}
              @if (line.labour_min != null) {
                · {{ line.labour_min | minutes }}
              }
              @if (line.shared_stop_id) {
                · Shared stop
              }
            </p>
          } @empty {
            <p>Not recorded</p>
          }
        </section>
      }
    }
  `,
})
export class JobDetailPageComponent extends WorkPage<JobDetail> {
  private readonly service = inject(PmJobService);
  private readonly feed = inject(FeedService);
  private id = '';
  private readonly subsystem = viewChild(SubsystemComponent);
  readonly words = words;
  readonly findings = findings;
  readonly hasSubsystem = hasSubsystem;
  readonly decision = computed(() => this.data()?.decision as unknown as Decision | undefined);
  readonly outcomes = computed(() => (this.data()?.outcomes ?? []) as unknown as Outcome[]);
  readonly completions = computed(() => (this.data()?.completions ?? []) as unknown as Completion[]);
  readonly lines = computed(() => (this.data()?.costs ?? []) as unknown as Types['Cost'][]);
  readonly playback = computed(() => {
    const repair = this.feed.view()?.quick_assessment?.repair;
    return repair?.job_id === this.data()?.id ? repair : undefined;
  });
  constructor() {
    super();
    this.watch(
      topics,
      (opts) => this.service.detail(this.id, opts),
      (item) => item.topic !== 'job' || item.object_id === this.id,
    );
    this.routeChanged(() => {
      this.id = this.route.snapshot.paramMap.get('jid')!;
    });
  }
  allowed(command: Command) {
    const row = this.data();
    if (!row) return false;
    if (command === 'assign' || command === 'override')
      return (
        this.can(confirmPermission, row.asset_group_id) &&
        row.status === (command === 'assign' ? 'planned' : 'completed')
      );
    if (
      !this.can(executePermission, row.asset_group_id) ||
      row.technician_user_id !== this.session.user()?.id
    )
      return false;
    return command === 'start'
      ? row.status === 'planned' && row.alert.state !== 'closed' && (!this.playback() || this.playback()?.phase === 'acceptance')
      : row.status !== 'planned' && this.playback()?.phase !== 'servicing';
  }
  open(command: Command) {
    const row = this.data();
    if (!row || !this.allowed(command)) return;
    const data: JobTarget = {
      job: () => this.data() ?? row,
      playback: !!this.playback(),
      subsystem: () => this.subsystem()?.state.data() ?? null,
      permission: command === 'assign' || command === 'override' ? confirmPermission : executePermission,
      draftId: command + row.id + row.status,
      version: () => this.data()?.version,
      refresh: () => this.refresh(),
      available: () =>
        this.data()?.id === row.id && this.data()?.status === row.status && this.allowed(command),
    };
    const component =
      command === 'assign'
        ? JobAssignmentComponent
        : command === 'complete'
          ? CompletionFormComponent
          : JobCommandComponent;
    this.dialog
      .open<WorkEditor, JobTarget>(component, { data, width: command === 'complete' ? '43rem' : '32rem' })
      .afterClosed()
      .subscribe((saved) => {
        if (saved && !this.owner.destroyed) {
          this.notice.set(command === 'complete' && row.status === 'in_progress' ? 'Job completed.' : 'Job updated.');
          void this.refresh();
        }
      });
  }
}
