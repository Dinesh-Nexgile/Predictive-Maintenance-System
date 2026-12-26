import { Component, computed, DestroyRef, inject, Injectable, input, signal } from '@angular/core';
import { MatDialog } from '@angular/material/dialog';
import { Router, RouterLink } from '@angular/router';
import { FormControl, ReactiveFormsModule } from '@angular/forms';
import { ApiClient, HealthStore, Problem, ProblemHandler } from '../core/api';
import { SessionStore, Types } from '../core/session';
import { ClockComponent, SiteDatePipe, ProblemPanelComponent } from '../shared/display';
import { decide } from '../shared/dialog';

type Feed = Types['FeedView'];
type Action = 'pause' | 'start' | 'speed' | 'pause-points' | 'reset';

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
  changedRun() {
    if (!this.valid()) return;
    this.view.set(null);
    this.health.status.set(null);
    this.session.end('anonymous', 'The demo changed. Sign in to load the new run.', true);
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
  async command(action: Action, value?: number | string | boolean, admin = false, approved?: Feed) {
    const current = this.view();
    if (!current || !this.valid() || this.blocked() || !(action === 'reset' ? this.reset() : this.control()))
      return;
    if (approved && (approved.version !== current.version || approved.run_id !== current.run_id)) {
      this.commandError.set({
        status: 409,
        code: 'VERSION_CONFLICT',
        title: 'The run changed during confirmation. Review it before trying again.',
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
    try {
      switch (action) {
        case 'reset': {
          const receipt = await this.api.post(
            '/api/v1/pm/feed/reset',
            { ...body, confirm: true, ...(value ? { fixture: String(value) } : {}) },
            params,
          );
          if (receipt.signed_out) this.changedRun();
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
      }
      this.retry = undefined;
    } catch (error) {
      if (!this.valid()) return;
      this.commandError.set(this.errors.parse(error));
      await this.refresh(admin);
    } finally {
      this.pending.set(null);
    }
  }
}

@Component({
  selector: 'app-reset-action',
  imports: [ReactiveFormsModule],
  template: `
    @if (feed.view(); as active) {
      @if (feed.reset()) {
        <div class="actions">
          <label
            >Fixture for reset
            <select [formControl]="fixture">
              <option value="">Current fixture</option>
              @for (name of active.fixtures; track name) {
                <option [value]="name">{{ name }}</option>
              }
            </select>
          </label>
          <button type="button" class="danger" [disabled]="feed.blocked()" (click)="confirm(active)">
            Reset demo
          </button>
        </div>
      }
    }
  `,
})
export class ResetActionComponent {
  readonly feed = inject(FeedService);
  readonly admin = input(false);
  readonly fixture = new FormControl('', { nonNullable: true });
  private readonly dialog = inject(MatDialog);
  async confirm(current: Feed) {
    const target = this.fixture.value;
    if (
      await decide(this.dialog, {
        action: 'Confirm reset',
        summary:
          'Reset the entire demo to ' +
          (target || current.fixture || 'the current fixture') +
          '? This archives the current database, replaces all working records with starting data and signs everyone out. Only the five most recent archives are retained. Unsaved work will be lost.',
      })
    )
      await this.feed.command('reset', target, this.admin(), current);
  }
}

@Component({
  selector: 'app-feed-feedback',
  imports: [SiteDatePipe, ProblemPanelComponent],
  template: `
    @if (feed.problem() && feed.view()) {
      <p class="warning" role="alert">
        Refresh failed. Showing status from {{ feed.success() | siteDate }}. Refresh before sending commands.
      </p>
    }
    <app-problem [problem]="feed.problem()" />
    @if (feed.commandError(); as issue) {
      <app-problem [problem]="issue" />
      <p class="warning">
        {{ issue.status === 409 ? 'The run changed.' : 'Command could not be confirmed.' }} Check the latest
        status before trying again.
      </p>
    }
    @if (feed.pending() || feed.view()?.pending) {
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
  selector: 'app-feed-control',
  imports: [SiteDatePipe, ClockComponent, FeedFeedbackComponent, ResetActionComponent, RouterLink],
  styles: [
    `
      .feed-status {
        border-left: 0.26rem solid var(--teal);
      }
      .speed {
        display: flex;
        gap: 0.25rem;
        flex-wrap: wrap;
      }
      [aria-pressed='true'] {
        background: var(--navy);
        color: white;
        opacity: 1;
      }
      .state {
        text-transform: capitalize;
        font-weight: 700;
      }
      small {
        display: block;
        margin-top: 0.45rem;
      }
    `,
  ],
  template: ` <section aria-label="Simulation" class="panel feed-status">
    <app-feed-feedback />
    @if (feed.view(); as data) {
      <div class="line">
        <app-clock [clock]="data.clock ?? null" />
        <div>
          <span class="tag state">{{ data.state }}</span> {{ data.speed ?? 'Unknown' }}× ·
          {{ data.fixture || 'Current fixture' }}
        </div>
      </div>
      <small
        >Last update · {{ data.last_update_at | siteDate }} · Last contact ·
        {{ data.last_contact | siteDate }}</small
      >
      @if (feed.lost()) {
        <p class="warning" role="alert">Feed not responding. Check the feed process and refresh status.</p>
      }
      @if (feed.control()) {
        <div class="actions">
          @if (data.state === 'running') {
            <button class="primary" [disabled]="feed.blocked()" (click)="feed.command('pause')">Pause</button>
          } @else {
            <button class="primary" [disabled]="feed.blocked()" (click)="feed.command('start')">
              {{ data.committed_seq ? 'Resume' : 'Start' }}
            </button>
          }
          <div role="group" aria-label="Speed" class="speed">
            @for (speed of [1, 2, 4]; track speed) {
              <button
                [disabled]="feed.blocked() || data.speed === speed"
                [attr.aria-pressed]="data.speed === speed"
                (click)="feed.command('speed', speed)"
              >
                {{ speed }}×
              </button>
            }
          </div>
          <button
            [disabled]="feed.blocked()"
            [attr.aria-pressed]="!!data.pause_points"
            (click)="feed.command('pause-points', !data.pause_points)"
          >
            Pause at story steps · {{ data.pause_points ? 'On' : 'Off' }}
          </button>
        </div>
        <ng-content select="[storySteps]" />
        <a routerLink="/pm/playback">Supervised playback</a>
      }
      @if (feed.reset() && feed.control()) {
        <details>
          <summary>Reset or switch fixture</summary>
          <app-reset-action />
        </details>
      }
    } @else if (!feed.problem()) {
      <span role="status">Loading simulation status…</span>
    }
    @if (feed.problem() || feed.lost()) {
      <button (click)="feed.refresh()" [disabled]="feed.loading()">Refresh status</button>
    }
  </section>`,
})
export class FeedControlComponent {
  readonly feed = inject(FeedService);
}
