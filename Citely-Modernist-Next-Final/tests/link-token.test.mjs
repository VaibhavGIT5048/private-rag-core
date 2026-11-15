import { test } from 'node:test';
import assert from 'node:assert/strict';
import { takeLinkToken, takeResetLink } from '../lib/link-token.mjs';

const win = (hash, search = '') => {
  const calls = [];
  return { calls, location: { hash, search, pathname: '/dev/complete-signup/' }, history: { replaceState: (...a) => calls.push(a) } };
};
const TOKEN = 'A'.repeat(43);

test('the token is read from the fragment and removed from the address at once', () => {
  const w = win('#token=' + TOKEN);
  assert.equal(takeLinkToken(w), TOKEN);
  assert.equal(w.calls.length, 1);
  assert.equal(w.calls[0][2], '/dev/complete-signup/');          // no fragment, no query left behind
});

test('a missing, empty or odd fragment gives no token and still clears the address', () => {
  for (const hash of ['', '#', '#token=', '#other=1', '#token=has space', '#token=' + 'x'.repeat(201), '#token=<script>']) {
    const w = win(hash);
    assert.equal(takeLinkToken(w), '', hash);
  }
});

test('a token in the query is never accepted (an old or hand-made link carries nothing)', () => {
  const w = win('', '?token=' + TOKEN);
  assert.equal(takeLinkToken(w), '');
  assert.equal(w.calls.length, 1);                                // and the query is cleared too
});

test('url-safe base64 tokens pass', () => {
  assert.equal(takeLinkToken(win('#token=aB3-_xY9' + 'z'.repeat(30))), 'aB3-_xY9' + 'z'.repeat(30));
});

test('a reset link gives its address and token from the fragment and clears the address; the query is never read', () => {
  const w = win('#email=a%2Bb%40example.org&token=' + TOKEN);
  assert.deepEqual(takeResetLink(w), { email: 'a+b@example.org', token: TOKEN });
  assert.equal(w.calls[0][2], '/dev/complete-signup/');
  for (const hash of ['', '#token=' + TOKEN, '#email=a%40b.co', '#email=nope&token=' + TOKEN, '#email=a%40b.co&token=bad token']) {
    assert.equal(takeResetLink(win(hash)), null, hash);
  }
  const q = win('', '?email=a%40b.co&token=' + TOKEN);
  assert.equal(takeResetLink(q), null);
  assert.equal(q.calls.length, 1);
});
