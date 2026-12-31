import {
  afterNextRender,
  Component,
  computed,
  DestroyRef,
  effect,
  ElementRef,
  inject,
  input,
  signal,
  viewChild,
} from '@angular/core';
import { DecimalPipe, TitleCasePipe } from '@angular/common';
import { LineChart } from 'echarts/charts';
import {
  AxisPointerComponent,
  GridComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  TooltipComponent,
} from 'echarts/components';
import { init, use, type ECharts, type EChartsCoreOption } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import type { Types } from '../core/session';

use([
  LineChart, AxisPointerComponent, GridComponent, MarkAreaComponent,
  MarkLineComponent, MarkPointComponent, TooltipComponent, CanvasRenderer,
]);

export interface LiveTrendPoint {
  hour: number;
  value: number;
  range?: [number, number];
}

interface LiveTrend {
  hour: number;
  span: number;
  points: (LiveTrendPoint | null)[];
  signal: Types['LiveSignal'] | null;
}

const formatValue = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 });
const ageLabel = (age: number) => age === 0 ? 'Now' : `${age} h ago`;

function axisBounds({ signal, points }: LiveTrend) {
  const values = points.flatMap(point => point ? [point.value] : []);
  if (signal) values.push(signal.low, signal.high, signal.limit);
  const low = signal ? Math.min(...values) : 0;
  const high = Math.max(...values);
  const padding = Math.max((high - low) * 0.08, 0.05);
  const target = (high - low + 2 * padding) / 4;
  const magnitude = 10 ** Math.floor(Math.log10(target));
  const interval = magnitude * ([1, 2, 2.5, 5, 10].find(step => step >= target / magnitude) ?? 10);
  return {
    min: signal ? Math.floor((low - padding) / interval) * interval : 0,
    max: Math.ceil((high + padding) / interval) * interval,
    interval,
  };
}

function timeLabel(point: LiveTrendPoint, data: LiveTrend) {
  const age = data.hour - point.hour;
  return age ? ageLabel(age) : 'Current operating hour';
}

function pointLabel(point: LiveTrendPoint, data: LiveTrend) {
  const value = `${formatValue.format(point.value)} ${data.signal?.unit ?? 'h'}`;
  if (!point.range) return value;
  return `${value}\nEstimated range ${point.range.map(bound => formatValue.format(bound)).join('–')} h`;
}

@Component({
  selector: 'app-live-trend',
  imports: [DecimalPipe, TitleCasePipe],
  templateUrl: './live-trend.html',
  styleUrl: './live-trend.css',
})
export class LiveTrendComponent {
  readonly data = input.required<LiveTrend>();
  private readonly target = viewChild.required<ElementRef<HTMLElement>>('plot');
  private readonly chart = signal<ECharts | null>(null);
  private inspectedHour: number | null = null;
  protected readonly announcement = signal('');
  protected readonly latest = computed(() => this.data().points.findLast(point => point !== null)!);
  protected readonly change = computed(() => {
    const first = this.data().points.find(point => point !== null)!;
    return first === this.latest() ? null : Number((this.latest().value - first.value).toFixed(2));
  });
  protected readonly condition = computed(() => {
    const signal = this.data().signal;
    if (!signal) return 'estimate';
    const value = this.latest().value;
    if (signal.limit < signal.low ? value <= signal.limit : value >= signal.limit) return 'limit';
    return value < signal.low || value > signal.high ? 'outside' : 'normal';
  });

  constructor() {
    const owner = inject(DestroyRef);
    afterNextRender(() => {
      const plot = this.target().nativeElement;
      const resize = new ResizeObserver(() => {
        if (!plot.clientWidth || !plot.clientHeight) return;
        const chart = this.chart();
        if (chart) chart.resize();
        else this.chart.set(init(plot));
      });
      resize.observe(plot);
      owner.onDestroy(() => {
        resize.disconnect();
        this.chart()?.dispose();
      });
    });
    effect(() => {
      const chart = this.chart();
      const data = this.data();
      if (!chart) return;
      chart.setOption(this.options(data), { notMerge: true });
      if (this.inspectedHour !== null) {
        const index = data.points.findIndex(point => point?.hour === this.inspectedHour);
        if (index >= 0) chart.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex: index });
        else this.clearInspection();
      }
    });
  }

  protected inspect(event: KeyboardEvent) {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight' && event.key !== 'Escape') return;
    if (event.key === 'Escape') {
      this.clearInspection();
      return;
    }
    event.preventDefault();
    const data = this.data();
    const direction = event.key === 'ArrowLeft' ? -1 : 1;
    const current = data.points.findIndex(point => point?.hour === this.inspectedHour);
    let index = current < 0 ? data.points.length - 1 : current + direction;
    while (index >= 0 && index < data.points.length) {
      const point = data.points[index];
      if (point) {
        this.inspectedHour = point.hour;
        this.announcement.set(`${timeLabel(point, data)}. ${pointLabel(point, data)}`);
        this.chart()?.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex: index });
        return;
      }
      index += current < 0 ? -1 : direction;
    }
  }

  protected clearInspection() {
    this.inspectedHour = null;
    this.announcement.set('');
    this.chart()?.dispatchAction({ type: 'hideTip' });
    this.chart()?.dispatchAction({ type: 'updateAxisPointer', currTrigger: 'leave' });
  }

  private options(data: LiveTrend): EChartsCoreOption {
    const { signal, points, hour, span } = data;
    const latest = this.latest();
    const bounds = axisBounds(data);
    const ink = signal ? '#087e88' : '#485ab0';
    const wash = signal ? '#18a2a535' : '#7286db38';
    const colorLatest = this.condition() === 'limit' ? '#a0332e'
      : this.condition() === 'outside' ? '#9b570d' : ink;
    const dots = points.flatMap((point, i) => {
      if (!point) return [];
      const coord = [point.hour - hour, point.value];
      if (point === latest) {
        return [{
          coord,
          symbolSize: 12,
          itemStyle: { color: colorLatest, borderColor: '#fff', borderWidth: 2, shadowBlur: 7, shadowColor: colorLatest + '65' },
        }];
      }
      return points[i - 1] || points[i + 1] ? [] : [{ coord, symbolSize: 6 }];
    });
    return {
      animation: false,
      color: [ink],
      textStyle: { fontFamily: getComputedStyle(this.target().nativeElement).fontFamily, color: '#46617b' },
      grid: { top: 18, right: 18, bottom: 30, left: 49 },
      tooltip: {
        trigger: 'axis', triggerOn: 'mousemove|click', renderMode: 'richText', confine: true,
        backgroundColor: '#12283d', borderWidth: 0, textStyle: { color: '#f1f7ff', fontSize: 12 },
        axisPointer: { type: 'line', lineStyle: { color: '#7189a0', type: 'dashed' } },
        formatter: ([item]: { dataIndex: number }[]) => {
          const point = points[item?.dataIndex];
          return point ? `${timeLabel(point, data)}\n${pointLabel(point, data)}` : '';
        },
      },
      xAxis: {
        type: 'value', min: -span, max: 0, interval: span / 4,
        axisLabel: { formatter: (value: number) => ageLabel(-value), hideOverlap: true, showMaxLabel: true },
        axisLine: { onZero: false, lineStyle: { color: '#c9d8e6' } },
        axisTick: { show: false },
        splitLine: { show: true, lineStyle: { color: '#e4edf5', type: 'dashed' } },
      },
      yAxis: {
        type: 'value', ...bounds,
        axisLabel: { formatter: (value: number) => formatValue.format(value), hideOverlap: true },
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { lineStyle: { color: '#dce8f2' } },
      },
      series: [{
        type: 'line', showSymbol: false, connectNulls: false,
        data: points.map((point, i) => [1 - span + i, point?.value ?? null]),
        lineStyle: { width: 2.5, cap: 'round', join: 'round' },
        areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [
          { offset: 0, color: wash }, { offset: 1, color: ink + '04' },
        ] } },
        markArea: signal ? {
          silent: true, itemStyle: { color: '#a6e2cf70' },
          data: [[{ yAxis: signal.low }, { yAxis: signal.high }]],
        } : undefined,
        markLine: signal ? {
          silent: true, symbol: 'none', label: { show: false },
          lineStyle: { color: '#b94137', width: 1.5, type: 'dashed' },
          data: [{ yAxis: signal.limit }],
        } : undefined,
        markPoint: { silent: true, symbol: 'circle', label: { show: false }, data: dots },
      }],
    };
  }
}
