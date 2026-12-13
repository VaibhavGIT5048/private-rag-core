import {test} from 'node:test';
import assert from 'node:assert/strict';
import {statSync} from 'node:fs';
import {articles, faqs, tour, useCases, launchVideo} from '../components/original-plus/data.mjs';
import {PUBLIC_ROUTES, articleSchema, videoSchema} from '../lib/seo-data.mjs';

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

test('the launch film is served by Citely itself: no YouTube, nothing to load before it is asked for', () => {
  assert.equal(launchVideo.src, '/citely-launch-film.mp4');
  assert.equal(launchVideo.poster, '/citely-launch-film-poster.jpg');
  assert.ok(statSync(new URL('../public/citely-launch-film.mp4', import.meta.url)).size <= 6_000_000);
  assert.ok(statSync(new URL('../public/citely-launch-film-poster.jpg', import.meta.url)).size <= 200_000);
});

test('search engines and answer engines can find every guide and read the film and each article', () => {
  for (const a of articles) assert.ok(PUBLIC_ROUTES.includes('/blog/' + a.slug + '/'), a.slug);
  const video = videoSchema('https://citelyapp.tech');
  assert.equal(video['@type'], 'VideoObject');
  assert.equal(video.contentUrl, 'https://citelyapp.tech/citely-launch-film.mp4');
  assert.equal(video.duration, 'PT1M11S');
  for (const key of ['name', 'description', 'thumbnailUrl', 'uploadDate']) assert.ok(video[key], key);
  const post = articleSchema(articles.find(a => a.slug === 'calculations-in-chat'), 'https://citelyapp.tech');
  assert.equal(post['@type'], 'BlogPosting');
  assert.equal(post.headline, 'Ask Citely to do the math');
  assert.equal(post.mainEntityOfPage, 'https://citelyapp.tech/blog/calculations-in-chat/');
  assert.equal(post.publisher.name, 'Citely');
});

import {STEPS, START, guide} from '../components/original-plus/guide.mjs';
const at = (step, screen = 'ready') => ({step, screen});
test('the guided demo moves one step at a time, only from the step a move names, and restarts only when done', () => {
  assert.deepEqual(STEPS, ['upload', 'pick', 'open', 'ask', 'cite', 'done']);
  assert.deepEqual(START, at('upload', 'loading'));
  let state = guide(START, {type: 'loaded', step: 'upload'});
  for (const s of STEPS.slice(0, -1)) {
    state = guide(state, {type: 'do', step: s});
    assert.deepEqual(state, at(STEPS[STEPS.indexOf(s) + 1], 'loading'));   // each new screen loads before it can be used
    state = guide(state, {type: 'loaded', step: state.step});
  }
  assert.deepEqual(state, at('done'));
  assert.deepEqual(guide(at('done'), {type: 'do', step: 'done'}), at('done'));
  assert.deepEqual(guide(at('pick'), {type: 'do', step: 'upload'}), at('pick'));        // a late second click or timer is refused
  assert.deepEqual(guide(at('pick'), {type: 'do', step: 'open'}), at('pick'));          // no skipping ahead
  assert.deepEqual(guide(at('pick'), {type: 'restart'}), at('pick'));                   // restart only from done
  assert.deepEqual(guide(at('done'), {type: 'restart'}), at('upload', 'loading'));
  assert.deepEqual(guide(at('open'), {type: 'nonsense'}), at('open'));
});

test('the guided demo waits for each screen: no move until it has loaded, a stale load is ignored, and a failed one can be retried', () => {
  assert.deepEqual(guide(at('pick', 'loading'), {type: 'do', step: 'pick'}), at('pick', 'loading'));     // nothing to press yet
  assert.deepEqual(guide(at('pick', 'loading'), {type: 'loaded', step: 'upload'}), at('pick', 'loading')); // the previous screen's load
  assert.deepEqual(guide(at('pick'), {type: 'loaded', step: 'pick'}), at('pick'));
  assert.deepEqual(guide(at('pick', 'loading'), {type: 'failed', step: 'pick'}), at('pick', 'failed'));
  assert.deepEqual(guide(at('pick', 'loading'), {type: 'failed', step: 'upload'}), at('pick', 'loading'));
  assert.deepEqual(guide(at('pick', 'failed'), {type: 'loaded', step: 'pick'}), at('pick', 'failed'));    // only a retry leaves failed
  assert.deepEqual(guide(at('pick', 'failed'), {type: 'do', step: 'pick'}), at('pick', 'failed'));
  assert.deepEqual(guide(at('pick', 'failed'), {type: 'retry', step: 'pick'}), at('pick', 'loading'));
  assert.deepEqual(guide(at('pick'), {type: 'retry', step: 'pick'}), at('pick'));
  assert.deepEqual(guide(at('done', 'loading'), {type: 'restart'}), at('done', 'loading'));
});

test('every guided-demo step but the last has a spot on a real button, inside the picture', async () => {
  const {default: spots} = await import('../public/original/assets/product-screenshots/demo-steps.json', {with: {type: 'json'}});
  for (const s of STEPS.slice(0, -1)) {
    const p = spots[s];
    assert.ok(p && p.label, s);
    for (const v of [p.x, p.y, p.x + p.w, p.y + p.h]) assert.ok(v > 0 && v < 1, s);
  }
});
