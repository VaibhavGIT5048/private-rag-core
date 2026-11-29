import test from 'node:test';
import assert from 'node:assert/strict';
import { FLOW_PHASES, flowTransition, showsDialog, loadPhase, describeKey, formatValue, parseValue, changedValues, costText, NO_LIMIT, KNOWN_KEYS } from '../lib/admin-plans.mjs';

const at = (phase, extra = {}) => ({ phase, ...extra });

test('the phases of a change are declared once', () => {
  assert.deepEqual([...FLOW_PHASES], ['idle', 'editing', 'confirming', 'saving', 'saved', 'refused', 'failed']);
  assert.ok(Object.isFrozen(FLOW_PHASES));
});

test('every allowed move', () => {
  const moves = [
    ['idle', 'edit', 'editing'],
    ['editing', 'edit', 'editing'], ['editing', 'review', 'confirming'], ['editing', 'reset', 'idle'],
    ['confirming', 'cancel', 'editing'], ['confirming', 'confirm', 'saving'],
    ['saving', 'ok', 'saved'], ['saving', 'refuse', 'refused'], ['saving', 'fail', 'failed'],
    ['saved', 'edit', 'editing'], ['saved', 'reset', 'idle'],
    ['refused', 'edit', 'editing'], ['refused', 'review', 'confirming'], ['refused', 'cancel', 'editing'], ['refused', 'reset', 'idle'],
    ['failed', 'confirm', 'saving'], ['failed', 'cancel', 'editing'], ['failed', 'edit', 'editing'], ['failed', 'reset', 'idle'],
  ];
  for (const [from, type, to] of moves) assert.equal(flowTransition(at(from), { type }).phase, to, `${from} + ${type}`);
});

test('every other move is refused and returns the very same object', () => {
  const allowed = new Set(['idle:edit', 'editing:edit', 'editing:review', 'editing:reset', 'confirming:cancel', 'confirming:confirm', 'saving:ok', 'saving:refuse',
    'saving:fail', 'saved:edit', 'saved:reset', 'refused:edit', 'refused:review', 'refused:cancel', 'refused:reset', 'failed:confirm', 'failed:cancel', 'failed:edit', 'failed:reset']);
  for (const from of FLOW_PHASES) for (const type of ['edit', 'review', 'cancel', 'confirm', 'ok', 'refuse', 'fail', 'reset', 'bogus']) {
    if (allowed.has(`${from}:${type}`)) continue;
    const state = at(from);
    assert.equal(flowTransition(state, { type }), state, `${from} + ${type}`);
  }
});

test('a second confirm while saving is refused: a double click sends one request', () => {
  const saving = flowTransition(at('confirming'), { type: 'confirm' });
  assert.equal(saving.phase, 'saving');
  assert.equal(flowTransition(saving, { type: 'confirm' }), saving);
});

test('a refusal keeps its messages per key, a failure its message, and saving clears them', () => {
  const refused = flowTransition(at('saving'), { type: 'refuse', message: 'max_upload_mb must be a whole number from 1 to 10240', errors: { max_upload_mb: 'bad' } });
  assert.deepEqual(refused, at('refused', { message: 'max_upload_mb must be a whole number from 1 to 10240', errors: { max_upload_mb: 'bad' } }));
  assert.deepEqual(flowTransition(at('saving'), { type: 'fail', message: 'offline' }), at('failed', { message: 'offline' }));
  assert.deepEqual(flowTransition(refused, { type: 'edit' }), at('editing'));
  assert.deepEqual(flowTransition(flowTransition(refused, { type: 'review' }), { type: 'confirm' }), at('saving'));
});

test('the confirmation dialog is open exactly while a change is being confirmed, saved or retried, or the reason was refused', () => {
  const open = { confirming: true, saving: true, failed: true };
  for (const phase of FLOW_PHASES) assert.equal(showsDialog(at(phase)), !!open[phase], phase);
  assert.equal(showsDialog(at('refused', { errors: { reason: 'a reason is required' } })), true);
  assert.equal(showsDialog(at('refused', { errors: { max_upload_mb: 'bad' } })), false);
});

test('a loaded screen is loading, error, empty or ready, never two at once', () => {
  assert.equal(loadPhase({ data: null, error: '' }, () => false), 'loading');
  assert.equal(loadPhase({ data: null, error: 'down' }, () => false), 'error');
  assert.equal(loadPhase({ data: [1], error: 'refresh failed' }, () => false), 'error');
  assert.equal(loadPhase({ data: [], error: '' }, d => d.length === 0), 'empty');
  assert.equal(loadPhase({ data: [1], error: '' }, d => d.length === 0), 'ready');
});

test('keys are described by the registry names, and an unknown key still shows', () => {
  assert.deepEqual(describeKey('credits_per_day', 400), { label: 'Credits per 5 hours', kind: 'int' });
  assert.deepEqual(describeKey('features', []), { label: 'Features', kind: 'list' });
  assert.deepEqual(describeKey('brand_new_key', 7), { label: 'brand_new_key', kind: 'int' });
  assert.deepEqual(describeKey('brand_new_list', ['a']), { label: 'brand_new_list', kind: 'list' });
});

test('values read the way an admin says them', () => {
  assert.equal(formatValue('credits_per_day', 400), '400');
  assert.equal(formatValue('credits_per_day', NO_LIMIT), 'No limit');
  assert.equal(formatValue('storage_mb', 100), '100 MB');
  assert.equal(formatValue('max_upload_mb', 10), '10 MB');
  assert.equal(formatValue('features', ['team_workspace', 'evidence_ocr']), 'team_workspace, evidence_ocr');
  assert.equal(formatValue('features', []), 'none');
  assert.equal(formatValue('uploads_per_day', undefined), 'Default');
});

test('a typed value becomes a number or a list, or an error naming what is wrong', () => {
  assert.deepEqual(parseValue('int', '25'), { ok: true, value: 25 });
  assert.deepEqual(parseValue('int', ' 25 '), { ok: true, value: 25 });
  for (const bad of ['', 'abc', '2.5', '-1', '1e3', '0x10', '25 mb']) assert.equal(parseValue('int', bad).ok, false, bad);
  assert.deepEqual(parseValue('list', 'a, b ,c'), { ok: true, value: ['a', 'b', 'c'] });
  assert.deepEqual(parseValue('list', ''), { ok: true, value: [] });
  assert.deepEqual(parseValue('list', 'a,,b'), { ok: true, value: ['a', 'b'] });
});

test('only a value the admin changed is sent, and an unset key left empty is left alone', () => {
  const current = { credits_per_day: 400, max_upload_mb: 10, features: [] };
  const draft = { credits_per_day: '500', max_upload_mb: '10', features: '', uploads_per_day: '' };
  assert.deepEqual(changedValues(current, draft), { ok: true, values: { credits_per_day: 500 }, errors: {} });
  assert.deepEqual(changedValues(current, { ...draft, uploads_per_day: '5' }).values, { credits_per_day: 500, uploads_per_day: 5 });
  const bad = changedValues(current, { ...draft, max_upload_mb: 'ten' });
  assert.equal(bad.ok, false);
  assert.deepEqual(Object.keys(bad.errors), ['max_upload_mb']);
  assert.deepEqual(changedValues(current, { features: 'a, b' }).values, { features: ['a', 'b'] });
});

test('the estimated cost is shown in dollars from micro-dollars', () => {
  assert.equal(costText(0), '$0.00');
  assert.equal(costText(5500), '$0.0055');
  assert.equal(costText(1_250_000), '$1.25');
  assert.equal(costText(null), '—');
});

test('the editor offers every registry key, in the order an admin reads them', () => {
  assert.equal(KNOWN_KEYS.length, 14);
  assert.deepEqual(KNOWN_KEYS.slice(0, 2), ['uploads', 'pages_held']);
  assert.ok(KNOWN_KEYS.includes('credits_per_week') && KNOWN_KEYS.includes('models_allowed'));
});
