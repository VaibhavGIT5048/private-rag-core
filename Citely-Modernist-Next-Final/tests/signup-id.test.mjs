import { test } from 'node:test';
import assert from 'node:assert/strict';
import { newSignupId, currentSignupId, clearSignupId, hasSignupId, SIGNUP_ID_STORAGE } from '../lib/signup-id.mjs';

const SHAPE = /^[A-Za-z0-9_-]{16,64}$/;                // the server's rule (APP/schemas.py SignupId)
const store = (initial = {}) => { const m = { ...initial }; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = v; }, removeItem: k => { delete m[k]; }, m }; };

test('a new sign-up makes a random id of the shape the server accepts, and keeps it', () => {
  const s = store(), id = newSignupId(s);
  assert.match(id, SHAPE);
  assert.equal(s.m[SIGNUP_ID_STORAGE], id);
});

test('every sign-up gets its own id', () => {
  const s = store();
  assert.notEqual(newSignupId(s), newSignupId(s));
});

test('verify and resend use the id the sign-up made', () => {
  const s = store(), id = newSignupId(s);
  assert.equal(currentSignupId(s), id);
});

test('a tab that did not start the sign-up sends an unrelated valid id', () => {
  const a = currentSignupId(store()), b = currentSignupId(store());
  assert.match(a, SHAPE);
  assert.notEqual(a, b);
});

test('a stored value of the wrong shape is not sent', () => {
  assert.match(currentSignupId(store({ [SIGNUP_ID_STORAGE]: 'bad value!' })), SHAPE);
});

test('blocked storage does not break sign-up', () => {
  const blocked = { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); }, removeItem() { throw new Error('blocked'); } };
  assert.match(newSignupId(blocked), SHAPE);
  assert.match(currentSignupId(blocked), SHAPE);
  assert.doesNotThrow(() => clearSignupId(blocked));
});

test('clearing forgets the id', () => {
  const s = store(), id = newSignupId(s);
  clearSignupId(s);
  assert.notEqual(currentSignupId(s), id);
});

test('a tab knows whether it started a sign-up, without asking the server', () => {
  const s = store();
  assert.equal(hasSignupId(s), false);
  newSignupId(s);
  assert.equal(hasSignupId(s), true);
  assert.equal(hasSignupId(store({ [SIGNUP_ID_STORAGE]: 'bad id' })), false);
  assert.equal(hasSignupId({ getItem() { throw new Error('blocked'); } }), false);
});
