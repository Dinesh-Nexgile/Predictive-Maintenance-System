import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, DestroyRef, inject, Injectable, input, signal } from '@angular/core';
import { MatDialog } from '@angular/material/dialog';
import { Router, RouterLink } from '@angular/router';
import { FormControl, ReactiveFormsModule } from '@angular/forms';
import { ApiClient, HealthStore, Problem, ProblemHandler } from '../core/api';
import { SessionStore, Types } from '../core/session';
import { SiteDatePipe, ProblemPanelComponent } from '../shared/display';
import { decide } from '../shared/dialog';
import { ALL_EQUIPMENT_FIXTURE } from './equipment-domains';

type Feed = Types['FeedView'];
type Action = 'pause' | 'start' | 'speed' | 'pause-points' | 'reset' | 'demo-mode' | 'load-dataset' | 'quick-assessment' | 'repair' | 'refresh-playback';
type CommandValue = string | number | boolean | { action: 'verify'; job_id: string };

const fixtureNames: Readonly<Record<string, string>> = {
  june: 'June fleet',
  factory: 'Factory',
  air: 'Aviation',
  marine: 'Marine',
  'land-extra': 'Additional land equipment',
  [ALL_EQUIPMENT_FIXTURE]: 'All equipment',
};

export function datasetName(fixture: string | null | undefined) {
  return fixture ? fixtureNames[fixture] ?? fixture : 'Current dataset';
}

@Injectable()
export class FeedService {
  private readonly session = inject(SessionStore);
  private readonly api = inject(ApiClient);
  private readonly errors = inject(ProblemHandler);
  private readonly health = inject(HealthStore);
  private readonly router = inject(Router);
  private readonly owner = inject(DestroyRef);
  private readonly epoch = this.session.epoch();
  readonly view = signal<Feed | null>(null);
  readonly success = signal<string | null>(null);
  readonly problem = signal<Problem | null>(null);
  readonly commandError = signal<Problem | null>(null);
  readonly pending = signal<Action | null>(null);
  readonly resetStatus = signal<string | null>(null);
  readonly loading = signal(false);
  readonly now = signal(Date.now());
  private runningSince = 0;
  private retry?: { payload: string; key: string };
  readonly control = computed(() => this.session.can('pm.feed.control') && !!this.view()?.can_control);
  readonly reset = computed(
    () => !!this.view()?.can_reset && (this.control() || this.session.can('pm.feed.reset')),
  );
  readonly blocked = computed(
    () => !!this.pending() || !!this.problem() || this.loading() || !!this.view()?.pending,
  );
  readonly intervalPending = computed(() => {
    const current = this.view();
    return !!current && current.committed_seq !== current.processed_seq;
  });
  readonly intervalReady = computed(() =>
    this.view()?.state === 'paused' && !this.intervalPending() && !this.blocked(),
  );
  readonly lost = computed(() => {
    const current = this.view();
    if (current?.state !== 'running') return false;
    return (
      this.now() - (current.last_contact ? Date.parse(current.last_contact) : this.runningSince) >= 10000
    );
  });
  constructor() {
    const timer = setInterval(() => this.now.set(Date.now()), 1000);
    this.owner.onDestroy(() => clearInterval(timer));
  }
  private valid() {
    return this.epoch === this.session.epoch() && !this.owner.destroyed;
  }
  changedRun(resetMessage?: string) {
    if (!this.valid()) return;
    const path = this.router.url.split('?')[0];
    this.view.set(null);
    this.health.status.set(null);
    this.session.end('anonymous', resetMessage ?? 'The demo changed. Sign in to load the new run.', true);
    if (resetMessage && (path === '/pm/playback' || path === '/pm/playback/supervised' || path === '/pm/playback/visualization'))
      this.session.demoResume.set(path);
    void this.router.navigateByUrl('/login', { replaceUrl: true });
  }
  accept(next: Feed) {
    if (!this.valid()) return;
    const before = this.view();
    if (before && before.run_id !== next.run_id) {
      this.changedRun();
      return;
    }
    if (before && before.version > next.version) return;
    if (next.state === 'running' && before?.state !== 'running') this.runningSince = Date.now();
    this.view.set(next);
    if (next.clock && this.health.status())
      this.health.status.update((h) => h && { ...h, synthetic_at: next.clock! });
    this.success.set(new Date().toISOString());
    this.problem.set(null);
  }
  fail(error: unknown) {
    if (!this.valid()) return;
    const problem = this.errors.parse(error);
    if (this.pending() === 'reset' && problem.code === 'DEMO_RESETTING') return;
    if (![0, 502, 503, 504].includes(problem.status) || problem.code === 'DEMO_RESETTING')
      this.view.set(null);
    this.problem.set(problem);
  }
  async refresh(admin = false) {
    if (!this.valid() || this.loading()) return;
    this.loading.set(true);
    try {
      this.accept(await this.api.get('/api/v1/pm/feed', { query: admin ? { admin: 'true' } : {} }));
    } catch (error) {
      this.fail(error);
    } finally {
      this.loading.set(false);
    }
  }
  async pause() {
    const opened = this.view();
    if (!this.valid() || !this.control() || this.blocked() || opened?.state !== 'running') return;
    this.commandError.set(null);
    await this.refresh();
    const before = this.view();
    if (before?.run_id !== opened.run_id || before.state !== 'running' || this.blocked()) return;
    await this.command('pause');
    // A sensor batch can commit between the status read and the pause. Only
    // retry a pause on the same running feed, never a reset or a switch.
    const latest = this.view();
    if (this.commandError()?.code !== 'VERSION_CONFLICT' || latest?.run_id !== before.run_id ||
        this.blocked() || !this.control()) return;
    if (latest.state === 'paused') {
      this.commandError.set(null);
    } else if (latest.committed_seq != null && before.committed_seq != null &&
               latest.version - before.version === latest.committed_seq - before.committed_seq &&
               latest.version > before.version) {
      await this.command('pause');
    }
  }
  async command(action: Action, value?: CommandValue, admin = false, approved?: Feed) {
    const current = this.view();
    if (!current || !this.valid() || this.blocked() || !(action === 'reset' ? this.reset() : this.control()))
      return;
    if ((action === 'quick-assessment' || action === 'repair' || action === 'load-dataset') && !this.intervalReady())
      return;
    if (action === 'demo-mode' && current.demo_mode === value) return;
    if (approved && (approved.version !== current.version || approved.run_id !== current.run_id)) {
      this.commandError.set({
        status: 409,
        code: 'VERSION_CONFLICT',
        title: 'The simulation changed. Review the current dataset and confirm again.',
      });
      await this.refresh(admin);
      return;
    }
    this.pending.set(action);
    this.commandError.set(null);
    const body = { run_id: current.run_id, expected_version: current.version };
    const payload = JSON.stringify([action, value, body]);
    if (this.retry?.payload !== payload) this.retry = { payload, key: crypto.randomUUID() };
    const params = { key: this.retry.key, version: current.version };
    const domain = value === 'land' || value === 'factory' || value === 'air' || value === 'marine' ? value : undefined;
    try {
      switch (action) {
        case 'demo-mode':
          if (value !== 'synthetic_fallback' && value !== 'trained_models') return;
          this.accept(
            await this.api.put('/api/v1/pm/feed/demo-mode', { ...body, mode: value }, params),
          );
          break;
        case 'reset': {
          const target = typeof value === 'string' && value ? value : current.fixture;
          const name = target ? datasetName(target) : 'the demo dataset';
          const switching = !!value && target !== current.fixture;
          this.resetStatus.set(`${switching ? 'Loading' : 'Resetting'} ${name}… The previous run is being archived.`);
          const receipt = await this.api.post(
            '/api/v1/pm/feed/reset',
            { ...body, confirm: true, ...(value ? { fixture: String(value) } : {}) },
            params,
          );
          if (receipt.signed_out)
            this.changedRun(`${name} ${switching ? 'loaded' : 'reset'}. Sign in to open the new run.`);
          break;
        }
        case 'speed':
          if (value !== 1 && value !== 2 && value !== 4) return;
          this.accept(await this.api.put('/api/v1/pm/feed/speed', { ...body, speed: value }, params));
          break;
        case 'pause-points':
          this.accept(
            await this.api.put('/api/v1/pm/feed/pause-points', { ...body, enabled: !!value }, params),
          );
          break;
        case 'pause':
          this.accept(await this.api.post('/api/v1/pm/feed/pause', body, params));
          break;
        case 'start':
          this.accept(await this.api.post('/api/v1/pm/feed/start', body, params));
          break;
        case 'load-dataset':
          if (!domain) return;
          this.accept(await this.api.put('/api/v1/pm/feed/dataset', { ...body, domain }, params));
          break;
        case 'refresh-playback':
          this.accept(await this.api.post('/api/v1/pm/feed/playback/refresh', body, params));
          break;
        case 'quick-assessment':
          this.accept(await this.api.post('/api/v1/pm/feed/quick-assessment', {
            ...body,
            ...(domain ? { domain } : {}),
          }, params));
          break;
        case 'repair': {
          const repair: Pick<Types['RepairCommand'], 'action' | 'job_id'> | undefined =
            typeof value === 'object' ? value
            : value === 'advance_to_booking' || value === 'verify' || value === 'resume' ? { action: value }
            : undefined;
          if (!repair) return;
          this.accept(await this.api.post('/api/v1/pm/feed/quick-assessment/repair', { ...body, ...repair }, params));
          break;
        }
      }
      this.retry = undefined;
    } catch (error) {
      if (!this.valid()) return;
      this.commandError.set(this.errors.parse(error));
      await this.refresh(admin);
    } finally {
      if (action === 'reset') this.resetStatus.set(null);
      this.pending.set(null);
    }
  }
}

@Component({
  selector: 'app-demo-mode',
  styles: [`
    :host { display: block; min-width: 0; }
    fieldset { min-width: 0; margin: 0; padding: 0; border: none; }
    legend { padding: 0; font-size: var(--minor-heading-size); font-weight: 600; }
    .actions {
      display: flex; flex-wrap: wrap; width: fit-content; max-width: 100%; padding: .2rem;
      gap: .2rem; background: #e5edf4; border-radius: .65rem; margin: .55rem 0 .45rem;
    }
    .actions button { min-height: 2.1rem; font-size: .84rem; flex: auto; background: transparent; border: 0; color: var(--slate); }
    .actions button:enabled:hover { background: white; }
    .actions button[aria-pressed=true] { color: white; background: var(--teal); box-shadow: var(--panel-shadow); }
    .mode-info { font-size: var(--text-small-size); margin: .25rem 0 0; color: var(--slate); }
    .mode-info strong { color: var(--teal); }
  `],
  template: `
    @if (feed.view(); as current) {
      @if (feed.control()) {
        <fieldset>
          <legend>Demo mode</legend>
          <div class="actions">
            <button
              type="button"
              [class.primary]="current.demo_mode === 'synthetic_fallback'"
              [attr.aria-pressed]="current.demo_mode === 'synthetic_fallback'"
              [disabled]="feed.blocked() || locked() || current.state !== 'paused'"
              (click)="feed.command('demo-mode', 'synthetic_fallback')"
            >Synthetic fallback</button>
            <button
              type="button"
              [class.primary]="current.demo_mode === 'trained_models'"
              [attr.aria-pressed]="current.demo_mode === 'trained_models'"
              [disabled]="feed.blocked() || locked() || current.state !== 'paused'"
              (click)="feed.command('demo-mode', 'trained_models')"
            >Trained models</button>
          </div>
          @if (locked() || current.state !== 'paused') {
            <small>Pause the simulation to change demo mode.</small>
          } @else {
            <small>Changing mode reassesses the current simulated readings.</small>
          }
        </fieldset>
      }
      @if (current.demo_mode) {
        <p class="mode-info" role="status">
          @if (current.demo_mode === 'trained_models') {
            <strong>Active mode · Trained models</strong> · synthetic demo readings
          } @else {
            <strong>Active mode · Synthetic fallback</strong> · statistical detection and forecasts
          }
        </p>
      }
    }
  `,
})
export class DemoModeComponent {
  readonly feed = inject(FeedService);
  readonly locked = input(false);
}

@Component({
  selector: 'app-reset-action',
  imports: [NgTemplateOutlet, ReactiveFormsModule],
  styles: `
    .reset-actions {
      align-items: end;
    }
    .reset-actions > label {
      margin-block-end: 0;
    }
    .reset-actions > button.danger {
      min-block-size: var(--field-min-height);
    }
    .compact-reset {
      margin-block-start: 0.65rem;
    }
    .compact-reset > label {
      margin: 0;
    }
    .compact-reset > button.danger {
      border-color: var(--danger);
      background: var(--danger);
      color: #fff;
    }
    .compact-reset > button.danger:enabled:hover {
      border-color: #852134;
      background: #852134;
      color: #fff;
    }
    .dataset-picker .reset-actions,
    .reset-status {
      margin-block-start: 0.5rem;
    }
  `,
  template: `
    @if (feed.view(); as active) {
      @if (feed.reset()) {
        @if (targetFixture(); as target) {
          @if (active.fixtures?.includes(target)) {
            <button type="button" [disabled]="feed.blocked() || locked() || confirming()" (click)="confirm(active, target)">
              {{ targetLabel() || 'Load ' + datasetName(target) }}
            </button>
          }
        } @else if (picker()) {
          <details class="dataset-picker">
            <summary class="compact-disclosure">Load dataset</summary>
            <ng-container [ngTemplateOutlet]="fixtureForm" [ngTemplateOutletContext]="{ $implicit: active }" />
            @if (active.state !== 'paused') {
              <p>Pause the run in Playback before loading a dataset.</p>
            }
          </details>
        } @else {
          <ng-container [ngTemplateOutlet]="fixtureForm" [ngTemplateOutletContext]="{ $implicit: active }" />
        }
      }
    }
    <ng-template #fixtureForm let-active>
      <div class="actions reset-actions" [class.compact-reset]="compact()">
          <label
            >{{ presenter() || picker() ? 'Demo dataset' : 'Fixture for reset' }}
            <select [formControl]="fixture">
              <option value="">{{ picker() ? 'Choose a dataset' : presenter() ? 'Keep ' + datasetName(active.fixture) : 'Current fixture' }}</option>
              @for (name of active.fixtures ?? []; track name) {
                @if (!presenter() || name !== active.fixture) {
                  <option [value]="name">{{ datasetName(name) }}{{ picker() && name === active.fixture ? ' (current)' : '' }}</option>
                }
              }
            </select>
          </label>
          @if (active.state === 'running' && feed.control()) {
            <button type="button" [disabled]="feed.blocked() || confirming()" (click)="pause()">
              {{ fixture.value || picker() ? 'Pause to switch dataset' : 'Pause to reset' }}
            </button>
          } @else {
            <button type="button" class="danger"
              [disabled]="feed.blocked() || confirming() || feed.intervalPending() || (picker() && (!fixture.value || active.state !== 'paused'))"
              (click)="confirm(active)">
              {{ picker() ? 'Load selected dataset' : presenter() && fixture.value ? 'Switch demo dataset' : 'Reset demo' }}
            </button>
          }
      </div>
    </ng-template>
    @if (feed.resetStatus(); as progress) {
      <p class="notice reset-status" role="status">{{ progress }}</p>
    } @else if (notice(); as message) {
      <p class="warning reset-status" role="alert">{{ message }}</p>
    }
  `,
})
export class ResetActionComponent {
  readonly feed = inject(FeedService);
  readonly admin = input(false);
  readonly compact = input(false);
  readonly presenter = input(false);
  readonly picker = input(false);
  readonly targetFixture = input<string>();
  readonly locked = input(false);
  readonly targetLabel = input('');
  readonly fixture = new FormControl('', { nonNullable: true });
  readonly confirming = signal(false);
  readonly notice = signal('');
  readonly datasetName = datasetName;
  private readonly dialog = inject(MatDialog);
  async pause() {
    this.notice.set('');
    await this.feed.pause();
  }
  async confirm(openedFrom: Feed, target = this.fixture.value) {
    if (this.confirming() || this.feed.blocked() || this.locked()) return;
    this.confirming.set(true);
    this.notice.set('');
    try {
      await this.feed.refresh(this.admin());
      const current = this.feed.view();
      if (!current || current.run_id !== openedFrom.run_id || this.feed.blocked() || !this.feed.reset()) {
        this.notice.set('Could not verify the current demo run. Refresh its status and try again.');
        return;
      }
      if (target && !current.fixtures?.includes(target)) {
        this.notice.set('This dataset is no longer available to this account. Choose another dataset.');
        return;
      }
      if ((this.feed.control() || this.picker()) && current.state !== 'paused') {
        this.notice.set('Pause the simulation before switching or resetting the dataset.');
        return;
      }
      if (this.feed.intervalPending()) {
        this.notice.set('Wait for the current interval to finish before confirming.');
        return;
      }
      const approved = await decide(this.dialog, {
        action: 'Confirm reset',
        summary:
          'Reset the entire demo to ' +
          (target || current.fixture ? datasetName(target || current.fixture) : 'the current dataset') +
          '? This archives the current database, replaces all working records with starting data and signs everyone out. Only the five most recent archives are retained. Unsaved work will be lost.',
      });
      if (!approved) return;
      if (this.feed.blocked() || this.locked() || !this.feed.reset() || this.feed.intervalPending() ||
          (target && !this.feed.view()?.fixtures?.includes(target))) {
        this.notice.set('Demo status changed during confirmation. Review the current run and try again.');
        return;
      }
      await this.feed.command('reset', target, this.admin(), current);
    } finally {
      this.confirming.set(false);
    }
  }
}

@Component({
  selector: 'app-feed-feedback',
  imports: [SiteDatePipe, ProblemPanelComponent],
  template: `
    @if (feed.problem() && feed.view()) {
      <p class="warning" role="alert">
        Refresh failed. Showing status from <time [attr.datetime]="feed.success()">{{ feed.success() | siteDate }}</time>. Refresh before sending commands.
      </p>
    }
    <app-problem [problem]="feed.problem()" />
    @if (feed.commandError(); as issue) {
      <app-problem [problem]="issue" />
    }
    @if (feed.pending() === 'refresh-playback' || feed.view()?.pending === 'refresh-playback') {
      <p role="status">Returning Playback to the start…</p>
    } @else if (feed.pending() === 'load-dataset') {
      <p role="status">Loading dataset…</p>
    } @else if (!feed.resetStatus() && (feed.pending() || feed.view()?.pending)) {
      <p role="status">Pending · {{ feed.view()?.pending || feed.pending() }}. Waiting for confirmation.</p>
    }
  `,
})
export class FeedFeedbackComponent {
  readonly feed = inject(FeedService);
}

@Component({
  selector: 'app-admin-reset',
  imports: [ResetActionComponent, FeedFeedbackComponent],
  providers: [FeedService],
  template: `<section class="panel">
    <div class="line">
      <h2>Administrative reset</h2>
      <button type="button" [disabled]="feed.loading() || !!feed.pending()" (click)="feed.refresh(true)">
        Check reset status
      </button>
    </div>
    @if (feed.loading()) {
      <p role="status">Checking…</p>
    }
    <app-feed-feedback />
    @if (feed.view(); as current) {
      <p>Demo · {{ current.state }}</p>
      <app-reset-action [admin]="true" />
    }
  </section>`,
})
export class AdminResetComponent {
  readonly feed = inject(FeedService);
}

@Component({
  selector: 'app-simulation-status',
  imports: [RouterLink],
  styles: `
    :host {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.15rem 0.55rem;
      color: var(--slate);
      font-size: var(--text-small-size);
    }
    a { display: inline-flex; align-items: center; min-height: 1.75rem; }
  `,
  template: `
    <span role="status">
      @if (feed.lost()) { Simulation feed not responding }
      @else if (feed.problem()) { Simulation status unavailable }
      @else if (feed.view(); as current) { Simulation {{ current.state }} }
      @else { Loading simulation status… }
    </span>
    @if (feed.control()) {
      <a routerLink="/pm/playback">Open Playback</a>
    }
  `,
})
export class SimulationStatusComponent {
  readonly feed = inject(FeedService);
}
