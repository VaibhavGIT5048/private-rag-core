import {test} from 'node:test';
import assert from 'node:assert/strict';
import {statSync} from 'node:fs';
import {articles, faqs, tour, useCases, launchVideo} from '../components/original-plus/data.mjs';

const guides = ['how-citely-works','personal-workspace','organizations','team-chat','document-chat-source-citations','calculations-in-chat','highlights-and-notes'];

test('the journal covers every workflow the landing page shows, each in at least four steps', () => {
  for (const slug of guides) {
    const matches = articles.filter(article => article.slug === slug);
    assert.equal(matches.length, 1, slug);
    assert.ok(matches[0].sections.length >= 4, slug);
  }
  assert.doesNotMatch(faqs.flat().join(' '), /request (a )?demo/i);
});

test('every tour step and use case points to a guide that exists', () => {
  const slugs = new Set(articles.map(a => a.slug));
  for (const step of tour) assert.ok(slugs.has(step.href.replace('/blog/', '')), step.href);
  for (const use of useCases) assert.ok(slugs.has(use.href.replace('/blog/', '')), use.href);
  assert.equal(useCases.length, 6);
});

test('every tour GIF has a still and stays within the size budget', () => {
  assert.equal(tour.length, 6);
  for (const {key} of tour) {
    assert.ok(statSync(new URL(`../public/tour/${key}.gif`, import.meta.url)).size <= 600_000, key);
    assert.ok(statSync(new URL(`../public/tour/${key}.webp`, import.meta.url)).size <= 80_000, key);
  }
});

test('the launch video is the YouTube film in privacy-enhanced mode, started only by the click', () => {
  const url = new URL(launchVideo);
  assert.equal(url.origin, 'https://www.youtube-nocookie.com');
  assert.equal(url.pathname, '/embed/BUTkOkWEIuU');
  assert.equal(url.searchParams.get('autoplay'), '1');
});
