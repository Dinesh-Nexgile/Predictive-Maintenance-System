import { DatePipe, DecimalPipe, LowerCasePipe } from '@angular/common';
import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { ApiClient } from '../core/api';
import { Types } from '../core/session';
import { BasisLabelComponent, SITE_ZONE } from '../shared/display';
import { Asset, assetTopics, ComponentView, PmAssetService, ScopedQuery, words } from './assets';
import { ALL_EQUIPMENT_FIXTURE, equipmentDomains, fixtureDomain } from './equipment-domains';
import { datasetName, FeedFeedbackComponent, FeedService } from './feed';
import { Anomaly, Forecast, PmForecastService } from './forecast-service';
import { Decision, PmModelService } from './model-service';
import { ModelSceneComponent, ModelTraceComponent } from './model-visualization-scene';
import { QuickAssessmentComponent } from './quick-assessment';
import { PmUpdateService } from './updates';

type Domain = (typeof equipmentDomains)[number]['code'];
type DemoMode = NonNullable<Types['FeedView']['demo_mode']>;

interface Target {
  asset: Asset;
  part: ComponentView;
}

interface Assessment {
  component: string;
  life: Forecast | undefined;
  decision: Decision | undefined;
  anomalies: Anomaly[];
}

interface MonitorStatus {
  tone: 'neutral' | 'good' | 'warning' | 'critical';
  label: string;
  detail?: string;
  method?: string | null;
}

const modes: { id: DemoMode; label: string }[] = [
  { id: 'synthetic_fallback', label: 'Synthetic fallback' },
  { id: 'trained_models', label: 'Trained models' },
];
const siteDay = new Intl.DateTimeFormat('en-CA', {
  timeZone: SITE_ZONE,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
});

function currentMode(
  record: { demo_mode_version?: number | null } | undefined,
  version: number | null | undefined,
) {
  return !!record && (version == null || record.demo_mode_version === version);
}

function sourceName(method: string | undefined) {
  if (method === 'observed') return 'Observed sensor limit';
  if (method === 'model' || method === 'known' || method === 'novelty') return 'Trained model';
  if (method === 'formula' || method === 'statistical') return 'Statistical fallback';
  if (method === 'unavailable') return 'Model unavailable';
  return method ? words(method) : null;
}

function reasonText(reason: string | null | undefined) {
  if (reason === 'no_active_model') return 'No active trained model for this component.';
  if (reason === 'missing_input') return 'Some required readings are missing.';
  return reason ? words(reason) : '';
}

@Component({
  selector: 'app-model-visualization',
  imports: [
    RouterLink,
    DatePipe,
    DecimalPipe,
    LowerCasePipe,
    BasisLabelComponent,
    FeedFeedbackComponent,
    ModelSceneComponent,
    ModelTraceComponent,
    QuickAssessmentComponent,
  ],
  templateUrl: './model-visualization.html',
  styleUrl: './model-visualization.css',
})
export class ModelVisualizationPageComponent {
  readonly embedded = input(false);
  readonly playbackTarget = input<string | null>(null);
  private readonly api = inject(ApiClient);
  private readonly assets = inject(PmAssetService);
  private readonly results = inject(PmModelService);
  private readonly forecasts = inject(PmForecastService);
  private readonly updates = inject(PmUpdateService);
  private readonly preferred = inject(ActivatedRoute).snapshot.queryParamMap.get('target');
  readonly feed = inject(FeedService);
  readonly catalogue = new ScopedQuery<Asset[]>();
  readonly asset = new ScopedQuery<Asset>();
  readonly history = new ScopedQuery<Types['HistoryView']>();
  readonly assessment = new ScopedQuery<Assessment>();
  readonly domains = equipmentDomains;
  readonly combinedFixture = ALL_EQUIPMENT_FIXTURE;
  readonly modes = modes;
  readonly datasetName = datasetName;
  readonly words = words;
  readonly sourceName = sourceName;
  private readonly chosenDomain = signal<Domain | null>(null);
  private readonly chosenPart = signal('');
  private readonly runId = computed(() => this.feed.view()?.run_id);
  private readonly modeVersion = computed(() => this.feed.view()?.demo_mode_version);
  readonly domain = computed(
    () => (this.playbackTarget() ? fixtureDomain(this.feed.view()?.fixture) : undefined)
      ?? (!this.embedded() ? this.chosenDomain() : null)
      ?? this.feed.view()?.loaded_dataset
      ?? this.domains.find(({ code }) => code === this.feed.view()?.quick_assessment?.domain)?.code
      ?? fixtureDomain(this.feed.view()?.fixture) ?? 'land',
  );
  readonly domainName = computed(() => this.domains.find(({ code }) => code === this.domain())!.name);
  readonly targets = computed<Target[]>(() =>
    (this.catalogue.data() ?? []).flatMap((asset) =>
      asset.components
        .filter((part) => part.domain === this.domain() && part.signals.length)
        .map((part) => ({ asset, part })),
    ),
  );
  readonly selected = computed(() => {
    const list = this.targets();
    const playbackTarget = this.playbackTarget();
    if (playbackTarget) {
      return list.find(({ asset, part }) => asset.tag + ' · ' + part.profile === playbackTarget);
    }
    return (
      list.find(({ part }) => part.id === this.chosenPart()) ??
      list.find(({ part }) => part.id === this.feed.view()?.quick_assessment?.component_id) ??
      list.find(({ asset, part }) => this.preferred === asset.tag + ' · ' + part.profile) ??
      list.find(({ part }) => part.condition === 'critical') ??
      list.find(({ part }) => part.condition === 'watch') ??
      list[0]
    );
  });
  private readonly selectedId = computed(() => this.selected()?.part.id);
  readonly part = computed(() => {
    const selected = this.selected();
    const asset = this.asset.data();
    return selected && asset?.id === selected.asset.id
      ? asset.components.find(({ id }) => id === selected.part.id)
      : undefined;
  });
  private readonly record = computed(() => {
    const record = this.assessment.data();
    return record?.component === this.selectedId() ? record : undefined;
  });
  readonly changingMode = computed(() => {
    const record = this.record();
    const version = this.modeVersion();
    return (
      !!record && [record.life, record.decision].some((entry) => entry && !currentMode(entry, version))
    );
  });
  readonly life = computed(() => {
    const row = this.record()?.life;
    return currentMode(row, this.modeVersion()) ? row : undefined;
  });
  readonly decision = computed(() => {
    const row = this.record()?.decision;
    return currentMode(row, this.modeVersion()) ? row : undefined;
  });
  readonly anomaly = computed(() => this.record()?.anomalies.find((issue) => issue.status === 'active'));
  readonly monitored = computed(() => {
    const readings = this.part()?.signals ?? [];
    return (
      readings.find((item) => item.id === this.life()?.signal_id && this.life()?.observed_limit) ??
      readings.find((item) => this.anomaly()?.signal_ids.includes(item.id)) ??
      readings.find((item) => item.id === this.life()?.signal_id) ??
      readings.find((item) => item.name.toLowerCase().includes('vibration')) ??
      readings[0]
    );
  });
  readonly series = computed(() => {
    const history = this.history.data();
    return history?.component_id === this.selectedId()
      ? history?.series.find(({ id }) => id === this.monitored()?.id)
      : undefined;
  });
  readonly tracePoints = computed(() => this.series()?.points ?? []);
  readonly hasTrace = computed(() => this.tracePoints().some(({ value }) => value !== null));
  readonly samples = computed(() => {
    const history = this.history.data();
    const series = history?.component_id === this.selectedId() ? (history?.series ?? []) : [];
    return (this.part()?.signals ?? []).map((sensor) => {
      const point = series
        .find(({ id }) => id === sensor.id)
        ?.points.find(
          ({ observed_at, value }) => observed_at === sensor.observed_at && value === sensor.value,
        );
      const low = point?.expected_low;
      const high = point?.expected_high;
      const relative =
        sensor.value !== null && sensor.assessable && low != null && high != null && high > low
          ? (sensor.value - low) / (high - low)
          : null;
      return {
        sensor,
        fill: relative === null ? null : Math.max(0, Math.min(100, relative * 100)),
        outside: relative !== null && (relative < 0 || relative > 1),
      };
    });
  });
  readonly monitor = computed<MonitorStatus>(() => {
    const row = this.decision();
    const life = this.life();
    const anomaly = this.anomaly();
    if (life?.observed_limit || row?.origin === 'observed') {
      return {
        tone: 'critical',
        label: 'Sensor limit crossed',
        detail: words(this.monitored()?.name ?? ''),
        method: 'Observed sensor limit',
      };
    }
    if (anomaly) {
      return {
        tone: anomaly.severity === 'critical' ? 'critical' : 'warning',
        label: 'Anomaly detected',
        detail: words(this.monitored()?.name ?? ''),
        method: sourceName(anomaly.method),
      };
    }
    if (this.changingMode()) return { tone: 'neutral', label: 'Reassessing readings' };
    if (!this.record()) return { tone: 'neutral', label: 'Waiting for evidence' };
    if (row?.decision === 'incomplete' || this.part()?.is_incomplete) {
      return {
        tone: 'warning',
        label: 'Incomplete assessment',
        detail: reasonText(row?.reason),
        method: sourceName(row?.origin),
      };
    }
    if (row?.origin === 'unavailable' || !row) {
      return {
        tone: 'neutral',
        label: 'Detection unavailable',
        detail: reasonText(row?.reason) || 'No assessment issued.',
      };
    }
    return {
      tone: 'good',
      label: 'No active anomaly',
      method: sourceName(row.origin),
    };
  });
  readonly remaining = computed(() => {
    const row = this.life();
    if (!row || row.status !== 'available' || row.remaining_expected === null) return null;
    const hours = Math.max(0, row.remaining_expected - (row.consumed_usage ?? 0));
    const ratio =
      row.remaining_expected > 0 && row.consumed_usage !== null ? hours / row.remaining_expected : null;
    return {
      hours,
      ratio,
      atIssue: row.consumed_usage === null && !row.observed_limit,
    };
  });
  readonly lifeNote = computed(() => {
    const row = this.life();
    if (row?.observed_limit) return 'The maintenance limit has been reached.';
    if (this.changingMode()) return 'Waiting for the selected mode to publish an estimate.';
    if (this.assessment.problem()) return 'Check the assessment connection and refresh.';
    return reasonText(row?.unavailable_reason) || 'No remaining-life estimate has been issued.';
  });
  readonly serviceDate = computed(() => {
    const row = this.life();
    if (!row) return null;
    return (
      row.first_overdue_act_by_date ??
      [row.act_by_date, row.formula_act_by_date].filter((date): date is string => !!date).sort()[0] ??
      null
    );
  });
  readonly running = computed(
    () => this.feed.view()?.state === 'running' && !this.feed.lost() && !this.feed.problem(),
  );
  readonly turning = computed(
    () =>
      this.running() &&
      this.monitored()?.context['state'] !== 'stopped' &&
      this.monitored()?.value != null,
  );
  readonly detected = computed(
    () =>
      ['critical', 'warning'].includes(this.monitor().tone) &&
      !!(this.anomaly() || this.life()?.observed_limit || this.decision()?.origin === 'observed'),
  );
  readonly progress = computed(() =>
    this.remaining()
      ? 2
      : this.decision() || this.detected()
        ? 1
        : this.samples().some(({ sensor }) => sensor.value !== null)
          ? 0
          : -1,
  );

  constructor() {
    effect(() => {
      const run = this.runId();
      const domain = this.domain();
      untracked(() => {
        this.catalogue.clear();
        if (run) void this.loadCatalogue(domain);
      });
    });
    effect(() => {
      const id = this.selectedId();
      untracked(() => {
        this.clearEvidence();
        if (id) void this.refreshEvidence(false);
      });
    });
    effect(() => {
      const version = this.modeVersion();
      untracked(() => {
        if (version != null && this.record() && this.changingMode()) void this.refreshAssessment(true);
      });
    });
    this.updates.subscribe({
      topics: [
        ...assetTopics,
        'anomaly',
        'forecast',
        'usage',
        'usage_plan',
        'model_result',
        'decision',
        'model',
      ],
      visible: ({ topic, object_id }) =>
        ['condition', 'model', 'asset', 'component'].includes(topic) ||
        object_id === this.selectedId() ||
        object_id === this.selected()?.asset.id ||
        !!this.record()?.anomalies.some(({ id }) => id === object_id),
      refetch: async (changes, reload) => {
        if (
          (reload || changes.some(({ topic }) => topic === 'asset' || topic === 'component')) &&
          !this.catalogue.loading() &&
          !(await this.loadCatalogue(this.domain(), true))
        )
          return false;
        return this.refreshEvidence(true);
      },
      clear: () => {
        this.catalogue.clear();
        this.clearEvidence();
      },
    });
    void this.feed.refresh();
  }

  selectDomain(domain: Domain) {
    if (domain === this.domain()) return;
    this.clearEvidence();
    this.catalogue.clear();
    this.chosenPart.set('');
    this.chosenDomain.set(domain);
  }

  selectComponent(id: string) {
    if (id === this.selectedId()) return;
    this.clearEvidence();
    this.chosenPart.set(id);
  }

  async refresh() {
    await this.feed.refresh();
    if (this.runId() && (await this.loadCatalogue(this.domain()))) await this.refreshEvidence(false);
  }

  days(date: string | null | undefined) {
    const clock = this.feed.view()?.clock;
    if (!clock || !date) return null;
    const now = siteDay.formatToParts(new Date(clock));
    const get = (name: string) => now.find(({ type }) => type === name)?.value;
    const today = Date.parse(get('year') + '-' + get('month') + '-' + get('day'));
    const days = (Date.parse(date) - today) / 86_400_000;
    return Number.isFinite(days) ? days : null;
  }

  private clearEvidence() {
    this.asset.clear();
    this.history.clear();
    this.assessment.clear();
  }

  private loadCatalogue(domain: Domain, background = false) {
    return this.catalogue.read(async (signal) => {
      const page = await this.api.get('/api/v1/pm/assets', {
        query: { domain, limit: '200' },
        signal,
        background,
      });
      return page.items;
    });
  }

  private async refreshEvidence(background: boolean) {
    const target = this.selected();
    if (!target) return true;
    const id = target.part.id;
    const loaded = await Promise.all([
      this.asset.read((signal) => this.assets.detail(target.asset.id, signal, background)),
      this.history.read((signal) => this.assets.history(id, {}, signal, background)),
      this.refreshAssessment(background),
    ]);
    return loaded.every(Boolean);
  }

  private refreshAssessment(background: boolean) {
    const component = this.selectedId();
    if (!component) return Promise.resolve(true);
    return this.assessment.read(async (signal) => {
      const [forecasts, results] = await Promise.all([
        this.forecasts.versions(component, signal, background),
        this.results.results(component, signal, background),
      ]);
      const anomalies = await Promise.all(
        forecasts.anomaly_ids.map((id) => this.forecasts.anomaly(id, signal, background)),
      );
      return {
        component,
        life: forecasts.items[0],
        decision: results.items[0],
        anomalies: anomalies.sort(
          (a, b) =>
            Number(b.severity === 'critical') - Number(a.severity === 'critical') ||
            b.detected_at.localeCompare(a.detected_at),
        ),
      };
    });
  }
}
