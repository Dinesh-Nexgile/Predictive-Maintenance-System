import { Component, computed, DestroyRef, effect, ElementRef, inject, signal, viewChild } from '@angular/core';
import { DatePipe, DecimalPipe, NgTemplateOutlet, TitleCasePipe } from '@angular/common';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { ApiClient, ProblemHandler } from '../core/api';
import { GlyphComponent } from '../core/login-machine';
import type { Types } from '../core/session';
import type { ModelPart } from './equipment-parts';
import { LiveMachineDirective } from './live-machine';
import { conditionLabels, LiveTrendComponent, readingCondition, type LiveTrendSample } from './live-trend';
import { LiveWorkflowComponent, type LiveAction, type LiveDecision } from './live-workflow';
import { liveRecordedTime } from './live-time';

type Fleet = Types['LiveStatus'];
type Unit = Types['LiveUnit'];
type Filter = 'all' | 'alerts' | 'critical' | 'jobs' | 'ready' | 'review' | 'reports';
type RefreshFeedback = { at: string } | { message: string };

const urgent = new Set(['Watch', 'Warning', 'Review', 'Limit']);
const plannerQueue = new Set<Types['LiveCase']['stage']>(['review', 'recheck', 'follow_up', 'ready']);
const reportStages: readonly Types['LiveCase']['stage'][] = ['follow_up', 'ready', 'verifying', 'released'];
const statusOrder = ['Limit', 'Warning', 'Review', 'Watch', 'Service', 'Learning', 'Healthy'];
const scenarioOrder = { baseline: 0, gradual: 1, recurring: 2 };
const activityMarkers = [
  {
    match: /return to service|readings returned to normal/i,
    tone: 'good',
    icon: 'm5 12 4 4L19 6',
  },
  {
    match: /reached its limit|sensor feed interrupted/i,
    tone: 'critical',
    icon: 'M12 7v6m0 4h.01M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0',
  },
  {
    match: /confirmed drift|awaiting confirmation|outside the expected range|signals disagree|unclassified anomaly|controlled sensor drift/i,
    tone: 'watch',
    icon: 'M2 12h5l3-7 4 14 3-7h5',
  },
  {
    match: /repair|service started|automatic service|assigned to/i,
    tone: 'work',
    icon: 'M14 6a4 4 0 0 1 5-3l-3 3 2 2 3-3a4 4 0 0 1-5 5l-9 9-3-3 10-10Z',
  },
];
const activityDefault = {
  tone: 'neutral',
  icon: 'M12 7v5l3 2M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0',
};

@Component({
  selector: 'app-live-monitoring',
  imports: [
    DatePipe, DecimalPipe, GlyphComponent, NgTemplateOutlet, RouterLink, TitleCasePipe,
    LiveMachineDirective, LiveTrendComponent, LiveWorkflowComponent,
  ],
  templateUrl: './live-monitoring.html',
  styleUrls: ['./live-monitoring.css', '../../../public/live-component-art.css'],
})
export class LiveMonitoringComponent {
  private api = inject(ApiClient);
  private problems = inject(ProblemHandler);
  private readonly route = inject(ActivatedRoute).snapshot;
  protected readonly technicianWork = this.route.data['technicianWork'] === true;
  protected readonly startView = this.route.queryParamMap.get('view');
  protected readonly modelView = signal<'inspection' | 'operating'>('inspection');
  protected readonly refreshing = signal(false);
  protected readonly refreshFeedback = signal<RefreshFeedback | null>(null);
  protected readonly modelTurn = signal(0);
  protected readonly inspectedPart = signal<ModelPart | null>(null);
  protected readonly assignmentUnavailable = signal(false);
  protected readonly recordedTime = liveRecordedTime;
  protected readonly packetTime = computed(() => Date.parse(this.data()?.received ?? ''));
  private readonly rosterList = viewChild<ElementRef<HTMLElement>>('rosterList');
  private readonly selectedKey = computed(() => this.data()?.detail?.key);
  private readonly maintenanceControls = viewChild<ElementRef<HTMLElement>>('maintenanceControls');
  private readonly trendPanel = viewChild<ElementRef<HTMLElement>>('liveTrend');
  private readonly equipmentTitle = viewChild<ElementRef<HTMLElement>>('equipmentTitle');
  private timer?: ReturnType<typeof setTimeout>;
  private current?: AbortController;
  private destroyed = false;
  private unitParam = (this.technicianWork ? this.route.paramMap : this.route.queryParamMap).get('unit') ?? '';
  private key = /^(AIR|SEA|CNC|LND)-(0[1-9]|10)$/.test(this.unitParam) ? this.unitParam : '';
  private keepUnit = !!this.key;
  data = signal<Fleet | null>(null);
  error = signal('');
  note = signal('');
  busy = signal(false);
  detached = signal(false);
  query = signal('');
  category = signal('');
  readonly categories = [
    { prefix: 'AIR', name: 'Aircraft' },
    { prefix: 'SEA', name: 'Marine' },
    { prefix: 'LND', name: 'Land vehicles' },
    { prefix: 'CNC', name: 'Factory' },
  ];
  protected readonly scenarioLabels = { baseline: 'Healthy reference', gradual: 'Gradual wear', recurring: 'Recurring wear' };
  protected readonly scenarioDescriptions = {
    baseline: 'Runs without a scheduled fault. Compare its readings with the other units in this category.',
    gradual: 'Shows how a reading changes as wear progresses toward the operating limit.',
    recurring: 'Starts with more advanced wear. After a completed repair and planner release, it runs normally for 36 operating hours before wear starts again.',
  };
  categoryUnits = computed(() => (this.data()?.units ?? []).filter((x) => x.key.startsWith(this.category())));
  filter = signal<Filter>(
    this.startView === 'jobs' || this.startView === 'alerts' || this.startView === 'critical' ||
    this.startView === 'review' || this.startView === 'reports'
      ? this.startView : 'all',
  );
  channel = signal(-1);
  lifetime = signal(false);
  span = signal(72);
  selection = signal<'primary' | 'alternate'>('primary');
  unit = computed(() => this.data()?.units?.find((x) => x.key === this.data()?.detail?.key));
  selected = computed(() => this.data()?.detail);
  protected readonly relatedEquipment = computed(() => {
    const selected = this.unit();
    if (!selected) return [];
    const category = selected.key.split('-')[0];
    const peers = this.categoryUnits()
      .filter(unit => unit.key !== selected.key && unit.key.startsWith(category + '-'));
    const reference = peers.find(unit => unit.profile === selected.profile && unit.scenario === 'baseline')
      ?? peers.find(unit => unit.scenario === 'baseline');
    const otherWear = (unit: Unit) => unit.scenario && unit.scenario !== 'baseline' && unit.scenario !== selected.scenario;
    const wear = peers.find(unit => unit.profile === selected.profile && otherWear(unit)) ?? peers.find(otherWear);
    return [...new Set([reference, wear].filter(unit => unit !== undefined))];
  });
  protected readonly assignmentAvailable = computed(() => {
    const detail = this.selected();
    return !this.technicianWork || !!(this.data()?.technician && detail?.key === this.unitParam && detail?.workflow?.assignment);
  });
  protected readonly faultSensorIndex = computed(() => {
    const detail = this.selected();
    const finding = detail?.workflow?.inspection;
    return detail && finding
      ? detail.signals.findIndex(sensor => sensor.name === finding.signal && sensor.unit === finding.unit)
      : -1;
  });
  protected readonly sensorReadings = computed(() => {
    const detail = this.selected();
    if (!detail) return [];
    const hour = this.data()?.hour ?? 0;
    const inspection = detail.workflow?.inspection;
    return detail.signals.map((sensor, index) => {
      const reading = (value: number | null, hour: number | null, source: string) => {
        const condition = value === null ? null : readingCondition(sensor, value);
        return { value, hour, source, condition, label: condition ? conditionLabels[condition] : '' };
      };
      if (sensor.value !== null) return reading(sensor.value, hour, 'Latest reading');
      const buffered = detail.history.findLast(row => row[0] != null && row[index + 1] != null);
      const observedAt = inspection?.signal === sensor.name && inspection.unit === sensor.unit && inspection.value !== null
        ? inspection.observed_at : null;
      if (buffered && (observedAt === null || buffered[0]! >= observedAt))
        return reading(buffered[index + 1], buffered[0], 'Last measured');
      if (observedAt !== null && inspection)
        return reading(inspection.value, observedAt, 'From automatic inspection');
      return reading(null, null, 'No reading available');
    });
  });
  protected readonly inspectedSensor = computed(() => {
    const code = this.inspectedPart()?.signal;
    const sensors = this.selected()?.signals ?? [];
    const index = code ? sensors.findIndex(sensor => sensor.code === code) : -1;
    if (index < 0) return null;
    const sensor = sensors[index];
    const reading = this.sensorReadings()[index];
    const { condition } = reading;
    return {
      index, sensor, reading,
      tone: condition === 'limit' ? 'critical' : condition === 'outside' ? 'warning' : condition ?? 'idle',
    };
  });
  alert = computed(() => urgent.has(this.unit()?.status || ''));
  protected readonly activity = computed(() =>
    (this.selected()?.events ?? []).map(({ hour, message }) => {
      const { tone, icon } = activityMarkers.find(({ match }) => match.test(message)) ?? activityDefault;
      const [title, detail] = message.split(' · ', 2);
      return { hour, title, detail, tone, icon };
    }),
  );
  readonly baselineSamples = 72;
  readonly evidenceSegments = [1, 2, 3, 4, 5];
  readonly detectionLabels: Readonly<Record<string, string>> = {
    Healthy: 'Healthy',
    Watch: 'Watching for drift',
    Warning: 'Confirmed drift',
    Review: 'Review needed',
    Limit: 'Operating limit reached',
    Learning: 'Building a baseline',
    Service: 'Under maintenance',
    Offline: 'Sensor feed interrupted',
  };
  private motionPreference = matchMedia('(prefers-reduced-motion: reduce)');
  paused = signal(this.motionPreference.matches);
  stale = signal(false);
  private packet = computed(() => this.data()?.hour);
  operation = computed(() => {
    const d = this.selected();
    const status = this.unit()?.status;
    if (this.detached() || this.stale() || status === 'Offline') return 'Waiting for feed';
    if (d?.workflow?.stage === 'follow_up') return 'Held for follow-up';
    if (status === 'Service' || d?.load === 'maintenance') return 'In service';
    if (status === 'Limit' || d?.load === 'stopped') return 'Stopped';
    if (!d?.signals.some((s) => s.value !== null)) return 'No readings';
    if (d.workflow?.stage === 'verifying' || d.workflow?.stage === 'ready') return 'Verification run';
    return d.load === 'startup' ? 'Starting' : 'Running';
  });
  running = computed(() => ['Running', 'Starting', 'Verification run'].includes(this.operation()));
  moving = computed(() => this.running() && !this.paused());
  // Scale each effect using the sensor's operating band and catalogue limit.
  protected readonly machineReadings = computed(() => {
    const sensors = this.selected()?.signals ?? [];
    const heat = sensors.find(sensor => sensor.code === 'H' || sensor.code === 'T');
    const pressure = sensors.find(sensor => sensor.code === 'P');
    const clamp = (value: number) => Math.max(0, Math.min(1, value));
    let warmth: number | null = null;
    let compression: number | null = null;
    if (heat && heat.value !== null) {
      const span = heat.high - heat.low || 1;
      const normal = clamp((heat.value - heat.low) / span);
      const excess = clamp((heat.value - heat.high) / Math.max(heat.limit - heat.high, span));
      warmth = 0.14 + 0.38 * normal + 0.48 * excess;
    }
    if (pressure && pressure.value !== null) {
      const span = pressure.high - pressure.low || 1;
      const low = Math.min(pressure.limit, pressure.low - span);
      const high = Math.max(pressure.limit, pressure.high + span / 2);
      compression = clamp((pressure.value - low) / (high - low));
    }
    return { heat: warmth, pressure: compression };
  });
  tone = computed(() =>
    this.unit()?.status === 'Limit'
      ? 'critical'
      : !this.running()
        ? 'neutral'
        : this.alert()
          ? 'warning'
          : 'live',
  );
  protected readonly signalStates = computed(() => {
    const detail = this.selected();
    return detail?.signals.map((sensor, i) => {
      const flagged = this.alert() && i === detail.sensor;
      if (flagged && this.unit()?.status === 'Limit') return 'critical';
      if (sensor.value === null || !this.running()) return 'idle';
      return flagged || sensor.value < sensor.low || sensor.value > sensor.high ? 'warning' : 'normal';
    }) ?? [];
  });
  counts = computed(() => {
    const rows = this.categoryUnits();
    return {
      all: rows.length,
      alerts: rows.filter((x) => urgent.has(x.status)).length,
      critical: rows.filter((x) => x.status === 'Limit').length,
      jobs: rows.filter((x) => x.job && x.workflow !== 'released').length,
      review: rows.filter(x => x.workflow && plannerQueue.has(x.workflow)).length,
      reports: rows.filter(x => x.workflow && reportStages.includes(x.workflow)).length,
      ready: rows.filter((x) => x.can_inject).length,
    };
  });
  list = computed(() => {
    const q = this.query().trim().toLowerCase();
    const view = this.filter();
    return this.categoryUnits()
      .filter((x) => {
        if (view === 'alerts' && !urgent.has(x.status)) return false;
        if (view === 'critical' && x.status !== 'Limit') return false;
        if (view === 'jobs' && !x.job) return false;
        if (view === 'review' && (!x.workflow || !plannerQueue.has(x.workflow))) return false;
        if (view === 'reports' && (!x.workflow || !reportStages.includes(x.workflow))) return false;
        if (view === 'ready' && !x.can_inject) return false;
        return (x.key + ' ' + x.name + ' ' + x.profile).toLowerCase().includes(q);
      })
      .sort((a, b) => {
        if (view === 'all' && a.scenario && b.scenario) {
          const category = (unit: Unit) => this.categories.findIndex(item => unit.key.startsWith(item.prefix));
          return category(a) - category(b) || scenarioOrder[a.scenario] - scenarioOrder[b.scenario];
        }
        if (view === 'reports') return reportStages.indexOf(a.workflow ?? 'review') - reportStages.indexOf(b.workflow ?? 'review');
        return view === 'jobs'
          ? Number(a.workflow === 'released') - Number(b.workflow === 'released') ||
            Number(!['Assigned', 'In service'].includes(a.job!)) -
              Number(!['Assigned', 'In service'].includes(b.job!))
          : statusOrder.indexOf(a.status) - statusOrder.indexOf(b.status);
      });
  });
  readonly pins: Partial<Record<string, number[][]>> = {
    L01: [
      [238, 287],
      [555, 248],
      [423, 161],
    ],
    M01: [
      [257, 253],
      [459, 237],
    ],
    A03: [
      [528, 213],
      [252, 233],
    ],
    N01: [
      [499, 101],
      [502, 277],
    ],
  };
  index = computed(() => {
    if (this.channel() >= 0) return this.channel();
    const flagged = this.faultSensorIndex();
    return this.technicianWork && flagged >= 0 ? flagged : this.selected()?.sensor ?? 0;
  });
  protected readonly rangeEvidence = computed(() => {
    const sensor = this.selected()?.signals[this.index()];
    const reading = this.sensorReadings()[this.index()];
    if (!sensor || !reading) return;
    const value = reading.value ?? sensor.low;
    const min = Math.min(sensor.low, sensor.limit, value);
    const max = Math.max(sensor.high, sensor.limit, value);
    const padding = Math.max((max - min) * 0.1, 0.01);
    const position = (point: number) => 100 * (point - min + padding) / (max - min + 2 * padding);
    const condition = reading.value === null ? null : readingCondition(sensor, reading.value);
    return {
      sensor, reading, condition, label: condition ? conditionLabels[condition] : null,
      normalStart: position(sensor.low), normalWidth: position(sensor.high) - position(sensor.low),
      limitPosition: position(sensor.limit), observedPosition: position(value),
    };
  });
  protected readonly lastEstimate = computed(() => {
    const cycle = this.unit()?.cycle;
    return this.selected()?.predictions.findLast(([, serviceCycle, estimate]) => serviceCycle === cycle && estimate);
  });
  graph = computed(() => {
    const detail = this.selected();
    const frame = this.data();
    if (!detail || !frame) return;
    const { hour, received } = frame;
    const span = this.span();
    const start = hour - span + 1;
    const index = this.index();
    const cycle = this.unit()?.cycle;
    const life = this.lifetime();
    const signal = detail.signals[index];
    let samples: LiveTrendSample[];
    if (life) {
      // The model runs at checkpoints. Only an explicitly withheld estimate breaks the series.
      samples = detail.predictions
        .filter(([at, serviceCycle]) => at >= start && at <= hour && serviceCycle === cycle)
        .map(([at, , estimate]) => ({
          hour: at,
          value: estimate?.[1] ?? null,
          range: estimate?.[0] != null && estimate[2] != null ? [estimate[0], estimate[2]] : undefined,
        }));
    } else {
      const readings = new Map<number, number>();
      for (const row of detail.history) {
        const at = row[0];
        const value = row[index + 1];
        if (at != null && at >= start && at <= hour && value != null) readings.set(at, value);
      }
      samples = Array.from({ length: span }, (_, offset) => {
        const at = start + offset;
        return { hour: at, value: readings.get(at) ?? null };
      });
    }
    if (!samples.some(point => point.value !== null)) return;
    return {
      key: `${this.data()?.session}:${detail.key}:${life ? `life-${cycle}` : signal.id}:${span}`,
      hour,
      received,
      span,
      samples,
      signal: life ? null : signal,
    };
  });
  constructor() {
    const preference = () => this.paused.set(this.motionPreference.matches);
    this.motionPreference.addEventListener('change', preference);
    // Identical responses from a stalled simulator must not keep the machine turning.
    effect((cleanup) => {
      const hour = this.packet();
      this.stale.set(false);
      if (hour === undefined) return;
      const timer = setTimeout(() => this.stale.set(true), 4000);
      cleanup(() => clearTimeout(timer));
    });
    effect((cleanup) => {
      const roster = this.rosterList()?.nativeElement;
      const key = this.selectedKey();
      this.filter();
      this.category();
      this.query();
      if (!roster || !key) return;
      const frame = requestAnimationFrame(() => {
        const active = roster.querySelector<HTMLElement>(`[data-unit="${key}"]`);
        if (!active) return;
        const listBounds = roster.getBoundingClientRect();
        const row = active.getBoundingClientRect();
        if (row.top < listBounds.top) roster.scrollTop += row.top - listBounds.top - 2;
        else if (row.bottom > listBounds.bottom) roster.scrollTop += row.bottom - listBounds.bottom + 2;
      });
      cleanup(() => cancelAnimationFrame(frame));
    });
    inject(DestroyRef).onDestroy(() => {
      this.motionPreference.removeEventListener('change', preference);
      this.destroyed = true;
      clearTimeout(this.timer);
      this.current?.abort();
    });
    if (this.technicianWork && !this.key) this.assignmentUnavailable.set(true);
    else void this.refresh();
  }
  view(filter: Filter) {
    this.filter.set(filter);
    this.matchSelection();
  }
  showEvidence(sensor: number, life = false) {
    const chart = this.trendPanel()?.nativeElement;
    this.channel.set(sensor);
    this.lifetime.set(life);
    chart?.focus({ preventScroll: true });
    chart?.scrollIntoView({ block: 'start' });
  }
  protected async openRelatedEquipment(key: string) {
    this.query.set('');
    this.filter.set('all');
    this.lifetime.set(false);
    await this.choose(key);
    requestAnimationFrame(() => {
      if (this.selectedKey() !== key || this.destroyed) return;
      const title = this.equipmentTitle()?.nativeElement;
      title?.focus({ preventScroll: true });
      title?.scrollIntoView({ block: 'nearest' });
    });
  }
  protected showMaintenance() {
    const panel = this.maintenanceControls()?.nativeElement;
    panel?.focus({ preventScroll: true });
    panel?.scrollIntoView({ block: 'nearest' });
  }
  matchSelection(filterChanged = true) {
    if (this.technicianWork) return;
    if (filterChanged) this.keepUnit = false;
    const matches = this.list();
    if (matches.some(x => x.key === this.key)) return;
    if (this.keepUnit) this.filter.set('all');
    else if (matches.length) this.choose(matches[0].key, false);
  }
  protected rotateModel(step: number) {
    this.modelTurn.update(turn => (turn + step + 8) % 8);
  }
  protected inspectPart(part: ModelPart | null) {
    this.inspectedPart.set(part);
    const linked = this.inspectedSensor();
    if (linked) {
      this.channel.set(linked.index);
      this.lifetime.set(false);
    }
  }
  protected selectSensor(index: number) {
    this.inspectedPart.set(null);
    this.channel.set(index);
    this.lifetime.set(false);
  }
  choose(key: string, keepUnit = true) {
    if (this.busy()) return;
    this.keepUnit = keepUnit;
    if (key === this.key) return;
    this.key = key;
    this.note.set('');
    this.error.set('');
    this.refreshFeedback.set(null);
    this.channel.set(-1);
    this.selection.set('primary');
    this.detached.set(true);
    return this.refresh();
  }
  protected refreshManually() {
    if (!this.refreshing()) void this.refresh(true);
  }

  private async refresh(manual = false) {
    if (this.destroyed || this.busy() || this.assignmentUnavailable()) return;
    if (manual) {
      this.refreshing.set(true);
      this.refreshFeedback.set(null);
    }
    clearTimeout(this.timer);
    this.current?.abort();
    const controller = new AbortController();
    this.current = controller;
    try {
      const result = await this.api.get('/api/v1/pm/live', {
        query: this.key ? { unit: this.key } : {},
        background: !manual,
        signal: manual ? AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]) : controller.signal,
      });
      if (controller.signal.aborted) return;
      const before = this.data();
      if (manual) {
        const outcome: RefreshFeedback = result.status === 'online'
          ? { at: new Date().toISOString() }
          : { message: result.status === 'empty' ? 'No live equipment available.' : 'Live feed unavailable. Retrying automatically.' };
        this.refreshFeedback.set(outcome);
      } else if (result.status === 'online') {
        this.refreshFeedback.update(feedback => feedback && 'message' in feedback ? null : feedback);
      }
      if (before?.session && result.session && before.session !== result.session)
        this.note.set('The simulator restarted. A new live run is connected.');
      this.data.set(result);
      this.detached.set(false);
      if (result.detail) {
        if (!this.key) this.key = result.detail.key;
        this.matchSelection(false);
      }
    } catch (e) {
      if (!controller.signal.aborted) {
        this.detached.set(true);
        if (manual) this.refreshFeedback.set({ message: 'Could not refresh the live feed. Retrying automatically.' });
        if (this.problems.parse(e).status === 404) {
          this.data.set(null);
          if (this.technicianWork) this.assignmentUnavailable.set(true);
          else {
            this.key = '';
            this.keepUnit = false;
          }
        }
      }
    } finally {
      if (manual) this.refreshing.set(false);
      if (!controller.signal.aborted && !this.destroyed && !this.assignmentUnavailable())
        this.timer = setTimeout(() => void this.refresh(), 1000);
    }
  }
  protected unitStatus(unit: Unit) {
    if (unit.workflow === 'ready') return 'Release review';
    if (unit.workflow === 'verifying') return 'Verifying';
    if (unit.workflow === 'follow_up') return 'Follow-up';
    return unit.status;
  }
  act(command: 'primary' | 'alternate' | 'fast' | 'normal') {
    return this.submitDecision({ command });
  }
  async submitDecision(decision: LiveDecision) {
    const f = this.data(),
      u = this.unit();
    if (!f || !u || this.busy() || this.detached() || u.key !== this.key) return;
    this.current?.abort();
    clearTimeout(this.timer);
    this.busy.set(true);
    this.error.set('');
    this.note.set('');
    const params = {
      session: f.session,
      id: u.key,
      cycle: u.cycle,
      incident: u.incident,
    };
    const command = decision.command;
    try {
      if (decision.command === 'start' || decision.command === 'complete')
        await this.api.post('/api/v1/pm/live/work', { ...params, ...decision });
      else await this.api.post('/api/v1/pm/live/plan', { ...params, ...decision });
      if (command === 'assign' || command === 'release') this.keepUnit = true;
      if (command === 'primary' || command === 'alternate') {
        this.channel.set(command === 'primary' ? 0 : 1);
        this.filter.set('all');
        this.lifetime.set(false);
        this.span.set(24);
      }
      const messages: Record<LiveAction, string> = {
        primary: 'Drift started. Watch the measurements and wait for the model.',
        alternate: 'Drift started. Watch the measurements and wait for the model.',
        normal: 'Live simulator running at normal speed.',
        fast: 'Live simulator running at four times speed.',
        watch: 'Planner decision recorded. This unit is under observation.',
        recheck: 'Another sensor check was requested.',
        assign: 'Assigned to PM Technician. The assignment is visible in My jobs.',
        start: 'Technician work started. The unit is isolated.',
        complete: 'Technician report sent to the planner.',
        release: 'Planner release recorded. The unit is back in service.',
      };
      this.note.set(messages[command]);
    } catch (e) {
      this.error.set(this.problems.parse(e).title);
    } finally {
      this.busy.set(false);
      void this.refresh();
    }
  }
}
