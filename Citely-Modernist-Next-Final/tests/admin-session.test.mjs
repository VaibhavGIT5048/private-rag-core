import test from 'node:test';
import assert from 'node:assert/strict';
import { usesCookie, requestAuth, requireProductionAdminEnv } from '../lib/admin-session.mjs';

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
    assert.equal(a.headers.Authorization, undefined, env);
  }
});

test('a cookie environment says every call is the console, so the API keeps the console its own session', () => {
  for (const env of ['prod', 'dev']) assert.deepEqual(requestAuth(env, null).headers, { 'X-Citely-Client': 'admin' }, env);
  assert.equal(requestAuth('hack', null).headers['X-Citely-Client'], 'admin');      // every environment says so: its sign-in keeps the code step
});

test('a Bearer environment sends its token and never the cookie', () => {
  const a = requestAuth('hack', 'tab-token');
  assert.equal(a.credentials, 'omit');
  assert.deepEqual(a.headers, { 'X-Citely-Client': 'admin', 'X-Session-Transport': 'bearer', Authorization: 'Bearer tab-token' });
  assert.deepEqual(requestAuth('hack', null).headers, { 'X-Citely-Client': 'admin', 'X-Session-Transport': 'bearer' });
});

test('an admin build fails closed without its production API', () => {
  assert.throws(() => requireProductionAdminEnv([{id: 'dev', api: 'https://dev-api.example'}], true), /production API/);
  assert.throws(() => requireProductionAdminEnv([{id: 'prod', api: ''}], true), /production API/);
  assert.doesNotThrow(() => requireProductionAdminEnv([{id: 'prod', api: 'https://api.example'}], true));
});
