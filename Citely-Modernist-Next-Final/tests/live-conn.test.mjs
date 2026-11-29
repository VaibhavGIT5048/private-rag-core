import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

// The live connection is one declared machine: states idle, connecting, live, reconnecting, offline, stopped.
// step(state, event) is the only function that moves it; every refused move returns the same state unchanged.
const here = path.dirname(fileURLToPath(import.meta.url));
const context = {}; context.window = context; context.globalThis = context; vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(here, '..', 'public', 'citely-live.js'), 'utf8'), context);
const {step, initial, mergeMessages, BACKOFF_MS, MAX_TRIES} = context.CitelyLive;
const at = (name, extra = {}) => ({...initial(), name, ...extra});

test('allowed moves', () => {
  assert.equal(step(initial(), {t: 'open'}).name, 'connecting');
  assert.equal(step(at('connecting'), {t: 'hello'}).name, 'live');
  assert.equal(step(at('live'), {t: 'close', code: 1006}).name, 'reconnecting');
  assert.equal(step(at('reconnecting'), {t: 'timer'}).name, 'connecting');
  assert.equal(step(at('live'), {t: 'net', online: false}).name, 'offline');
  assert.equal(step(at('offline'), {t: 'net', online: true}).name, 'connecting');
  assert.equal(step(at('offline'), {t: 'retry'}).name, 'connecting');
  assert.equal(step(at('stopped', {code: 4409}), {t: 'retry'}).name, 'connecting');
  for (const n of ['connecting', 'live', 'reconnecting', 'offline', 'stopped']) assert.equal(step(at(n), {t: 'leave'}).name, 'idle', n);
});

test('a hello resets the retry count; a close counts one more try with a longer wait', () => {
  assert.equal(step(at('connecting', {tries: 4}), {t: 'hello'}).tries, 0);
  const a = step(at('live'), {t: 'close', code: 1006}), b = step(a, {t: 'timer'}), c = step(b, {t: 'close', code: 1006});
  assert.equal(a.tries, 1); assert.equal(c.tries, 2);
  assert.ok(c.delay > a.delay);
  assert.equal(a.delay, BACKOFF_MS[0]);
});

test('close codes follow the contract', () => {
  for (const code of [4403, 4410, 4413]) { const s = step(at('live'), {t: 'close', code}); assert.equal(s.name, 'stopped', String(code)); assert.equal(s.code, code); }
  // 4409 means a newer connection replaced this one: reconnecting by itself would make two tabs replace each other forever.
  assert.equal(step(at('live'), {t: 'close', code: 4409}).name, 'stopped');
  assert.equal(step(at('live'), {t: 'close', code: 4401}).name, 'reconnecting');   // a new ticket and a retry
  assert.ok(step(at('live'), {t: 'close', code: 4429}).delay >= 15000);
  for (const code of [4408, 1013, 1006, 1001]) assert.equal(step(at('live'), {t: 'close', code}).name, 'reconnecting', String(code));
});

test('repeated authentication failures stop; too many tries end offline with a way back', () => {
  let s = at('live');
  for (let i = 0; i < 3; i++) { s = step(s, {t: 'close', code: 4401}); if (s.name === 'reconnecting') s = step(s, {t: 'timer'}); }
  assert.equal(s.name, 'stopped');
  let r = at('live');
  for (let i = 0; i <= MAX_TRIES + 1; i++) { r = step(r, {t: 'close', code: 1006}); if (r.name === 'reconnecting') r = step(r, {t: 'timer'}); }
  assert.equal(r.name, 'offline');
  assert.equal(step(r, {t: 'retry'}).name, 'connecting');
});

test('refused moves leave the state unchanged', () => {
  const refused = [['idle', {t: 'hello'}], ['idle', {t: 'timer'}], ['idle', {t: 'close', code: 1006}], ['connecting', {t: 'timer'}], ['live', {t: 'open'}], ['live', {t: 'timer'}],
    ['reconnecting', {t: 'hello'}], ['reconnecting', {t: 'open'}], ['offline', {t: 'hello'}], ['stopped', {t: 'timer'}], ['stopped', {t: 'hello'}], ['stopped', {t: 'net', online: true}]];
  for (const [name, event] of refused) { const s = at(name, {code: 4409}); assert.deepEqual(step(s, event), s, name + ' ' + event.t); }
  assert.throws(() => step(initial(), {t: 'bogus'}));
});

test('merging history and live frames: no duplicates, no gaps, ordered by seq, a later copy wins', () => {
  const m = (seq, body = 'x') => ({id: 'id' + seq, seq, body});
  assert.equal(mergeMessages([m(1), m(2)], [m(2), m(3)]).map(x => x.seq).join(), '1,2,3');
  assert.equal(mergeMessages([m(3), m(1)], [m(2)]).map(x => x.seq).join(), '1,2,3');
  assert.equal(mergeMessages([m(1, 'old')], [m(1, 'new')])[0].body, 'new');
  assert.equal(mergeMessages([], []).length, 0);
});

test('frames from the server are checked before anything uses them: malformed ones are dropped, good ones pass', () => {
  const {frameOk} = context.CitelyLive;
  const good = [
    {t: 'message', message: {id: 'm1', seq: 3, body: 'hi', author_id: 'u', kind: 'user'}},
    {t: 'highlight', highlight: {id: 'h', page_number: 1, quote: 'q', page_char_start: 0, page_char_end: 1}},
    {t: 'highlight_deleted', id: 'h'}, {t: 'note', note: {id: 'n', revision: 1, content: 'c', author_id: null}}, {t: 'note_deleted', id: 'n'},
    {t: 'presence', users: [{id: 'u', name: 'N'}]}, {t: 'typing', user: {id: 'u', name: 'N'}, ms: 5000}, {t: 'ping'}, {t: 'hello', members: [{id: 'u', name: 'N'}], presence: [{id: 'u'}]},
  ];
  for (const f of good) assert.equal(frameOk(f), true, JSON.stringify(f));
  const bad = [null, 5, 'str', [], {}, {t: 5}, {t: 'message'}, {t: 'message', message: null}, {t: 'message', message: {id: 1, seq: 'x', body: null}}, {t: 'message', message: {id: 'a', seq: 1, body: {x: 1}, kind: 'user'}},
    {t: 'message', message: {id: 'a', seq: 1, body: 'x', kind: 'weird'}}, {t: 'highlight', highlight: null}, {t: 'highlight', highlight: {id: 'h', page_number: 'x'}},
    {t: 'highlight', highlight: {id: 'h', page_number: 1, quote: 'q', page_char_start: -1, page_char_end: 1}}, {t: 'highlight_deleted'}, {t: 'highlight_deleted', id: {}}, {t: 'note'}, {t: 'note', note: {id: 'n'}},
    {t: 'note_deleted', id: {}}, {t: 'presence', users: null}, {t: 'presence', users: [null]}, {t: 'typing'}, {t: 'typing', user: null}, {t: 'typing', user: {id: {}}}, {t: 'bogus'}];
  for (const f of bad) assert.equal(frameOk(f), false, JSON.stringify(f));
});
