import { ChangeDetectionStrategy, Component, ElementRef, effect, input, viewChild } from '@angular/core';
import type { Types } from '../core/session';
import { drawMachine } from './model-wireframes';

type Point = Types['HistoryPoint'];
type CanvasDraw = (ctx: CanvasRenderingContext2D, width: number, height: number, time: number) => void;

function paint(canvas: HTMLCanvasElement, draw: CanvasDraw, active = false) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let frame = 0;
  let width = 0;
  let height = 0;

  const render = (time: number) => {
    if (!width || !height) return;
    ctx.clearRect(0, 0, width, height);
    draw(ctx, width, height, motion.matches ? 0 : time);
    if (active && !motion.matches) frame = window.requestAnimationFrame(render);
  };
  const resize = () => {
    window.cancelAnimationFrame(frame);
    width = canvas.clientWidth;
    height = canvas.clientHeight;
    const density = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * density);
    canvas.height = Math.round(height * density);
    ctx.setTransform(density, 0, 0, density, 0, 0);
    render(0);
  };
  const observer = new ResizeObserver(resize);
  observer.observe(canvas);
  motion.addEventListener('change', resize);
  return () => {
    window.cancelAnimationFrame(frame);
    observer.disconnect();
    motion.removeEventListener('change', resize);
  };
}

@Component({
  selector: 'app-model-scene',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: '<canvas #surface aria-hidden="true"></canvas>',
  styles:
    'canvas { display: block; width: 100%; height: auto; aspect-ratio: 50 / 11; max-height: 13.85rem; }',
})
export class ModelSceneComponent {
  private readonly surface = viewChild<ElementRef<HTMLCanvasElement>>('surface');
  readonly domain = input.required<Parameters<typeof drawMachine>[3]>();
  readonly part = input.required<string>();
  readonly tone = input.required<string>();
  readonly active = input.required<boolean>();
  readonly turning = input.required<boolean>();

  constructor() {
    effect((cleanup) => {
      const surface = this.surface()?.nativeElement;
      if (!surface) return;
      const domain = this.domain();
      const part = this.part();
      const tone = this.tone();
      const active = this.active();
      const turning = this.turning();
      const stop = paint(
        surface,
        (ctx, w, h, time) => drawMachine(ctx, w, h, domain, part, tone, time, active, turning),
        active,
      );
      if (stop) cleanup(stop);
    });
  }
}

function drawTrace(ctx: CanvasRenderingContext2D, width: number, height: number, points: Point[]) {
  const rows = points
    .map((point) => ({ ...point, time: Date.parse(point.observed_at) }))
    .filter(({ time }) => Number.isFinite(time))
    .sort((a, b) => a.time - b.time);
  const values = rows.flatMap(({ value }) => (value == null ? [] : [value]));
  if (!values.length) return;
  const inset = 5;
  const low = Math.min(...values);
  const high = Math.max(...values);
  const start = rows[0].time;
  const end = rows[rows.length - 1].time;
  const x = (at: number) =>
    inset + (end === start ? 0.5 : (at - start) / (end - start)) * (width - inset * 2);
  const y = (value: number) =>
    high === low ? height / 2 : height - 11 - ((value - low) / (high - low)) * (height - 22);
  const outside = (point: Point) =>
    point.value != null &&
    ((point.expected_low != null && point.value < point.expected_low) ||
      (point.expected_high != null && point.value > point.expected_high));

  ctx.strokeStyle = '#d2dce8';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(inset, 4);
  ctx.lineTo(inset, height - 3);
  ctx.lineTo(width - inset, height - 3);
  ctx.stroke();

  let previous: { x: number; y: number; outside: boolean } | undefined;
  for (const row of rows) {
    if (row.value === null) {
      previous = undefined;
      continue;
    }
    const next = { x: x(row.time), y: y(row.value), outside: outside(row) };
    if (previous) {
      ctx.beginPath();
      ctx.moveTo(previous.x, previous.y);
      ctx.lineTo(next.x, next.y);
      ctx.strokeStyle = next.outside || previous.outside ? '#ac5b00' : '#007752';
      ctx.lineWidth = 1.7;
      ctx.stroke();
    }
    ctx.beginPath();
    ctx.arc(next.x, next.y, next.outside ? 2.6 : 1.9, 0, Math.PI * 2);
    ctx.fillStyle = next.outside ? '#ac5b00' : '#007752';
    ctx.fill();
    previous = next;
  }
}

@Component({
  selector: 'app-model-trace',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: '<canvas #surface aria-hidden="true"></canvas>',
  styles: 'canvas { display: block; width: 100%; height: 3.9rem; }',
})
export class ModelTraceComponent {
  private readonly surface = viewChild<ElementRef<HTMLCanvasElement>>('surface');
  readonly points = input.required<Point[]>();

  constructor() {
    effect((cleanup) => {
      const surface = this.surface()?.nativeElement;
      const points = this.points();
      if (!surface) return;
      const stop = paint(surface, (ctx, w, h) => drawTrace(ctx, w, h, points));
      if (stop) cleanup(stop);
    });
  }
}
