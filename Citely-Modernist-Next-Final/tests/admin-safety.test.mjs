import test from 'node:test';
import assert from 'node:assert/strict';
import { scopeText, stopsText, resumesText, budgetView, formatPercent, needsAttention, checkSwitchForm, switchBody, checkRotation, reverseBody, ageText, localToday, dayText } from '../lib/admin-safety.mjs';

const budget = (over = {}) => ({ configured: true, state: 'open', since: null, warning_percent: 80, pause_percent: 95, day_percent: 10, month_percent: 5, ...over });
const safety = (over = {}) => ({ budget: budget(), switches: [], keys: [], features: [], plans: [], ...over });

test('a switch is described in plain words by its scope', () => {
  assert.equal(scopeText({ scope_kind: 'all_free', scope_id: '', label: 'Free' }), 'All free usage');
  assert.equal(scopeText({ scope_kind: 'plan', scope_id: 'plus', label: 'Plus' }), 'Plan: Plus');
  assert.equal(scopeText({ scope_kind: 'feature', scope_id: 'ocr_image', label: 'OCR' }), 'Feature: OCR');
  assert.equal(scopeText({ scope_kind: 'user', scope_id: 'u1', label: 'a@b.com' }), 'Person: a@b.com');
  assert.equal(scopeText({ scope_kind: 'mystery', scope_id: 'x', label: 'Odd' }), 'Odd', 'a kind this screen does not know shows the server label');
});

test('what a switch stops, and what switching back on restores, for each scope', () => {
  const user = stopsText({ scope_kind: 'user', label: 'a@b.com' });
  assert.match(user, /paid calls only; they can still sign in and read their documents\. To block the account completely use Users → Suspend\./);
  assert.match(stopsText({ scope_kind: 'all_free', label: 'Free' }), /Free plan/);
  assert.match(stopsText({ scope_kind: 'plan', label: 'Plus' }), /Plus plan/);
  assert.match(stopsText({ scope_kind: 'feature', label: 'OCR' }), /^OCR stops/);
  assert.match(resumesText({ scope_kind: 'feature', label: 'OCR' }), /OCR works again/);
  assert.match(resumesText({ scope_kind: 'user', label: 'a@b.com' }), /a@b\.com/);
});

test('the budget as the screen shows it: a pill, a sentence, meters with marks', () => {
  const open = budgetView(budget());
  assert.equal(open.pill, 'Open'); assert.equal(open.tone, 'up');
  assert.match(open.sentence, /normally/);
  const warn = budgetView(budget({ state: 'warning', day_percent: 84 }));
  assert.equal(warn.pill, 'Warning'); assert.equal(warn.tone, 'degraded');
  const paused = budgetView(budget({ state: 'paused_free', month_percent: 97 }));
  assert.equal(paused.pill, 'Free usage paused'); assert.equal(paused.tone, 'down');
  assert.match(paused.sentence, /Free plan/);
  const none = budgetView(budget({ configured: false }));
  assert.equal(none.pill, null); assert.match(none.sentence, /No budget is configured and nothing is paused/);
  assert.equal(budgetView(budget({ state: 'surprise' })).pill, 'surprise', 'an unknown state is shown as the server sent it');
});

test('percent text and the bar width never exceed the bar', () => {
  assert.equal(formatPercent(0), '0%'); assert.equal(formatPercent(4.26), '4.3%'); assert.equal(formatPercent(42.4), '42.4%'); assert.equal(formatPercent(12.5), '12.5%'); assert.equal(formatPercent(80), '80%'); assert.equal(formatPercent(123), '123%');
  assert.equal(formatPercent(null), '—');
  const m = budgetView(budget({ day_percent: 250 })).meters[0];
  assert.equal(m.width, 100); assert.equal(m.text, '250%');
  assert.equal(budgetView(budget({ day_percent: -3 })).meters[0].width, 0);
  assert.deepEqual(budgetView(budget()).meters.map(m => [m.name, m.cap, m.warn, m.pause]), [['Today', 'daily', 80, 95], ['This month', 'monthly', 80, 95]]);
});

test('the Overview banner shows only when something needs the owner', () => {
  assert.equal(needsAttention(safety()), null);
  assert.equal(needsAttention(null), null);
  assert.equal(needsAttention(safety({ budget: budget({ configured: false, state: 'open' }) })), null);
  assert.match(needsAttention(safety({ budget: budget({ state: 'warning' }) })), /close to the budget/);
  assert.match(needsAttention(safety({ budget: budget({ state: 'paused_free' }) })), /Free usage is paused/);
  assert.match(needsAttention(safety({ switches: [{ scope_kind: 'all_free' }] })), /1 switch is on/);
  assert.match(needsAttention(safety({ switches: [{}, {}] })), /2 switches are on/);
});

test('the add-switch form: what is needed per scope, reason 3 to 300 characters', () => {
  assert.deepEqual(checkSwitchForm({ kind: 'all_free', target: '', reason: 'spike' }), {});
  assert.deepEqual(checkSwitchForm({ kind: 'plan', target: '', reason: 'spike' }), { target: 'Choose a plan.' });
  assert.deepEqual(checkSwitchForm({ kind: 'feature', target: '', reason: 'spike' }), { target: 'Choose a feature.' });
  assert.deepEqual(checkSwitchForm({ kind: 'user', target: '  ', reason: 'spike' }), { target: "Enter the person's email address." });
  assert.deepEqual(checkSwitchForm({ kind: 'user', target: 'nobody', reason: 'spike' }), { target: 'Enter a full email address, like name@example.com.' });
  assert.deepEqual(checkSwitchForm({ kind: 'all_free', target: '', reason: 'ab' }), { reason: 'Give a reason of 3 to 300 characters.' });
  assert.deepEqual(checkSwitchForm({ kind: 'all_free', target: '', reason: ' '.repeat(10) }), { reason: 'Give a reason of 3 to 300 characters.' });
  assert.deepEqual(checkSwitchForm({ kind: 'all_free', target: '', reason: 'x'.repeat(301) }), { reason: 'Give a reason of 3 to 300 characters.' });
});

test('the request body per scope: the server gets exactly what it names, with the operation id', () => {
  assert.deepEqual(switchBody({ kind: 'all_free', target: 'ignored', reason: ' spike ' }, true, 'op1'), { scope_kind: 'all_free', on: true, reason: 'spike', operation_id: 'op1' });
  assert.deepEqual(switchBody({ kind: 'plan', target: 'plus', reason: 'r1x' }, true, 'op1'), { scope_kind: 'plan', scope_id: 'plus', on: true, reason: 'r1x', operation_id: 'op1' });
  assert.deepEqual(switchBody({ kind: 'feature', target: 'ocr_image', reason: 'r1x' }, true, 'op1'), { scope_kind: 'feature', scope_id: 'ocr_image', on: true, reason: 'r1x', operation_id: 'op1' });
  assert.deepEqual(switchBody({ kind: 'user', target: ' A@B.com ', reason: 'r1x' }, true, 'op1'), { scope_kind: 'user', email: 'a@b.com', on: true, reason: 'r1x', operation_id: 'op1' });
});

test('key rotation: a date that is not in the future, a reason, a key', () => {
  const today = '2026-11-22';
  assert.deepEqual(checkRotation({ name: 'azure', date: '2026-11-22', reason: 'rotated' }, today), {});
  assert.deepEqual(checkRotation({ name: '', date: '2026-11-22', reason: 'rotated' }, today), { name: 'Choose a key.' });
  assert.deepEqual(checkRotation({ name: 'azure', date: '', reason: 'rotated' }, today), { date: 'Choose the date it was rotated.' });
  assert.deepEqual(checkRotation({ name: 'azure', date: '2026-11-23', reason: 'rotated' }, today), { date: 'The date cannot be in the future.' });
  assert.deepEqual(checkRotation({ name: 'azure', date: '2026-11-22', reason: 'no' }, today), { reason: 'Give a reason of 3 to 300 characters.' });
});

test('age text and the local date', () => {
  assert.equal(ageText(null), '—'); assert.equal(ageText(0), 'today'); assert.equal(ageText(1), '1 day'); assert.equal(ageText(95), '95 days');
  assert.match(localToday(new Date(2026, 10, 5)), /^2026-11-05$/);
});

test('a date-only value is shown as the same calendar day in every time zone', () => {
  assert.equal(dayText('2026-11-01'), '1 Nov 2026'); assert.equal(dayText('2026-12-31'), '31 Dec 2026');
  assert.equal(dayText(null), 'Never recorded');
});

test('switching one back on names the same switch, with on: false and the operation id', () => {
  assert.deepEqual(reverseBody({ scope_kind: 'all_free', scope_id: '', label: 'Free' }, ' all clear ', 'op2'), { scope_kind: 'all_free', on: false, reason: 'all clear', operation_id: 'op2' });
  assert.deepEqual(reverseBody({ scope_kind: 'plan', scope_id: 'plus', label: 'Plus' }, 'abc', 'op2'), { scope_kind: 'plan', scope_id: 'plus', on: false, reason: 'abc', operation_id: 'op2' });
  assert.deepEqual(reverseBody({ scope_kind: 'user', scope_id: 'u1', label: 'a@b.com' }, 'abc', 'op2'), { scope_kind: 'user', scope_id: 'u1', email: 'a@b.com', on: false, reason: 'abc', operation_id: 'op2' });
});
