import test from 'node:test';
import assert from 'node:assert/strict';
import { rememberPendingEmail, pendingEmail, forgetPendingEmail, PENDING_EMAIL_STORAGE } from '../lib/pending-email.mjs';

const store = () => { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k) }; };

test('the address a sign-up used is remembered for the verify page, in this tab only', () => {
  const s = store();
  rememberPendingEmail('judge@example.org', s);
  assert.equal(pendingEmail(s), 'judge@example.org');
  assert.ok(PENDING_EMAIL_STORAGE.startsWith('rag.'));
});

test('nothing remembered gives an empty address, so the page asks for one', () => {
  assert.equal(pendingEmail(store()), '');
});

test('a remembered value that is not an address is ignored', () => {
  const s = store();
  s.setItem(PENDING_EMAIL_STORAGE, '<script>alert(1)</script>');
  assert.equal(pendingEmail(s), '');
});

test('blocked storage never throws', () => {
  const blocked = { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); } };
  assert.doesNotThrow(() => rememberPendingEmail('a@b.co', blocked));
  assert.equal(pendingEmail(blocked), '');
});

test('the address is forgotten once it has done its job, and forgetting never throws', () => {
  const s = store();
  rememberPendingEmail('judge@example.org', s);
  forgetPendingEmail(s);
  assert.equal(pendingEmail(s), '');
  assert.doesNotThrow(() => forgetPendingEmail({ removeItem() { throw new Error('blocked'); } }));
});
