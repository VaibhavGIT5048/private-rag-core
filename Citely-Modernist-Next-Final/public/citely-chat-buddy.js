/* The buddy beside an answer (P2), the same Blobatar family as the sign-in buddy. It holds no state: look() reads the facts the
   chat already has, html() draws that look. */
(function () {
  'use strict';
  const EXPRESSIONS = {idle: 'idle', thinking: 'thinking', happy: 'happy', sad: 'sad'};
  const drawn = {};                                                      // a cache of drawings, one per look
  const look = ({failed, thinking, latest} = {}) => failed ? 'sad' : thinking ? 'thinking' : latest ? 'happy' : 'idle';
  function html(name) {
    const l = Object.hasOwn(EXPRESSIONS, name) ? name : 'idle';
    if (!drawn[l]) {
      const K = window.BlobatarKit;
      const p = K.parts('citely-buddy', {animate: 'always', hue: 12, background: 'none', expression: K.expressions[EXPRESSIONS[l]]});
      const white = s => String(s).split('#ef8191').join('#FFFFFF');
      const vars = Object.entries({...(p.vars || {}), '--mo-head': '#FFFFFF'}).map(([k, v]) => `${k}:${v}`).join(';');
      drawn[l] = `<span class="av citely sm chat-buddy" data-look="${l}" aria-hidden="true"><svg viewBox="0 0 100 100" style="${vars}"><g class="${p.cls}">${white(p.inner)}</g></svg></span>`;
    }
    return drawn[l];
  }
  window.CitelyChatBuddy = {look, html};
})();
