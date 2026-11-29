import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { workspaceCsp, injectCsp } from '../lib/csp.mjs';

const directive = (policy, name) => policy.split(';').map(d => d.trim()).find(d => d.startsWith(name + ' ')) || '';

test('scripts may only come from this site: no inline script, no eval', () => {
  const script = directive(workspaceCsp('https://dev-api.citelyapp.tech'), 'script-src');
  assert.equal(script, "script-src 'self'");
});

test('plugins and base-tag tricks are off, and nothing is framed', () => {
  const policy = workspaceCsp('https://api.citelyapp.tech');
  for (const d of ["object-src 'none'", "base-uri 'self'", "frame-src 'none'"]) assert.ok(policy.split(';').map(x => x.trim()).includes(d), d);
});

test('the page may talk to its own API and nothing else', () => {
  assert.equal(directive(workspaceCsp('https://dev-api.citelyapp.tech'), 'connect-src'), "connect-src 'self' https://dev-api.citelyapp.tech wss://dev-api.citelyapp.tech");   // wss: the live channel of an organization file (an http origin does not cover a socket)
  assert.equal(directive(workspaceCsp('http://127.0.0.1:8000/'), 'connect-src'), "connect-src 'self' http://127.0.0.1:8000 ws://127.0.0.1:8000");
});

test('an API address that is not a plain origin is refused, so it cannot widen the policy', () => {
  for (const bad of ['', 'not a url', "https://x.test; script-src *", "https://x.test'", 'javascript:alert(1)', 'https://a.test https://b.test'])
    assert.throws(() => workspaceCsp(bad), /API address/, bad);
});

test('document viewers keep what they need: blob workers and images, inline styles', () => {
  const policy = workspaceCsp('https://api.citelyapp.tech');
  assert.match(directive(policy, 'worker-src'), /'self' blob:/);
  assert.match(directive(policy, 'img-src'), /data: blob:/);
  assert.match(directive(policy, 'style-src'), /'unsafe-inline'/);
});

test('the policy is added to a page once, at the very start of its head', () => {
  const html = '<!doctype html><html><head><meta charset="UTF-8"><title>x</title></head><body></body></html>';
  const once = injectCsp(html, "script-src 'self'");
  assert.ok(once.indexOf('Content-Security-Policy') < once.indexOf('charset') || once.indexOf('Content-Security-Policy') < once.indexOf('<title>'));
  assert.equal(injectCsp(once, "script-src 'self'"), once);               // a second run changes nothing
  assert.throws(() => injectCsp('<p>no head</p>', 'x'), /head/);
});

test('the workspace and demo pages carry no inline script, so the policy does not break them', () => {
  for (const file of ['studio.html', 'demo.html']) {
    const html = readFileSync(new URL('../public/' + file, import.meta.url), 'utf8');
    assert.equal([...html.matchAll(/<script(?![^>]*\ssrc=)[^>]*>/g)].length, 0, file);
    assert.equal(/\son[a-z]+\s*=/.test(html), false, file + ' has an inline event handler');
  }
});
