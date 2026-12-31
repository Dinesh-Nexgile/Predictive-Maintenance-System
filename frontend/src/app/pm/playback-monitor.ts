import { DatePipe, DecimalPipe } from '@angular/common';
import { Component, DestroyRef, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { MatSelectModule } from '@angular/material/select';
import { ApiClient } from '../core/api';
import type { Types } from '../core/session';
import { GlyphComponent } from '../core/login-machine';
import { BasisLabelComponent } from '../shared/display';
import { Asset, PmAssetService, ScopedQuery, assetTopics, words } from './assets';
import { fixtureDomain } from './equipment-domains';
import { FeedService } from './feed';
import { PmForecastService } from './forecast-service';
import { PlaybackViewerComponent } from './playback-viewer';
import type { PartReading } from './equipment-parts';
import { PlaybackPlotComponent } from './playback-plot';
import { Recording, inspect, recording } from './playback-recording';
import { PmUpdateService } from './updates';
import { collect } from './work';

@Component({
  selector: 'app-playback-monitor',
  imports: [DatePipe, DecimalPipe, MatSelectModule, GlyphComponent, BasisLabelComponent,
    PlaybackViewerComponent, PlaybackPlotComponent],
  templateUrl: './playback-monitor.html',
  styleUrl: './playback-monitor.css',
})
export class PlaybackMonitorComponent {
  private readonly api = inject(ApiClient);
  private readonly assets = inject(PmAssetService);
  private readonly service = inject(PmForecastService);
  readonly feed = inject(FeedService);
  readonly preview = input('');
  readonly guided = input<Types['PlaybackView'] | null>(null);
  readonly focusId = input('');
  readonly catalogue = new ScopedQuery<Asset[]>();
  readonly source = new ScopedQuery<Recording>();
  readonly words = words;
  readonly running = computed(() => this.feed.view()?.state === 'running');
  readonly assessment = computed(() => this.feed.view()?.quick_assessment);
  private readonly domain = computed(() => {
    const view = this.feed.view();
    const guided = this.guided();
    if (guided && (guided.target || this.focusId())) return fixtureDomain(guided.fixture) || '';
    if (this.focusId()) return this.preview();
    return view?.loaded_dataset || this.assessment()?.domain || this.preview() || fixtureDomain(view?.fixture) || '';
  });
  readonly targets = computed(() => (this.catalogue.data() ?? []).flatMap(asset => asset.components
    .filter(part => part.signals.length && (!this.domain() || this.domain() === part.domain))
    .map(part => ({ part, tag: asset.tag, label: asset.tag + ' · ' + part.name }))));
  private readonly choice = signal('');
  readonly target = computed(() => {
    const list = this.targets();
    // A guided journey and the last quick assessment can concern different components.
    if (this.focusId()) return list.find(item => item.part.id === this.focusId());
    const target = this.guided()?.target;
    if (target) return list.find(item => item.tag + ' · ' + item.part.profile === target);
    const active = this.assessment();
    if (active && active.domain === this.domain())
      return list.find(item => item.part.id === active.component_id);
    return list.find(item => item.part.id === this.choice()) ?? list[0];
  });
  private readonly partId = computed(() => this.target()?.part.id);
  private readonly run = computed(() => this.feed.view()?.run_id);
  private readonly mode = computed(() => this.feed.view()?.demo_mode_version);
  readonly data = computed(() => {
    const data = this.source.data();
    return data && data.component === this.partId() ? data : null;
  });

  // An absolute observation time keeps the playhead pinned when a new reading arrives.
  private readonly pinned = signal<number | null>(null);
  private readonly channel = signal('');
  readonly playing = signal(false);
  readonly details = signal(false);
  readonly speed = signal(1);
  readonly index = computed(() => {
    const data = this.data();
    const time = this.pinned();
    if (!data) return -1;
    if (time == null) return data.frames.length - 1;
    const index = data.frames.findIndex(frame => frame.time >= time);
    return index === -1 ? data.frames.length - 1 : index;
  });
  readonly snapshot = computed(() => {
    const data = this.data();
    return data && this.index() >= 0 ? inspect(data, this.index()) : null;
  });
  readonly selected = computed(() => {
    const view = this.snapshot();
    return view?.readings.find(row => row.series.id === this.channel()) ?? view?.signal;
  });
  readonly modelReadings = computed<PartReading[]>(()=>{
    const view=this.snapshot();
    if (!view) return [];
    return view.readings.map(({series, sample})=>({
      id:series.id, code:series.code, name:series.name,unit:series.unit,value:sample?.value ?? null,
      low:sample?.expected_low, high:sample?.expected_high, stale:sample?.freshness==='stale',
      alert: view.life?.signal_id===series.id && view.limit ? 'critical' :
        view.life?.signal_id===series.id && view.tone==='service' ? 'service' :
        view.issue?.signal_ids.includes(series.id) ? (view.issue.severity==='critical'?'critical':'warning') : undefined,
    }));
  });
  readonly live = computed(() => this.running() && this.pinned() == null
    && !this.feed.lost() && !this.feed.problem() && !this.source.problem());
  readonly turning = computed(() => {
    const sample = this.selected()?.sample;
    return (this.live() || this.playing()) && sample?.value != null && sample.context['state'] !== 'stopped';
  });
  readonly explanation = computed(() => {
    const view = this.snapshot();
    if (view?.limit) return 'Observed limit reached';
    const reason = view?.life?.unavailable_reason;
    if (view?.repair && (!view.life || reason === 'missing_input' || reason === 'insufficient comparable observations'))
      return 'Waiting for enough readings after repair';
    if (reason === 'missing_input') return 'Required readings are missing';
    if (reason === 'no_active_model') return 'No trained model active for this component';
    if (reason) return words(reason);
    return 'No estimate issued for this reading';
  });

  constructor() {
    const owner = inject(DestroyRef);
    effect(() => {
      const domain = this.domain();
      const run = this.run();
      untracked(() => {
        this.choice.set('');
        this.catalogue.clear();
        if (run) void this.loadTargets(domain);
      });
    });
    effect(() => {
      const id = this.partId();
      this.mode();
      untracked(() => {
        this.reset();
        if (id) void this.read(id, false);
      });
    });
    // A new simulation must always start in follow mode, even for the same part.
    const start = computed(() => this.assessment()?.started_at);
    effect(() => {
      const started = start();
      const running = this.running();
      if (started || running) untracked(() => this.latest());
    });
    effect(cleanup => {
      if (!this.playing()) return;
      const timer = setInterval(() => {
        if (document.hidden) return;
        const next = this.index() + 1;
        const points = this.data()?.frames;
        if (!points || next >= points.length - 1) this.latest();
        else this.pinned.set(points[next].time);
      }, 340 / this.speed());
      cleanup(() => clearInterval(timer));
    });
    const unsubscribe = inject(PmUpdateService).subscribe({
      topics: [...assetTopics, 'anomaly', 'forecast', 'usage', 'model_result', 'outcome', 'job'],
      refetch: async (changes, reload) => {
        if ((reload || changes.some(row => ['asset', 'component'].includes(row.topic))) &&
            !(await this.loadTargets(this.domain(), true))) return false;
        const id = this.partId();
        return id ? this.read(id, true) : true;
      },
      clear: () => { this.catalogue.clear(); this.reset(); },
    });
    owner.onDestroy(() => { unsubscribe?.(); this.catalogue.clear(); this.reset(); });
  }

  private loadTargets(domain: string, background = false) {
    return this.catalogue.read(signal => collect<Asset>(query => this.api.get('/api/v1/pm/assets', {
      query: { ...(domain ? { domain } : {}), ...query }, signal, background,
    })));
  }

  private async read(id: string, background: boolean) {
    const clock = this.feed.view()?.clock;
    const version = this.mode();
    if (!clock) return false;
    const end = Date.parse(clock);
    const period = { from: new Date(end - 7 * 86400000).toISOString(), to: clock };
    const ok = await this.source.read(async signal => {
      const [history, estimates] = await Promise.all([
        this.assets.history(id, period, signal, background),
        this.api.get('/api/v1/pm/components/{cid}/forecasts', {
          id, query: { limit: '200' }, signal, background,
        }),
      ]);
      const issues = await Promise.all(estimates.anomaly_ids.map(key => this.service.anomaly(key, signal, background)));
      return recording(history, estimates.items, issues, end, version);
    });
    // When no simulation is loaded, demonstrate the last estimate before a recorded repair.
    const data = this.data();
    if (ok && !background && data && !this.guided() && !this.focusId() && !this.running() && !this.assessment() && !this.feed.view()?.loaded_dataset) {
      const estimate = data.marks.find(mark => mark.kind === 'estimate');
      if (estimate && data.marks.some(mark => mark.kind === 'repair' && mark.index > estimate.index))
        this.seek(estimate.index);
    }
    return ok;
  }

  private reset() {
    this.latest();
    this.details.set(false);
    this.channel.set('');
    this.source.clear();
  }

  async retry() {
    if (!this.target()) await this.loadTargets(this.domain());
    const id = this.partId();
    if (id) await this.read(id, true);
  }

  choose(id: string) { this.choice.set(id); }
  focusSignal(id: string) { this.channel.set(id); }

  seek(index: number) {
    const data = this.data();
    if (!data?.frames[index]) return;
    this.playing.set(false);
    this.pinned.set(index === data.frames.length - 1 ? null : data.frames[index].time);
  }

  latest() {
    this.playing.set(false);
    this.pinned.set(null);
  }

  toggle() {
    if (this.playing()) { this.playing.set(false); return; }
    const data = this.data();
    if (!data || data.frames.length < 2) return;
    if (this.index() === data.frames.length - 1) this.seek(0);
    this.playing.set(true);
  }

  cycleSpeed() { this.speed.update(value => value === 4 ? 1 : value * 2); }
}
