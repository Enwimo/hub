// Where a hub's window opens again: its last bounds, kept per hub, fitted into the displays there
// are now — a window last seen on a monitor that is gone comes back on the primary one, whole.

export const MIN = { width: 640, height: 480 };
export const DEFAULT = { width: 1280, height: 860 };

function overlap(a, b) {
  const w = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x);
  const h = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
  return w > 0 && h > 0 ? w * h : 0;
}

function valid(b) {
  return b && ["x", "y", "width", "height"].every((k) => Number.isFinite(b[k]));
}

// bounds: {x, y, width, height} or null; displays: [{workArea: {x, y, width, height}, primary?: true}]
export function fit(bounds, displays) {
  const areas = (displays || []).map((d) => d.workArea).filter(valid);
  const primary = (displays || []).find((d) => d.primary)?.workArea || areas[0] || { x: 0, y: 0, width: 1440, height: 900 };
  const center = (w, h, area) => ({
    x: Math.round(area.x + (area.width - w) / 2),
    y: Math.round(area.y + (area.height - h) / 2),
    width: w,
    height: h,
  });
  if (!valid(bounds)) {
    return center(Math.min(DEFAULT.width, primary.width), Math.min(DEFAULT.height, primary.height), primary);
  }
  // the display that holds most of the window; none — the primary
  let best = null;
  let most = 0;
  for (const a of areas) {
    const o = overlap(bounds, a);
    if (o > most) {
      most = o;
      best = a;
    }
  }
  const area = best || primary;
  const width = Math.max(MIN.width, Math.min(bounds.width, area.width));
  const height = Math.max(MIN.height, Math.min(bounds.height, area.height));
  if (!best) return center(width, height, area);
  const x = Math.min(Math.max(bounds.x, area.x), area.x + area.width - width);
  const y = Math.min(Math.max(bounds.y, area.y), area.y + area.height - height);
  return { x: Math.round(x), y: Math.round(y), width, height };
}
