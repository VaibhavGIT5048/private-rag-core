// Pure bounding-box validation, clamping, and orientation projection helpers
// shared between the PDF viewer and unit tests.

export function normalizeRotation(deg) {
  const n = Number(deg);
  if (!Number.isFinite(n)) return 0;
  const q = ((Math.round(n / 90) * 90) % 360 + 360) % 360;
  return q === 360 ? 0 : q;
}

export function effectiveRotation(intrinsicRotate, landscape) {
  return normalizeRotation((Number(intrinsicRotate) || 0) + (landscape ? 90 : 0));
}

export function normalizeBox(box) {
  if (!Array.isArray(box) || box.length !== 4) return null;
  for (let i = 0; i < 4; i++) {
    if (typeof box[i] !== 'number' || !Number.isFinite(box[i])) return null;
  }
  const [x, y, w, h] = box;
  if (w <= 0 || h <= 0) return null;
  const x1 = Math.max(0, Math.min(1, x));
  const y1 = Math.max(0, Math.min(1, y));
  const x2 = Math.max(0, Math.min(1, x + w));
  const y2 = Math.max(0, Math.min(1, y + h));
  if (x2 <= x1 || y2 <= y1) return null;
  const r = v => Math.round(v * 1e9) / 1e9;   // 0.8 + 0.2 should read 0.2 back, not 0.19999999999999996
  return [r(x1), r(y1), r(x2 - x1), r(y2 - y1)];
}

export function rotateBox(box, deg) {
  const b = normalizeBox(box);
  if (!b) return null;
  const [x, y, w, h] = b;
  const r = normalizeRotation(deg);
  if (r === 90) return [1 - y - h, x, h, w];
  if (r === 180) return [1 - x - w, 1 - y - h, w, h];
  if (r === 270) return [y, 1 - x - w, h, w];
  return [x, y, w, h];
}

export function unrotateBox(box, deg) {
  const r = normalizeRotation(deg);
  return rotateBox(box, r === 0 ? 0 : 360 - r);
}

export function formatBoxStyle(box) {
  const fmt = v => `${Number((v * 100).toFixed(4))}%`;
  return {
    left: fmt(box[0]),
    top: fmt(box[1]),
    width: fmt(box[2]),
    height: fmt(box[3]),
  };
}

export function computeOcrSpanLayout(word, pageWidth, pageHeight, rotation = 0) {
  const b = rotateBox(word?.box, rotation);
  if (!b || !Number.isFinite(pageWidth) || !Number.isFinite(pageHeight) || pageWidth <= 0 || pageHeight <= 0) return null;
  const left = b[0] * pageWidth;
  const top = b[1] * pageHeight;
  const width = b[2] * pageWidth;
  const height = b[3] * pageHeight;
  const fontSize = Math.max(6, Number((height * 0.85).toFixed(2)));
  return {
    text: String(word?.text ?? ''),
    left,
    top,
    width,
    height,
    fontSize,
  };
}
