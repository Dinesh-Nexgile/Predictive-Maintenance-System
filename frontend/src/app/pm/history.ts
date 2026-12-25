import {
  afterNextRender,
  Component,
  computed,
  DestroyRef,
  effect,
  ElementRef,
  inject,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { LineChart } from 'echarts/charts';
import {
  AxisPointerComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  TooltipComponent,
} from 'echarts/components';
import { init, use, type EChartsCoreOption, type ECharts } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import { Types } from '../core/session';
import {
  BasisLabelComponent,
  DataTableComponent,
  QuantityPipe,
  SITE_ZONE,
  SiteDatePipe,
  TimePairComponent,
} from '../shared/display';
import { context, words } from './assets';

use([
  LineChart,
  GridComponent,
  AxisPointerComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  TooltipComponent,
  CanvasRenderer,
]);

type History = Types['HistoryView'];
type Series = Types['SignalSeries'];
type Point = Types['HistoryPoint'];
const colors = ['#00695f', '#1d538e', '#9e401e', '#693999', '#87571a', '#a02b56'];
const formatAxis = new Intl.DateTimeFormat('en-GB', {
  timeZone: SITE_ZONE,
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
});
const date = new SiteDatePipe();
const height = 196;
const top = 45;

function units(history: History) {
  return [...new Set(history.series.map((s) => s.unit))];
}
function time(value: string) {
  return Date.parse(value);
}

// A null sample breaks the polyline. Do not invent intermediate samples
// after a silence or infer loss from a server-reduced interval.
export function observed(series: Series) {
  const data: [number, number | null][] = [];
  let previous: number | undefined;
  for (const p of series.points) {
    const t = time(p.observed_at);
    if (previous !== undefined && !series.reduced && t - previous > series.interval_min * 60000)
      data.push([previous + series.interval_min * 60000, null]);
    data.push([t, p.value]);
    previous = t;
  }
  return data;
}
function bands(s: Series) {
  const ranges: { from: number; to: number; low: number; high: number }[] = [];
  const half = s.interval_min * 30000;
  for (const p of s.points) {
    if (p.expected_low === null || p.expected_high === null || p.value === null) continue;
    const last = ranges.at(-1);
    const t = time(p.observed_at);
    if (last && last.to === t - half && last.low === p.expected_low && last.high === p.expected_high)
      last.to = t + half;
    else ranges.push({ from: t - half, to: t + half, low: p.expected_low, high: p.expected_high });
  }
  return ranges.map((range) => [
    { xAxis: range.from, yAxis: range.low },
    { xAxis: range.to, yAxis: range.high },
  ]);
}
function limits(series: Series[]) {
  let low = Infinity,
    high = -Infinity;
  for (const channel of series)
    for (const p of channel.points) {
      for (const v of [p.value, p.expected_low, p.expected_high]) {
        if (v !== null) {
          low = Math.min(low, v);
          high = Math.max(high, v);
        }
      }
    }
  if (!Number.isFinite(low)) return {};
  const pad = (high - low || 1) * 0.1;
  return { min: low - pad, max: high + pad };
}
export function historyOptions(history: History): EChartsCoreOption {
  const labels = units(history);
  const instants = history.events.map((e) => time(e.at));
  for (const series of history.series) {
    const first = series.points.at(0),
      last = series.points.at(-1);
    if (first && last) instants.push(time(first.observed_at), time(last.observed_at));
  }
  const start = Math.min(...instants),
    end = Math.max(...instants);
  const pad = start === end ? 1800000 : 0;
  return {
    useUTC: true,
    animation: false,
    color: colors,
    legend: {
      type: 'scroll',
      top: 3,
      left: 4,
      right: 4,
      selectedMode: false,
      textStyle: { color: '#132e40' },
    },
    tooltip: { trigger: 'axis', renderMode: 'richText', confine: true, axisPointer: { type: 'line' } },
    axisPointer: {
      link: [{ xAxisIndex: 'all' }],
      label: { formatter: (p: { value: number }) => date.transform(new Date(p.value).toISOString()) },
    },
    grid: labels.map((_, i) => ({ top: top + height * i, left: 62, right: 18, height: height - 61 })),
    xAxis: labels.map((_, i) => ({
      type: 'time',
      gridIndex: i,
      min: start - pad,
      max: end + pad,
      axisLabel: { formatter: (v: number) => formatAxis.format(v), hideOverlap: true, color: '#486171' },
    })),
    yAxis: labels.map((unit, i) => ({
      type: 'value',
      gridIndex: i,
      name: unit,
      scale: true,
      splitNumber: 4,
      ...limits(history.series.filter((s) => s.unit === unit)),
      axisLabel: { color: '#486171', formatter: (v: number) => Number(v.toPrecision(5)) },
    })),
    series: history.series.map((s, index) => {
      const idx = labels.indexOf(s.unit);
      return {
        id: s.id,
        name: s.name + ' (' + s.unit + ')',
        type: 'line',
        xAxisIndex: idx,
        yAxisIndex: idx,
        lineStyle: { type: ['solid', 'dashed', 'dotted'][index % 3] },
        showSymbol: s.points.length < 100,
        connectNulls: false,
        smooth: false,
        data: observed(s),
        markArea: {
          silent: true,
          itemStyle: { color: colors[index % colors.length], opacity: 0.09 },
          data: bands(s),
        },
        markLine:
          history.series.find((channel) => channel.unit === s.unit) === s
            ? {
                silent: true,
                symbol: 'none',
                lineStyle: { color: '#8f4505', type: 'dashed' },
                label: { show: true, formatter: '{b}', position: 'insideEndTop' },
                data: history.events.map((event, i) => ({ xAxis: time(event.at), name: String(i + 1) })),
              }
            : undefined,
      };
    }),
  };
}

@Component({
  selector: 'app-signal-history',
  imports: [BasisLabelComponent, DataTableComponent, QuantityPipe, SiteDatePipe, TimePairComponent],
  styles: [
    `
      .plot {
        width: 100%;
        min-width: 0;
      }
      app-time-pair {
        display: grid;
        gap: 0.25rem;
      }
      li button {
        white-space: normal;
        text-align: left;
      }
      .event-list {
        max-height: 14rem;
        overflow: auto;
      }
    `,
  ],
  template: `
    <div class="line">
      <h3>Signal history</h3>
      <app-basis-label basis="recorded" />
    </div>
    @if (reduced().length) {
      <p class="notice">
        Reduced series · {{ reduced().join(', ') }}. Only minimum, maximum and last values per interval are
        shown.
      </p>
    }
    @for (series of data().series; track series.id) {
      @if (!series.points.length) {
        <p>{{ series.name }} · No observations in this period.</p>
      }
    }
    @if (hasMeasurements()) {
      <p>
        One axis per unit · Asia/Kolkata. Shading shows the expected range for each operating context. Breaks
        indicate missing observations.
      </p>
    } @else {
      <p role="status">No measured values in this period.</p>
    }
    <div class="plot" #plot aria-hidden="true" [style.height.px]="chartHeight()"></div>
    @if (data().events.length) {
      <h3>Events</h3>
      <p>Select a marker to inspect one hour either side.</p>
      <ol class="event-list">
        @for (event of data().events; track $index) {
          <li>
            <button type="button" (click)="inspect.emit(event.at)">
              {{ words(event.kind) }} · {{ event.label }} · {{ event.at | siteDate }}
            </button>
          </li>
        }
      </ol>
    }
    @if (rows().length) {
      <app-data-table label="Signal readings">
        <table class="pm-table">
          <caption>
            Observed values and gaps ·
            {{
              rows().length
            }}
            entries
          </caption>
          <thead>
            <tr>
              <th>Signal</th>
              <th>Time</th>
              <th>Reading</th>
              <th>Expected band</th>
              <th>Context</th>
              <th>Freshness</th>
            </tr>
          </thead>
          <tbody>
            @for (row of visible(); track row.series.id + row.point.observed_at) {
              <tr>
                <td>
                  {{ row.series.name }}<small>{{ row.series.code }}</small>
                </td>
                <td>
                  <app-time-pair [observed]="row.point.observed_at" [received]="row.point.received_at" />
                </td>
                <td>
                  {{
                    row.point.value === null
                      ? 'Gap · ' + row.series.unit
                      : (row.point.value | quantity: row.series.unit)
                  }}
                </td>
                <td>{{ range(row.point, row.series.unit) }}</td>
                <td>{{ context(row.point.context) }}</td>
                <td>
                  {{ words(row.point.freshness) }}<small>{{ row.point.reason }}</small>
                </td>
              </tr>
            }
          </tbody>
        </table>
      </app-data-table>
      @if (pages() > 1) {
        <div class="actions">
          <button type="button" (click)="page.set(current() - 1)" [disabled]="current() === 0">
            Previous readings
          </button>
          <span>Page {{ current() + 1 }} of {{ pages() }}</span>
          <button type="button" (click)="page.set(current() + 1)" [disabled]="current() + 1 >= pages()">
            Next readings
          </button>
        </div>
      }
    }
  `,
})
export class SignalHistoryChartComponent {
  readonly data = input.required<History>();
  readonly inspect = output<string>();
  readonly context = context;
  readonly words = words;
  private readonly plot = viewChild.required<ElementRef<HTMLDivElement>>('plot');
  private readonly chart = signal<ECharts | null>(null);
  readonly rows = computed(() =>
    this.data()
      .series.flatMap((series) => series.points.map((point) => ({ series, point })))
      .sort((a, b) => b.point.observed_at.localeCompare(a.point.observed_at)),
  );
  readonly hasMeasurements = computed(() => this.rows().some((row) => row.point.value !== null));
  readonly chartHeight = computed(() =>
    this.hasMeasurements() ? units(this.data()).length * height + top : 0,
  );
  readonly reduced = computed(() =>
    this.data()
      .series.filter((s) => s.reduced)
      .map((s) => s.name),
  );
  readonly page = signal(0);
  readonly pages = computed(() => Math.ceil(this.rows().length / 50));
  readonly current = computed(() => Math.max(0, Math.min(this.page(), this.pages() - 1)));
  readonly visible = computed(() => this.rows().slice(this.current() * 50, this.current() * 50 + 50));
  range(p: Point, unit: string) {
    return p.expected_low === null || p.expected_high === null
      ? 'Unknown'
      : p.expected_low + ' – ' + p.expected_high + ' ' + unit;
  }
  constructor() {
    const owner = inject(DestroyRef);
    afterNextRender(() => {
      if (typeof ResizeObserver === 'undefined') return;
      const element = this.plot().nativeElement;
      const observer = new ResizeObserver(() => {
        if (owner.destroyed || !element.clientWidth || !element.clientHeight) return;
        const chart = this.chart();
        if (!chart) this.chart.set(init(element));
        else chart.resize();
      });
      observer.observe(element);
      owner.onDestroy(() => {
        observer.disconnect();
        this.chart()?.dispose();
      });
    });
    effect(() => {
      const chart = this.chart();
      if (!chart) return;
      if (this.hasMeasurements()) chart.setOption(historyOptions(this.data()), { notMerge: true });
      else chart.clear();
    });
  }
}
