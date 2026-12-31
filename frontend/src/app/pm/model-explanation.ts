import { Component, computed, input, output, signal } from '@angular/core';
import { DecimalPipe } from '@angular/common';
import type { Types } from '../core/session';
import {
  BasisLabelComponent,
  DataTableComponent,
  MethodLabelComponent,
  SiteDatePipe,
} from '../shared/display';
import { words } from './assets';
import { Decision } from './model-service';
import { EvaluationTableComponent, display, measure, signed } from './model-metrics';
import { around, EvidencePeriod } from './forecast-service';
import { DetectionGaugeComponent, finiteNumber, LifeGaugeComponent } from './result-gauges';

type Impact = Decision['impacts'][number];
type Rank = 'novelty' | 'score' | 'hours';
export function rankImpacts(impacts: Impact[], criterion: Rank) {
  const magnitude = (row: Impact) => (row[criterion] === null ? -1 : Math.abs(row[criterion]!));
  return [...impacts].sort((a, b) => magnitude(b) - magnitude(a) || a.signal.localeCompare(b.signal));
}
export function sensorChanges(row: Decision, history: Types['HistoryView'] | null) {
  if (!history || history.component_id !== row.component_id) return [];
  const observed = row.inputs['observed_at'];
  const issued = Date.parse(row.assessed_at);
  const end = typeof observed === 'number' ? observed : Date.parse(String(observed ?? row.assessed_at));
  return history.series.flatMap(series => {
    const usable = series.points.filter(p => p.value != null && Date.parse(p.observed_at) <= end &&
      (!p.received_at || Date.parse(p.received_at) <= issued));
    const current = usable.at(-1);
    if (!current || current.value == null || end - Date.parse(current.observed_at) > series.interval_min * 60000) return [];
    const previous = usable.slice(0, -1).findLast(p =>
      ['epoch', 'state', 'load', 'environment'].every(key => p.context[key] === current.context[key]));
    const delta = previous?.value == null ? null : current.value - previous.value;
    const effect = row.impacts.find(item => item.signal === series.code)?.hours;
    return [{ series, previous, current, delta, effect }];
  }).sort((a, b) => Math.abs(b.effect ?? 0) - Math.abs(a.effect ?? 0));
}
function triple(values: unknown) {
  if (!Array.isArray(values) || values.length !== 3 || values.some((n) => !Number.isFinite(n)))
    return 'Unavailable';
  return values.map(display).join(' / ') + ' h';
}

function lifeMethod(row: Decision) {
  if (row.origin === 'observed') return 'observed';
  if (row.demo_mode === 'trained_models' && row.method !== 'model') return 'unavailable';
  return row.method;
}
@Component({
  selector: 'app-model-explanation',
  imports: [
    DecimalPipe,
    SiteDatePipe,
    BasisLabelComponent,
    DataTableComponent,
    MethodLabelComponent,
    EvaluationTableComponent,
    DetectionGaugeComponent,
    LifeGaugeComponent,
  ],
  styles: [
    `
      h3 {
        margin: 0.75rem 0 0.45rem;
      }
      .result-grid {
        display: grid;
        gap: 0.75rem;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 19rem), 1fr));
        margin: 0.75rem 0;
      }
      .rank {
        min-width: 36rem;
      }
      .reasoning {
        background: var(--surface-muted); padding: .8rem 1rem; margin-block: .8rem;
        border-inline-start: 3px solid var(--teal); border-radius: .6rem;
      }
      .reasoning h4 { margin: 0 0 .3rem; }
      .reasoning table { background: var(--surface); }
      .reasoning small { display: block; }
      .reasoning strong { color: var(--teal); }
    `,
  ],
  template: `
    @if (record(); as row) {
      <div class="line">
        <h3>Detection · {{ row.origin === 'unavailable' ? 'Model unavailable' : words(row.origin === 'formula' ? 'statistical' : row.origin) }}</h3>
        <span>Remaining life · <app-method-label [method]="lifeMethod(row)" /></span>
      </div>
      @if (row.demo_mode) {
        <p>Demo mode · {{ words(row.demo_mode) }}</p>
      }
      <p>Assessment · <time [attr.datetime]="row.assessed_at">{{ row.assessed_at | siteDate }}</time></p>
      <p>Decision · {{ words(row.decision) }}</p>
      @if (history()) {
        <section class="reasoning">
          <h4>What changed at this assessment?</h4>
          @if (changes().length) {
            <p>Each sensor is compared with its previous reading under matching operating conditions.</p>
            <app-data-table label="Sensor changes at assessment">
              <table>
                <thead><tr><th>Sensor</th><th>Previous</th><th>At assessment</th><th>Change</th></tr></thead>
                <tbody>
                  @for (r of changes(); track r.series.id) {
                    <tr>
                      <th scope="row">{{ words(r.series.name) }} · {{ r.series.unit }}</th>
                      <td>
                        @if (r.previous) {
                          {{ r.previous.value | number:'1.0-3' }}
                          <small><time [attr.datetime]="r.previous.observed_at">{{ r.previous.observed_at | siteDate }}</time></small>
                        } @else { No comparable reading }
                      </td>
                      <td>{{ r.current.value | number:'1.0-3' }}<small><time [attr.datetime]="r.current.observed_at">{{ r.current.observed_at | siteDate }}</time></small></td>
                      <td>@if (r.delta != null) {
                        <strong>{{ r.delta > 0 ? '↑ Rising' : r.delta < 0 ? '↓ Falling' : 'Stable' }}</strong>
                        @if (r.delta) { {{ r.delta | number:'1.0-3' }} {{ r.series.unit }} }
                      } @else { — }</td>
                    </tr>
                  }
                </tbody>
              </table>
            </app-data-table>
          } @else { <p>Open the readings at this assessment to compare sensors for that period.</p> }
          @if (driver(); as impact) {
            <p><strong>{{ driverName() }}</strong> had the largest measured effect on remaining life.
              The estimate was {{ magnitude(impact.hours!) | number:'1.0-1' }} hours
              {{ impact.hours! < 0 ? 'shorter' : 'longer' }} than when this sensor was replaced with its reference value.</p>
          } @else if (row.formula['signal_id'] && row.method === 'formula' && row.origin !== 'unavailable') {
            <p>The statistical check used {{ formulaName() }} to assess the operating limit.</p>
          } @else { <p>This assessment has no measured sensor effects on remaining life.</p> }
          @if (row.hours?.[1] != null) {
            <p>Expected remaining life at issue was <strong>{{ row.hours?.[1] | number:'1.0-1' }} operating hours</strong>.</p>
          }
        </section>
      }
      @if (row.reason) {
        <p class="notice">{{ words(row.reason) }}</p>
      }
      <p><app-basis-label basis="projected" /> Early / expected / late at issue · <strong>{{ triple(row.hours) }}</strong></p>
      <div class="result-grid">
        @if (row.hours; as hours) {
          <app-life-gauge [expected]="hours[1]" [late]="hours[2]" [consumed]="row.consumed" />
        }
        @if (row.novelty !== null) {
          <app-detection-gauge
            label="Anomaly detection"
            description="Novelty score"
            [value]="row.novelty"
            [threshold]="cutoff('novelty_cutoff')"
          />
        }
      </div>
      @if (row.score !== null) {
        <app-detection-gauge
          label="Winning class score"
          [description]="'Provisional pattern · ' + (row.problem_class || 'Unavailable')"
          [value]="row.score"
          [threshold]="row.problem_class && row.problem_class !== 'normal' ? cutoff('known_cutoff') : null"
        />
      } @else {
        <p>Winning class score unavailable.</p>
      }
      @if (row.novelty === null) {
        <p>Novelty score unavailable.</p>
      }
      @if (row.score !== null && row.novelty !== null) {
        <p>Class and novelty scores describe separate detector outputs.</p>
      }
      <p>
        Issued · <time [attr.datetime]="row.issued_at">{{ row.issued_at | siteDate }}</time> · Usage at issue · {{ measure(row.issued_usage, 'h') }} ·
        Consumed · {{ measure(row.consumed, 'h') }}
      </p>
      @if (row.q !== null) {
        <p>Calibrated radius · {{ measure(row.q, 'h') }}</p>
      }
      @if (row.demo_mode !== 'trained_models') {
      <h3>Independent statistical comparison</h3>
      <div class="result-grid">
        @if (formulaHours(); as hours) {
          <app-life-gauge label="Statistical remaining life" [expected]="hours[1]" [late]="hours[2]" />
        }
        @if (formulaDetection(); as reading) {
          <app-detection-gauge
            label="Statistical detection"
            [description]="reading.observed ? 'Observed signal level' : 'Estimated trend level'"
            thresholdLabel="Signal limit"
            [value]="reading.level"
            [unit]="unit()"
            [threshold]="reading.limit"
            [rule]="reading.direction === 'below' ? 'at-or-below' : 'at-or-above'"
            [min]="reading.min"
            [max]="reading.max"
          />
        }
      </div>
      <p>
        <app-basis-label basis="projected" /> Early / expected / late · {{ triple(row.formula['hours']) }}
      </p>
      <p>
        Level · {{ measure(row.formula['level'], unit()) }} · Threshold ·
        {{ display(row.formula['direction']) }} {{ measure(row.formula['threshold'], unit()) }}
      </p>
      <p>
        Usage · {{ measure(row.formula['usage'], 'h') }} · Slope bounds · {{ display(row.formula['slopes']) }}
        {{ unit() }} per operating hour
      </p>
      @if (row.formula['reason']) {
        <p>{{ display(row.formula['reason']) }}</p>
      }
      }
      <h3>Signal sensitivity</h3>
      @if (row.impacts.length) {
        <p>
          Signed change equals the original score minus the result after replacing this signal with its
          healthy reference. Context stays fixed. Effects can be correlated, do not add together and cannot
          establish a cause.
        </p>
        <label
          >Rank by absolute change
          <select [value]="criterion()" (change)="rank($event)">
            <option value="novelty">Novelty</option>
            <option value="score">Original winning class</option>
            <option value="hours">Remaining hours</option>
          </select>
        </label>
        <app-data-table label="Ranked signal effects">
          <table class="rank">
            <thead>
              <tr>
                <th>Rank</th>
                <th>Signal</th>
                <th>Novelty</th>
                <th>Winning class</th>
                <th>Remaining life</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              @for (item of ranked(); track item.signal) {
                <tr>
                  <td>{{ item[criterion()] === null ? 'Unavailable' : $index + 1 }}</td>
                  <th scope="row">{{ item.signal }} · {{ item.unit }}</th>
                  <td>{{ signed(item.novelty) }}</td>
                  <td>{{ signed(item.score) }}</td>
                  <td>{{ signed(item.hours, 'h') }}</td>
                  <td>{{ item.reason || '—' }}</td>
                </tr>
              }
            </tbody>
          </table>
        </app-data-table>
      } @else {
        <p>Signed effects unavailable. {{ row.reason || 'No eligible perturbations were returned.' }}</p>
      }
      <details>
        <summary>Decision evidence</summary>
        <p>{{ row.evidence_ids.length }} supporting readings</p>
        <button type="button" (click)="inspect.emit(around(row.assessed_at))">
          Open readings at assessment
        </button>
        <app-evaluation-table title="Class scores" [data]="row.scores" />
        <app-evaluation-table title="Observed inputs and context" [data]="row.inputs" />
        <app-evaluation-table title="Decision diagnostics" [data]="row.explanation" />
        <app-evaluation-table title="Statistical evidence" [data]="row.formula" />
      </details>
    } @else {
      <p>No decision has been recorded for this component. Detection and remaining life are unavailable.</p>
    }
  `,
})
export class ModelExplanationComponent {
  readonly record = input.required<Decision | undefined>();
  readonly history = input<Types['HistoryView'] | null>(null);
  readonly changes = computed(() => {
    const row = this.record();
    return row ? sensorChanges(row, this.history()) : [];
  });
  readonly magnitude = Math.abs;
  readonly driver = computed(() => rankImpacts(this.record()?.impacts ?? [], 'hours')
    .find(r => finiteNumber(r.hours) && r.hours !== 0));
  readonly driverName = computed(() => {
    const code = this.driver()?.signal ?? '';
    return words(this.history()?.series.find(s => s.code === code)?.name ?? code);
  });
  readonly formulaName = computed(() => this.history()?.series
    .find(s => s.id === this.record()?.formula['signal_id'])?.name ?? 'the monitored signal');
  readonly channels = input<{ id: string; unit: string }[]>([]);
  readonly inspect = output<EvidencePeriod>();
  readonly words = words;
  readonly lifeMethod = lifeMethod;
  readonly display = display;
  readonly measure = measure;
  readonly signed = signed;
  readonly triple = triple;
  readonly around = around;
  readonly criterion = signal<Rank>('novelty');
  readonly ranked = computed(() => rankImpacts(this.record()?.impacts ?? [], this.criterion()));
  readonly formulaHours = computed(() => {
    const hours = this.record()?.formula['hours'];
    return Array.isArray(hours) && hours.length === 3 && hours.every(finiteNumber) ? hours : null;
  });
  readonly formulaDetection = computed(() => {
    const formula = this.record()?.formula;
    const level = formula?.['level'];
    const limit = formula?.['threshold'];
    const direction = formula?.['direction'];
    if (!finiteNumber(level) || !finiteNumber(limit) || (direction !== 'above' && direction !== 'below'))
      return null;
    const low = Math.min(0, level, limit);
    const high = Math.max(0, level, limit);
    const padding = (high - low) / 8 || 1;
    return {
      level,
      limit,
      direction,
      observed: formula?.['observed_limit'] === true,
      min: low < 0 ? low - padding : low,
      max: high + padding,
    };
  });
  readonly unit = computed(() =>
    String(
      this.record()?.formula['unit'] ??
        this.channels().find((s) => s.id === this.record()?.formula['signal_id'])?.unit ??
        '',
    ),
  );
  cutoff(key: 'known_cutoff' | 'novelty_cutoff') {
    const policy = this.record()?.inputs['policy'];
    if (!policy || typeof policy !== 'object' || !(key in policy)) return null;
    const value = (policy as Record<string, unknown>)[key];
    return finiteNumber(value) && value >= 0 && value <= 1 ? value : null;
  }
  rank(event: Event) {
    this.criterion.set((event.target as HTMLSelectElement).value as Rank);
  }
}
