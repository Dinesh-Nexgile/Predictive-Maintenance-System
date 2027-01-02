import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  input,
  signal,
  Pipe,
  PipeTransform,
} from '@angular/core';
import type { Problem } from '../core/api';
import { DatePipe } from '@angular/common';
import { AbstractControl } from '@angular/forms';

export const SITE_ZONE = 'Asia/Kolkata';
const dateFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: SITE_ZONE,
  year: 'numeric',
  month: 'short',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
});
@Pipe({ name: 'siteDate' })
export class SiteDatePipe implements PipeTransform {
  transform(value: string | null | undefined, format: 'full' | 'compact' = 'full') {
    if (!value) return 'Not recorded';
    if (/^\d{4}-\d\d-\d\d$/.test(value)) return value;
    const timestamp = dateFormat.format(new Date(value));
    return format === 'compact' ? timestamp : timestamp + ' · ' + SITE_ZONE;
  }
}
@Pipe({ name: 'minutes' })
export class DurationPipe implements PipeTransform {
  transform(value: number | null) {
    if (value === null) return 'Unknown';
    return (
      (value < 0 ? '−' : '') + Math.floor(Math.abs(value) / 60) + ' h ' + (Math.abs(value) % 60) + ' min'
    );
  }
}
@Pipe({ name: 'money' })
export class MoneyPipe implements PipeTransform {
  transform(value: number | null, currency: string) {
    if (value === null) return 'Unknown';
    const number = new Intl.NumberFormat('en-IN', { style: 'currency', currency, currencyDisplay: 'code' });
    return number.format(value / 10 ** (number.resolvedOptions().maximumFractionDigits ?? 2));
  }
}
@Pipe({ name: 'quantity' })
export class QuantityPipe implements PipeTransform {
  transform(value: number | null, unit: string) {
    return value === null
      ? 'Not recorded'
      : new Intl.NumberFormat('en-IN', { maximumFractionDigits: 8 }).format(value) + ' ' + unit;
  }
}

@Component({
  selector: 'app-clock',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DatePipe, SiteDatePipe],
  template: `<div class="feed" [class.with-current-time]="showCurrentTime()">
    @if (showCurrentTime()) {
      @if (compact()) {
        <div class="compact-clock">
          <span>Current time</span>
          <time [attr.datetime]="currentTime()" [attr.title]="currentTime() | siteDate">
            <span class="clock-date">{{ currentTime() | date:'d MMM yyyy':'+0530' }} · </span>{{ currentTime() | date:'HH:mm:ss':'+0530' }} IST
          </time>
        </div>
      } @else {
        <strong class="current-time">Current time · <time [attr.datetime]="currentTime()">{{ currentTime() | siteDate }}</time></strong>
      }
    }
    @if (clock(); as scenarioTime) {
      <span>Synthetic time · <time [attr.datetime]="scenarioTime">{{ scenarioTime | siteDate }}</time></span>
    } @else if (!showCurrentTime()) {
      <span>Synthetic time · Not available · Asia/Kolkata</span>
    }
    <ng-content />
  </div>`,
  styles: `
    .with-current-time { display: grid; gap: 0.1rem; font-variant-numeric: tabular-nums; }
    .current-time { color: var(--ink); font-weight: var(--text-semibold); }
    .compact-clock { display: grid; gap: 0.1rem; color: var(--slate); text-align: end; white-space: nowrap; font-size: 0.69rem; line-height: 1.18; }
    .compact-clock time { color: var(--ink); font-size: 0.78rem; font-weight: var(--text-semibold); }
    @media (width < 640px) { .clock-date { display: none; } }
    @media (width < 400px) { .compact-clock time { font-size: 0.7rem; } }
  `,
})
export class ClockComponent {
  readonly clock = input<string | null>(null);
  readonly showCurrentTime = input(false);
  readonly compact = input(false);
  readonly currentTime = signal(new Date().toISOString());

  constructor() {
    effect((cleanup) => {
      if (!this.showCurrentTime()) return;
      this.currentTime.set(new Date().toISOString());
      const timer = setInterval(() => this.currentTime.set(new Date().toISOString()), 1000);
      cleanup(() => clearInterval(timer));
    });
  }
}
export const labels = {
  recorded: 'Observed',
  projected: 'Forecast',
  assumed: 'Assumption',
  estimated: 'Estimate',
};
@Component({
  selector: 'app-basis-label',
  template: `<span [class.tag]="badge()" [class.sr-only]="!badge()">{{ label() }}</span> <ng-content />`,
})
export class BasisLabelComponent {
  readonly basis = input.required<keyof typeof labels>();
  readonly badge = input(true);
  readonly label = computed(() => labels[this.basis()]);
}
@Component({
  selector: 'app-method-label',
  template: `<span class="tag">{{ label() }}</span>`,
})
export class MethodLabelComponent {
  readonly method = input.required<string | null>();
  readonly label = computed(() => {
    switch (this.method()) {
      case 'formula': return 'Statistical forecast';
      case 'model': return 'Trained model';
      case 'observed': return 'Observed limit crossing';
      case 'unavailable': return 'Model unavailable';
      default: return 'Method · ' + (this.method() || 'Unknown');
    }
  });
}
@Component({
  selector: 'app-freshness-badge',
  template: `<span class="tag" [class.warning]="state() !== 'Current'">{{ state() }}</span>`,
})
export class FreshnessBadgeComponent {
  readonly state = input.required<'Stale' | 'Current' | 'Not assessed' | 'Missing'>();
}
@Component({ selector: 'app-status', template: `<span class="tag">{{ status() || 'Not assessed' }}</span>` })
export class StatusComponent {
  readonly status = input.required<string | null>();
}
@Component({
  selector: 'app-availability',
  template: `<span
    >Availability · {{ available() === null ? 'Unknown' : available() ? 'Available' : 'Unavailable' }}</span
  >`,
})
export class AvailabilityComponent {
  readonly available = input.required<boolean | null>();
}
@Component({
  selector: 'app-time-pair',
  imports: [SiteDatePipe],
  template: `<span>Observed · <time [attr.datetime]="observed()">{{ observed() | siteDate }}</time></span>
    @if (received() !== observed()) {
      <span>Received · <time [attr.datetime]="received()">{{ received() | siteDate }}</time></span>
    }`,
})
export class TimePairComponent {
  readonly observed = input.required<string | null>();
  readonly received = input.required<string | null>();
}

@Component({
  selector: 'app-problem',
  template: ` @if (problem(); as issue) {
    <div class="problem" role="alert">
      {{ issue.title }}
      @if (issue.status === 429) {
        <p>Sign-in is locked. Try again in {{ issue.retry_after || 60 }} seconds.</p>
      }
    </div>
  }`,
})
export class ProblemPanelComponent {
  readonly problem = input.required<Problem | null>();
}
@Component({
  selector: 'app-field-error',
  changeDetection: ChangeDetectionStrategy.Eager,
  template: ` @if (control().invalid && (control().touched || control().dirty)) {
    <span class="field-error" role="alert">{{
      control().errors?.['server'] || (control().errors?.['required'] ? 'Required.' : message())
    }}</span>
  }`,
})
export class FieldErrorComponent {
  readonly control = input.required<AbstractControl>();
  readonly message = input('Check this value.');
}
@Component({
  selector: 'app-empty-state',
  template: `<div class="empty">
    <h2>{{ title() }}</h2>
    <ng-content />
  </div>`,
})
export class EmptyStateComponent {
  readonly title = input.required<string>();
}
@Component({
  selector: 'app-data-table',
  template: `<div class="scroll" tabindex="0" role="region" [attr.aria-label]="label()"><ng-content /></div>`,
})
export class DataTableComponent {
  readonly label = input.required<string>();
}

export class LoadState<T> {
  readonly data = signal<T | null>(null);
  readonly problem = signal<Problem | null>(null);
  readonly loading = signal(false);
  readonly success = signal<string | null>(null);
  readonly partial = signal(false);
  private revision = 0;
  async load(fetch: () => Promise<T>, parse: (error: unknown) => Problem, valid: () => boolean) {
    const version = ++this.revision;
    this.loading.set(true);
    this.problem.set(null);
    try {
      const value = await fetch();
      if (version !== this.revision) return false;
      if (!valid()) {
        this.clear();
        return false;
      }
      this.data.set(value);
      this.success.set(new Date().toISOString());
      return true;
    } catch (error) {
      if (version !== this.revision) return false;
      const p = parse(error);
      const transient = [0, 502, 503, 504].includes(p.status) && p.code !== 'DEMO_RESETTING';
      if (!valid() || !transient) this.clear();
      this.problem.set(p);
      return false;
    } finally {
      if (version === this.revision) this.loading.set(false);
    }
  }
  clear() {
    this.revision++;
    this.data.set(null);
    this.success.set(null);
    this.problem.set(null);
    this.loading.set(false);
    this.partial.set(false);
  }
}
@Component({
  selector: 'app-load-state',
  imports: [SiteDatePipe, ProblemPanelComponent],
  template: ` @if (state().loading() && !state().data()) {
      <p role="status">Loading…</p>
    }
    @if (state().problem(); as problem) {
      @if (state().data()) {
        <p class="warning" role="alert">
          Refresh failed. Showing previous data from <time [attr.datetime]="state().success()">{{ state().success() | siteDate }}</time>.
        </p>
      }
      @if (problem.status === 403) {
        <p role="alert">Access denied.</p>
      }
      <app-problem [problem]="problem" />
    } @else if (state().success()) {
      <p class="timestamp">Last updated <time [attr.datetime]="state().success()">{{ state().success() | siteDate }}</time></p>
    }
    @if (state().partial()) {
      <p class="warning" role="status">Partial results. More records are available.</p>
    }`,
})
export class LoadStateComponent {
  readonly state = input.required<LoadState<any>>();
}
