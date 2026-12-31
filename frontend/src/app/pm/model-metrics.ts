import { Component, computed, input } from '@angular/core';
import { DataTableComponent } from '../shared/display';
import { words } from './assets';
import { recordLabel } from '../shared/record-label';

const labels: Record<string, string> = {
  tp: 'True positives',
  fp: 'False positives',
  fn: 'Missed eligible faults',
  precision: 'Precision',
  recall: 'Recall',
  f1: 'F1',
  false_per_1000h: 'False episodes per 1,000 healthy hours',
  healthy_hours: 'Healthy hours',
  episodes: 'False episodes',
  median_lead: 'Median warning lead (h)',
  paired: 'Paired forecasts',
  mae: 'Mean absolute error (h)',
  median_absolute_error: 'Median absolute error (h)',
  rmse: 'Root mean squared error (h)',
  bias: 'Bias (h)',
  coverage: 'Inclusive range coverage',
  mean_width: 'Mean range width (h)',
  within_tolerance: 'Within tolerance',
  issued: 'Predictions issued',
  eligible: 'Eligible predictions',
  unavailable: 'Unavailable predictions',
  censored: 'Censored',
  q: 'Calibration radius (h)',
  alpha: 'Calibration error rate',
  n: 'Sample count',
  k: 'Order statistic',
};
export function display(value: unknown): string {
  if (
    value === null ||
    value === undefined ||
    value === '' ||
    (typeof value === 'number' && !Number.isFinite(value))
  )
    return 'Unavailable';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'number')
    return new Intl.NumberFormat('en-IN', { maximumSignificantDigits: 8 }).format(value);
  if (Array.isArray(value)) return value.length ? value.map(display).join(' · ') : 'Unavailable';
  return recordLabel(String(value));
}
const wholeHourFormat = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 });
export function wholeHours(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? wholeHourFormat.format(value) : 'Unavailable';
}
export function measure(value: unknown, unit: string) {
  return typeof value === 'number' && Number.isFinite(value) ? display(value) + ' ' + unit : 'Unavailable';
}
export function signed(value: number | null, unit = '') {
  return value == null ? 'Unavailable' : (value > 0 ? '+' : '') + measure(value, unit).trim();
}

// Preserve nested split, gate and duration labels. A missing result remains unavailable
// even if it is present in the other method's report.
function flatten(input: unknown) {
  const values = new Map<string, { label: string; value: string }>();
  function visit(value: unknown, path: string[]) {
    if (
      value !== null &&
      typeof value === 'object' &&
      (!Array.isArray(value) || value.some((v) => v !== null && typeof v === 'object'))
    ) {
      const entries = Object.entries(value);
      if (entries.length) {
        for (const [key, v] of entries) visit(v, [...path, key]);
        return;
      }
      value = null;
    }
    if (!path.length) return;
    const label = path.map((k) => (Object.hasOwn(labels, k) ? labels[k] : words(recordLabel(k)))).join(' · ');
    values.set(JSON.stringify(path), { label, value: display(value) });
  }
  visit(input, []);
  return values;
}

@Component({
  selector: 'app-evaluation-table',
  imports: [DataTableComponent],
  styles: [
    `
      .scroll-table {
        max-height: 25rem;
        overflow: auto;
      }
      table {
        table-layout: fixed;
      }
      th[scope='row'] {
        font-weight: 500;
      }
    `,
  ],
  template: `
    @if (entries().length) {
      <app-data-table [label]="title()">
        <table>
          <caption>
            {{
              title()
            }}
          </caption>
          <thead>
            <tr>
              <th>Measure</th>
              <th>{{ comparison() ? 'Model' : 'Value' }}</th>
              @if (comparison()) {
                <th>Formula</th>
              }
            </tr>
          </thead>
          <tbody>
            @for (entry of entries(); track entry.key) {
              <tr>
                <th scope="row">{{ entry.label }}</th>
                <td>{{ entry.primary }}</td>
                @if (comparison()) {
                  <td>{{ entry.baseline }}</td>
                }
              </tr>
            }
          </tbody>
        </table>
      </app-data-table>
    } @else {
      <p>{{ title() }} · Unavailable</p>
    }
  `,
})
export class EvaluationTableComponent {
  readonly title = input.required<string>();
  readonly data = input.required<unknown>();
  readonly comparison = input<unknown>();
  readonly entries = computed(() => {
    const a = flatten(this.data()),
      b = flatten(this.comparison());
    return [...new Set([...a.keys(), ...b.keys()])].map((key) => ({
      key,
      label: (a.get(key) ?? b.get(key))!.label,
      primary: a.get(key)?.value ?? 'Unavailable',
      baseline: b.get(key)?.value ?? 'Unavailable',
    }));
  });
}
