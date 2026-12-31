import { Component, effect, inject, Injectable, input } from '@angular/core';
import { FormBuilder, Validators } from '@angular/forms';
import { ApiClient, ProblemHandler } from '../core/api';
import { SessionStore, Types } from '../core/session';
import { DurationPipe, LoadState, SiteDatePipe } from '../shared/display';

export const assetTopics = [
  'asset',
  'condition',
  'readings',
  'availability',
  'history',
  'assessment',
  'component',
];
export type Asset = Types['AssetView'];
export type ComponentView = Types['ComponentView'];
export function driver(asset: Asset) {
  return asset.components.find((c) => c.id === asset.driving_component_id)?.name ?? 'No driver recorded';
}
export function context(values: Record<string, unknown>) {
  return (
    Object.entries(values)
      .map(
        ([k, v]) =>
          k.replaceAll('_', ' ') +
          ' · ' +
          (v == null ? 'Unknown' : typeof v === 'object' ? JSON.stringify(v) : String(v)),
      )
      .join(', ') || 'Unknown'
  );
}
export function words(value: string) {
  return value.charAt(0).toUpperCase() + value.slice(1).replaceAll('_', ' ');
}
export function available(value: string) {
  return value === 'known_available'
    ? 'Available'
    : value === 'known_unavailable'
      ? 'Unavailable'
      : 'Unknown';
}
export function compact(values: Record<string, string>) {
  return Object.fromEntries(
    Object.entries(values)
      .map(([key, text]) => [key, text.trim()])
      .filter(([, text]) => text),
  );
}
export class ScopedQuery<T> extends LoadState<T> {
  constructor(private readonly permission = 'pm.asset.read') {
    super();
  }
  private controller?: AbortController;
  private readonly session = inject(SessionStore);
  private readonly errors = inject(ProblemHandler);
  override clear() {
    this.controller?.abort();
    super.clear();
  }
  read(fetch: (signal: AbortSignal) => Promise<T>) {
    const epoch = this.session.epoch();
    this.controller?.abort();
    const controller = (this.controller = new AbortController());
    return this.load(
      () => fetch(controller.signal),
      (error) => this.errors.parse(error),
      () => !controller.signal.aborted && this.session.epoch() === epoch && this.session.can(this.permission),
    );
  }
}

@Injectable({ providedIn: 'root' })
export class PmAssetService {
  private readonly api = inject(ApiClient);
  private readonly session = inject(SessionStore);
  readonly pageSize = 5;
  readonly filters = inject(FormBuilder).nonNullable.group({
    tag: '',
    group: '',
    site: '',
    equipment_type: '',
    domain: '',
    parent: '',
    component: '',
    profile: '',
    revision: ['', [Validators.pattern(/^[1-9][0-9]*$/), Validators.max(2147483647)]],
    method: '',
  });
  query: Record<string, string> = {};
  linkedDomain?: string;
  previous: string[] = [];
  position = 0;
  constructor() {
    let epoch = this.session.epoch();
    effect(() => {
      if (this.session.epoch() !== epoch) {
        epoch = this.session.epoch();
        this.reset();
      }
    });
  }
  reset() {
    this.filters.reset();
    this.query = {};
    this.linkedDomain = undefined;
    this.position = 0;
    this.previous = [];
  }
  page(signal: AbortSignal, background: boolean, currentDomain?: string) {
    const query = {
      ...(currentDomain ? { domain: currentDomain } : {}),
      ...this.query,
      limit: String(this.pageSize),
    };
    return this.api.get('/api/v1/pm/assets', { query, signal, background });
  }
  catalogue(domain: 'land' | 'factory' | 'air' | 'marine', signal: AbortSignal) {
    return this.api.get('/api/v1/pm/equipment-catalogue', { query: { domain }, signal });
  }
  detail(id: string, signal: AbortSignal, background: boolean) {
    return this.api.get('/api/v1/pm/assets/{aid}', { id, signal, background });
  }
  history(id: string, query: Record<string, string>, signal: AbortSignal, background: boolean) {
    return this.api.get('/api/v1/pm/components/{cid}/history', { id, query, signal, background });
  }
}

@Component({
  selector: 'app-condition-badge',
  imports: [DurationPipe],
  styles: [
    `
      .watch {
        color: #794000;
        background: #ffebc1;
      }
      .critical {
        color: #871c2b;
        background: #ffedf0;
      }
      .unassessed {
        background: #edf2f5;
        color: #374958;
      }
      small {
        display: block;
      }
    `,
  ],
  template: ` <span [class]="'tag condition-marker ' + item().condition"><i aria-hidden="true"></i>{{ words(item().condition) }}</span>
    @if (item().is_incomplete) {
      <small>Incomplete coverage</small>
    }
    @if (item().basis === 'last_known') {
      <small>Last known · age {{ item().age_min | minutes }}</small>
    }`,
})
export class ConditionBadgeComponent {
  readonly item = input.required<Asset | ComponentView>();
  readonly words = words;
}

@Component({
  selector: 'app-coverage-notice',
  imports: [SiteDatePipe, DurationPipe],
  template: `
    @if (item().is_incomplete) {
      <p class="warning">Incomplete · Some required evidence could not be assessed.</p>
    }
    @for (channel of item().signals; track channel.id) {
      @if (channel.freshness !== 'current' || !channel.assessable) {
        <p>
          <strong>{{ channel.name }}</strong> · {{ words(channel.freshness) }} ·
          {{ channel.reason || 'Not assessable' }}
          @if (channel.observed_at) {
            · Last observed <time [attr.datetime]="channel.observed_at">{{ channel.observed_at | siteDate }}</time> · Age {{ channel.age_min | minutes }}
          }
        </p>
      }
    }
  `,
})
export class CoverageNoticeComponent {
  readonly item = input.required<ComponentView>();
  readonly words = words;
}
