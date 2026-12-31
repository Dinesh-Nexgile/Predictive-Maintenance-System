import { PageRefreshDirective } from '../shared/page-refresh';
import { Component, DestroyRef, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormControl, FormRecord, ReactiveFormsModule } from '@angular/forms';
import { Types } from '../core/session';
import {
  DataTableComponent,
  FieldErrorComponent,
  LoadStateComponent,
  ProblemPanelComponent,
} from '../shared/display';
import { decide } from '../shared/dialog';
import { recordLabel } from '../shared/record-label';
import { AdminPage } from './page';

type Master = Types['MasterPage'];
type Row = Types['MasterRow'];
type Field = Types['MasterField'];
type Reference = { id: string; label: string };
const resources = [
  'sites',
  'fleets',
  'equipment_types',
  'groups',
  'reporting_groups',
  'assets',
  'component_types',
  'components',
  'signal_types',
  'signals',
  'conditions',
  'rules',
  'expected_bands',
  'thresholds',
];
function title(name: string) {
  return name.charAt(0).toUpperCase() + name.slice(1).replaceAll('_', ' ');
}
function encode(value: unknown) {
  return value === null || value === undefined
    ? ''
    : typeof value === 'object'
      ? JSON.stringify(value)
      : String(value);
}
function describe(row: Row) {
  const labels = ['tag', 'code', 'name'].map((k) => recordLabel(encode(row.values[k]))).filter(Boolean);
  return [...new Set(labels)].join(' · ') || `Configuration record · Version ${row.version}`;
}
function displayValue(value: unknown) {
  return recordLabel(encode(value)) || 'Empty';
}
function decode(field: Field, value: string) {
  const raw = value.trim();
  if (!raw) return null;
  if (field.type === 'json') return JSON.parse(raw);
  if (field.type === 'integer' || field.type === 'real') return Number(raw);
  return raw;
}
function choices(field: Field) {
  return ['is_required', 'in_scope'].includes(field.name) ? ['1', '0'] : field.choices;
}
function validate(field: Field, value: string) {
  if (!value.trim()) return field.required ? { required: true } : null;
  const allowed = choices(field);
  if (allowed.length && !allowed.includes(value)) return { server: 'Select one of the listed values.' };
  try {
    const parsed = decode(field, value);
    if (field.type === 'integer' && !Number.isSafeInteger(parsed)) return { server: 'Enter a whole number.' };
    if (field.type === 'real' && !Number.isFinite(parsed)) return { server: 'Enter a finite number.' };
    if (parsed === null && field.required) return { required: true };
  } catch {
    return { server: 'Enter valid JSON.' };
  }
  return null;
}

@Component({
  selector: 'app-master-data',
  imports: [
    PageRefreshDirective,
    ReactiveFormsModule,
    LoadStateComponent,
    FieldErrorComponent,
    DataTableComponent,
    ProblemPanelComponent,
  ],
  template: `
    <header class="page-header">
      <div class="page-header-heading">
        <p class="eyebrow">Administration</p>
        <h1>Master data</h1>
      </div>
      <button type="button" appPageRefresh [disabled]="busy()">Refresh</button>
    </header>
    <p>Manage equipment configuration. Records in use are protected.</p>
    <div class="actions">
      <label
        >Resource<select [value]="resource" [disabled]="editing() || busy()" (change)="change($event)">
          @for (name of resources; track name) {
            <option [value]="name">{{ title(name) }}</option>
          }
        </select></label
      >
      @if (result.data()) {
        <button class="primary" type="button" (click)="open()" [disabled]="editing() || result.loading()">
          New record
        </button>
      }
    </div>
    <app-load-state [state]="result" />
    @if (note()) {
      <p class="notice" role="status">{{ note() }}</p>
    }
    <app-problem [problem]="problem()" />
    @if (result.data(); as page) {
      @if (editing()) {
        <form class="panel" [formGroup]="form" (ngSubmit)="save(page)">
          <div class="line">
            <h2>{{ baseline ? 'Edit record' : 'Create record' }} · {{ title(resource) }}</h2>
            @if (baseline) {
              <span class="tag">Version {{ baseline.version }}</span>
            }
          </div>
          @if (conflict()) {
            <div role="alert" class="warning">
              <h3>Review the current record</h3>
              @if (current(); as latest) {
                <p>The server has version {{ latest.version }}. Your input is kept below.</p>
                @for (field of page.fields; track field.name) {
                  @if (encode(latest.values[field.name]) !== form.controls[field.name].value) {
                    <p>
                      {{ title(field.name) }} · Server {{ displayValue(latest.values[field.name]) }} ·
                      Draft {{ displayValue(form.controls[field.name].value) }}
                    </p>
                  }
                }
                @if (!latest.frozen) {
                  <button type="button" (click)="review(latest)">Keep draft on current version</button>
                  <button type="button" (click)="open(latest)">Use server values</button>
                } @else {
                  <p>This record is now protected. Cancel to return.</p>
                }
              } @else {
                <p>The original record is unavailable. Review your input and cancel.</p>
              }
            </div>
          }
          <div class="pm-fields">
            @for (field of page.fields; track field.name) {
              <div>
                <label
                  >{{ title(field.name) }}{{ field.required ? ' *' : '' }}
                  @if (field.resource; as related) {
                    <select [formControlName]="field.name">
                      <option value="">Choose {{ title(related) }}</option>
                      @for (item of references()[related]; track item.id) {
                        <option [value]="item.id">{{ item.label }}</option>
                      }
                    </select>
                  } @else if (choices(field).length) {
                    <select [formControlName]="field.name">
                      <option value="">Choose a value</option>
                      @for (option of choices(field); track option) {
                        <option [value]="option">{{ option }}</option>
                      }
                    </select>
                  } @else if (field.type === 'json') {
                    <textarea [formControlName]="field.name" rows="4" spellcheck="false"></textarea>
                  } @else {
                    <input
                      [formControlName]="field.name"
                      [attr.inputmode]="
                        field.type === 'integer' ? 'numeric' : field.type === 'real' ? 'decimal' : null
                      "
                    />
                  }
                </label>
                <app-field-error [control]="form.controls[field.name]" />
                <small>{{ field.type === 'json' ? 'JSON' : title(field.type) }}</small>
              </div>
            }
          </div>
          <small>* Required</small>
          @if (waiting()) {
            <p role="status">Loading reference data…</p>
          }
          @if (referenceError()) {
            <button type="button" (click)="referencesFor(page)">Retry reference data</button>
          }
          <div class="actions">
            <button
              class="primary"
              [disabled]="busy() || waiting() || conflict() || referenceError() || result.loading()"
              type="submit"
            >
              Save record
            </button>
            <button type="button" [disabled]="busy()" (click)="cancel()">Cancel</button>
          </div>
        </form>
      }
      <section class="panel">
        <div class="line">
          <h2>{{ title(resource) }}</h2>
          <span class="tag">{{ page.total }} total</span>
        </div>
        <app-data-table [label]="title(resource)">
          <table>
            <thead>
              <tr>
                <th>Record</th>
                <th>Configuration</th>
                <th>Version</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              @for (row of page.items; track row.id) {
                <tr>
                  <td>{{ describe(row) }}</td>
                  <td>
                    <details>
                      <summary>Show fields</summary>
                      @for (field of page.fields; track field.name) {
                        <p>
                          <strong>{{ title(field.name) }}</strong> ·
                          {{ displayValue(row.values[field.name]) }}
                        </p>
                      }
                    </details>
                  </td>
                  <td>{{ row.version }}</td>
                  <td>
                    @if (row.frozen) {
                      <span class="tag">Protected</span>
                    } @else {
                      <button
                        type="button"
                        [disabled]="editing() || busy() || result.loading()"
                        (click)="open(row)"
                        [attr.aria-label]="'Edit ' + describe(row)"
                      >
                        Edit
                      </button>
                    }
                  </td>
                </tr>
              } @empty {
                <tr>
                  <td colspan="4">No configured records.</td>
                </tr>
              }
            </tbody>
          </table>
        </app-data-table>
        <div class="actions">
          <button [disabled]="editing() || !previous.length || result.loading()" (click)="back()">
            Previous
          </button>
          <button
            [disabled]="editing() || !page.next_cursor || result.loading()"
            (click)="next(page.next_cursor)"
          >
            Next
          </button>
        </div>
      </section>
    } @else if (editing() && !result.loading()) {
      <button (click)="cancel()">Discard draft</button>
    }
  `,
})
export class MasterDataPageComponent extends AdminPage<Master> {
  readonly resources = resources;
  readonly title = title;
  readonly choices = choices;
  readonly describe = describe;
  readonly encode = encode;
  readonly displayValue = displayValue;
  readonly form = new FormRecord<FormControl<string>>({});
  readonly editing = signal(false);
  readonly conflict = signal(false);
  readonly waiting = signal(false);
  readonly referenceError = signal(false);
  readonly references = signal<Record<string, Reference[]>>({});
  private readonly destroy = inject(DestroyRef);
  private refVersion = 0;
  private retry?: { key: string; payload: string };
  baseline?: Row;
  resource = 'sites';
  cursor = '';
  previous: string[] = [];
  constructor() {
    super('pm.master.manage');
    const saved = this.session.recover(this.permission);
    if (saved && resources.includes(saved['resource'])) {
      this.resource = saved['resource'];
      this.cursor = saved['cursor'];
      this.previous = JSON.parse(saved['previous']);
    }
    this.form.valueChanges.pipe(takeUntilDestroyed()).subscribe(() => {
      if (this.editing() && this.form.dirty) this.remember();
    });
    void this.refresh();
  }
  private remember() {
    this.session.remember(this.permission, {
      resource: this.resource,
      cursor: this.cursor,
      previous: JSON.stringify(this.previous),
      draft: JSON.stringify(this.form.getRawValue()),
      baseline: JSON.stringify(this.baseline ?? null),
    });
  }
  current() {
    return this.result.data()?.items.find((r) => r.id === this.baseline?.id);
  }
  async refresh() {
    const ok = await this.load(() =>
      this.api.get('/api/v1/pm/master/{resource}', {
        id: this.resource,
        query: this.cursor ? { cursor: this.cursor } : {},
      }),
    );
    if (!ok) return;
    const saved = this.session.recover(this.permission);
    if (saved && !this.editing() && saved['resource'] === this.resource) {
      this.open(JSON.parse(saved['baseline']) ?? undefined, JSON.parse(saved['draft']));
      this.note.set('Your unsaved draft was restored. Review it before saving.');
    }
    if (this.baseline && (this.current()?.version !== this.baseline.version || this.current()?.frozen))
      this.conflict.set(true);
  }
  change(event: Event) {
    if (this.editing()) return;
    this.resource = (event.target as HTMLSelectElement).value;
    this.previous = [];
    this.cursor = '';
    this.note.set('');
    this.problem.set(null);
    this.reload();
  }
  next(cursor: string | null) {
    if (!cursor) return;
    this.previous.push(this.cursor);
    this.cursor = cursor;
    this.reload();
  }
  back() {
    this.cursor = this.previous.pop() ?? '';
    this.reload();
  }
  private reload() {
    this.result.clear();
    void this.refresh();
  }
  open(row?: Row, draft?: Record<string, string>) {
    const page = this.result.data();
    if (!page || row?.frozen) return;
    this.editing.set(false);
    this.baseline = row;
    this.note.set('');
    this.problem.set(null);
    this.conflict.set(false);
    for (const key of Object.keys(this.form.controls)) this.form.removeControl(key);
    for (const field of page.fields) {
      const raw = draft?.[field.name] ?? encode(row?.values[field.name]);
      this.form.addControl(
        field.name,
        new FormControl(raw, { nonNullable: true, validators: (control) => validate(field, control.value) }),
      );
    }
    this.form.markAsPristine();
    this.editing.set(true);
    if (draft) this.form.markAsDirty();
    else this.session.forget(this.permission);
    void this.referencesFor(page);
  }
  async referencesFor(page: Master) {
    const token = ++this.refVersion;
    this.references.set({});
    this.waiting.set(true);
    this.referenceError.set(false);
    this.problem.set(null);
    const lookups = new Set(page.fields.map((field) => field.resource).filter(Boolean));
    const refs: Record<string, Reference[]> = {};
    try {
      for (const name of lookups) {
        if (!name) continue;
        refs[name] = [];
        let cursor: string | null = null;
        do {
          const response: Master = await this.api.get('/api/v1/pm/master/{resource}', {
            id: name,
            query: { limit: '200', ...(cursor ? { cursor } : {}) },
          });
          if (token !== this.refVersion || this.destroy.destroyed) return;
          for (const row of response.items) refs[name].push({ id: row.id, label: describe(row) });
          cursor = response.next_cursor;
        } while (cursor);
      }
      this.references.set(refs);
    } catch (error) {
      if (token !== this.refVersion) return;
      this.referenceError.set(true);
      this.problem.set(this.errors.parse(error));
    } finally {
      if (token === this.refVersion) this.waiting.set(false);
    }
  }
  review(current: Row) {
    if (current.frozen) return;
    this.baseline = current;
    this.conflict.set(false);
    this.problem.set(null);
    this.remember();
  }
  cancel() {
    this.refVersion++;
    this.baseline = undefined;
    this.editing.set(false);
    this.conflict.set(false);
    this.problem.set(null);
    this.references.set({});
    this.note.set('');
    this.form.reset();
    this.session.forget(this.permission);
    this.retry = undefined;
  }
  async save(page: Master) {
    if (
      this.busy() ||
      this.conflict() ||
      this.referenceError() ||
      this.waiting() ||
      this.result.loading() ||
      !this.editing()
    )
      return;
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const row = this.baseline;
    const values: Record<string, unknown> = {};
    const raw = this.form.getRawValue();
    for (const field of page.fields) {
      const v = decode(field, raw[field.name]);
      if (row ? encode(row.values[field.name]) !== encode(v) : v !== null) values[field.name] = v;
    }
    if (!Object.keys(values).length) {
      this.note.set('No changes to save.');
      return;
    }
    const summary =
      title(this.resource) +
      ' · ' +
      (row ? describe(row) : 'New record') +
      '\n' +
      Object.entries(values)
        .map(([key, value]) => title(key) + ' · ' + displayValue(value))
        .join('\n');
    if (!(await decide(this.dialog, { action: 'Confirm record', summary }))) return;
    if (this.conflict() || this.baseline !== row || this.destroy.destroyed) return;
    const payload = JSON.stringify([this.resource, row?.id, row?.version, values]);
    if (this.retry?.payload !== payload) this.retry = { payload, key: crypto.randomUUID() };
    const params = { id: this.resource, version: row?.version, key: this.retry.key };
    const saved = await this.submit(
      () =>
        row
          ? this.api.patch('/api/v1/pm/master/{resource}', { id: row.id, values }, params)
          : this.api.post('/api/v1/pm/master/{resource}', { values }, params),
      this.form,
    );
    if (saved) {
      this.cancel();
      this.note.set('Record saved · ' + describe(saved));
      await this.refresh();
    } else if (row && this.problem()?.status === 409) {
      this.conflict.set(true);
      await this.refresh();
    }
  }
}
