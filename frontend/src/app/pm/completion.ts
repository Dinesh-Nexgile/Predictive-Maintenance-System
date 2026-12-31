import { Component, ElementRef, inject, signal, viewChild } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialogModule } from '@angular/material/dialog';
import { HealthStore } from '../core/api';
import { Types } from '../core/session';
import { BasisLabelComponent, FieldErrorComponent, SiteDatePipe } from '../shared/display';
import { RecordLabelPipe } from '../shared/record-label';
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
    RecordLabelPipe,
    BasisLabelComponent,
  ],
  styles: `
    .finish-note { margin-block: 0.7rem; color: var(--slate); font-size: 0.9rem; }
    .optional { margin-block-start: 1rem; border-block-start: 1px solid var(--line); }
    .optional summary { font-weight: 600; }
  `,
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
        <p>{{ job.tag }} · {{ job.component_name }} · {{ job.action_name }}</p>
        @if (previous) {
          <p>
            <app-basis-label basis="recorded">
              Finished · <time [attr.datetime]="previous.downtime_end_at">{{ previous.downtime_end_at | siteDate }}</time>
            </app-basis-label>
          </p>
          <label
            >Correction reason<textarea
              required
              maxlength="2000"
              formControlName="correction_reason"
            ></textarea>
          </label>
          <app-field-error [control]="c.correction_reason" />
        }
        <label
          >Finding<select formControlName="finding" required>
            <option value="">Choose a finding</option>
            @for (key of findingKeys; track key) {
              <option [value]="key">{{ findings[key] }}</option>
            }
          </select></label
        ><app-field-error [control]="c.finding" />
        <label
          >Work performed<textarea formControlName="work_performed" required maxlength="2000" rows="2"></textarea>
        </label>
        <app-field-error [control]="c.work_performed" message="Describe the completed work." />
        @if (!previous && !c.manual_end.value) {
          <p class="finish-note">The finish time is recorded automatically from the demo clock.</p>
        }
        <details class="optional" #optional [open]="!!previous || restored()">
          <summary>Optional details</summary>
          <label>Finding details<textarea formControlName="finding_detail" maxlength="2000" rows="2"></textarea></label>
          <app-field-error [control]="c.finding_detail" />
          @if (!previous) {
            <label><input type="checkbox" formControlName="manual_end" /> Enter a different finish time</label>
            @if (c.manual_end.value) {
              <p>Job started · <time [attr.datetime]="job.started_at">{{ job.started_at | siteDate }}</time></p>
              @if (clock(); as currentTime) { <p>Demo clock · <time [attr.datetime]="currentTime">{{ currentTime | siteDate }}</time></p> }
              <label>Finish time · Asia/Kolkata<input type="datetime-local" required step="1"
                formControlName="finish_time" /></label>
              <app-field-error [control]="c.finish_time"
                message="Choose a time after the job started and at or before the demo clock." />
            }
            <label>Actual work type<select formControlName="action_kind" required>
              <option value="inspection">Inspection</option>
              <option value="corrective">Corrective work</option>
            </select></label>
          }
          <h3>Verification</h3>
          <label><input type="checkbox" formControlName="include" /> Include check evidence</label>
          @if (c.include.value) {
            @if (subsystem) {
              <p>
                Recorded self-test · {{ (test?.check_id || 'Not recorded') | recordLabel }} · <time [attr.datetime]="test?.observed_at">{{ test?.observed_at | siteDate }}</time>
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
            <p>You can add a check later using Correct finding.</p>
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
        </details>
        @if (preview(); as record) {
          <div class="notice" role="status">
            <strong>{{ job.code }} · {{ record.action_kind }} · {{ findings[record.finding] }}</strong>
            <p>{{ record.work_performed }}</p>
            <p>
              <app-basis-label basis="recorded">
                Downtime <time [attr.datetime]="record.downtime_start_at">{{ record.downtime_start_at | siteDate }}</time> to
                <time [attr.datetime]="record.downtime_end_at">{{ record.downtime_end_at | siteDate }}</time></app-basis-label
              >
            </p>
            <p>Check · {{ record.check_evidence?.profile || 'Pending' }}</p>
          </div>
        }
      </mat-dialog-content>
      <mat-dialog-actions>
        <button type="button" [disabled]="busy()" mat-dialog-close>Cancel</button>
        <button class="primary" [disabled]="blocked() || !sameCompletion()">
          {{ previous ? (preview() ? 'Confirm correction' : 'Review work') : 'Complete job' }}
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
  private readonly optional = viewChild<ElementRef<HTMLDetailsElement>>('optional');
  readonly clock = () => this.health.status()?.synthetic_at;
  private readonly now = siteInput(this.clock());
  readonly preview = signal<Types['Correction'] | null>(null);
  readonly form = this.fb.group({
    finding: this.fb.control<Completion['finding'] | ''>(this.previous?.finding ?? '', Validators.required),
    finding_detail: this.previous?.finding_detail ?? '',
    work_performed: [this.previous?.work_performed ?? '', required],
    correction_reason: ['', this.previous ? required : []],
    action_kind: this.previous?.action_kind ?? this.job.action_kind,
    manual_end: false,
    finish_time: [{ value: this.now, disabled: true }, [Validators.required, siteTime]],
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
    this.manualFinishTime(this.c.manual_end.value);
    this.c.manual_end.valueChanges.pipe(takeUntilDestroyed()).subscribe((enabled) => this.manualFinishTime(enabled));
    this.form.valueChanges.pipe(takeUntilDestroyed()).subscribe(() => this.preview.set(null));
  }
  private manualFinishTime(enabled: boolean) {
    if (enabled && !this.previous) this.c.finish_time.enable({ emitEvent: false });
    else this.c.finish_time.disable({ emitEvent: false });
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
    const live = this.clock();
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
    if (this.blocked() || !this.sameCompletion() || !this.job.started_at) return;
    const v = this.form.getRawValue();
    let end: string | undefined;
    if (!this.c.finish_time.disabled) {
      this.c.finish_time.updateValueAndValidity({ emitEvent: false });
      if (this.c.finish_time.valid) {
        end = toInstant(v.finish_time);
        const now = this.clock();
        if (end <= this.job.started_at || (now && end > now))
          this.c.finish_time.setErrors({ time: true });
      }
    }
    const check_evidence = this.check();
    if (this.form.invalid && this.c.finding.valid && this.c.work_performed.valid && this.c.correction_reason.valid) {
      const optional = this.optional()?.nativeElement;
      if (optional) optional.open = true;
    }
    if (!this.valid() || !v.finding) return;
    const base: Types['Complete'] = {
      finding: v.finding,
      finding_detail: v.finding_detail.trim() || null,
      work_performed: v.work_performed.trim(),
      action_kind: v.action_kind,
      downtime_start_at: this.job.started_at,
      check_evidence,
    };
    if (this.previous) {
      const body: Types['Correction'] = {
        ...base,
        downtime_end_at: this.previous.downtime_end_at,
        correction_reason: v.correction_reason.trim(),
        supersedes_id: this.previous.id,
      };
      if (!this.preview()) {
        this.preview.set(body);
        return;
      }
      void this.commit(body, (key) => this.service.complete(this.data.job(), body, key));
    } else {
      const body = {
        ...base,
        ...(end ? { downtime_end_at: end } : {}),
        costs: costLines(v, v.shared ? this.job.shared_stop_id : null),
      };
      void this.commit(body, (key) => this.service.complete(this.data.job(), body, key));
    }
  }
}
