import { Component, computed, input, output, signal } from '@angular/core';
import { BasisLabelComponent, MethodLabelComponent, SiteDatePipe } from '../shared/display';
import { words } from './assets';
import { EvidencePeriod, Forecast } from './forecast-service';
import { display, measure } from './model-metrics';

function ranges(row: Forecast) {
  return [
    { label: 'Early', hours: row.remaining_early, date: row.early_date, reason: row.early_reason },
    {
      label: 'Expected',
      hours: row.remaining_expected,
      date: row.expected_date,
      reason: row.expected_reason,
    },
    { label: 'Late', hours: row.remaining_late, date: row.late_date, reason: row.late_reason },
  ];
}

@Component({
  selector: 'app-forecast-panel',
  imports: [BasisLabelComponent, MethodLabelComponent, SiteDatePipe],
  styles: [
    `
      .bounds {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 11rem), 1fr));
        gap: 0.5rem;
        margin: 1rem 0;
      }
      .bounds div {
        background: var(--paper);
        border-radius: 0.5rem;
        padding: 0.85rem;
        overflow-wrap: anywhere;
      }
      .bounds strong {
        display: block;
        color: var(--navy);
        font-size: 1.3rem;
        letter-spacing: -0.02em;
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
          <app-method-label [method]="row.method" />
        </div>
        <p>Issued · {{ row.issued_at | siteDate }}<br />Revised · {{ row.revised_at | siteDate }}</p>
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
          <p><app-basis-label basis="projected" /> Remaining operating hours and calendar dates</p>
          <div class="bounds">
            @for (point of bounds(); track point.label) {
              <div>
                <span>{{ point.label }}</span>
                <strong>{{ measure(point.hours, 'h') }}</strong>
                @if (point.date) {
                  <span>{{ point.date }}</span>
                } @else {
                  <small>Date unavailable · {{ words(point.reason || 'No date supplied') }}</small>
                }
              </div>
            }
          </div>
          @if (row.next_review_action) {
            <p>Next review · {{ words(row.next_review_action) }}</p>
          }
        }
        <div class="line">
          <strong>Act by · {{ row.act_by_date || 'Unconfirmed' }}</strong>
          @if (row.overdue || row.first_overdue_act_by_date) {
            <span class="warning"
              >Overdue ·
              {{ row.first_overdue_act_by_date || row.act_by_date || 'Check prior obligations' }}</span
            >
          }
        </div>
        <p>
          Conservative finish ·
          {{ row.conservative_finish_at ? (row.conservative_finish_at | siteDate) : 'Unconfirmed' }}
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
          <dd>{{ channel() || row.signal_id || 'Unavailable' }}</dd>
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
        <details>
          <summary>Evidence references · {{ row.evidence_ids.length }}</summary>
          <p>
            Decision · {{ row.model_result_id || 'Unknown' }} · Threshold ·
            {{ row.threshold_id || 'Unknown' }}
          </p>
          <p>Readings · {{ row.evidence_ids.join(', ') || 'None recorded' }}</p>
        </details>
      </article>
    }
  `,
})
export class ForecastPanelComponent {
  readonly record = input.required<Forecast>();
  readonly channel = input('');
  readonly inspect = output<EvidencePeriod>();
  readonly measure = measure;
  readonly display = display;
  readonly words = words;
  readonly bounds = computed(() => ranges(this.record()));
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
          <app-forecast-panel [record]="latest" [channel]="name(latest)" (inspect)="inspect.emit($event)" />
        </section>
        @if (comparing()) {
          @if (prior(); as earlier) {
            <section class="prior">
              <h3>Earlier</h3>
              <app-forecast-panel
                [record]="earlier"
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
        .find((v) => v.id === this.chosen()) ?? this.items()[1],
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
