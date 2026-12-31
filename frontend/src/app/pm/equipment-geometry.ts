import {
  BoxGeometry,
  BufferGeometry,
  CatmullRomCurve3,
  CylinderGeometry,
  DoubleSide,
  Float32BufferAttribute,
  Group,
  LatheGeometry,
  Mesh,
  MeshStandardMaterial,
  Object3D,
  SphereGeometry,
  TorusGeometry,
  TubeGeometry,
  Vector2,
  Vector3,
} from 'three';
import type { EquipmentModel } from './equipment-models';

import { sections, type ModelPart } from './equipment-parts';

function tag<T extends Object3D>(object:T,name:string,signal?:string) {
  object.userData['section']={name,signal};
  return object;
}

export function sectionOf(mesh:Object3D):ModelPart {
  let node:Object3D|null=mesh;
  while(node && !node.userData['section']) node=node.parent;
  if (!node) throw new Error('Unlabelled equipment geometry');
  return node.userData['section'];
}

const tau = 2 * Math.PI;
type Material = MeshStandardMaterial;

export function assembly(model: EquipmentModel) {
  const body = new Group(),
    shaft = new Group(),
    cover = new Group();
  body.add(shaft, cover);
  const [housing, lid, rotor] = sections[model];
  body.userData['section']=housing;
  cover.userData['section']=lid;
  if(rotor) shaft.userData['section']=rotor;
  const metal = (color: number, roughness = 0.27, metalness = 0.88) =>
    new MeshStandardMaterial({ color, roughness, metalness, side: DoubleSide });
  const silver = metal(0xb6c6d3, 0.21),
    polished = metal(0xdbe5eb, 0.12),
    gunmetal = metal(0x394d60);
  const dark = metal(0x152b3e, 0.42, 0.6),
    paint = metal(0x076878, 0.36, 0.44);
  const brass = metal(0xc78444, 0.3, 0.74);
  const indicator = metal(0x19dfc5, 0.33, 0.3);
  indicator.emissiveIntensity = 0.48;
  const ceramic = metal(0xe9e8da, 0.39, 0.16),
    black = metal(0x101923, 0.55, 0.22);
  const copper = metal(0xc56834, 0.25, 0.75),
    enamel = metal(0x236598, 0.34, 0.52);
  const glass = metal(0x075799, 0.1, 0.55),
    accent = metal(0xc0472a, 0.4, 0.32);
  const rotors: { node: Group; axis: 'x' | 'y' | 'z'; factor: number }[] = [];
  const travel = new Vector3(-1.25, 0, 0);
  let yaw = 0.8,
    tilt = 0.35;
  // The local X axis follows a shaft. Subassemblies rotate this axis into
  // the orientation of each inlet, outlet, instrument or drive.
  function group(parent: Group, x = 0, y = 0, z = 0) {
    const g = new Group();
    g.position.set(x, y, z);
    parent.add(g);
    return g;
  }
  function upright(parent: Group, x = 0, y = 0, z = 0) {
    const g = group(parent, x, y, z);
    g.rotation.z = Math.PI / 2;
    return g;
  }
  function pipe(parent: Group, radius: number, material: Material, ...points: number[][]) {
    const curve = new CatmullRomCurve3(points.map(([x, y, z]) => new Vector3(x, y, z)));
    parent.add(new Mesh(new TubeGeometry(curve, points.length * 5, radius, 10, false), material));
  }
  function sleeve(
    parent: Group,
    x: number,
    length: number,
    radius: number,
    bore: number,
    material: Material,
  ) {
    const bevel = Math.min(0.045, length / 4, (radius - bore) / 4),
      half = length / 2;
    const section = [
      [bore, -half],
      [radius - bevel, -half],
      [radius, -half + bevel],
      [radius, half - bevel],
      [radius - bevel, half],
      [bore, half],
      [bore, -half],
    ].map(([r, z]) => new Vector2(r, z));
    const mesh = new Mesh(new LatheGeometry(section, 64), material);
    mesh.rotation.z = -Math.PI / 2;
    mesh.position.x = x;
    parent.add(mesh);
    return mesh;
  }
  function ring(parent: Group, x: number, r: number, thickness: number, material: Material) {
    const mesh = new Mesh(new TorusGeometry(r, thickness, 8, 80), material);
    mesh.rotation.y = Math.PI / 2;
    mesh.position.x = x;
    parent.add(mesh);
  }
  function block(
    parent: Group,
    x: number,
    y: number,
    z: number,
    w: number,
    h: number,
    d: number,
    material: Material,
  ) {
    const mesh = new Mesh(new BoxGeometry(w, h, d), material);
    mesh.position.set(x, y, z);
    parent.add(mesh);
    return mesh;
  }
  function around(parent: Group, count: number, build: (station: Group, i: number) => void) {
    for (let i = 0; i < count; i++) {
      const station = new Group();
      station.rotation.x = (tau * i) / count;
      parent.add(station);
      build(station, i);
    }
  }
  function bolts(parent: Group, x: number, radius: number, n = 10) {
    const head = new CylinderGeometry(0.085, 0.085, 0.09, 6);
    const socket = new CylinderGeometry(0.04, 0.04, 0.095, 6);
    around(parent, n, (station) => {
      for (const geometry of [head, socket]) {
        const mesh = new Mesh(geometry, geometry === head ? polished : dark);
        mesh.position.set(x, radius, 0);
        mesh.rotation.z = Math.PI / 2;
        station.add(mesh);
      }
    });
  }

  // Swept, twisted blades built from a curved surface shared by all stations.
  function wheel(
    parent: Group,
    x: number,
    root: number,
    tip: number,
    count: number,
    width: number,
    sweep: number,
    material: Material,
    shape: 'fan' | 'prop' | 'vane' = 'fan',
  ) {
    const positions: number[] = [],
      indices: number[] = [];
    const steps = 14,
      slices = 5;
    for (let i = 0; i <= steps; i++) {
      const t = i / steps,
        radius = root + t * (tip - root);
      const twist = 0.26 + 0.78 * (1 - t);
      const chord =
        width * (shape === 'prop' ? 0.13 + 0.95 * Math.sin(Math.PI * t ** 1.5) ** 0.52 : 0.45 + 0.55 * t);
      for (let j = 0; j <= slices; j++) {
        const u = j / slices - 0.5;
        const axial = shape === 'vane' ? width * u : chord * (u * Math.sin(twist) + 0.13 * (1 - 4 * u * u));
        const angle = sweep * t * t + (shape === 'vane' ? 0 : (chord * u * Math.cos(twist)) / radius);
        positions.push(axial, Math.cos(angle) * radius, Math.sin(angle) * radius);
        const k = i * (slices + 1) + j;
        if (i && j) indices.push(k - slices - 2, k - slices - 1, k, k - slices - 2, k, k - 1);
      }
    }
    const geometry = new BufferGeometry();
    geometry.setAttribute('position', new Float32BufferAttribute(positions, 3));
    geometry.setIndex(indices);
    geometry.computeVertexNormals();
    around(parent, count, (g,i) => {
      if (model !== 'compressor' && shape !== 'vane') {
        const code = model === 'radiator-fan' ? 'V' : model === 'generator' ? 'T' : 'D';
        tag(g, (shape === 'prop' ? 'Propeller blade ' : 'Fan blade ') + (i+1), code);
      }
      const blade = new Mesh(geometry, material);
      blade.position.x = x;
      g.add(blade);
    });
  }
  function taper(parent: Group, x: number, length: number, front: number, back: number, material: Material) {
    const mesh = new Mesh(new CylinderGeometry(back, front, length, 48), material);
    mesh.rotation.z = -Math.PI / 2;
    mesh.position.x = x;
    parent.add(mesh);
  }
  function gear(parent: Group, x: number, r: number, n: number, material: Material) {
    sleeve(parent, x, 0.5, r, 0.21, material);
    sleeve(parent, x - 0.27, 0.14, r * 0.55, 0.21, gunmetal);
    sleeve(parent, x - 0.43, 0.38, 0.24, 0.1, silver);
    ring(parent, x - 0.25, r * 0.78, 0.025, dark);
    around(parent, n, (g) => block(g, x, r, 0, 0.48, 0.17, (3.1 * r) / n, material));
    around(parent, 6, (g) => (sleeve(g, x - 0.26, 0.035, 0.073, 0, dark).position.y = 0.66 * r));
  }
  function foot(parent: Group, x: number, y: number, length: number, width: number) {
    block(parent, x, y, 0, length, 0.16, width, gunmetal);
    for (const side of [-1, 1]) {
      block(parent, x, y - 0.15, side * width * 0.37, length - 0.2, 0.18, 0.25, dark);
      for (const end of [-1, 1]) {
        const pad = upright(parent, x + end * (length / 2 - 0.18), y + 0.1, side * (width / 2 - 0.16));
        sleeve(pad, 0, 0.12, 0.096, 0.038, silver);
      }
    }
  }
  function motor(parent: Group, length: number, radius: number, material: Material) {
    sleeve(parent, 0, length, radius, 0.3, material);
    around(parent, 32, (g) => block(g, 0, radius, 0, length - 0.22, 0.18, 0.05, material));
    for (const x of [-length / 2, length / 2]) {
      sleeve(parent, x, 0.2, radius + 0.11, 0.3, gunmetal);
      ring(parent, x - 0.09, radius + 0.06, 0.028, silver);
      bolts(parent, x - 0.12, radius - 0.04, 8);
    }
  }
  function spindle() {
    yaw = 0.98;
    sleeve(body, 0.55, 2.12, 1.37, 0.59, gunmetal);
    for (const x of [-0.4, 0.27, 0.92, 1.53]) {
      sleeve(body, x, 0.22, 1.51, 0.61, silver);
      ring(body, x - 0.09, 1.49, 0.022, polished);
    }
    sleeve(shaft, 0.1, 4.65, 0.52, 0.22, polished);
    sleeve(shaft, -1.89, 0.24, 0.58, 0.21, gunmetal);
    sleeve(shaft, 1.95, 0.27, 0.67, 0.45, brass);
    tag(sleeve(body, -0.93, 0.91, 1.79, 1.4, silver),'Outer bearing race','T');
    tag(sleeve(shaft, -0.99, 1.02, 0.82, 0.52, polished),'Inner bearing race','V');
    sleeve(body, -0.58, 0.08, 1.4, 0.82, dark);
    ring(body, -1.38, 1.46, 0.04, brass);
    ring(shaft, -1.5, 0.78, 0.03, brass);
    ring(shaft, -1.04, 1.11, 0.12, brass);
    const ball = new SphereGeometry(0.285, 24, 16);
    around(shaft, 12, (station,i) => {
      tag(station,'Bearing ball '+(i+1),'V');
      const mesh = new Mesh(ball, polished);
      mesh.position.set(-1.24, 1.11, 0);
      station.add(mesh);
    });
    sleeve(cover, -1.48, 0.2, 1.83, 1.43, gunmetal);
    bolts(cover, -1.6, 1.64, 12);
    ring(cover, -1.59, 1.49, 0.037, indicator);
  }
  function driveMotor() {
    yaw = 0.62;
    motor(body, 3.12, 1.21, paint);
    sleeve(body, 1.88, 0.6, 1.22, 0.25, dark);
    around(body, 26, (g) => block(g, 1.93, 1.21, 0, 0.43, 0.045, 0.11, gunmetal));
    sleeve(shaft, -1.9, 2.68, 0.34, 0.1, polished);
    block(shaft, -2.77, 0.34, 0, 0.74, 0.07, 0.105, gunmetal);
    sleeve(cover, -1.85, 0.43, 0.87, 0.34, silver);
    sleeve(cover, -2.08, 0.1, 0.57, 0.34, gunmetal);
    ring(cover, -2.13, 0.48, 0.035, indicator);
    bolts(cover, -2.08, 0.73, 6);
    tag(block(body, -0.18, 1.43, 0, 1.32, 0.72, 1.14, paint),'Terminal box','I');
    tag(block(body, -0.18, 1.82, 0, 1.42, 0.11, 1.23, gunmetal),'Terminal box','I');
    for (const x of [-0.48, 0.12]) {
      const plug = group(body, x, 1.47, 0.63);
      plug.rotation.y = -Math.PI / 2;
      sleeve(plug, 0, 0.24, 0.15, 0.075, brass);
    }
    for (const z of [-0.76, 0.76]) {
      block(body, 0, -1.08, z, 2.5, 0.61, 0.29, paint);
      block(body, 0, -1.39, z, 3.3, 0.18, 0.65, paint);
    }
    block(body, 0.34, 0.05, 1.32, 1.21, 0.55, 0.05, silver);
    for (let i = 0; i < 4; i++) block(body, 0.34, 0.19 - i * 0.092, 1.36, 0.86, 0.032, 0.022, dark);
  }
  function referenceGauge() {
    yaw = 0.38;
    tilt = 0.22;
    travel.set(0, 0, 1.1);
    foot(body, 0, -1.92, 3.68, 2.15);
    block(body, 0, -1.72, 0, 3.52, 0.24, 2.01, black);
    const post = upright(body, 1.32, 0, -0.5);
    sleeve(post, 0.2, 3.78, 0.137, 0, polished);
    sleeve(post, -1.37, 0.45, 0.34, 0, gunmetal);
    block(body, 0.55, 1.24, -0.5, 1.96, 0.3, 0.35, gunmetal);
    sleeve(post, 1.24, 0.44, 0.32, 0, paint);
    for (let i = 0; i < 3; i++)
      block(body, -0.43, -1.48 + i * 0.26, 0.12, 1.24, 0.25, 1.07, i === 1 ? gunmetal : silver);
    const probe = upright(body, -0.43, -0.32, 0.12);
    tag(probe,'Measuring probe','D');
    sleeve(probe, 0.1, 0.65, 0.155, 0, gunmetal);
    sleeve(probe, -0.33, 0.52, 0.061, 0, polished);
    sleeve(probe, 0.02, 0.14, 0.164, 0, brass);
    const dial = group(body, -0.43, 1.01, 0.12),
      bezel = group(cover, -0.43, 1.01, 0.12);
    dial.rotation.y = bezel.rotation.y = Math.PI / 2;
    tag(dial,'Dial indicator','D');
    sleeve(dial, 0, 0.71, 1.02, 0, gunmetal);
    sleeve(dial, -0.38, 0.07, 0.98, 0, ceramic);
    around(dial, 60, (g, i) =>
      block(g, -0.424, 0.807, 0, 0.02, i % 5 === 0 ? 0.17 : 0.083, i % 5 === 0 ? 0.04 : 0.018, dark),
    );
    const pointer = group(dial);
    pointer.rotation.x = 0.6;
    block(pointer, -0.47, 0.22, 0, 0.045, 1.04, 0.046, accent);
    sleeve(dial, -0.49, 0.08, 0.11, 0, brass);
    sleeve(bezel, -0.41, 0.28, 1.1, 0.94, silver);
    ring(bezel, -0.56, 1.01, 0.035, indicator);
    sleeve(upright(body, -0.43, 2.17, 0.12), 0, 0.22, 0.19, 0, gunmetal);
  }
  function cameraHead() {
    yaw = 0.94;
    tilt = 0.27;
    block(body, 0.83, 0.17, 0, 2.55, 1.88, 1.88, enamel);
    for (const x of [-0.49, 2.13]) block(body, x, 0.17, 0, 0.14, 2.02, 2.02, gunmetal);
    for (let i = 0; i < 10; i++) block(body, -0.19 + 0.21 * i, 1.15, 0, 0.1, 0.12, 1.76, silver);
    for (const z of [-1.07, 1.07]) {
      block(body, 0.92, -0.55, z, 0.64, 2.17, 0.17, silver);
      const joint = group(body, 0.92, 0.21, z);
      joint.rotation.y = Math.PI / 2;
      sleeve(joint, 0, 0.39, 0.34, 0.11, gunmetal);
    }
    foot(body, 0.92, -1.66, 2.34, 2.59);
    const lens = group(body, 0, 0.17),
      lamp = group(cover, 0, 0.17);
    tag(lens,'Optical lens','Q');
    sleeve(lens, -1.41, 1.7, 0.77, 0.43, black);
    for (const x of [-0.79, -1.28, -1.62, -2.12]) {
      sleeve(lens, x, 0.18, 0.84, 0.64, gunmetal);
      ring(lens, x - 0.09, 0.8, 0.018, silver);
    }
    sleeve(lens, -2.15, 0.16, 0.66, 0, glass);
    ring(lens, -2.23, 0.48, 0.025, enamel);
    ring(lens, -2.23, 0.32, 0.023, black);
    sleeve(lamp, -2.23, 0.24, 1.09, 0.73, dark);
    ring(lamp, -2.36, 1.07, 0.028, polished);
    ring(lamp, -2.36, 0.77, 0.024, indicator);
    around(lamp, 24, (g) => (sleeve(g, -2.36, 0.05, 0.072, 0, ceramic).position.y = 0.916));
    pipe(body, 0.078, black, [2.19, 0.59, 0.2], [2.63, 0.4, 0.2], [2.54, -0.88, 0.14], [1.89, -1.46, 0]);
  }

  function impeller(rotor: Group, x: number, size: number, metal: Material) {
    const parent=tag(group(rotor),'Impeller','P');
    sleeve(parent, x + 0.27, 0.11, size, 0.13, metal);
    wheel(parent, x, 0.25, size, 9, 0.45, -0.98, metal, 'vane');
    sleeve(parent, x - 0.12, 0.39, 0.34, 0, polished);
    sleeve(parent, x - 0.34, 0.12, 0.18, 0.07, brass);
  }
  function supplyPump() {
    yaw = 0.88;
    foot(body, 0.1, -1.66, 5.29, 2.29);
    const drive = group(body, 1.44, -0.14);
    tag(drive,'Pump drive','V');
    motor(drive, 1.97, 0.86, gunmetal);
    block(drive, 0.04, -1.08, 0, 1.69, 0.74, 1.13, paint);
    sleeve(shaft, 0.11, 1.44, 0.4, 0.1, polished);
    sleeve(shaft, 0.1, 0.4, 0.59, 0.31, brass);
    const pump = group(body, 0, -0.14);
    sleeve(pump, -0.94, 1.1, 1.43, 0.27, paint);
    sleeve(cover, -1.74, 0.59, 1.52, 1.15, paint).position.y = -0.14;
    const face = group(cover, 0, -0.14);
    ring(face, -2.05, 1.2, 0.035, indicator);
    bolts(face, -2.08, 1.36, 12);
    shaft.position.y = -0.14;
    impeller(shaft, -1.81, 1.14, brass);
    const outlet = upright(pump, -1.15, 1.43, 0.62);
    tag(outlet,'Discharge port','P');
    sleeve(outlet, 0, 1.52, 0.44, 0.3, paint);
    sleeve(outlet, 0.73, 0.2, 0.67, 0.3, silver);
    ring(outlet, 0.83, 0.39, 0.03, brass);
    bolts(outlet, 0.86, 0.54, 6);
    block(pump, -1.14, -1.22, 0, 1.28, 0.51, 1.47, paint);
  }
  function coolantPump() {
    yaw = 1.02;
    tilt = 0.59;
    sleeve(body, 0, 1.26, 1.31, 0.25, silver);
    sleeve(body, 0.88, 0.64, 0.82, 0.26, gunmetal);
    sleeve(shaft, 1.45, 1.46, 0.29, 0, polished);
    sleeve(shaft, 1.84, 0.83, 1.38, 0.26, black);
    for (let i = 0; i < 7; i++) ring(shaft, 1.51 + i * 0.11, 1.37, 0.044, gunmetal);
    sleeve(cover, -0.96, 0.69, 1.46, 1.18, silver);
    ring(cover, -1.31, 1.22, 0.036, indicator);
    around(cover, 5, (g) => {
      block(g, -0.83, 1.42, 0, 0.41, 0.52, 0.53, silver);
      sleeve(g, -0.91, 0.56, 0.28, 0.13, polished).position.y = 1.73;
      block(g, -0.46, 1.29, 0, 1.11, 0.31, 0.07, gunmetal);
    });
    impeller(shaft, -0.96, 1.15, gunmetal);
    const tube = group(body, -0.04, 0.36, 1.86);
    tag(tube,'Outlet pipe','P');
    tube.rotation.y = -1.19;
    sleeve(tube, 0, 1.72, 0.45, 0.31, silver);
    for (const x of [0.51, 0.73]) ring(tube, x, 0.45, 0.05, gunmetal);
  }
  function circulationPump() {
    yaw = 0.65;
    tilt = 0.36;
    travel.set(0, 1.33, 0);
    const volute = upright(body, 0, -0.95);
    sleeve(volute, 0, 1.39, 1.29, 0, brass);
    ring(volute, -0.55, 1.28, 0.056, copper);
    for (const x of [-1, 1]) {
      sleeve(volute, x * 0.63, 0.16, 1.37, 0, gunmetal);
      sleeve(body, x * 1.75, 1.77, 0.48, 0.32, brass).position.y = -0.95;
      const flange = group(body, 2.54 * x, -0.95);
      if (x > 0) flange.rotation.y = Math.PI;
      sleeve(flange, 0, 0.22, 0.77, 0.32, brass);
      bolts(flange, -0.13, 0.61, 8);
      ring(flange, -0.11, 0.39, 0.03, silver);
    }
    foot(body, 0, -1.79, 2.78, 2.12);
    const column = upright(cover, 0, 1.39);
    motor(column, 1.78, 0.92, paint);
    sleeve(column, 1.08, 0.38, 0.83, 0.13, dark);
    ring(column, -0.91, 1.04, 0.037, indicator);
    for (const z of [-0.75, 0.75]) block(body, 0, 0.11, z, 1.12, 0.93, 0.18, gunmetal);
    const spindle = upright(body);
    const hub = group(spindle);
    tag(hub,'Motor coupling','V');
    rotors.push({ node: hub, axis: 'x', factor: 1 });
    sleeve(hub, 0.25, 1.3, 0.26, 0, polished);
    sleeve(hub, 0.08, 0.42, 0.49, 0.23, brass);
  }
  function radiator() {
    yaw = 1.12;
    tilt = 0.21;
    for (const side of [-1, 1]) {
      block(cover, 0, 2 * side, 0, 0.83, 0.21, 4.2, black);
      block(cover, 0, 0, 2 * side, 0.83, 3.91, 0.21, black);
      for (const s of [-1, 1])
        sleeve(cover, -0.28, 0.38, 0.18, 0.082, silver).position.set(-0.28, side * 1.91, s * 1.91);
    }
    sleeve(cover, 0, 0.79, 2.03, 1.86, gunmetal);
    ring(cover, -0.41, 1.9, 0.034, indicator);
    around(body, 5, (g) => block(g, 0.56, 1.1, 0, 0.2, 1.89, 0.13, black));
    sleeve(body, 0.68, 0.77, 0.65, 0.21, gunmetal);
    wheel(shaft, 0, 0.34, 1.81, 8, 1.13, 0.57, paint);
    sleeve(shaft, -0.23, 0.58, 0.57, 0, silver);
    sleeve(shaft, -0.56, 0.15, 0.4, 0, dark);
    bolts(shaft, -0.65, 0.29, 5);
  }
  function diesel() {
    yaw = 0.66;
    tilt = 0.46;
    travel.set(0, 1.24, 0);
    block(body, 0, -0.55, 0, 4.19, 1.65, 1.54, gunmetal);
    block(body, 0, -1.62, 0, 3.64, 0.55, 1.36, black);
    for (const side of [-1, 1]) {
      const bank = group(body),
        head = group(cover);
      bank.rotation.x = head.rotation.x = side * 0.68;
      block(bank, 0, 0.91, 0, 3.85, 1.65, 1.07, silver);
      block(head, 0, 1.98, 0, 4, 0.55, 1.21, paint);
      block(head, 0, 2.28, 0, 3.6, 0.09, 0.93, gunmetal);
      for (let i = 0; i < 4; i++) {
        const x = i - 1.5;
        sleeve(upright(bank, x, 1.8), 0, 0.18, 0.37, 0.27, gunmetal);
        block(head, x, 2.34, 0, 0.61, 0.07, 0.51, paint);
        pipe(
          body,
          0.131,
          brass,
          [x, 0.44, side * 1.03],
          [x, 0.35, side * 1.5],
          [x + 0.17, -0.12, side * 1.61],
          [x + 0.36, -0.29, side * 1.53],
        );
      }
      sleeve(body, 0.21, 4.6, 0.2, 0.14, dark).position.z = side * 1.55;
      const pulley = group(body, -2.23, 0, side * 0.92);
      sleeve(pulley, 0, 0.37, 0.44, 0.1, gunmetal);
      bolts(pulley, -0.21, 0.3, 5);
      rotors.push({ node: pulley, axis: 'x', factor: 1.35 });
    }
    shaft.position.y = -0.71;
    sleeve(shaft, -2.25, 0.41, 0.63, 0.18, dark);
    const drive = group(shaft, -2.46);
    bolts(drive, -0.03, 0.4, 6);
    ring(drive, 0, 0.58, 0.05, indicator);
    sleeve(body, 0, 3.86, 0.33, 0.24, silver).position.y = 1.02;
  }
  function transmission() {
    yaw = 1.01;
    tilt = 0.47;
    block(body, 0.84, 0, 0, 0.4, 2.69, 4.39, gunmetal);
    block(body, -0.12, -1.36, 0, 2.46, 0.23, 4.57, paint);
    for (const z of [-2.15, 2.15]) block(body, -0.13, -0.22, z, 2.4, 2.04, 0.14, paint);
    const small = group(body, -0.32, 0, 1.18);
    tag(small,'Driven gear','D');
    shaft.position.set(-0.32, 0, -0.76);
    gear(shaft, 0, 1.16, 30, brass);
    gear(small, 0, 0.78, 20, silver);
    rotors.push({ node: small, axis: 'x', factor: -1.5 });
    for (const z of [-0.76, 1.18]) {
      sleeve(body, 0.4, 0.86, 0.46, 0.23, silver).position.z = z;
      sleeve(cover, -1.18, 0.18, 0.51, 0.25, gunmetal).position.z = z;
      const cap = group(cover, -1.29, 0, z);
      bolts(cap, 0, 0.381, 6);
      ring(cap, 0, 0.49, 0.025, indicator);
    }
    block(cover, -1.17, 0, 0.25, 0.12, 0.26, 1.12, paint);
  }
  function tube() {
    yaw = 0.47;
    tilt = 0.27;
    tag(sleeve(body, 0, 6.56, 0.41, 0.318, gunmetal),'Inner tube','W');
    sleeve(body, 1.87, 2.8, 0.59, 0.32, dark);
    for (const x of [-1.81, 1.81]) {
      block(body, x, -0.56, 0, 0.63, 1.14, 1.3, paint);
      foot(body, x, -1.15, 0.96, 2.05);
      sleeve(body, x, 0.67, 0.76, 0.41, silver);
    }
    sleeve(cover, -2.95, 0.76, 0.55, 0.317, silver);
    ring(cover, -3.34, 0.48, 0.035, indicator);
    for (const x of [-2.67, 0.49, 2.76]) sleeve(body, x, 0.21, 0.64, 0.4, brass);
    block(body, 0.5, 0.69, 0, 0.6, 0.38, 0.59, gunmetal);
    block(body, 0.5, 0.9, 0, 0.43, 0.05, 0.42, indicator);
  }

  function cooler() {
    yaw = 0.52;
    tilt = 0.3;
    travel.set(0, 0, 1.35);
    block(body, 0, 0, 0, 3.89, 2.57, 1.52, dark);
    for (let i = 0; i < 30; i++) block(body, -1.87 + i * 0.129, 0, 0, 0.045, 2.64, 1.7, silver);
    for (let i = 0; i < 8; i++) {
      const y = i * 0.307 - 1.08;
      tag(sleeve(body, 0, 4.3, 0.07, 0, copper),'Cooling tubes','P').position.set(0, y, 0.88);
      const s = i % 2 === 0 ? 1 : -1;
      if (i < 7)
        pipe(
          body,
          0.07,
          copper,
          [2.13 * s, y, 0.88],
          [2.32 * s, y + 0.05, 0.88],
          [2.32 * s, y + 0.26, 0.88],
          [2.13 * s, y + 0.307, 0.88],
        );
    }
    for (const side of [-1, 1]) {
      block(body, 0, side * 1.38, 0, 4.32, 0.17, 1.95, gunmetal);
      block(body, 2.06 * side, 0, 0, 0.29, 2.72, 1.57, paint);
      sleeve(upright(body, side * 1.88, 1.68), 0, 0.49, 0.235, 0.16, brass);
      block(cover, side * 2.02, 0, 0.98, 0.14, 2.74, 0.11, gunmetal);
      block(cover, 0, side * 1.29, 0.98, 4, 0.16, 0.11, gunmetal);
    }
    for (let i = -6; i <= 6; i++) block(cover, i * 0.286, 0, 0.99, 0.048, 2.55, 0.09, gunmetal);
    block(cover, 0, 1.29, 1.05, 1.4, 0.065, 0.025, indicator);
  }
  function compressor() {
    yaw = 0.47;
    tilt = 0.36;
    sleeve(shaft, 0, 5.95, 0.39, 0.14, polished);
    for (let i = 0; i < 6; i++) {
      const x = -1.95 + i * 0.77,
        r = 1.65 - 0.138 * i;
      sleeve(shaft, x, 0.7, 0.56 + i * 0.025, 0.37, gunmetal);
      ring(shaft, x - 0.32, 0.55 + i * 0.026, 0.039, brass);
      wheel(tag(group(shaft),'Compressor stage '+(i+1),'P'), x, 0.52, r, 19 + i * 2, 0.31, -0.15, i % 2 === 0 ? silver : polished);
    }
    taper(shaft, -2.65, 0.88, 0.17, 0.56, silver);
    sleeve(cover, -2.03, 0.67, 1.86, 1.69, gunmetal);
    ring(cover, -2.38, 1.72, 0.04, indicator);
    sleeve(body, 2.42, 0.41, 1.1, 0.4, gunmetal);
    bolts(body, 2.17, 0.96, 12);
  }
  function turbofan() {
    yaw = 0.98;
    tilt = 0.24;
    sleeve(cover, -1.44, 1.78, 1.94, 1.68, gunmetal);
    ring(cover, -2.32, 1.83, 0.134, silver);
    ring(cover, -2.4, 1.73, 0.028, indicator);
    sleeve(body, -1.21, 0.86, 1.68, 0.38, dark);
    wheel(shaft, -1.99, 0.34, 1.69, 24, 0.4, -0.43, silver);
    taper(shaft, -2.38, 0.84, 0.09, 0.43, polished);
    ring(shaft, -2.24, 0.318, 0.026, brass);
    taper(body, -0.14, 1.07, 1.86, 1.29, gunmetal);
    sleeve(body, 1.24, 1.98, 1.19, 0.45, dark);
    for (const x of [0.43, 1.84, 2.22]) sleeve(body, x, 0.18, 1.36, 1.06, silver);
    around(body, 18, (g) => (sleeve(g, 1.11, 1.23, 0.129, 0.06, gunmetal).position.y = 1.18));
    for (const x of [0.72, 1.57]) ring(body, x, 1.31, 0.035, brass);
    taper(body, 2.63, 0.77, 1.22, 0.89, gunmetal);
    sleeve(body, 3.05, 0.24, 0.91, 0.74, dark);
    sleeve(shaft, 3.03, 0.34, 0.59, 0, silver);
    around(body, 10, (g) =>
      pipe(g, 0.037, polished, [-1, 1.93, 0], [-0.51, 1.94, 0], [0.55, 1.42, 0.25], [1.85, 1.37, 0.21]),
    );
  }
  function rotorDrive() {
    yaw = 0.63;
    tilt = 0.51;
    travel.set(0, 1.52, 0);
    const box = upright(body, 0, -0.48),
      mast = group(box),
      lid = upright(cover, 0, -0.48);
    rotors.push({ node: mast, axis: 'x', factor: 0.46 });
    tag(mast,'Rotor mast','D');
    sleeve(box, 0, 1.21, 1.55, 0, gunmetal);
    around(box, 16, (g) => block(g, 0, 1.57, 0, 1.05, 0.21, 0.083, silver));
    sleeve(box, 0.54, 0.21, 1.74, 0.38, silver);
    gear(mast, 0.91, 1.32, 30, brass);
    sleeve(lid, 1.26, 0.26, 1.61, 0.46, paint);
    bolts(lid, 1.41, 1.42, 14);
    ring(lid, 1.4, 0.76, 0.055, indicator);
    sleeve(mast, 2.13, 2.13, 0.37, 0.16, polished);
    sleeve(mast, 2.98, 0.35, 0.7, 0.36, gunmetal);
    around(mast, 4, (g) => block(g, 3.02, 0.83, 0, 0.22, 0.88, 0.27, silver));
    sleeve(body, -1.72, 1.33, 0.52, 0.28, paint).position.y = -0.5;
    shaft.position.y = -0.5;
    sleeve(shaft, -2.64, 0.87, 0.28, 0.17, polished);
    sleeve(shaft, -2.97, 0.23, 0.54, 0.17, gunmetal);
    bolts(shaft, -3.12, 0.4, 6);
    foot(body, 0, -1.21, 3.23, 2.19);
  }
  function electronics(rack: boolean) {
    travel.set(0, 0, 1.25);
    yaw = rack ? 0.39 : 0.61;
    tilt = rack ? 0.19 : 0.37;
    const w = rack ? 3.7 : 4.5,
      h = rack ? 3.83 : 2.17,
      d = rack ? 1.86 : 2.7;
    block(body, 0, 0, -0.26, w, h, d - 0.52, gunmetal);
    block(body, 0, 0, d / 2 - 0.5, w - 0.17, h - 0.17, 0.05, black);
    for (let i = 0; i < 12; i++) {
      const x = ((i - 5.5) * w) / 13;
      tag(block(body, x, 0, d / 2 - 0.27, 0.06, h - 0.28, 0.43, paint),'Circuit boards','D');
      for (const y of [-0.3, 0.3]) block(body, x, y, d / 2 - 0.09, 0.11, 0.33, 0.11, brass);
    }
    if (rack) {
      for (let i = 0; i < 5; i++) {
        const y = (2 - i) * 0.73;
        block(cover, 0, y, d / 2, w - 0.13, 0.68, 0.19, i < 2 ? enamel : dark);
        for (const x of [-1.58, 1.58]) block(cover, x, y, d / 2 + 0.19, 0.12, 0.51, 0.23, silver);
        for (let j = 0; j < 9; j++) block(cover, -1.32 + j * 0.147, y, d / 2 + 0.1, 0.065, 0.36, 0.03, black);
        for (let j = 0; j < 4; j++)
          block(
            cover,
            0.19 + j * 0.2,
            y + 0.12,
            d / 2 + 0.1,
            0.12,
            0.07,
            0.036,
            j === i % 4 ? indicator : brass,
          );
        block(cover, 1.07, y, d / 2 + 0.11, 0.46, 0.32, 0.04, glass);
      }
      foot(body, 0, -2, w + 0.32, d + 0.29);
    } else {
      for (let i = 0; i < 20; i++) block(body, -2.1 + i * 0.219, h / 2, 0, 0.079, 0.29, d - 0.17, gunmetal);
      block(cover, 0, 0, d / 2, w - 0.07, h - 0.1, 0.17, paint);
      for (const x of [-1.98, 1.98]) {
        pipe(
          cover,
          0.072,
          silver,
          [x, -0.74, d / 2],
          [x, -0.59, d / 2 + 0.42],
          [x, 0.59, d / 2 + 0.42],
          [x, 0.74, d / 2],
        );
      }
      for (const x of [-1.05, 0, 1.05]) {
        const socket = group(cover, x, 0.13, d / 2 + 0.2);
        socket.rotation.y = Math.PI / 2;
        sleeve(socket, 0, 0.36, 0.43, 0.345, silver);
        sleeve(socket, 0.06, 0.17, 0.35, 0, black);
        around(socket, 10, (g) => (sleeve(g, -0.07, 0.24, 0.037, 0, brass).position.y = 0.22));
        block(cover, x, -0.62, d / 2 + 0.092, 0.38, 0.085, 0.046, indicator);
      }
      for (let i = 0; i < 10; i++) block(body, -w / 2, i * 0.173 - 0.76, -0.17, 0.083, 0.071, d - 0.7, dark);
    }
  }
  function generator() {
    yaw = 0.56;
    tilt = 0.37;
    foot(body, 0, -1.51, 5.68, 2.32);
    const rotor = group(body, -0.46);
    motor(rotor, 2.42, 1.18, enamel);
    around(body, 24, (g) => (sleeve(g, -1.97, 0.68, 0.122, 0, copper).position.y = 1));
    sleeve(cover, -2.38, 0.27, 1.28, 0.95, silver);
    bolts(cover, -2.54, 1.12, 12);
    ring(cover, -2.52, 0.97, 0.035, indicator);
    wheel(shaft, -2.26, 0.35, 0.97, 13, 0.4, 0.27, gunmetal);
    sleeve(shaft, -2.47, 0.68, 0.38, 0.12, polished);
    sleeve(body, 1.28, 1.02, 0.95, 0.18, gunmetal);
    block(body, 2.04, 0, 0, 1.02, 2.8, 2.07, enamel);
    for (let i = 0; i < 8; i++) block(body, 2.04, -0.77 + i * 0.18, 1.05, 0.81, 0.075, 0.07, dark);
    block(body, -0.44, 1.42, 0, 1.86, 0.87, 1.3, gunmetal);
    block(body, -0.44, 1.48, 0.67, 1.43, 0.42, 0.05, silver);
    for (const z of [-0.32, 0.32])
      pipe(body, 0.086, black, [0.5, 1.51, z], [1.03, 1.43, z], [1.33, 0.87, z], [1.62, 0.71, z]);
    block(body, -0.39, -1.21, 0, 2.2, 0.44, 1.67, dark);
  }
  function propeller() {
    yaw = 1.08;
    tilt = 0.19;
    sleeve(body, 1.51, 3.21, 0.54, 0.31, gunmetal);
    sleeve(body, 0.51, 0.31, 0.79, 0.33, silver);
    sleeve(body, 2.59, 0.41, 0.81, 0.32, paint);
    sleeve(shaft, -0.71, 2.97, 0.31, 0.12, polished);
    sleeve(shaft, -1.02, 1.38, 0.56, 0.28, brass);
    wheel(shaft, -1.09, 0.43, 2.15, 5, 1.58, 1.08, brass, 'prop');
    taper(cover, -1.98, 0.7, 0.2, 0.55, brass);
    ring(cover, -1.71, 0.52, 0.04, indicator);
    sleeve(cover, -2.34, 0.12, 0.21, 0.09, polished);
    bolts(body, 0.32, 0.675, 8);
  }
  function gasTurbine() {
    yaw = 0.61;
    tilt = 0.4;
    foot(body, 0, -1.64, 5.82, 2.36);
    for (const x of [-1.86, 1.97]) block(body, x, -1.26, 0, 0.47, 0.64, 1.57, gunmetal);
    sleeve(cover, -2.1, 1.21, 1.46, 1.18, paint);
    ring(cover, -2.72, 1.21, 0.044, indicator);
    bolts(cover, -2.75, 1.34, 16);
    wheel(shaft, -2.35, 0.33, 1.17, 18, 0.32, 0.18, silver);
    sleeve(shaft, -2.33, 0.64, 0.38, 0.11, gunmetal);
    sleeve(body, -1.21, 1.43, 1.12, 0.39, gunmetal);
    sleeve(body, 0.41, 2, 0.84, 0.27, black);
    around(body, 10, (g) => {
      sleeve(g, 0.27, 1.83, 0.29, 0.12, brass).position.y = 1.05;
      for (const x of [-0.39, 0.91]) sleeve(g, x, 0.15, 0.32, 0.11, silver).position.y = 1.05;
      pipe(g, 0.055, gunmetal, [0.1, 1.27, 0], [0.31, 1.49, 0], [1.52, 1.51, 0], [1.74, 1.18, 0]);
    });
    sleeve(body, 1.77, 1.08, 1.28, 0.47, dark);
    sleeve(body, 2.59, 0.85, 0.64, 0.28, polished);
    const exhaust = upright(body, 1.82, 1.48);
    tag(exhaust,'Exhaust','H');
    sleeve(exhaust, 0, 1.14, 0.63, 0.49, gunmetal);
    sleeve(exhaust, 0.54, 0.15, 0.79, 0.48, silver);
    bolts(exhaust, 0.64, 0.66, 8);
  }
  function sensor() {
    // An unrecognised component gets a neutral instrument, never a guessed bearing.
    sleeve(body, 0, 2.81, 0.86, 0, gunmetal);
    sleeve(cover, -1.51, 0.38, 0.94, 0.68, silver);
    ring(cover, -1.72, 0.78, 0.05, indicator);
    sleeve(body, -1.43, 0.12, 0.72, 0, glass);
    sleeve(body, 1.67, 0.61, 0.53, 0.16, brass);
    pipe(body, 0.15, black, [1.93, 0, 0], [2.53, 0, 0], [2.99, -0.56, 0.2], [3.09, -1.19, 0.47]);
  }
  const build: Record<EquipmentModel, () => void> = {
    'coolant-pump': coolantPump,
    'radiator-fan': radiator,
    'diesel-engine': diesel,
    gearbox: transmission,
    'wear-tube': tube,
    'spindle-bearing': spindle,
    'drive-motor': driveMotor,
    'dial-reference': referenceGauge,
    'inspection-camera': cameraHead,
    'supply-pump': supplyPump,
    'heat-exchanger': cooler,
    compressor,
    turbofan,
    avionics: () => electronics(false),
    'rotor-drive': rotorDrive,
    'circulation-pump': circulationPump,
    generator,
    propeller,
    'gas-turbine': gasTurbine,
    'systems-rack': () => electronics(true),
    sensor,
  };
  build[model]();
  return { body, shaft, cover, indicator, travel, rotors, yaw, tilt };
}
