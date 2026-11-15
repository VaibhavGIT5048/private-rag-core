import test from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync } from 'node:fs';
import { countsPage, PUBLIC_PAGES } from '../lib/analytics-pages.mjs';

test('the public marketing and documentation pages are counted', () => {
  for (const path of ['/', '/faq', '/faq/', '/features', '/privacy', '/signin', '/documentation', '/blog/some-post', '/try-demo'])
    assert.equal(countsPage(path), true, path);
});

test('signed-in, account-flow and admin pages are never counted', () => {
  for (const path of ['/home', '/workbench', '/review', '/complete-signup', '/confirm-signin', '/reset-password', '/forgot-password', '/auth/callback', '/admin', '/admin/users'])
    assert.equal(countsPage(path), false, path);
});

test('a page nobody listed is not counted: new pages start private', () => {
  for (const path of ['/new-private-page', '/studio', '/home/anything', '/faqs', '/faq-private']) assert.equal(countsPage(path), false, path);
});

test('every app route is either listed as public or deliberately not', () => {
  const routes = readdirSync(new URL('../app', import.meta.url), { withFileTypes: true }).filter(d => d.isDirectory()).map(d => '/' + d.name);
  const notCounted = new Set(['/admin', '/auth', '/llms.txt', '/forgot-password', '/home', '/reset-password', '/review', '/complete-signup', '/confirm-signin', '/workbench']);
  for (const route of routes) assert.ok(PUBLIC_PAGES.includes(route) || notCounted.has(route), `${route} is in neither list: decide whether analytics may count it`);
});

test('a query string is counted only when every parameter is a declared one with a harmless value', () => {
  for (const path of ['/signin?mode=signup', '/signin/?mode=signin', '/blog?category=Guides', '/faq?', '/privacy#policy-section-3'])
    assert.equal(countsPage(path), true, path);
  for (const path of ['/signin?email=a%40b.example', '/signin/?mode=signup&email=a%40b.example', '/faq?utm_source=x', '/signin?mode=a%40b.example',
    '/signin?reason=suspended', '/signin?mode=signup&mode=x', '/blog?category=a.b%40c', '/home?mode=signup', '/faq?token=abc', '//faq', '/\\faq', 'faq', ''])
    assert.equal(countsPage(path), false, path);
});
