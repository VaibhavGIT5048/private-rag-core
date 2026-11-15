import test from 'node:test';
import assert from 'node:assert/strict';
import { ENV_STATES, initialEnvState, envTransition, eventForFailure, rebaseForm } from '../lib/admin-console.mjs';
import { sessionEpoch, bumpSessionEpoch } from '../lib/admin-session.mjs';

const at = (state, message) => (message === undefined ? { state } : { state, message });

test('the environment states are declared once', () => {
  assert.deepEqual([...ENV_STATES], ['checking', 'signin', 'ready', 'notadmin', 'unavailable', 'error']);
  assert.ok(Object.isFrozen(ENV_STATES));
});

test('where an environment starts: confirmed admin, a session to check, or the sign-in form', () => {
  assert.deepEqual(initialEnvState({ hasSession: true, confirmed: true }), at('ready'));
  assert.deepEqual(initialEnvState({ hasSession: true, confirmed: false }), at('checking'));
  assert.deepEqual(initialEnvState({ hasSession: false, confirmed: false }), at('signin'));
  assert.deepEqual(initialEnvState({ hasSession: false, confirmed: true }), at('signin'));   // an "ok" flag without a session means nothing
});

test('every allowed move', () => {
  const moves = [
    ['checking', 'ok', 'ready'], ['checking', 'unauthorized', 'signin'], ['checking', 'forbidden', 'notadmin'],
    ['checking', 'missing', 'unavailable'], ['checking', 'failed', 'error'], ['checking', 'signedOut', 'signin'], ['checking', 'check', 'checking'],
    ['signin', 'check', 'checking'],
    ['ready', 'check', 'ready'], ['ready', 'ok', 'ready'], ['ready', 'unauthorized', 'signin'], ['ready', 'forbidden', 'notadmin'],
    ['ready', 'missing', 'unavailable'], ['ready', 'failed', 'error'], ['ready', 'signedOut', 'signin'],
    ['notadmin', 'check', 'checking'], ['notadmin', 'unauthorized', 'signin'], ['notadmin', 'signedOut', 'signin'],
    ['unavailable', 'check', 'checking'], ['unavailable', 'unauthorized', 'signin'], ['unavailable', 'signedOut', 'signin'],
    ['error', 'check', 'checking'], ['error', 'ok', 'ready'], ['error', 'unauthorized', 'signin'], ['error', 'signedOut', 'signin'],
  ];
  for (const [from, type, to] of moves) assert.equal(envTransition(at(from), { type }).state, to, `${from} --${type}--> ${to}`);
});

test('every other move is refused and leaves the state as it was (the same object)', () => {
  const refused = [
    ['signin', 'ok'], ['signin', 'failed'], ['signin', 'forbidden'], ['signin', 'missing'], ['signin', 'unauthorized'], ['signin', 'signedOut'],
    ['notadmin', 'ok'], ['notadmin', 'failed'], ['notadmin', 'missing'],
    ['unavailable', 'ok'], ['unavailable', 'forbidden'],
    ['error', 'failed'], ['error', 'forbidden'],
    ['ready', 'nonsense'], ['checking', undefined],
  ];
  for (const [from, type] of refused) {
    const s = at(from);
    assert.equal(envTransition(s, { type }), s, `${from} refuses ${type}`);
  }
});

test('a late answer cannot undo a sign-out: signin refuses ok, so a stale success never shows the console', () => {
  let s = at('ready');
  s = envTransition(s, { type: 'unauthorized' });
  s = envTransition(s, { type: 'ok' });
  assert.equal(s.state, 'signin');
});

test('the error state carries its message; leaving it drops the message', () => {
  const failed = envTransition(at('checking'), { type: 'failed', message: 'HTTP 500' });
  assert.deepEqual(failed, at('error', 'HTTP 500'));
  assert.deepEqual(envTransition(failed, { type: 'check' }), at('checking'));
  assert.deepEqual(envTransition(at('checking'), { type: 'failed' }), at('error', 'Something went wrong.'));
});

test('an unknown current state is refused, not guessed', () => {
  const s = { state: 'bogus' };
  assert.equal(envTransition(s, { type: 'ok' }), s);
});

test('a failed request maps to one event: any 401 signs out, wherever it came from', () => {
  for (const state of ENV_STATES) assert.equal(eventForFailure(401, state), 'unauthorized', state);
  assert.equal(eventForFailure(403, 'checking'), 'forbidden');
  assert.equal(eventForFailure(404, 'checking'), 'missing');
  assert.equal(eventForFailure(500, 'checking'), 'failed');
  assert.equal(eventForFailure(500, 'ready'), 'failed');
  assert.equal(eventForFailure(null, 'checking'), 'failed');
  assert.equal(eventForFailure(null, 'ready'), null);        // unreachable for now: keep what is shown, the sections report it
});

test('rebaseForm: a refetch never replaces a value the admin edited and did not save', () => {
  const base = { uploads: 3, questions: 5, period: 'total', enabled: true };
  const form = { ...base, uploads: 9 };                                    // edited, not saved
  const next = { uploads: 3, questions: 7, period: 'total', enabled: true }; // someone else changed questions
  assert.deepEqual(rebaseForm(form, base, next), { uploads: 9, questions: 7, period: 'total', enabled: true });
});

test('rebaseForm: an untouched form follows the server completely, including new and removed fields', () => {
  const base = { uploads: 3, questions: 5 };
  assert.deepEqual(rebaseForm({ ...base }, base, { uploads: 4, storage_mb: 512 }), { uploads: 4, storage_mb: 512 });
});

test('rebaseForm: edited fields stay even when the server drops them, and an emptied field counts as edited', () => {
  const base = { uploads: 3, questions: 5 };
  assert.deepEqual(rebaseForm({ uploads: '', questions: 5 }, base, { questions: 6 }), { uploads: '', questions: 6 });
});

test('rebaseForm: with nothing to rebase from, the server value is taken', () => {
  assert.deepEqual(rebaseForm(null, null, { uploads: 1 }), { uploads: 1 });
  assert.deepEqual(rebaseForm({ uploads: 2 }, null, { uploads: 1 }), { uploads: 1 });
});

test('session epochs: each sign-in or sign-out starts a new session, per environment', () => {
  const a = sessionEpoch('epoch-test-a'), b = sessionEpoch('epoch-test-b');
  bumpSessionEpoch('epoch-test-a');
  assert.equal(sessionEpoch('epoch-test-a'), a + 1);
  assert.equal(sessionEpoch('epoch-test-b'), b);   // another environment's session is not touched
});
