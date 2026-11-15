import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { beaconWanted } from '../lib/beacon.mjs';
import { CONSENT_KEY, CONSENT_CHANGED, CONSENT_STATES, readConsent, saveConsent, onConsentChange } from '../lib/consent.mjs';

const store = (initial = {}) => { const m = new Map(Object.entries(initial)); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k), raw: () => Object.fromEntries(m) }; };
const TOKEN = 'a'.repeat(32);

// A window just big enough for consent events: an event target with its own localStorage.
const fakeWindow = (storage = store()) => Object.assign(new EventTarget(), { localStorage: storage });
const storageEvent = (key, storageArea) => Object.assign(new Event('storage'), { key, storageArea });

test('nothing saved means no choice yet', () => assert.equal(readConsent(store()), 'unset'));

test('each choice is saved and read back exactly', () => {
  for (const choice of ['essential', 'analytics']) {
    const s = store();
    assert.equal(saveConsent(choice, s, new Date('2026-11-04T10:00:00Z'), fakeWindow(s)), true);
    assert.equal(readConsent(s), choice);
  }
  const s = store(); saveConsent('analytics', s, new Date('2026-11-04T10:00:00Z'), fakeWindow(s));
  assert.deepEqual(JSON.parse(s.raw()[CONSENT_KEY]), { v: 1, analytics: true, at: '2026-11-04T10:00:00.000Z' });
});

test('only an exact, current record counts: anything else is no choice (asked again)', () => {
  for (const bad of ['', 'true', 'analytics', '{}', '{"v":2,"analytics":true}', '{"v":1,"analytics":"yes"}', '{"v":1}', '[1]', 'null', '{bad json', '{"v":1,"analytics":1}'])
    assert.equal(readConsent(store({ [CONSENT_KEY]: bad })), 'unset', bad);
});

test('an unknown choice is refused and saves nothing', () => {
  const s = store();
  assert.throws(() => saveConsent('everything', s), /choice/);
  assert.equal(readConsent(s), 'unset');
});

test('blocked storage never throws: the page just asks again and counts nothing', () => {
  const blocked = { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); } };
  assert.equal(readConsent(blocked), 'unset');
  assert.equal(saveConsent('analytics', blocked), false);
});

test('the visit counter loads only with a token, on a public page, after the visitor accepted it', () => {
  const ok = { token: TOKEN, path: '/faq', consent: 'analytics' };
  assert.equal(beaconWanted(ok), true);
  for (const change of [{ consent: 'unset' }, { consent: 'essential' }, { token: '' }, { token: 'short' }, { path: '/complete-signup' }, { path: '/home' }, { consent: 'ANALYTICS' }])
    assert.equal(beaconWanted({ ...ok, ...change }), false, JSON.stringify(change));
});

test('no page loads the counter by any other route than lib/beacon.mjs asking beaconWanted', () => {
  const owner = readFileSync(new URL('../lib/beacon.mjs', import.meta.url), 'utf8');
  assert.match(owner, /beaconWanted\(/);
  assert.equal([...owner.matchAll(/static\.cloudflareinsights\.com/g)].length, 1);   // the script's one address (the report gate names the report host)
  const component = readFileSync(new URL('../components/WebAnalytics.tsx', import.meta.url), 'utf8');
  assert.doesNotMatch(component, /cloudflareinsights|createElement/);
});


test('saving a choice tells this tab; a refused or blocked save tells nobody', () => {
  const win = fakeWindow();
  let told = 0;
  win.addEventListener(CONSENT_CHANGED, () => told++);
  saveConsent('analytics', win.localStorage, new Date(), win);
  assert.equal(told, 1);
  assert.throws(() => saveConsent('everything', win.localStorage, new Date(), win));
  saveConsent('analytics', { setItem() { throw new Error('blocked'); } }, new Date(), win);
  assert.equal(told, 1);
});

test('a choice made in this tab or another tab reaches every subscriber as the saved value', () => {
  const win = fakeWindow();
  const seen = [];
  const stop = onConsentChange((c) => seen.push(c), win);
  saveConsent('analytics', win.localStorage, new Date(), win);              // this tab
  win.localStorage.setItem(CONSENT_KEY, JSON.stringify({ v: 1, analytics: false, at: 'x' }));
  win.dispatchEvent(storageEvent(CONSENT_KEY, win.localStorage));          // another tab withdrew
  win.localStorage.removeItem(CONSENT_KEY);
  win.dispatchEvent(storageEvent(null, win.localStorage));                 // another tab cleared storage
  win.dispatchEvent(storageEvent('rag.user', win.localStorage));           // not ours
  win.dispatchEvent(storageEvent(CONSENT_KEY, store()));                   // sessionStorage, not ours
  assert.deepEqual(seen, ['analytics', 'essential', 'unset']);
  stop();
  saveConsent('analytics', win.localStorage, new Date(), win);
  assert.equal(seen.length, 3);
});

test('the declared states are exactly the three readConsent can return', () => {
  assert.deepEqual(CONSENT_STATES, ['unset', 'essential', 'analytics']);
});
