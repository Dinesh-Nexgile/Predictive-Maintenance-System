import { Directive, ElementRef, computed, effect, inject, input, signal } from '@angular/core';
import type { EquipmentModel } from './equipment-models';
import {
  machineEffects,
  type MachineEffectsLayout,
  type MachineEffectsScale,
  type MachinePoint,
} from './live-machine-effects';
import type { mechanism } from './playback-mechanism';

type Viewer = ReturnType<typeof mechanism>;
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

@Directive({ selector: 'canvas[appLiveMachine]', exportAs: 'liveMachine' })
export class LiveMachineDirective {
  readonly profile = input.required<string>({ alias: 'appLiveMachine' });
  readonly unitKey = input.required<string>();
  readonly load = input.required<string>();
  readonly tone = input.required<string>();
  readonly running = input.required<boolean>();
  readonly moving = input.required<boolean>();
  readonly effectCanvas = input.required<HTMLCanvasElement>();
  readonly readings = input.required<{ heat: number | null; pressure: number | null }>();
  readonly positions = signal<Record<string, number[]>>({});
  readonly ready = computed(() => Object.keys(this.positions()).length > 0);
  private canvas = inject<ElementRef<HTMLCanvasElement>>(ElementRef).nativeElement;
  private size = signal({ width: 0, height: 0 });
  private visible = signal(false);
  private viewer = signal<{ model: Viewer; effects: ReturnType<typeof machineEffects> } | null>(null);
  private layout?: { model: Viewer; width: number; height: number };
  private unit = '';
  private levels: MachineEffectsScale = { heat: 0, pressure: 0, airflow: 0 };
  private angle = 0;

  constructor() {
    const canvas = this.canvas;
    effect((cleanup) => {
      const installation = installations[this.profile()];
      this.positions.set({});
      this.viewer.set(null);
      this.angle = 0;
      if (!installation) return;
      const overlay = this.effectCanvas();
      let disposed = false;
      let viewer: Viewer | undefined;
      import('./playback-mechanism')
        .then(({ mechanism }) => {
          if (disposed) return;
          viewer = mechanism(canvas, installation.model, !!installation.heat);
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
      const spec = installations[this.profile()];
      const load = this.load();
      const running = this.running();
      const active = this.moving();
      const tone = this.tone();
      const unit = this.unitKey();
      const stillReadings = active ? null : this.readings();
      const { yaw, tilt } = model.home;
      const rate = spec.speed * (load === 'startup' ? 0.36 : load === 'high load' ? 1 : 0.68);
      // Limit the cost of the CPU rasterizer when WebGL is unavailable.
      const interval = model.animated ? 1000 / 30 : 1000 / 12;
      const scale = model.animated ? 1 : Math.min(1, 380 / (width * devicePixelRatio));
      let reposition = this.layout?.model !== model || this.layout.width !== width || this.layout.height !== height;
      if (reposition) {
        model.resize(width * scale, height * scale);
        effects?.resize(width, height);
      }
      let frame = 0;
      let last = 0;
      const draw = (now: number) => {
        if (!last || now - last >= interval - 1) {
          const dt = last ? Math.min(now - last, interval * 1.5) / 1000 : 0;
          const readings = stillReadings ?? this.readings();
          const heat = running ? readings.heat ?? 0 : 0;
          const pressure = running ? readings.pressure ?? 0 : 0;
          const airflow = running && spec.airflow ? rate / spec.speed : 0;
          if (!active || this.unit !== unit) {
            this.unit = unit;
            this.levels = { heat, pressure, airflow };
          } else {
            const easing = 1 - Math.exp(-dt * 3.5);
            this.levels.heat += easing * (heat - this.levels.heat);
            this.levels.pressure += easing * (pressure - this.levels.pressure);
            this.levels.airflow += easing * (airflow - this.levels.airflow);
          }
          this.angle += rate * dt;
          model.heat(this.levels.heat);
          model.render(yaw, tilt, this.angle, 0, tone);
          if (reposition) {
            effects?.project(model.project);
            this.positions.set(
              Object.fromEntries(
                Object.entries(spec.probes).map(([code, point]) => [code, model.project(...point)]),
              ),
            );
            this.layout = { model, width, height };
            reposition = false;
          }
          effects?.draw(this.levels, dt);
          last = now;
        }
        if (active) frame = requestAnimationFrame(draw);
      };
      frame = requestAnimationFrame(draw);
      cleanup(() => cancelAnimationFrame(frame));
    });
  }
}
