import { Component, computed, DestroyRef, inject, input, OnInit, output, signal } from '@angular/core';
import { MatDialog, MatDialogRef } from '@angular/material/dialog';
import { firstValueFrom } from 'rxjs';
import { SessionStore, Types } from '../core/session';
import { BasisLabelComponent, LoadStateComponent, SiteDatePipe } from '../shared/display';
import { ComponentView, ScopedQuery } from './assets';
import { AnomalyTimelineComponent } from './anomaly-timeline';
import { Anomaly, EvidencePeriod, PmForecastService } from './forecast-service';
import { ForecastHistoryComponent } from './forecast-panel';
import { canPlan, UsagePlanData, UsagePlanDialogComponent } from './usage-plan';
import { ModelExplanationComponent } from './model-explanation';
import { PmModelService } from './model-service';
import { PmUpdateService } from './updates';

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
    ForecastHistoryComponent,
    BasisLabelComponent,
    ModelExplanationComponent,
    SiteDatePipe,
  ],
  styles: [
    `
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
    <section class="panel" aria-label="Detection timeline">
      <h2>Detection timeline</h2>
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
    <section class="panel" aria-label="Remaining life">
      <div class="line">
        <h2>Remaining life</h2>
        <app-basis-label basis="projected" />
      </div>
      <app-load-state [state]="versions" />
      @if (versions.data(); as page) {
        <app-forecast-history
          [items]="page.items"
          [total]="page.total"
          [hasMore]="!!page.next_cursor"
          [loading]="versions.loading()"
          [channels]="part().signals"
          (inspect)="inspect.emit($event)"
          (more)="olderVersions()"
        />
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
    <section class="panel" aria-label="Decision evidence">
      <h2>Decision evidence</h2>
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
        <app-model-explanation
          [record]="decision()"
          [channels]="part().signals"
          (inspect)="inspect.emit($event)"
        />
      }
    </section>
  `,
})
export class EquipmentEvidenceComponent implements OnInit {
  readonly part = input.required<ComponentView>();
  readonly assetId = input.required<string>();
  readonly groupId = input.required<string>();
  readonly label = input.required<string>();
  readonly anomalyId = input<string | null>(null);
  readonly revisions = input<{ id: string; version_no: number; created_at: string }[]>([]);
  readonly inspect = output<EvidencePeriod>();
  readonly session = inject(SessionStore);
  readonly mayPlan = computed(() => canPlan(this.session, this.groupId()));
  private readonly models = inject(PmModelService);
  private readonly service = inject(PmForecastService);
  private readonly updates = inject(PmUpdateService);
  private readonly owner = inject(DestroyRef);
  private readonly dialog = inject(MatDialog);
  private active?: MatDialogRef<UsagePlanDialogComponent>;
  readonly versions = new ScopedQuery<Types['ForecastPage']>();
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
  ngOnInit() {
    const id = this.part().id;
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
