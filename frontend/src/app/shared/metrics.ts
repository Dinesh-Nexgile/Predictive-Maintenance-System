import { Component, computed, input } from '@angular/core';

export type MetricTone = 'good' | 'watch' | 'critical' | 'neutral' | 'info';
export interface Metric {
  label: string;
  value: number;
  tone: MetricTone;
}

@Component({
  selector: 'app-status-distribution',
  template: `
    <figure class="status-distribution">
      <figcaption>{{ label() }}</figcaption>
      @if (total() > 0) {
        <div class="distribution-track" aria-hidden="true">
          @for (item of segments(); track item.label) {
            @if (item.value > 0) {
              <i [class]="item.tone" [style.flex-grow]="item.value"></i>
            }
          }
        </div>
      }
      <ul class="metric-legend">
        @for (item of segments(); track item.label) {
          <li>
            <i [class]="item.tone" aria-hidden="true"></i>
            <strong>{{ item.value }}</strong> {{ item.label }}
          </li>
        }
      </ul>
    </figure>
  `,
})
export class StatusDistributionComponent {
  readonly label = input.required<string>();
  readonly segments = input.required<readonly Metric[]>();
  readonly total = computed(() => this.segments().reduce((total, item) => total + item.value, 0));
}

@Component({
  selector: 'app-metric-bars',
  template: `
    <figure class="metric-bars">
      <figcaption>{{ label() }}</figcaption>
      @for (item of values(); track item.label) {
        <div class="metric-row">
          <span>{{ item.label }}</span>
          <strong>{{ item.value }} {{ unit() }}</strong>
          <div class="metric-track" aria-hidden="true">
            <i [class]="item.tone" [style.width.%]="item.value / maximum() * 100"></i>
          </div>
        </div>
      }
    </figure>
  `,
})
export class MetricBarsComponent {
  readonly label = input.required<string>();
  readonly values = input.required<readonly Metric[]>();
  readonly unit = input('');
  readonly maximum = computed(() => Math.max(1, ...this.values().map((item) => item.value)));
}
