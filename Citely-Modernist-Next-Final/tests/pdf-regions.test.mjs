import test from 'node:test';
import assert from 'node:assert/strict';
import {
  normalizeBox,
  rotateBox,
  unrotateBox,
  formatBoxStyle,
  effectiveRotation,
  computeOcrSpanLayout,
} from '../lib/pdf-regions.mjs';

test('normalizeBox validates, clamps overflowing coords, and rejects malformed inputs', () => {
  assert.deepEqual(normalizeBox([0.1, 0.2, 0.5, 0.3]), [0.1, 0.2, 0.5, 0.3]);
  assert.deepEqual(normalizeBox([-0.1, -0.2, 0.5, 0.4]), [0, 0, 0.4, 0.2]);
  assert.deepEqual(normalizeBox([0.8, 0.75, 0.5, 0.5]), [0.8, 0.75, 0.2, 0.25]);

  for (const bad of [
    null,
    undefined,
    [0.1, 0.2, 0.3],
    [0.1, 0.2, 0, 0.3],
    [0.1, 0.2, -0.1, 0.3],
    [1, 0.2, 0.1, 0.1],
    [0.2, 1, 0.1, 0.1],
    [NaN, 0.2, 0.1, 0.1],
    [0.1, Infinity, 0.1, 0.1],
    ['0.1', 0.2, 0.3, 0.3],
  ]) {
    assert.equal(normalizeBox(bad), null, `expected null for ${JSON.stringify(bad)}`);
  }
});

test('rotateBox and unrotateBox round-trip across 0, 90, 180, 270 degrees', () => {
  const box = [0.1, 0.2, 0.5, 0.3];
  assert.deepEqual(rotateBox(box, 0), [0.1, 0.2, 0.5, 0.3]);
  assert.deepEqual(rotateBox(box, 90).map(v => Number(v.toFixed(6))), [0.5, 0.1, 0.3, 0.5]);
  assert.deepEqual(rotateBox(box, 180).map(v => Number(v.toFixed(6))), [0.4, 0.5, 0.5, 0.3]);
  assert.deepEqual(rotateBox(box, 270).map(v => Number(v.toFixed(6))), [0.2, 0.4, 0.3, 0.5]);

  for (const deg of [0, 90, 180, 270, 360, -90]) {
    const back = unrotateBox(rotateBox(box, deg), deg);
    assert.ok(back);
    for (let i = 0; i < 4; i++) {
      assert.ok(Math.abs(back[i] - box[i]) < 1e-9, `deg=${deg} index=${i}: ${back[i]} vs ${box[i]}`);
    }
  }
});

test('formatBoxStyle formats clean CSS percentage strings', () => {
  assert.deepEqual(formatBoxStyle([0.1, 0.2, 0.5, 0.3]), {
    left: '10%',
    top: '20%',
    width: '50%',
    height: '30%',
  });
});

test('effectiveRotation normalizes intrinsic PDF rotation + landscape toggle', () => {
  assert.equal(effectiveRotation(0, false), 0);
  assert.equal(effectiveRotation(0, true), 90);
  assert.equal(effectiveRotation(90, true), 180);
  assert.equal(effectiveRotation(270, true), 0);
  assert.equal(effectiveRotation(-90, false), 270);
});

test('computeOcrSpanLayout positions OCR words proportionally at portrait and landscape rotations', () => {
  const word = { text: 'Revenue', box: [0.1, 0.2, 0.2, 0.04] };
  const portrait = computeOcrSpanLayout(word, 800, 1000, 0);
  assert.equal(portrait.text, 'Revenue');
  assert.ok(Math.abs(portrait.left - 80) < 1e-6);
  assert.ok(Math.abs(portrait.top - 200) < 1e-6);
  assert.ok(Math.abs(portrait.width - 160) < 1e-6);
  assert.ok(Math.abs(portrait.height - 40) < 1e-6);
  assert.ok(portrait.fontSize > 0);

  const landscape = computeOcrSpanLayout(word, 1000, 800, 90);
  assert.ok(Math.abs(landscape.left - 760) < 1e-6);
  assert.ok(Math.abs(landscape.top - 80) < 1e-6);
});
