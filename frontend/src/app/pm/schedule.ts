import { PageRefreshDirective } from '../shared/page-refresh';
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { Types } from '../core/session';
import { BasisLabelComponent, DurationPipe, LoadStateComponent, SiteDatePipe } from '../shared/display';
import { decide } from '../shared/dialog';
import { ScopedQuery, words } from './assets';
import {
  confirmPermission,
  Job,
  JobAssignmentComponent,
  JobDetail,
  JobTarget,
  PmJobService,
} from './job-service';
import {
  Booking,
  Candidate,
  Evaluation,
  planPermission,
  planningTopics,
  PmScheduleService,
  resourceTopics,
  Schedule,
} from './schedule-service';
import {
  AllocationDialogComponent,
  BookingDialogComponent,
  BookingTarget,
  SharedStopComponent,
  WindowComparisonComponent,
} from './windows';
import { live, WorkEditor, WorkPage, WorkStatusComponent } from './work';

@Component({
  selector: 'app-booking-reviews',
  imports: [SiteDatePipe, BasisLabelComponent],
  template: `
    <h2>Bookings for review</h2>
    @for (row of rows(); track row.id) {
      <article class="work-item">
        <button (click)="choose.emit(row.job_id)">
          {{ name(row.job_id) }} · <time [attr.datetime]="row.start_at">{{ row.start_at | siteDate }}</time>
        </button>
        @for (reason of row.review_causes; track $index) {
          <p class="warning">{{ reason }}</p>
        }
        <p>
          <app-basis-label basis="projected" /> Earliest alternative ·
          <time [attr.datetime]="row.earliest_window?.start_at">{{ row.earliest_window?.start_at | siteDate }}</time>
        </p>
      </article>
    } @empty {
      <p>No bookings need review.</p>
    }
  `,
})
export class BookingReviewListComponent {
  readonly schedule = input.required<Schedule>();
  readonly rows = computed(() => this.schedule().bookings.filter((row) => row.review_required));
  readonly choose = output<string>();
  name(id: string) {
    return this.schedule().jobs.find((job) => job.id === id)?.code ?? 'Booking';
  }
}

@Component({
  selector: 'app-unresolved-plans',
  template: `
    <h2>Unresolved and provisional plans</h2>
    @for (row of rows(); track row.id) {
      <article class="work-item">
        <button (click)="choose.emit(row.job_id)">{{ name(row.job_id) }} · {{ row.result }}</button>
        <p>{{ row.reason }}</p>
      </article>
    } @empty {
      <p>No unresolved plans.</p>
    }
  `,
})
export class UnresolvedPlansComponent {
  readonly schedule = input.required<Schedule>();
  readonly rows = computed(() => this.schedule().evaluations.filter((row) => row.result !== 'recommended'));
  readonly choose = output<string>();
  name(id: string) {
    return this.schedule().jobs.find((job) => job.id === id)?.code ?? 'Plan';
  }
}

@Component({
  selector: 'app-schedule',
  imports: [
    PageRefreshDirective,
    RouterLink,
    WorkStatusComponent,
    BookingReviewListComponent,
    UnresolvedPlansComponent,
    SiteDatePipe,
    DurationPipe,
    LoadStateComponent,
    BasisLabelComponent,
    WindowComparisonComponent,
    SharedStopComponent,
  ],
  providers: live,
  template: `
    <header class="page-header">
      <h1>Schedule</h1>
      <div class="page-header-actions">
        <a class="secondary" routerLink="/pm/live" [queryParams]="{view:'jobs'}">Live jobs</a>
        @if (selectedId()) {
          <a class="secondary" routerLink="/pm/schedule"><span aria-hidden="true">←</span> Back to schedule</a>
        }
        @if (session.can(planPermission)) {
          <a class="secondary" routerLink="/pm/planning-inputs">Planning inputs</a>
        }
        <button type="button" appPageRefresh>Refresh</button>
      </div>
    </header>
    <app-work-status [page]="this" />
    @if (data(); as schedule) {
      <section class="panel columns">
        <app-booking-reviews [schedule]="schedule" (choose)="choose($event)" />
        <app-unresolved-plans [schedule]="schedule" (choose)="choose($event)" />
      </section>
      <section class="panel">
        <h2>Calendar by equipment</h2>
        @if (schedule.jobs.length) {
          <label
            >Equipment<select [value]="assetId()" (change)="filter($event)">
              <option value="">All equipment</option>
              @for (asset of assets(); track asset.asset_id) {
                <option [value]="asset.asset_id" [selected]="asset.asset_id === assetId()">
                  {{ asset.tag }} · {{ asset.group }}
                </option>
              }
            </select></label
          >
          <p>Choose a job to see its booking, crew and service windows.</p>
        }
        @for (item of rows(); track item.job.id) {
          @let work = item.job;
          <article class="work-item" [class.selected]="work.id === selectedId()">
            <div class="line">
              <h3>{{ work.tag }} · {{ work.action_name }}</h3>
              <button type="button" [attr.aria-pressed]="work.id === selectedId()" (click)="choose(work.id)">
                {{ work.code }} · {{ words(work.status) }}
              </button>
            </div>
            @if (item.booking; as slot) {
              <p>
                <app-basis-label basis="projected" /> <time [attr.datetime]="slot.start_at">{{ slot.start_at | siteDate }}</time> to
                <time [attr.datetime]="slot.end_at">{{ slot.end_at | siteDate }}</time>
              </p>
              @if (slot.review_required) {
                <span class="tag warning">Review required</span>
              }
              @if (slot.shared_stop_id) {
                <span class="tag">Shared stop</span>
              }
            } @else {
              <p>No booking recorded.</p>
            }
            <small>Technician · {{ work.technician_name || 'Unassigned' }}</small>
          </article>
        } @empty {
          <p>No jobs to schedule. <a routerLink="/pm/alerts">Review alerts</a></p>
        }
      </section>
      <app-load-state [state]="detail" />
      @if (detail.data(); as work) {
        <section class="panel">
          <div class="line">
            <h2>
              <a [routerLink]="['/pm/jobs', work.id]" [queryParams]="{ from: 'schedule' }">{{ work.code }}</a> · {{ work.tag }} ·
              {{ work.component_name }}
            </h2>
            <span class="tag">{{ words(work.status) }}</span>
          </div>
          <p>
            {{ work.action_name }} · <app-basis-label basis="estimated" /> {{ work.duration_min | minutes }}
          </p>
          <p>
            <app-basis-label basis="projected" /> Act by {{ work.alert.act_by_date | siteDate }} ·
            <a [routerLink]="['/pm/alerts', work.alert_id]">Review alert</a>
          </p>
          <p>Owner · {{ work.owner_name }} · Technician · {{ work.technician_name || 'Unassigned' }}</p>
          @if (booking(); as slot) {
            <h3>Approved booking</h3>
            <p>
              <app-basis-label basis="projected" /> <time [attr.datetime]="slot.start_at">{{ slot.start_at | siteDate }}</time> to
              <time [attr.datetime]="slot.end_at">{{ slot.end_at | siteDate }}</time>
            </p>
            @if (slot.exception_reason) {
              <p>Exception · {{ slot.exception_reason }}</p>
            }
            @for (cause of slot.review_causes; track $index) {
              <p class="warning">Review required · {{ cause }}</p>
            }
            <details>
              <summary>Reservations and revisions</summary>
              @for (held of slot.allocations; track held.id) {
                <p>
                  @if (held.kind === 'crew') {
                    Crew · {{ held.minutes }} min · {{ held.capacity_date }}
                  } @else {
                    Part · {{ held.quantity }} units · {{ held.delivery_id ? 'Delivery' : 'Stock' }}
                  }
                </p>
              } @empty {
                <p>No active reservations.</p>
              }
              @for (item of slot.revisions; track item.revision_no) {
                <p>
                  Revision {{ item.revision_no }} · <time [attr.datetime]="item.occurred_at">{{ item.occurred_at | siteDate }}</time> ·
                  {{ item.reason || 'Initial booking' }}
                </p>
                @if (item.old_start_at) {
                  <p>Previous · <time [attr.datetime]="item.old_start_at">{{ item.old_start_at | siteDate }}</time> to <time [attr.datetime]="item.old_end_at">{{ item.old_end_at | siteDate }}</time></p>
                }
                <p>Approved · <time [attr.datetime]="item.new_start_at">{{ item.new_start_at | siteDate }}</time> to <time [attr.datetime]="item.new_end_at">{{ item.new_end_at | siteDate }}</time></p>
              }
            </details>
          }
          @if (confirmable()) {
            <div class="actions">
              <button (click)="assign()">Assign technician</button>
              <button class="primary" (click)="compare()" [disabled]="evaluation.loading() || detail.loading()">
                Compare windows
              </button>
            </div>
          }
        </section>
        <app-load-state [state]="evaluation" />
        @if (comparison(); as result) {
          <section class="panel">
            <h2>Window comparison</h2>
            @if (stale()) {
              <p class="warning" role="alert">
                The previous choice is retained. Compare windows again before confirming.
              </p>
            }
            <app-window-comparison
              [evaluation]="result"
              [moving]="!!booking()"
              [canConfirm]="confirmable() && !stale()"
              [canReserve]="reservable() && !stale()"
              (reserve)="open($event, true)"
              (book)="open($event, false)"
            />
          </section>
        }
        <app-load-state [state]="shared" />
        @if (shared.data(); as options) {
          <section class="panel">
            <app-shared-stop
              [options]="options"
              [jobs]="schedule.jobs"
              [canConfirm]="confirmable() && !sharing()"
              (share)="share($event)"
            />
          </section>
        }
      }
    }
  `,
})
export class SchedulePageComponent extends WorkPage<Schedule> {
  private readonly service = inject(PmScheduleService);
  private readonly jobs = inject(PmJobService);
  readonly words = words;
  readonly planPermission = planPermission;
  readonly selectedId = signal('');
  readonly assetId = signal('');
  readonly stale = signal(false);
  readonly sharing = signal(false);
  readonly detail = new ScopedQuery<JobDetail>();
  readonly evaluation = new ScopedQuery<Evaluation>();
  readonly shared = new ScopedQuery<Types['Shared'][]>();
  readonly assets = computed(() =>
    [...new Map(this.data()?.jobs.map((job) => [job.asset_id, job])).values()].sort((a, b) =>
      a.tag.localeCompare(b.tag),
    ),
  );
  readonly rows = computed(() =>
    (this.data()?.jobs ?? [])
      .filter((job) => !this.assetId() || job.asset_id === this.assetId())
      .map((job) => ({ job, booking: this.data()?.bookings.find((b) => b.job_id === job.id) }))
      .sort(
        (a, b) =>
          a.job.tag.localeCompare(b.job.tag) ||
          (a.booking?.start_at || '~').localeCompare(b.booking?.start_at || '~'),
      ),
  );
  readonly booking = computed(() => this.data()?.bookings.find((b) => b.job_id === this.selectedId()));
  readonly comparison = computed(
    () => this.evaluation.data() ?? this.data()?.evaluations.find((e) => e.job_id === this.selectedId()),
  );
  readonly confirmable = computed(() => this.allowed(confirmPermission));
  readonly reservable = computed(() => this.allowed(planPermission));
  constructor() {
    super();
    this.watch(
      [
        'job',
        'action_decision',
        'schedule',
        'booking',
        'shared_stop',
        'alert',
        'recommendation',
        ...planningTopics,
        ...resourceTopics,
      ],
      (opts) => this.service.calendar(opts),
    );
    this.route.queryParamMap.pipe(takeUntilDestroyed()).subscribe((params) => {
      this.selectedId.set(params.get('job') ?? '');
      this.assetId.set(params.get('asset') ?? '');
      this.clearDetail();
      if (this.data()) void this.loadDetail(false);
      else void this.refresh();
    });
    this.owner.onDestroy(() => this.clearDetail());
  }
  private allowed(permission: string) {
    const job = this.detail.data();
    return (
      !!job &&
      !this.detail.problem() &&
      job.status === 'planned' &&
      job.alert.state !== 'closed' &&
      this.can(permission, job.asset_group_id)
    );
  }
  private clearDetail() {
    this.evaluation.clear();
    this.detail.clear();
    this.shared.clear();
    this.stale.set(false);
  }
  filter(event: Event) {
    const asset = (event.target as HTMLSelectElement).value;
    void this.router.navigate([], { relativeTo: this.route, queryParams: { asset: asset || null } });
  }
  choose(id: string) {
    const job = this.data()?.jobs.find((j) => j.id === id);
    if (!job) return;
    void this.router.navigate([], { relativeTo: this.route, queryParams: { asset: job.asset_id, job: id } });
  }
  override async refresh(background = false) {
    const ok = await super.refresh(background);
    if (!this.data()) this.clearDetail();
    if (!ok) return false;
    return this.loadDetail(background);
  }
  private async loadDetail(background: boolean) {
    const job = this.data()?.jobs.find((row) => row.id === this.selectedId());
    if (!job) {
      this.clearDetail();
      return true;
    }
    const before = this.detail.data();
    const loaded = await this.detail.read((signal) => this.jobs.detail(job.id, { signal, background }));
    if (!loaded) return false;
    if (before && before.version !== this.detail.data()?.version) this.evaluation.clear();
    if (job.status !== 'planned' || job.booking_id) {
      this.shared.clear();
      return true;
    }
    return this.shared.read((signal) => this.service.options(job.asset_id, { signal, background }));
  }
  async compare() {
    const row = this.detail.data();
    if (!row || !this.confirmable() || this.evaluation.loading() || this.detail.loading()) return;
    this.stale.set(true);
    if (await this.evaluation.read(() => this.service.evaluate(row.id, crypto.randomUUID())))
      this.stale.set(false);
  }
  assign() {
    const job = this.detail.data();
    if (!job || !this.confirmable()) return;
    const data: JobTarget = {
      permission: confirmPermission,
      draftId: 'assign' + job.id + job.status,
      job: () => this.detail.data() ?? job,
      version: () => this.detail.data()?.version,
      available: () => this.detail.data()?.id === job.id && this.confirmable(),
      refresh: () => this.refresh(),
    };
    this.dialog
      .open<JobAssignmentComponent, JobTarget, JobDetail>(JobAssignmentComponent, { data, width: '32rem' })
      .afterClosed()
      .subscribe((saved) => {
        if (saved && !this.owner.destroyed && this.selectedId() === saved.id) {
          // The PATCH returns the new job version. Cancel any older in-flight
          // read before allowing a comparison against this assignment.
          this.detail.clear();
          this.detail.data.set(saved);
          this.evaluation.clear();
          this.notice.set('Assignment updated.');
          void this.refresh();
        }
      });
  }
  open(candidate: Candidate, reserve: boolean) {
    const job = this.detail.data(),
      evaluation = this.comparison(),
      booking = this.booking();
    const allowed = reserve ? this.reservable : this.confirmable;
    if (
      !job ||
      !evaluation ||
      !allowed() ||
      this.stale() ||
      (!candidate.can_book && !candidate.exception_allowed)
    )
      return;
    const data: BookingTarget = {
      job,
      candidate,
      booking,
      evaluation,
      permission: reserve ? planPermission : confirmPermission,
      draftId: (reserve ? 'reserve' : 'book') + job.id + candidate.id,
      available: () => this.detail.data()?.id === job.id && allowed(),
      version: () =>
        JSON.stringify([this.detail.data()?.version, this.booking()?.version, this.comparison()?.id]),
      refresh: () => {
        this.stale.set(true);
        return this.refresh();
      },
    };
    const ref = this.dialog.open<WorkEditor, BookingTarget>(
      reserve ? AllocationDialogComponent : BookingDialogComponent,
      { data, width: '36rem' },
    );
    ref.afterClosed().subscribe((saved) => {
      if (this.owner.destroyed) return;
      if (saved) {
        this.notice.set(
          reserve ? 'Parts and crew reserved.' : booking ? 'Booking rescheduled.' : 'Booking confirmed.',
        );
        if (!reserve) this.evaluation.clear();
        void this.refresh();
      } else if (ref.componentInstance?.changed()) this.stale.set(true);
    });
  }
  async share(option: Types['Shared']) {
    if (this.sharing() || !this.confirmable()) return;
    const names = this.data()
      ?.jobs.filter((j) => option.job_ids.includes(j.id))
      .map((j) => j.code + ' · ' + j.action_name)
      .join(', ');
    const clock = new SiteDatePipe();
    const summary = names + '\n' + clock.transform(option.start_at) + ' to ' + clock.transform(option.end_at);
    if (
      !(await decide(this.dialog, { action: 'Confirm shared stop', summary, timedSummary: true })) ||
      !this.confirmable() ||
      this.owner.destroyed
    )
      return;
    this.sharing.set(true);
    try {
      const saved = await this.shared.read(async () => {
        await this.service.shared(option, crypto.randomUUID());
        return [];
      });
      if (saved) {
        this.notice.set('Shared stop booked.');
        this.evaluation.clear();
        await this.refresh();
      } else this.notice.set('The shared stop could not be confirmed. Refresh and compare windows again.');
    } finally {
      this.sharing.set(false);
    }
  }
}
