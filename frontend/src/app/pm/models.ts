import {
  afterNextRender,
  ElementRef,
  Injector,
  viewChild,
  input,
  Component,
  DestroyRef,
  Signal,
  computed,
  inject,
  signal,
} from '@angular/core';
import { FormControl, ReactiveFormsModule, Validators } from '@angular/forms';
import { MAT_DIALOG_DATA, MatDialog, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { firstValueFrom } from 'rxjs';
import { HealthStore, Problem, ProblemHandler } from '../core/api';
import { SessionStore } from '../core/session';
import {
  BasisLabelComponent,
  DataTableComponent,
  FieldErrorComponent,
  LoadStateComponent,
  ProblemPanelComponent,
  SiteDatePipe,
} from '../shared/display';
import { ScopedQuery, words } from './assets';
import { ModelPage, ModelVersion, PmModelService } from './model-service';
import { display, EvaluationTableComponent } from './model-metrics';

const read = 'pm.model.read';
const activate = 'pm.model.activate';
function label(row: ModelVersion) {
  return row.code + ' · Revision ' + row.revision + (row.version !== null ? ' · Version ' + row.version : '');
}
function qualified(row: ModelVersion) {
  return row.status === 'pending' ? 'Pending' : row.qualified ? 'Qualified' : 'Blocked';
}
function eligible(row: ModelVersion) {
  return !!row.id && !!row.bundle && row.status !== 'pending' && row.qualified && row.health === 'verified';
}
function currentMethod(row: ModelVersion) {
  return row.status === 'active' && eligible(row)
    ? 'Active · trained model eligible'
    : 'Statistical fallback';
}

interface ActivationSummary {
  names: string[];
  retired: string[];
  bundle: string;
  reason: FormControl<string>;
  stale: Signal<boolean>;
  rollback: boolean;
}

@Component({
  selector: 'app-activation-dialog',
  imports: [MatDialogModule, ReactiveFormsModule, FieldErrorComponent],
  template: ` <form (submit)="$event.preventDefault(); confirm()">
    <h2 mat-dialog-title>{{ data.rollback ? 'Review rollback' : 'Review activation' }}</h2>
    <mat-dialog-content>
      <p><strong>Selected revisions</strong></p>
      <ul>
        @for (name of data.names; track name) {
          <li>{{ name }}</li>
        }
      </ul>
      <p>Bundle · {{ data.bundle }}</p>
      @if (data.retired.length) {
        <p><strong>Replaced or removed from the active selection</strong></p>
        <ul>
          @for (name of data.retired; track name) {
            <li>{{ name }}</li>
          }
        </ul>
      }
      <p>This replaces the entire active selection. Unselected profiles use statistical fallback.</p>
      <label
        >Reason for change<textarea rows="3" maxlength="1000" required [formControl]="data.reason"></textarea>
      </label>
      <app-field-error [control]="data.reason" message="Enter a reason." />
      @if (data.stale()) {
        <p role="alert" class="warning">
          Metadata changed or is unavailable. Cancel and review the current selection. Your reason will be
          kept.
        </p>
      }
    </mat-dialog-content>
    <mat-dialog-actions>
      <button type="button" mat-dialog-close>Cancel</button>
      <button type="submit" class="primary" [disabled]="data.stale()">
        {{ data.rollback ? 'Confirm rollback' : 'Confirm activation' }}
      </button>
    </mat-dialog-actions>
  </form>`,
})
export class ActivationDialogComponent {
  readonly data = inject<ActivationSummary>(MAT_DIALOG_DATA);
  readonly ref = inject(MatDialogRef<ActivationDialogComponent>);
  confirm() {
    this.data.reason.markAsTouched();
    if (this.data.stale() || this.data.reason.invalid) return;
    this.ref.close(this.data.reason.value.trim());
  }
}

@Component({
  selector: 'app-version-detail',
  imports: [SiteDatePipe, EvaluationTableComponent, BasisLabelComponent, DataTableComponent],
  template: `
    @if (version(); as v) {
      <div class="line">
        <h2>{{ label(v) }}</h2>
        <span class="tag">{{ qualified(v) }}</span>
      </div>
      <p>
        Selection · {{ words(v.status) }} · Artifact · {{ words(v.health) }} ·
        {{ route() || currentMethod(v) }}
      </p>
      <p>Trained · {{ v.trained_at | siteDate }} · Bundle · {{ v.bundle || 'Unavailable' }}</p>
      @if (v.failures.length) {
        <div class="warning">
          <strong>Failed checks</strong>
          <ul>
            @for (failure of v.failures; track $index) {
              <li>{{ failure }}</li>
            }
          </ul>
        </div>
      }
      @if (v.status === 'pending') {
        <p>Evaluation is pending. No trained results are available for this revision.</p>
      } @else {
        <h3>Independent evaluation</h3>
        <p>
          <app-basis-label basis="estimated" /> Counts include missed predictions. A missing comparison cannot
          pass a qualification check.
        </p>
        <app-evaluation-table
          title="Model and statistical comparison"
          [data]="v.metrics"
          [comparison]="v.formula"
        />
        <details [open]="v.failures.length > 0">
          <summary>Qualification targets and thresholds</summary>
          <p>
            At least 90% precision and recall, at most 0.1 false episodes per 1,000 healthy hours, longer
            warning lead and smaller median absolute error than the formula. Coverage must be 75% to 90%.
          </p>
          <p>
            Each revision needs at least ten paired independent test crossings, positive healthy hours, all
            durations and both drivers. Shared calibration, integrity and novelty checks also apply.
          </p>
          @if (gates().length) {
            <app-data-table label="Revision checks">
              <table>
                <caption>
                  Revision checks
                </caption>
                <thead>
                  <tr>
                    <th>Check</th>
                    <th>Observed</th>
                    <th>Target</th>
                    <th>Result</th>
                  </tr>
                </thead>
                <tbody>
                  @for (check of gates(); track check.label) {
                    <tr>
                      <th scope="row">{{ check.label }}</th>
                      <td>{{ check.value }}</td>
                      <td>{{ check.target }}</td>
                      <td>{{ check.result }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </app-data-table>
          }
          <app-evaluation-table title="Frozen thresholds" [data]="v.thresholds" />
          <app-evaluation-table title="Shared checks" [data]="v.shared" />
        </details>
        <details>
          <summary>Samples and calibration</summary>
          <app-evaluation-table title="Split and support counts" [data]="v.counts" />
          <app-evaluation-table title="Calibration" [data]="v.calibration" />
        </details>
        <details>
          <summary>Training data and limits</summary>
          <p>
            Trained on synthetic operating histories. Unsupported regimes and invalid inputs can make a
            prediction unavailable.
          </p>
          <app-evaluation-table title="Training data" [data]="training()" />
          <app-evaluation-table title="Training limits" [data]="v.limits" />
        </details>
      }
    }
  `,
})
export class VersionDetailComponent {
  readonly version = input.required<ModelVersion>();
  readonly route = input('');
  readonly training = computed(() =>
    Object.fromEntries(Object.entries(this.version().training).filter(([key]) => key !== 'gates')),
  );
  readonly gates = computed(() =>
    Object.entries(this.version().training['gates'] ?? {}).map(([key, value]) => {
      const gate = (value ?? {}) as Record<string, unknown>;
      return {
        label: words(key),
        value: display(gate['value']),
        target:
          [gate['operator'], gate['target']]
            .filter((v) => v != null)
            .map(display)
            .join(' ') || 'Unavailable',
        result: gate['passed'] === true ? 'Passed' : gate['passed'] === false ? 'Failed' : 'Unavailable',
      };
    }),
  );
  readonly words = words;
  readonly label = label;
  readonly qualified = qualified;
  readonly currentMethod = currentMethod;
}

@Component({
  selector: 'app-models',
  imports: [DataTableComponent, ProblemPanelComponent, LoadStateComponent, VersionDetailComponent],
  styles: [
    `
      .versions {
        min-width: 43rem;
      }
      .versions label {
        margin: 0;
        display: flex;
        min-height: 44px;
        align-items: center;
        gap: 0.5rem;
      }
      .versions input {
        width: 1.25rem;
        height: 1.25rem;
      }
      .versions button {
        white-space: normal;
      }
      .versions tr[aria-selected='true'] {
        background: var(--light);
      }
      .versions .failed {
        color: #8f2f23;
        background: #fff0e5;
      }
      .metrics-strip {
        display: flex;
        flex-wrap: wrap;
        gap: 0.8rem 1.4rem;
        margin: 1rem 0;
      }
      .metrics-strip strong {
        font-size: 1.3rem;
        color: var(--teal);
      }
      .metrics-strip span {
        display: flex;
        align-items: baseline;
        gap: 0.4rem;
      }
      .selection {
        border-left: 0.24rem solid var(--teal);
      }
    `,
  ],
  template: `
    <p class="eyebrow">Model qualification</p>
    <div class="line">
      <h1>Models</h1>
      <button type="button" [disabled]="busy() || result.loading()" (click)="refresh()">Refresh</button>
    </div>
    <p>
      Qualification is specific to each profile revision. A verified artifact can contain blocked profiles.
    </p>
    <app-load-state [state]="result" />
    <app-problem [problem]="problem()" />
    @if (note()) {
      <p role="status" class="notice">{{ note() }}</p>
    }
    @if (result.data(); as page) {
      <section class="panel">
        <h2>Profile revisions · {{ revisionCount() }}</h2>
        <small>Counts below include retained versions for rollback.</small>
        <div class="metrics-strip">
          @for (item of totals(); track item.label) {
            <span
              ><strong>{{ item.count }}</strong
              >{{ item.label }}</span
            >
          }
        </div>
        <p>
          Inspect a revision to compare predictions, sample counts and failed checks. A trained method
          requires activation and eligible inputs.
        </p>
        @if (page.items.length) {
          <app-data-table label="Profile qualification">
            <table class="versions">
              <thead>
                <tr>
                  <th>Profile</th>
                  <th>Qualification</th>
                  <th>Artifact</th>
                  <th>Selection</th>
                  <th>Detail</th>
                  @if (canActivate()) {
                    <th>Proposed release</th>
                  }
                </tr>
              </thead>
              <tbody>
                @for (row of page.items; track key(row)) {
                  <tr [attr.aria-selected]="key(row) === selected()">
                    <td>
                      <strong>{{ row.code }}</strong><small
                        >Revision {{ row.revision }} · Version {{ row.version ?? 'Pending' }}</small
                      >
                    </td>
                    <td>
                      <span class="tag" [class.failed]="qualified(row) === 'Blocked'">{{
                        qualified(row)
                      }}</span>
                      @if (row.failures.length) {
                        <small>{{ row.failures[0] }}</small>
                      }
                    </td>
                    <td>
                      {{ words(row.health) }}<small>{{ row.bundle?.slice(0, 12) || 'No bundle' }}</small>
                    </td>
                    <td>
                      {{ words(row.status) }}<small>{{ activeFor(row) }}</small>
                    </td>
                    <td>
                      <button
                        type="button"
                        [attr.aria-label]="'Inspect ' + label(row)"
                        (click)="inspect(row)"
                      >
                        Inspect
                      </button>
                    </td>
                    @if (canActivate()) {
                      <td>
                        @if (row.id && eligible(row)) {
                          <label
                            ><input
                              type="checkbox"
                              [attr.aria-label]="'Select ' + label(row)"
                              [checked]="checked().has(row.id)"
                              [disabled]="busy() || incompatible(row)"
                              (change)="choose(row, $event)"
                            />Include</label
                          >
                        } @else {
                          <small>Ineligible</small>
                        }
                      </td>
                    }
                  </tr>
                }
              </tbody>
            </table>
          </app-data-table>
        } @else {
          <p>No profile revisions are registered.</p>
        }
      </section>
      @if (canActivate()) {
        <section class="panel selection">
          <h2>Activate or roll back</h2>
          <p>
            Select qualified revisions from a single verified bundle. To roll back, select the retained
            versions to restore. Include every revision that should remain active.
          </p>
          <p>
            Selected · {{ checked().size }} · Current digest ·
            {{ page.active_digest || 'No active selection' }}
          </p>
          @if (stale() && checked().size) {
            <p class="warning" role="alert">
              The selection changed or needs review. Check the latest status and resolve any failed checks
              before continuing.
            </p>
            <button
              type="button"
              [disabled]="busy() || !eligibleSelection() || !!result.problem()"
              (click)="review()"
            >
              Use current digest
            </button>
          }
          <div class="actions">
            <button
              class="primary"
              type="button"
              [disabled]="busy() || !checked().size || stale()"
              (click)="confirm()"
            >
              {{ rollback() ? 'Review rollback' : 'Review activation' }}
            </button>
            <button type="button" [disabled]="busy() || !checked().size" (click)="clear()">
              Clear selection
            </button>
          </div>
        </section>
      }
      @if (selected()) {
        <section class="panel" #inspection tabindex="-1" aria-label="Version details">
          <app-load-state [state]="detail" />
          @if (detail.data(); as item) {
            <app-version-detail [version]="item" [route]="activeFor(item)" />
          }
          <div class="actions"><button type="button" (click)="close()">Close details</button></div>
        </section>
      }
    }
  `,
})
export class ModelPageComponent {
  private readonly api = inject(PmModelService);
  private readonly health = inject(HealthStore);
  private readonly session = inject(SessionStore);
  private readonly owner = inject(DestroyRef);
  private readonly errors = inject(ProblemHandler);
  private readonly dialog = inject(MatDialog);
  private readonly injector = inject(Injector);
  private readonly inspection = viewChild<ElementRef<HTMLElement>>('inspection');
  readonly result = new ScopedQuery<ModelPage>(read);
  readonly detail = new ScopedQuery<ModelVersion>(read);
  readonly busy = signal(false);
  readonly selected = signal('');
  readonly checked = signal(new Set<string>());
  readonly baseline = signal<string | null>(null);
  readonly problem = signal<Problem | null>(null);
  readonly note = signal('');
  readonly reason = new FormControl('', {
    nonNullable: true,
    validators: [Validators.required, Validators.pattern(/\S/), Validators.maxLength(1000)],
  });
  readonly canActivate = computed(() => this.session.can(activate));
  readonly revisionCount = computed(
    () => new Set(this.result.data()?.items.map((row) => row.profile_id)).size,
  );
  readonly active = computed(
    () =>
      new Map(
        this.result
          .data()
          ?.items.filter((v) => v.status === 'active' && eligible(v))
          .map((v) => [v.profile_id, v]),
      ),
  );
  activeFor(row: ModelVersion) {
    const active = this.active().get(row.profile_id);
    return active && active.id !== row.id ? 'Profile uses version ' + active.version : currentMethod(row);
  }
  readonly chosen = computed(
    () => this.result.data()?.items.filter((v) => v.id && this.checked().has(v.id)) ?? [],
  );
  readonly rollback = computed(() => this.chosen().some((v) => v.status === 'retired'));
  readonly eligibleSelection = computed(() => {
    const items = this.chosen();
    return (
      !!items.length &&
      items.length === this.checked().size &&
      items.every(eligible) &&
      new Set(items.map((v) => v.bundle)).size === 1
    );
  });
  readonly stale = computed(
    () =>
      !!this.result.problem() ||
      !this.eligibleSelection() ||
      this.baseline() !== this.result.data()?.active_digest,
  );
  readonly totals = computed(() => {
    const rows = this.result.data()?.items ?? [];
    return ['Qualified', 'Blocked', 'Pending', 'Active'].map((label) => ({
      label,
      count: rows.filter((r) => (label === 'Active' ? r.status === 'active' : qualified(r) === label)).length,
    }));
  });
  readonly label = label;
  readonly words = words;
  readonly qualified = qualified;
  readonly currentMethod = currentMethod;
  readonly eligible = eligible;
  private retry?: { body: string; key: string };
  private readonly epoch = this.session.epoch();
  private current() {
    return !this.owner.destroyed && this.epoch === this.session.epoch() && this.session.can(read);
  }
  constructor() {
    this.reason.valueChanges.pipe(takeUntilDestroyed()).subscribe(() => this.remember());
    const saved = this.session.recover(activate);
    if (saved) {
      this.checked.set(new Set(JSON.parse(saved['ids'])));
      this.baseline.set(saved['digest'] ?? null);
      this.reason.setValue(saved['reason'], { emitEvent: false });
      this.note.set('Review your restored selection and reason before confirming.');
    }
    void this.refresh();
    const tick = () => {
      if (
        !document.hidden &&
        this.current() &&
        !this.busy() &&
        !this.result.loading() &&
        !this.detail.loading()
      )
        void this.refresh(true);
    };
    const timer = setInterval(tick, 3000);
    document.addEventListener('visibilitychange', tick);
    this.owner.onDestroy(() => {
      document.removeEventListener('visibilitychange', tick);
      clearInterval(timer);
      this.result.clear();
      this.detail.clear();
    });
  }
  key(row: ModelVersion) {
    return row.id ?? row.profile_id + '-' + row.revision;
  }
  async refresh(background = false) {
    if (!this.current()) return;
    const ok = await this.result.read(async (signal) => {
      const page = await this.api.versions(signal, background);
      while (page.next_cursor) {
        const next = await this.api.versions(signal, background, page.next_cursor);
        if (next.active_digest !== page.active_digest) throw new Error('Selection changed while loading.');
        page.items.push(...next.items);
        page.next_cursor = next.next_cursor;
      }
      page.items.sort(
        (a, b) =>
          a.code.localeCompare(b.code) || b.revision - a.revision || (b.version ?? 0) - (a.version ?? 0),
      );
      return page;
    });
    if (!ok) {
      if (!this.result.data()) {
        this.close();
      }
      return;
    }
    if (this.selected()) {
      const version = this.result.data()?.items.find((v) => this.key(v) === this.selected());
      if (version) await this.inspect(version, background, false);
      else this.close();
    }
  }
  async inspect(value: ModelVersion, background = false, focus = true) {
    const key = this.key(value);
    if (key !== this.selected()) this.detail.clear();
    this.selected.set(key);
    if (focus) afterNextRender(() => this.inspection()?.nativeElement.focus(), { injector: this.injector });
    const id = value.id;
    if (id) await this.detail.read((signal) => this.api.detail(id, signal, background));
    else this.detail.data.set(value);
  }
  close() {
    this.selected.set('');
    this.detail.clear();
  }
  incompatible(row: ModelVersion) {
    return (
      !this.checked().has(row.id ?? '') &&
      (this.checked().size >= 20 || this.chosen().some((v) => v.bundle !== row.bundle || v.code === row.code))
    );
  }
  choose(row: ModelVersion, event: Event) {
    if (!row.id || !eligible(row) || !this.canActivate() || this.incompatible(row) || this.busy()) return;
    const ids = new Set(this.checked());
    if (!ids.size) this.baseline.set(this.result.data()!.active_digest);
    if ((event.target as HTMLInputElement).checked) ids.add(row.id);
    else ids.delete(row.id);
    this.checked.set(ids);
    this.note.set('');
    this.problem.set(null);
    if (!ids.size) this.clear();
    else this.remember();
  }
  private remember() {
    if (!this.checked().size || !this.canActivate()) return;
    this.session.remember(activate, {
      ids: JSON.stringify([...this.checked()]),
      digest: this.baseline() ?? '',
      reason: this.reason.value,
    });
  }
  clear() {
    this.checked.set(new Set());
    this.baseline.set(null);
    this.reason.reset();
    this.session.forget(activate);
    this.problem.set(null);
    this.retry = undefined;
  }
  review() {
    this.baseline.set(this.result.data()?.active_digest ?? null);
    this.problem.set(null);
    this.remember();
  }
  async confirm() {
    if (!this.current() || this.stale() || !this.canActivate() || this.busy()) return;
    const ids = this.chosen().map((v) => v.id!);
    const expected = this.baseline()!;
    const data: ActivationSummary = {
      names: this.chosen().map(label),
      bundle: this.chosen()[0].bundle!,
      rollback: this.rollback(),
      reason: this.reason,
      stale: this.stale,
      retired: this.result
        .data()!
        .items.filter((row) => row.status === 'active' && !this.checked().has(row.id ?? ''))
        .map(label),
    };
    const reason = await firstValueFrom(
      this.dialog.open(ActivationDialogComponent, { data, width: '34rem' }).afterClosed(),
    );
    if (!reason || !this.current() || this.stale() || this.busy() || !this.canActivate()) return;
    this.busy.set(true);
    this.problem.set(null);
    this.note.set('');
    const body = JSON.stringify([ids, reason, expected]);
    if (this.retry?.body !== body) this.retry = { body, key: crypto.randomUUID() };
    try {
      await this.api.activate(ids, reason, expected, this.retry.key);
      if (!this.current()) return;
      this.clear();
      this.note.set('Selection accepted. Check the current revisions below.');
      await this.health.read().catch(() => {});
    } catch (error) {
      if (!this.current()) return;
      const problem = this.errors.parse(error);
      this.problem.set(problem);
      if (problem.status === 409) this.baseline.set(null);
    } finally {
      if (this.current()) await this.refresh();
      this.busy.set(false);
    }
  }
}
