import { Component, ElementRef, computed, effect, input, output, signal, viewChild } from '@angular/core';
import { GlyphComponent } from '../core/login-machine';
import { ModelSceneComponent } from './model-visualization-scene';
import { equipmentDomain } from './equipment-domains';
import { equipmentModel } from './equipment-models';
import { partCondition, type ModelPart, type PartReading } from './equipment-parts';
import { DecimalPipe } from '@angular/common';
import { MatSelectModule } from '@angular/material/select';
import type { ComponentView } from './assets';
import type { mechanism } from './playback-mechanism';

@Component({
  selector: 'app-playback-viewer',
  imports: [GlyphComponent, ModelSceneComponent, DecimalPipe, MatSelectModule],
  template: `
    <div class="viewport">
    <div class="scene-top">
      <span class="condition" [attr.data-tone]="tone()"><i></i>{{ status() }}</span>
      <span>{{ fallback() ? 'Schematic' : '3D illustration' }}</span>
    </div>
    @if (fallback()) {
      <app-model-scene [domain]="domain(part().domain)?.code ?? 'factory'" [part]="part().name"
        [tone]="tone()" [active]="turning()" [turning]="turning()" />
    } @else {
      <canvas #surface tabindex="0" [attr.data-model]="profile()" role="button"
        [attr.aria-label]="part().name + ' illustration. Drag or use the arrow keys to rotate. Select a part or press Enter to inspect.'"
        (pointerup)="release($event)"
        (webglcontextlost)="fallback.set(true)"
        (pointerdown)="grab($event)" (pointermove)="move($event)" (keydown)="key($event)"></canvas>
      @if (!ready()) { <span class="loading">Loading 3D model…</span> }
    }
    <div class="scene-bottom">
      <span>{{ fallback() ? 'Illustrative equipment' : 'Drag to rotate' }}</span>
      @if (!fallback() || inspectable()) {
        <button type="button" [attr.aria-expanded]="!!selection() || inspected()" (click)="toggleInspector()">
          {{ selection() || inspected() ? 'Close' : 'Inspect' }}
        </button>
      }
      @if (!fallback()) {
        <button type="button" [attr.aria-pressed]="expanded()" (click)="expanded.set(!expanded())">
          <app-glyph path="m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5" />
          {{ expanded() ? 'Assemble' : 'Explode' }}
        </button>
        <button type="button" aria-label="Reset model view" title="Reset model view" (click)="reset()">
          <app-glyph path="M3 11a9 9 0 1 1 2 7M3 4v7h7" />
        </button>
      }
    </div>
    </div>
    @if(selection(); as selected) {
      @let reading = condition();
      <section class="part-info" aria-label="Selected model part">
        <mat-select aria-label="Model part" [value]="selected.name" panelClass="workspace-select-options"
          (selectionChange)="chooseByName($event.value)" disableOptionCentering>
          @for(option of model()?.labels; track option.name) {
            <mat-option [value]="option.name">{{option.name}}</mat-option>
          }
        </mat-select>
        <div aria-live="polite" class="part-signal" [attr.data-tone]="reading.tone">
          @if (reading.row; as sensor) {
            <b>{{ sensor.name }} · {{ sensor.value == null ? '—' : (sensor.value | number:'1.0-3') + ' ' + sensor.unit }}</b>
            <span>{{ reading.label }}</span>
          } @else { <span>No linked sensor</span> }
        </div>
        <small>{{ reading.row ? 'Color follows the component sensor. This part has no separate health rating.' : 'This part has no separate sensor or health rating.' }}</small>
      </section>
    }
  `,
  styles: `
    :host {
      display: flex; flex-direction:column; position: relative; isolation: isolate; overflow: hidden; border-radius: .8rem; container-type:inline-size;
      background: radial-gradient(ellipse at 53% 49%, #205370, #0c293f 62%, #071d30);
      color: #d2e5f2; font-size: .8rem; min-height: 18.5rem;
    }
    .viewport { display:grid; flex:1; position:relative; min-height:18.5rem; }
    .part-info { padding:.65rem .85rem; background:#082235; border-top:1px solid #345569;
      display:flex; gap:.5rem .9rem; flex-wrap:wrap; align-items:center; }
    .part-info mat-select { flex:1 1 10rem; min-width:0; max-width:100%; color:#ebfcff;
      font-size:.88rem; border:1px solid #4b7187; background:#102f46; --mat-select-enabled-arrow-color:#b0dcea; }
    .part-signal { display:grid; }
    .part-signal b::first-letter { text-transform:uppercase; }
    .part-signal b { color:#fff; }
    .part-info small { flex-basis:100%; font-size:.76rem; color:#b4ccda; }
    @container (max-width:26rem) { .scene-bottom > span {display:none} }
    :host::before, :host::after { content: ''; position: absolute; inset: 0; z-index: -1; }
    :host::before {
      background-image: linear-gradient(#a0deff10 1px, transparent 1px),
        linear-gradient(90deg, #a0deff10 1px, transparent 1px);
      background-size: 28px 28px;
    }
    :host::after { background: radial-gradient(ellipse 42% 9% at 50% 81%, #020b1677, transparent); }
    canvas {
      position: absolute; width: 100%; height: 100%; inset: 0; cursor: grab; touch-action: pan-y;
    }
    canvas:active { cursor: grabbing; }
    canvas:focus-visible { outline-offset: -4px; outline-color: var(--accent-on-navy); }
    .scene-top, .scene-bottom {
      position: absolute; inset-inline: .8rem; z-index: 1; display: flex; align-items: center; gap: .45rem;
    }
    .scene-top { top: .8rem; justify-content: space-between; pointer-events: none; }
    .scene-bottom { bottom: .65rem; }
    .scene-bottom span { margin-right: auto; }
    .scene-bottom { justify-content: flex-end; }
    .condition {
      display: inline-flex; align-items: center; gap: .45rem; border-radius: 2rem; padding: .25rem .65rem;
      font-weight: 600; color: #6bf4d6; background: #051e2ecd; border: 1px solid #a1d1ed31;
    }
    .condition i { width: .46rem; height: .46rem; border-radius: 50%; background: currentColor; }
    [data-tone=warning] { color: #ffcc78; }
    [data-tone=service] { color: #ffa762; }
    [data-tone=healthy], [data-tone=normal] { color: #6becad; }
    [data-tone=critical] { color: #ff9f9f; }
    [data-tone=neutral] { color: #d2e5f2; }
    .scene-bottom button {
      min-height: 2.15rem; padding: .3rem .6rem; border: 1px solid #bddfec56;
      background: #0f2e44ef; color: #f4fbff; font-size: .79rem; border-radius: .5rem;
    }
    :host .scene-bottom button:is(:hover, [aria-pressed=true]) {
      color: #78eee5; background: #0f2e44; border-color: currentColor;
    }
    .scene-bottom button:focus-visible { outline-color: #78eee5; }
    app-glyph { display: inline-flex; transform: scale(.85); }
    app-model-scene { align-self: center; background: #effafa; }
    .loading { place-self: center; }
    @container (max-width: 21rem) { .scene-bottom span { display: none; } }
    @media(max-width:480px) { :host { min-height: 16rem; } .scene-top > span + span { display:none; } }
  `,
})
export class PlaybackViewerComponent {
  readonly part = input.required<ComponentView>();
  readonly tone = input.required<string>();
  readonly status = input.required<string>();
  readonly turning = input.required<boolean>();
  readonly frame = input.required<number>();
  readonly inspectable = input(false);
  readonly inspected = input(false);
  readonly inspect = output<void>();
  readonly signalSelected = output<string>();
  readonly readings = input<PartReading[]>([]);
  readonly selection = signal<ModelPart | undefined>(undefined);
  readonly condition = computed(() => partCondition(this.selection() ?? {name:''},this.readings()));
  readonly domain = equipmentDomain;
  readonly fallback = signal(false);
  readonly ready = signal(false);
  readonly expanded = signal(false);
  private readonly surface = viewChild<ElementRef<HTMLCanvasElement>>('surface');
  readonly profile = computed(() => equipmentModel(this.part()));
  private readonly size = signal({ width: 0, height: 0 });
  private readonly motion = signal(false);
  private readonly rotation = signal({ yaw: 0.83, tilt: 0.36 });
  readonly model = signal<ReturnType<typeof mechanism> | null>(null);
  private start?: { x: number; y: number; yaw: number; tilt: number };
  private spin = 0;
  private spread = 0;

  constructor() {
    effect(() => {
      this.part().id;
      this.selection.set(undefined);
    });
    effect(cleanup => {
      const canvas = this.surface()?.nativeElement;
      const profile = this.profile();
      if (!canvas) return;
      this.model.set(null);
      this.ready.set(false);
      this.expanded.set(false);
      this.start = undefined;
      this.spin = 0;
      this.spread = 0;
      let stale = false;
      let loaded: ReturnType<typeof mechanism> | undefined;
      import('./playback-mechanism').then(({ mechanism }) => {
        if (stale) return;
        loaded = mechanism(canvas, profile);
        this.rotation.set(loaded.home);
        this.model.set(loaded);
      }).catch(() => { if (!stale) this.fallback.set(true); });
      cleanup(() => { stale = true; loaded?.dispose(); });
    });
    effect(cleanup => {
      const canvas = this.surface()?.nativeElement;
      if (!canvas) return;
      const resize = new ResizeObserver(() =>
        this.size.set({ width: canvas.clientWidth, height: canvas.clientHeight }));
      resize.observe(canvas);
      const query = matchMedia('(prefers-reduced-motion: reduce)');
      const update = () => this.motion.set(!query.matches && !document.hidden);
      update();
      query.addEventListener('change', update);
      document.addEventListener('visibilitychange', update);
      cleanup(() => {
        resize.disconnect();
        query.removeEventListener('change', update);
        document.removeEventListener('visibilitychange', update);
      });
    });
    effect(() => {
      const { width, height } = this.size();
      if (width && height) this.model()?.resize(width, height);
    });
    effect(cleanup => {
      const model = this.model();
      if (!model || !this.size().width || !this.size().height) return;
      const { yaw, tilt } = this.rotation();
      const tone = this.tone();
      const selected=this.selection(), signalTone=this.condition().tone;
      const target = this.expanded() ? 1 : 0;
      const rotate = this.turning() && model.animated;
      const sample = this.frame();
      const animate = this.motion();
      let raf = 0;
      let last = performance.now();
      const draw = (time: number) => {
        const elapsed = Math.min(60, time - last);
        if (rotate && animate) this.spin += elapsed * 0.0016;
        const step = animate ? Math.max(0.01, elapsed / 340) : 1;
        this.spread += Math.max(-step, Math.min(step, target - this.spread));
        model.render(yaw, tilt, this.spin + sample * .045, this.spread, tone, selected, signalTone);
        this.ready.set(true);
        last = time;
        if (animate && (rotate || this.spread !== target)) raf = requestAnimationFrame(draw);
      };
      raf = requestAnimationFrame(draw);
      cleanup(() => cancelAnimationFrame(raf));
    });
  }

  reset() {
    const model = this.model();
    if (model) this.rotation.set(model.home);
    this.expanded.set(false);
  }

  grab(event: PointerEvent) {
    (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
    this.start = { x: event.clientX, y: event.clientY, ...this.rotation() };
  }

  move(event: PointerEvent) {
    if (!this.start || !(event.currentTarget as HTMLElement).hasPointerCapture(event.pointerId)) return;
    const start = this.start;
    this.rotate(start.yaw + (event.clientX - start.x) / 105, start.tilt + (event.clientY - start.y) / 105);
  }

  release(event: PointerEvent) {
    if (this.start && Math.hypot(event.clientX - this.start.x, event.clientY - this.start.y) < 4) {
      const box=(event.currentTarget as HTMLCanvasElement).getBoundingClientRect();
      const hit=this.model()?.pick((event.clientX-box.left)/box.width,(event.clientY-box.top)/box.height);
      if(hit) this.chooseByName(hit.name);
      else this.toggleInspector();
    }
    this.start = undefined;
  }

  chooseByName(name:string) {
    const part=this.model()?.labels.find(option=>option.name===name);
    if(!part) return;
    this.selection.set(part);
    const sensor=this.condition().row;
    if(sensor) this.signalSelected.emit(sensor.id);
    if(this.inspectable() && !this.inspected()) this.inspect.emit();
  }

  toggleInspector() {
    if (this.selection() || this.inspected()) {
      this.selection.set(undefined);
      if (this.inspected()) this.inspect.emit();
    } else if (this.fallback()) this.inspect.emit();
    else this.chooseByName(this.model()?.labels.find(p=>p.signal)?.name ?? '');
  }

  key(event: KeyboardEvent) {
    if (event.key === 'Enter' || event.key === ' ' || (event.key === 'Escape' && this.selection())) {
      event.preventDefault();
      this.toggleInspector();
      return;
    }
    const { yaw, tilt } = this.rotation();
    const delta = { ArrowLeft: [-0.2, 0], ArrowRight: [0.2, 0], ArrowUp: [0, 0.15], ArrowDown: [0, -0.15] }[event.key];
    if (delta) {
      event.preventDefault();
      this.rotate(yaw + delta[0], tilt + delta[1]);
    }
  }

  private rotate(yaw: number, tilt: number) {
    this.rotation.set({ yaw, tilt: Math.max(-1.3, Math.min(1.3, tilt)) });
  }
}
