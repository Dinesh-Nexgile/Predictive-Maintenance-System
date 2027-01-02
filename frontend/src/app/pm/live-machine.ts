import { Directive, ElementRef, computed, effect, inject, input, output, signal } from '@angular/core';
import { profileModel, type EquipmentModel } from './equipment-models';
import type { ModelPart } from './equipment-parts';
import {
  machineEffects,
  type MachineEffectsLayout,
  type MachineEffectsScale,
  type MachinePoint,
} from './live-machine-effects';
import type { mechanism } from './playback-mechanism';

type Viewer = ReturnType<typeof mechanism>;
type CameraOffset = { yaw: number; tilt: number };
type Installation = MachineEffectsLayout & {
  model: EquipmentModel;
  speed: number;
  probes: Record<string, MachinePoint>;
};

// Probe locations are stationary points on the casing, in the model's own coordinates.
// Speeds are illustrative radians/second. The feed reports duty states, not RPM.
const installations: Record<string, Installation> = {
  A03: {
    model: 'turbofan', speed: 1.8,
    probes: { H: [1.28, 0.55, 1.14], D: [-2.34, 0.9, -1.49] },
    heat: { core: [1.46, 0.57, 1.12], plume: [[2.85, 0.2, 0.52], [5.1, 0.63, 0.58]] },
    airflow: [[-4.55, 0.2, 0.5], [-2.26, 0.2, 0.48]],
  },
  M01: {
    model: 'spindle-bearing', speed: 3.2,
    probes: { V: [-1.55, -0.4, -1.54], T: [0.86, 0.64, 1.26] },
    heat: { core: [0.68, 0.7, 1.16], plume: [[0.43, 0.93, 1.14], [0.58, 2.32, 1.15]] },
  },
  L01: {
    model: 'coolant-pump', speed: 4.2,
    probes: { V: [-1.31, -0.41, -1.2], P: [0.19, 0.57, 2.33], T: [-0.5, 1.46, 0.14] },
    heat: { core: [-0.49, 1.27, 0.37], plume: [[-0.51, 1.33, 0.37], [-0.45, 2.73, 0.37]] },
    pressure: [[0.26, 0.36, 2.58], [0.86, 0.36, 4.02]],
  },
  N01: {
    model: 'supply-pump', speed: 3.6,
    probes: { P: [-1.15, 2.08, 0.62], V: [1.65, 0.28, 0.76] },
    pressure: [[-1.15, 2.13, 0.62], [-1.04, 3.05, 0.62]],
  },
};

@Directive({
  selector: 'canvas[appLiveMachine]',
  exportAs: 'liveMachine',
  host: {
    '[class.can-inspect]': 'interactive() && ready()',
    '[class.rotating-view]': 'dragging()',
    '(pointerdown)': 'grab($event)',
    '(pointermove)': 'drag($event)',
    '(pointerup)': 'release($event)',
    '(pointercancel)': 'endDrag()',
    '(lostpointercapture)': 'endDrag()',
    '(keydown)': 'inspectWithKeyboard($event)',
  },
})
export class LiveMachineDirective {
  readonly profile = input.required<string>({ alias: 'appLiveMachine' });
  readonly unitKey = input.required<string>();
  readonly load = input.required<string>();
  readonly tone = input.required<string>();
  readonly running = input.required<boolean>();
  readonly moving = input.required<boolean>();
  readonly effectCanvas = input.required<HTMLCanvasElement>();
  readonly readings = input.required<{ heat: number | null; pressure: number | null }>();
  readonly inspectionView = input(false);
  readonly interactive = input(false);
  readonly viewTurn = input(0);
  readonly focusSignal = input<string | null>(null);
  readonly selectedPart = input<ModelPart | null>(null);
  readonly partSelected = output<ModelPart | null>();
  readonly positions = signal<Record<string, number[]>>({});
  readonly ready = signal(false);
  private readonly installation = computed<Installation | undefined>(() => {
    const profile = this.profile();
    const model = profileModel(profile);
    return installations[profile] ?? (model && { model, speed: 1.8, probes: {} } satisfies Installation);
  });
  readonly hasPressureEffect = computed(() => !!installations[this.profile()]?.pressure);
  readonly canAnimate = computed(() => !!this.viewer()?.model.rotating);
  private canvas = inject<ElementRef<HTMLCanvasElement>>(ElementRef).nativeElement;
  private size = signal({ width: 0, height: 0 });
  private visible = signal(false);
  private viewer = signal<{ model: Viewer; effects: ReturnType<typeof machineEffects> } | null>(null);
  readonly parts = computed(() => this.viewer()?.model.labels ?? []);
  readonly zoom = signal(1);
  protected readonly dragging = signal(false);
  private readonly offset = signal<CameraOffset>({ yaw: 0, tilt: 0 });
  private readonly reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  private grabStart?: { id: number; x: number; y: number; offset: CameraOffset };
  private layout?: { model: Viewer; width: number; height: number; view: string };
  private unit = '';
  private levels: MachineEffectsScale = { heat: 0, pressure: 0, airflow: 0 };
  private angle = 0;
  private spread = 0;

  constructor() {
    const canvas = this.canvas;
    effect((cleanup) => {
      const installation = this.installation();
      this.ready.set(false);
      this.positions.set({});
      this.viewer.set(null);
      this.angle = 0;
      this.spread = 0;
      this.resetCamera();
      if (!installation) return;
      const overlay = this.effectCanvas();
      let disposed = false;
      let viewer: Viewer | undefined;
      import('./playback-mechanism')
        .then(({ mechanism }) => {
          if (disposed) return;
          viewer = mechanism(canvas, installation.model, true);
          this.viewer.set({ model: viewer, effects: machineEffects(overlay, installation) });
        })
        .catch(() => {
          // The static equipment photo and clickable probes remain available without a renderer.
          if (!disposed) this.viewer.set(null);
        });
      cleanup(() => {
        disposed = true;
        viewer?.dispose();
      });
    });

    effect((cleanup) => {
      let inView = false;
      const update = () => this.visible.set(inView && !document.hidden);
      const visibility = new IntersectionObserver(([entry]) => {
        inView = entry.isIntersecting;
        update();
      });
      const resize = new ResizeObserver(() =>
        this.size.set({ width: canvas.clientWidth, height: canvas.clientHeight }),
      );
      visibility.observe(canvas);
      resize.observe(canvas);
      document.addEventListener('visibilitychange', update);
      cleanup(() => {
        visibility.disconnect();
        resize.disconnect();
        document.removeEventListener('visibilitychange', update);
      });
    });

    effect((cleanup) => {
      const viewer = this.viewer();
      const { width, height } = this.size();
      if (!viewer || !width || !height || !this.visible()) return;
      const { model, effects } = viewer;
      const spec = this.installation();
      if (!spec) return;
      const inspection = this.inspectionView();
      const turn = this.viewTurn();
      const focus = this.focusSignal();
      const offset = this.offset();
      const zoom = this.zoom();
      const load = this.load();
      const running = this.running();
      const active = !inspection && this.moving() && !!(model.rotating || spec.heat || spec.pressure);
      const tone = this.tone();
      const unit = this.unitKey();
      const stillReadings = active || inspection ? null : this.readings();
      const yaw = model.home.yaw + turn * Math.PI / 4 + (inspection ? 0.22 : 0) + offset.yaw;
      const baseTilt = inspection ? Math.min(0.74, model.home.tilt + 0.16) : model.home.tilt;
      const tilt = Math.max(-1.15, Math.min(1.15, baseTilt + offset.tilt));
      const spreadTarget = inspection ? 0.9 : 0;
      const selected = this.selectedPart() ?? (inspection && focus ? model.labels.find(part => part.signal === focus) : undefined);
      const rate = spec.speed * (load === 'startup' ? 0.36 : load === 'high load' ? 1 : 0.68);
      // Limit the cost of the CPU rasterizer when WebGL is unavailable.
      const interval = model.animated ? 1000 / 30 : 1000 / 12;
      const scale = model.animated ? 1 : Math.min(1, 380 / (width * devicePixelRatio));
      const resize = this.layout?.model !== model || this.layout.width !== width || this.layout.height !== height;
      if (resize) {
        model.resize(width * scale, height * scale);
        effects?.resize(width, height);
      }
      if (!this.interactive() || this.reducedMotion.matches || !this.ready()) this.spread = spreadTarget;
      let frame = 0;
      let last = 0;
      const draw = (now: number) => {
        if (!last || now - last >= interval - 1) {
          const dt = last ? Math.min(now - last, interval * 1.5) / 1000 : 0;
          const readings = inspection ? null : stillReadings ?? this.readings();
          const heat = running ? readings?.heat ?? 0 : 0;
          const pressure = running ? readings?.pressure ?? 0 : 0;
          const airflow = !inspection && running && spec.airflow ? rate / spec.speed : 0;
          if (!active || this.unit !== unit) {
            this.unit = unit;
            this.levels = { heat, pressure, airflow };
          } else {
            const easing = 1 - Math.exp(-dt * 3.5);
            this.levels.heat += easing * (heat - this.levels.heat);
            this.levels.pressure += easing * (pressure - this.levels.pressure);
            this.levels.airflow += easing * (airflow - this.levels.airflow);
          }
          if (active) this.angle += rate * dt;
          const spreadStep = (dt || interval / 1000) * 3.5;
          const remaining = spreadTarget - this.spread;
          this.spread = Math.abs(remaining) <= spreadStep ? spreadTarget : this.spread + Math.sign(remaining) * spreadStep;
          model.heat(this.levels.heat);
          model.render(yaw, tilt, this.angle, this.spread, tone, selected, 'inspection', zoom);
          const view = `${inspection}:${yaw}:${tilt}:${this.spread}:${zoom}`;
          if (this.layout?.model !== model || this.layout.width !== width || this.layout.height !== height || this.layout.view !== view) {
            effects?.project(model.project);
            this.positions.set({
              ...model.signalPositions(),
              ...(!inspection && Object.fromEntries(
                Object.entries(spec.probes).map(([code, point]) => [code, model.project(...point)]),
              )),
            });
            this.ready.set(true);
            this.layout = { model, width, height, view };
          }
          effects?.draw(this.levels, dt);
          last = now;
        }
        if (active || this.spread !== spreadTarget) frame = requestAnimationFrame(draw);
      };
      frame = requestAnimationFrame(draw);
      cleanup(() => cancelAnimationFrame(frame));
    });
  }

  resetCamera() {
    this.endDrag();
    this.offset.set({ yaw: 0, tilt: 0 });
    this.zoom.set(1);
  }

  adjustZoom(change: number) {
    this.zoom.update(zoom => Math.max(1, Math.min(1.6, Math.round((zoom + change) * 10) / 10)));
  }

  choosePart(name: string) {
    this.partSelected.emit(this.parts().find(part => part.name === name) ?? null);
  }

  protected grab(event: PointerEvent) {
    if (!this.interactive() || !this.ready() || !event.isPrimary || event.button !== 0) return;
    this.canvas.setPointerCapture(event.pointerId);
    this.grabStart = { id: event.pointerId, x: event.clientX, y: event.clientY, offset: this.offset() };
  }

  protected drag(event: PointerEvent) {
    const start = this.grabStart;
    if (start?.id !== event.pointerId) return;
    const x = event.clientX - start.x;
    const y = event.clientY - start.y;
    if (!this.dragging() && Math.hypot(x, y) < 5) return;
    this.dragging.set(true);
    this.rotate(start.offset.yaw + x / 110, start.offset.tilt + y / 130);
  }

  protected release(event: PointerEvent) {
    const start = this.grabStart;
    if (start?.id !== event.pointerId) return;
    const moved = Math.hypot(event.clientX - start.x, event.clientY - start.y) >= 5;
    if (!this.dragging() && !moved) {
      const box = this.canvas.getBoundingClientRect();
      const target = this.viewer()?.model.pick((event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height);
      if (target) this.partSelected.emit(target);
    }
    this.endDrag();
  }

  protected endDrag() {
    this.grabStart = undefined;
    this.dragging.set(false);
  }

  protected inspectWithKeyboard(event: KeyboardEvent) {
    if (!this.interactive() || !this.ready()) return;
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      const parts = this.parts();
      this.partSelected.emit(parts.find(part => part.signal === this.focusSignal()) ?? parts[0] ?? null);
    } else if (event.key === 'Escape' && this.selectedPart()) {
      event.preventDefault();
      event.stopPropagation();
      this.partSelected.emit(null);
    } else {
      const delta = { ArrowLeft: [-0.2, 0], ArrowRight: [0.2, 0], ArrowUp: [0, -0.15], ArrowDown: [0, 0.15] }[event.key];
      if (!delta) return;
      event.preventDefault();
      const { yaw, tilt } = this.offset();
      this.rotate(yaw + delta[0], tilt + delta[1]);
    }
  }

  private rotate(yaw: number, tilt: number) {
    this.offset.set({ yaw: yaw % (2 * Math.PI), tilt: Math.max(-1.45, Math.min(1.1, tilt)) });
  }
}
