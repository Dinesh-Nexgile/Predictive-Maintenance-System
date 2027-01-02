import {
  ACESFilmicToneMapping,
  AmbientLight,
  Box3,
  Color,
  DataTexture,
  DirectionalLight,
  EquirectangularReflectionMapping,
  FloatType,
  Matrix4,
  Mesh,
  MeshStandardMaterial,
  Raycaster,
  Vector2,
  OrthographicCamera,
  RGBAFormat,
  Scene,
  Vector3,
  WebGLRenderer,
} from 'three';
import { assembly, sectionOf } from './equipment-geometry';
import type { ModelPart } from './equipment-parts';
import type { EquipmentModel } from './equipment-models';
import { canvasRenderer } from './equipment-canvas';

// Broad studio lights give the turned metal a continuous reflection at any angle.
// The environment stays local so the demo works without a texture server.
function studio() {
  const w = 256,
    h = 128;
  const pixels = new Float32Array(w * h * 4);
  for (let i = 0; i < w * h; i++) {
    const u = (i % w) / w,
      v = Math.floor(i / w) / h;
    const strip = (center: number, width: number) => Math.exp(-(((v - center) / width) ** 2));
    const power =
      0.04 +
      0.09 * v +
      strip(0.72, 0.038) * 3.2 +
      strip(0.32, 0.026) * 1.7 +
      strip(0.54, 0.13) * (Math.sin(u * 22) > 0.82 ? 2.3 : 0);
    pixels.set([power * 0.76, power * 0.89, power, 1], 4 * i);
  }
  const map = new DataTexture(pixels, w, h, RGBAFormat, FloatType);
  map.mapping = EquirectangularReflectionMapping;
  map.needsUpdate = true;
  return map;
}

// Measure the projected model rather than using a single scale for everything
// from the tall gauge to the wide transmission. Fit only when the view changes.
function fit(camera: OrthographicCamera, parts: Mesh[], aspect: number) {
  const point = new Vector3(),
    matrix = new Matrix4();
  let left = Infinity,
    right = -Infinity,
    top = -Infinity,
    bottom = Infinity;
  camera.updateMatrixWorld();
  for (const part of parts) {
    matrix.multiplyMatrices(camera.matrixWorldInverse, part.matrixWorld);
    const vertices = part.geometry.getAttribute('position');
    for (let i = 0; i < vertices.count; i++) {
      point.fromBufferAttribute(vertices, i).applyMatrix4(matrix);
      left = Math.min(left, point.x);
      bottom = Math.min(bottom, point.y);
      right = Math.max(right, point.x);
      top = Math.max(top, point.y);
    }
  }
  const unit = Math.max((top - bottom) / 0.755, (right - left) / (0.89 * aspect)) / 2;
  const x = (left + right) / 2,
    y = (top + bottom) / 2;
  camera.top = y + unit;
  camera.bottom = y - unit;
  camera.right = x + unit * aspect;
  camera.left = x - unit * aspect;
  camera.updateProjectionMatrix();
}

export function mechanism(canvas: HTMLCanvasElement, model: EquipmentModel, showHeat = false) {
  const context = canvas.getContext('webgl2', { alpha: true, antialias: true });
  const renderer = context ? new WebGLRenderer({ canvas, context, alpha: true, antialias: true }) : null;
  const fallback = renderer ? null : canvasRenderer(canvas);
  const scene = new Scene();
  if (renderer) {
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.toneMapping = ACESFilmicToneMapping;
    scene.environment = studio();
  }
  const camera = new OrthographicCamera(-4, 4, 3, -3, 0.1, 60);
  const { body, shaft, cover, indicator, travel, rotors, yaw, tilt } = assembly(model);
  const parts: Mesh[] = [];
  body.traverse((node) => {
    if (node instanceof Mesh) parts.push(node);
  });
  const targets = new Map(parts.map(mesh => [mesh, sectionOf(mesh)]));
  const labels = [...new Map([...targets.values()].map(part => [part.name, part])).values()];
  const ray = new Raycaster();
  const materials = new Set(parts.map(mesh => mesh.material as MeshStandardMaterial));
  const heated = new Map<MeshStandardMaterial, MeshStandardMaterial>();
  const warm = new Color(0xff763c);
  if (showHeat) {
    for (const mesh of parts) {
      const signal = targets.get(mesh)?.signal;
      const material = mesh.material as MeshStandardMaterial;
      if ((signal !== 'H' && signal !== 'T') || material === indicator) continue;
      let tinted = heated.get(material);
      if (!tinted) {
        tinted = material.clone();
        heated.set(material, tinted);
        materials.add(tinted);
      }
      mesh.material = tinted;
    }
  }
  const base = parts.map(mesh => mesh.material as MeshStandardMaterial);
  const colors:Record<string,number> = {
    normal:0x27e68b,healthy:0x27e68b,critical:0xff5050,warning:0xffc524,service:0xff761b,neutral:0xaabaca,inspection:0x34d1c6
  };
  const highlight = new MeshStandardMaterial({roughness:.34,metalness:.36,emissiveIntensity:.36,side:indicator.side});
  let selection: string | undefined;
  const key = new DirectionalLight(0xe7f8ff, 1.75);
  key.position.set(-3, 6, 4);
  const rim = new DirectionalLight(0x72dcff, 3.1);
  rim.position.set(3, 4, -5);
  scene.add(key, rim, new AmbientLight(0xd8f4ff, 0.6), body);
  let aspect = 1,
    lastView = '';
  const rotating = !!(shaft.children.length || rotors.length);
  const project = (x: number, y: number, z: number) => {
    const point = new Vector3(x, y, z).project(camera);
    return [(1 + point.x) / 2, (1 - point.y) / 2];
  };

  return {
    labels,
    project,
    signalPositions() {
      const points: Record<string, number[]> = {};
      const box = new Box3();
      const center = new Vector3();
      for (const [mesh, part] of targets) {
        if (!part.signal || part.signal in points) continue;
        box.setFromObject(mesh).getCenter(center);
        points[part.signal] = project(center.x, center.y, center.z);
      }
      return points;
    },
    pick(x:number,y:number) {
      ray.setFromCamera(new Vector2(2*x-1,1-2*y),camera);
      const hit=ray.intersectObjects(parts,false)[0];
      return hit ? targets.get(hit.object as Mesh) : undefined;
    },
    home: { yaw, tilt },
    rotating,
    animated: !!renderer && rotating,
    heat(level: number) {
      for (const [material, tinted] of heated) {
        tinted.color.copy(material.color).lerp(warm, 0.5 * level ** 2);
        tinted.emissive.copy(material.emissive).lerp(warm, level);
        tinted.emissiveIntensity = material.emissiveIntensity + 0.65 * level ** 2;
      }
    },
    resize(width: number, height: number) {
      renderer?.setSize(width, height, false);
      fallback?.resize(width, height);
      aspect = width / height;
      lastView = '';
    },
    render(yaw: number, tilt: number, spin: number, spread: number, tone: string,
        selected?: ModelPart, signalTone='neutral', zoom=1) {
      camera.position.set(-Math.sin(yaw) * 12, Math.sin(tilt) * 12, Math.cos(yaw) * 12);
      camera.lookAt(0, 0, 0);
      shaft.rotation.x = spin;
      for (const rotor of rotors) rotor.node.rotation[rotor.axis] = spin * rotor.factor;
      cover.position.copy(travel).multiplyScalar(spread);
      if(selection!==selected?.name) {
        selection=selected?.name;
        parts.forEach((mesh,i) => {
          mesh.material=selection && targets.get(mesh)?.name===selection ? highlight : base[i];
        });
      }
      highlight.color.set(colors[signalTone] ?? colors['neutral']);
      highlight.emissive.copy(highlight.color);
      indicator.color.set(colors[tone] ?? 0x20edda);
      indicator.emissive.copy(indicator.color);
      const view = [yaw, tilt, spread, zoom].join('/');
      if (view !== lastView || fallback) body.updateMatrixWorld();
      if (view !== lastView) {
        camera.zoom = zoom;
        fit(camera, parts, aspect);
        lastView = view;
      }
      renderer?.render(scene, camera);
      fallback?.draw(parts, camera);
    },
    dispose() {
      for (const geometry of new Set(parts.map((part) => part.geometry))) geometry.dispose();
      for (const material of materials) material.dispose();
      highlight.dispose();
      scene.environment?.dispose();
      renderer?.dispose();
    },
  };
}
