import test from 'node:test';
import assert from 'node:assert/strict';
import { whilePresent } from '../lib/presence.mjs';

/** A fake page: a clock, timers, a document with visibility, and input events. */
function fakePage() {
  let t = 0, nextId = 1;
  const timers = new Map(), listeners = {};
  const target = () => ({ addEventListener: (k, f) => (listeners[k] ||= []).push(f), removeEventListener: (k, f) => { listeners[k] = (listeners[k] || []).filter(x => x !== f); } });
  const doc = { visibilityState: 'visible', ...target() }, win = target();
  return {
    doc, win, now: () => t,
    setTimer: (f, ms) => { const id = nextId++; timers.set(id, { f, at: t + ms }); return id; },
    clearTimer: id => timers.delete(id),
    advance(ms) {
      const end = t + ms;
      for (;;) {
        const due = [...timers.entries()].filter(([, x]) => x.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
        if (!due) break;
        timers.delete(due[0]); t = due[1].at; due[1].f();
      }
      t = end;
    },
    input(type = 'pointerdown') { for (const f of listeners[type] || []) f({ type }); },
    hide() { doc.visibilityState = 'hidden'; for (const f of listeners.visibilitychange || []) f(); },
    show() { doc.visibilityState = 'visible'; for (const f of listeners.visibilitychange || []) f(); },
  };
}
const MIN = 60_000;

test('runs every 3 minutes while someone is active, and stops 20 minutes after the last input', () => {
  const p = fakePage(); let runs = 0;
  whilePresent({ run: () => runs++, ...p });
  assert.equal(runs, 1);                                   // immediately
  p.advance(9 * MIN);
  assert.equal(runs, 4);                                   // 0, 3, 6, 9
  p.advance(30 * MIN);                                     // no input since t=0
  assert.equal(runs, 7);                                   // ...12, 15, 18 — then stops (20-min idle)
});

test('input keeps it going; returning after a pause runs at once', () => {
  const p = fakePage(); let runs = 0;
  whilePresent({ run: () => runs++, ...p });
  for (let i = 0; i < 6; i++) { p.advance(10 * MIN); p.input(); }
  assert.equal(runs, 21);                                  // never paused in an hour of activity
  p.advance(60 * MIN);                                     // walked away
  const before = runs;
  p.input('keydown');                                      // back
  assert.equal(runs, before + 1);
});

test('a hidden tab never runs; showing it again runs at once', () => {
  const p = fakePage(); let runs = 0;
  whilePresent({ run: () => runs++, ...p });
  p.hide();
  p.advance(60 * MIN);
  assert.equal(runs, 1);
  p.show();
  assert.equal(runs, 2);
});

test('waitForInput: nothing runs until a person does something (bots never wake the server)', () => {
  const p = fakePage(); let runs = 0;
  whilePresent({ run: () => runs++, waitForInput: true, ...p });
  p.advance(60 * MIN);
  assert.equal(runs, 0);
  p.input('scroll');
  assert.equal(runs, 1);
});

test('pointer movement counts as presence, throttled; stop() ends everything', () => {
  const p = fakePage(); let runs = 0;
  const h = whilePresent({ run: () => runs++, waitForInput: true, ...p });
  for (let i = 0; i < 50; i++) p.input('pointermove');
  assert.equal(runs, 1);
  h.stop();
  p.advance(60 * MIN); p.input();
  assert.equal(runs, 1);
});
