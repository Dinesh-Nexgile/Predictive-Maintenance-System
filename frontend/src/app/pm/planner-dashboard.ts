import { DatePipe, DecimalPipe } from '@angular/common';
import {
  Component,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { RouterLink } from '@angular/router';
import { ApiClient } from '../core/api';
import { Types } from '../core/session';
import { PageRefreshDirective } from '../shared/page-refresh';
import type { Metric } from '../shared/metrics';
import {
  BasisLabelComponent,
  DataTableComponent,
  LoadStateComponent,
  SiteDatePipe,
} from '../shared/display';
import { PmAlertService } from './alerts';
import {
  Asset,
  assetTopics,
  PmAssetService,
  ScopedQuery,
  words,
} from './assets';
import { equipmentDomains } from './equipment-domains';
import { datasetName, FeedService } from './feed';
import { PmForecastService } from './forecast-service';
import { HistoryOverview, SignalHistoryChartComponent } from './history';
import { Completion, Job, Outcome, PmJobService, Reading } from './job-service';
import { Booking, PmScheduleService } from './schedule-service';
import { PmUpdateService } from './updates';
import { collect, ReadOptions, siteInput } from './work';

const hour = 3_600_000;

export function fleetOutlook(assets: Pick<Asset, 'id'>[], alerts: Types['Alert'][], clock?: string | null) {
  const ids = new Set(assets.map(asset => asset.id));
  const byAsset = new Map<string, {alert: Types['Alert']; date: string | null}>();
  for (const alert of alerts) {
    if (!alert.forecast_id || !ids.has(alert.asset_id) || alert.closed_at) continue;
    const date = alert.first_overdue_act_by_date ?? alert.act_by_date;
    const current = byAsset.get(alert.asset_id);
    if (!current || (date && (!current.date || date < current.date))) {
      byAsset.set(alert.asset_id, {alert, date});
    }
  }
  const today = siteInput(clock).slice(0, 10);
  const end = clock ? siteInput(new Date(Date.parse(clock) + 7 * 24 * hour).toISOString()).slice(0, 10) : '';
  const segments: Metric[] = [
    { label: 'Overdue', value: 0, tone: 'critical' },
    { label: 'Due in 7 days', value: 0, tone: 'watch' },
    { label: 'Due later', value: 0, tone: 'info' },
    { label: 'Timing unconfirmed', value: 0, tone: 'neutral' },
    { label: 'No active forecast alert', value: ids.size - byAsset.size, tone: 'neutral' },
  ];
  let first: {alert: Types['Alert']; date: string} | undefined;
  for (const {alert, date} of byAsset.values()) {
    const index = !today || !date ? 3 : date < today ? 0 : date <= end ? 1 : 2;
    segments[index].value++;
    if (date && (!first || date < first.date)) first = {alert, date};
  }
  return {segments, first, count: byAsset.size, late: !!first && !!today && first.date < today};
}
const conditions = [
  { code: 'healthy', label: 'Healthy', color: '#087653' },
  { code: 'watch', label: 'Watch', color: '#d7962d' },
  { code: 'critical', label: 'Critical', color: '#b84451' },
  { code: 'unassessed', label: 'Unassessed', color: '#9caea9' },
];
const knownDomains = new Set<string>(equipmentDomains.map(({ code }) => code));
const planningStates = {
  review: { rank: 0, label: 'Review booking' },
  follow_up: { rank: 1, label: 'Follow-up required' },
  unbooked: { rank: 2, label: 'Needs booking' },
  booked: { rank: 3, label: 'Booked' },
};

interface VerifiedMaintenance {
  job: Job;
  completion: Completion;
  outcome: Outcome;
  readiness?: { during: string; after: string };
}
interface DashboardData {
  assets: Asset[];
  alerts: Types['Alert'][];
  jobs: Job[];
  bookings: Booking[];
  maintenance: VerifiedMaintenance | null;
}
interface TrendRequest {
  component: string;
  to: string;
  hours: number;
}

@Component({
  selector: 'app-planner-overview',
  imports: [
    BasisLabelComponent,
    DataTableComponent,
    DatePipe,
    DecimalPipe,
    LoadStateComponent,
    PageRefreshDirective,
    RouterLink,
    SignalHistoryChartComponent,
    SiteDatePipe,
  ],
  providers: [FeedService, PmUpdateService],
  templateUrl: './planner-dashboard.html',
  styleUrl: './planner-dashboard.css',
})
export class PlannerOverviewComponent {
  private readonly api = inject(ApiClient);
  private readonly assetService = inject(PmAssetService);
  private readonly alertService = inject(PmAlertService);
  private readonly jobService = inject(PmJobService);
  private readonly scheduleService = inject(PmScheduleService);
  private readonly forecastService = inject(PmForecastService);
  private readonly updates = inject(PmUpdateService);
  readonly feed = inject(FeedService);
  readonly state = new ScopedQuery<DashboardData>();
  readonly trend = new ScopedQuery<{
    request: TrendRequest;
    history: Types['HistoryView'];
    forecast: Types['ForecastView'] | undefined;
  }>();
  private readonly assetId = signal('');
  private readonly channelId = signal('');
  readonly hours = signal(48);
  readonly words = words;

  readonly dataset = computed(() => datasetName(this.feed.view()?.fixture));
  readonly clock = computed(() => this.feed.view()?.clock);
  readonly assets = computed(() => this.state.data()?.assets ?? []);
  readonly outlook = computed(() =>
    fleetOutlook(this.assets(), this.state.data()?.alerts ?? [], this.clock()));
  readonly available = computed(
    () =>
      this.assets().filter((asset) => asset.availability === 'known_available')
        .length,
  );
  readonly availabilityPercent = computed(() => {
    const total = this.assets().length;
    return total ? (100 * this.available()) / total : null;
  });
  readonly due = computed(() => {
    const clock = this.clock();
    if (!clock) return null;
    const today = siteInput(clock).slice(0, 10);
    const last = siteInput(
      new Date(Date.parse(clock) + 7 * 24 * hour).toISOString(),
    ).slice(0, 10);
    return (this.state.data()?.alerts ?? []).filter(
      (alert) =>
        alert.act_by_date &&
        alert.act_by_date >= today &&
        alert.act_by_date <= last,
    );
  });
  readonly inService = computed(
    () =>
      new Set(
        this.state
          .data()
          ?.jobs.filter((job) => job.status === 'in_progress')
          .map((job) => job.asset_id),
      ).size,
  );
  readonly categories = computed(() => {
    const data = this.state.data();
    if (!data) return [];
    const due = this.due();
    const rows: { name: string; domain: string | null; assets: Asset[] }[] =
      equipmentDomains.map((domain) => ({
        name: domain.name,
        domain: domain.code,
        assets: data.assets.filter(
          (asset) => asset.asset_class === domain.code,
        ),
      }));
    const other = data.assets.filter(
      (asset) => !knownDomains.has(asset.asset_class),
    );
    if (other.length)
      rows.push({ name: 'Other equipment', domain: null, assets: other });
    return rows.map(({ name, domain, assets }) => {
      const ids = new Set(assets.map((asset) => asset.id));
      return {
        name,
        domain,
        loaded: assets.length,
        available: assets.filter(
          (asset) => asset.availability === 'known_available',
        ).length,
        alerts: data.alerts.filter((alert) => ids.has(alert.asset_id)).length,
        due: due ? due.filter((alert) => ids.has(alert.asset_id)).length : null,
      };
    });
  });
  readonly hasUnloadedCategory = computed(() =>
    this.categories().some((row) => !row.loaded),
  );
  readonly health = computed(() =>
    conditions.map((condition) => ({
      ...condition,
      count: this.assets().filter(
        (asset) => knownCondition(asset.condition) === condition.code,
      ).length,
    })),
  );
  readonly healthFill = computed(() => {
    const total = this.assets().length;
    if (!total) return '#e6ede9';
    let count = 0;
    const segments = this.health()
      .filter((condition) => condition.count > 0)
      .map((condition) => {
        const start = count;
        count += condition.count;
        return `${condition.color} ${(100 * start) / total}% ${(100 * count) / total}%`;
      });
    return `conic-gradient(${segments.join(', ')})`;
  });
  readonly priority = computed(
    () => this.state.data()?.alerts.slice(0, 3) ?? [],
  );
  readonly planningWork = computed(() => {
    const data = this.state.data();
    if (!data) return [];
    const bookings = new Map(data.bookings.map((booking) => [booking.job_id, booking]));
    const deadlines = new Map(data.alerts.map((alert) => [alert.id, alert.act_by_date]));
    return data.jobs
      .filter((job) => job.status === 'planned' || job.outcome === 'follow_up_required')
      .map((job) => {
        const booking = job.status === 'planned' ? bookings.get(job.id) : undefined;
        const state = planningState(job, booking);
        const actBy = deadlines.get(job.alert_id);
        const date = state === 'follow_up' ? job.completed_at : (booking?.start_at ?? actBy);
        return { job, booking, actBy, date, state, ...planningStates[state] };
      })
      .sort((a, b) =>
        a.rank - b.rank ||
        (a.date ?? '~').localeCompare(b.date ?? '~') ||
        a.job.code.localeCompare(b.job.code),
      )
      .slice(0, 3);
  });
  readonly maintenance = computed(() => this.state.data()?.maintenance);
  readonly downtime = computed(() => {
    const completion = this.maintenance()?.completion;
    return completion
      ? (Date.parse(completion.downtime_end_at) -
          Date.parse(completion.downtime_start_at)) /
          60_000
      : null;
  });

  readonly trendAssets = computed(() =>
    this.assets().filter((asset) =>
      asset.components.some((part) => part.signals.length),
    ),
  );
  readonly asset = computed(() => {
    const assets = this.trendAssets();
    const preferred =
      this.maintenance()?.job.asset_id ?? this.priority()[0]?.asset_id;
    return (
      assets.find((asset) => asset.id === this.assetId()) ??
      assets.find((asset) => asset.id === preferred) ??
      assets[0]
    );
  });
  readonly channels = computed(
    () =>
      this.asset()?.components.flatMap((part) =>
        part.signals.map((sensor) => ({ part, sensor })),
      ) ?? [],
  );
  readonly channel = computed(() => {
    const channels = this.channels();
    const asset = this.asset();
    const repair = this.maintenance()?.job;
    const alert = this.priority().find((row) => row.asset_id === asset?.id);
    const preferred =
      repair?.asset_id === asset?.id
        ? repair?.component_id
        : (alert?.component_id ?? asset?.driving_component_id);
    const component = channels.filter(
      (channel) => channel.part.id === preferred,
    );
    const candidates = component.length ? component : channels;
    return (
      channels.find((channel) => channel.sensor.id === this.channelId()) ??
      candidates.find((channel) =>
        channel.sensor.name.toLowerCase().includes('vibration'),
      ) ??
      candidates[0]
    );
  });
  private readonly trendRequest = computed<TrendRequest | null>(
    () => {
      const component = this.channel()?.part.id;
      const to = this.clock();
      return component && to ? { component, to, hours: this.hours() } : null;
    },
    {
      equal: (a, b) =>
        a?.component === b?.component &&
        a?.to === b?.to &&
        a?.hours === b?.hours,
    },
  );
  readonly trendView = computed(() => {
    const result = this.trend.data()?.history;
    const channel = this.channel();
    if (!result || !channel || result.component_id !== channel.part.id)
      return null;
    return {
      ...result,
      series: result.series.filter((series) => series.id === channel.sensor.id),
    };
  });
  readonly trendOverview = computed<HistoryOverview>(() => {
    const channel = this.channel();
    const forecast = this.trend.data()?.forecast;
    const maintenance = this.maintenance();
    const service =
      maintenance?.job.component_id === channel?.part.id
        ? maintenance?.completion
        : null;
    return {
      threshold:
        forecast?.signal_id === channel?.sensor.id
          ? (forecast?.threshold ?? undefined)
          : undefined,
      service: service
        ? { start: service.downtime_start_at, end: service.downtime_end_at }
        : undefined,
    };
  });
  readonly comparison = computed(() => {
    const maintenance = this.maintenance();
    const channel = this.channel();
    if (
      !maintenance ||
      !channel ||
      maintenance.job.component_id !== channel.part.id
    )
      return null;
    const { before, after } = maintenance.outcome.basis;
    const latest = (readings: Reading[]) =>
      readings
        .filter(
          (reading) =>
            reading.code === channel.sensor.code &&
            reading.unit === channel.sensor.unit,
        )
        .sort((a, b) => b.observed_at.localeCompare(a.observed_at))[0];
    const previous = latest(before);
    const current = latest(
      after.flatMap((sample) =>
        sample.signals.map((reading) => ({
          ...reading,
          observed_at: sample.observed_at,
        })),
      ),
    );
    return previous && current ? { previous, current } : null;
  });

  constructor() {
    this.updates.subscribe({
      topics: [
        ...assetTopics,
        'alert',
        'job',
        'booking',
        'outcome',
        'job_completion',
      ],
      refetch: () => this.load(true),
      clear: () => {
        this.state.clear();
        this.trend.clear();
      },
    });
    effect(() => {
      const request = this.trendRequest();
      untracked(() => {
        const previous = this.trend.data()?.request;
        if (
          !request ||
          request.component !== previous?.component ||
          request.hours !== previous?.hours
        ) {
          this.trend.clear();
        }
        if (request) void this.loadTrend(request, true);
      });
    });
    void this.feed.refresh();
    void this.load(false);
  }

  selectAsset(id: string) {
    this.assetId.set(id);
    this.channelId.set('');
  }

  selectChannel(id: string) {
    this.channelId.set(id);
  }

  private load(background: boolean) {
    return this.state.read(async (signal) => {
      const options = { background, signal };
      const [assets, alerts, jobs, bookings] = await Promise.all([
        collect((query) =>
          this.api.get('/api/v1/pm/assets', { query, ...options }),
        ),
        collect((query) => this.alertService.list(query, options)),
        collect((query) => this.jobService.list(query, options)),
        this.scheduleService.bookings(options),
      ]);
      return {
        assets,
        alerts,
        jobs,
        bookings,
        maintenance: await this.latestVerified(jobs, options),
      };
    });
  }

  private async latestVerified(
    jobs: Job[],
    options: ReadOptions,
  ): Promise<VerifiedMaintenance | null> {
    const resolved = jobs
      .filter((job) => job.completed_at && job.outcome === 'resolved')
      .sort((a, b) =>
        (b.completed_at ?? '').localeCompare(a.completed_at ?? ''),
      );
    for (const job of resolved) {
      const detail = await this.jobService.detail(job.id, options);
      const outcome = detail.outcomes[0] as unknown as
        (Outcome & { overridden_by?: string | null }) | undefined;
      const completion = detail.completions[0] as unknown as
        Completion | undefined;
      if (
        outcome?.status === 'resolved' &&
        !outcome.overridden_by &&
        completion &&
        outcome.basis.check_result === 'passed'
      ) {
        const feed = this.feed.view();
        const playback =
          feed && this.feed.control()
            ? await this.api.get('/api/v1/pm/runs/{id}/playback', {
                ...options,
                id: feed.run_id,
              })
            : null;
        const readiness =
          playback?.job_id === job.id &&
          playback.stop_readiness &&
          playback.readiness
            ? { during: playback.stop_readiness, after: playback.readiness }
            : undefined;
        return { job, completion, outcome, readiness };
      }
    }
    return null;
  }

  private loadTrend(request: TrendRequest, background: boolean) {
    return this.trend.read(async (signal) => {
      const from = new Date(
        Date.parse(request.to) - request.hours * hour,
      ).toISOString();
      const [history, forecasts] = await Promise.all([
        this.assetService.history(
          request.component,
          { from, to: request.to },
          signal,
          background,
        ),
        this.forecastService.versions(request.component, signal, background),
      ]);
      return { request, history, forecast: forecasts.items[0] };
    });
  }
}

function planningState(job: Job, booking: Booking | undefined) {
  if (job.outcome === 'follow_up_required') return 'follow_up';
  if (booking?.review_required) return 'review';
  return booking ? 'booked' : 'unbooked';
}

function knownCondition(condition: string) {
  return condition === 'healthy' ||
    condition === 'watch' ||
    condition === 'critical'
    ? condition
    : 'unassessed';
}
