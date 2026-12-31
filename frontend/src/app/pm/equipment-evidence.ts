import { Component, computed, DestroyRef, inject, input, OnInit, output, resource, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { MatDialog, MatDialogRef } from '@angular/material/dialog';
import { firstValueFrom } from 'rxjs';
import { SessionStore, Types } from '../core/session';
import { BasisLabelComponent, LoadStateComponent, SiteDatePipe } from '../shared/display';
import { ComponentView, ScopedQuery } from './assets';
import { AnomalyTimelineComponent } from './anomaly-timeline';
import { FeedService } from './feed';
import { Anomaly, EvidencePeriod, PmForecastService } from './forecast-service';
import { ForecastHistoryComponent } from './forecast-panel';
import { canPlan, UsagePlanData, UsagePlanDialogComponent } from './usage-plan';
import { ModelExplanationComponent } from './model-explanation';
import { PmModelService } from './model-service';
import { PmUpdateService } from './updates';
import { PmScheduleService } from './schedule-service';
import { ApiClient } from '../core/api';
import { collect } from './work';
import type { WindowSources } from './maintenance-window';

// A page of older decisions is immutable. Keep it across online refreshes only
// when it overlaps a freshly authorized page for exactly the same component.
function merge<T extends { id: string }, P extends { items: T[]; total: number; next_cursor: string | null }>(
  fresh: P,
  older: P | null,
) {
  if (!older || !fresh.next_cursor) return fresh;
  const ids = new Set(fresh.items.map((v) => v.id));
  const index = older.items.findIndex((v) => ids.has(v.id));
  if (index < 0) return fresh;
  const items = fresh.items.concat(older.items.slice(index).filter((v) => !ids.has(v.id)));
  return { ...fresh, items: items.slice(0, fresh.total), next_cursor: older.next_cursor };
}

@Component({
  selector: 'app-equipment-evidence',
  imports: [
    AnomalyTimelineComponent,
    LoadStateComponent,
    NgTemplateOutlet,
    ForecastHistoryComponent,
    BasisLabelComponent,
    ModelExplanationComponent,
    SiteDatePipe,
  ],
  styles: [
    `
      .asset-section {
        scroll-margin-top: 5rem;
      }
      .asset-section h2 {
        margin: 0;
      }
      .usage {
        max-height: 16rem;
        overflow: auto;
        padding-inline-start: 1.25rem;
      }
      .usage li {
        overflow-wrap: anywhere;
      }
      .line label {
        min-width: 0;
        max-width: 100%;
      }
      .line select {
        max-width: 100%;
      }
    `,
  ],
  template: `
    @if (assetLayout()) {
      <div id="asset-maintenance" role="tabpanel" aria-labelledby="asset-tab-maintenance" tabindex="0"
        [hidden]="assetView() !== 'maintenance'">
        <ng-container [ngTemplateOutlet]="remainingLife" />
      </div>
      <div id="asset-evidence" role="tabpanel" aria-labelledby="asset-tab-evidence" tabindex="0"
        [hidden]="assetView() !== 'evidence'">
        <ng-container [ngTemplateOutlet]="detection" />
        <ng-container [ngTemplateOutlet]="decisionsPanel" />
        <ng-content select="[technicalTools]" />
      </div>
    } @else {
      <ng-container [ngTemplateOutlet]="detection" />
      <ng-container [ngTemplateOutlet]="remainingLife" />
      <ng-container [ngTemplateOutlet]="decisionsPanel" />
    }

    <ng-template #detection>
    <section class="panel" [class.asset-section]="assetLayout()" [attr.id]="assetLayout() ? 'asset-anomalies' : null"
      [attr.tabindex]="assetLayout() ? -1 : null" aria-label="Detection timeline">
      <h2>{{ assetLayout() ? 'Detected anomalies' : 'Detection timeline' }}</h2>
      <app-load-state [state]="timeline" />
      @if (timeline.data(); as issues) {
        @for (issue of issues; track issue.id) {
          <app-anomaly-timeline
            [issue]="issue"
            [channels]="part().signals"
            [revisions]="revisions()"
            (inspect)="inspect.emit($event)"
          />
        } @empty {
          <p>No anomaly is recorded for this component.</p>
        }
      } @else if (!timeline.loading() && !timeline.problem()) {
        <p>Detection history is unavailable.</p>
      }
    </section>
    </ng-template>
    <ng-template #remainingLife>
    <section class="panel" [class.asset-section]="assetLayout()" [attr.id]="assetLayout() ? 'asset-life-estimate' : null"
      [attr.tabindex]="assetLayout() ? -1 : null" aria-label="Remaining life">
      <div class="line">
        <h2>Remaining life</h2>
        <app-basis-label basis="projected" />
      </div>
      @if (assetLayout()) {
        <p>Estimated operating time before the selected component reaches a maintenance limit.</p>
      }
      <app-load-state [state]="versions" />
      @if (versions.data(); as page) {
        @if (page.items.length && waitingForMode(page.items[0].demo_mode_version)) {
          <p role="status">Updating the forecast for the selected demo mode.</p>
        } @else {
        <app-forecast-history
          [items]="page.items"
          [sources]="windows.hasValue() ? windows.value() : undefined" [clock]="clock()"
          [total]="page.total"
          [hasMore]="!!page.next_cursor"
          [loading]="versions.loading()"
          [channels]="part().signals"
          (inspect)="inspect.emit($event)"
          (more)="olderVersions()"
        />
        @if(windows.isLoading()) { <p role="status">Checking service windows…</p> }
        @if(windows.error()) {
          <p role="alert">Service windows could not be loaded.</p>
          <button type="button" (click)="windows.reload()">Retry</button>
        }
        }
        <hr />
        <div class="line">
          <h3>Planned usage</h3>
          @if (mayPlan()) {
            <button type="button" [disabled]="unavailable()" (click)="addPlan(page.timezone)">
              New usage plan
            </button>
          }
        </div>
        @if (note()) {
          <p role="status" class="notice">{{ note() }}</p>
        }
        <details>
          <summary>Usage periods · {{ page.plans.length }} · {{ page.timezone }}</summary>
          <p><app-basis-label basis="assumed" /> Daily operating hours for the entire asset.</p>
          <ul class="usage">
            @for (plan of page.plans; track plan.id) {
              <li>
                {{ plan.from_date }} to {{ plan.to_date }} · {{ plan.daily_usage }} h/day ·
                {{ plan.is_reliable ? 'Reliable' : 'Unreliable' }}
              </li>
            } @empty {
              <li>No usage plan is available.</li>
            }
          </ul>
        </details>
      }
    </section>
    </ng-template>
    <ng-template #decisionsPanel>
    <section class="panel" [class.asset-section]="assetLayout()" [attr.id]="assetLayout() ? 'asset-decisions' : null"
      [attr.tabindex]="assetLayout() ? -1 : null" aria-label="Decision evidence">
      <h2>Decision evidence</h2>
      @if (assetLayout()) {
        <p>Review what the system assessed and which sensor readings informed the result.</p>
      }
      <app-load-state [state]="decisions" />
      @if (decisions.data(); as page) {
        @if (page.items.length > 1) {
          <div class="line">
            <label
              >Assessment
              <select [value]="selected()" (change)="choose($event)">
                <option value="">Latest</option>
                @for (row of page.items; track row.id) {
                  <option [value]="row.id">{{ row.assessed_at | siteDate }} · {{ row.method }}</option>
                }
              </select>
            </label>
            @if (page.next_cursor) {
              <button type="button" [disabled]="decisions.loading()" (click)="olderDecisions()">
                Load older assessments
              </button>
            }
          </div>
        }
        @if (!selected() && waitingForMode(decision()?.demo_mode_version)) {
          <p role="status">Updating detection for the selected demo mode.</p>
        } @else {
        <app-model-explanation
          [record]="decision()"
          [history]="history()"
          [channels]="part().signals"
          (inspect)="inspect.emit($event)"
        />
        }
      }
    </section>
    </ng-template>
  `,
})
export class EquipmentEvidenceComponent implements OnInit {
  readonly part = input.required<ComponentView>();
  readonly history = input<Types['HistoryView'] | null>(null);
  readonly assetId = input.required<string>();
  readonly groupId = input.required<string>();
  readonly label = input.required<string>();
  readonly assetView = input<string | null>(null);
  readonly assetLayout = computed(() => this.assetView() !== null);
  readonly anomalyId = input<string | null>(null);
  readonly revisions = input<{ id: string; version_no: number; created_at: string }[]>([]);
  readonly inspect = output<EvidencePeriod>();
  readonly session = inject(SessionStore);
  readonly mayPlan = computed(() => canPlan(this.session, this.groupId()));
  private readonly models = inject(PmModelService);
  private readonly feed = inject(FeedService, { optional: true });
  private readonly service = inject(PmForecastService);
  private readonly updates = inject(PmUpdateService);
  private readonly owner = inject(DestroyRef);
  private readonly dialog = inject(MatDialog);
  private active?: MatDialogRef<UsagePlanDialogComponent>;
  readonly versions = new ScopedQuery<Types['ForecastPage']>();
  private readonly scheduling=inject(PmScheduleService);
  private readonly api=inject(ApiClient);
  readonly clock=computed(()=>this.feed?.view()?.clock ?? null);
  readonly windows=resource({
    params:()=>{
      if(this.assetView()!=='maintenance') return undefined;
      const page=this.versions.data();
      if(page?.component_id!==this.part().id || !page.items.some(r=>r.status==='available')) return undefined;
      return {asset:this.assetId(),version:page.items[0].id,
        includeSlots:page.items[0].status==='available' && this.mayPlan()};
    },
    loader: async ({params,abortSignal:signal}):Promise<WindowSources>=>{
      const opts={signal,background:true};
      const [calendar,windows]=await Promise.all([
        this.scheduling.calendar(opts),
        params.includeSlots ? collect(query=>this.api.get('/api/v1/pm/planning/{resource}',
          {id:'windows',query,...opts})) : null,
      ]);
      const slots=windows?.flatMap(item=>'asset_id' in item && item.asset_id===params.asset &&
        'start_at' in item && item.start_at && 'end_at' in item && item.end_at ?
        [{start_at:item.start_at,end_at:item.end_at}] : []) ?? null;
      return {calendar,slots};
    },
  });
  readonly timeline = new ScopedQuery<Anomaly[]>();
  readonly decisions = new ScopedQuery<Types['DecisionPage']>();
  readonly selected = signal('');
  readonly note = signal('');
  readonly plans = computed(() => this.versions.data()?.plans ?? []);
  readonly unavailable = computed(() => !!this.versions.problem() || !this.versions.data());
  readonly decision = computed(() => {
    const entries = this.decisions.data()?.items;
    return this.selected() ? entries?.find((v) => v.id === this.selected()) : entries?.[0];
  });
  waitingForMode(resultVersion: number | null | undefined) {
    const selectedVersion = this.feed?.view()?.demo_mode_version;
    return selectedVersion != null && selectedVersion !== resultVersion;
  }
  ngOnInit() {
    const id = this.part().id;
    const stopSchedule=this.updates.subscribe({
      topics: ['windows', 'booking', 'job', 'schedule', 'shared_stop'],
      refetch: async ()=>{this.windows.reload();return true;},
      clear:()=>this.windows.set(undefined),
    });
    const unsubscribe = this.updates.subscribe({
      topics: [
        'asset',
        'component',
        'condition',
        'assessment',
        'anomaly',
        'forecast',
        'usage',
        'usage_plan',
        'model_result',
        'decision',
        'model',
      ],
      visible: (event) =>
        event.topic === 'condition' ||
        event.object_id === this.assetId() ||
        event.object_id === id ||
        !!this.versions.data()?.anomaly_ids.includes(event.object_id),
      refetch: () => this.refresh(true),
      clear: () => this.clear(),
    });
    this.owner.onDestroy(() => {
      stopSchedule?.();
      unsubscribe?.();
      this.clear();
    });
    void this.refresh();
  }
  clear() {
    this.versions.clear();
    this.decisions.clear();
    this.timeline.clear();
    this.active?.close();
  }
  choose(event: Event) {
    this.selected.set((event.target as HTMLSelectElement).value);
  }
  async refresh(background = false) {
    if (this.owner.destroyed) return false;
    const id = this.part().id;
    const loaded = await Promise.all([
      this.loadVersions(background),
      this.decisions.read(async (signal) =>
        merge(await this.models.results(id, signal, background), this.decisions.data()),
      ),
    ]);
    return loaded.every(Boolean);
  }
  private async loadVersions(background: boolean) {
    const id = this.part().id;
    const ok = await this.versions.read(async (signal) =>
      merge(await this.service.versions(id, signal, background), this.versions.data()),
    );
    const page = this.versions.data();
    if (!page) this.timeline.clear();
    if (!ok || !page || this.owner.destroyed) return false;
    return this.timeline.read((signal) =>
      Promise.all(
        (this.anomalyId() ? [this.anomalyId()!] : [...new Set(page.anomaly_ids)]).map((key) =>
          this.service.anomaly(key, signal, background),
        ),
      ),
    );
  }
  async olderVersions() {
    const page = this.versions.data(),
      cursor = page?.next_cursor;
    if (!page || !cursor || this.versions.loading()) return;
    await this.versions.read(async (signal) => {
      const next = await this.service.versions(this.part().id, signal, false, cursor);
      return { ...page, items: [...page.items, ...next.items], next_cursor: next.next_cursor };
    });
  }
  async olderDecisions() {
    const page = this.decisions.data(),
      cursor = page?.next_cursor;
    if (!page || !cursor || this.decisions.loading()) return;
    await this.decisions.read(async (signal) => {
      const next = await this.models.results(this.part().id, signal, false, cursor);
      return { ...page, items: [...page.items, ...next.items], next_cursor: next.next_cursor };
    });
  }
  async addPlan(zone: string) {
    if (this.active || this.unavailable() || !this.mayPlan()) return;
    const data: UsagePlanData = {
      assetId: this.assetId(),
      groupId: this.groupId(),
      label: this.label(),
      zone,
      plans: this.plans,
      unavailable: this.unavailable,
      refresh: () => this.loadVersions(false),
    };
    this.active = this.dialog.open(UsagePlanDialogComponent, { data, width: '37rem' });
    const saved = await firstValueFrom(this.active.afterClosed());
    this.active = undefined;
    if (!saved || this.owner.destroyed) return;
    this.note.set('Plan accepted. Calculations will update when the new assessment is ready.');
    await this.refresh();
  }
}
