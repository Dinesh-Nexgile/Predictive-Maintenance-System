import {
  Component,
  DestroyRef,
  ElementRef,
  Signal,
  computed,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { Problem, ProblemHandler } from '../core/api';
import { SessionStore, Types } from '../core/session';
import { FieldErrorComponent, ProblemPanelComponent } from '../shared/display';
import { PmForecastService, Usage } from './forecast-service';

const permission = 'pm.planning.manage';
export function canPlan(session: SessionStore, groupId: string) {
  return session.can(permission) && !!session.current()?.scopes[permission]?.includes(groupId);
}
export interface UsagePlanData {
  assetId: string;
  groupId: string;
  label: string;
  zone: string;
  plans: Signal<Usage[]>;
  unavailable: Signal<boolean>;
  refresh: () => Promise<boolean>;
}
function fingerprint(plans: Usage[]) {
  return JSON.stringify(plans.map((row) => [row.id, row.version]).sort());
}
function dateValid(value: string) {
  const time = Date.parse(value + 'T00:00Z');
  return Number.isFinite(time) && new Date(time).toISOString().startsWith(value);
}

@Component({
  selector: 'app-usage-plan',
  imports: [ReactiveFormsModule, MatDialogModule, ProblemPanelComponent, FieldErrorComponent],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>New usage plan · {{ data.label }}</h2>
      <mat-dialog-content>
        <p>Enter operating hours for each day in this inclusive period. Dates use {{ data.zone }}.</p>
        @if (restored()) {
          <p role="status" class="notice">Your draft was restored. Review it before saving.</p>
        }
        @if (data.unavailable()) {
          <p class="warning" role="alert">Current plans could not be confirmed. Refresh before saving.</p>
          <button type="button" (click)="data.refresh()">Refresh plans</button>
        } @else if (changed()) {
          <p class="warning" role="alert">
            Another plan changed. Check the latest periods before submitting.
          </p>
          <button type="button" (click)="review()">I reviewed the current plans</button>
        }
        <app-problem [problem]="problem()" />
        <details [open]="changed()">
          <summary>Current usage periods · {{ data.plans().length }}</summary>
          <ul>
            @for (plan of data.plans(); track plan.id) {
              <li>
                {{ plan.from_date }} to {{ plan.to_date }} · {{ plan.daily_usage }} h/day ·
                {{ plan.is_reliable ? 'Reliable' : 'Unreliable' }}
              </li>
            }
          </ul>
        </details>
        <div class="columns">
          <div>
            <label>Start date<input #startDate type="date" formControlName="from_date" required /></label>
            <app-field-error [control]="form.controls.from_date" message="Enter a valid start date." />
          </div>
          <div>
            <label>End date<input type="date" formControlName="to_date" required /></label>
            <app-field-error [control]="form.controls.to_date" message="Enter a valid end date." />
          </div>
        </div>
        @if (form.hasError('range')) {
          <p role="alert" class="field-error">End date must be on or after start date.</p>
        }
        @if (overlap()) {
          <p role="alert" class="field-error">
            This period overlaps an existing plan. Choose dates outside all current periods.
          </p>
        }
        <label
          >Daily usage (h/day)<input
            formControlName="daily_usage"
            required
            type="number"
            min="0"
            max="24"
            step="any"
        /></label>
        <app-field-error
          [control]="form.controls.daily_usage"
          message="Use a number from 0 to 24 hours per day."
        />
        <label
          >Reliability
          <select formControlName="reliability" required>
            <option value="">Choose reliability</option>
            <option value="yes">Reliable</option>
            <option value="no">Unreliable</option>
          </select>
        </label>
        <app-field-error [control]="form.controls.reliability" />
        <p>
          Unreliable or exhausted plans can leave calendar dates unavailable while remaining hours stay
          visible.
        </p>
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" (click)="cancel()">Cancel</button>
        <button class="primary" type="submit" [disabled]="busy() || changed() || data.unavailable()">
          Save plan
        </button>
      </mat-dialog-actions>
    </form>
  `,
})
export class UsagePlanDialogComponent {
  readonly data = inject<UsagePlanData>(MAT_DIALOG_DATA);
  private readonly ref = inject(MatDialogRef<UsagePlanDialogComponent>);
  private readonly session = inject(SessionStore);
  private readonly api = inject(PmForecastService);
  private readonly owner = inject(DestroyRef);
  private readonly errors = inject(ProblemHandler);
  readonly problem = signal<Problem | null>(null);
  readonly restored = signal(false);
  readonly busy = signal(false);
  private readonly startDate = viewChild<ElementRef<HTMLInputElement>>('startDate');
  private readonly baseline = signal(fingerprint(this.data.plans()));
  readonly changed = computed(() => this.baseline() !== fingerprint(this.data.plans()));
  private retry?: { body: string; key: string };
  private date() {
    return new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, (c) => (c.value && !dateValid(c.value) ? { date: true } : null)],
    });
  }
  readonly form = new FormGroup(
    {
      from_date: this.date(),
      to_date: this.date(),
      daily_usage: new FormControl<number | null>(null, [
        Validators.required,
        Validators.min(0),
        Validators.max(24),
        (c) => (c.value !== null && !Number.isFinite(c.value) ? { number: true } : null),
      ]),
      reliability: new FormControl('' as '' | 'yes' | 'no', {
        nonNullable: true,
        validators: Validators.required,
      }),
    },
    {
      validators: (g) =>
        g.value.from_date && g.value.to_date && g.value.to_date < g.value.from_date ? { range: true } : null,
    },
  );
  constructor() {
    const saved = this.session.recover(permission);
    if (saved?.['asset'] === this.data.assetId) {
      this.form.reset(JSON.parse(saved['plan']));
      this.baseline.set(saved['baseline']);
      this.restored.set(true);
    }
    this.form.valueChanges.pipe(takeUntilDestroyed()).subscribe(() => this.remember());
    this.ref
      .beforeClosed()
      .pipe(takeUntilDestroyed())
      .subscribe(() => {
        if (this.session.current()) this.session.forget(permission);
      });
  }
  private remember() {
    this.session.remember(permission, {
      asset: this.data.assetId,
      plan: JSON.stringify(this.form.getRawValue()),
      baseline: this.baseline(),
    });
  }
  review() {
    this.baseline.set(fingerprint(this.data.plans()));
    this.remember();
    // The acknowledgement button disappears. Keep focus in the editable draft.
    this.startDate()?.nativeElement.focus();
  }
  overlap() {
    const { from_date: start, to_date: end } = this.form.getRawValue();
    return (
      !!start &&
      !!end &&
      end >= start &&
      this.data.plans().some((plan) => start <= plan.to_date && end >= plan.from_date)
    );
  }
  cancel() {
    if (!this.busy()) this.ref.close();
  }
  async save() {
    if (this.busy() || this.changed() || this.data.unavailable() || !canPlan(this.session, this.data.groupId))
      return;
    this.form.markAllAsTouched();
    const { from_date, to_date, daily_usage, reliability } = this.form.getRawValue();
    if (this.form.invalid || this.overlap() || daily_usage === null) {
      if (this.overlap() || this.form.hasError('range')) this.startDate()?.nativeElement.focus();
      return;
    }
    const input: Types['UsagePlan'] = { from_date, to_date, daily_usage, is_reliable: reliability === 'yes' };
    const body = JSON.stringify(input);
    if (this.retry?.body !== body) this.retry = { body, key: crypto.randomUUID() };
    this.problem.set(null);
    this.busy.set(true);
    this.ref.disableClose = true;
    try {
      const plan = await this.api.addPlan(this.data.assetId, input, this.retry.key);
      if (!this.owner.destroyed) {
        this.session.forget(permission);
        this.ref.close(plan);
      }
    } catch (error) {
      if (this.owner.destroyed) return;
      const problem = this.errors.show(error, this.form);
      this.problem.set(problem);
      if ((problem.status === 422 || problem.status === 409) && this.session.can(permission))
        await this.data.refresh();
    } finally {
      this.ref.disableClose = false;
      this.busy.set(false);
    }
  }
}
