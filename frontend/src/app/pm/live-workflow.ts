import { DatePipe, DecimalPipe, NgTemplateOutlet, TitleCasePipe } from '@angular/common';
import { Component, computed, effect, inject, input, output, signal } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import type { Types } from '../core/session';
import { liveDeadline, liveRecordedTime } from './live-time';

export type LiveAction = Types['LivePlan']['command'] | Types['LiveWork']['command'];
export type LiveDecision =
  | { command: 'assign'; assignment: Types['LiveAssignment'] }
  | { command: 'complete'; report: Types['LiveReport'] }
  | { command: 'start' }
  | { command: Exclude<Types['LivePlan']['command'], 'assign'> };

const stageLabels: Record<Types['LiveCase']['stage'], string> = {
  review: 'Planner review', watching: 'Watching', recheck: 'Check requested', assigned: 'Assigned',
  working: 'Technician at work', verifying: 'Verifying', follow_up: 'Follow-up required',
  ready: 'Return to service recommended', released: 'Returned to service',
};

const technicianSteps: Partial<Record<Types['LiveCase']['stage'], string>> = {
  verifying: 'Verification run in progress',
  follow_up: 'Awaiting planner follow-up',
  ready: 'Awaiting planner release',
  released: 'Work order closed',
};

@Component({
  selector: 'app-live-workflow',
  imports: [DatePipe, DecimalPipe, NgTemplateOutlet, TitleCasePipe, ReactiveFormsModule],
  templateUrl: './live-workflow.html',
  styleUrl: './live-workflow.css',
})
export class LiveWorkflowComponent {
  private readonly forms = inject(NonNullableFormBuilder);
  readonly unitKey = input.required<string>();
  readonly workflow = input.required<Types['LiveCase']>();
  readonly clock = input.required<number>();
  readonly recordedAt = input.required<number>();
  readonly samples = input.required<number>();
  readonly check = input.required<string>();
  readonly inspectionSensor = input<Types['LiveSignal'] | null>(null);
  readonly order = input<string | null>(null);
  readonly planner = input(false);
  readonly technician = input(false);
  readonly workPage = input(false);
  readonly assignable = input(false);
  readonly disabled = input(false);
  readonly error = input('');
  readonly note = input('');
  readonly decide = output<LiveDecision>();

  private readonly phaseKey = computed(() => `${this.unitKey()}:${this.workflow().stage}`);
  protected readonly assignmentOpen = signal(false);
  protected readonly stages = ['Sensor inspection', 'Planner decision', 'Technician and verification'];
  protected readonly phase = computed(() => {
    const stage = this.workflow().stage;
    if (stage === 'released') return 3;
    return ['review', 'watching', 'recheck', 'follow_up'].includes(stage) ? 1 : 2;
  });
  protected readonly status = computed(() => stageLabels[this.workflow().stage]);
  protected readonly technicianStep = computed(() => technicianSteps[this.workflow().stage]);
  protected readonly inspectionLimit = computed(() => {
    const sensor = this.inspectionSensor();
    if (!sensor) return 'operating limit';
    return sensor.limit < sensor.low ? 'lower operating limit' : 'upper operating limit';
  });
  protected readonly inspectionAge = computed(() => {
    const observed = this.workflow().inspection.observed_at;
    return observed === null ? null : this.clock() - observed;
  });
  protected readonly inspectionTime = computed(() => {
    const observed = this.workflow().inspection.observed_at;
    return observed === null ? null : liveRecordedTime({ at: this.recordedAt(), hour: this.clock() }, observed);
  });
  protected readonly deadline = computed(() => {
    const { stage, due_at } = this.workflow();
    return due_at != null && (stage === 'assigned' || stage === 'working') ? liveDeadline(due_at, this.clock()) : '';
  });
  protected readonly findings = {
    confirmed: 'Suspected fault confirmed', different: 'Different fault found',
    no_fault: 'No fault found', inconclusive: 'Inconclusive',
  } as const;
  protected readonly assignmentForm = this.forms.group({
    task: this.forms.control<Types['LiveAssignment']['task']>('inspection'),
    priority: this.forms.control<Types['LiveAssignment']['priority']>('high'),
    due_in: this.forms.control(24),
  });
  protected readonly reportForm = this.forms.group({
    finding: this.forms.control<Types['LiveReport']['finding']>('inconclusive'),
    notes: ['', [Validators.required, Validators.pattern(/\S/), Validators.maxLength(800)]],
    repaired: [false],
    check: this.forms.control<Types['LiveReport']['check']>('pending'),
  });

  constructor() {
    effect(() => {
      this.phaseKey();
      this.assignmentOpen.set(false);
      this.assignmentForm.reset();
      this.reportForm.reset();
    });
  }

  protected assign() {
    if (!this.disabled() && this.assignmentForm.valid) {
      this.decide.emit({ command: 'assign', assignment: this.assignmentForm.getRawValue() });
    }
  }

  protected report() {
    if (!this.disabled() && this.reportForm.valid) {
      const report = this.reportForm.getRawValue();
      this.decide.emit({ command: 'complete', report: { ...report, notes: report.notes.trim() } });
    }
  }
}
