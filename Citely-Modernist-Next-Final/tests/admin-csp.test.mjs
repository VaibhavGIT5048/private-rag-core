import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { sha256Source, inlineScripts, adminCsp, protectAdminPage, uncoveredScripts, adminApiOrigins } from '../lib/csp.mjs';

const directive = (policy, name) => policy.split(';').map(d => d.trim()).find(d => d.startsWith(name + ' ')) || '';
const page = (head, body = '') => `<!doctype html><html><head><meta charset="UTF-8">${head}</head><body>${body}</body></html>`;

test('a script is hashed as the browser does: SHA-256 of its exact text, base64, in quotes', () => {
  assert.equal(sha256Source('abc'), "'sha256-ungWv48Bz+pBQUDeXa4iI7ADYaOWF3qctBD/YfIAFa0='");
});

test('only inline scripts that run are found: not src scripts, not data blocks', () => {
  const html = page('<script src="/a.js"></script><script>one()</script><script type="application/ld+json">{"a":1}</script><script type="module">two()</script>');
  assert.deepEqual(inlineScripts(html), ['one()', 'two()']);
});

test('the policy lists the hashes and never allows inline script or eval', () => {
  const policy = adminCsp([sha256Source('one()')], ['https://api.citelyapp.tech']);
  const script = directive(policy, 'script-src');
  assert.equal(script, `script-src 'self' ${sha256Source('one()')}`);
  assert.doesNotMatch(script, /unsafe-(inline|eval)/);
  for (const d of ["object-src 'none'", "base-uri 'self'", "form-action 'self'", "frame-src 'none'", "default-src 'self'"]) assert.ok(policy.split(';').map(x => x.trim()).includes(d), d);
  assert.match(directive(policy, 'style-src'), /'unsafe-inline'/);                      // accepted: React's inline styles
  assert.doesNotMatch(policy, /frame-ancestors/);                                        // ignored in a meta tag: it is a response header
});

test('the console may talk to its own API origins and nothing else', () => {
  const policy = adminCsp([], ['https://api.citelyapp.tech', 'https://dev-api.citelyapp.tech']);
  assert.equal(directive(policy, 'connect-src'), "connect-src 'self' https://api.citelyapp.tech https://dev-api.citelyapp.tech");
});

test('an environment address that is not a plain origin is refused, so it cannot widen the policy', () => {
  for (const bad of ["https://x.test; script-src *", "https://x.test'", 'javascript:alert(1)', 'not a url', 'https://a.test https://b.test'])
    assert.throws(() => adminApiOrigins(JSON.stringify([{ id: 'prod', api: bad }])), /API address/, bad);
  assert.deepEqual(adminApiOrigins(JSON.stringify([{ id: 'prod', api: 'https://api.citelyapp.tech/' }, { id: 'dev', api: 'https://api.citelyapp.tech' }])), ['https://api.citelyapp.tech']);
  assert.throws(() => adminApiOrigins(''), /NEXT_PUBLIC_ADMIN_ENVS/);
});

test('protecting a page hashes exactly its own inline scripts, and a second run changes nothing', () => {
  const html = page('<script>theme()</script>', '<script>self.__next_f.push([1,"x"])</script><script src="/_next/a.js"></script>');
  const once = protectAdminPage(html, ['https://api.citelyapp.tech']);
  assert.match(once, /<head><meta http-equiv="Content-Security-Policy"/);              // first thing in the head
  assert.ok(once.includes(sha256Source('theme()').slice(1, -1)) && once.includes(sha256Source('self.__next_f.push([1,"x"])').slice(1, -1)));
  assert.deepEqual(uncoveredScripts(once), []);
  assert.equal(protectAdminPage(once, ['https://api.citelyapp.tech']), once);
});

test('a script that is not in the page policy is reported as uncovered', () => {
  const protectedPage = protectAdminPage(page('<script>ok()</script>'), []);
  const tampered = protectedPage.replace('</body>', '<script>evil()</script></body>');
  assert.deepEqual(uncoveredScripts(tampered), ['evil()']);
});

// ---- the build step, run for real on fixture folders ----

const script = new URL('../scripts/add-admin-csp.mjs', import.meta.url).pathname;
const ENVS = JSON.stringify([{ id: 'prod', name: 'Prod', site: 'https://citelyapp.tech', api: 'https://api.citelyapp.tech' }]);
function fixture(files) {
  const dir = mkdtempSync(path.join(tmpdir(), 'admin-csp-'));
  for (const [name, html] of Object.entries(files)) { mkdirSync(path.dirname(path.join(dir, name)), { recursive: true }); writeFileSync(path.join(dir, name), html); }
  return dir;
}
const run = (dir, env = {}) => spawnSync(process.execPath, [script, '--dir', dir], { encoding: 'utf8', env: { PATH: process.env.PATH, NEXT_PUBLIC_ADMIN_SITE: 'true', NEXT_PUBLIC_ADMIN_ENVS: ENVS, ...env } });

test('the build step protects every page of the admin site, including nested ones', () => {
  const dir = fixture({ 'index.html': page('<script>a()</script>'), 'auth/callback/index.html': page('<script>b()</script>') });
  const r = run(dir);
  assert.equal(r.status, 0, r.stderr);
  for (const f of ['index.html', 'auth/callback/index.html']) {
    const html = readFileSync(path.join(dir, f), 'utf8');
    assert.match(html, /http-equiv="Content-Security-Policy"/, f);
    assert.deepEqual(uncoveredScripts(html), [], f);
  }
});

test('the build fails when a page has an inline script its policy does not cover', () => {
  const covered = protectAdminPage(page('<script>ok()</script>'), []);
  const dir = fixture({ 'index.html': covered.replace('</body>', '<script>sneaked()</script></body>') });
  const r = run(dir);
  assert.notEqual(r.status, 0);
  assert.match(r.stderr, /not covered/);
  assert.match(r.stderr, /index\.html/);
});

test('the build fails, rather than publish an unprotected admin site, when there is nothing to protect or no API list', () => {
  assert.notEqual(run(fixture({}), {}).status, 0);                                                           // no pages at all
  assert.notEqual(run(fixture({ 'index.html': page('') }), { NEXT_PUBLIC_ADMIN_ENVS: '' }).status, 0);       // no environments
});

test('it does nothing for any build that is not the admin site', () => {
  const dir = fixture({ 'index.html': page('<script>a()</script>') });
  const r = run(dir, { NEXT_PUBLIC_ADMIN_SITE: 'false' });
  assert.equal(r.status, 0, r.stderr);
  assert.doesNotMatch(readFileSync(path.join(dir, 'index.html'), 'utf8'), /Content-Security-Policy/);
});

test('npm run build runs it after the workspace policy step', () => {
  const build = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8')).scripts.build;
  assert.ok(build.indexOf('scripts/add-csp.mjs') > 0 && build.indexOf('scripts/add-admin-csp.mjs') > build.indexOf('scripts/add-csp.mjs'), build);
});
