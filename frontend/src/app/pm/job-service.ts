import { Component, inject, Injectable } from '@angular/core';
import { ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';
import { ApiClient } from '../core/api';
import { Types } from '../core/session';
import { FieldErrorComponent } from '../shared/display';
import { EditStatusComponent, EditTarget, ReadOptions, WorkEditor } from './work';

export type Job = Types['Job'];
export type JobDetail = Types['JobDetail'];
export type Completion = Types['Complete'] & {
  id: string;
  downtime_end_at: string;
  recorded_at: string;
  correction_reason: string | null;
  supersedes_id: string | null;
};
export type Reading = { id: number; code: string; unit: string; value: number; observed_at: string };
export interface Outcome {
  id: string;
  status: NonNullable<Job['outcome']>;
  assessed_at: string;
  override_reason: string | null;
  basis: {
    reason: string;
    healthy_samples: number;
    before: Reading[];
    after: { observed_at: string; signals: Reading[] }[];
    check_result?: string;
  };
}
export interface JobTarget extends EditTarget {
  job: () => JobDetail;
  technicianOnly?: boolean;
  subsystem?: () => Types['Subsystem'] | null;
  playback?: boolean;
}
export const confirmPermission = 'pm.schedule.confirm';
export const executePermission = 'pm.job.execute';
export const findings: Record<Completion['finding'], string> = {
  suspected_confirmed: 'Suspected condition confirmed',
  different_condition: 'Different condition',
  no_issue_found: 'No issue found',
  not_verified: 'Could not be verified',
};

@Injectable({ providedIn: 'root' })
export class PmJobService {
  private readonly api = inject(ApiClient);
  list(query: Record<string, string>, opts: ReadOptions) {
    return this.api.get('/api/v1/pm/jobs', { ...opts, query });
  }
  detail(id: string, opts: ReadOptions) {
    return this.api.get('/api/v1/pm/jobs/{jid}', { ...opts, id });
  }
  assign({ id, version }: Job, body: Types['AssignJob'], key: string) {
    return this.api.patch('/api/v1/pm/jobs/{jid}', body, { id, version, key });
  }
  start({ id, version }: Job, body: Types['Start'], key: string) {
    return this.api.post('/api/v1/pm/jobs/{jid}/start', body, { id, version, key });
  }
  complete({ id, version }: Job, body: Types['Complete'] | Types['Correction'], key: string) {
    return 'supersedes_id' in body
      ? this.api.post('/api/v1/pm/jobs/{jid}/completion-corrections', body, { id, version, key })
      : this.api.post('/api/v1/pm/jobs/{jid}/complete', body, { id, version, key });
  }
  overrideOutcome({ id, version }: Job, body: Types['Override'], key: string) {
    return this.api.post('/api/v1/pm/jobs/{jid}/outcome-overrides', body, { id, version, key });
  }
}

@Component({
  selector: 'app-assign-job',
  imports: [MatDialogModule, ReactiveFormsModule, EditStatusComponent, FieldErrorComponent],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>{{ data.technicianOnly ? 'Assign technician' : 'Assign job' }} · {{ data.job().code }}</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this"
          ><p>
            Current owner · {{ data.job().owner_name }} · Technician ·
            {{ data.job().technician_name || 'Unassigned' }}
          </p></app-edit-status
        >
        <p>{{ data.job().tag }} · {{ data.job().action_name }}</p>
        @if (!data.technicianOnly) {
          <label
            >Job owner<select required formControlName="owner_user_id">
              @for (person of data.job().owners; track person.id) {
                <option [value]="person.id">{{ person.name }}</option>
              }
            </select></label
          >
          <app-field-error [control]="form.controls.owner_user_id" />
        }
        <label
          >Technician<select formControlName="technician_user_id">
            <option value="">Unassigned</option>
            @for (person of data.job().technicians; track person.id) {
              <option [value]="person.id">{{ person.name }}</option>
            }
          </select></label
        >
        <app-field-error [control]="form.controls.technician_user_id" />
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button class="primary" [disabled]="blocked()">Save assignment</button>
      </mat-dialog-actions>
    </form>
  `,
})
export class JobAssignmentComponent extends WorkEditor {
  readonly data = inject<JobTarget>(MAT_DIALOG_DATA);
  private readonly service = inject(PmJobService);
  readonly form = this.fb.group({
    owner_user_id: [this.data.job().owner_user_id, Validators.required],
    technician_user_id: this.data.job().technician_user_id ?? '',
  });
  constructor() {
    super();
    this.track(this.data, this.form);
  }
  save() {
    const { owner_user_id, technician_user_id } = this.form.getRawValue();
    const body = {
      ...(this.data.technicianOnly ? {} : { owner_user_id }),
      technician_user_id: technician_user_id || null,
    };
    void this.commit(body, (key) => this.service.assign(this.data.job(), body, key));
  }
}
