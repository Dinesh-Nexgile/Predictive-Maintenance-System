import { Component, computed, input, output, signal } from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { BasisLabelComponent, MethodLabelComponent, SiteDatePipe } from '../shared/display';
import { words } from './assets';
import { EvidencePeriod, Forecast } from './forecast-service';
import { display, measure } from './model-metrics';
import { LifeGaugeComponent } from './result-gauges';
import { PredictionScaleComponent, actBy } from './prediction-scale';
import type { WindowSources } from './maintenance-window';

function ranges(row: Forecast) {
  return [
    { key: 'early', label: 'Earliest', hours: row.remaining_early, date: row.early_date, reason: row.early_reason },
    {
      key: 'expected',
      label: 'Expected',
      hours: row.remaining_expected,
      date: row.expected_date,
      reason: row.expected_reason,
    },
    { key: 'late', label: 'Latest', hours: row.remaining_late, date: row.late_date, reason: row.late_reason },
  ];
}

@Component({
  selector: 'app-forecast-panel',
  imports: [BasisLabelComponent, DecimalPipe, LifeGaugeComponent, MethodLabelComponent, SiteDatePipe, PredictionScaleComponent],
  styles: [
    `
      .milestones {
        container-type: inline-size;
        margin-block: 0.8rem;
        padding: clamp(0.7rem, 2vw, 1rem);
        border: 1px solid var(--line);
        border-radius: 0.8rem;
        background: var(--surface);
      }
      .milestone-heading {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.35rem 0.6rem;
        margin-block-end: 0.8rem;
      }
      .bounds {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 8rem), 1fr));
        gap: .6rem;
        list-style: none;
        padding: 0;
        margin: 0;
      }
      .bounds li { margin: 0; }
      .bound-value {
        height: 100%;
        background: #fff;
        border: 1px solid var(--line);
        border-radius: 0.5rem;
        padding: 0.55rem 0.7rem;
        overflow-wrap: anywhere;
      }
      [data-bound='expected'] .bound-value {
        color: var(--teal);
        border-color: var(--teal);
        background: var(--light);
      }
      .bound-value > span:first-child {
        font-size: 0.82rem;
        font-weight: 700;
      }
      .bounds strong {
        display: block;
        color: var(--navy);
        font-size: 1.3rem;
        font-variant-numeric: tabular-nums;
      }
      .bounds small {
        display: block;
      }
      dl {
        display: grid;
        grid-template-columns: minmax(6rem, 1fr) minmax(0, 2fr);
        margin: 0.8rem 0;
        font-size: 0.9rem;
        gap: 0.45rem;
      }
      dt {
        color: var(--slate);
      }
      dd {
        margin: 0;
        overflow-wrap: anywhere;
      }
      article {
        min-width: 0;
      }
    `,
  ],
  template: `
    @if (record(); as row) {
      <article>
        <div class="line">
          <strong>Version {{ row.version_no }}</strong>
          <app-method-label [method]="row.observed_limit && row.demo_mode ? 'observed'
            : row.demo_mode === 'trained_models' && row.method !== 'model' ? 'unavailable' : row.method" />
        </div>
        @if (row.demo_mode) {
          <p>Demo mode · {{ words(row.demo_mode) }}</p>
        }
        <p>Issued · <time [attr.datetime]="row.issued_at">{{ row.issued_at | siteDate }}</time><br />Revised · <time [attr.datetime]="row.revised_at">{{ row.revised_at | siteDate }}</time></p>
        <p>Change · {{ words(row.change_cause) }}</p>
        @if (row.observed_limit) {
          <p class="problem">
            <strong>Observed limit crossing</strong> · Critical. Immediate inspection and timing review
            required.
          </p>
        } @else if (row.timing_review || row.remaining_early === 0) {
          <p class="warning">
            Timing review required. No observed limit crossing was recorded for this estimate.
          </p>
        }
        @if (row.is_incomplete) {
          <p class="warning">Incomplete evidence. Some required inputs could not be assessed.</p>
        }
        @if (row.status === 'unavailable') {
          <p class="warning">
            <strong>Forecast Unavailable</strong> ·
            {{ words(row.unavailable_reason || 'No estimate supplied') }}
          </p>
          <p>
            Next review ·
            {{ words(row.next_review_action || 'Review the evidence before planning an intervention.') }}
          </p>
        } @else {
          <app-life-gauge
            [expected]="row.remaining_expected"
            [consumed]="row.consumed_usage"
            [late]="row.remaining_late"
          />
          <div class="milestones">
            <div class="milestone-heading">
              <strong>Remaining life at issue</strong>
              <app-basis-label basis="projected" />
            </div>
            <app-prediction-scale [row]="row" [sources]="sources()" [clock]="clock()" [archived]="archived()" />
            <ol class="bounds" role="list" aria-label="Forecast milestones at issue">
              @for (point of bounds(); track point.key) {
                <li [attr.data-bound]="point.key">
                  <div class="bound-value">
                    <span>{{ point.label }}</span>
                    <strong>{{ point.hours == null ? 'Unavailable' : (point.hours | number:'1.0-1') + ' h' }}</strong>
                    @if (point.date) {
                      <span>{{ point.date }}</span>
                    } @else {
                      <small>Date unavailable · {{ words(point.reason || 'No date supplied') }}</small>
                    }
                  </div>
                </li>
              }
            </ol>
          </div>
          @if (row.next_review_action) {
            <p>Next review · {{ words(row.next_review_action) }}</p>
          }
        }
        <div class="line">
          <strong>Act by · {{ deadline(row) || 'Unconfirmed' }}</strong>
          @if (row.act_by_date && row.act_by_date !== deadline(row)) {
            <span>Original estimate · {{ row.act_by_date }}</span>
          }
          @if (row.overdue || row.first_overdue_act_by_date) {
            <span class="warning"
              >Overdue ·
              {{ row.first_overdue_act_by_date || row.act_by_date || 'Check prior obligations' }}</span
            >
          }
        </div>
        <p>
          Conservative finish ·
          <time [attr.datetime]="row.conservative_finish_at">{{ row.conservative_finish_at ? (row.conservative_finish_at | siteDate) : 'Unconfirmed' }}</time>
        </p>
        @if (row.unconfirmed) {
          <p class="notice">Timing is unconfirmed. Review the missing boundary before scheduling.</p>
        }
        @if (tighter()) {
          <p class="warning">
            Earlier independent statistical constraint. Review the tighter deadline before planning work.
          </p>
        }
        <dl>
          <dt>Preparation lead</dt>
          <dd>{{ measure(row.lead_time_days, 'days') }}</dd>
          <dt>Usage at issue</dt>
          <dd>{{ measure(row.issued_usage, 'h') }}</dd>
          <dt>Used since issue</dt>
          <dd>{{ measure(row.consumed_usage, 'h') }}</dd>
          <dt>Driver</dt>
          <dd>{{ channel() || 'Signal name unavailable' }}</dd>
          <dt>Threshold</dt>
          <dd>
            {{ row.direction || '' }} {{ measure(row.threshold, row.unit || '') }} · Version
            {{ row.threshold_version ?? 'Unknown' }}
          </dd>
          <dt>Formula · early</dt>
          <dd>{{ measure(row.formula_early, 'h') }} · {{ row.formula_early_date || 'Date unavailable' }}</dd>
          <dt>Formula · act by</dt>
          <dd>{{ row.formula_act_by_date || 'Unconfirmed' }}</dd>
          <dt>Uncertainty</dt>
          <dd>
            {{ words(row.uncertainty || 'Unavailable') }}
            @if (row.method === 'model' && row.q != null) {
              · Pooled radius {{ measure(row.q, 'h') }}
            }
          </dd>
          <dt>Profile revision</dt>
          <dd>{{ display(row.revision) }} · Service epoch {{ row.epoch }}</dd>
        </dl>
        @if (row.method === 'formula' && row.status === 'available' && !row.observed_limit) {
          <p>
            The slope range describes sensitivity to the estimated trend. It carries no calibrated prediction
            coverage.
          </p>
        }
        <p><app-basis-label basis="assumed" /> {{ row.assumptions || 'No assumptions supplied.' }}</p>
        @if (period(); as source) {
          <button
            type="button"
            (click)="inspect.emit(source)"
            [attr.aria-label]="'Open original readings for version ' + row.version_no"
          >
            Open original readings
          </button>
        }
        <p>{{ row.evidence_ids.length }} supporting readings</p>
      </article>
    }
  `,
})
export class ForecastPanelComponent {
  readonly sources=input<WindowSources>();
  readonly clock=input<string|null>(null);
  readonly archived=input(false);
  readonly record = input.required<Forecast>();
  readonly channel = input('');
  readonly inspect = output<EvidencePeriod>();
  readonly measure = measure;
  readonly display = display;
  readonly words = words;
  readonly bounds = computed(() => ranges(this.record()));
  readonly deadline = actBy;
  readonly period = computed(() => {
    const row = this.record();
    return row.evidence_from && row.evidence_to ? { from: row.evidence_from, to: row.evidence_to } : null;
  });
  readonly tighter = computed(() => {
    const r = this.record();
    return (
      r.method === 'model' &&
      ((!!r.formula_act_by_date && !!r.act_by_date && r.formula_act_by_date < r.act_by_date) ||
        (r.timing_review && !r.observed_limit && r.remaining_early !== 0))
    );
  });
}

@Component({
  selector: 'app-forecast-history',
  imports: [ForecastPanelComponent, SiteDatePipe],
  styles: [
    `
      section {
        min-width: 0;
        padding-top: 0.8rem;
      }
      .compare {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 21rem), 1fr));
        gap: 1rem;
      }
      .prior {
        padding-inline-start: 0.9rem;
        border-inline-start: 3px solid var(--line);
      }
    `,
  ],
  template: `
    @if (items()[0]; as latest) {
      <div class="line">
        <h3>{{ total() }} {{ total() === 1 ? 'version' : 'versions' }}</h3>
        @if (items().length > 1) {
          <button type="button" (click)="toggle()">
            {{ comparing() ? 'Close comparison' : 'Compare versions' }}
          </button>
        }
      </div>
      @if (comparing()) {
        <label
          >Earlier version
          <select [value]="prior()?.id" (change)="select($event)">
            @for (item of items().slice(1); track item.id) {
              <option [value]="item.id" [selected]="item.id === prior()?.id">
                Version {{ item.version_no }} · {{ item.revised_at | siteDate }} ·
                {{ words(item.change_cause) }}
              </option>
            }
          </select>
        </label>
        @if (hasMore()) {
          <button type="button" (click)="more.emit()" [disabled]="loading()">Load older versions</button>
        }
      }
      <div class="compare">
        <section>
          <h3>Current</h3>
          <app-forecast-panel [record]="latest" [channel]="name(latest)" [sources]="sources()" [clock]="clock()" (inspect)="inspect.emit($event)" />
        </section>
        @if (comparing()) {
          @if (prior(); as earlier) {
            <section class="prior">
              <h3>Earlier</h3>
              <app-forecast-panel
                [record]="earlier"
                [sources]="sources()" [archived]="true"
                [channel]="name(earlier)"
                (inspect)="inspect.emit($event)"
              />
            </section>
          }
        }
      </div>
    } @else {
      <p class="notice">
        <strong>Forecast Unavailable</strong> · No assessment has been issued. Review the available
        observations and plan an inspection.
      </p>
    }
  `,
})
export class ForecastHistoryComponent {
  readonly sources=input<WindowSources>();
  readonly clock=input<string|null>(null);
  readonly items = input.required<Forecast[]>();
  readonly total = input.required<number>();
  readonly hasMore = input(false);
  readonly loading = input(false);
  readonly channels = input.required<{ id: string; name: string }[]>();
  readonly more = output<void>();
  readonly inspect = output<EvidencePeriod>();
  readonly comparing = signal(false);
  readonly chosen = signal('');
  readonly words = words;
  readonly prior = computed(
    () =>
      this.items()
        .slice(1)
        .find((v) => v.id === this.chosen()) ??
      this.items().slice(1).find(v => v.status === 'available' && !v.observed_limit) ?? this.items()[1],
  );
  toggle() {
    if (!this.comparing()) this.chosen.set(this.prior()?.id ?? '');
    this.comparing.update((current) => !current);
  }
  select(event: Event) {
    this.chosen.set((event.target as HTMLSelectElement).value);
  }
  name(row: Forecast) {
    return this.channels().find((s) => s.id === row.signal_id)?.name ?? '';
  }
}
