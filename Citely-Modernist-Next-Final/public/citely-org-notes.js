/* Reactions on organization chat messages (#72, owner decision 5): the emoji set of the dropped Team quick notes (#71) now reacts
   to messages, WhatsApp style. The server owns every reaction (a row: message, person, emoji); this file only draws them and folds
   one change into a list. The organization desk (citely-org-desk.js) holds the messages, sends the change and repaints. */
(function () {
  'use strict';
  const EMOJI = [['thumbs_up', 'Thumbs up'], ['heart', 'Heart'], ['party', 'Party'], ['joy', 'Laughing'], ['fire', 'Fire'], ['clap', 'Clapping']];
  const SMILE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8.5 14.5s1.3 1.8 3.5 1.8 3.5-1.8 3.5-1.8M9 9.5h.01M15 9.5h.01"/></svg>';
  const nameOf = id => (EMOJI.find(e => e[0] === id) || [id, id])[1];
  const img = (id, px = 18) => `<img src="${RD.esc(window.CitelyAPI.asset('/emoji/' + id + '.svg'))}" alt="" width="${px}" height="${px}">`;

  // [{emoji, user_id}] from the server, grouped in the fixed order: [{emoji, count, mine}].
  function grouped(list, me) {
    const by = new Map();
    for (const r of list || []) { const g = by.get(r.emoji) || {emoji: r.emoji, count: 0, mine: false}; g.count++; if (r.user_id === me) g.mine = true; by.set(r.emoji, g); }
    return EMOJI.map(([id]) => by.get(id)).filter(Boolean);
  }
  // The list after my one change, shown at once; the server's answer replaces it.
  function toggled(list, emoji, me, on) {
    const rest = (list || []).filter(r => !(r.emoji === emoji && r.user_id === me));
    return on ? [...rest, {emoji, user_id: me}] : rest;
  }
  // One small pill on the bubble's edge with the emoji and a total; a smile button on hover opens the row of six choices.
  function html(m, me, open) {
    const given = grouped(m.reactions, me), total = given.reduce((n, r) => n + r.count, 0), mineToo = given.some(r => r.mine);
    const spoken = `Reactions: ${given.map(r => `${nameOf(r.emoji)} ${r.count}`).join(', ')}${mineToo ? '. You reacted.' : ''}`;
    const pill = given.length ? `<button type="button" class="rx-pill${mineToo ? ' mine' : ''}" data-rx-pick="${RD.esc(m.id)}" aria-expanded="${open}" aria-label="${RD.esc(spoken)}">${given.map(r => img(r.emoji, 13)).join('')}${total > 1 ? `<span>${total}</span>` : ''}</button>` : '';
    const smile = `<button type="button" class="rx-btn" data-rx-pick="${RD.esc(m.id)}" aria-expanded="${open}" aria-label="React to this message">${SMILE}</button>`;
    const row = open ? `<span class="rx-palette" role="group" aria-label="Choose a reaction">${EMOJI.map(([id, name]) => `<button type="button" data-rx-react="${id}" data-mid="${RD.esc(m.id)}" aria-pressed="${given.some(r => r.emoji === id && r.mine)}" aria-label="${name}" title="${name}">${img(id, 19)}</button>`).join('')}</span>` : '';
    return `<div class="rx${given.length ? ' reacted' : ''}">${pill}${smile}${row}</div>`;
  }

  window.OrgReactions = {EMOJI, grouped, toggled, html};
})();
