import { Component, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';
import { HealthStore } from '../core/api';
import { Types } from '../core/session';
import { BasisLabelComponent, FieldErrorComponent, SiteDatePipe } from '../shared/display';
import { Completion, findings, JobTarget, PmJobService } from './job-service';
import { hasSubsystem } from './subsystem';
import { EditStatusComponent, required, siteInput, siteTime, toInstant, WorkEditor } from './work';

type Check = NonNullable<Completion['check_evidence']>;
type Kind = Types['Cost']['kind'];
const amount = [Validators.pattern(/^\d{1,12}(?:\.\d{1,2})?$/)];
export function costLines(values: Record<Kind | 'labour_min', string>, shared_stop_id: string | null) {
  const result: Types['Cost'][] = [];
  for (const kind of ['labour', 'parts', 'other'] as const) {
    const minutes = kind === 'labour' ? values.labour_min : '';
    if (!values[kind] && !minutes) continue;
    result.push({
      kind,
      currency: 'INR',
      shared_stop_id,
      labour_min: minutes ? Number(minutes) : null,
      amount_minor: values[kind] ? Math.round(Number(values[kind]) * 100) : null,
    });
  }
  return result;
}

@Component({
  selector: 'app-completion',
  imports: [
    MatDialogModule,
    ReactiveFormsModule,
    EditStatusComponent,
    FieldErrorComponent,
    SiteDatePipe,
    BasisLabelComponent,
  ],
  template: `
    <form [formGroup]="form" (ngSubmit)="save()">
      <h2 mat-dialog-title>{{ previous ? 'Correct finding' : 'Complete job' }} · {{ job.code }}</h2>
      <mat-dialog-content>
        <app-edit-status [editor]="this" [reviewable]="sameCompletion()">
          <p>
            Current state · {{ data.job().status }} · Technician ·
            {{ data.job().technician_name || 'Unassigned' }}
          </p>
          @if (!sameCompletion()) {
            <p>A newer completion exists. Review it before entering another correction.</p>
          }
        </app-edit-status>
        <p>{{ job.tag }} · {{ job.component_name }} · Approved {{ job.action_name }}</p>
        <p><app-basis-label basis="recorded" /> Effective start · {{ job.started_at | siteDate }}</p>
        @if (previous) {
          <p>
            <app-basis-label basis="recorded">
              Effective end · {{ previous.downtime_end_at | siteDate }}</app-basis-label
            >
            · {{ previous.action_kind }}
          </p>
          <label
            >Correction reason<textarea
              required
              maxlength="2000"
              formControlName="correction_reason"
            ></textarea>
          </label>
          <app-field-error [control]="c.correction_reason" />
        } @else {
          <div class="columns">
            <div>
              <label
                >Effective end · Asia/Kolkata<input
                  type="datetime-local"
                  required
                  step="1"
                  formControlName="downtime_end_at"
              /></label>
              <app-basis-label basis="recorded"
                ><app-field-error
                  [control]="c.downtime_end_at"
                  message="End must follow the recorded start and cannot be in the future."
              /></app-basis-label>
            </div>
            <label
              >Actual work type<select formControlName="action_kind" required>
                <option value="inspection">Inspection</option>
                <option value="corrective">Corrective work</option>
              </select></label
            >
          </div>
        }
        <label
          >Finding<select formControlName="finding" required>
            <option value="">Choose a finding</option>
            @for (key of findingKeys; track key) {
              <option [value]="key">{{ findings[key] }}</option>
            }
          </select></label
        ><app-field-error [control]="c.finding" />
        <label>Finding details<textarea formControlName="finding_detail" maxlength="2000"></textarea></label
        ><app-field-error [control]="c.finding_detail" />
        <label
          >Work performed<textarea formControlName="work_performed" required maxlength="2000"></textarea>
        </label>
        <app-field-error [control]="c.work_performed" message="Describe the completed work." />
        <hr />
        <h3>Verification · {{ job.profile }}</h3>
        <label><input type="checkbox" formControlName="include" /> Include check evidence</label>
        @if (c.include.value) {
          @if (subsystem) {
            <p>
              Recorded self-test · {{ test?.check_id || 'Not recorded' }} · {{ test?.observed_at | siteDate }}
            </p>
            <p>
              Subsystem · {{ test?.status || 'Unknown' }} · Parent · {{ test?.parent_status || 'Unknown' }}
            </p>
            <label
              >Self-test reference<input required maxlength="120" formControlName="self_test_reference"
            /></label>
            <app-field-error
              [control]="c.self_test_reference"
              message="Use the current recorded check reference, or leave evidence pending."
            />
          } @else {
            <label
              >Check time · Asia/Kolkata<input
                type="datetime-local"
                step="1"
                required
                formControlName="observed_at"
            /></label>
            <app-field-error
              [control]="c.observed_at"
              message="Use a time from the start of work through synthetic now."
            />
            @switch (job.profile) {
              @case ('M03') {
                <label
                  >Synthetic reference<input required maxlength="120" formControlName="reference" /></label
                ><app-field-error [control]="c.reference" />
                <label>Inspector<input required maxlength="120" formControlName="inspector" /></label
                ><app-field-error [control]="c.inspector" />
                <div class="columns">
                  <div>
                    <label
                      >Before deviation (index)<input
                        required
                        type="number"
                        step="any"
                        formControlName="pre_deviation" /></label
                    ><app-field-error [control]="c.pre_deviation" />
                  </div>
                  <div>
                    <label
                      >After deviation (index)<input
                        required
                        type="number"
                        step="any"
                        formControlName="post_deviation" /></label
                    ><app-field-error [control]="c.post_deviation" />
                  </div>
                </div>
              }
              @case ('M04') {
                <label>Sample ID<input required maxlength="120" formControlName="sample_id" /></label
                ><app-field-error [control]="c.sample_id" />
                <label
                  >Observed Q (index)<input
                    required
                    type="number"
                    step="any"
                    formControlName="measured_Q" /></label
                ><app-field-error [control]="c.measured_Q" />
                <label
                  >Disposition<select formControlName="disposition">
                    <option value="pending">Pending</option>
                    <option value="accepted">Accepted</option>
                    <option value="rejected">Rejected</option>
                  </select></label
                >
              }
              @default {
                <label>Check reference<input required maxlength="120" formControlName="reference" /></label
                ><app-field-error [control]="c.reference" />
                <label
                  >Check result<select formControlName="result">
                    <option value="pending">Pending</option>
                    <option value="passed">Passed</option>
                    <option value="failed">Failed</option>
                  </select></label
                >
              }
            }
          }
        } @else {
          <p>Verification stays open without a check. Add one later with a reasoned correction.</p>
        }
        @if (!previous) {
          <hr />
          <h3>Cost details · <app-basis-label basis="recorded" /></h3>
          <p>Leave unknown values blank. They will appear as “Not recorded”.</p>
          @if (job.shared_stop_id) {
            <label
              ><input type="checkbox" formControlName="shared" /> Charge these items once to the shared
              stop</label
            >
          }
          <div class="columns">
            <div>
              <label>Labour (minutes)<input inputmode="numeric" formControlName="labour_min" /></label
              ><app-field-error [control]="c.labour_min" message="Enter whole minutes from zero." />
            </div>
            @for (kind of money; track kind) {
              <div>
                <label>{{ kind }} (INR)<input inputmode="decimal" [formControlName]="kind" /></label>
                <app-field-error
                  [control]="c[kind]"
                  message="Use a non-negative amount with up to two decimal places."
                />
              </div>
            }
          </div>
        }
        @if (preview(); as record) {
          <div class="notice" role="status">
            <strong>{{ job.code }} · {{ record.action_kind }} · {{ findings[record.finding] }}</strong>
            <p>{{ record.work_performed }}</p>
            <p>
              <app-basis-label basis="recorded">
                Downtime {{ record.downtime_start_at | siteDate }} to
                {{ record.downtime_end_at | siteDate }}</app-basis-label
              >
            </p>
            <p>Check · {{ record.check_evidence?.profile || 'Pending' }}</p>
          </div>
        }
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button class="primary" [disabled]="blocked() || !sameCompletion()">
          {{ preview() ? (previous ? 'Confirm correction' : 'Confirm completion') : 'Review work' }}
        </button>
      </mat-dialog-actions>
    </form>
  `,
})
export class CompletionFormComponent extends WorkEditor {
  readonly data = inject<JobTarget>(MAT_DIALOG_DATA);
  readonly job = this.data.job();
  readonly previous = this.job.completions[0] as unknown as Completion | undefined;
  readonly subsystem = hasSubsystem(this.job.profile);
  readonly test = this.data.subsystem?.();
  readonly money: Kind[] = ['labour', 'parts', 'other'];
  readonly findings = findings;
  readonly findingKeys = Object.keys(findings) as Completion['finding'][];
  private readonly service = inject(PmJobService);
  private readonly health = inject(HealthStore);
  private readonly now = siteInput(this.health.status()?.synthetic_at);
  readonly preview = signal<Types['Complete'] | null>(null);
  readonly form = this.fb.group({
    finding: this.fb.control<Completion['finding'] | ''>(this.previous?.finding ?? '', Validators.required),
    finding_detail: this.previous?.finding_detail ?? '',
    work_performed: [this.previous?.work_performed ?? '', required],
    correction_reason: ['', this.previous ? required : []],
    action_kind: this.previous?.action_kind ?? this.job.action_kind,
    downtime_end_at: [siteInput(this.previous?.downtime_end_at) || this.now, [Validators.required, siteTime]],
    include: !!this.previous?.check_evidence,
    observed_at: this.now,
    reference: '',
    inspector: '',
    sample_id: '',
    self_test_reference: this.test?.check_id ?? '',
    result: this.fb.control<Types['Check']['result']>('pending'),
    disposition: this.fb.control<Types['QualityCheck']['disposition']>('pending'),
    pre_deviation: this.fb.control<number | null>(null),
    post_deviation: this.fb.control<number | null>(null),
    measured_Q: this.fb.control<number | null>(null),
    labour: ['', amount],
    parts: ['', amount],
    other: ['', amount],
    labour_min: ['', [Validators.pattern(/^\d+$/), Validators.max(2147483647)]],
    shared: false,
  });
  readonly c = this.form.controls;
  constructor() {
    super();
    const prior = this.previous?.check_evidence;
    if (prior && !this.subsystem)
      this.form.patchValue({ ...prior, observed_at: siteInput(prior.observed_at) });
    this.track(this.data, this.form);
    this.form.valueChanges.pipe(takeUntilDestroyed()).subscribe(() => this.preview.set(null));
  }
  sameCompletion() {
    return this.data.job().completions[0]?.['id'] === this.previous?.id;
  }
  private check(): Check | null {
    const v = this.form.getRawValue();
    if (!v.include) return null;
    const profile = this.job.profile;
    if (profile === 'A04' || profile === 'N05') {
      if (
        !this.test?.event_id ||
        !this.test.observed_at ||
        this.test.check_id !== v.self_test_reference.trim() ||
        this.test.event_id !== this.data.subsystem?.()?.event_id ||
        this.test.observed_at < this.job.started_at!
      ) {
        this.c.self_test_reference.setErrors({ event: true });
        return null;
      }
      return {
        profile,
        subsystem_event_id: this.test.event_id,
        observed_at: this.test.observed_at,
        self_test_reference: v.self_test_reference.trim(),
      };
    }
    if (siteTime(this.c.observed_at) || !v.observed_at) {
      this.c.observed_at.setErrors({ time: true });
      return null;
    }
    const observed_at = toInstant(v.observed_at);
    const live = this.health.status()?.synthetic_at;
    if (observed_at < this.job.started_at! || (live && observed_at > live))
      this.c.observed_at.setErrors({ time: true });
    for (const field of profile === 'M03'
      ? [this.c.reference, this.c.inspector]
      : profile === 'M04'
        ? [this.c.sample_id]
        : [this.c.reference])
      if (!field.value.trim()) field.setErrors({ required: true });
    if (profile === 'M03')
      return {
        profile,
        observed_at,
        unit: 'index',
        reference: v.reference,
        inspector: v.inspector,
        pre_deviation: v.pre_deviation!,
        post_deviation: v.post_deviation!,
      };
    if (profile === 'M04')
      return {
        profile,
        observed_at,
        unit: 'index',
        sample_id: v.sample_id,
        measured_Q: v.measured_Q!,
        disposition: v.disposition,
      };
    return { profile: 'general', observed_at, reference: v.reference, result: v.result };
  }
  save() {
    if (this.blocked() || !this.sameCompletion()) return;
    const v = this.form.getRawValue();
    const check_evidence = this.check();
    if (!this.valid() || !v.finding || !this.job.started_at) return;
    const end = this.previous?.downtime_end_at ?? toInstant(v.downtime_end_at);
    const now = this.health.status()?.synthetic_at;
    if (end <= this.job.started_at || (now && end > now)) {
      this.c.downtime_end_at.setErrors({ time: true });
      this.valid();
      return;
    }
    const base: Types['Complete'] = {
      finding: v.finding,
      finding_detail: v.finding_detail.trim() || null,
      work_performed: v.work_performed.trim(),
      action_kind: v.action_kind,
      downtime_start_at: this.job.started_at,
      downtime_end_at: end,
      check_evidence,
    };
    const body: Types['Complete'] | Types['Correction'] = this.previous
      ? { ...base, correction_reason: v.correction_reason.trim(), supersedes_id: this.previous.id }
      : { ...base, costs: costLines(v, v.shared ? this.job.shared_stop_id : null) };
    if (!this.preview()) {
      this.preview.set(body);
      return;
    }
    void this.commit(body, (key) => this.service.complete(this.data.job(), body, key));
  }
}
