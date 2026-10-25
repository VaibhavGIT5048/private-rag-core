import test from 'node:test';
import assert from 'node:assert/strict';
import { clearSnapshots } from '../lib/snapshot.mjs';

function memoryStorage() {
  const m = new Map();
  return {
    get length() { return m.size; }, key: i => [...m.keys()][i] ?? null,
    getItem: k => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => { m.set(k, String(v)); },
    removeItem: k => m.delete(k), _map: m,
  };
}

test('removes every copy left from the old instant-open workspace, and nothing else', () => {
  const s = memoryStorage();
  s.setItem('citely.snapshot.v1.u1', '{}'); s.setItem('citely.snapshot.v1.u2', '{}'); s.setItem('rag.theme', 'dark');
  clearSnapshots(s);
  assert.deepEqual([...s._map.keys()], ['rag.theme']);
});

test('blocked storage is not an error', () => {
  assert.doesNotThrow(() => clearSnapshots(null));
});
