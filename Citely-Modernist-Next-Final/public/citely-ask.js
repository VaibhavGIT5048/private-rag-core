/* The personal desk's question: one declared machine (tests/ask-flow.test.mjs; docs/IMPLICIT-STATE-MACHINES.md).
   Owner:   this page; the server owns the answer and its charge, keyed by the question id.
   States:  idle   {retry, notice, cut}  retry: the last unanswered question {id, text, where}, so asking it again in the same
                                         place reuses its id and the server answers and charges it once; notice: a line for the
                                         composer; cut: an answer a limit stopped part way, shown as incomplete where it was asked
            asking {question, partial, stop}   one question on its way (question.mode: set when the person asked for the other
                         way of answering), the text written so far, and whether the server can stop it: none (Stop only
                         stops waiting), available (a whole-document run: Stop asks the server to stop it), stopping (asked)
   Moves:   step(state, event) only. send (idle -> asking), delta (asking -> asking), stoppable (stop none -> available),
            stop (available -> stopping), stop-failed (stopping -> available), answered | cancelled | failed | refused |
            leave (asking -> idle), clear (idle -> idle without its notice and cut answer, on a workspace switch). Every settling event names its question id: one for any other question (a late reply from a
            conversation already left) changes nothing, and so does a second send while one is being asked.
   Effects: the page applies them after a move (the thinking bubble, the composer, toasts); none happen in here.
   Exit:    asking always ends: the request answers, fails, is stopped or is refused, and leaving the desk ends it.
   States are frozen and never changed in place. */
(function (root) {
  'use strict';
  const freeze = Object.freeze;
  const idle = (retry = null, notice = '', cut = null) => freeze({name: 'idle', retry, notice, cut});
  const initial = () => idle();
  const mine = (state, e) => state.name === 'asking' && e.id === state.question.id;
  function step(state, e) {
    switch (e && e.t) {
      case 'send': {
        if (state.name === 'asking' || typeof e.text !== 'string' || !e.text.trim()) return state;
        // Asked another way (e.mode) is another question to the server, so it never reuses the first one's id.
        const again = state.retry && state.retry.text === e.text && state.retry.where === e.where && (state.retry.mode || '') === (e.mode || '');
        return freeze({name: 'asking', question: freeze({id: again ? state.retry.id : e.id, text: e.text, where: e.where, ...(e.mode ? {mode: e.mode} : {})}), partial: '', stop: 'none'});
      }
      case 'delta': return mine(state, e) ? freeze({...state, partial: String(e.text)}) : state;
      case 'stoppable': return mine(state, e) && state.stop === 'none' ? freeze({...state, stop: 'available'}) : state;
      case 'stop': return mine(state, e) && state.stop === 'available' ? freeze({...state, stop: 'stopping'}) : state;
      case 'stop-failed': return mine(state, e) && state.stop === 'stopping' ? freeze({...state, stop: 'available'}) : state;
      case 'answered': return mine(state, e) ? idle() : state;
      case 'cancelled': case 'failed': return mine(state, e) ? idle(state.question) : state;
      case 'refused':
        return mine(state, e)
          ? idle(state.question, e.notice || '', e.cut ? freeze({where: state.question.where, text: String(e.cut.text), detail: String(e.cut.detail || '')}) : null)
          : state;
      case 'leave': return state.name === 'asking' ? idle(state.question) : state;
      case 'clear': return state.name === 'idle' && (state.notice || state.cut) ? idle(state.retry) : state;     // another workspace: its lines go
      default: return state;
    }
  }
  root.CitelyAsk = {initial, step};
})(typeof window !== 'undefined' ? window : globalThis);
