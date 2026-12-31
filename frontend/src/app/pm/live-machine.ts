import { Directive, ElementRef, computed, effect, inject, input, signal } from '@angular/core';
import type { EquipmentModel } from './equipment-models';
import type { mechanism } from './playback-mechanism';

type Viewer = ReturnType<typeof mechanism>;
type Installation = {
  model: EquipmentModel;
  speed: number;
  probes: Record<string, [number, number, number]>;
};

// Probe locations are stationary points on the casing, in the model's own coordinates.
// Speeds are illustrative radians/second. The feed reports duty states, not RPM.
const installations: Record<string, Installation> = {
  A03: { model: 'turbofan', speed: 1.8, probes: { H: [1.28, 0.55, 1.14], D: [-2.34, 0.9, -1.49] } },
  M01: { model: 'spindle-bearing', speed: 3.2, probes: { V: [-1.55, -0.4, -1.54], T: [0.86, 0.64, 1.26] } },
  L01: {
    model: 'coolant-pump',
    speed: 4.2,
    probes: { V: [-1.31, -0.41, -1.2], P: [0.19, 0.57, 2.33], T: [-0.5, 1.46, 0.14] },
  },
  // Use the horizontal cutaway pump to expose the impeller and drive on the marine units.
  N01: { model: 'supply-pump', speed: 3.6, probes: { P: [-1.15, 2.08, 0.62], V: [1.65, 0.28, 0.76] } },
};

@Directive({ selector: 'canvas[appLiveMachine]', exportAs: 'liveMachine' })
export class LiveMachineDirective {
  readonly profile = input.required<string>({ alias: 'appLiveMachine' });
  readonly load = input.required<string>();
  readonly tone = input.required<string>();
  readonly moving = input.required<boolean>();
  readonly positions = signal<Record<string, number[]>>({});
  readonly ready = computed(() => Object.keys(this.positions()).length > 0);
  private canvas = inject<ElementRef<HTMLCanvasElement>>(ElementRef).nativeElement;
  private size = signal({ width: 0, height: 0 });
  private visible = signal(false);
  private viewer = signal<Viewer | null>(null);
  private angle = 0;

  constructor() {
    const canvas = this.canvas;
    effect((cleanup) => {
      const installation = installations[this.profile()];
      this.positions.set({});
      this.viewer.set(null);
      this.angle = 0;
      if (!installation) return;
      let disposed = false;
      let viewer: Viewer | undefined;
      import('./playback-mechanism')
        .then(({ mechanism }) => {
          if (disposed) return;
          viewer = mechanism(canvas, installation.model);
          this.viewer.set(viewer);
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
      const model = this.viewer();
      const { width, height } = this.size();
      if (!model || !width || !height || !this.visible()) return;
      const spec = installations[this.profile()];
      const load = this.load();
      const active = this.moving();
      const tone = this.tone();
      const { yaw, tilt } = model.home;
      const rate = spec.speed * (load === 'startup' ? 0.36 : load === 'high load' ? 1 : 0.68);
      // Limit the cost of the CPU rasterizer when WebGL is unavailable.
      const interval = model.animated ? 1000 / 30 : 1000 / 12;
      const scale = model.animated ? 1 : Math.min(1, 380 / (width * devicePixelRatio));
      model.resize(width * scale, height * scale);
      let frame = 0;
      let last = 0;
      const draw = (now: number) => {
        if (!last || now - last >= interval - 1) {
          if (last) this.angle += (rate * Math.min(now - last, interval * 1.5)) / 1000;
          model.render(yaw, tilt, this.angle, 0, tone);
          if (!last) {
            this.positions.set(
              Object.fromEntries(
                Object.entries(spec.probes).map(([code, point]) => [code, model.project(...point)]),
              ),
            );
          }
          last = now;
        }
        if (active) frame = requestAnimationFrame(draw);
      };
      frame = requestAnimationFrame(draw);
      cleanup(() => cancelAnimationFrame(frame));
    });
  }
}
