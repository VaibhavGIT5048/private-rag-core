import test from 'node:test';
import assert from 'node:assert/strict';
import { startAnalytics, BEACON_SRC } from '../lib/beacon.mjs';

const TOKEN = 'a'.repeat(32);

// A browser window just big enough for the beacon: an address, history, and a <head> to put the script in.
function fakeWindow(href) {
  const log = [];
  const scripts = [];
  const move = (kind) => function (state, unused, url) { log.push([kind, String(url)]); if (url != null) win.location.href = new URL(url, win.location.href).href; };
  const win = {
    location: { href, assign: (u) => log.push(['assign', String(u)]), replace: (u) => log.push(['replace', String(u)]), reload: () => log.push(['reload']) },
    history: { pushState: move('push'), replaceState: move('replaceState') },
    document: {
      createElement: () => ({ dataset: {} }),
      querySelector: (sel) => (sel === 'script[data-cf-beacon]' ? scripts.find((s) => s.dataset.cfBeacon) ?? null : null),
      head: { appendChild: (s) => scripts.push(s) },
    },
  };
  return { win, log, scripts };
}
const start = (href, opts = {}) => { const w = fakeWindow(href); w.update = startAnalytics({ win: w.win, token: TOKEN, basePath: '/dev', ...opts }); return w; };

test('without a valid token nothing is loaded and history is left alone', () => {
  for (const token of ['', 'short', 'A'.repeat(32)]) {
    const w = fakeWindow('https://x.test/dev/faq/');
    const push = w.win.history.pushState;
    startAnalytics({ win: w.win, token, basePath: '/dev' })('analytics');
    assert.equal(w.scripts.length, 0);
    assert.equal(w.win.history.pushState, push);
  }
});

test('the beacon loads once, on a counted page, only after analytics was accepted', () => {
  const w = start('https://x.test/dev/faq/');
  w.update('unset'); w.update('essential');
  assert.equal(w.scripts.length, 0);
  w.update('analytics'); w.update('analytics');
  assert.equal(w.scripts.length, 1);
  assert.equal(w.scripts[0].src, BEACON_SRC);
  assert.deepEqual(JSON.parse(w.scripts[0].dataset.cfBeacon), { token: TOKEN });
});

test('a page outside the base path, a private page or an address with personal data never loads it', () => {
  for (const href of ['https://x.test/faq/', 'https://x.test/dev/home/', 'https://x.test/dev/signin/?email=a%40b.example', 'https://x.test/dev/review/']) {
    const w = start(href);
    w.update('analytics');
    assert.equal(w.scripts.length, 0, href);
  }
});

test('once loaded, moving to a private address is a full page load: the page with the beacon never shows it', () => {
  const w = start('https://x.test/dev/signin/');
  w.update('analytics');
  w.win.history.pushState({}, '', '/dev/home/');
  w.win.history.replaceState({}, '', '/dev/signin/?email=a%40b.example');
  assert.deepEqual(w.log, [['assign', '/dev/home/'], ['replace', '/dev/signin/?email=a%40b.example']]);
  assert.equal(w.win.location.href, 'https://x.test/dev/signin/');
});

test('once loaded, moves between counted addresses stay in the page', () => {
  const w = start('https://x.test/dev/signin/');
  w.update('analytics');
  w.win.history.replaceState({}, '', '/dev/signin/?mode=signup');
  w.win.history.pushState({}, '', '/dev/faq/');
  w.win.history.pushState({}, '', null);
  assert.deepEqual(w.log, [['replaceState', '/dev/signin/?mode=signup'], ['push', '/dev/faq/'], ['push', 'null']]);
});

test('the move is refused before the beacon sees it, also after the beacon wraps history itself', () => {
  const w = start('https://x.test/dev/faq/');
  w.update('analytics');
  // While the script downloads, a private move is already refused.
  w.win.history.pushState({}, '', '/dev/review/');
  // The beacon, when it runs, wraps pushState to report every move (as Cloudflare's script does).
  const inner = w.win.history.pushState;
  w.win.history.pushState = function (...args) { w.log.push(['beacon saw', String(args[2])]); return inner.apply(this, args); };
  w.scripts[0].onload();
  w.win.history.pushState({}, '', '/dev/home/');
  assert.deepEqual(w.log, [['assign', '/dev/review/'], ['assign', '/dev/home/']]);
});

test('a page that has ever been at another address never loads the beacon (back would show that address to it)', () => {
  const landedPrivate = start('https://x.test/dev/forgot-password/');
  landedPrivate.win.history.pushState({}, '', '/dev/signin/');
  landedPrivate.update('analytics');
  assert.equal(landedPrivate.scripts.length, 0);

  const visitedPrivate = start('https://x.test/dev/faq/');
  visitedPrivate.win.history.pushState({}, '', '/dev/home/');
  visitedPrivate.win.history.pushState({}, '', '/dev/faq/');
  visitedPrivate.update('analytics');
  assert.equal(visitedPrivate.scripts.length, 0);
  assert.deepEqual(visitedPrivate.log, [['push', '/dev/home/'], ['push', '/dev/faq/']]);   // moves before any beacon stay in the page
});

test('withdrawing consent while the beacon runs reloads the page, which starts without it', () => {
  for (const choice of ['essential', 'unset']) {
    const w = start('https://x.test/dev/faq/');
    w.update('analytics');
    w.update(choice);
    assert.deepEqual(w.log, [['reload']], choice);
  }
  const never = start('https://x.test/dev/faq/');
  never.update('essential');
  assert.deepEqual(never.log, []);
});

test('a move to another origin is left to the browser, which refuses it, never turned into a page load', () => {
  const w = start('https://x.test/dev/faq/');
  w.update('analytics');
  w.win.history.pushState({}, '', 'https://evil.test/dev/home/');
  assert.deepEqual(w.log, [['push', 'https://evil.test/dev/home/']]);   // the fake history records it; a real one throws
});
