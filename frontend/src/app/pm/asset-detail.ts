import {
  afterNextRender,
  Component,
  computed,
  ElementRef,
  inject,
  Injector,
  signal,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormBuilder, ReactiveFormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { Types } from '../core/session';
import {
  BasisLabelComponent,
  DataTableComponent,
  DurationPipe,
  EmptyStateComponent,
  FieldErrorComponent,
  LoadStateComponent,
  MethodLabelComponent,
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
import { FeedControlComponent, FeedService } from './feed';
import { SignalHistoryChartComponent } from './history';
import { EquipmentEvidenceComponent } from './equipment-evidence';
import { EvidencePeriod } from './forecast-service';
import { PmUpdateService } from './updates';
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

@Component({
  selector: 'app-asset-detail',
  imports: [
    RouterLink,
    ReactiveFormsModule,
    LoadStateComponent,
    DataTableComponent,
    DurationPipe,
    FieldErrorComponent,
    ConditionBadgeComponent,
    CoverageNoticeComponent,
    SiteDatePipe,
    QuantityPipe,
    TimePairComponent,
    EmptyStateComponent,
    FeedControlComponent,
    SignalHistoryChartComponent,
    EquipmentEvidenceComponent,
    SubsystemComponent,
    BasisLabelComponent,
    MethodLabelComponent,
  ],
  providers: [FeedService, PmUpdateService],
  styles: [
    `
      .switcher {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr));
        gap: 0.65rem;
      }
      .switcher button {
        display: grid;
        justify-content: stretch;
        text-align: left;
        white-space: normal;
        padding: 1rem;
        overflow-wrap: anywhere;
      }
      .switcher button[aria-pressed='true'] {
        background: #f3fbfa;
        border-color: var(--teal);
        box-shadow: inset 0 0 0 1px var(--teal);
      }
      app-time-pair {
        display: grid;
        gap: 0.25rem;
      }
    `,
  ],
  template: `
    <p><a routerLink="/pm/assets">‹ Back to equipment</a></p>
    <div class="line">
      <h1>{{ result.data()?.tag || 'Equipment details' }}</h1>
      <button [disabled]="result.loading()" (click)="refresh()">Refresh</button>
    </div>
    <app-feed-control />
    <app-load-state [state]="result" />
    @if (result.data(); as asset) {
      <section class="panel" [class.pm-changed]="updates.changed().has(asset.id)">
        <div class="line">
          <h2>{{ asset.name }}</h2>
          <app-condition-badge [item]="asset" />
        </div>
        @if (asset.reassessment_status) {
          <p class="warning" role="status">
            {{ asset.reassessment_status }}. Showing the last completed assessment.
          </p>
        }
        <p>
          {{ asset.site.name }} · {{ asset.group.name }} · {{ asset.equipment_type.name }} ·
          {{ asset.asset_class }}
        </p>
        <hr />
        <div class="columns">
          <div>
            <h3>Driving component</h3>
            <p>{{ driver(asset) }}</p>
            <small>Assessed · {{ asset.assessed_at | siteDate }}</small>
          </div>
          <div>
            <h3>Parent availability</h3>
            <p>{{ available(asset.availability) }}</p>
            <small>Observed · {{ asset.availability_observed_at | siteDate }}</small>
          </div>
        </div>
        <ng-content select="[exportActions]" />
      </section>
      @if (asset.components.length) {
        <h2>Components</h2>
        <div class="switcher" role="group" aria-label="Choose a component">
          @for (part of asset.components; track part.id) {
            <button
              type="button"
              (click)="select(part.id)"
              [attr.aria-pressed]="part.id === selected()"
              aria-controls="component-detail"
            >
              <strong>{{ part.name }}</strong>
              <small
                >{{ part.domain || 'Domain unknown' }} · {{ part.profile || 'No profile' }} · Revision
                {{ part.revision ?? 'Unknown' }}</small
              >
              <app-condition-badge [item]="part" />
            </button>
          }
        </div>
        @if (component(); as part) {
          <section id="component-detail" class="panel">
            <div class="line">
              <h2>{{ part.name }}</h2>
              <span>Remaining life · <app-method-label [method]="part.method" /></span>
            </div>
            <p>Assessed · {{ part.assessed_at | siteDate }}</p>
            <app-coverage-notice [item]="part" />
            @for (active of [part]; track active.id) {
              @if (hasSubsystem(active.profile)) {
                <app-subsystem [componentId]="active.id" [group]="asset.group.id" />
              }
            }
            <app-data-table label="Current evidence">
              <table class="pm-table">
                <caption>
                  Latest signal evidence ·
                  <app-basis-label basis="recorded" />
                </caption>
                <thead>
                  <tr>
                    <th>Signal</th>
                    <th>Reading</th>
                    <th>Time</th>
                    <th>Context</th>
                    <th>Freshness</th>
                    <th>Assessment</th>
                  </tr>
                </thead>
                <tbody>
                  @for (channel of part.signals; track channel.id) {
                    <tr>
                      <td>
                        {{ channel.name }}<small>{{ channel.code }}</small>
                      </td>
                      <td>
                        {{
                          channel.value === null
                            ? 'Not recorded · ' + channel.unit
                            : (channel.value | quantity: channel.unit)
                        }}
                      </td>
                      <td>
                        <app-time-pair [observed]="channel.observed_at" [received]="channel.received_at" />
                      </td>
                      <td>{{ context(channel.context) }}</td>
                      <td>
                        {{ words(channel.freshness) }}<small>Age · {{ channel.age_min | minutes }}</small>
                      </td>
                      <td>
                        {{ channel.assessable ? 'Supported' : 'Not assessable'
                        }}<small>{{ channel.reason }}</small>
                      </td>
                    </tr>
                  } @empty {
                    <tr>
                      <td colspan="6">No signals configured.</td>
                    </tr>
                  }
                </tbody>
              </table>
            </app-data-table>
          </section>
          @for (active of [part]; track active.id) {
            <app-equipment-evidence
              [part]="active"
              [assetId]="asset.id"
              [groupId]="asset.group.id"
              [label]="asset.tag"
              (inspect)="showEvidence($event)"
            />
          }
          <section class="panel">
            <h2 #observations tabindex="-1">Observations</h2>
            <p>Times use Asia/Kolkata. Leave the range blank for the latest 24 synthetic hours.</p>
            <form [formGroup]="range" (ngSubmit)="applyRange()">
              <div class="columns">
                <div>
                  <label>From<input type="datetime-local" step="1" formControlName="from" /></label
                  ><app-field-error [control]="range.controls.from" />
                </div>
                <div>
                  <label>To<input type="datetime-local" step="1" formControlName="to" /></label
                  ><app-field-error [control]="range.controls.to" />
                </div>
              </div>
              @if (range.hasError('date')) {
                <p role="alert" class="field-error">Use valid local dates with four-digit years.</p>
              }
              @if (range.hasError('order')) {
                <p role="alert" class="field-error">From must be earlier than To.</p>
              }
              <div class="actions">
                <button class="primary" type="submit">Show period</button>
                <button type="button" (click)="range.reset(); applyRange()">Latest 24 hours</button>
              </div>
            </form>
            <app-load-state [state]="history" />
            @if (series(); as observationsSeries) {
              @if (channel()) {
                <button type="button" (click)="channel.set('')">Show all signals</button>
              }
              <app-signal-history [data]="observationsSeries" (inspect)="inspect($event)" />
            }
          </section>
        }
      } @else {
        <app-empty-state title="No components"
          >No signal coverage is available for this equipment.</app-empty-state
        >
      }
    }
  `,
})
export class AssetDetailPageComponent {
  private readonly evidence = viewChild(EquipmentEvidenceComponent);
  private readonly observations = viewChild<ElementRef<HTMLElement>>('observations');
  readonly result = new ScopedQuery<Asset>();
  readonly history = new ScopedQuery<Types['HistoryView']>();
  readonly updates = inject(PmUpdateService);
  private readonly assets = inject(PmAssetService);
  private id = '';
  private period: Record<string, string> = {};
  readonly selected = signal('');
  private readonly injector = inject(Injector);
  readonly channel = signal('');
  readonly series = computed(() => {
    const data = this.history.data();
    const series = data?.series.filter((item) => item.id === this.channel());
    return data && series?.length ? { ...data, series } : data;
  });
  readonly component = computed(() => this.result.data()?.components.find((c) => c.id === this.selected()));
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
  readonly hasSubsystem = hasSubsystem;
  readonly words = words;
  readonly available = available;
  readonly driver = driver;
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
      }
      void this.refresh().then((ok) => {
        if (ok && this.period['from']) {
          afterNextRender(() => this.observations()?.nativeElement.focus(), { injector: this.injector });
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
    this.channel.set('');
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
    this.history.clear();
    void this.loadHistory();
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
    this.period = compact({ from: instant(from), to: instant(to) });
    this.channel.set('');
    this.history.clear();
    void this.loadHistory();
  }
  inspect(at: string) {
    const t = Date.parse(at);
    this.range.setValue({ from: localTime(t - 3600000), to: localTime(t + 3600000) });
    this.applyRange();
  }
  showEvidence(period: EvidencePeriod) {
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
    this.observations()?.nativeElement.focus();
  }
}
