import { DatePipe, DecimalPipe, NgTemplateOutlet } from '@angular/common';
import { Component, computed, DestroyRef, effect, inject, input, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ApiClient } from '../core/api';
import { GlyphComponent } from '../core/login-machine';
import { Types } from '../core/session';
import { BasisLabelComponent, LoadStateComponent, SiteDatePipe } from '../shared/display';
import { PmAlertService } from './alerts';
import { assetTopics, ScopedQuery, words } from './assets';
import { FeedService } from './feed';
import { Anomaly, Forecast, PmForecastService } from './forecast-service';
import { detectionTrace, lifeReading } from './playback-assessment';
import { PlaybackPart, PlaybackPickerComponent } from './playback-picker';
import type { Recording } from './playback-recording';
import { PmUpdateService } from './updates';
import { collect, ReadOptions } from './work';

interface Finding {
  assetId: string;
  componentId: string;
  alert: Types['Alert'] | undefined;
  anomaly: Anomaly | undefined;
  previous: Anomaly[];
  signals: string[];
  forecast: Forecast | undefined;
}

interface Inventory {
  runId: string;
  equipment: number;
  assessed: number;
  incomplete: number;
  alerts: Types['RankedAlert'][];
  guidedAlert: Types['Alert'] | undefined;
  components: (PlaybackPart & Pick<Types['ComponentView'], 'profile' | 'signals'> & { assetId: string })[];
}

interface Results {
  inventory: Inventory;
  finding: Finding | undefined;
}

@Component({
  selector: 'app-playback-results',
  imports: [BasisLabelComponent, DatePipe, DecimalPipe, GlyphComponent, LoadStateComponent, NgTemplateOutlet, PlaybackPickerComponent, RouterLink, SiteDatePipe],
  templateUrl: './playback-results.html',
  styleUrl: './playback-results.css',
})
export class PlaybackResultsComponent {
  readonly run = input<Types['PlaybackView']>();
  readonly domain = input('');
  readonly preferredId = input('');
  readonly recording = input<Recording | null>(null);
  readonly levels = ['low', 'medium', 'high', 'urgent'] as const;
  readonly feed = inject(FeedService);
  readonly state = new ScopedQuery<Results>();
  readonly words = words;
  private readonly api = inject(ApiClient);
  private readonly alerts = inject(PmAlertService);
  private readonly forecasts = inject(PmForecastService);
  private readonly updates = inject(PmUpdateService);
  private readonly runId = computed(() => this.run()?.run_id ?? this.feed.view()?.run_id ?? '');
  private readonly alertId = computed(() => this.run()?.alert_id);
  private readonly target = computed(() => this.run()?.target);
  private readonly selection = signal<{ runId: string; componentId: string } | null>(null);
  readonly selectedId = computed(() => {
    const selection = this.selection();
    return selection?.runId === this.runId() ? selection.componentId : '';
  });
  readonly finding = computed(() => {
    const finding = this.state.data()?.finding;
    const id = this.selectedId();
    return !id || finding?.componentId === id ? finding : undefined;
  });
  readonly currentId = computed(() => this.selectedId() || this.finding()?.componentId || '');
  readonly current = computed(() => this.state.data()?.inventory.components.find(part => part.id === this.currentId()));
  readonly estimate = computed(() => {
    const row = this.finding()?.forecast;
    const version = this.feed.view()?.demo_mode_version;
    return version == null || row?.demo_mode_version === version ? row : undefined;
  });
  readonly trace = computed(() => {
    const anomaly = this.finding()?.anomaly;
    const data = this.recording();
    return data && anomaly ? detectionTrace(data, anomaly) : null;
  });
  readonly remaining = computed(() => {
    const row = this.estimate();
    return row ? lifeReading(row) : null;
  });
  readonly lastEstimate = computed(() => {
    const data = this.recording();
    const current = this.estimate();
    if (!current || current.observed_limit || this.remaining() || !data || data.component !== this.currentId()) return null;
    const repair = data.marks.findLast(mark => mark.kind === 'repair');
    const row = data.versions.find(item => item.status === 'available' && !item.observed_limit
      && item.remaining_expected != null && item.epoch === current.epoch && item.component_id === data.component
      && Date.parse(item.issued_at) >= (repair?.time ?? 0) && Date.parse(item.issued_at) <= data.clock
      && Date.parse(item.revised_at) <= Math.min(data.clock, Date.parse(current.revised_at)));
    const reading = row && lifeReading(row, true);
    return row && reading ? { at: row.issued_at, reading } : null;
  });

  constructor() {
    effect(() => {
      // A guided run can close its alert before the presenter reads the result.
      const runId = this.runId();
      const alertId = this.alertId();
      const target = this.target();
      this.domain();
      this.preferredId();
      untracked(() => {
        if (!this.run()) {
          this.state.clear();
          this.selection.set(null);
        }
        if (runId) void this.load(runId, alertId, target, this.selectedId(), false);
      });
    });
    const unsubscribe = this.updates.subscribe({
      topics: [...assetTopics, 'feed', 'alert', 'anomaly', 'forecast', 'model_result'],
      refetch: () => this.refresh(true),
      clear: () => this.state.clear(),
    });
    inject(DestroyRef).onDestroy(() => {
      unsubscribe?.();
      this.state.clear();
    });
  }

  refresh(background = false) {
    return this.load(this.runId(), this.alertId(), this.target(), this.selectedId(), background);
  }

  select(componentId: string) {
    if (componentId === this.currentId()) return;
    const runId = this.runId();
    // Only reuse a settled snapshot. Feed updates and explicit refreshes always reload it.
    const inventory = this.state.loading() || this.state.problem() ? undefined : this.state.data()?.inventory;
    this.selection.set({ runId, componentId });
    void this.load(runId, this.alertId(), this.target(), componentId, false, inventory);
  }

  private async inventory(runId: string, alertId: string | null | undefined, options: ReadOptions): Promise<Inventory> {
    const domain = this.domain();
    const [active, assets] = await Promise.all([
      collect(query => this.alerts.list(query, options)),
      collect(query => this.api.get('/api/v1/pm/assets', { query: domain ? { ...query, domain } : query, ...options })),
    ]);
    const assetIds = new Set(assets.map(asset => asset.id));
    const alerts = domain ? active.filter(alert => assetIds.has(alert.asset_id)) : active;
    const guidedAlert = alertId
      ? alerts.find(row => row.id === alertId) ?? await this.api.get('/api/v1/pm/alerts/{id}', { id: alertId, ...options })
      : undefined;
    return {
      runId, alerts, guidedAlert,
      equipment: assets.length,
      assessed: assets.filter(item => item.condition !== 'unassessed').length,
      incomplete: assets.filter(item => item.is_incomplete).length,
      components: assets.flatMap(asset => asset.components.map(part => ({
        id: part.id, assetId: asset.id, tag: asset.tag, name: part.name, profile: part.profile,
        signals: part.signals, condition: part.condition || 'unassessed', incomplete: part.is_incomplete,
      }))),
    };
  }

  private load(
    runId: string,
    alertId: string | null | undefined,
    target: string | null | undefined,
    selectedId: string,
    background: boolean,
    snapshot?: Inventory,
  ) {
    return this.state.read(async (signal) => {
      const inventory = snapshot?.runId === runId
        ? snapshot
        : await this.inventory(runId, alertId, { signal, background });
      const { components, alerts, guidedAlert } = inventory;
      const [tag, profile] = target?.split(' · ') ?? [];
      const requested = selectedId || this.preferredId();
      const chosen = requested
        ? components.find(part => part.id === requested)
        : !this.run() ? components[0]
        : guidedAlert
          ? components.find(part => part.id === guidedAlert.component_id)
          : components.find(part => part.tag === tag && part.profile === profile)
            ?? components.find(part => part.id === alerts[0]?.component_id);
      const alert = chosen
        ? guidedAlert?.component_id === chosen.id ? guidedAlert : alerts.find(row => row.component_id === chosen.id)
        : requested || !this.run() ? undefined : guidedAlert ?? alerts[0];
      const componentId = chosen?.id ?? alert?.component_id;
      const assetId = chosen?.assetId ?? alert?.asset_id;
      const versionPage = componentId
        ? await this.forecasts.versions(componentId, signal, background)
        : undefined;
      const recordedIds = versionPage?.anomaly_ids ?? [];
      const alertIndex = alert?.anomaly_id ? recordedIds.indexOf(alert.anomaly_id) : -1;
      const ids = new Set(alertIndex >= 0
        ? recordedIds.slice(Math.max(0, alertIndex - 2), alertIndex + 1)
        : recordedIds.slice(-3));
      if (alert?.anomaly_id) ids.add(alert.anomaly_id);
      // Keep the Playback summary bounded. The equipment detail retains the full history.
      const anomalies = await Promise.all([...ids].map((id) => this.forecasts.anomaly(id, signal, background)));
      anomalies.sort((a, b) => Date.parse(b.detected_at) - Date.parse(a.detected_at));
      const focus = Math.max(0, anomalies.findIndex((item) => item.id === alert?.anomaly_id));
      const anomaly = anomalies[focus];
      signal.throwIfAborted();
      if (runId !== this.runId() || selectedId !== this.selectedId())
        throw new DOMException('Playback selection changed', 'AbortError');
      return {
        inventory,
        finding: assetId && componentId ? {
          assetId,
          componentId,
          alert,
          anomaly,
          previous: anomalies.slice(focus + 1, focus + 3),
          signals: chosen?.signals.filter(({ id }) => anomaly?.signal_ids.includes(id)).map(({ name }) => words(name)) ?? [],
          forecast: versionPage?.items[0],
        } : undefined,
      };
    });
  }

  detectionSource(method: string) {
    switch (method) {
      case 'observed': return 'Sensor limit crossing';
      case 'formula':
      case 'statistical': return 'Statistical check';
      case 'known':
      case 'novelty':
      case 'model': return 'Trained model';
      default: return words(method);
    }
  }

  unavailableReason(reason: string | null) {
    switch (reason) {
      case 'no_active_model': return 'No active trained model';
      case 'missing_input': return 'Missing sensor readings';
      case 'not_steady': return 'Operating conditions are not steady.';
      default: return reason ? words(reason) : null;
    }
  }
}
