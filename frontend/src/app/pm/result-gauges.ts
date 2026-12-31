import { Component, computed, input } from '@angular/core';
import { BasisLabelComponent } from '../shared/display';
import { display, wholeHours } from './model-metrics';
import { ResultRevealDirective } from './result-reveal';

export function finiteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

@Component({
  selector: 'app-life-gauge',
  imports: [BasisLabelComponent, ResultRevealDirective],
  styleUrl: './result-gauges.css',
  template: `
    @if (reading(); as item) {
      <div class="result-card" appResultReveal [class.with-gauge]="item.ratio !== null">
        <div>
          <div class="result-label">{{ label() }}</div>
          <app-basis-label [basis]="basis()" />
          <div class="result-value">{{ formatHours(item.hours) }} <span>hours</span></div>
          <p>{{ item.description }}</p>
        </div>
        @if (item.ratio !== null) {
          <div class="gauge">
            <div class="life-ring">
              <svg viewBox="0 0 100 100" aria-hidden="true" focusable="false">
                <circle class="life-track" cx="50" cy="50" r="43" />
                <circle
                  class="life-progress"
                  cx="50" cy="50" r="43" pathLength="100"
                  [style.--remaining-offset]="100 - item.ratio * 100"
                />
              </svg>
              <strong>{{ percent.format(item.ratio) }}</strong>
            </div>
            <p>{{ item.reference }}</p>
          </div>
        }
      </div>
    }
  `,
})
export class LifeGaugeComponent {
  readonly expected = input<number | null | undefined>(null);
  readonly consumed = input<number | null | undefined>(null);
  readonly late = input<number | null | undefined>(null);
  readonly label = input('Remaining useful life');
  readonly basis = input<'projected' | 'estimated'>('projected');
  readonly useWholeHours = input(false);
  formatHours(hours: number) {
    return this.useWholeHours() ? wholeHours(hours) : display(hours);
  }
  readonly percent = new Intl.NumberFormat('en-IN', { style: 'percent', maximumFractionDigits: 1 });
  readonly reading = computed(() => {
    const expected = this.expected();
    const used = this.consumed();
    const late = this.late();
    if (!finiteNumber(expected) || expected < 0) return null;
    if (finiteNumber(used) && used >= 0) {
      const hours = Math.max(0, expected - used);
      return {
        hours,
        ratio: expected > 0 ? hours / expected : null,
        description: 'Estimated operating hours remaining',
        reference: 'of ' + this.formatHours(expected) + ' h expected at issue',
      };
    }
    const hasLateBound = finiteNumber(late) && late > 0 && late >= expected;
    return {
      hours: expected,
      ratio: hasLateBound ? expected / late : null,
      description: 'Expected operating hours at issue',
      reference: hasLateBound ? 'of the late estimate (' + this.formatHours(late) + ' h)' : '',
    };
  });
}

type ThresholdRule = 'over' | 'at-or-above' | 'at-or-below';

@Component({
  selector: 'app-detection-gauge',
  imports: [ResultRevealDirective],
  styleUrl: './result-gauges.css',
  template: `
    <div class="result-card" appResultReveal [class.with-gauge]="needle() !== null">
      <div>
        <div class="result-label">{{ label() }}</div>
        <div class="result-value">
          {{ display(value()) }}
          @if (unit() && needle() !== null) {
            <span>{{ unit() }}</span>
          }
        </div>
        @if (description()) {
          <p>{{ description() }}</p>
        }
        @if (limit(); as boundary) {
          <span class="score-status" [class.beyond-limit]="boundary.reached">
            {{ boundary.status }}
          </span>
        }
      </div>
      @if (needle() !== null) {
        <div class="gauge">
          <div class="dial" aria-hidden="true">
            <div
              class="dial-arc"
              [style.--cutoff]="(limit()?.position ?? 0) * 180 + 'deg'"
              [class.lower-limit]="rule() === 'at-or-below'"
              [class.has-limit]="limit() !== null"
            ></div>
            @for (tick of ticks; track tick) {
              <i class="dial-tick" [style.--angle]="tick + 'deg'"></i>
            }
            @if (limit(); as boundary) {
              <i class="dial-limit" [style.--angle]="boundary.position * 180 - 90 + 'deg'"></i>
            }
            <i class="dial-needle" [style.--angle]="needle() + 'deg'"></i>
            <i class="dial-hub"></i>
          </div>
          <div class="dial-scale" aria-hidden="true">
            <span>{{ display(min()) }}</span><span>{{ display(max()) }}</span>
          </div>
          @if (limit(); as boundary) {
            <p>{{ thresholdLabel() }} {{ display(boundary.value) }} {{ unit() }}</p>
          }
        </div>
      }
    </div>
  `,
})
export class DetectionGaugeComponent {
  readonly label = input.required<string>();
  readonly value = input<number | null | undefined>(null);
  readonly description = input('');
  readonly unit = input('');
  readonly threshold = input<number | null>(null);
  readonly thresholdLabel = input('Threshold');
  readonly rule = input<ThresholdRule>('over');
  readonly min = input(0);
  readonly max = input(1);
  readonly display = display;
  readonly ticks = [-90, -72, -54, -36, -18, 0, 18, 36, 54, 72, 90];
  readonly needle = computed(() => {
    const position = this.position(this.value());
    return position === null ? null : position * 180 - 90;
  });
  readonly limit = computed(() => {
    const value = this.value();
    const boundary = this.threshold();
    const position = this.position(boundary);
    if (!finiteNumber(value) || !finiteNumber(boundary) || position === null || this.needle() === null)
      return null;
    const rule = this.rule();
    const reached =
      rule === 'over' ? value > boundary : rule === 'at-or-below' ? value <= boundary : value >= boundary;
    return {
      value: boundary,
      position,
      reached,
      status: reached ? (rule === 'over' ? 'Above threshold' : 'Limit reached') : 'Within threshold',
    };
  });

  private position(value: number | null | undefined) {
    const low = this.min();
    const high = this.max();
    const span = high - low;
    if (!finiteNumber(value) || !Number.isFinite(span) || span <= 0 || value < low || value > high)
      return null;
    return (value - low) / span;
  }
}
