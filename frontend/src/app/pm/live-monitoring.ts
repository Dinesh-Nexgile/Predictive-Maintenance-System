import { Component, computed, DestroyRef, effect, inject, signal } from '@angular/core';
import { DatePipe, DecimalPipe, TitleCasePipe } from '@angular/common';
import { ActivatedRoute } from '@angular/router';
import { ApiClient, ProblemHandler } from '../core/api';
import { GlyphComponent } from '../core/login-machine';
import type { Types } from '../core/session';
import { LiveMachineDirective } from './live-machine';
import { LiveTrendComponent, type LiveTrendPoint } from './live-trend';

type Fleet = Types['LiveStatus'];
type Unit = Types['LiveUnit'];
type Action = Types['LivePlan']['command'] | Types['LiveWork']['command'];
type Filter = 'all' | 'alerts' | 'critical' | 'jobs' | 'ready';

const urgent = new Set(['Watch', 'Warning', 'Review', 'Limit']);
const statusOrder = ['Limit', 'Warning', 'Review', 'Watch', 'Service', 'Learning', 'Healthy'];
const activityMarkers = [
  {
    match: /^Return to service verified$|^Readings returned to normal$/,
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
  imports: [DatePipe, DecimalPipe, GlyphComponent, TitleCasePipe, LiveMachineDirective, LiveTrendComponent],
  templateUrl: './live-monitoring.html',
  styleUrl: './live-monitoring.css',
})
export class LiveMonitoringComponent {
  private api = inject(ApiClient);
  private problems = inject(ProblemHandler);
  protected readonly startView = inject(ActivatedRoute).snapshot.queryParamMap.get('view');
  private timer?: ReturnType<typeof setTimeout>;
  private current?: AbortController;
  private destroyed = false;
  private unitParam = inject(ActivatedRoute).snapshot.queryParamMap.get('unit') ?? '';
  private key = /^(AIR|SEA|CNC|LND)-(0[1-9]|10)$/.test(this.unitParam) ? this.unitParam : '';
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
  categoryUnits = computed(() => (this.data()?.units ?? []).filter((x) => x.key.startsWith(this.category())));
  filter = signal<Filter>(
    this.startView === 'jobs' || this.startView === 'alerts' || this.startView === 'critical'
      ? this.startView : 'all',
  );
  channel = signal(-1);
  lifetime = signal(false);
  span = signal(72);
  selection = signal<'primary' | 'alternate'>('primary');
  unit = computed(() => this.data()?.units?.find((x) => x.key === this.data()?.detail?.key));
  selected = computed(() => this.data()?.detail);
  protected readonly identifiers = computed(() => {
    const detail = this.selected();
    if (!detail) return [];
    return [
      {
        name: 'Equipment',
        rows: [
          { name: 'Asset', code: null, id: detail.asset_id },
          { name: 'Component', code: null, id: detail.component_id },
        ],
      },
      {
        name: 'Sensors',
        rows: detail.signals.map(({ name, code, id }) => ({ name, code, id })),
      },
    ];
  });
  protected readonly identifiersOpen = signal(false);
  protected readonly idCopy = signal<{ id: string; label: string; copied: boolean } | null>(null);
  alert = computed(() => urgent.has(this.unit()?.status || ''));
  protected readonly maintenanceStages = ['Repair', 'Verify', 'Return to service'];
  protected readonly maintenanceStep = computed(() => {
    const unit = this.unit();
    if (!unit) return null;
    if (unit.job === 'Returning') return 1;
    if (unit.job === 'Assigned' || unit.status === 'Service') return 0;
    if (this.alert()) return null;
    if (unit.job === 'Verifying') return 1;
    if (unit.job === 'Verified') return this.maintenanceStages.length;
    return null;
  });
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
    if (status === 'Service' || d?.load === 'maintenance') return 'In service';
    if (status === 'Limit' || d?.load === 'stopped') return 'Stopped';
    if (!d?.signals.some((s) => s.value !== null)) return 'No readings';
    return d.load === 'startup' ? 'Starting' : 'Running';
  });
  running = computed(() => ['Running', 'Starting'].includes(this.operation()));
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
  traces = computed(() => {
    const d = this.selected();
    const now = this.packet() ?? 0;
    if (!d) return [];
    const recent = d.history.filter((row) => row[0]! > now - 24);
    return d.signals.map((s, i) => {
      const values = recent.map((row) => row[i + 1]).filter((v) => v !== null);
      const low = Math.min(s.low, ...values);
      const span = Math.max(s.high, ...values) - low || 1;
      let line = '',
        end: number | null = null,
        previous = -Infinity;
      for (const row of recent) {
        const h = row[0]!,
          v = row[i + 1];
        if (v === null) continue;
        const x = 3 + 94 * (1 - (now - h) / 23);
        const y = 20 - (17 * (v - low)) / span;
        line += (previous === h - 1 ? 'L' : 'M') + x.toFixed(1) + ' ' + y.toFixed(1);
        if (h === now) end = y;
        previous = h;
      }
      const flagged = this.alert() && i === d.sensor;
      const state =
        flagged && this.unit()?.status === 'Limit'
          ? 'critical'
          : s.value === null || !this.running()
            ? 'idle'
            : flagged || s.value < s.low || s.value > s.high
              ? 'warning'
              : 'normal';
      return { line, end, state };
    });
  });
  counts = computed(() => {
    const rows = this.categoryUnits();
    return {
      all: rows.length,
      alerts: rows.filter((x) => urgent.has(x.status)).length,
      critical: rows.filter((x) => x.status === 'Limit').length,
      jobs: rows.filter((x) => x.job && x.job !== 'Verified').length,
      ready: rows.filter((x) => x.can_inject).length,
    };
  });
  list = computed(() => {
    const q = this.query().trim().toLowerCase();
    return this.categoryUnits()
      .filter((x) => {
        if (this.filter() === 'alerts' && !urgent.has(x.status)) return false;
        if (this.filter() === 'critical' && x.status !== 'Limit') return false;
        if (this.filter() === 'jobs' && !x.job) return false;
        if (this.filter() === 'ready' && !x.can_inject) return false;
        return (x.key + ' ' + x.name + ' ' + x.profile).toLowerCase().includes(q);
      })
      .sort((a, b) =>
        this.filter() === 'jobs'
          ? Number(a.job === 'Verified') - Number(b.job === 'Verified') ||
            Number(!['Assigned', 'In service'].includes(a.job!)) -
              Number(!['Assigned', 'In service'].includes(b.job!))
          : statusOrder.indexOf(a.status) - statusOrder.indexOf(b.status),
      );
  });
  readonly pins: Record<string, number[][]> = {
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
  index = computed(() => (this.channel() >= 0 ? this.channel() : (this.selected()?.sensor ?? 0)));
  graph = computed(() => {
    const detail = this.selected();
    if (!detail) return;
    const hour = this.data()?.hour ?? 0;
    const span = this.span();
    const start = hour - span + 1;
    const index = this.index();
    const cycle = this.unit()?.cycle;
    const life = this.lifetime();
    const signal = detail.signals[index];
    const readings = new Map<number, LiveTrendPoint>();
    if (life) {
      for (const [at, serviceCycle, estimate] of detail.predictions) {
        if (at < start || at > hour || serviceCycle !== cycle || estimate?.[1] == null) continue;
        const range: [number, number] | undefined = estimate[0] != null && estimate[2] != null
          ? [estimate[0], estimate[2]] : undefined;
        readings.set(at, { hour: at, value: estimate[1], range });
      }
    } else {
      for (const row of detail.history) {
        const at = row[0];
        const value = row[index + 1];
        if (at != null && at >= start && at <= hour && value != null) {
          readings.set(at, { hour: at, value });
        }
      }
    }
    if (!readings.size) return;
    return {
      hour,
      span,
      points: Array.from({ length: span }, (_, offset) => readings.get(start + offset) ?? null),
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
    inject(DestroyRef).onDestroy(() => {
      this.motionPreference.removeEventListener('change', preference);
      this.destroyed = true;
      clearTimeout(this.timer);
      this.current?.abort();
    });
    void this.refresh();
  }
  view(filter: Filter) {
    this.filter.set(filter);
    this.matchSelection();
  }
  showEvidence(chart: HTMLElement, sensor: number, life = false) {
    this.channel.set(sensor);
    this.lifetime.set(life);
    chart.focus({ preventScroll: true });
    chart.scrollIntoView({ block: 'nearest' });
  }
  protected async copyIdentifier(id: string, label: string) {
    const unit = this.key;
    this.idCopy.set(null);
    let copied: boolean;
    try {
      await navigator.clipboard.writeText(id);
      copied = true;
    } catch {
      copied = false;
    }
    if (this.key === unit) this.idCopy.set({ id, label, copied });
  }
  matchSelection() {
    const matches = this.list();
    if (matches.length && !matches.some((x) => x.key === this.key)) this.choose(matches[0].key);
  }
  choose(key: string) {
    if (this.busy() || key === this.key) return;
    this.key = key;
    this.idCopy.set(null);
    this.note.set('');
    this.error.set('');
    this.channel.set(-1);
    this.lifetime.set(false);
    this.selection.set('primary');
    this.detached.set(true);
    void this.refresh();
  }
  async refresh() {
    if (this.destroyed || this.busy()) return;
    clearTimeout(this.timer);
    this.current?.abort();
    const controller = new AbortController();
    this.current = controller;
    try {
      const result = await this.api.get('/api/v1/pm/live', {
        query: this.key ? { unit: this.key } : {},
        background: true,
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      const before = this.data();
      if (before?.session && result.session && before.session !== result.session)
        this.note.set('The simulator restarted. A new live run is connected.');
      if (
        before?.detail?.key === result.detail?.key &&
        this.unit()?.status !== result.units?.find((u) => u.key === this.key)?.status
      )
        this.note.set('');
      this.data.set(result);
      this.detached.set(false);
      if (result.detail) {
        if (!this.key) this.key = result.detail.key;
        const view = this.filter();
        const selected = this.unit();
        const matchesAlert = (status: string) => view === 'critical' ? status === 'Limit' : urgent.has(status);
        if (
          (view === 'alerts' || view === 'critical') &&
          selected?.job &&
          !matchesAlert(selected.status) &&
          before?.detail?.key === this.key &&
          before.units?.some((u) => u.key === this.key && matchesAlert(u.status))
        ) {
          this.filter.set('all');
        }
        this.matchSelection();
      }
    } catch (e) {
      if (!controller.signal.aborted) {
        this.detached.set(true);
        if (this.problems.parse(e).status === 404) {
          this.data.set(null);
          this.key = '';
        }
      }
    } finally {
      if (!controller.signal.aborted && !this.destroyed)
        this.timer = setTimeout(() => void this.refresh(), 1000);
    }
  }
  async act(command: Action) {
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
    try {
      if (command === 'start' || command === 'complete')
        await this.api.post('/api/v1/pm/live/work', { ...params, command });
      else await this.api.post('/api/v1/pm/live/plan', { ...params, command });
      if (command === 'primary' || command === 'alternate') {
        this.channel.set(command === 'primary' ? 0 : 1);
        this.filter.set('all');
        this.lifetime.set(false);
        this.span.set(24);
      }
      const messages: Record<Action, string> = {
        primary: 'Drift started. Watch the measurements and wait for the model.',
        alternate: 'Drift started. Watch the measurements and wait for the model.',
        normal: 'Live simulator running at normal speed.',
        fast: 'Live simulator running at four times speed.',
        ack: 'Alert acknowledged. Choose who will repair this unit.',
        assign: 'Assigned to pm_technician. Open My jobs → Live jobs in the technician account.',
        repair: 'Simulated repair started. Readings will resume automatically.',
        start: 'Repair started. The unit is isolated.',
        complete: 'Completion sent. The model will check the new readings.',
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
