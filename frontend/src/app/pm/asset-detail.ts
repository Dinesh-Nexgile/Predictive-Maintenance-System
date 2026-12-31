import { PageRefreshDirective } from '../shared/page-refresh';
import {
  afterNextRender,
  Component,
  computed,
  ElementRef,
  inject,
  Injector,
  linkedSignal,
  resource,
  signal,
  viewChild,
} from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormBuilder, ReactiveFormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { Types } from '../core/session';
import {
  DataTableComponent,
  DurationPipe,
  EmptyStateComponent,
  FieldErrorComponent,
  LoadStateComponent,
  QuantityPipe,
  SiteDatePipe,
  TimePairComponent,
} from '../shared/display';
import {
  Asset,
  assetTopics,
  available,
  compact,
  ConditionBadgeComponent,
  context,
  CoverageNoticeComponent,
  driver,
  PmAssetService,
  ScopedQuery,
  words,
} from './assets';
import { equipmentDomain } from './equipment-domains';
import type { PartReading } from './equipment-parts';
import { FeedService, SimulationStatusComponent } from './feed';
import { SignalHistoryChartComponent } from './history';
import { PlaybackViewerComponent } from './playback-viewer';
import { actBy } from './prediction-scale';
import { EquipmentEvidenceComponent } from './equipment-evidence';
import { EvidencePeriod } from './forecast-service';
import { PmUpdateService } from './updates';
import { ScenarioControlComponent } from './scenario-control';
import { hasSubsystem, SubsystemComponent } from './subsystem';

const offset = 330 * 60000;
function localTime(ms: number) {
  return new Date(ms + offset).toISOString().slice(0, 19);
}
function instant(value: string) {
  return value ? new Date(value + '+05:30').toISOString() : '';
}
function validDate(value: string) {
  if (!value) return true;
  const ms = Date.parse(value + '+05:30');
  return /^\d{4}-/.test(value) && Number.isFinite(ms) && localTime(ms).startsWith(value.slice(0, 19));
}

interface MaintenanceOutlook {
  title: string;
  detail?: string;
  action?: string | null;
  tone?: 'attention' | 'critical';
  hours?: number;
  cutoff?: string | null;
}

const conditionHeadlines: Record<string, string> = {
  healthy: 'No warning in the latest check',
  watch: 'A component needs monitoring',
  critical: 'A component needs urgent review',
  unassessed: 'Equipment condition is unknown',
};

const assetViews = [
  { id: 'overview', label: 'Overview' },
  { id: 'readings', label: 'Sensor history' },
  { id: 'maintenance', label: 'Maintenance' },
  { id: 'evidence', label: 'Technical evidence' },
] as const;
type AssetView = (typeof assetViews)[number]['id'];

@Component({
  selector: 'app-asset-detail',
  imports: [
    PageRefreshDirective,
    RouterLink,
    ReactiveFormsModule,
    DatePipe,
    DecimalPipe,
    LoadStateComponent,
    DataTableComponent,
    DurationPipe,
    FieldErrorComponent,
    ConditionBadgeComponent,
    CoverageNoticeComponent,
    QuantityPipe,
    SiteDatePipe,
    TimePairComponent,
    EmptyStateComponent,
    SimulationStatusComponent,
    SignalHistoryChartComponent,
    PlaybackViewerComponent,
    EquipmentEvidenceComponent,
    SubsystemComponent,
    ScenarioControlComponent,
  ],
  providers: [FeedService, PmUpdateService],
  templateUrl: './asset-detail.html',
  styleUrl: './asset-detail.css',
})
export class AssetDetailPageComponent {
  readonly equipmentDomainQuery = { domain: equipmentDomain(inject(ActivatedRoute).snapshot.queryParamMap.get('domain'))?.code };
  private readonly page: ElementRef<HTMLElement> = inject(ElementRef);
  private readonly evidence = viewChild(EquipmentEvidenceComponent);
  readonly result = new ScopedQuery<Asset>();
  readonly history = new ScopedQuery<Types['HistoryView']>();
  readonly updates = inject(PmUpdateService);
  readonly feed = inject(FeedService);
  readonly scenarioOpen = signal(false);
  readonly views = assetViews;
  readonly view = signal<AssetView>('overview');
  readonly copyState = signal<'ready' | 'copied' | 'manual'>('ready');
  private readonly assets = inject(PmAssetService);
  private id = '';
  private period: Record<string, string> = {};
  readonly selected = signal('');
  readonly inspected = linkedSignal({ source: this.selected, computation: () => false });
  readonly latest = computed(() => {
    const evidence = this.evidence();
    if (!evidence) return undefined;
    const row = evidence.versions.data()?.items[0];
    return row && row.component_id === this.selected() && !evidence.waitingForMode(row.demo_mode_version)
      ? row : undefined;
  });
  readonly methodEvidence = computed(() => {
    const id = this.latest()?.model_result_id;
    return id ? this.evidence()?.decisions.data()?.items.find(item => item.id === id)?.formula : undefined;
  });
  readonly previousEstimate = computed(() => {
    const past=this.evidence()?.versions.data()?.items.slice(1).filter(row =>
      row.component_id === this.selected() && row.status === 'available' && !row.observed_limit &&
      row.threshold != null && row.remaining_expected != null && row.remaining_expected > 0);
    const newest=past?.[0];
    if(!newest) return;
    // Prefer the original assessment over a later timing revision made while stopped.
    return past?.find(row=>row.issued_at===newest.issued_at && row.revised_at===row.issued_at &&
      row.signal_id===newest.signal_id && row.demo_mode_version===newest.demo_mode_version) ?? newest;
  });
  readonly showPrevious = linkedSignal({source:()=>this.previousEstimate()?.id,computation:()=>false});
  readonly pastTrend = resource({
    params: () => this.showPrevious() && this.view()==='readings' ? this.previousEstimate() : undefined,
    loader: async ({params:row,abortSignal}) => {
      const to = row.revised_at;
      const end = Date.parse(to);
      const from = new Date(end-48*3600000).toISOString();
      const history = await this.assets.history(row.component_id,{from,to},abortSignal,true);
      const series=history.series.filter(s=>s.id===row.signal_id).map(s=>({...s,
        points:s.points.map(p=>p.received_at && Date.parse(p.received_at)<=end ? p :
          {...p,value:null,received_at:null,expected_low:null,expected_high:null,context:{},reason:'Not received at this assessment'})
      }));
      return {...history,series};
    }
  });
  readonly health = computed(() => {
    const part = this.component();
    const row = this.latest();
    if (part?.condition === 'critical' || row?.observed_limit) return { tone: 'critical', label: 'Critical' };
    if (row?.overdue || row?.first_overdue_act_by_date || row?.timing_review)
      return { tone: 'service', label: 'Maintenance required' };
    if (part?.condition === 'watch') return { tone: 'warning', label: 'Early warning' };
    if (!part || part.is_incomplete || part.basis === 'last_known' || part.condition !== 'healthy')
      return { tone: 'neutral', label: 'Insufficient data' };
    return { tone: 'healthy', label: 'Healthy' };
  });
  readonly repairs = resource({
    params: () => {
      if (!this.inspected() || this.view() !== 'overview') return undefined;
      const id = this.selected();
      const to = this.feed.view()?.clock;
      return id && to ? {id, to} : undefined;
    },
    loader: async ({params: {id, to}, abortSignal}) => {
      const from = new Date(Date.parse(to) - 7 * 86400000).toISOString();
      const {component_id, events} = await this.assets.history(id, {from, to}, abortSignal, true);
      return {component_id, events};
    },
  });
  readonly recentEvents = computed(() => {
    const history = this.repairs.hasValue() ? this.repairs.value() : this.history.data();
    if (history?.component_id !== this.selected()) return [];
    return history?.events.filter(event => event.kind === 'repair' || event.kind === 'inspection')
      .sort((a, b) => Date.parse(b.at) - Date.parse(a.at)).slice(0, 3) ?? [];
  });
  private readonly injector = inject(Injector);
  readonly channel = signal('');
  readonly series = computed(() => {
    const data = this.history.data();
    const series = data?.series.filter((item) => item.id === this.channel());
    return data && series?.length ? { ...data, series } : data;
  });
  readonly component = computed(() => this.result.data()?.components.find((c) => c.id === this.selected()));
  readonly readings = computed(() => {
    const part = this.component();
    const history = this.history.data();
    return (part?.signals ?? []).map((sensor) => {
      const channel =
        history?.component_id === part?.id
          ? history?.series.find((series) => series.id === sensor.id)
          : undefined;
      const point = channel?.points.find(
        ({ observed_at, value }) => observed_at === sensor.observed_at && value === sensor.value,
      );
      const band =
        sensor.assessable && point?.expected_low != null && point.expected_high != null
          ? { low: point.expected_low, high: point.expected_high }
          : null;
      if (sensor.value === null) return { sensor, label: 'Missing reading', tone: 'attention', band: null };
      if (sensor.freshness === 'stale')
        return { sensor, label: 'Stale reading', tone: 'attention', band: null };
      if (!sensor.assessable)
        return { sensor, label: 'Cannot assess this reading', tone: 'attention', band: null };
      if (!band) return { sensor, label: 'Usable reading', tone: '', band: null };
      if (sensor.value < band.low) return { sensor, label: 'Below expected range', tone: 'attention', band };
      if (sensor.value > band.high) return { sensor, label: 'Above expected range', tone: 'attention', band };
      return { sensor, label: 'Within expected range', tone: '', band };
    });
  });
  readonly modelReadings = computed<PartReading[]>(()=> {
    const estimate=this.latest();
    return this.readings().map(({sensor,band})=>({
      id:sensor.id, code:sensor.code,name:sensor.name,unit:sensor.unit,value:sensor.value,
      low:band?.low,high:band?.high,stale:sensor.freshness==='stale',
      alert:estimate?.signal_id===sensor.id ? estimate.observed_limit?'critical':
        this.health().tone==='service'?'service':undefined : undefined,
    }));
  });
  readonly outlook = computed<MaintenanceOutlook>(() => {
    const evidence = this.evidence();
    if (!evidence) return { title: 'Loading outlook…' };

    const { versions } = evidence;
    const page = versions.data();
    if (!page) {
      return versions.problem()
        ? { title: 'Forecast could not load', detail: 'Refresh the page to try again.', tone: 'attention' }
        : { title: 'Loading outlook…' };
    }

    const latest = page.items[0];
    if (latest && latest.component_id !== this.selected()) return { title: 'Loading outlook…' };
    if (latest && evidence.waitingForMode(latest.demo_mode_version)) {
      return { title: 'Forecast updating', detail: 'Waiting for an assessment in the current demo mode.' };
    }
    if (!latest) {
      return {
        title: 'Forecast unavailable',
        detail: versions.problem()
          ? 'Refresh the page to try again.'
          : 'A remaining-life assessment has yet to be issued.',
        tone: 'attention',
      };
    }

    const detail = versions.problem() ? 'Showing the last loaded forecast.' : undefined;
    const action = latest.next_review_action;
    const cutoff = actBy(latest);
    if (latest.observed_limit) {
      return {
        title: 'Sensor limit crossed',
        detail,
        action: 'Inspect the component immediately and review maintenance timing.',
        tone: 'critical',
      };
    }
    if (latest.status === 'unavailable') {
      const reason = latest.unavailable_reason;
      return {
        title: 'Forecast unavailable',
        detail:
          detail ??
          (reason === 'no_active_model'
            ? 'There is no active prediction model for this component, so we have no estimate of its remaining operating time.'
            : reason
              ? words(reason)
              : undefined),
        action:
          reason === 'no_active_model'
            ? `Inspect the ${evidence.part().name.toLowerCase()} and check its sensor readings.`
            : action,
        tone: 'attention',
      };
    }
    if (latest.overdue || latest.first_overdue_act_by_date) {
      return {
        title: 'Maintenance deadline passed',
        detail,
        action,
        tone: 'attention',
        cutoff: latest.first_overdue_act_by_date ?? cutoff,
      };
    }
    if (latest.timing_review || latest.remaining_early === 0) {
      return { title: 'Maintenance timing needs review', detail, action, tone: 'attention', cutoff };
    }
    return {
      title: latest.remaining_expected === null ? 'No remaining-life estimate' : 'Expected remaining life',
      detail: detail ?? (latest.unconfirmed ? 'The maintenance deadline is unconfirmed.' : undefined),
      hours: latest.remaining_expected == null ? undefined : Math.max(0, latest.remaining_expected - (latest.consumed_usage ?? 0)),
      cutoff,
      action,
    };
  });
  readonly activeSignal = computed(() =>
    this.component()?.signals.find((item) => item.id === this.channel()),
  );
  readonly briefText = computed(() => {
    const asset = this.result.data();
    if (!asset) return '';
    const part = this.component();
    const outlook = this.outlook();
    const number = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 });
    const lines = [
      `${asset.name === asset.tag ? asset.tag : asset.name} · ${asset.site.name} · ${asset.group.name}`,
      `${this.conditionHeadline(asset)}. ${this.availabilityNote(asset)}`,
      this.conditionNote(asset),
    ];
    if (part) {
      lines.push(`${part.name} · ${outlook.title}. ${outlook.detail ?? ''}`.trim());
      if (outlook.hours != null)
        lines.push(`Estimated operating time remaining is ${number.format(outlook.hours)} hours.`);
      if (outlook.cutoff) lines.push(`The recorded action date is ${outlook.cutoff}.`);
      if (outlook.action) lines.push(`Next step · ${outlook.action}`);
      for (const { sensor, label } of this.readings()) {
        const value = sensor.value === null ? 'No reading' : `${number.format(sensor.value)} ${sensor.unit}`;
        lines.push(`${words(sensor.name)} · ${value} · ${label}`);
      }
    }
    if (asset.data_origin === 'synthetic') lines.push('Based on simulated equipment data.');
    return lines.filter(Boolean).join('\n');
  });
  readonly range = inject(FormBuilder).nonNullable.group(
    { from: '', to: '' },
    {
      validators: (g) => {
        const { from, to } = g.value;
        if (!validDate(from) || !validDate(to)) return { date: true };
        return from && to && instant(from) >= instant(to) ? { order: true } : null;
      },
    },
  );
  readonly context = context;
  readonly domainName = (code: string | null) =>
    equipmentDomain(code)?.name ?? (code ? words(code) : 'Unknown');
  readonly hasSubsystem = hasSubsystem;
  readonly words = words;
  readonly available = available;
  readonly driver = driver;
  conditionHeadline(asset: Asset) {
    if (asset.basis === 'last_known') return `Last known condition was ${asset.condition}`;
    if (asset.condition === 'healthy' && asset.is_incomplete)
      return 'No warning in the readings we could check';
    return conditionHeadlines[asset.condition] ?? 'Equipment condition is unknown';
  }
  availabilityNote(asset: Asset) {
    const state = available(asset.availability);
    return state === 'Unknown'
      ? 'Equipment availability is unknown.'
      : `The equipment is recorded as ${state.toLowerCase()}.`;
  }
  conditionNote(asset: Asset) {
    if (asset.basis === 'last_known') return 'This rating comes from an earlier check.';
    if (asset.is_incomplete) return 'Some required sensor readings could not be checked.';
    return '';
  }
  async copyBrief() {
    try {
      await navigator.clipboard.writeText(this.briefText());
      this.copyState.set('copied');
    } catch {
      this.copyState.set('manual');
    }
  }
  navigateTabs(event: KeyboardEvent) {
    const index = this.views.findIndex((tab) => tab.id === this.view());
    const last = this.views.length - 1;
    let next: number;
    switch (event.key) {
      case 'ArrowRight':
        next = index === last ? 0 : index + 1;
        break;
      case 'ArrowLeft':
        next = index === 0 ? last : index - 1;
        break;
      case 'Home':
        next = 0;
        break;
      case 'End':
        next = last;
        break;
      default:
        return;
    }
    event.preventDefault();
    const { id } = this.views[next];
    this.view.set(id);
    this.page.nativeElement.querySelector<HTMLElement>(`#asset-tab-${id}`)?.focus();
  }
  constructor() {
    const route = inject(ActivatedRoute);
    route.paramMap.pipe(takeUntilDestroyed()).subscribe((params) => {
      const id = params.get('aid');
      if (!id || this.id === id) return;
      this.clear();
      this.id = id;
      this.period = {};
      this.range.reset();
      const paramsQuery = route.snapshot.queryParamMap;
      const from = paramsQuery.get('from'),
        to = paramsQuery.get('to');
      this.selected.set(paramsQuery.get('component') ?? '');
      if (from && to && Number.isFinite(Date.parse(from)) && Date.parse(from) < Date.parse(to)) {
        this.period = { from: new Date(from).toISOString(), to: new Date(to).toISOString() };
        this.range.setValue({ from: localTime(Date.parse(from)), to: localTime(Date.parse(to)) });
        this.channel.set(paramsQuery.get('signal') ?? '');
        this.view.set('readings');
      }
      void this.refresh().then((ok) => {
        if (ok && this.period['from']) {
          this.openView('readings', 'asset-observations');
        }
      });
    });
    this.updates.subscribe({
      topics: assetTopics,
      visible: (change) =>
        change.topic === 'condition' || change.object_id === this.id || change.object_id === this.selected(),
      refetch: () => this.refresh(true),
      clear: () => this.clear(),
    });
  }
  private clear() {
    this.result.clear();
    this.history.clear();
    this.selected.set('');
    this.scenarioOpen.set(false);
    this.channel.set('');
    this.view.set('overview');
    this.copyState.set('ready');
  }
  async refresh(background = false) {
    const ok = await this.result.read((signal) => this.assets.detail(this.id, signal, background));
    const current = this.result.data();
    if (!ok || !current) {
      if (!current) this.history.clear();
      return false;
    }
    if (!this.component()) {
      this.selected.set(
        current.components.find((c) => c.id === current.driving_component_id)?.id ??
          current.components[0]?.id ??
          '',
      );
      this.history.clear();
    }
    const evidence = this.evidence();
    if (!background && evidence?.part().id === this.selected()) void evidence.refresh();
    return this.selected() ? this.loadHistory(background) : true;
  }
  select(id: string) {
    if (id === this.selected()) return;
    this.selected.set(id);
    this.channel.set('');
    this.copyState.set('ready');
    this.history.clear();
    void this.loadHistory();
  }
  viewTrend(id: string) {
    this.channel.set(id);
    this.openView('readings', 'asset-observations');
  }
  openView(view: AssetView, target: string) {
    if (view === 'readings') this.showPrevious.set(false);
    this.view.set(view);
    afterNextRender(
      () => {
        const heading = this.page.nativeElement.querySelector<HTMLElement>('#' + target);
        heading?.focus({ preventScroll: true });
        heading?.scrollIntoView({ block: 'start' });
      },
      { injector: this.injector },
    );
  }
  private loadHistory(background = false) {
    return this.history.read((signal) =>
      this.assets.history(this.selected(), this.period, signal, background),
    );
  }
  applyRange() {
    if (this.range.invalid) {
      this.range.markAllAsTouched();
      return;
    }
    const { from, to } = this.range.getRawValue();
    this.showPrevious.set(false);
    this.period = compact({ from: instant(from), to: instant(to) });
    this.history.clear();
    void this.loadHistory();
  }
  inspect(at: string) {
    const t = Date.parse(at);
    this.range.setValue({ from: localTime(t - 3600000), to: localTime(t + 3600000) });
    this.applyRange();
  }
  showEvidence(period: EvidencePeriod) {
    this.channel.set('');
    const start = Date.parse(period.from),
      end = Date.parse(period.to);
    // History cutoffs are inclusive. Expand a single reading into a visible
    // interval and include its millisecond precision in the actual query.
    if (start === end) this.inspect(period.from);
    else {
      this.range.setValue({ from: localTime(start), to: localTime(Math.ceil(end / 1000) * 1000) });
      this.period = { ...period };
      this.history.clear();
      void this.loadHistory();
    }
    this.openView('readings', 'asset-observations');
  }
}
