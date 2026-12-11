import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

// The personal desk's question is one declared machine (public/citely-ask.js): idle or asking. step(state, event) is the only
// function that moves it; an event that does not fit (a settle for a question that is no longer being asked) returns the state unchanged.
const here = path.dirname(fileURLToPath(import.meta.url));
const context = {}; context.window = context; vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(here, '..', 'public', 'citely-ask.js'), 'utf8'), context);
const {initial, step} = context.CitelyAsk;
const send = (s, text = 'What is X?', where = 'w1', id = 'q-new') => step(s, {t: 'send', text, where, id});

test('a question is asked, written in pieces, and answered: the retry key is spent', () => {
  let s = send(initial());
  assert.equal(s.name, 'asking'); assert.equal(s.question.id, 'q-new'); assert.equal(s.partial, '');
  s = step(s, {t: 'delta', id: 'q-new', text: 'Partly'}); assert.equal(s.partial, 'Partly');
  s = step(s, {t: 'answered', id: 'q-new'});
  assert.equal(s.name, 'idle'); assert.equal(s.retry, null); assert.equal(s.notice, ''); assert.equal(s.cut, null);
});

test('after a Stop, a failure or a refusal the same question in the same place reuses its id; anything else gets a new one', () => {
  for (const ending of [{t: 'cancelled'}, {t: 'failed'}, {t: 'refused', notice: 'Wait a moment.'}]) {
    let s = step(send(initial()), {...ending, id: 'q-new'});
    assert.equal(s.name, 'idle'); assert.deepEqual({...s.retry}, {id: 'q-new', text: 'What is X?', where: 'w1'}, ending.t);
    assert.equal(send(s, 'What is X?', 'w1', 'q-other').question.id, 'q-new');          // the server answers and charges it once
    assert.equal(send(s, 'What is Y?', 'w1', 'q-other').question.id, 'q-other');
    assert.equal(send(s, 'What is X?', 'w2', 'q-other').question.id, 'q-other');
  }
});

test('a refusal can leave a notice and a cut answer, and the next question clears both', () => {
  let s = send(initial());
  s = step(s, {t: 'delta', id: 'q-new', text: 'The first half'});
  s = step(s, {t: 'refused', id: 'q-new', notice: '', cut: {text: 'The first half', detail: 'Limit reached.'}});
  assert.equal(s.cut.text, 'The first half'); assert.equal(s.cut.where, 'w1'); assert.equal(s.cut.detail, 'Limit reached.');
  s = step(step(initial(), {t: 'send', text: 'a', where: 'w1', id: 'q1'}), {t: 'refused', id: 'q1', notice: 'Still being answered.'});
  assert.equal(s.notice, 'Still being answered.'); assert.equal(s.cut, null);
  s = send(s, 'next', 'w1', 'q2');
  assert.equal(s.name, 'asking'); assert.ok(!('notice' in s) && !('cut' in s));        // a new question carries neither
  s = step(s, {t: 'answered', id: 'q2'});
  assert.equal(s.notice, ''); assert.equal(s.cut, null);
});

test('refused moves: no second question while one is being asked, and nothing settles a question that is not the current one', () => {
  const asking = send(initial());
  assert.equal(send(asking, 'Another'), asking);                                      // one question at a time
  for (const e of [{t: 'answered', id: 'q-old'}, {t: 'failed', id: 'q-old'}, {t: 'cancelled', id: 'q-old'}, {t: 'refused', id: 'q-old', notice: 'x'}, {t: 'delta', id: 'q-old', text: 'stale'}])
    assert.equal(step(asking, e), asking, e.t);                                       // a late reply from a conversation left behind
  const idle = initial();
  for (const e of [{t: 'answered', id: 'q-new'}, {t: 'delta', id: 'q-new', text: 'x'}, {t: 'nonsense'}]) assert.equal(step(idle, e), idle, e.t);
});

test('a blank question is refused, and state is never changed in place', () => {
  const s = initial();
  assert.equal(step(s, {t: 'send', text: '   ', where: 'w1', id: 'q'}), s);
  const asked = send(s);
  assert.equal(s.name, 'idle');
  assert.ok(Object.isFrozen(asked) && Object.isFrozen(asked.question));
});

test('leaving the conversation while asking ends the ask but keeps the retry key', () => {
  const s = step(send(initial()), {t: 'leave'});
  assert.equal(s.name, 'idle'); assert.equal(s.retry.id, 'q-new');
});

test('switching workspace clears the notice and the cut answer, keeps the retry key, and never touches a question on its way', () => {
  let s = step(send(initial()), {t: 'refused', id: 'q-new', notice: 'Wait.', cut: {text: 'half', detail: 'Limit.'}});
  s = step(s, {t: 'clear'});
  assert.equal(s.notice, ''); assert.equal(s.cut, null); assert.equal(s.retry.id, 'q-new');
  const asking = send(initial());
  assert.equal(step(asking, {t: 'clear'}), asking);
});

test('asking the same words another way is another question: a new id, not the retry of the first', () => {
  const first = step(initial(), {t: 'send', text: 'What is X?', where: 'w1', id: 'q-one'});
  const failed = step(first, {t: 'failed', id: 'q-one'});
  assert.equal(step(failed, {t: 'send', text: 'What is X?', where: 'w1', id: 'q-two'}).question.id, 'q-one');
  const other = step(failed, {t: 'send', text: 'What is X?', where: 'w1', id: 'q-two', mode: 'whole_document'});
  assert.equal(other.question.id, 'q-two');
  const again = step(step(other, {t: 'failed', id: 'q-two'}), {t: 'send', text: 'What is X?', where: 'w1', id: 'q-three', mode: 'whole_document'});
  assert.equal(again.question.id, 'q-two');
});

// Stop for a whole-document run (owner, 2026-12-02): the server says a run can be stopped; Stop asks the server to stop it (it is
// charged for the work done) and waits for the run to end. A stop that did not go through can be asked again.
test('a run the server says can be stopped: available, then stopping, then it settles like any stop', () => {
  let s = send(initial());
  assert.equal(s.stop, 'none');
  assert.equal(step(s, {t: 'stop', id: 'q-new'}), s);                                  // nothing to stop on the server yet
  s = step(s, {t: 'stoppable', id: 'q-new'}); assert.equal(s.stop, 'available');
  assert.equal(step(s, {t: 'stoppable', id: 'q-new'}), s);
  s = step(s, {t: 'stop', id: 'q-new'}); assert.equal(s.stop, 'stopping');
  assert.equal(step(s, {t: 'stop', id: 'q-new'}), s);                                  // a second click sends nothing more
  assert.equal(step(s, {t: 'stoppable', id: 'q-new'}), s);
  s = step(s, {t: 'delta', id: 'q-new', text: 'Reading pages 1 to 6'}); assert.equal(s.stop, 'stopping');
  s = step(s, {t: 'cancelled', id: 'q-new'}); assert.equal(s.name, 'idle'); assert.equal(s.retry.id, 'q-new');
});

test('a stop that did not go through can be asked again; events for another question change nothing', () => {
  let s = step(step(send(initial()), {t: 'stoppable', id: 'q-new'}), {t: 'stop', id: 'q-new'});
  s = step(s, {t: 'stop-failed', id: 'q-new'}); assert.equal(s.stop, 'available');
  assert.equal(step(s, {t: 'stop-failed', id: 'q-new'}), s);
  for (const t of ['stoppable', 'stop', 'stop-failed']) assert.equal(step(s, {t, id: 'q-other'}), s, t);
  assert.equal(step(initial(), {t: 'stop', id: 'q-new'}).name, 'idle');
  s = step(s, {t: 'answered', id: 'q-new'}); assert.equal(s.name, 'idle');               // the answer may still arrive: it wins
});
