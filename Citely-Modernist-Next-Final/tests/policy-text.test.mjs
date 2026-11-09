import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// The policy is data in lib/privacyPolicy.ts; these check what a reader is promised about cookies, storage and Cloudflare.
const source = readFileSync(new URL('../lib/privacyPolicy.ts', import.meta.url), 'utf8');
const section = (heading) => {
  const start = source.indexOf(`heading: '${heading}'`);
  assert.ok(start >= 0, `missing section: ${heading}`);
  const next = source.indexOf('heading:', start + 10);
  return source.slice(start, next < 0 ? undefined : next);
};

test('a section says what cookies and similar storage the service uses, and that analytics is the visitor\'s choice', () => {
  const text = section('Cookies and similar storage');
  for (const part of [/session cookie/i, /HttpOnly/, /strictly necessary/i, /theme/i, /sessionStorage|this tab|your browser/i, /Cloudflare Web Analytics/, /only if you (accept|choose|allow)/i, /Cookie settings/])
    assert.match(text, part, String(part));
});

test('the policy says API traffic passes through Cloudflare, which can see it in transit', () => {
  const text = section('Where it goes');
  assert.match(text, /API[^.]*Cloudflare|Cloudflare[^.]*API/);
  assert.match(text, /in transit/i);
  assert.match(text, /files you upload/i);
});

test('the visit-count line no longer says it is always on', () => {
  assert.doesNotMatch(section('What we collect'), /Cloudflare Web Analytics counts page views on our public pages[^.]*without cookies and without any account information\. It is never loaded/);
  assert.match(section('What we collect'), /only if you accept/i);
});

test('the policy is dated for this change', () => {
  assert.match(source, /PRIVACY_POLICY_EFFECTIVE_DATE = 'November 8, 2026'/);
});
