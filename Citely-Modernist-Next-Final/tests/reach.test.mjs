import test from 'node:test';
import assert from 'node:assert/strict';
import { createReach, ServerUnavailableError, ReachCancelledError } from '../lib/reach-core.mjs';

// A fake clock: sleep advances time instantly, so a 30 s budget runs in ms.
function clock() {
  let t = 0;
  return { now: () => t, sleep: async (ms) => { t += ms; }, advance: (ms) => { t += ms; } };
}

test('a reachable server resolves on the first probe', async () => {
  const c = clock();
  let probes = 0;
  const r = createReach({ probe: async () => { probes++; return { ready: true }; }, now: c.now, sleep: c.sleep });
  await r.ensureReachable();
  assert.equal(probes, 1);
});

test('waits quietly through a deploy restart (~20 s without an answer)', async () => {
  const c = clock();
  const r = createReach({ probe: async () => ({ ready: c.now() >= 20_000 }), now: c.now, sleep: c.sleep });
  await r.ensureReachable();
  assert.ok(c.now() >= 20_000);
});

test('probe errors (network, 503) are treated as not-ready, not as failure', async () => {
  const c = clock();
  let n = 0;
  const r = createReach({
    probe: async () => { n++; if (n < 4) throw new Error('503'); return { ready: true }; },
    now: c.now, sleep: c.sleep,
  });
  await r.ensureReachable();
  assert.equal(n, 4);
});

test('a server that stays down fails within ~30 s with a plain message', async () => {
  const c = clock();
  const r = createReach({ probe: async () => ({ ready: false }), now: c.now, sleep: c.sleep });
  await assert.rejects(r.ensureReachable(), (e) => e instanceof ServerUnavailableError && /isn't answering/.test(e.message));
  assert.ok(c.now() <= 30_000, `overran the budget: ${c.now()}`);
});

test('backoff grows and is capped', async () => {
  const c = clock(), waits = [];
  const r = createReach({
    probe: async () => ({ ready: false }), now: c.now,
    sleep: async (ms) => { waits.push(ms); c.advance(ms); },
  });
  await assert.rejects(r.ensureReachable(), ServerUnavailableError);
  assert.deepEqual(waits.slice(0, 5), [500, 1000, 2000, 4000, 5000]);
  assert.ok(waits.every((ms) => ms <= 5000));
});

test('concurrent callers share one check (single flight)', async () => {
  let probes = 0, release;
  const gate = new Promise((res) => { release = res; });
  const r = createReach({ probe: async () => { probes++; await gate; return { ready: true }; }, sleep: async () => {} });
  const a = r.ensureReachable(), b = r.ensureReachable(), c2 = r.ensureReachable();
  assert.equal(r.isChecking(), true);
  release();
  await Promise.all([a, b, c2]);
  assert.equal(probes, 1, 'three callers, one probe');
});

test('cancellation rejects only the cancelling caller; the shared check continues', async () => {
  let release;
  const gate = new Promise((res) => { release = res; });
  const r = createReach({ probe: async () => { await gate; return { ready: true }; }, sleep: async () => {} });
  const ctrl = new AbortController();
  const cancelled = r.ensureReachable({ signal: ctrl.signal });
  const other = r.ensureReachable();
  ctrl.abort();
  await assert.rejects(cancelled, ReachCancelledError);
  release();
  await other;
});

test('an already-aborted signal rejects immediately without probing', async () => {
  let probes = 0;
  const r = createReach({ probe: async () => { probes++; return { ready: true }; } });
  const ctrl = new AbortController(); ctrl.abort();
  await assert.rejects(r.ensureReachable({ signal: ctrl.signal }), ReachCancelledError);
  assert.equal(probes, 0);
});

test('recovers after a failure: the next attempt starts a fresh check', async () => {
  const c = clock();
  let up = false;
  const r = createReach({ probe: async () => ({ ready: up }), now: c.now, sleep: c.sleep, budgetMs: 10_000 });
  await assert.rejects(r.ensureReachable(), ServerUnavailableError);
  assert.equal(r.isChecking(), false, 'no stuck in-flight check after failure');
  up = true;
  await r.ensureReachable();
});

test('a recently confirmed server skips the probe; markUnknown forces a re-check', async () => {
  const c = clock();
  let probes = 0;
  const r = createReach({ probe: async () => { probes++; return { ready: true }; }, now: c.now, sleep: c.sleep });
  await r.ensureReachable();
  await r.ensureReachable();
  assert.equal(probes, 1);
  r.markUnknown();
  await r.ensureReachable();
  assert.equal(probes, 2);
  c.advance(61_000);
  await r.ensureReachable();
  assert.equal(probes, 3);
});
