import { test } from 'node:test';
import assert from 'node:assert/strict';
import { captureUnlock, withDevKey, DEV_KEY_STORAGE } from '../lib/dev-key.mjs';

const KEY = 'k3Y9' + 'aB'.repeat(14);
const store = (initial = {}) => { const m = { ...initial }; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = v; }, removeItem: k => { delete m[k]; }, m }; };
const loc = hash => ({ hash, pathname: '/studio.html', search: '?space=org' });
const history = () => { const calls = []; return { replaceState: (...a) => calls.push(a), calls }; };

test('opening a URL with #unlock=<key> stores the key and removes it from the address bar', () => {
  const s = store(), h = history();
  assert.equal(captureUnlock(loc(`#unlock=${KEY}`), s, h), true);
  assert.equal(s.m[DEV_KEY_STORAGE], KEY);
  assert.deepEqual(h.calls, [[null, '', '/studio.html?space=org']]);     // no hash left to bookmark or share
});

test('a malformed or unrelated fragment changes nothing', () => {
  for (const hash of ['', '#', '#top', '#unlock=', '#unlock=short', `#unlock=${KEY}&x=1`, `#unlock=${'a'.repeat(129)}`, `#unlock=${KEY.slice(0, -1)}!`, `#x#unlock=${KEY}`, `#UNLOCK=${KEY}`]) {
    const s = store({ [DEV_KEY_STORAGE]: 'existing' }), h = history();
    assert.equal(captureUnlock(loc(hash), s, h), false, hash);
    assert.equal(s.m[DEV_KEY_STORAGE], 'existing', hash);
    assert.equal(h.calls.length, 0, hash);
  }
});

test('storage that throws (private browsing) does not break the page', () => {
  const broken = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); } };
  assert.equal(captureUnlock(loc(`#unlock=${KEY}`), broken, history()), false);
  assert.deepEqual(withDevKey({ a: '1' }, broken), { a: '1' });
});

test('the header is added only when a key is stored, and the input is not mutated', () => {
  const input = { 'Content-Type': 'application/json' };
  assert.deepEqual(withDevKey(input, store()), { 'Content-Type': 'application/json' });
  assert.deepEqual(withDevKey(input, store({ [DEV_KEY_STORAGE]: KEY })), { 'Content-Type': 'application/json', 'X-Dev-Key': KEY });
  assert.deepEqual(input, { 'Content-Type': 'application/json' });
  assert.deepEqual(withDevKey(undefined, store({ [DEV_KEY_STORAGE]: KEY })), { 'X-Dev-Key': KEY });
});

test('a stored value that is not a valid key is never sent', () => {
  for (const bad of ['', 'short', 'has space ' + 'a'.repeat(20), 'x\r\nInjected: 1' + 'a'.repeat(20)])
    assert.deepEqual(withDevKey({}, store({ [DEV_KEY_STORAGE]: bad })), {}, JSON.stringify(bad));
});
