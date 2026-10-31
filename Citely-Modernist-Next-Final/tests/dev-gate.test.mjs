import { test } from 'node:test';
import assert from 'node:assert/strict';
import { gate } from '../lib/dev-gate.mjs';

const basic = (user, pass) => 'Basic ' + Buffer.from(`${user}:${pass}`).toString('base64');
const request = (headers = {}) => new Request('https://dev.citelyapp.tech/', { headers });
const passed = async () => new Response('the site', { status: 200 });

test('with no password configured (hack, admin, local) the site is served as it is', async () => {
  for (const env of [{}, { DEV_GATE_PASSWORD: '' }]) {
    const r = await gate(request(), env, passed);
    assert.equal(r.status, 200);
    assert.equal(await r.text(), 'the site');
  }
});

test('a visitor with no credentials gets a login prompt and nothing from the site', async () => {
  const r = await gate(request(), { DEV_GATE_PASSWORD: 's3cret' }, passed);
  assert.equal(r.status, 401);
  assert.match(r.headers.get('www-authenticate'), /^Basic realm=".+"/);
  assert.equal(r.headers.get('cache-control'), 'no-store');
  assert.equal(r.headers.get('x-robots-tag'), 'noindex');
  assert.doesNotMatch(await r.text(), /the site/);
});

test('the right username and password reach the site', async () => {
  const r = await gate(request({ authorization: basic('dev', 's3cret') }), { DEV_GATE_PASSWORD: 's3cret' }, passed);
  assert.equal(r.status, 200);
  assert.equal(await r.text(), 'the site');
});

test('wrong password, wrong username, malformed and non-Basic headers are refused', async () => {
  const env = { DEV_GATE_PASSWORD: 's3cret' };
  for (const authorization of [basic('dev', 'S3cret'), basic('dev', 's3cret '), basic('admin', 's3cret'), basic('dev', ''),
    'Basic !!!not-base64!!!', 'Basic ', 'Bearer s3cret', 's3cret', basic('dev:extra', 's3cret')]) {
    const r = await gate(request({ authorization }), env, passed);
    assert.equal(r.status, 401, authorization);
  }
});

test('a password containing a colon works (only the first colon splits the pair)', async () => {
  const r = await gate(request({ authorization: basic('dev', 'a:b:c') }), { DEV_GATE_PASSWORD: 'a:b:c' }, passed);
  assert.equal(r.status, 200);
});

test('the gate never calls the site for a refused request', async () => {
  let called = false;
  await gate(request(), { DEV_GATE_PASSWORD: 's3cret' }, async () => { called = true; return new Response('x'); });
  assert.equal(called, false);
});

test('a preflight from the site is still refused without credentials (the gate is not an exception list)', async () => {
  const r = await gate(new Request('https://dev.citelyapp.tech/', { method: 'OPTIONS' }), { DEV_GATE_PASSWORD: 's3cret' }, passed);
  assert.equal(r.status, 401);
});
