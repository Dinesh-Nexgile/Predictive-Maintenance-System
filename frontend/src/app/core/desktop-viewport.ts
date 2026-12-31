// Desktop Chromium reports the window frame in display pixels and its content
// in CSS pixels. Pixel density includes both the OS display scale and tab zoom.
// Only use the inferred scale when the two widths agree within a window border.
export function browserZoom(inner: number, outer: number, density: number): number {
  if (inner <= 0 || outer <= 0 || !(density > 0)) return 1;
  if (Math.abs(outer - inner) <= 24) return 1;
  const displayScale = Math.round((density * inner / outer) * 8) / 8;
  if (displayScale < 1 || displayScale > 4) return 1;
  const factor = Math.round((density / displayScale) * 10000) / 10000;
  const border = outer - inner * factor;
  if (border < -2 || border > 26 || factor < 0.25 || factor > 5) return 1;
  return factor;
}

// The login host owns this value. It disappears as soon as its route is left.
export function loginZoom() {
  if (!window.matchMedia?.('screen and (any-pointer: fine)').matches ||
      !window.CSS?.supports?.('zoom', '1')) return 1;
  return browserZoom(window.innerWidth, window.outerWidth, window.devicePixelRatio);
}
