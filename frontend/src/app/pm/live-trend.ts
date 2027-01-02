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
  untracked,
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
  VisualMapPiecewiseComponent,
} from 'echarts/components';
import { init, use, type ECharts, type EChartsCoreOption } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import type { Types } from '../core/session';
import { SITE_ZONE } from '../shared/display';

use([
  LineChart, AxisPointerComponent, GridComponent, MarkAreaComponent,
  MarkLineComponent, MarkPointComponent, TooltipComponent, VisualMapPiecewiseComponent, CanvasRenderer,
]);

export interface LiveTrendSample {
  hour: number;
  value: number | null;
  range?: [number, number];
}

type LiveTrendPoint = LiveTrendSample & { value: number };

interface LiveTrend {
  key: string;
  hour: number;
  received: string;
  span: number;
  samples: LiveTrendSample[];
  signal: Types['LiveSignal'] | null;
}

const formatValue = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 });
const packetClock = new Intl.DateTimeFormat('en-GB', {
  timeZone: SITE_ZONE, hour: '2-digit', minute: '2-digit', second: '2-digit',
});
const hasValue = (sample: LiveTrendSample): sample is LiveTrendPoint => sample.value !== null;

function axisBounds(values: number[], startAtZero: boolean) {
  const low = startAtZero ? 0 : Math.min(...values);
  const high = Math.max(...values);
  const padding = Math.max((high - low) * 0.07, 0.05);
  const target = (high - low + 2 * padding) / 5;
  const magnitude = 10 ** Math.floor(Math.log10(target));
  const interval = magnitude * ([1, 2, 2.5, 5, 10].find(step => step >= target / magnitude) ?? 10);
  return {
    min: startAtZero ? 0 : Math.floor((low - padding) / interval) * interval,
    max: Math.ceil((high + padding) / interval) * interval,
    interval,
  };
}

export function readingCondition(signal: Types['LiveSignal'], value: number) {
  if (signal.limit < signal.low ? value <= signal.limit : value >= signal.limit) return 'limit';
  return value < signal.low || value > signal.high ? 'outside' : 'normal';
}

export const conditionLabels = {
  normal: 'Within normal range', outside: 'Outside normal range', limit: 'Limit reached',
};
const readingColors = { normal: '#087f74', outside: '#a96008', limit: '#aa3933' };

function readingColorsByValue({ low, high, limit }: Types['LiveSignal']) {
  const lowerLimit = limit < low;
  const { normal, outside, limit: critical } = readingColors;
  return [
    ...(lowerLimit ? [{ lte: limit, color: critical }, { gt: limit, lt: low, color: outside }]
      : [{ lt: low, color: outside }]),
    { gte: low, lte: high, color: normal },
    ...(lowerLimit ? [{ gt: high, color: outside }]
      : [{ gt: high, lt: limit, color: outside }, { gte: limit, color: critical }]),
  ];
}

function timeLabel(hour: number, data: LiveTrend) {
  if (hour !== data.hour) return `${formatValue.format(data.hour - hour)} operating h earlier`;
  const received = Date.parse(data.received);
  return Number.isFinite(received) ? `${packetClock.format(received)} IST` : 'Latest packet';
}

function pointLabel(point: LiveTrendPoint, data: LiveTrend) {
  const value = `${formatValue.format(point.value)} ${data.signal?.unit ?? 'h'}`;
  if (data.signal) return `${value}\n${conditionLabels[readingCondition(data.signal, point.value)]}`;
  if (!point.range) return value;
  const range = point.range.map(bound => formatValue.format(bound)).join('–');
  return `${value}\nEstimated range ${range} h`;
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
  private readonly reducedMotion = signal(false);
  private readonly plotWidth = signal(0);
  private displayed: LiveTrend | null = null;
  private readonly inspectedHour = signal<number | null>(null);
  private readonly pointerOffset = signal<number | null>(null);
  protected readonly fullScale = signal(false);
  protected readonly announcement = signal('');
  private readonly points = computed(() => this.data().samples.filter(hasValue));
  protected readonly latest = computed(() => this.points().at(-1)!);
  protected readonly pinned = computed(() => this.inspectedHour() !== null);
  private readonly sampleIndex = computed(() => {
    const points = this.points();
    const selected = points.findIndex(point => point.hour === this.inspectedHour());
    return selected >= 0 ? selected : points.length - 1;
  });
  protected readonly canStepBack = computed(() => this.sampleIndex() > 0);
  protected readonly canStepForward = computed(() => this.sampleIndex() < this.points().length - 1);
  protected readonly windowSummary = computed(() => {
    const signal = this.data().signal;
    const points = this.points();
    const readings = points.map(point => point.value);
    const conditions = signal ? readings.map(value => readingCondition(signal, value)) : [];
    return {
      total: points.length, min: Math.min(...readings), max: Math.max(...readings),
      outside: conditions.filter(condition => condition !== 'normal').length,
      atLimit: conditions.filter(condition => condition === 'limit').length,
    };
  });
  protected readonly hasRanges = computed(() => this.data().samples.some(point => point.range && hasValue(point)));
  protected readonly change = computed(() => {
    const first = this.data().samples.find(hasValue)!;
    return first === this.latest() ? null : Number((this.latest().value - first.value).toFixed(2));
  });
  protected readonly condition = computed(() => {
    const signal = this.data().signal;
    return signal ? readingCondition(signal, this.latest().value) : 'estimate';
  });
  protected readonly statusLabel = computed(() => {
    const condition = this.condition();
    return condition === 'estimate' ? '' : conditionLabels[condition];
  });
  protected readonly plotReading = computed(() => {
    const data = this.data();
    const offset = this.pointerOffset();
    const hour = this.inspectedHour() ?? (offset === null ? null : data.hour + offset);
    const point = hour === null ? this.latest() : data.samples.find(sample => sample.hour === hour);
    const value = point?.value ?? null;
    const condition = value !== null && data.signal ? readingCondition(data.signal, value) : null;
    return {
      title: hour === null ? (data.signal ? 'Latest plotted reading' : 'Latest estimate') :
        (data.signal ? 'Selected reading' : 'Selected estimate'),
      time: timeLabel(hour ?? this.latest().hour, data),
      value,
      condition,
      status: condition ? conditionLabels[condition] : value === null ? 'No sample at this hour' : '',
      range: point?.range,
    };
  });
  private readonly bounds = computed(() => {
    const { signal, samples } = this.data();
    const points = samples.filter(hasValue);
    if (!signal) return axisBounds(points.flatMap(point => [point.value, ...(point.range ?? [])]), true);
    const values = [signal.low, signal.high, ...points.map(point => point.value)];
    if (this.fullScale()) values.push(signal.limit);
    return axisBounds(values, false);
  });
  protected readonly limitPosition = computed(() => {
    const signal = this.data().signal;
    if (!signal) return '';
    const { min, max } = this.bounds();
    if (signal.limit > max) return 'Limit above chart';
    if (signal.limit < min) return 'Limit below chart';
    return '';
  });

  constructor() {
    const owner = inject(DestroyRef);
    afterNextRender(() => {
      const plot = this.target().nativeElement;
      const preference = matchMedia('(prefers-reduced-motion: reduce)');
      const updateMotion = () => this.reducedMotion.set(preference.matches);
      updateMotion();
      preference.addEventListener('change', updateMotion);
      const resize = new ResizeObserver(() => {
        const width = plot.clientWidth;
        if (!width || !plot.clientHeight) return;
        this.plotWidth.set(width);
        const chart = this.chart();
        if (chart) chart.resize();
        else {
          const instance = init(plot);
          instance.on('updateAxisPointer', (event: unknown) => {
            if (this.inspectedHour() !== null) return;
            const payload = event as { axesInfo?: { axisDim: string; value: number }[] };
            const offset = payload.axesInfo?.find(axis => axis.axisDim === 'x')?.value;
            this.pointerOffset.set(offset === undefined ? null : Math.round(offset));
          });
          this.chart.set(instance);
        }
      });
      resize.observe(plot);
      owner.onDestroy(() => {
        preference.removeEventListener('change', updateMotion);
        resize.disconnect();
        this.chart()?.dispose();
      });
    });
    effect(() => {
      const chart = this.chart();
      const data = this.data();
      if (!chart) return;
      const previous = this.displayed;
      // Start fresh for a different series. The rolling window can update in place.
      const reset = previous?.key !== data.key || previous.hour > data.hour;
      if (reset) this.clearInspection();
      this.displayed = data;
      chart.setOption(this.options(data), { notMerge: reset, replaceMerge: ['series'] });
      const inspectedHour = untracked(this.inspectedHour);
      if (inspectedHour !== null) {
        const index = data.samples.findIndex(point => point.hour === inspectedHour && hasValue(point));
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
    this.step(event.key === 'ArrowLeft' ? -1 : 1);
  }

  protected step(direction: -1 | 1) {
    const data = this.data();
    const point = this.points()[this.sampleIndex() + direction];
    if (!point) return;
    this.inspectedHour.set(point.hour);
    this.clearPointer();
    this.announcement.set(`${timeLabel(point.hour, data)}. ${pointLabel(point, data)}`);
    const dataIndex = data.samples.indexOf(point);
    this.chart()?.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex });
  }

  protected clearInspection() {
    this.inspectedHour.set(null);
    this.clearPointer();
    this.announcement.set('');
    this.chart()?.dispatchAction({ type: 'hideTip' });
    this.chart()?.dispatchAction({ type: 'updateAxisPointer', currTrigger: 'leave' });
  }

  protected clearPointer() {
    this.pointerOffset.set(null);
  }

  private options(data: LiveTrend): EChartsCoreOption {
    const { signal, samples, hour, span } = data;
    const latest = this.latest();
    const bounds = this.bounds();
    const ink = signal ? '#007c78' : '#4c56b1';
    const motion = !this.reducedMotion();
    const colorLatest = signal ? readingColors[readingCondition(signal, latest.value)] : ink;
    const latestCoord = [latest.hour - hour, latest.value];
    const labelled = !!signal && this.plotWidth() >= 520;
    const right = labelled ? 96 : 24;
    const isolated = samples.flatMap((point, i) =>
      signal && hasValue(point) && point !== latest &&
      samples[i - 1]?.value == null && samples[i + 1]?.value == null
        ? [{
          name: String(point.hour), coord: [point.hour - hour, point.value], symbolSize: 7,
          itemStyle: { color: readingColors[readingCondition(signal, point.value)] },
        }]
        : [],
    );
    const referenceLines = signal ? (this.limitPosition() ? [] : [{
      yAxis: signal.limit,
      name: `Limit ${formatValue.format(signal.limit)}`,
      lineStyle: { color: '#aa3933', width: 1.5, type: [5, 4], opacity: 1 },
      label: {
        show: labelled, formatter: '{b}', position: 'end', distance: 9,
        fontSize: 11, fontWeight: 700, color: '#973c30',
        backgroundColor: '#fff1ec', padding: [4, 5], borderRadius: 5,
      },
    }]) : samples.flatMap((point, i) => {
      if (!hasValue(point) || !point.range || (point !== latest &&
        (samples[i - 1]?.range || samples[i + 1]?.range))) return [];
      const x = point.hour - hour;
      return [[
        { name: String(point.hour), coord: [x, point.range[0]] },
        { coord: [x, point.range[1]] },
      ]];
    });
    return {
      animation: motion,
      animationDuration: 440,
      animationDurationUpdate: 360,
      animationEasing: 'cubicOut',
      animationEasingUpdate: 'cubicOut',
      color: [ink],
      textStyle: {
        fontFamily: getComputedStyle(this.target().nativeElement).fontFamily,
        color: '#46617b',
      },
      grid: { top: 15, right, bottom: 34, left: 48 },
      visualMap: signal ? {
        type: 'piecewise', show: false, seriesIndex: 0, dimension: 1,
        pieces: readingColorsByValue(signal),
      } : undefined,
      tooltip: {
        trigger: 'axis',
        triggerOn: 'mousemove|click',
        showContent: !signal,
        renderMode: 'richText',
        confine: true,
        backgroundColor: '#152c40',
        borderColor: '#29455a',
        borderWidth: 1,
        borderRadius: 7,
        padding: [6, 11],
        shadowBlur: 10,
        shadowColor: '#18314826',
        shadowOffsetY: 3,
        textStyle: { color: '#f3f9fc' },
        axisPointer: {
          type: 'line', snap: true,
          lineStyle: { color: '#78909a', width: 1, type: [4, 3] },
        },
        formatter: ([item]: { dataIndex: number }[]) => {
          const point = samples[item?.dataIndex];
          return point && hasValue(point) ? `${timeLabel(point.hour, data)}\n${pointLabel(point, data)}` : '';
        },
      },
      xAxis: {
        type: 'value', min: -span, max: 0, interval: span / 4,
        axisLabel: {
          formatter: (value: number) => value === 0 ? '{current|Latest}' : `${value} h`,
          rich: { current: { color: ink, fontSize: 11, fontWeight: 700 } },
          hideOverlap: true, showMaxLabel: true, fontSize: 11, margin: 11,
        },
        axisLine: { onZero: false, lineStyle: { color: '#c7d6dd' } },
        axisTick: { show: false },
        splitLine: { show: false },
      },
      yAxis: {
        type: 'value', ...bounds,
        axisLabel: {
          formatter: (value: number) => formatValue.format(value),
          hideOverlap: true, fontSize: 11, margin: 9,
        },
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { lineStyle: { color: '#e3edf0' } },
      },
      series: [{
        id: 'trend', type: 'line', connectNulls: false,
        showSymbol: !signal, symbol: 'circle', symbolSize: signal ? 7 : 5, z: 4,
        // Each sample keeps its identity as its relative position moves to the left.
        data: samples.map(point => ({ id: String(point.hour), value: [point.hour - hour, point.value] })),
        lineStyle: { width: signal ? 3.4 : 2.5, cap: 'round', join: 'round' },
        markArea: signal ? {
          silent: true,
          data: this.readingZones(signal, latest.hour - hour, labelled, right),
        } : undefined,
        markLine: {
          silent: true, symbol: 'none', label: { show: false },
          lineStyle: { color: '#7583c9', width: 2, cap: 'round', opacity: 0.8 },
          data: referenceLines,
        },
        markPoint: {
          silent: true, symbol: 'circle', label: { show: false },
          data: [
            ...isolated,
            {
              name: `latest-halo-${latest.hour}`, coord: latestCoord, symbolSize: 22,
              itemStyle: { color: colorLatest + '22' },
            },
            {
              name: 'latest', coord: latestCoord, symbolSize: 12,
              itemStyle: { color: colorLatest, borderColor: '#fff', borderWidth: 2 },
            },
          ],
        },
      }, ...(!signal && this.hasRanges() ? ['range-floor', 'range-width'].map((id, i) => ({
        id, type: 'line', stack: 'estimate-range', stackStrategy: 'all', z: 1,
        silent: true, showSymbol: false, connectNulls: false, lineStyle: { opacity: 0 },
        tooltip: { show: false },
        areaStyle: i === 1 ? { color: '#c8d1fa', opacity: 0.58 } : undefined,
        data: samples.map(point => ({
          id: String(point.hour),
          value: [point.hour - hour, hasValue(point) && point.range
            ? (i === 0 ? point.range[0] : point.range[1] - point.range[0]) : null],
        })),
      })) : [])],
    };
  }

  private readingZones(signal: Types['LiveSignal'], latestOffset: number, labelled: boolean, right: number) {
    const { min, max } = this.bounds();
    const lower = signal.limit < signal.low;
    const normal = [{
      name: 'Normal range', yAxis: signal.low,
      itemStyle: { color: '#dff2e9', borderColor: '#c0e3d4', borderWidth: 1 },
      label: { show: labelled, position: 'right', distance: 9, fontSize: 11, color: '#28674e' },
    }, { yAxis: signal.high }];
    const drift = [{
      yAxis: lower ? Math.max(min, signal.limit) : signal.high,
      itemStyle: { color: '#ffeed266' }, label: { show: false },
    }, { yAxis: lower ? signal.low : Math.min(max, signal.limit) }];
    const critical = this.limitPosition() ? [] : [[{
      yAxis: lower ? min : signal.limit,
      itemStyle: { color: '#ffe9e573' }, label: { show: false },
    }, { yAxis: lower ? signal.limit : max }]];
    const gapWidth = -latestOffset * (this.plotWidth() - right - 48) / this.data().span;
    const gap = latestOffset === 0 ? [] : [[{
      name: 'No readings', xAxis: latestOffset,
      itemStyle: { color: '#eef3f5e8' },
      label: { show: gapWidth >= 77, position: 'insideTop', distance: 8, fontSize: 11, color: '#526c7b' },
    }, { xAxis: 0 }]];
    return [normal, drift, ...critical, ...gap];
  }
}
