type Point = readonly [number, number, number];
type Section = readonly [number, number, number];
type Canvas = CanvasRenderingContext2D;
type Project = (point: Point) => readonly [number, number];

const ink = '#155b48';
const structural = '#3c8070';
const detail = '#699f8e';
const amber = '#ac650c';
const red = '#a52b42';
const edges = [
  [0, 1, 2, 3, 0],
  [4, 5, 6, 7, 4],
  [0, 4],
  [1, 5],
  [2, 6],
  [3, 7],
];

function projector(x: number, y: number, scale: number): Project {
  return ([forward, height, side]) => [
    x + (forward * 0.92 + side * 0.46) * scale,
    y + (forward * -0.2 - height * 0.89 + side * 0.31) * scale,
  ];
}

function line(ctx: Canvas, coords: readonly (readonly [number, number])[], color = ink, width = 1) {
  if (!coords.length) return;
  ctx.beginPath();
  ctx.moveTo(...coords[0]);
  for (const p of coords.slice(1)) ctx.lineTo(...p);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.stroke();
}

function wire(ctx: Canvas, p: Project, points: readonly Point[], color = ink, width = 1) {
  line(ctx, points.map(p), color, width);
}

function panel(ctx: Canvas, p: Project, points: readonly Point[], fill = '#d8eee677') {
  const outline = points.map(p);
  ctx.beginPath();
  ctx.moveTo(...outline[0]);
  for (const v of outline.slice(1)) ctx.lineTo(...v);
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill();
  line(ctx, [...outline, outline[0]], ink, 1.05);
}

function box(ctx: Canvas, p: Project, [x, y, z]: Point, [length, height, depth]: Point, fill = false) {
  const right = x + length;
  const top = y + height;
  const far = z + depth;
  const vertices: Point[] = [
    [x, y, z],
    [right, y, z],
    [right, y, far],
    [x, y, far],
    [x, top, z],
    [right, top, z],
    [right, top, far],
    [x, top, far],
  ];
  if (fill) {
    for (const face of [
      [4, 5, 6, 7],
      [0, 3, 7, 4],
      [3, 2, 6, 7],
    ]) {
      panel(
        ctx,
        p,
        face.map((i) => vertices[i]),
      );
    }
  }
  for (const edge of edges)
    wire(
      ctx,
      p,
      edge.map((i) => vertices[i]),
      structural,
    );
}

function rings(
  ctx: Canvas,
  p: Project,
  sections: readonly Section[],
  centerY = 0,
  centerZ = 0,
  count = 16,
) {
  const frames = sections.map(([x, height, width]) =>
    Array.from({ length: count }, (_, i): Point => {
      const angle = (i * 2 * Math.PI) / count;
      return [x, centerY + Math.cos(angle) * height, centerZ + Math.sin(angle) * width];
    }),
  );
  for (const ring of frames) wire(ctx, p, [...ring, ring[0]], structural, 0.9);
  for (let i = 0; i < count; i += 2)
    wire(
      ctx,
      p,
      frames.map((ring) => ring[i]),
      detail,
      0.8,
    );
}

function shaft(ctx: Canvas, p: Project, start: number, end: number, radius: number, y = 0, z = 0) {
  rings(
    ctx,
    p,
    [
      [start, radius, radius],
      [end, radius, radius],
    ],
    y,
    z,
  );
}

function rotor(ctx: Canvas, p: Project, x: number, y: number, z: number, radius: number, phase: number) {
  shaft(ctx, p, x - 0.07, x + 0.02, radius, y, z);
  shaft(ctx, p, x - 0.1, x + 0.04, radius * 0.18, y, z);
  for (let i = 0; i < 9; i++) {
    const a = (i * 2 * Math.PI) / 9 + phase;
    const tip = a + 0.37;
    panel(
      ctx,
      p,
      [
        [x, y + Math.cos(a) * radius * 0.2, z + Math.sin(a) * radius * 0.2],
        [x, y + Math.cos(tip) * radius * 0.87, z + Math.sin(tip) * radius * 0.87],
        [x, y + Math.cos(tip + 0.13) * radius * 0.94, z + Math.sin(tip + 0.13) * radius * 0.94],
        [x, y + Math.cos(a + 0.15) * radius * 0.26, z + Math.sin(a + 0.15) * radius * 0.26],
      ],
      '#b5dfcf80',
    );
  }
}

function aircraft(ctx: Canvas, p: Project) {
  const hull: Section[] = [
    [-3.75, 0.01, 0.01],
    [-3.27, 0.45, 0.37],
    [-2.5, 0.66, 0.52],
    [-1.5, 0.68, 0.54],
    [-0.5, 0.68, 0.54],
    [0.7, 0.68, 0.54],
    [1.9, 0.65, 0.5],
    [2.7, 0.47, 0.32],
    [3.55, 0.08, 0.07],
  ];
  for (const side of [-1, 1]) {
    panel(ctx, p, [
      [-0.93, 0.04, 0.34 * side],
      [1.1, -0.1, 3.1 * side],
      [1.48, -0.1, 3.1 * side],
      [1.36, 0.04, 0.42 * side],
    ]);
    wire(
      ctx,
      p,
      [
        [0.19, 0.046, 0.52 * side],
        [1.27, -0.09, 2.88 * side],
      ],
      structural,
    );
    panel(ctx, p, [
      [2.3, 0.14, 0.27 * side],
      [3.33, 0.26, 1.28 * side],
      [3.55, 0.26, 1.28 * side],
      [3.27, 0.14, 0.17 * side],
    ]);
    rings(
      ctx,
      p,
      [
        [-0.68, 0.27, 0.27],
        [-0.59, 0.35, 0.32],
        [0.27, 0.33, 0.3],
        [0.49, 0.23, 0.2],
      ],
      -0.26,
      1.3 * side,
    );
    shaft(ctx, p, -0.69, -0.65, 0.19, -0.26, 1.3 * side);
    for (let x = -2; x < 2.4; x += 0.27) {
      panel(ctx, p, [
        [x, 0.19, side * 0.532],
        [x + 0.1, 0.19, side * 0.532],
        [x + 0.1, 0.3, side * 0.51],
        [x, 0.3, side * 0.51],
      ]);
    }
  }
  rings(ctx, p, hull);
  panel(ctx, p, [
    [2.05, 0.42, 0],
    [2.95, 1.84, 0],
    [3.35, 1.84, 0],
    [3.26, 0.23, 0],
  ]);
  wire(
    ctx,
    p,
    [
      [-3.31, 0.31, 0.23],
      [-2.94, 0.49, 0.29],
      [-2.72, 0.45, 0.49],
    ],
    ink,
    1.2,
  );
}

function truck(ctx: Canvas, p: Project) {
  box(ctx, p, [-3.35, 0.37, -0.95], [6.7, 0.36, 1.85], true);
  box(ctx, p, [-1.22, 0.77, -0.95], [4.56, 1.37, 1.9], true);
  box(ctx, p, [-3.29, 0.78, -0.78], [1.82, 1.36, 1.58], true);
  panel(ctx, p, [
    [-3.3, 1.37, 0.6],
    [-3.3, 1.86, 0.6],
    [-3.3, 1.86, -0.56],
    [-3.3, 1.37, -0.56],
  ]);
  panel(ctx, p, [
    [-3.19, 1.33, 0.82],
    [-3.19, 1.85, 0.82],
    [-1.7, 1.85, 0.82],
    [-1.7, 1.33, 0.82],
  ]);
  for (let x = -1; x < 3.25; x += 0.39)
    wire(
      ctx,
      p,
      [
        [x, 0.82, 0.95],
        [x, 2.1, 0.95],
      ],
      detail,
    );
  for (const x of [-2.35, 1.45, 2.65]) {
    const wheel: Project = ([offset, height, radial]) => p([x + radial, height, offset]);
    for (const side of [-0.98, 0.99]) {
      shaft(ctx, wheel, side - 0.17, side + 0.17, 0.48, 0.12);
      shaft(ctx, wheel, side - 0.18, side + 0.18, 0.24, 0.12);
    }
  }
}

function factory(ctx: Canvas, p: Project) {
  box(ctx, p, [-3.1, 0, -1.14], [6, 0.28, 2.28], true);
  box(ctx, p, [-2.74, 0.28, -1], [2.0, 2.3, 2], true);
  box(ctx, p, [1.5, 0.28, -1], [1.2, 2.3, 2], true);
  box(ctx, p, [-0.7, 1.98, -0.98], [2.2, 0.58, 1.96], true);
  box(ctx, p, [-0.68, 0.32, -0.89], [2.18, 0.35, 1.78], true);
  box(ctx, p, [-0.26, 0.67, -0.57], [1.55, 0.19, 1.14], true);
  for (let z = -0.48; z < 0.6; z += 0.21)
    wire(
      ctx,
      p,
      [
        [-0.24, 0.865, z],
        [1.26, 0.865, z],
      ],
      detail,
    );
  shaft(ctx, p, -1.3, 0.63, 0.43, 1.48, 0);
  shaft(ctx, p, 0.63, 1.09, 0.2, 1.48, 0);
  panel(ctx, p, [
    [1.68, 1.18, 1],
    [2.51, 1.18, 1],
    [2.51, 1.92, 1],
    [1.68, 1.92, 1],
  ]);
  wire(ctx, p, [
    [1.79, 1.4, 1.01],
    [2.43, 1.4, 1.01],
    [2.43, 1.78, 1.01],
    [1.79, 1.78, 1.01],
    [1.79, 1.4, 1.01],
  ]);
}

function vessel(ctx: Canvas, p: Project) {
  const bow: Point = [-3.7, 0.95, 0];
  for (const side of [-1, 1]) {
    const top: Point[] = [
      bow,
      [-2.1, 0.84, side * 0.9],
      [2.97, 0.84, side * 0.9],
      [3.48, 0.75, side * 0.58],
    ];
    panel(ctx, p, [...top, [3.13, 0.18, side * 0.46], [-1.84, 0.12, side * 0.52], [-3.42, 0.45, 0]]);
    for (let x = -2.1; x < 3; x += 0.58)
      wire(
        ctx,
        p,
        [
          [x, 0.84, side * 0.9],
          [x + 0.1, 0.2, side * 0.52],
        ],
        detail,
      );
  }
  panel(ctx, p, [
    bow,
    [-2.1, 0.84, 0.9],
    [2.97, 0.84, 0.9],
    [3.48, 0.75, 0.58],
    [3.48, 0.75, -0.58],
    [2.97, 0.84, -0.9],
    [-2.1, 0.84, -0.9],
  ]);
  box(ctx, p, [-0.48, 0.86, -0.57], [1.69, 0.56, 1.14], true);
  box(ctx, p, [-0.24, 1.42, -0.48], [1.05, 0.41, 0.96], true);
  box(ctx, p, [0.31, 1.82, -0.14], [0.38, 0.5, 0.28], true);
  for (let x = -0.17; x < 0.7; x += 0.24)
    panel(ctx, p, [
      [x, 1.54, 0.481],
      [x + 0.14, 1.54, 0.481],
      [x + 0.14, 1.72, 0.481],
      [x, 1.72, 0.481],
    ]);
  wire(ctx, p, [
    [0.39, 2.22, 0],
    [0.39, 2.78, 0],
  ]);
  wire(ctx, p, [
    [0.05, 2.57, 0],
    [0.72, 2.57, 0],
  ]);
}

const electronicComponent = /avionic|electronic|controller|sensor|system demonstrator/i;

function component(ctx: Canvas, p: Project, name: string, phase: number) {
  if (electronicComponent.test(name)) {
    box(ctx, p, [-1.45, -0.62, -0.68], [2.9, 1.24, 1.36], true);
    box(ctx, p, [-1.13, 0.64, -0.53], [2.2, 0.1, 1.05]);
    for (let i = -1.1; i <= 1.2; i += 0.42) {
      wire(
        ctx,
        p,
        [
          [i, 0.74, -0.5],
          [i, 0.74, -0.19],
          [i + 0.17, 0.74, 0.01],
          [i + 0.17, 0.74, 0.51],
        ],
        structural,
      );
      box(ctx, p, [i, -0.31, 0.68], [0.24, 0.27, 0.08], true);
    }
    for (let z = -0.4; z < 0.45; z += 0.19) {
      const lit = Math.floor((z + 0.4) / 0.19) === Math.floor(phase * 2) % 5;
      box(ctx, p, [-1.49, 0.06, z], [0.08, 0.25, 0.11], lit);
    }
    return;
  }
  const pump = /pump|cooling/i.test(name);
  const radius = pump ? 0.8 : 0.72;
  const end = pump ? 0.56 : 1.35;
  rings(ctx, p, [
    [-1.18, radius, radius],
    [-0.98, radius * 1.1, radius * 1.1],
    [0, radius, radius],
    [end - 0.15, radius * 0.91, radius * 0.91],
    [end, radius * 0.71, radius * 0.71],
  ]);
  rotor(ctx, p, -1.21, 0, 0, radius, phase);
  shaft(ctx, p, end, end + 0.5, radius * 0.31);
  if (pump) {
    box(ctx, p, [-0.3, 0.45, -0.35], [0.55, 0.68, 0.7], true);
    box(ctx, p, [-0.1, -0.36, 0.55], [0.55, 0.66, 0.65], true);
  }
}

function circle(ctx: Canvas, x: number, y: number, radius: number, color: string, width = 1) {
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, 2 * Math.PI);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.stroke();
}

function dot(ctx: Canvas, x: number, y: number, r: number, color: string) {
  ctx.beginPath();
  ctx.arc(x, y, r, 0, 2 * Math.PI);
  ctx.fillStyle = color;
  ctx.fill();
}

const drawing = { land: truck, factory, air: aircraft, marine: vessel };
const displaySizes = { land: 46, factory: 51, air: 49, marine: 49 };
const sensorPositions: Record<keyof typeof drawing, Point> = {
  land: [-2.45, 1.05, 0.84],
  factory: [0.38, 1.57, 0.32],
  air: [-0.55, -0.27, 1.51],
  marine: [2.15, 0.5, 0.92],
};

export function drawMachine(
  ctx: Canvas,
  width: number,
  height: number,
  domain: keyof typeof drawing,
  part: string,
  tone: string,
  time: number,
  feeds: boolean,
  turning: boolean,
) {
  const scale = Math.min(width / 1000, height / 220);
  ctx.save();
  ctx.translate((width - 1000 * scale) / 2, (height - 220 * scale) / 2);
  ctx.scale(scale, scale);
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';

  const p = projector(208, domain === 'air' ? 105 : 171, displaySizes[domain]);
  const accent = tone === 'critical' ? red : tone === 'warning' ? amber : structural;
  drawing[domain](ctx, p);
  const sensorPosition: Point =
    domain === 'air' && electronicComponent.test(part) ? [-2.6, 0.16, 0.53] : sensorPositions[domain];
  const [signalX, signalY] = p(sensorPosition);
  line(
    ctx,
    [
      [signalX, signalY],
      [434, 31],
    ],
    accent,
    0.8,
  );
  line(
    ctx,
    [
      [signalX, signalY],
      [434, 189],
    ],
    accent,
    0.8,
  );
  const pulse = feeds ? (time / 1000) % 1 : 0.34;
  circle(ctx, signalX, signalY, 6.1 + 5.5 * pulse, accent, 1.5 - pulse);
  dot(ctx, signalX, signalY, 4.7, accent);

  ctx.beginPath();
  ctx.roundRect(434, 31, 243, 158, 13);
  ctx.fillStyle = '#f9fdfb';
  ctx.fill();
  ctx.strokeStyle = accent;
  ctx.lineWidth = 1.05;
  ctx.stroke();
  component(ctx, projector(551, 117, 60), part, turning ? time / 4400 : 0);
  line(
    ctx,
    [
      [677, 110],
      [821, 110],
    ],
    detail,
    1.1,
  );
  for (let i = 0; i < 7; i++) {
    const t = (i / 7 + (feeds ? time / 2300 : 0)) % 1;
    dot(ctx, 681 + 137 * t, 110, i % 3 === 0 ? 3.5 : 1.7, i % 3 === 0 ? ink : detail);
  }

  for (const r of [70, 60, 48]) circle(ctx, 899, 110, r, '#a5cabb', 1);
  ctx.beginPath();
  ctx.arc(
    899,
    110,
    61,
    (feeds ? time / 1400 : 0) - Math.PI / 2,
    (feeds ? time / 1400 : 0) + Math.PI * 0.5,
  );
  ctx.strokeStyle = accent;
  ctx.lineWidth = 2.8;
  ctx.stroke();
  const network = Array.from({ length: 6 }, (_, i) => {
    const angle = (i * Math.PI) / 3 - Math.PI / 6;
    return [899 + Math.cos(angle) * 23, 110 + Math.sin(angle) * 23] as const;
  });
  line(ctx, [...network, network[0]], ink, 1);
  network.forEach(([x, y], i) => {
    dot(ctx, x, y, i === Math.floor(time / 310) % 6 && feeds ? 4.2 : 2.9, ink);
  });
  ctx.restore();
}
