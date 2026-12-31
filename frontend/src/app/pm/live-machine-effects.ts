export type MachinePoint = [number, number, number];
export type MachinePath = [MachinePoint, MachinePoint];
type Point = [number, number];
type Path = [Point, Point];

export interface MachineEffectsLayout {
  heat?: { core: MachinePoint; plume: MachinePath };
  pressure?: MachinePath;
  airflow?: MachinePath;
}

export interface MachineEffectsScale {
  heat: number;
  pressure: number;
  airflow: number;
}

export function machineEffects(canvas: HTMLCanvasElement, layout: MachineEffectsLayout) {
  const context = canvas.getContext('2d');
  if (!context) return;
  let width = 0;
  let height = 0;
  let scale = 0;
  let core: Point | undefined;
  let heat: Path | undefined;
  let pressure: Path | undefined;
  let airflow: Path | undefined;
  const phase: MachineEffectsScale = { heat: 0.28, pressure: 0.16, airflow: 0.36 };

  function stream(path: Path, offset: number, strength: number, hot: boolean, waves = false) {
    const [[x0, y0], [x1, y1]] = path;
    const dx = x1 - x0;
    const dy = y1 - y0;
    const distance = Math.hypot(dx, dy);
    if (!context || distance < 1 || !strength) return;
    const ux = dx / distance;
    const uy = dy / distance;
    const ribbonWidth = scale * (waves ? 0.027 : hot ? 0.036 : 0.074);
    const count = waves ? 7 : 9;
    const color = hot ? '255,174,104' : '111,220,255';
    for (let i = 0; i < count; i++) {
      const side = i % 2 === 0 ? 1 : -1;
      const progress = (offset + i / count) % 1;
      const fade = Math.sin(Math.PI * progress);
      const sway = Math.sin(progress * 8 + i * 2.3) * (hot ? 0.4 : 0.18);
      const spread = waves ? 0 : ribbonWidth * (side * (0.4 + progress * 1.25) + sway);
      const x = x0 + dx * progress - uy * spread;
      const y = y0 + dy * progress + ux * spread;
      const length = distance * (0.14 + strength * 0.13);
      context.beginPath();
      if (waves) {
        const radius = ribbonWidth * (0.62 + progress * 1.2) * (0.45 + strength * 0.65);
        context.moveTo(x - uy * radius, y + ux * radius);
        context.quadraticCurveTo(x + ux * radius * 0.9, y + uy * radius * 0.9, x + uy * radius, y - ux * radius);
      } else {
        context.moveTo(x - ux * length, y - uy * length);
        context.quadraticCurveTo(
          x - ux * length * 0.45 - uy * ribbonWidth * sway,
          y - uy * length * 0.45 + ux * ribbonWidth * sway,
          x,
          y,
        );
      }
      context.lineCap = 'round';
      context.lineWidth = 0.8 + 1.7 * strength;
      context.strokeStyle = `rgba(${color},${strength * fade * (hot ? 0.48 : 0.7)})`;
      context.stroke();
    }
  }

  return {
    resize(w: number, h: number) {
      if (width === w && height === h) return;
      width = w;
      height = h;
      scale = Math.min(w, h);
      const dpi = Math.min(devicePixelRatio, 2);
      canvas.width = Math.max(1, Math.round(w * dpi));
      canvas.height = Math.max(1, Math.round(h * dpi));
      context.setTransform(dpi, 0, 0, dpi, 0, 0);
    },
    project(map: (...point: MachinePoint) => number[]) {
      const project = (point: MachinePoint): Point => {
        const [x, y] = map(...point);
        return [x * width, y * height];
      };
      const path = (modelPath: MachinePath): Path => [project(modelPath[0]), project(modelPath[1])];
      core = layout.heat && project(layout.heat.core);
      heat = layout.heat && path(layout.heat.plume);
      pressure = layout.pressure && path(layout.pressure);
      airflow = layout.airflow && path(layout.airflow);
    },
    draw(levels: MachineEffectsScale, dt: number) {
      context.clearRect(0, 0, width, height);
      phase.heat += dt * (0.32 + levels.heat * 0.35);
      phase.pressure += dt * (0.2 + levels.pressure * 0.85);
      phase.airflow += dt * (0.3 + levels.airflow * 0.45);
      if (core && heat && levels.heat > 0.01) {
        const [x, y] = core;
        const flicker = 0.96 + 0.04 * Math.sin(phase.heat * 16);
        const radius = scale * (0.074 + levels.heat * 0.16);
        const glow = context.createRadialGradient(x, y, 0, x, y, radius);
        glow.addColorStop(0, `rgba(255,148,65,${levels.heat ** 1.6 * 0.61 * flicker})`);
        glow.addColorStop(0.42, `rgba(255,92,37,${levels.heat ** 1.7 * 0.27})`);
        glow.addColorStop(1, 'rgba(255,92,37,0)');
        context.fillStyle = glow;
        context.fillRect(x - radius, y - radius, 2 * radius, 2 * radius);
        stream(heat, phase.heat, levels.heat, true);
      }
      if (pressure) stream(pressure, phase.pressure, levels.pressure, false, true);
      if (airflow) stream(airflow, phase.airflow, levels.airflow * 0.83, false);
    },
  };
}
