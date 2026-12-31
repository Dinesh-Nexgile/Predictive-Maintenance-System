import { PageRefreshDirective } from '../shared/page-refresh';
import { Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators as V } from '@angular/forms';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Types } from '../core/session';
import { FieldErrorComponent, LoadStateComponent, ProblemPanelComponent } from '../shared/display';
import { decide } from '../shared/dialog';
import { AdminPage } from './page';
import { AdminResetComponent } from '../pm/feed';

type Settings = Types['SettingView'];
type Key = keyof Types['Urgency'];
const groups: { title: string; range: string; fields: [Key, string][] }[] = [
  {
    title: 'Scoring weights',
    range: 'Whole numbers from 1 to 10.',
    fields: [
      ['time_weight', 'Time'],
      ['availability_weight', 'Availability'],
      ['importance_weight', 'Importance'],
    ],
  },
  {
    title: 'Alert thresholds',
    range: 'Whole numbers from 1 to 100, in increasing order.',
    fields: [
      ['medium', 'Medium'],
      ['high', 'High'],
      ['urgent', 'Urgent'],
    ],
  },
];
const fields = groups.flatMap((g) => g.fields);

@Component({
  selector: 'app-settings',
  imports: [
    PageRefreshDirective,
    ReactiveFormsModule,
    LoadStateComponent,
    FieldErrorComponent,
    ProblemPanelComponent,
    AdminResetComponent,
  ],
  template: `
    <header class="page-header">
      <div class="page-header-heading">
        <p class="eyebrow">Administration</p>
        <h1>Settings</h1>
      </div>
      <button type="button" appPageRefresh [disabled]="busy()">Refresh</button>
    </header>
    <app-load-state [state]="result" />
    @if (result.data(); as current) {
      <form class="panel" [formGroup]="form" (ngSubmit)="save()">
        <div class="line">
          <h2>Urgency scoring</h2>
          <span class="tag">Version {{ current.version }}</span>
        </div>
        @if (note()) {
          <p class="notice" role="status">{{ note() }}</p>
        }
        <app-problem [problem]="problem()" />
        @if (changes().length) {
          <div class="warning" role="alert">
            <h3>Review changes before saving</h3>
            @for (change of changes(); track change) {
              <p>{{ change }}</p>
            }
            <button type="button" (click)="review(current)">Keep draft on current version</button>
            <button type="button" (click)="reset(current)">Use server values</button>
          </div>
        }
        @for (group of groups; track group.title) {
          <hr />
          <h3>{{ group.title }}</h3>
          <small>{{ group.range }}</small>
          <div class="three">
            @for (item of group.fields; track item[0]) {
              <div>
                <label
                  >{{ item[1]
                  }}<input
                    type="number"
                    required
                    [formControlName]="item[0]"
                    step="1"
                    min="1"
                    [max]="item[0].endsWith('_weight') ? 10 : 100"
                /></label>
                <app-field-error [control]="form.controls[item[0]]" message="Use a whole number in range." />
              </div>
            }
          </div>
        }
        @if (form.errors?.['order']) {
          <p class="field-error" role="alert">Thresholds must increase from Medium to High to Urgent.</p>
        }
        <label
          >Reason for change<textarea rows="2" maxlength="1000" required formControlName="reason"></textarea>
        </label>
        <app-field-error [control]="form.controls.reason" message="Enter a reason." />
        <div class="actions">
          <button type="submit" class="primary" [disabled]="busy() || result.loading() || !!changes().length">
            Save settings
          </button>
          <button type="button" (click)="reset(current)">Cancel</button>
        </div>
      </form>
      @if (session.can('pm.feed.reset')) {
        <app-admin-reset />
      }
    }`,
})
export class SettingsPageComponent extends AdminPage<Settings> {
  readonly groups = groups;
  private readonly fb = inject(FormBuilder).nonNullable;
  private score(max: number) {
    return this.fb.control(1, [V.required, V.min(1), V.max(max), V.pattern(/^\d+$/)]);
  }
  readonly form = this.fb.group(
    {
      time_weight: this.score(10),
      availability_weight: this.score(10),
      importance_weight: this.score(10),
      medium: this.score(100),
      high: this.score(100),
      urgent: this.score(100),
      reason: ['', [V.required, V.pattern(/\S/)]],
    },
    {
      validators: (control) => {
        const { medium, high, urgent } = control.value;
        return medium < high && high < urgent ? null : { order: true };
      },
    },
  );
  readonly changes = signal<string[]>([]);
  private baseline?: Settings;
  constructor() {
    super('core.config.manage');
    this.form.valueChanges.pipe(takeUntilDestroyed()).subscribe(() => {
      if (this.form.dirty && this.baseline) {
        const data = {
          draft: JSON.stringify(this.form.getRawValue()),
          baseline: JSON.stringify(this.baseline),
        };
        this.session.remember(this.permission, data);
      }
    });
    void this.refresh();
  }
  async refresh() {
    if (!(await this.load(() => this.api.get('/api/v1/admin/settings/{key}', { id: 'urgency' })))) return;
    const value = this.result.data()!;
    if (!this.baseline) {
      const saved = this.session.recover(this.permission);
      if (saved?.draft) {
        this.baseline = JSON.parse(saved['baseline']);
        this.form.reset(JSON.parse(saved['draft']));
        this.form.markAsDirty();
        this.note.set('Your unsaved settings were restored. Review them before saving.');
      }
    }
    if (!this.baseline || !this.form.dirty) this.reset(value);
    else if (value.version !== this.baseline.version) {
      const before = this.baseline.value;
      const changes = fields
        .filter(([key]) => before[key] !== value.value[key])
        .map(
          ([key, name]) =>
            name +
            ' · ' +
            before[key] +
            ' → ' +
            value.value[key] +
            ' · Draft ' +
            this.form.controls[key].value,
        );
      this.changes.set(changes.length ? changes : ['Version changed. Review your draft.']);
    }
  }
  review(value: Settings) {
    this.baseline = value;
    this.changes.set([]);
    this.problem.set(null);
  }
  reset(value: Settings) {
    this.review(value);
    this.form.reset({ ...value.value, reason: '' });
    this.session.forget(this.permission);
  }
  async save() {
    if (this.form.invalid || this.changes().length || !this.baseline) {
      this.form.markAllAsTouched();
      return;
    }
    const { reason, ...value } = this.form.getRawValue();
    const version = this.baseline.version;
    const summary =
      fields.map(([key, name]) => name + ' · ' + value[key]).join('\n') + '\nReason · ' + reason;
    if (!(await decide(this.dialog, { action: 'Confirm settings', summary }))) return;
    const changed = await this.submit(
      () => this.api.put('/api/v1/admin/settings/{key}', { value, reason }, { id: 'urgency', version }),
      this.form,
    );
    if (changed) {
      this.result.data.set(changed);
      this.result.success.set(new Date().toISOString());
      this.reset(changed);
      this.note.set('Settings saved and recorded in the audit trail.');
    } else if (this.problem()?.code === 'VERSION_CONFLICT') await this.refresh();
  }
}
