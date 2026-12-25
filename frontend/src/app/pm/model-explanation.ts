import { Component, computed, input, output, signal } from '@angular/core';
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

type Impact = Decision['impacts'][number];
type Rank = 'novelty' | 'score' | 'hours';
export function rankImpacts(impacts: Impact[], criterion: Rank) {
  const magnitude = (row: Impact) => (row[criterion] === null ? -1 : Math.abs(row[criterion]!));
  return [...impacts].sort((a, b) => magnitude(b) - magnitude(a) || a.signal.localeCompare(b.signal));
}
function triple(values: unknown) {
  if (!Array.isArray(values) || values.length !== 3 || values.some((n) => !Number.isFinite(n)))
    return 'Unavailable';
  return values.map(display).join(' / ') + ' h';
}
@Component({
  selector: 'app-model-explanation',
  imports: [
    SiteDatePipe,
    BasisLabelComponent,
    DataTableComponent,
    MethodLabelComponent,
    EvaluationTableComponent,
  ],
  styles: [
    `
      h3 {
        margin: 0.75rem 0 0.45rem;
      }
      .numbers {
        display: grid;
        gap: 0.5rem;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr));
        margin: 1rem 0;
      }
      .numbers div {
        padding: 0.8rem;
        background: var(--paper);
        border-radius: 0.55rem;
        overflow-wrap: anywhere;
      }
      .numbers strong {
        display: block;
      }
      .rank {
        min-width: 36rem;
      }
    `,
  ],
  template: `
    @if (record(); as row) {
      <div class="line">
        <h3>Detection origin · {{ words(row.origin) }}</h3>
        <span>Remaining life · <app-method-label [method]="row.method" /></span>
      </div>
      <p>Assessment · {{ row.assessed_at | siteDate }}</p>
      <p>Decision · {{ words(row.decision) }}</p>
      @if (row.reason) {
        <p class="notice">{{ words(row.reason) }}</p>
      }
      <div class="numbers">
        <div>
          Winning pattern<strong>{{ row.problem_class || 'Unavailable' }}</strong>
        </div>
        <div>
          Winning class score<strong>{{ display(row.score) }}</strong>
        </div>
        <div>
          Novelty score<strong>{{ display(row.novelty) }}</strong>
        </div>
      </div>
      <p>Pattern labels are provisional. Class and novelty scores use separate scales.</p>
      <p><app-basis-label basis="projected" /> Early / expected / late · {{ triple(row.hours) }}</p>
      <p>
        Issued · {{ row.issued_at | siteDate }} · Usage at issue · {{ measure(row.issued_usage, 'h') }} ·
        Consumed · {{ measure(row.consumed, 'h') }}
      </p>
      @if (row.q !== null) {
        <p>Calibrated radius · {{ measure(row.q, 'h') }}</p>
      }
      <h3>Independent statistical comparison</h3>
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
        <summary>Decision references and evidence</summary>
        <p>Result · {{ row.id }} · Model version · {{ row.model_version_id || 'Unavailable' }}</p>
        <p>Reading references · {{ row.evidence_ids.join(', ') || 'None recorded' }}</p>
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
  readonly channels = input<{ id: string; unit: string }[]>([]);
  readonly inspect = output<EvidencePeriod>();
  readonly words = words;
  readonly display = display;
  readonly measure = measure;
  readonly signed = signed;
  readonly triple = triple;
  readonly around = around;
  readonly criterion = signal<Rank>('novelty');
  readonly ranked = computed(() => rankImpacts(this.record()?.impacts ?? [], this.criterion()));
  readonly unit = computed(() =>
    String(
      this.record()?.formula['unit'] ??
        this.channels().find((s) => s.id === this.record()?.formula['signal_id'])?.unit ??
        '',
    ),
  );
  rank(event: Event) {
    this.criterion.set((event.target as HTMLSelectElement).value as Rank);
  }
}
