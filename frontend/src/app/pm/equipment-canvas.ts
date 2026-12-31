import { Matrix4, Mesh, MeshStandardMaterial, OrthographicCamera, Vector3 } from 'three';

// Keep the same geometry, controls and viewing angles when the browser has
// disabled WebGL. Orthographic projection lets us interpolate depth directly.
export function canvasRenderer(canvas: HTMLCanvasElement) {
  const context = canvas.getContext('2d');
  if (!context) throw new Error('Canvas unavailable');
  const view = new Matrix4(),
    matrix = new Matrix4(),
    point = new Vector3();
  let image: ImageData, depth: Float32Array;

  function resize(width: number, height: number) {
    const scale = Math.min(devicePixelRatio, 1.5, 900 / width);
    canvas.width = Math.max(1, Math.ceil(width * scale));
    canvas.height = Math.max(1, Math.ceil(height * scale));
    image = context!.createImageData(canvas.width, canvas.height);
    depth = new Float32Array(canvas.width * canvas.height);
  }

  function draw(parts: Mesh[], camera: OrthographicCamera) {
    const { width, height, data } = image;
    const scale = width / (camera.right - camera.left);
    data.fill(0);
    depth.fill(-Infinity);
    camera.updateMatrixWorld();
    view.copy(camera.matrixWorldInverse);
    for (const part of parts) {
      matrix.multiplyMatrices(view, part.matrixWorld);
      const geometry = part.geometry;
      const vertices = geometry.getAttribute('position');
      const indices = geometry.index;
      const projected = new Float32Array(vertices.count * 3);
      const material = part.material as MeshStandardMaterial;
      const color = material.color.clone().convertLinearToSRGB();
      for (let i = 0; i < vertices.count; i++) {
        point.fromBufferAttribute(vertices, i).applyMatrix4(matrix);
        projected[i * 3] = (point.x - camera.left) * scale;
        projected[i * 3 + 1] = (camera.top - point.y) * scale;
        projected[i * 3 + 2] = point.z * scale;
      }
      const size = indices?.count ?? vertices.count;
      for (let i = 0; i < size; i += 3) {
        const a = (indices?.getX(i) ?? i) * 3;
        const b = (indices?.getX(i + 1) ?? i + 1) * 3;
        const c = (indices?.getX(i + 2) ?? i + 2) * 3;
        const x = projected[a],
          y = projected[a + 1],
          z = projected[a + 2];
        const bx = projected[b] - x,
          by = projected[b + 1] - y,
          bz = projected[b + 2] - z;
        const cx = projected[c] - x,
          cy = projected[c + 1] - y,
          cz = projected[c + 2] - z;
        const area = bx * cy - by * cx;
        if (Math.abs(area) < 0.001) continue;
        const startX = Math.max(0, Math.ceil(x + Math.min(0, bx, cx)));
        const endX = Math.min(width - 1, Math.floor(x + Math.max(0, bx, cx)));
        const startY = Math.max(0, Math.ceil(y + Math.min(0, by, cy)));
        const endY = Math.min(height - 1, Math.floor(y + Math.max(0, by, cy)));
        const nx = by * cz - bz * cy,
          ny = bz * cx - bx * cz;
        const norm = Math.hypot(nx, ny, area) * Math.sign(area);
        const light = (-0.38 * nx - 0.63 * ny + 0.67 * area) / norm;
        const lum = material.emissiveIntensity === 0.48 ? 1 : 0.45 + 0.65 * Math.max(0, light);
        const highlight = 90 * Math.pow(Math.max(0, (-0.21 * nx - 0.35 * ny + 0.91 * area) / norm), 24);
        for (let py = startY; py <= endY; py++) {
          for (let px = startX; px <= endX; px++) {
            const u = ((px - x) * cy - (py - y) * cx) / area;
            const v = ((py - y) * bx - (px - x) * by) / area;
            if (u < 0 || v < 0 || u + v > 1) continue;
            const idx = py * width + px,
              d = z + u * bz + v * cz;
            if (d <= depth[idx]) continue;
            depth[idx] = d;
            data[idx * 4] = 255 * color.r * lum + highlight;
            data[idx * 4 + 1] = 255 * color.g * lum + highlight;
            data[idx * 4 + 2] = 255 * color.b * lum + highlight;
            data[idx * 4 + 3] = 255;
          }
        }
      }
    }
    context!.putImageData(image, 0, 0);
  }
  return { resize, draw };
}
