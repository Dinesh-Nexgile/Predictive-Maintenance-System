import { Component, computed, input, output } from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import { Moment, outside } from './playback-recording';

@Component({
  selector: 'app-playback-plot',
  imports: [DatePipe, DecimalPipe],
  template: `
    @if (plot(); as chart) {
      <div class="plot" aria-hidden="true" (pointerdown)="pick($event)">
        <div class="scale">
          @for (tick of chart.ticks; track $index) { <span>{{ tick | number:'1.0-2' }}</span> }
        </div>
        <svg viewBox="0 0 600 96" preserveAspectRatio="none">
          @for (y of [6, 48, 90]; track y) {
            <path [attr.d]="'M0 '+y+'H600'" stroke="#cfdae5" stroke-dasharray="4 4" />
          }
          <path [attr.d]="chart.band" fill="#d9f2ee" />
          <path [attr.d]="chart.line" fill="none" stroke="#007c80" stroke-width="1.8" stroke-linejoin="round" />
          @for (dot of chart.alerts; track dot.x) {
            <circle [attr.cx]="dot.x" [attr.cy]="dot.y" r="3.1" fill="#bf6514" />
          }
          <line [attr.x1]="cursor()" [attr.x2]="cursor()" y1="0" y2="96" stroke="#233d56" stroke-dasharray="4 3"/>
          @if (chart.ys[index()]; as y) {
            <circle [attr.cx]="cursor()" [attr.cy]="y" r="5.5" stroke="#fff" stroke-width="2" fill="#072f47" />
          }
        </svg>
      </div>
      <div class="axis">
        <span class="time-text">{{ frames()[0].time | date:'d MMM, HH:mm':'+0530' }}</span>
        <span class="time-text">{{ frames().at(-1)?.time | date:'d MMM, HH:mm':'+0530' }}</span>
      </div>
    } @else { <p>No recorded values for this signal.</p> }
  `,
  styles: `
    :host { display: block; color: var(--slate); font-size: .74rem; font-variant-numeric: tabular-nums; }
    .plot { display: flex; align-items: stretch; height: clamp(5rem, 11vh, 7.5rem); }
    .scale { display: flex; flex-direction: column; align-items: end; justify-content: space-between;
      width: 3.25rem; padding-right: .65rem; line-height: 1; }
    svg { width: calc(100% - 3.25rem); overflow: visible; cursor: crosshair; touch-action: pan-y; }
    svg * { vector-effect: non-scaling-stroke; }
    .axis { display: flex; justify-content: space-between; margin: .2rem 0 0 3.25rem; }
  `,
})
export class PlaybackPlotComponent {
  readonly frames = input.required<Moment[]>();
  readonly sensor = input.required<string>();
  readonly index = input.required<number>();
  readonly seek = output<number>();
  readonly cursor = computed(() => this.x(this.index()));
  private x(i: number) { return 600 * i / Math.max(1, this.frames().length - 1); }
  pick(event: PointerEvent) {
    const svg = (event.currentTarget as HTMLElement).querySelector('svg')!;
    const rect = svg.getBoundingClientRect();
    const fraction = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    this.seek.emit(Math.round(fraction * (this.frames().length - 1)));
  }
  readonly plot = computed(() => {
    const rows = this.frames().map(frame => frame.points.get(this.sensor()));
    if (!rows.some(row => row?.value != null)) return null;
    const values = rows.flatMap(p => [p?.value, p?.expected_low, p?.expected_high])
      .filter((v): v is number => v != null);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const pad = max === min ? 0.5 : 0;
    const top = max + pad;
    const bottom = min - pad;
    const y = (v: number) => 6 + (top - v) / (top - bottom) * 84;
    const ys = rows.map(row => row?.value != null ? y(row.value) : null);
    const alerts: { x: number; y: number }[] = [];
    let line = '';
    let band = '';
    for (const [i, point] of rows.entries()) {
      const x = this.x(i);
      const height = ys[i];
      if (height != null) {
        line += (ys[i - 1] == null ? 'M' : 'L') + x + ' ' + height;
        if (outside(point)) alerts.push({ x, y: height });
        else if (ys[i - 1] == null && ys[i + 1] == null) line += 'h1';
      }
      const next = rows[i + 1];
      if (point?.expected_low != null && point.expected_high != null &&
          next?.expected_low != null && next.expected_high != null) {
        const x2 = this.x(i + 1);
        band += 'M' + x + ' ' + y(point.expected_high) + 'L' + x2 + ' ' + y(next.expected_high)
          + 'V' + y(next.expected_low) + 'L' + x + ' ' + y(point.expected_low) + 'Z';
      }
    }
    return { line, band, alerts, ys, ticks: [top, (top + bottom) / 2, bottom] };
  });
}
