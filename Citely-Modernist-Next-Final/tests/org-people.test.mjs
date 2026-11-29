import test from 'node:test';
import assert from 'node:assert/strict';
import {personLabel,  initialsOf, colourOf, deleteLock, seatCells, invitationOutcome, expiresText, roleWord, viewedText } from '../lib/org-people.mjs';

test('initials come from the email (no display name is stored)', () => {
  assert.equal(initialsOf('priya.shah@example.com'), 'PS');
  assert.equal(initialsOf('arjun@example.com'), 'AR');
  assert.equal(initialsOf('a@example.com'), 'A');
  assert.equal(initialsOf('dev_kapoor+x@example.com'), 'DK');
  assert.equal(initialsOf('élodie@example.com'), 'ÉL', 'accented letters are kept whole');
  assert.equal(initialsOf('😀x@example.com'), '😀X', 'a character outside the basic plane is never split in half');
  assert.equal(initialsOf(''), '?');
  assert.equal(initialsOf(null), '?');
});

test('the colour is decided by the user id, the same every time, and one of the readable palette', () => {
  const a = colourOf('u-123'), b = colourOf('u-123');
  assert.equal(a, b);
  assert.match(a, /^#[0-9a-f]{6}$/);
  const seen = new Set(['u1', 'u2', 'u3', 'u4', 'u5', 'u6', 'u7', 'u8', 'u9', 'u10'].map(colourOf));
  assert.ok(seen.size > 2, 'different people get different colours');
  assert.equal(colourOf(null), colourOf(''), 'a former member (no id) has the neutral colour');
});

test('delete on a row follows the server: refused, any file, or only your own', () => {
  const doc = (id) => ({ id: 'd', uploaded_by: { id, email: id + '@x.com', former: false } });
  const reader = { allowed: false, reason: 'Only the owner can delete files.' };
  assert.deepEqual(deleteLock(reader, doc('me'), 'me'), { allowed: false, reason: 'Only the owner can delete files.' });
  const owner = { allowed: true, reason: null };
  assert.deepEqual(deleteLock(owner, doc('someone'), 'me'), { allowed: true, reason: null });
  const editor = { allowed: true, reason: 'You can delete only the files you uploaded.' };
  assert.deepEqual(deleteLock(editor, doc('me'), 'me'), { allowed: true, reason: null });
  assert.deepEqual(deleteLock(editor, doc('someone'), 'me'), { allowed: false, reason: 'You can delete only the files you uploaded.' });
  assert.deepEqual(deleteLock(editor, { id: 'd', uploaded_by: { id: null, email: null, former: true } }, 'me'), { allowed: false, reason: 'You can delete only the files you uploaded.' });
  assert.deepEqual(deleteLock(undefined, doc('me'), 'me'), { allowed: false, reason: 'You do not have access to this.' }, 'no answer from the server is a lock, never a button');
});

test('seat cells: members, invitations holding a place, free places; never more cells than the limit', () => {
  assert.deepEqual(seatCells({ members: 2, invitations: 1, used: 3, limit: 6 }), ['member', 'member', 'held', 'free', 'free', 'free']);
  assert.deepEqual(seatCells({ members: 6, invitations: 0, used: 6, limit: 6 }), Array(6).fill('member'));
  assert.deepEqual(seatCells({ members: 5, invitations: 3, used: 8, limit: 6 }).length, 6);
  assert.deepEqual(seatCells(null), []);
  assert.deepEqual(seatCells({ members: 1, invitations: 0, used: 1, limit: 0 }), []);
});

test('every invitation refusal has plain words, and an unknown code falls back to what the server said', () => {
  for (const code of ['wrong_email', 'email_unverified', 'not_allowed', 'unlock_limit', 'not_found', 'used', 'revoked', 'already_member', 'org_full', 'expired']) {
    const o = invitationOutcome(code, 'server words');
    assert.ok(o.title && o.text, code);
    assert.ok(!/undefined/.test(o.title + o.text), code);
  }
  assert.equal(invitationOutcome('expired').title, 'This invitation has expired');
  assert.equal(invitationOutcome('mystery', 'Something odd.').text, 'Something odd.');
});

test('expiry and last-viewed words', () => {
  const now = Date.parse('2026-11-24T12:00:00Z');
  assert.equal(expiresText('2026-11-29T12:00:00Z', now), 'expires in 5 days');
  assert.equal(expiresText('2026-11-25T11:00:00Z', now), 'expires in 1 day');
  assert.equal(expiresText('2026-11-24T15:00:00Z', now), 'expires today');
  assert.equal(expiresText('2026-11-20T15:00:00Z', now), 'expired');
  assert.equal(expiresText('not a date', now), '');
  assert.equal(viewedText(null, null, now), 'Never opened');
  assert.equal(viewedText('2026-11-24T10:00:00Z', 'arjun@example.com', now), 'arjun@example.com · 2 h ago');
  assert.equal(viewedText('2026-11-24T11:59:30Z', 'a@x.com', now), 'a@x.com · just now');
  assert.equal(viewedText('2026-11-21T11:00:00Z', 'a@x.com', now), 'a@x.com · 3 days ago');
  assert.equal(roleWord('owner'), 'Owner');
  assert.equal(roleWord('editor'), 'Editor');
  assert.equal(roleWord('reader'), 'Read-only');
});

test('a person is shown by name with the email below, or by email alone when there is no name', () => {
  assert.deepEqual(personLabel('Priya Shah', 'priya.shah@example.com'), { title: 'Priya Shah', sub: 'priya.shah@example.com' });
  assert.deepEqual(personLabel(null, 'arjun@example.com'), { title: 'arjun@example.com', sub: '' });
  assert.deepEqual(personLabel('  ', 'arjun@example.com'), { title: 'arjun@example.com', sub: '' });
  assert.deepEqual(personLabel('Priya', null), { title: 'Priya', sub: '' });
  assert.deepEqual(personLabel(null, null), { title: 'Unnamed member', sub: '' });     // a former member is told apart by `former`, never by a missing email
});

test('initials come from the name when there is one, with spaces as separators', () => {
  assert.equal(initialsOf('Priya Shah'), 'PS');
  assert.equal(initialsOf('asha'), 'AS');
  assert.equal(initialsOf('priya.shah@example.com'), 'PS');
  assert.equal(initialsOf('Ravi Kumar Singh'), 'RK');
});
