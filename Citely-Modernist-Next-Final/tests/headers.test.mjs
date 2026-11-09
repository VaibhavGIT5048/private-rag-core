import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Cloudflare Pages (dev, hack and the admin console) reads public/_headers. GitHub Pages (production) ignores
// it and cannot send headers at all, so production gets the same protection from the page's own meta tag
// (lib/csp.mjs) where one exists.
const headers = readFileSync(new URL('../public/_headers', import.meta.url), 'utf8');
const block = headers.split(/\n(?=\S)/).find(b => b.startsWith('/*')) || '';

test('every page is refused to anyone who would frame it', () => {
  assert.match(block, /^\s+X-Frame-Options: DENY$/m);
  assert.match(block, /^\s+Content-Security-Policy: frame-ancestors 'none'$/m);
});

test('browsers are told not to guess a file\'s type, and to send only the origin as referrer across sites', () => {
  assert.match(block, /^\s+X-Content-Type-Options: nosniff$/m);
  assert.match(block, /^\s+Referrer-Policy: strict-origin-when-cross-origin$/m);
});

test('the file is one block for all paths: nothing is left out by a narrower rule', () => {
  assert.equal(headers.split(/\n(?=\S)/).filter(b => b.trim() && !b.startsWith('#')).length, 1);
});
