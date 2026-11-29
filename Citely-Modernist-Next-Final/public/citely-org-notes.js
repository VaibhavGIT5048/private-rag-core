/* Quick notes (P8): a member's short status for the whole team or chosen teammates, shown on their Team card and beside them in
   the desk's presence list. The server owns every note and who may see it; this page only holds the last list it read and the
   words being typed. It reads on a visit, on window focus, after its own changes and every 60 seconds. Only the note slots are
   repainted, so a late read never wipes what is being typed or cuts an animation short. Events are delegated: one listener each. */
(function () {
  'use strict';
  const EMOJI = [['thumbs_up', 'Thumbs up'], ['heart', 'Heart'], ['party', 'Party'], ['joy', 'Laughing'], ['fire', 'Fire'], ['clap', 'Clapping']];
  const MAX = 120, EVERY_MS = 60000;
  const SMILE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8.5 14.5s1.3 1.8 3.5 1.8 3.5-1.8 3.5-1.8M9 9.5h.01M15 9.5h.01"/></svg>';
  const fresh = org => ({org, notes: null, failed: false, text: '', audience: 'everyone', picked: new Set(), key: null, keyFor: '', busy: false, error: '', palette: null, reading: false});
  const state = () => (ORG.qn && ORG.qn.org === ORG.id ? ORG.qn : (ORG.qn = fresh(ORG.id)));
  const me = () => directory[0]?.id;
  const emojiName = id => (EMOJI.find(e => e[0] === id) || [id, id])[1];
  const img = id => `<img src="${esc(window.CitelyAPI.asset('/emoji/' + id + '.svg'))}" alt="" width="18" height="18">`;
  const noteOf = userId => (state().notes || []).find(n => n.author.id === userId && Date.parse(n.expires_at) > Date.now());
  const others = () => (ORG.members?.members || []).filter(m => m.id !== me());
  const ready = s => s.text.trim() && !s.busy && (s.audience === 'everyone' || s.picked.size > 0);

  function lasts(note) {
    const mins = Math.max(1, Math.round((Date.parse(note.expires_at) - Date.now()) / 60000));
    return mins >= 60 ? `${Math.round(mins / 60)}h left` : `${mins}m left`;
  }
  function noteHTML(note, entering) {
    const mine = note.author.id === me(), canDelete = mine || orgIsOwner();
    const audience = note.audience === 'chosen'
      ? `<span class="qn-for">${note.recipients ? `For ${note.recipients.length} ${note.recipients.length === 1 ? 'teammate' : 'teammates'}` : 'Sent to you and a few others'}</span>` : '';
    // Subtle, as in WhatsApp: one small pill on the note's edge with the emoji and a total; the row of choices floats above the
    // note (it pushes nothing down), marks mine, and tapping mine again takes it back.
    const given = note.reactions, total = given.reduce((n, r) => n + r.count, 0), mineToo = given.some(r => r.mine);
    const open = state().palette === note.id;
    const spoken = `Reactions: ${given.map(r => `${emojiName(r.emoji)} ${r.count}`).join(', ')}${mineToo ? '. You reacted.' : ''}`;
    const pill = given.length ? `<button type="button" class="qn-pill${mineToo ? ' mine' : ''}" data-qn-pick="${esc(note.id)}" aria-expanded="${open}" aria-label="${esc(spoken)}">${given.map(r => img(r.emoji)).join('')}${total > 1 ? `<span>${total}</span>` : ''}</button>` : '';
    const smile = `<button type="button" class="qn-react-btn" data-qn-pick="${esc(note.id)}" aria-expanded="${open}" aria-label="React to this note">${SMILE}</button>`;
    const palette = open ? `<span class="qn-palette" role="group" aria-label="Choose a reaction">${EMOJI.map(([id, name]) => `<button type="button" data-qn-react="${id}" data-note="${esc(note.id)}" aria-pressed="${given.some(r => r.emoji === id && r.mine)}" aria-label="${name}" title="${name}">${img(id)}</button>`).join('')}</span>` : '';
    return `<div class="qn-note${entering ? ' enter' : ''}${given.length ? ' reacted' : ''}" data-note="${esc(note.id)}"><div class="qn-bubble"><p class="qn-text">${esc(note.text)}</p><div class="qn-meta">${audience}<span>${lasts(note)}</span>${canDelete ? `<button type="button" class="link" data-qn-delete="${esc(note.id)}" aria-label="Delete ${mine ? 'your' : 'this'} note">Delete</button>` : ''}</div>${pill}${smile}</div>${palette}</div>`;
  }
  const slotInner = userId => { const n = noteOf(userId); return n ? noteHTML(n, false) : ''; };
  const slotHTML = userId => `<div class="qn-slot" data-qn-slot="${esc(userId)}">${slotInner(userId)}</div>`;

  function composeInner() {
    const s = state(), mine = noteOf(me());
    const people = s.audience === 'chosen'
      ? `<fieldset class="qn-people"><legend>Who can see it</legend>${others().length ? others().map(m => `<label><input type="checkbox" value="${esc(m.id)}" data-qn-person ${s.picked.has(m.id) ? 'checked' : ''}> ${esc(orgPersonName(m))}</label>`).join('') : '<p>No teammates yet.</p>'}</fieldset>` : '';
    return `<h4>Your quick note</h4><p class="qn-hint">A short update for your team. It disappears in 24 hours${mine ? ', and posting again replaces your current one' : ''}.</p>
      ${s.failed ? '<p class="qn-failed" role="alert">Quick notes could not be loaded. <button type="button" class="link" data-qn-retry>Try again</button></p>' : ''}
      <div class="qn-row"><div class="input"><input data-qn-text maxlength="${MAX}" aria-label="Your quick note" placeholder="What should your team know?" value="${esc(s.text)}"></div><span class="qn-count" aria-hidden="true">${s.text.length}/${MAX}</span></div>
      <div class="qn-row"><select class="rolesel" data-qn-audience aria-label="Who can see your note"><option value="everyone" ${s.audience === 'everyone' ? 'selected' : ''}>Everyone in the team</option><option value="chosen" ${s.audience === 'chosen' ? 'selected' : ''}>Chosen teammates</option></select><button type="button" class="btn primary" data-qn-post ${ready(s) ? '' : 'disabled'}>${s.busy ? 'Posting…' : 'Post note'}</button></div>
      ${people}<p class="form-error" role="alert">${esc(s.error)}</p>`;
  }
  const composeHTML = () => `<div class="card qn-compose">${composeInner()}</div>`;

  const titleOf = (userId, name) => { const n = noteOf(userId); return n ? `${name}: ${n.text}` : ''; };
  // The desk's presence list: a person with a note gets a dot, and the note beside their name.
  function presenceWrap(userId, name, avatar) {
    const title = titleOf(userId, name);
    return title ? `<span class="qn-who" data-user="${esc(userId)}" title="${esc(title)}" role="img" aria-label="${esc(title)}">${avatar}<i class="qn-dot" aria-hidden="true"></i></span>` : avatar;
  }

  // A note already on screen is changed in place, never drawn again: only what differs is touched, so nothing flickers and only
  // a new note, pill or row of choices animates.
  function patch(el, html) {
    const t = document.createElement('template'); t.innerHTML = html;
    const next = t.content.firstElementChild, bubble = el.querySelector('.qn-bubble');
    el.classList.toggle('reacted', next.classList.contains('reacted'));
    const text = el.querySelector('.qn-text'), words = next.querySelector('.qn-text').textContent;
    if (text.textContent !== words) text.textContent = words;
    const meta = el.querySelector('.qn-meta'), freshMeta = next.querySelector('.qn-meta').innerHTML;
    if (meta.innerHTML !== freshMeta) meta.innerHTML = freshMeta;
    const pill = el.querySelector('.qn-pill'), wanted = next.querySelector('.qn-pill'), smile = el.querySelector('.qn-react-btn');
    if (!wanted) pill?.remove();
    else if (!pill) bubble.insertBefore(wanted, smile);
    else {
      for (const a of ['class', 'aria-label', 'aria-expanded']) if (pill.getAttribute(a) !== wanted.getAttribute(a)) pill.setAttribute(a, wanted.getAttribute(a));
      if (pill.innerHTML !== wanted.innerHTML) pill.innerHTML = wanted.innerHTML;
    }
    smile.setAttribute('aria-expanded', next.querySelector('.qn-react-btn').getAttribute('aria-expanded'));
    const row = el.querySelector(':scope > .qn-palette:not(.closing)'), wantedRow = next.querySelector('.qn-palette');
    if (wantedRow && !row) { el.querySelector(':scope > .qn-palette')?.remove(); el.append(wantedRow); }
    else if (!wantedRow && row) leave(row);
    else if (row) for (const b of row.children) b.setAttribute('aria-pressed', wantedRow.querySelector(`[data-qn-react="${b.dataset.qnReact}"]`).getAttribute('aria-pressed'));
  }
  // The row fades out before it goes; under reduced motion (no animation) it goes at once.
  function leave(row) {
    row.classList.add('closing');
    const gone = () => row.remove();
    if (getComputedStyle(row).animationName === 'none') return gone();
    row.addEventListener('animationend', gone, {once: true});
    setTimeout(gone, 250);
  }
  function paintSlots() {
    for (const slot of document.querySelectorAll('[data-qn-slot]')) {
      const note = noteOf(slot.dataset.qnSlot), shown = slot.firstElementChild;
      if (!note) { if (shown) slot.textContent = ''; }
      else if (shown?.dataset.note === note.id) patch(shown, noteHTML(note, false));
      else slot.innerHTML = noteHTML(note, true);
    }
    window.OrgDesk?.paintPresence?.();
  }
  function paintCompose() {
    const box = document.querySelector('.qn-compose');
    if (!box) return;
    const typing = document.activeElement?.matches?.('[data-qn-text]'), caret = typing ? document.activeElement.selectionStart : null;
    box.innerHTML = composeInner();
    if (typing) { const input = box.querySelector('[data-qn-text]'); input.focus(); input.setSelectionRange(caret, caret); }
  }

  async function load() {
    if (!ORG.active || !window.CitelyAPI.orgs?.quickNotes) return;
    const s = state();
    if (s.reading) return;
    s.reading = true;
    try {
      const got = await window.CitelyAPI.orgs.quickNotes(ORG.id);
      const changed = s.failed || JSON.stringify(got.notes) !== JSON.stringify(s.notes);
      const failedBefore = s.failed;
      s.notes = got.notes || []; s.failed = false;
      if (changed && ORG.qn === s) { paintSlots(); if (failedBefore) paintCompose(); }
    } catch (e) {
      if (ORG.qn !== s) return;
      if (e?.status === 404) { if (await orgGone(e)) return; }
      if (!s.failed) { s.failed = true; paintCompose(); }               // a failed read keeps the last notes and says so
    } finally { s.reading = false; }
  }

  async function post() {
    const s = state();
    if (!ready(s)) return;
    const text = s.text.trim(), recipients = s.audience === 'chosen' ? [...s.picked].sort() : [];
    // The retry key belongs to exactly these words and this audience: a retry reuses it, an edit gets a new one.
    const what = JSON.stringify([text, s.audience, recipients]);
    if (s.keyFor !== what) { s.keyFor = what; s.key = crypto.randomUUID(); }
    s.busy = true; s.error = ''; paintCompose();
    try {
      const {note} = await window.CitelyAPI.orgs.postQuickNote(ORG.id, {text, audience: s.audience, recipients, client_id: s.key});
      s.notes = [note, ...(s.notes || []).filter(n => n.author.id !== note.author.id)];
      Object.assign(s, {text: '', audience: 'everyone', picked: new Set(), key: null, keyFor: ''});
      toast('Note posted. It disappears in 24 hours.');
    } catch (e) { s.error = e?.message || 'Your note could not be posted. Try again.'; }
    finally { s.busy = false; if (ORG.qn === s) { paintCompose(); paintSlots(); } }
  }
  async function remove(id) {
    const s = state();
    try { await window.CitelyAPI.orgs.deleteQuickNote(ORG.id, id); s.notes = (s.notes || []).filter(n => n.id !== id); paintSlots(); paintCompose(); }
    catch (e) { toast(e?.message || 'The note could not be deleted.'); void load(); }
  }
  // The reaction shows at once and the server's answer settles it; a refusal puts it back and says why. One at a time per
  // note and emoji, so a quick double tap cannot cross an add with a remove.
  const sending = new Set();
  function toggled(reactions, emoji, on) {
    const by = new Map(reactions.map(r => [r.emoji, {...r}])), r = by.get(emoji) || {emoji, count: 0, mine: false};
    if (r.mine !== on) { r.count += on ? 1 : -1; r.mine = on; }
    by.set(emoji, r);
    return EMOJI.map(([id]) => by.get(id)).filter(x => x && x.count > 0);
  }
  async function react(id, emoji) {
    const s = state(), find = () => (s.notes || []).find(n => n.id === id), note = find(), key = id + ' ' + emoji;
    if (!note || sending.has(key)) return;
    const on = !note.reactions.some(r => r.emoji === emoji && r.mine);
    s.palette = null; sending.add(key);
    note.reactions = toggled(note.reactions, emoji, on); paintSlots();
    try { const {reactions} = await window.CitelyAPI.orgs.reactQuickNote(ORG.id, id, emoji, on); const now = find(); if (now) now.reactions = reactions; }
    catch (e) { const now = find(); if (now) now.reactions = toggled(now.reactions, emoji, !on); toast(e?.message || 'Your reaction was not saved.'); void load(); }
    finally { sending.delete(key); if (ORG.qn === s) paintSlots(); }
  }

  const closeRow = () => { if (ORG.qn?.palette) { ORG.qn.palette = null; paintSlots(); } };
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeRow(); });
  document.addEventListener('click', e => {
    const t = e.target.closest?.('[data-qn-post],[data-qn-delete],[data-qn-react],[data-qn-pick],[data-qn-retry]');
    if (ORG.active && !t && !e.target.closest?.('.qn-palette')) closeRow();
    if (!t || !ORG.active) return;
    if (t.hasAttribute('data-qn-post')) void post();
    else if (t.dataset.qnDelete) void remove(t.dataset.qnDelete);
    else if (t.dataset.qnReact) void react(t.dataset.note, t.dataset.qnReact);
    else if (t.dataset.qnPick) { const s = state(); s.palette = s.palette === t.dataset.qnPick ? null : t.dataset.qnPick; paintSlots(); }
    else { state().failed = false; paintCompose(); void load(); }
  });
  document.addEventListener('input', e => {
    if (!e.target.matches?.('[data-qn-text]')) return;
    const s = state(); s.text = e.target.value; s.error = '';
    const box = e.target.closest('.qn-compose');
    box.querySelector('.qn-count').textContent = `${s.text.length}/${MAX}`;
    box.querySelector('[data-qn-post]').disabled = !ready(s);
    box.querySelector('.form-error').textContent = '';
  });
  document.addEventListener('change', e => {
    const s = e.target.matches?.('[data-qn-audience],[data-qn-person]') ? state() : null;
    if (!s) return;
    if (e.target.matches('[data-qn-audience]')) s.audience = e.target.value;
    else if (e.target.checked) s.picked.add(e.target.value);
    else s.picked.delete(e.target.value);
    paintCompose();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches?.('[data-qn-text]')) { e.preventDefault(); void post(); } });
  const showing = () => ORG.active && !document.hidden && document.querySelector('[data-qn-slot],.org-desk');
  window.addEventListener('focus', () => { if (showing()) void load(); });
  setInterval(() => { if (showing()) { paintSlots(); void load(); } }, EVERY_MS);

  window.OrgNotes = {load, composeHTML, slotHTML, presenceWrap};
})();
