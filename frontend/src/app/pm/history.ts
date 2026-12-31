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
import { NgTemplateOutlet } from '@angular/common';
import { LineChart } from 'echarts/charts';
import {
  AxisPointerComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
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
import type { Forecast } from './forecast-service';

use([
  LineChart,
  GridComponent,
  AxisPointerComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  TooltipComponent,
  CanvasRenderer,
]);

type History = Types['HistoryView'];
type Series = Types['SignalSeries'];
type Point = Types['HistoryPoint'];
export interface HistoryOverview {
  threshold?: number;
  service?: { start: string; end: string };
}
const colors = ['#007d8a', '#1d538e', '#9e401e', '#693999', '#87571a', '#a02b56'];
const formatAxis = new Intl.DateTimeFormat('en-GB', {
  timeZone: SITE_ZONE,
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
});
const date = new SiteDatePipe();
const height = 196;
const top = 56;
const pageSize = 10;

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
function limits(series: Series[], threshold?: number) {
  let low = threshold ?? Infinity,
    high = threshold ?? -Infinity;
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
export function historyPrediction(history: History, row?: Forecast, clock?: string | null,
  evidence?: Record<string, unknown>, archived=false) {
  if (!row || row.component_id !== history.component_id || row.threshold == null || !clock) return;
  const signal = history.series.find(s => s.id === row.signal_id && (!row.unit || s.unit === row.unit));
  if (!signal) return;
  const now = time(clock);
  const last = signal.points.at(-1);
  if (!last || !Number.isFinite(now) || time(row.revised_at) > now ||
    Math.abs(time(last.observed_at) - now) > signal.interval_min * 60000) return;
  const instant = (day: string | null) => day ? time(day + 'T00:00:00+05:30') : NaN;
  const used = archived ? (row.issued_at===row.revised_at ? 0 : null) : row.consumed_usage;
  const hoursOnly = !row.expected_date && used != null;
  const origin = hoursOnly ? 0 : now;
  const boundary = (date: string|null, hours:number|null) =>
    hoursOnly ? (hours==null ? NaN : hours - used!) : instant(date);
  const expected = boundary(row.expected_date,row.remaining_expected);
  const early = boundary(row.early_date,row.remaining_early);
  const late = boundary(row.late_date,row.remaining_late);
  const future = row.status === 'available' && !row.observed_limit && expected > origin;
  const range = future && early <= expected && late >= expected;
  const level = evidence?.['level'];
  const slopes = evidence?.['slopes'];
  const offset = typeof evidence?.['offset']==='number' ? evidence['offset'] : 0;
  const fit = future && row.method === 'formula' && evidence?.['signal_id'] === signal.id &&
    typeof level === 'number' && Array.isArray(slopes) && slopes.length === 3 &&
    slopes.every(Number.isFinite) && used != null
      ? level + offset + [...slopes].sort((a, b) => a - b)[1] * used : null;
  // A remaining-life model predicts crossing times only. Draw a separately
  // labelled constant-rate scenario from a measured, steady-state anchor.
  const samples = signal.points.filter(point=>point.value!=null && point.received_at &&
    time(point.received_at)<=now && time(point.observed_at)<=now &&
    point.context?.['state']==='steady' && (row.epoch==null || point.context['epoch']===row.epoch));
  const anchor=samples.at(-1);
  const usable = anchor && samples.length>=2 && now-time(anchor.observed_at)<=signal.interval_min*120000 &&
    !signal.points.some(p=>p.value!=null && time(p.observed_at)>time(anchor.observed_at) &&
      p.received_at && time(p.received_at)<=now && p.context?.['state']!=='steady');
  const baseline=fit ?? (usable ? anchor.value : null);
  const direction=row.direction==='below' ? -1 : row.direction==='above' ? 1 : 0;
  const paths=future && baseline!=null && (row.threshold-baseline)*direction>0 ?
    crossingPaths(origin,baseline,row.threshold,expected,range?early:NaN,range?late:NaN) : null;
  return { signal, threshold: row.threshold, now, origin, hoursOnly, future, range, early, expected, late, fit, paths, archived };
}

// Stop each path at the operating limit. The band spans the original early
// and late scenarios and makes no claim of sensor-value calibration.
export function crossingPaths(start:number,base:number,limit:number,expected:number,early:number,late:number) {
  const band=early>start && early<=expected && expected<=late && late>early;
  const end=band?late:expected;
  const at=(x:number,bound:number)=>base+(limit-base)*Math.min(1,(x-start)/(bound-start));
  const xs=[...new Set([start,expected,...(band?[early,late]:[]),
    ...Array.from({length:32},(_,i)=>start+(i+1)*(end-start)/32)])].sort((a,b)=>a-b);
  const central=xs.filter(x=>x<=expected).map(x=>[x,at(x,expected)]);
  const envelope=band?xs.map(x=>{
    const a=at(x,early), b=at(x,late);
    return [x,Math.min(a,b),Math.abs(a-b)];
  }):[];
  return {central,envelope};
}

export function historyOptions(
  history: History,
  overview?: HistoryOverview,
  axisSeries = history.series,
  prediction?: ReturnType<typeof historyPrediction>,
): EChartsCoreOption {
  const labels = units(history);
  const instants = history.events.map((e) => time(e.at));
  for (const series of history.series) {
    const first = series.points.at(0),
      last = series.points.at(-1);
    if (first && last) instants.push(time(first.observed_at), time(last.observed_at));
  }
  if (prediction) instants.push(prediction.now);
  const start = Math.min(...instants),
    end = Math.max(...instants);
  const pad = start === end ? 1800000 : 0;
  const projecting = prediction?.future;
  const unitIndex = labels.indexOf(prediction?.signal.unit ?? '');
  const rangeFor = (unit: string) => limits(axisSeries.filter((s) => s.unit === unit),
    unit === prediction?.signal.unit ? prediction.threshold : overview?.threshold);
  const futureEnd = prediction && projecting
    ? prediction.origin + 1.08 * ((prediction.range ? prediction.late : prediction.expected) - prediction.origin) : end;
  const envelope=prediction?.paths?.envelope ?? [];
  return {
    useUTC: true,
    animation: false,
    color: overview ? ['#087653'] : colors,
    legend: {
      show: !overview,
      type: 'scroll',
      top: 3,
      left: 4,
      right: 4,
      selectedMode: false,
      textStyle: { color: '#132e40' },
    },
    tooltip: {
      trigger: 'axis', renderMode: 'richText', confine: true, axisPointer: { type: 'line' },
      ...(overview ? { backgroundColor: '#fff', borderColor: '#d8e2ec', textStyle: { color: '#193a32' } } : {}),
    },
    axisPointer: {
      link: [{ xAxisIndex: labels.map((_, i)=>i) }],
      label: { formatter: (p: { value: number }) => date.transform(new Date(p.value).toISOString()) },
    },
    grid: overview
      ? { top: 38, left: 46, right: 24, bottom: 38, show: true,
          backgroundColor: '#fff', borderColor: '#e0e7f0' }
      : [...labels.map((_, i) => ({ top: top + height * i, left: 62,
          right: projecting && i === unitIndex ? '42%' : 18, height: height - 61 })),
        ...(projecting ? [{ top: top + height * unitIndex, left: '58%', right: 18, height: height - 61 }] : [])],
    xAxis: [...labels.map((_, i) => ({
      type: 'time',
      gridIndex: i,
      min: start - pad,
      max: end + pad,
      axisLabel: { formatter: (v: number) => formatAxis.format(v), hideOverlap: true, color: '#486171' },
    })), ...(projecting ? [{ type: prediction.hoursOnly ? 'value' : 'time', gridIndex: labels.length, min: prediction.origin, max: futureEnd,
      axisPointer:{label:{formatter:(p:{value:number})=>prediction.hoursOnly ? Number(p.value.toFixed(1))+' h' : formatAxis.format(p.value)}},
      axisLabel: { formatter: (v: number) => prediction.hoursOnly ? v+' h' : formatAxis.format(v).split(',')[0], hideOverlap: true,
        color: '#875119', showMinLabel: false }, splitNumber: 2 }] : [])],
    yAxis: [...labels.map((unit, i) => ({
      type: 'value',
      gridIndex: i,
      name: unit,
      nameGap: 10,
      scale: true,
      splitNumber: 4,
      ...rangeFor(unit),
      ...(overview ? { splitLine: { lineStyle: { color: '#e0e7f0', type: 'dashed' } } } : {}),
      axisLabel: {
        color: '#486171', formatter: (v: number) => Number(v.toPrecision(5)),
        ...(overview ? { showMinLabel: false, showMaxLabel: false } : {}),
      },
    })), ...(projecting ? [{ type: 'value', gridIndex: labels.length, show: false, ...rangeFor(prediction.signal.unit) }] : [])],
    series: [...history.series.map((s, index) => {
      const idx = labels.indexOf(s.unit);
      const service = overview?.service;
      const serviceStart = service ? Math.max(start, time(service.start)) : start;
      const serviceEnd = service ? Math.min(end, time(service.end)) : start;
      const serviceBand = serviceEnd > serviceStart ? [[
        { name: 'Service', xAxis: serviceStart, itemStyle: { color: '#647b75', opacity: 0.11 },
          label: { show: true, color: '#415952', position: 'inside' } },
        { xAxis: serviceEnd },
      ]] : [];
      const events = history.events.map((event, i) => ({
        xAxis: time(event.at), name: overview ? words(event.kind) : String(i + 1),
      }));
      const latest = overview ? s.points.findLast((point) => point.value !== null) : undefined;
      return {
        id: s.id,
        name: s.name + ' (' + s.unit + ')',
        type: 'line',
        xAxisIndex: idx,
        yAxisIndex: idx,
        lineStyle: { type: 'solid', width: overview ? 2.6 : 2 },
        ...(prediction?.signal.id === s.id ? { itemStyle: { color: '#007d8a' } } : {}),
        showSymbol: s.points.length < (overview ? 64 : 100),
        ...(overview ? { symbol: 'circle', symbolSize: 4 } : {}),
        connectNulls: false,
        smooth: false,
        data: observed(s),
        markArea: {
          silent: true,
          itemStyle: { color: overview ? '#34a77a' : colors[index % colors.length], opacity: 0.09 },
          data: [...bands(s), ...serviceBand],
          label: { show: false },
        },
        ...(latest?.value != null ? {
          markPoint: {
            silent: true,
            symbol: 'circle',
            symbolSize: 9,
            itemStyle: { color: '#087653', borderColor: '#fff', borderWidth: 1.5 },
            label: {
              show: true, position: 'top', color: '#145440', fontWeight: 650,
              backgroundColor: '#fff', borderColor: '#d8e2ec', borderWidth: 1,
              borderRadius: 4, padding: [3, 5], formatter: Number(latest.value.toPrecision(4)).toString(),
            },
            data: [{ coord: [time(latest.observed_at), latest.value] }],
          },
        } : {}),
        markLine:
          history.series.find((channel) => channel.unit === s.unit) === s
            ? {
                silent: true,
                symbol: 'none',
                lineStyle: { color: '#8f4505', type: 'dashed' },
                label: { show: true, formatter: '{b}', position: 'insideEndTop' },
                data: overview?.threshold != null ? [...events, {
                  name: `Forecast limit · ${overview.threshold}`,
                  yAxis: overview.threshold,
                  lineStyle: { color: '#ad3d44' },
                  label: { position: 'insideStartTop', color: '#8b2937' },
                }] : prediction && idx === unitIndex ? [...events,
                  { name: 'Limit ' + prediction.threshold, yAxis: prediction.threshold,
                    lineStyle: { type: 'solid', color: '#b2384b', width: 1.5 },
                    label: { position: 'insideStartBottom', color: '#962b3d' } },
                  { name: prediction.archived ? 'As issued' : 'Now', xAxis: prediction.now, lineStyle: { color: '#334d65' },
                    label: { position: 'insideStartTop', color: '#334d65' } },
                ] : events,
              }
            : undefined,
      };
    }), ...(projecting ? [{
      type: 'line', name: !prediction.paths ? 'Expected crossing' : prediction.fit == null ? 'Projected path' : 'Statistical trend',
      itemStyle: {color: '#b95912'}, xAxisIndex: labels.length, yAxisIndex: labels.length,
      showSymbol: false, z:5, lineStyle: { color: '#b95912', type: 'dashed', width: 2.4 },
      tooltip:{valueFormatter:(v:number)=>Number.isFinite(v) ? Number(v.toFixed(3))+' '+prediction.signal.unit : '—'},
      data: prediction.paths?.central ?? [],
      markLine: { silent: true, symbol: 'none', label: { show: false }, data: [
        { yAxis: prediction.threshold, lineStyle: { type: 'solid', color: '#b2384b', width: 1.5 } },
        { xAxis: prediction.expected, lineStyle: { type: 'dashed', color: '#b95912', width: 2 } },
      ] },
      markArea: { silent: true, itemStyle: { color: '#ec9536', opacity: envelope.length ? .07 : .18 }, data: prediction.range
        ? [[{ xAxis: Math.max(prediction.origin, prediction.early) }, { xAxis: prediction.late }]] : [] },
    }] : []), ...(envelope.length ? [1,2].map(column=>({
      type:'line', stack:'crossingBounds', stackStrategy:'all', xAxisIndex:labels.length, yAxisIndex:labels.length,
      silent:true, showSymbol:false, tooltip:{show:false}, lineStyle:{opacity:0},
      areaStyle:column===2?{color:'#ee983e',opacity:.32}:undefined,
      data:envelope.map(p=>[p[0],p[column]]),
    })) : [])],
  };
}

@Component({
  selector: 'app-signal-history',
  imports: [BasisLabelComponent, DataTableComponent, NgTemplateOutlet, QuantityPipe, SiteDatePipe, TimePairComponent],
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
      .reading-pages,
      .page-buttons {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.55rem;
      }
      .reading-pages {
        justify-content: space-between;
        margin: 0.75rem 0;
        padding: 0.55rem 0.75rem;
        border: 1px solid var(--line);
        border-radius: 0.65rem;
        background: #f6f9fb;
      }
      .reading-pages p {
        margin: 0;
      }
      .reading-pages small {
        display: block;
      }
    `,
  ],
  template: `
    @if (!overview()) {
      <div class="line">
        <h3>Signal history</h3>
        <app-basis-label basis="recorded" />
      </div>
    }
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
    @if (hasMeasurements() && !overview()) {
      <p>
        Shading shows the expected range. Breaks in a line mean readings are missing.
      </p>
    } @else if (!hasMeasurements()) {
      <p role="status">{{ paginateTrend() && pages() > 1 ? 'No measured values on this page.' : 'No measured values in this period.' }}</p>
    }
    @if (paginateTrend()) {
      <ng-container [ngTemplateOutlet]="pager" />
    }
    @if (projection(); as p) {
      <p class="notice">
        <strong>{{ words(p.signal.name) }} limit · {{ p.threshold }} {{ p.signal.unit }}</strong>
        @if (p.future) {
          · <app-basis-label basis="projected">Expected crossing {{ p.hoursOnly ? +p.expected.toFixed(1)+' operating hours' : (prediction()?.expected_date | siteDate) }}</app-basis-label>
          @if (p.range) { · Range {{ p.hoursOnly ? +p.early.toFixed(1)+'–'+ (+p.late.toFixed(1))+' h' : (prediction()?.early_date | siteDate)+' – '+ (prediction()?.late_date | siteDate) }} }
          <br />The time scale changes at {{ archived() ? 'the archived assessment' : 'Now' }}.
          @if (p.paths) {
            {{ p.fit != null ? 'The dashed path uses the recorded statistical trend.' : 'The dashed path assumes steady change from the last comparable reading to the predicted limit.' }}
            @if (p.paths.envelope.length) { Orange shading spans early and late scenarios. }
          } @else { Only crossing times are available. }
        } @else if (prediction()?.observed_limit) { · Limit reached }
        @else { · No future crossing date available }
      </p>
    }
    <div class="plot" #plot aria-hidden="true" [style.height.px]="chartHeight()"></div>
    @if (chartData().events.length && !overview()) {
      <h3>Events</h3>
      <p>Select a marker to inspect one hour either side.</p>
      <ol class="event-list">
        @for (event of chartData().events; track $index) {
          <li>
            <button type="button" (click)="inspect.emit(event.at)">
              {{ words(event.kind) }} · {{ event.label }} · <time [attr.datetime]="event.at">{{ event.at | siteDate }}</time>
            </button>
          </li>
        }
      </ol>
    }
    @if (rows().length && !overview()) {
      @if (!paginateTrend()) {
        <ng-container [ngTemplateOutlet]="pager" />
      }
      <app-data-table label="Signal readings">
        <table class="pm-table">
          <caption>
            Observed values and gaps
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
    }
    <ng-template #pager>
      @if (!overview() && pages() > 1) {
        <div class="reading-pages" role="group" aria-label="Reading pages">
          <p aria-live="polite" aria-atomic="true">
            <strong>Page {{ current() + 1 }} of {{ pages() }}</strong>
            <small>Readings {{ firstIndex() + 1 }}–{{ firstIndex() + visible().length }} of {{ rows().length }} · Newest first</small>
          </p>
          <div class="page-buttons">
            <button type="button" (click)="turnPage(-1)" [disabled]="current() === 0">
              Previous readings
            </button>
            <button type="button" (click)="turnPage(1)" [disabled]="current() + 1 >= pages()">
              Next readings
            </button>
          </div>
        </div>
      }
    </ng-template>
  `,
})
export class SignalHistoryChartComponent {
  readonly data = input.required<History>();
  readonly overview = input<HistoryOverview>();
  readonly prediction = input<Forecast>();
  readonly clock = input<string | null>();
  readonly methodEvidence = input<Record<string, unknown>>();
  readonly archived = input(false);
  readonly projection = computed(() => historyPrediction(this.chartData(), this.prediction(), this.clock(), this.methodEvidence(),this.archived()));
  readonly paginateTrend = input(false);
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
  private readonly pageBySignal = signal<Record<string, number>>({});
  private readonly pageKey = computed(() => (this.data().series.length === 1 ? this.data().series[0].id : ''));
  readonly pages = computed(() => Math.ceil(this.rows().length / pageSize));
  readonly current = computed(() => Math.max(0, Math.min(this.pageBySignal()[this.pageKey()] ?? 0, this.pages() - 1)));
  readonly firstIndex = computed(() => this.current() * pageSize);
  readonly visible = computed(() => this.rows().slice(this.firstIndex(), this.firstIndex() + pageSize));
  readonly chartData = computed(() => {
    const history = this.data();
    if (!this.paginateTrend() || history.series.length !== 1 || this.pages() <= 1) return history;

    const points = this.visible().map(({ point }) => point).reverse();
    const start = time(points[0].observed_at);
    const end = time(points[points.length - 1].observed_at);
    return {
      ...history,
      series: [{ ...history.series[0], points }],
      events: history.events.filter((event) => {
        const at = time(event.at);
        return at >= start && at <= end;
      }),
    };
  });
  readonly hasMeasurements = computed(() =>
    this.chartData().series.some((series) => series.points.some((point) => point.value !== null)),
  );
  readonly chartHeight = computed(() =>
    this.hasMeasurements() ? (this.overview() ? 252 : units(this.chartData()).length * height + top) : 0,
  );
  readonly reduced = computed(() =>
    this.data()
      .series.filter((s) => s.reduced)
      .map((s) => s.name),
  );
  turnPage(direction: -1 | 1) {
    const page = this.current() + direction;
    if (page < 0 || page >= this.pages()) return;
    this.pageBySignal.update((pages) => ({ ...pages, [this.pageKey()]: page }));
  }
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
      if (this.hasMeasurements()) {
        chart.setOption({
          ...historyOptions(this.chartData(), this.overview(), this.data().series, this.projection()),
          textStyle: { fontFamily: getComputedStyle(this.plot().nativeElement).fontFamily },
        }, { notMerge: true });
      }
      else chart.clear();
    });
  }
}
