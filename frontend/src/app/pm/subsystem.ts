import { Component, DestroyRef, inject, input, OnInit } from '@angular/core';
import { ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialog, MatDialogModule } from '@angular/material/dialog';
import { ApiClient, HealthStore } from '../core/api';
import { SessionStore, Types } from '../core/session';
import { FieldErrorComponent, LoadStateComponent, TimePairComponent, QuantityPipe } from '../shared/display';
import { RecordLabelPipe } from '../shared/record-label';
import { ScopedQuery, words } from './assets';
import {
  EditTarget,
  EditStatusComponent,
  granted,
  required,
  siteInput,
  siteTime,
  toInstant,
  WorkEditor,
} from './work';
import { PmUpdateService } from './updates';

export function hasSubsystem(profile: string | null) {
  return profile === 'A04' || profile === 'N05';
}
const permission = 'pm.availability.record';
interface Target extends EditTarget {
  record: () => Types['Subsystem'];
}

@Component({
  selector: 'app-subsystem-editor',
  imports: [MatDialogModule, ReactiveFormsModule, FieldErrorComponent, EditStatusComponent, RecordLabelPipe],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>Record subsystem status</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this"
          ><p>Latest status · {{ data.record().status }} · {{ data.record().check_id | recordLabel }}</p></app-edit-status
        >
        <p>Parent availability is recorded separately.</p>
        <label
          >Recorded status<select required formControlName="status">
            <option value="available">Available</option>
            <option value="unavailable">Unavailable</option>
            <option value="unknown">Unknown</option>
          </select></label
        >
        <label
          >Observed at · Asia/Kolkata<input
            required
            type="datetime-local"
            step="1"
            formControlName="observed_at"
        /></label>
        <app-field-error
          [control]="form.controls.observed_at"
          message="Use a valid observation time up to synthetic now."
        />
        <label>Self-test reference<input required formControlName="check_id" maxlength="120" /></label
        ><app-field-error [control]="form.controls.check_id" />
        <label>Reason<textarea required formControlName="reason" maxlength="2000"></textarea></label
        ><app-field-error [control]="form.controls.reason" />
        @if (data.record().event_id) {
          <label
            ><input type="checkbox" formControlName="correct" /> Correct the latest check</label
          >
        }
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button class="primary" [disabled]="blocked()">Save status</button>
      </mat-dialog-actions>
    </form>
  `,
})
class SubsystemEditorComponent extends WorkEditor {
  readonly data = inject<Target>(MAT_DIALOG_DATA);
  private readonly api = inject(ApiClient);
  private readonly health = inject(HealthStore);
  readonly form = this.fb.group({
    status: this.fb.control<Types['Subsystem']['status']>('unknown'),
    observed_at: [siteInput(this.health.status()?.synthetic_at), [Validators.required, siteTime]],
    check_id: ['', required],
    reason: ['', required],
    correct: false,
  });
  constructor() {
    super();
    this.track(this.data, this.form);
  }
  save() {
    if (!this.valid()) return;
    const { correct, status, observed_at, check_id, reason } = this.form.getRawValue();
    const live = this.health.status()?.synthetic_at;
    if (live && Date.parse(toInstant(observed_at)) > Date.parse(live)) {
      this.form.controls.observed_at.setErrors({ future: true });
      return;
    }
    const row = this.data.record();
    const body = {
      status,
      observed_at: toInstant(observed_at),
      check_id,
      reason,
      ...(correct ? { supersedes_id: row.event_id } : {}),
    };
    void this.commit(body, (key) =>
      this.api.post('/api/v1/pm/components/{cid}/subsystem-status', body, { id: row.component_id, key }),
    );
  }
}

@Component({
  selector: 'app-subsystem',
  imports: [LoadStateComponent, TimePairComponent, QuantityPipe, RecordLabelPipe],
  template: `
    <section class="panel">
      <div class="line">
        <h2>Subsystem status</h2>
        @if (canRecord()) {
          <button (click)="open()">Record subsystem status</button>
        }
      </div>
      <app-load-state [state]="state" />
      @if (state.data(); as row) {
        <div class="columns">
          <div>
            <p>
              Current subsystem · <strong>{{ words(row.status) }}</strong>
            </p>
            <p>Recorded status · {{ words(row.recorded_status || 'unknown') }} · {{ row.freshness }}</p>
            <p>Parent availability · {{ words(row.parent_status) }}</p>
          </div>
          <div>
            <p>Check · {{ (row.check_id || 'Not recorded') | recordLabel }} · Age {{ row.age_hours | quantity: 'h' }}</p>
            <app-time-pair [observed]="row.observed_at" [received]="row.received_at" />
            <p>{{ row.reason }}</p>
          </div>
        </div>
      }
    </section>
  `,
})
export class SubsystemComponent implements OnInit {
  readonly componentId = input.required<string>();
  readonly group = input.required<string>();
  readonly state = new ScopedQuery<Types['Subsystem']>();
  readonly words = words;
  private readonly api = inject(ApiClient);
  private readonly session = inject(SessionStore);
  private readonly dialog = inject(MatDialog);
  private readonly updates = inject(PmUpdateService);
  private readonly owner = inject(DestroyRef);
  ngOnInit() {
    const unsubscribe = this.updates.subscribe({
      topics: ['component', 'asset', 'availability', 'feed', 'condition'],
      refetch: () => this.refresh(true),
      clear: () => this.state.clear(),
    });
    this.owner.onDestroy(() => {
      unsubscribe?.();
      this.state.clear();
    });
    void this.refresh();
  }
  refresh(background = false) {
    return this.state.read((signal) =>
      this.api.get('/api/v1/pm/components/{cid}/subsystem-status', {
        id: this.componentId(),
        signal,
        background,
      }),
    );
  }
  canRecord() {
    return !!this.state.data() && !this.state.problem() && granted(this.session, permission, this.group());
  }
  open() {
    const row = this.state.data();
    if (!row || !this.canRecord()) return;
    const data: Target = {
      permission,
      draftId: 'subsystem' + row.component_id,
      record: () => this.state.data() ?? row,
      available: () => this.canRecord(),
      version: () => this.state.data()?.event_id ?? '',
      refresh: () => this.refresh(),
    };
    this.dialog
      .open(SubsystemEditorComponent, { data, width: '32rem' })
      .afterClosed()
      .subscribe((saved) => {
        if (saved && !this.owner.destroyed) void this.refresh();
      });
  }
}
