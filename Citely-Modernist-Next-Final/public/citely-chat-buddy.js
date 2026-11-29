/* The buddy beside an answer (P2), the same Blobatar family as the sign-in buddy. It holds no state: look() reads the facts the
   chat already has, html() draws that look. All its life (faces and lines taking turns, the badge, the line on hover) is CSS on
   that one drawing (citely-redesign-app.css), so it cannot disagree with the chat. Everything it says is for the eyes only: the
   chat's own status text is what gets announced. The faces need citely-blobatar.css. */
(function () {
  'use strict';
  const stroke = body => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;
  // For each look: the faces that take turns, the badge that tells the moods apart at a glance, and what it says.
  const LOOKS = {
    idle: {faces: ['idle'], says: 'Ask me anything.'},
    thinking: {faces: ['thinking', 'surprised', 'wink'], badge: ['search', stroke('<circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5 5"/>')]},
    happy: {faces: ['happy'], badge: ['sparkle', stroke('<path d="M12 4v4M12 16v4M4 12h4M16 12h4M7 7l1.8 1.8M15.2 15.2 17 17M17 7l-1.8 1.8M8.8 15.2 7 17"/>')], says: 'Found it! Check the citation.'},
    sad: {faces: ['sad'], badge: ['oops', stroke('<path d="M12 5v9M12 19h.01"/>')], says: 'Hmm, that one beat me.'},
  };
  const QUIPS = {thinking: ['Searching your pages…', 'Flipping through the pages…', 'Ooh, this bit looks useful…', 'Double-checking the source…']};
  const drawn = {};                                                      // a cache of drawings, one per look
  const look = ({failed, thinking, latest} = {}) => failed ? 'sad' : thinking ? 'thinking' : latest ? 'happy' : 'idle';
  function face(expression) {
    const K = window.BlobatarKit;
    const p = K.parts('citely-buddy', {animate: 'always', hue: 12, background: 'none', expression: K.expressions[expression]});
    const white = s => String(s).split('#ef8191').join('#FFFFFF');
    const vars = Object.entries({...(p.vars || {}), '--mo-head': '#FFFFFF'}).map(([k, v]) => `${k}:${v}`).join(';');
    return `<svg viewBox="0 0 100 100" style="${vars}"><g class="${p.cls}">${white(p.inner)}</g></svg>`;
  }
  function html(name) {
    const l = Object.hasOwn(LOOKS, name) ? name : 'idle';
    if (!drawn[l]) {
      const {faces, badge, says} = LOOKS[l];
      drawn[l] = `<span class="av citely sm chat-buddy" data-look="${l}" aria-hidden="true"><span class="cb-face">${faces.map(face).join('')}</span>`
        + `${badge ? `<span class="cb-badge" data-badge="${badge[0]}">${badge[1]}</span>` : ''}${says ? `<span class="cb-say">${says}</span>` : ''}</span>`;
    }
    return drawn[l];
  }
  // The lines that take turns beside the dots while an answer is on its way.
  const quips = name => Object.hasOwn(QUIPS, name) ? `<span class="cb-quips" aria-hidden="true">${QUIPS[name].map(q => `<span>${q}</span>`).join('')}</span>` : '';
  window.CitelyChatBuddy = {look, html, quips};
})();
