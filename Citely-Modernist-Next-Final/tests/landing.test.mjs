import {test} from 'node:test';
import assert from 'node:assert/strict';
import {articles, faqs} from '../components/original-plus/data.mjs';

test('the journal covers the workflows linked from the landing page', () => {
  for (const slug of ['how-citely-works','personal-workspace','organizations','team-chat','document-chat-source-citations']) {
    const matches = articles.filter(article => article.slug === slug);
    assert.equal(matches.length, 1, slug);
    assert.ok(matches[0].sections.length >= 3);
  }
  assert.doesNotMatch(faqs.flat().join(' '), /request (a )?demo/i);
});
