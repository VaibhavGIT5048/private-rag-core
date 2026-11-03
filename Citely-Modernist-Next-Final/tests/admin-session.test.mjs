import test from 'node:test';
import assert from 'node:assert/strict';
import { usesCookie, requestAuth } from '../lib/admin-session.mjs';

test('prod and dev hold the admin session in the API cookie', () => {
  assert.equal(usesCookie('prod'), true);
  assert.equal(usesCookie('dev'), true);
});

test('hack and any other environment keep the Bearer token for this tab', () => {
  assert.equal(usesCookie('hack'), false);
  assert.equal(usesCookie('this'), false);
  assert.equal(usesCookie('unknown-env'), false);
});

test('a cookie environment sends the cookie and never a token, even if one is still around', () => {
  for (const env of ['prod', 'dev']) {
    const a = requestAuth(env, 'stored-token');
    assert.equal(a.credentials, 'include', env);
    assert.deepEqual(a.headers, {}, env);
  }
});

test('a Bearer environment sends its token and never the cookie', () => {
  const a = requestAuth('hack', 'tab-token');
  assert.equal(a.credentials, 'omit');
  assert.deepEqual(a.headers, { Authorization: 'Bearer tab-token' });
  assert.deepEqual(requestAuth('hack', null).headers, {});
});
