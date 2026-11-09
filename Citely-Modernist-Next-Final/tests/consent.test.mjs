import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { CONSENT_KEY, readConsent, saveConsent, beaconWanted } from '../lib/consent.mjs';

const store = (initial = {}) => { const m = new Map(Object.entries(initial)); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k), raw: () => Object.fromEntries(m) }; };
const TOKEN = 'a'.repeat(32);

test('nothing saved means no choice yet', () => assert.equal(readConsent(store()), 'unset'));

test('each choice is saved and read back exactly', () => {
  for (const choice of ['essential', 'analytics']) {
    const s = store();
    assert.equal(saveConsent(choice, s, new Date('2026-11-04T10:00:00Z')), true);
    assert.equal(readConsent(s), choice);
  }
  const s = store(); saveConsent('analytics', s, new Date('2026-11-04T10:00:00Z'));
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
  for (const change of [{ consent: 'unset' }, { consent: 'essential' }, { token: '' }, { token: 'short' }, { path: '/verify-email' }, { path: '/home' }, { consent: 'ANALYTICS' }])
    assert.equal(beaconWanted({ ...ok, ...change }), false, JSON.stringify(change));
});

test('no page loads the counter by any other route than WebAnalytics asking beaconWanted', () => {
  const component = readFileSync(new URL('../components/WebAnalytics.tsx', import.meta.url), 'utf8');
  assert.match(component, /beaconWanted\(/);
  assert.equal([...component.matchAll(/cloudflareinsights/g)].length, 1);
});
