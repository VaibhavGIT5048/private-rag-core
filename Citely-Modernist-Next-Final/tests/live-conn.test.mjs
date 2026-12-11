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
  const refused = [['idle', {t: 'hello'}], ['idle', {t: 'timer'}], ['idle', {t: 'close', code: 1006}], ['live', {t: 'open'}], ['live', {t: 'timer'}],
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
    {t: 'reactions', message_id: 'm1', reactions: [{emoji: 'heart', user_id: 'u'}]}, {t: 'reactions', message_id: 'm1', reactions: []},
  ];
  for (const f of good) assert.equal(frameOk(f), true, JSON.stringify(f));
  const bad = [null, 5, 'str', [], {}, {t: 5}, {t: 'message'}, {t: 'message', message: null}, {t: 'message', message: {id: 1, seq: 'x', body: null}}, {t: 'message', message: {id: 'a', seq: 1, body: {x: 1}, kind: 'user'}},
    {t: 'message', message: {id: 'a', seq: 1, body: 'x', kind: 'weird'}}, {t: 'highlight', highlight: null}, {t: 'highlight', highlight: {id: 'h', page_number: 'x'}},
    {t: 'highlight', highlight: {id: 'h', page_number: 1, quote: 'q', page_char_start: -1, page_char_end: 1}}, {t: 'highlight_deleted'}, {t: 'highlight_deleted', id: {}}, {t: 'note'}, {t: 'note', note: {id: 'n'}},
    {t: 'note_deleted', id: {}}, {t: 'presence', users: null}, {t: 'presence', users: [null]}, {t: 'typing'}, {t: 'typing', user: null}, {t: 'typing', user: {id: {}}}, {t: 'bogus'},
    {t: 'reactions'}, {t: 'reactions', message_id: 'm1'}, {t: 'reactions', message_id: 1, reactions: []}, {t: 'reactions', message_id: 'm1', reactions: [null]}, {t: 'reactions', message_id: 'm1', reactions: [{emoji: 5, user_id: 'u'}]}];
  for (const f of bad) assert.equal(frameOk(f), false, JSON.stringify(f));
});

// #69 "Connecting" for ever: a ticket, socket or hello that never comes must end. connecting now has a timer exit,
// counted as one failed try (the same backoff and the same MAX_TRIES end offline, with Retry).
test('a reply frame carries its quote; a malformed quote drops the frame, and its text is never HTML here', () => {
  const {frameOk} = context.CitelyLive;
  const m = extra => ({t: 'message', message: {id: 'm4', seq: 4, body: 'Thanks', kind: 'user', author_id: 'u2', ...extra}});
  for (const q of [undefined, null, {id: 'm2', kind: 'user', author_name: 'Asha', excerpt: 'Yes'}, {id: 'c3', kind: 'citely', author_name: 'Citely', excerpt: '<img src=x onerror=alert(1)>'}])
    assert.equal(frameOk(m({quoted: q})), true, JSON.stringify(q));
  for (const q of ['m2', [], {id: 'm2', kind: 'admin', author_name: 'A', excerpt: 'x'}, {id: 2, kind: 'user', author_name: 'A', excerpt: 'x'}, {id: 'm2', kind: 'user', author_name: 'A'}, {id: 'm2', kind: 'user', excerpt: 'x'}])
    assert.equal(frameOk(m({quoted: q})), false, JSON.stringify(q));
});

test('a members frame carries the member cards; anything that is not a list of cards drops the frame', () => {
  const {frameOk} = context.CitelyLive;
  assert.equal(frameOk({t: 'members', members: [{id: 'u1', name: 'Asha', role: 'owner', avatar: null}, {id: 'u2', name: 'Priya'}]}), true);
  assert.equal(frameOk({t: 'members', members: []}), true);
  for (const bad of [undefined, null, 'u1', {}, [{id: 7}], [{name: 'no id'}], [null], [{id: 'u1', name: {}}]])
    assert.equal(frameOk({t: 'members', members: bad}), false, JSON.stringify(bad));
});

test('#69 connecting ends by its timer: one more try, then the same backoff', () => {
  const s = step(at('connecting', {tries: 2}), {t: 'timer'});
  assert.equal(s.name, 'reconnecting'); assert.equal(s.tries, 3); assert.equal(s.delay, BACKOFF_MS[2]);
  let r = at('connecting');
  for (let i = 0; i <= MAX_TRIES; i++) { r = step(r, {t: 'timer'}); if (r.name === 'reconnecting') r = step(r, {t: 'timer'}); }
  assert.equal(r.name, 'offline');
});

function harness() {
  const timers = [], sockets = [], events = [];
  const ctx = {setTimeout: (fn, ms) => { timers.push({fn, ms, live: true}); return timers.length; }, clearTimeout: id => { if (timers[id - 1]) timers[id - 1].live = false; },
    WebSocket: class { constructor(url) { this.url = url; this.sent = []; sockets.push(this); } send(x) { this.sent.push(x); } close() { this.closed = true; } }};
  ctx.window = ctx; ctx.globalThis = ctx; vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(here, '..', 'public', 'citely-live.js'), 'utf8'), ctx);
  const fire = ms => { const t = timers.find(x => x.live && x.ms === ms); assert.ok(t, 'a live timer of ' + ms + ' ms'); t.live = false; t.fn(); };
  return {ctx, timers, sockets, events, fire};
}
const tick = () => new Promise(r => setImmediate(r));

test('#69 a socket that never says hello is given up after CONNECT_MS and tried again', async () => {
  const h = harness();
  const c = h.ctx.CitelyLive.client({url: 'wss://x/ws/orgs', ticket: async () => 'tk', catchUp: async () => ({messages: []}), on: {state: s => h.events.push(s.name)}});
  c.open(); await tick();
  assert.equal(h.sockets.length, 1);
  h.fire(h.ctx.CitelyLive.CONNECT_MS);
  assert.equal(c.state().name, 'reconnecting');
  assert.ok(h.sockets[0].closed, 'the silent socket is closed');
  h.fire(BACKOFF_MS[0]); await tick();
  assert.equal(c.state().name, 'connecting'); assert.equal(h.sockets.length, 2);
});

test('#69 a page callback that throws on hello does not freeze the connection', async () => {
  const h = harness();
  const c = h.ctx.CitelyLive.client({url: 'wss://x/ws/orgs', ticket: async () => 'tk', catchUp: async () => ({messages: []}), on: {hello: () => { throw new Error('page bug'); }}});
  c.open(); await tick();
  await h.sockets[0].onmessage({data: JSON.stringify({t: 'hello', members: [], presence: []})});
  assert.equal(c.state().name, 'live');
  assert.equal(h.timers.filter(t => t.live && t.ms === h.ctx.CitelyLive.CONNECT_MS).length, 0, 'the connect timer is cleared once live');
});
