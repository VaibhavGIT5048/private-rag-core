import test from 'node:test';
import assert from 'node:assert/strict';
import { flowReducer, FORM, readTicket, writeTicket, canAskAgain, askAgainAt, TICKET_KEY, TICKET_DAYS, ASK_AGAIN_DAYS } from '../lib/demo-flow.mjs';

const ticket = { id: 'r1', token: 't', email: 'a@x.example' };
const store = () => { const m = {}; return { getItem: k => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = v; }, removeItem: k => { delete m[k]; }, m }; };
const DAY = 86_400_000;
const tracking = (status, decidedAt = null) => ({ kind: 'tracking', ticket, status, decidedAt });

test('a sent request with an id is tracked, one without is only "sent"', () => {
  assert.deepEqual(flowReducer(FORM, { type: 'sent', ticket }), tracking(null));
  assert.deepEqual(flowReducer(FORM, { type: 'sent' }), { kind: 'sent' });
});

test('every refused move leaves the flow as it was', () => {
  assert.equal(flowReducer(FORM, { type: 'status', status: 'approved' }), FORM);        // no request to have a status
  assert.equal(flowReducer(FORM, { type: 'gone' }), FORM);
  assert.equal(flowReducer(FORM, { type: 'used' }), FORM);
  assert.equal(flowReducer(FORM, { type: 'again', now: 0 }), FORM);
  const sent = { kind: 'sent' };
  assert.equal(flowReducer(sent, { type: 'status', status: 'approved' }), sent);
  assert.equal(flowReducer(sent, { type: 'restore', ticket }), sent);                   // a restored ticket never replaces a live view
  const pending = tracking('pending');
  assert.equal(flowReducer(pending, { type: 'again', now: Date.now() + 99 * DAY }), pending);   // only a decline can ask again
  assert.equal(flowReducer(pending, { type: 'used' }), pending);
});

test('approved moves on once used; a missing request returns to the form', () => {
  assert.equal(flowReducer(tracking('approved'), { type: 'used' }), FORM);
  assert.equal(flowReducer(tracking('pending'), { type: 'gone' }), FORM);
  assert.deepEqual(flowReducer(tracking(null), { type: 'status', status: 'declined', decidedAt: '2026-11-01T00:00:00+00:00' }), tracking('declined', '2026-11-01T00:00:00+00:00'));
});

test('a declined request can be asked again only after the cool-off, and never from an unknown decision time', () => {
  const decided = '2026-11-01T00:00:00+00:00', at = Date.parse(decided);
  const declined = tracking('declined', decided);
  assert.equal(flowReducer(declined, { type: 'again', now: at + (ASK_AGAIN_DAYS * DAY) - 1 }), declined);
  assert.equal(flowReducer(declined, { type: 'again', now: at + ASK_AGAIN_DAYS * DAY }), FORM);
  assert.equal(canAskAgain(null, Date.now() + 999 * DAY), false);
  assert.equal(canAskAgain('not a date', Date.now() + 999 * DAY), false);
  assert.equal(askAgainAt(decided).getTime(), at + ASK_AGAIN_DAYS * DAY);
});

test('the preview reset only applies to the sent view', () => {
  assert.equal(flowReducer({ kind: 'sent' }, { type: 'reset' }), FORM);
  const t = tracking('pending');
  assert.equal(flowReducer(t, { type: 'reset' }), t);
});

test('a ticket is stored with its time, read back, and dropped when old, malformed or incomplete', () => {
  const s = store();
  writeTicket(s, ticket, 1000);
  assert.deepEqual(readTicket(s, 1000 + DAY), { ...ticket, at: 1000 });
  assert.equal(readTicket(s, 1000 + (TICKET_DAYS * DAY) + 1), null);
  assert.equal(s.m[TICKET_KEY], undefined);                                           // the expired one is removed
  s.setItem(TICKET_KEY, '{"id":"r","token":"t"}');                                    // saved before this rule: kept, its clock starts now
  assert.deepEqual(readTicket(s, 5000), { id: 'r', token: 't', at: 5000 });
  assert.equal(JSON.parse(s.m[TICKET_KEY]).at, 5000);
  s.setItem(TICKET_KEY, '{"id":"r"}');                                                // incomplete: dropped
  assert.equal(readTicket(s), null);
  s.setItem(TICKET_KEY, 'nope');
  assert.equal(readTicket(s), null);
  writeTicket(s, ticket); writeTicket(s, null);
  assert.equal(s.m[TICKET_KEY], undefined);
});

test('storage that throws never breaks the page', () => {
  const broken = { getItem() { throw new Error('x'); }, setItem() { throw new Error('x'); }, removeItem() { throw new Error('x'); } };
  assert.equal(readTicket(broken), null);
  assert.doesNotThrow(() => writeTicket(broken, ticket));
});
