import test from 'node:test';
import assert from 'node:assert/strict';
import { safeHref } from '../lib/safe-link.mjs';

test('web, mail and in-page links are kept', () => {
  for (const href of ['https://example.org/a?b=1', 'http://example.org', 'mailto:someone@example.org', '#section-2', 'HTTPS://EXAMPLE.ORG'])
    assert.equal(safeHref(href), href, href);
});

test('script-capable and unknown schemes are dropped, however they are disguised', () => {
  for (const href of [
    'javascript:alert(1)', 'JaVaScRiPt:alert(1)', ' javascript:alert(1)', '\tjavascript:alert(1)',
    'java\tscript:alert(1)', 'java\nscript:alert(1)', 'java\r\nscript:alert(1)', '\u0001javascript:alert(1)',
    'data:text/html,<script>alert(1)</script>', 'vbscript:msgbox(1)', 'file:///etc/passwd', 'blob:https://example.org/x',
    'ftp://example.org', 'tel:+123', 'jav&#x09;ascript:alert(1)',
  ]) assert.equal(safeHref(href), null, JSON.stringify(href));
});

test('a link with no scheme at all is dropped: a document has no page to be relative to', () => {
  for (const href of ['/admin', '//example.org', 'page.html', '../x', '']) assert.equal(safeHref(href), null, href);
});

test('anything that is not a string is dropped', () => {
  for (const href of [null, undefined, 5, {}]) assert.equal(safeHref(href), null);
});
