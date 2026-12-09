/**
 * The map of the atlas: pure geometry (Story 14.55). The places come from the backend (0..1); the
 * view is a scale and an offset, so pan and zoom never move a dot relative to another.
 */

export interface View {
  scale: number;
  ox: number;
  oy: number;
}

export interface Box {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

/** The view that fits `box` (map units) in a `width` x `height` canvas with `pad` pixels round it. */
export function fitTo(box: Box, width: number, height: number, pad = 24, maxScale = 40): View {
  const w = Math.max(box.x1 - box.x0, 1e-3);
  const h = Math.max(box.y1 - box.y0, 1e-3);
  const scale = Math.min((width - 2 * pad) / w, (height - 2 * pad) / h, maxScale * Math.min(width, height));
  const ox = (width - w * scale) / 2 - box.x0 * scale;
  const oy = (height - h * scale) / 2 - box.y0 * scale;
  return { scale, ox, oy };
}

export function toScreen(view: View, x: number, y: number): [number, number] {
  return [x * view.scale + view.ox, y * view.scale + view.oy];
}

export function toMap(view: View, sx: number, sy: number): [number, number] {
  return [(sx - view.ox) / view.scale, (sy - view.oy) / view.scale];
}

/** Zoom by `factor` round the screen point (sx, sy). */
export function zoomAt(view: View, sx: number, sy: number, factor: number, min: number, max: number): View {
  const scale = Math.min(max, Math.max(min, view.scale * factor));
  const f = scale / view.scale;
  return { scale, ox: sx - (sx - view.ox) * f, oy: sy - (sy - view.oy) * f };
}

/**
 * The box of the densest share of points: a topic's straggler would otherwise make the zoom far
 * too wide. Keeps the `share` of points nearest the median.
 */
export function core(points: { x: number; y: number }[], share = 0.8): Box | null {
  if (!points.length) return null;
  const mx = median(points.map((p) => p.x));
  const my = median(points.map((p) => p.y));
  const sorted = [...points].sort((a, b) => Math.hypot(a.x - mx, a.y - my) - Math.hypot(b.x - mx, b.y - my));
  const kept = sorted.slice(0, Math.max(1, Math.ceil(sorted.length * share)));
  return {
    x0: Math.min(...kept.map((p) => p.x)),
    y0: Math.min(...kept.map((p) => p.y)),
    x1: Math.max(...kept.map((p) => p.x)),
    y1: Math.max(...kept.map((p) => p.y)),
  };
}

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

/** The point nearest the screen position, within `radius` pixels, or null. */
export function nearest<T extends { x: number; y: number }>(
  points: T[],
  view: View,
  sx: number,
  sy: number,
  radius = 14,
): T | null {
  let best: T | null = null;
  let bestDist = radius;
  for (const point of points) {
    const [px, py] = toScreen(view, point.x, point.y);
    const dist = Math.hypot(px - sx, py - sy);
    if (dist < bestDist) {
      best = point;
      bestDist = dist;
    }
  }
  return best;
}

export interface LabelIn {
  id: number;
  text: string;
  x: number;
  y: number;
  weight: number;
}

export interface LabelOut {
  id: number;
  text: string;
  left: number;
  top: number;
}

/**
 * Labels that do not touch: heaviest first, a label is left out when its box overlaps one already
 * placed or falls outside the canvas. `charWidth` and `height` estimate the box.
 */
export function placeLabels(
  labels: LabelIn[],
  view: View,
  width: number,
  height: number,
  charWidth = 7.2,
  boxHeight = 26,
  pinned: number | null = null,
): LabelOut[] {
  const order = [...labels].sort((a, b) => {
    if (a.id === pinned) return -1;
    if (b.id === pinned) return 1;
    return b.weight - a.weight;
  });
  const placed: { box: Box; out: LabelOut }[] = [];
  for (const label of order) {
    const [sx, sy] = toScreen(view, label.x, label.y);
    const w = label.text.length * charWidth + 20;
    const box = { x0: sx - w / 2, y0: sy - boxHeight / 2, x1: sx + w / 2, y1: sy + boxHeight / 2 };
    if (label.id !== pinned && (box.x0 < 0 || box.y0 < 0 || box.x1 > width || box.y1 > height)) continue;
    if (placed.some((p) => !(box.x1 < p.box.x0 || box.x0 > p.box.x1 || box.y1 < p.box.y0 || box.y0 > p.box.y1))) {
      continue;
    }
    placed.push({ box, out: { id: label.id, text: label.text, left: box.x0, top: box.y0 } });
  }
  return placed.map((p) => p.out);
}
