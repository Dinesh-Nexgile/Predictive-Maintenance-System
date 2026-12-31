import { Component, inject, input, output } from '@angular/core';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';
import { ReactiveFormsModule } from '@angular/forms';
import { Types } from '../core/session';
import {
  BasisLabelComponent,
  DataTableComponent,
  DurationPipe,
  FieldErrorComponent,
  SiteDatePipe,
} from '../shared/display';
import { words } from './assets';
import { Job } from './job-service';
import { Booking, Candidate, Evaluation, PmScheduleService } from './schedule-service';
import { EditStatusComponent, EditTarget, required, WorkEditor } from './work';

export interface BookingTarget extends EditTarget {
  job: Job;
  candidate: Candidate;
  evaluation: Evaluation;
  booking?: Booking;
}
function isTimestamp(value: unknown): value is string {
  return typeof value === 'string' && /^\d{4}-\d\d-\d\dT/.test(value);
}
export function checkValue(name: string, value: unknown) {
  if (value == null) return 'Unconfirmed';
  if (isTimestamp(value))
    return new SiteDatePipe().transform(value);
  return String(value) + (['duration', 'crew'].includes(name) ? ' min' : '');
}

@Component({
  selector: 'app-window-comparison',
  imports: [BasisLabelComponent, SiteDatePipe, DurationPipe, DataTableComponent],
  template: `
    @let result = evaluation();
    <div class="line">
      <h3>{{ words(result.result) }}</h3>
      <small>Compared <time [attr.datetime]="result.evaluated_at">{{ result.evaluated_at | siteDate }}</time></small>
    </div>
    <p>{{ result.reason }}</p>
    @for (candidate of result.candidates; track candidate.id) {
      <article class="work-item" [class.selected]="result.selected_id === candidate.id">
        <div class="line">
          <h3>{{ words(candidate.source) }} · <time [attr.datetime]="candidate.start_at">{{ candidate.start_at | siteDate }}</time></h3>
          <span
            class="tag"
            [class.problem]="candidate.status === 'conflict'"
            [class.warning]="candidate.status === 'unconfirmed'"
          >
            {{ words(candidate.status) }} {{ result.selected_id === candidate.id ? ' · Selected' : '' }}
          </span>
        </div>
        <p>
          <app-basis-label basis="projected" /> Finish <time [attr.datetime]="candidate.end_at">{{ candidate.end_at | siteDate }}</time> · Window ends
          <time [attr.datetime]="candidate.window_end_at">{{ candidate.window_end_at | siteDate }}</time>
        </p>
        <p>
          <app-basis-label basis="projected">
            Added downtime · {{ candidate.added_min | minutes }} · Minimum margin ·
            {{ candidate.margin ?? 'Unknown' }}</app-basis-label
          >
        </p>
        @for (reason of candidate.conflicts; track $index) {
          <p class="problem">Conflict · {{ reason }}</p>
        }
        @for (reason of candidate.unconfirmed; track $index) {
          <p class="warning">Unconfirmed · {{ reason }}</p>
        }
        <app-data-table label="Window checks"
          ><table class="pm-table">
            <thead>
              <tr>
                <th>Check</th>
                <th>Compared value</th>
                <th>Requirement</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              @for (check of candidate.checks; track $index) {
                <tr>
                  <th scope="row">
                    {{ label(check.name)
                    }}<small>{{ check.dimension }} {{ check.code }} {{ check.date }}</small>
                  </th>
                  <td [class.time-text]="isTimestamp(check.observed)">{{ value(check.name, check.observed) }}</td>
                  <td [class.time-text]="isTimestamp(check.required)">
                    {{ value(check.name, check.required) }}
                    @if (check.latest_order_date) {
                      <small>Order by {{ check.latest_order_date }}</small>
                    }
                  </td>
                  <td>{{ words(check.status) }} · {{ check.reason }}</td>
                </tr>
              }
            </tbody>
          </table></app-data-table
        >
        @if (candidate.can_book || candidate.exception_allowed) {
          <div class="actions">
            @if (canReserve() && !moving()) {
              <button (click)="reserve.emit(candidate)">Reserve parts and crew</button>
            }
            @if (canConfirm()) {
              <button class="primary" (click)="book.emit(candidate)">
                {{ moving() ? 'Reschedule' : 'Book window'
                }}{{ candidate.exception_allowed ? ' with exception' : '' }}
              </button>
            }
          </div>
        }
      </article>
    }
  `,
})
export class WindowComparisonComponent {
  readonly evaluation = input.required<Evaluation>();
  readonly canConfirm = input(false);
  readonly canReserve = input(false);
  readonly moving = input(false);
  readonly reserve = output<Candidate>();
  readonly book = output<Candidate>();
  readonly words = words;
  readonly value = checkValue;
  readonly isTimestamp = isTimestamp;
  label(name: string) {
    return name === 'finish' ? 'Earliest crossing' : words(name);
  }
}

@Component({
  selector: 'app-allocation-dialog',
  imports: [MatDialogModule, ReactiveFormsModule, EditStatusComponent, SiteDatePipe],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>Reserve parts and crew</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this" [reviewable]="false"
          >Cancel and compare windows again before reserving.</app-edit-status
        >
        <p>{{ data.job.code }} · {{ data.job.tag }} · {{ data.job.action_name }}</p>
        <p>Start · <time [attr.datetime]="data.candidate.start_at">{{ data.candidate.start_at | siteDate }}</time></p>
        @for (check of data.candidate.checks; track $index) {
          @if (check.name === 'parts' || check.name === 'crew') {
            <p>
              {{ check.code || check.name }} · {{ value(check.name, check.required) }} needed ·
              {{ value(check.name, check.observed) }} available
            </p>
          }
        }
        <p>Replaces any existing reservations for this job. The window still needs confirmation.</p>
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button class="primary" [disabled]="blocked()">Confirm reservation</button>
      </mat-dialog-actions>
    </form>
  `,
})
export class AllocationDialogComponent extends WorkEditor {
  readonly data = inject<BookingTarget>(MAT_DIALOG_DATA);
  private readonly service = inject(PmScheduleService);
  readonly value = checkValue;
  readonly form = this.fb.group({});
  constructor() {
    super();
    this.track(this.data, this.form);
  }
  save() {
    const { job, candidate } = this.data;
    void this.commit(candidate.start_at, (key) => this.service.reserve(job, candidate.start_at, key));
  }
}

@Component({
  selector: 'app-booking-dialog',
  imports: [
    MatDialogModule,
    ReactiveFormsModule,
    EditStatusComponent,
    FieldErrorComponent,
    SiteDatePipe,
    DurationPipe,
    BasisLabelComponent,
  ],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>{{ data.booking ? 'Reschedule' : 'Book' }} · {{ data.job.code }}</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this" [reviewable]="false"
          >Cancel and compare windows again before confirming.</app-edit-status
        >
        <p>
          {{ data.job.tag }} · {{ data.job.action_name }} ·
          {{ data.job.technician_name || 'Technician unassigned' }}
        </p>
        @if (data.booking) {
          <p>Previous start · <time [attr.datetime]="data.booking.start_at">{{ data.booking.start_at | siteDate }}</time></p>
        }
        <p>
          <app-basis-label basis="projected" /> <time [attr.datetime]="data.candidate.start_at">{{ data.candidate.start_at | siteDate }}</time> to
          <time [attr.datetime]="data.candidate.end_at">{{ data.candidate.end_at | siteDate }}</time>
        </p>
        <p>
          <app-basis-label basis="projected">
            Added downtime · {{ data.candidate.added_min | minutes }}</app-basis-label
          >
        </p>
        <p>Confirmation reserves parts and crew and marks the alert as planned.</p>
        @if (data.booking) {
          <label
            >Reschedule reason<textarea required maxlength="1000" formControlName="reason"></textarea>
          </label>
          <app-field-error [control]="form.controls.reason" message="Explain this change." />
        }
        @if (data.candidate.exception_allowed) {
          @for (issue of data.candidate.conflicts; track $index) {
            <p class="warning">{{ issue }}</p>
          }
          <label
            >Exception reason<textarea
              required
              maxlength="1000"
              formControlName="exception_reason"
            ></textarea>
          </label>
          <app-field-error [control]="form.controls.exception_reason" message="Explain the exception." />
        }
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button class="primary" [disabled]="blocked()">
          Confirm {{ data.booking ? 'reschedule' : 'booking' }} · {{ data.job.tag }}
        </button>
      </mat-dialog-actions>
    </form>
  `,
})
export class BookingDialogComponent extends WorkEditor {
  readonly data = inject<BookingTarget>(MAT_DIALOG_DATA);
  private readonly service = inject(PmScheduleService);
  readonly form = this.fb.group({
    reason: ['', this.data.booking ? required : []],
    exception_reason: ['', this.data.candidate.exception_allowed ? required : []],
  });
  constructor() {
    super();
    this.track(this.data, this.form);
  }
  save() {
    const { evaluation, candidate, job, booking } = this.data;
    const { reason, exception_reason } = this.form.getRawValue();
    const body = {
      evaluation_id: evaluation.id,
      candidate_id: candidate.id,
      exception_reason: exception_reason.trim() || null,
      ...(booking ? { reason: reason.trim() } : {}),
    };
    void this.commit(body, (key) =>
      booking ? this.service.move(booking, body, key) : this.service.book(job, body, key),
    );
  }
}

@Component({
  selector: 'app-shared-stop',
  imports: [SiteDatePipe, BasisLabelComponent],
  template: `
    <h3>Compatible shared stops</h3>
    @for (option of options(); track $index) {
      <div class="work-item">
        <p>{{ names(option) }}</p>
        <p>
          <app-basis-label basis="projected" /> <time [attr.datetime]="option.start_at">{{ option.start_at | siteDate }}</time> to
          <time [attr.datetime]="option.end_at">{{ option.end_at | siteDate }}</time>
        </p>
        @if (canConfirm()) {
          <button (click)="share.emit(option)">Book shared stop</button>
        }
      </div>
    } @empty {
      <p>No compatible stop for this equipment.</p>
    }
  `,
})
export class SharedStopComponent {
  readonly options = input.required<Types['Shared'][]>();
  readonly jobs = input.required<Job[]>();
  readonly canConfirm = input(false);
  readonly share = output<Types['Shared']>();
  names(option: Types['Shared']) {
    return this.jobs()
      .filter((row) => option.job_ids.includes(row.id))
      .map((job) => job.code + ' · ' + job.action_name)
      .join(', ');
  }
}
