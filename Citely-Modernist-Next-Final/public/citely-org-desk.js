/* The shared desk of an organization file (Story B): group chat with @citely, shared notes and highlights, presence, typing, the live channel.
   Design: docs/previews/astryx/source/storyb.js (markup, copy and classes taken as they are). Contract: docs/Story B contract.txt.
   The server owns every fact here. This module keeps caches of what the API and the socket said, never an authoritative copy:
     chat       the messages the server has (merged by id); my own unsent or failed message is shown beside them until the server answers
     notes      my note is saved with expected_revision (a stale revision is refused with 409 and shown, never overwritten)
     highlights saved by one POST each, with a client id that a retry reuses
     live       one declared connection machine (public/citely-live.js); durable writes never travel over the socket
   Data loads are independent: each resource is 'loading', 'ready' or 'failed' (with a Try again), so one failure never hides the others.
   A read-only member never calls a chat or notes route: the page does not ask, and the server would answer 404. */
(function () {
  const MSG_MAX = 4000, NOTE_MAX = 20000, SAVE_DELAY = 900, KEEP_MESSAGES = 500;
  const OD = {};
  let epoch = 0, noteTimer = null, listeners = [], typingTimers = new Map();
  const live = () => window.CitelyLive;
  const api = () => window.CitelyAPI.orgs;
  const can = a => orgCan(a).allowed;
  const me = () => directory[0];
  const newKey = () => (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36)).replace(/[^A-Za-z0-9_-]/g, '').slice(0, 40).padEnd(8, '0');
  const first = n => String(n || '').trim().split(/\s+/)[0] || 'Someone';
  const TAG = /(^|[^\w@])@citely(?![\w@])/i;
  const hhmm = v => { const d = new Date(typeof v === 'number' ? v * 1000 : v); return isNaN(d) ? '' : d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', hour12: false}); };
  // "Priya, a reversible process...": the answer's first capital becomes lower case unless it starts a word in capitals (an acronym, a name)
  const lowerFirst = h => { const w = (h.match(/^[A-Za-z]+/) || [''])[0]; return w && w[0] >= 'A' && w[0] <= 'Z' && (w.length === 1 || w.slice(1) === w.slice(1).toLowerCase()) ? h[0].toLowerCase() + h.slice(1) : h; };
  const dayLabel = v => { const d = new Date(typeof v === 'number' ? v * 1000 : v), t = new Date(); if (isNaN(d)) return ''; const same = (a, b) => a.toDateString() === b.toDateString(); const y = new Date(t); y.setDate(t.getDate() - 1); return same(d, t) ? 'Today' : same(d, y) ? 'Yesterday' : d.toLocaleDateString([], {day: 'numeric', month: 'short'}); };

  function reset() {
    clearTimeout(noteTimer); noteTimer = null;
    typingTimers.forEach(t => clearTimeout(t)); typingTimers = new Map();
    Object.assign(OD, {
      org: null, id: null, filename: '', ctl: new AbortController(), client: null, conn: live().initial(),
      load: {pages: 'loading', history: 'idle', notes: 'idle', highlights: 'loading'},
      pages: [], page: 1, messages: [], pending: [], replyTo: null, asking: new Set(), rxOpen: null, rxSending: new Set(), kept: null, keptBusy: new Set(), members: [], present: new Set(), typing: new Map(), unseen: 0,
      notes: [], my: {revision: 0, content: '', id: null}, noteState: 'saved', noteError: '', draft: '', histOpen: false, revisions: null,
      highlights: [], newSince: 0, paintQueued: false, tool: false, cite: null, tab: 'mine', pane: 'chat', menuOpen: false, answerErr: '',
    });
  }
  reset();
  const cap = list => list.length > KEEP_MESSAGES ? list.slice(-KEEP_MESSAGES) : list;   // the page keeps the newest; older ones are read again from the server on a reload
  const role = () => can('manage_workspace') ? 'owner' : can('chat_post') ? 'editor' : 'reader';
  const speaks = () => can('chat_read');          // editors and the owner; a read-only member has no chat and no notes at all
  const userId = () => me()?.id;
  const nameOf = id => (OD.members.find(m => m.id === id)?.name) || '';
  const colourOf = id => orgKit().colourOf(id);
  // #67 A member's saved avatar (from the server's member cards); initials on their colour when none is saved.
  const authorAv = (id, name, size = 'sm') => {
    const cfg = id && (OD.members.find(m => m.id === id)?.avatar || (id === userId() ? catalog.profile?.avatar : null));
    if (cfg && !cfg.initials && window.RDAV?.valid(cfg)) return `<span class="av pic ${size}" aria-hidden="true">${RDAV.avatarHTML(cfg, {sm: 22, lg: 36}[size] || 28, name)}</span>`;
    return RD.personAv(colourOf(id), id ? orgKit().initialsOf(name) : '–', size, !id);
  };
  const citelyAv = look => CitelyChatBuddy.html(look);                      // the buddy's look comes from the message itself
  const latestCitely = () => { for (let i = OD.messages.length - 1; i >= 0; i--) if (OD.messages[i].kind === 'citely') return OD.messages[i].id; };
  const CITELY_MARK = '<svg viewBox="0 0 256 256" aria-hidden="true"><path fill="currentColor" d="M208 32H108A76 76 0 0 0 32 108V148A76 76 0 0 0 108 224H208V188H112A44 44 0 0 1 68 144V112A44 44 0 0 1 112 68H208Z"/><rect x="172" y="108" width="48" height="40" fill="#EB503D"/></svg>';

  // ---------- entering and leaving ----------
  async function open(id) {
    leave(true);
    const mine = ++epoch;
    reset();
    OD.org = ORG.id; OD.id = id; OD.filename = (ORG.lib || []).find(d => d.id === id)?.filename || 'File';
    OD.load.history = speaks() ? 'loading' : 'idle'; OD.load.notes = speaks() ? 'loading' : 'idle'; OD.tab = speaks() ? 'mine' : 'hls';
    const saved=takeDeskPosition(id);
    if(saved){OD.page=saved.page;OD.pane=saved.pane;if(noteTabs().some(([key])=>key===saved.tab))OD.tab=saved.tab;}
    render();
    const signal = OD.ctl.signal, stale = () => mine !== epoch;
    OD.orig = {state: 'idle'};
    const tasks = [loadPages(signal, stale), loadHighlights(signal, stale), loadOriginal(signal, stale)];
    if (speaks()) tasks.push(loadKept(stale));
    if (speaks()) tasks.push(loadHistory(signal, stale), loadNotes(signal, stale));
    await Promise.allSettled(tasks);
    if (stale()) return;
    startLive();
  }
  function leave(keepOrg) {
    ++epoch;
    OD.client?.leave(); OD.client = null;
    OD.ctl?.abort();
    if (OD.orig?.root) { OD.orig.mod?.destroy?.(OD.orig.root); } OD.orig = {state: 'idle'};
    listeners.forEach(([t, e, f]) => t.removeEventListener(e, f)); listeners = [];
    clearTimeout(noteTimer);
    typingTimers.forEach(t => clearTimeout(t)); typingTimers = new Map();
    if (!keepOrg) { OD.id = null; }
  }
  const active = () => ORG.active && ORG.reading && OD.id === ORG.reading && !orgSuspended();
  const on = (t, e, f) => { t.addEventListener(e, f); listeners.push([t, e, f]); };

  // ---------- loading (each resource on its own) ----------
  async function loadPages(signal, stale) {
    OD.load.pages = 'loading';
    try { const pages = await window.CitelyAPI.loadPages(OD.id, undefined, OD.org); if (stale()) return; OD.pages = pages || []; OD.load.pages = 'ready'; OD.page = Math.min(OD.page, Math.max(1, OD.pages.length)); if (OD.openAt?.doc === OD.id) { const at = OD.openAt; OD.openAt = null; paintDoc(); showPassage(at); return; } }
    catch (e) { if (stale()) return; if (await orgGone(e)) return; OD.load.pages = 'failed'; OD.pagesError = e?.message || 'This file could not be opened.'; }
    if (!stale()) paintDoc();
  }
  // #60 #65 #66 The original file, as on the personal desk (same viewers, same text mapping). One machine per desk:
  //   OD.orig.state: idle (not a viewer type) | loading | shown | text (the extracted-text fallback; OD.orig.note says why)
  //   Moves only here: idle -> loading -> shown or text. The desk epoch drops a late result (and destroys a late viewer);
  //   leaving aborts the download; a load that never settles ends as text after ORIG_TIMEOUT_MS.
  const ORIG_TIMEOUT_MS = 30000;
  const viewerKind = name => { const v = window.CitelyAPI.viewers || {}, n = name || ''; return v.pdf && /\.pdf$/i.test(n) ? 'pdf' : v.docx && /\.docx$/i.test(n) ? 'docx' : v.xlsx && /\.xlsx$/i.test(n) ? 'xlsx' : v.pptx && /\.pptx$/i.test(n) ? 'pptx' : null; };
  async function loadOriginal(signal, stale) {
    const kind = viewerKind(OD.filename); if (!kind || !window.CitelyAPI.originalFile) return;
    OD.orig = {state: 'loading', kind}; paintDoc();
    const toText = note => { if (stale()) return; OD.orig = {state: 'text', kind, note}; paintDoc(); };
    let timer;
    try {
      const info = (await window.CitelyAPI.documents()).find(d => d.id === OD.id);
      if (stale()) return;
      if (!info?.has_original) return toText('');
      let late = false;
      const work = (async () => {
        const [mod, data] = await Promise.all([window.CitelyAPI.loadViewer(kind), window.CitelyAPI.originalFile(OD.id, signal, OD.org)]);
        const root = await mod.render(data, kind === 'pdf' ? {pages: OD.pages} : undefined);
        if (late || stale()) { mod.destroy?.(root); throw Object.assign(new Error('late'), {isCancelled: true}); }
        return {mod, root};
      })();
      const {mod, root} = await Promise.race([work, new Promise((_, no) => { timer = setTimeout(() => { late = true; no(new Error('slow')); }, ORIG_TIMEOUT_MS); })]);
      OD.orig = {state: 'shown', kind, mod, root, compatible: info.original_compatible !== false, shownPage: 0, ocrFor: null, revealed: null};
      if (kind === 'xlsx') root.addEventListener('viewer-select', e => { if (OD.tool && e.detail) saveCellHighlight(root, e.detail); });
      if (kind === 'xlsx' || kind === 'pptx') root.addEventListener('viewer-page', e => { if (OD.orig?.root === root) OD.orig.shownPage = OD.page = e.detail.index + 1; });
      paintDoc();
    } catch (e) { if (!e?.isCancelled) toText('The original could not be displayed, so the extracted text is shown.'); }
    finally { clearTimeout(timer); }
  }
  // The viewer stays mounted across paints; only its marks change. Shared highlights and the open citation are placed with the
  // personal desk's mapping (anchorFromRaw, then locate in the original's own text).
  function scrollCanvasTo(target, block = 'start') {
    const vp = q('#canvas > .orig-viewport') || q('#canvas');
    if (!vp || !target || !vp.contains(target)) return;
    const t = target.getBoundingClientRect(), r = vp.getBoundingClientRect();
    let top = vp.scrollTop + (t.top - r.top);
    if (block === 'center') top -= (vp.clientHeight - t.height) / 2;
    vp.scrollTo({top: Math.max(0, top), behavior: 'auto'}); ownScroll(vp);
  }
  // A saved highlight's classes; the one the reader opened from the list is also the current one, so it alone flashes.
  const hlClasses = h => ['permanent-mark', h.author_id === userId() ? 'org-mine' : 'org-theirs', ...(OD.cite?.highlight === h.id ? ['current-citation'] : [])];
  // The page control follows the scroll of the original, as in Acrobat (citely.js pageInView); only the pager is redrawn.
  let followFrame = 0;
  function followOriginalScroll(vp) {
    if (isOwnScroll(vp)) return;
    const o = OD.orig; if (!o || o.state !== 'shown' || o.kind === 'xlsx' || o.kind === 'pptx') return;
    const pages = o.mod.pages?.(o.root); if (!pages?.length) return;
    const n = pageInView(vp, pages); if (n === OD.page) return;
    OD.page = o.shownPage = n;
    const pg = q('#pager'); if (pg) pg.innerHTML = pagerHTML();
  }
  function paintOriginal(canvas) {
    const o = OD.orig, {mod, root} = o;
    // Inside .rd-legacy, like the personal desk's paper: the viewers' own styles (annotations.css) sit in the legacy layer.
    let host = canvas.querySelector(':scope>.orig-viewport>.original-paper');
    if (!host) { canvas.innerHTML = `<div class="orig-viewport rd-legacy"><div class="original-paper${o.kind === 'xlsx' ? ' original-sheet' : o.kind === 'pptx' ? ' original-slides' : ''}"></div></div>`; host = canvas.querySelector('.original-paper');  const vp = canvas.querySelector('.orig-viewport'); holdSelectionScroll(vp, () => !!OD.tool); vp.onscroll = () => { if (!followFrame) followFrame = requestAnimationFrame(() => { followFrame = 0; followOriginalScroll(vp); }); }; }
    if (root.parentNode !== host) { host.replaceChildren(root); mod.attached?.(root); }
    canvas.classList.add('orig-on'); canvas.classList.toggle('hl-on', !!OD.tool);
    if (mod.setOcrLayout && OD.pages.length && o.ocrFor !== OD.pages) { o.ocrFor = OD.pages; mod.setOcrLayout(root, OD.pages); }
    if (o.shownPage !== OD.page) {
      o.shownPage = OD.page;
      if (o.kind === 'xlsx') mod.showSheet?.(root, OD.page - 1); else if (o.kind === 'pptx') mod.showSlide?.(root, OD.page - 1);
      else scrollCanvasTo(mod.pages?.(root)?.[OD.page - 1], 'start');
    }
    if (o.kind === 'xlsx' || o.kind === 'pptx') return paintPaged(o);
    if (!mod.paintMarks || !o.compatible) return;
    mod.clearMarks(root); mod.clearRegions?.(root);
    const marks = scopedMarks(mod, o.kind, root), regions = [];   // citely.js: each passage is found on its own page
    const place = (pageNo, start, end, classes) => {
      const page = OD.pages.find(p => p.page === pageNo); if (!page || end > page.text.length || end <= start) return;
      const anchor = mod.anchorFromRaw(page.text, start, end), found = anchor && marks.find(pageNo, anchor);
      if (found?.hit?.status === 'resolved') found.s.targets.push({start: found.hit.start, end: found.hit.end, classes});
    };
    for (const h of OD.highlights) {
      if (h.bounding_boxes?.length && !Number.isInteger(h.page_char_start) && mod.paintRegions) {
        regions.push({page: h.page_number, boxes: h.bounding_boxes.map(b => [b.x, b.y, b.width, b.height]), classes: hlClasses(h)});
        continue;
      }
      const page = OD.pages.find(p => p.page === h.page_number);
      if (page && h.extraction_version === page.extraction_version) place(h.page_number, h.page_char_start, h.page_char_end, hlClasses(h));
    }
    if (OD.cite && !OD.cite.anchor && !OD.cite.highlight) {
      if (OD.cite.region && mod.paintRegions) regions.push({page: OD.cite.region.page, box: OD.cite.region.box, classes: ['pdf-region-citation', 'current-citation']});
      else place(OD.cite.page, OD.cite.start, OD.cite.end, ['citation-range', 'current-citation']);
    }
    marks.paint(); mod.paintRegions?.(root, regions);
  }
  // Spreadsheets and slides place marks by cell or shape, not by character (the personal desk's paintPaged): a cell or shape anchor counts only
  // against the extraction it was made on.
  function anchorTarget(item) {
    const a = item.anchor, page = OD.pages.find(p => p.page === (item.page_number ?? item.page));
    return a && a.format === OD.orig.kind && page?.extraction_version && item.extraction_version === page.extraction_version ? {...a} : null;
  }
  function paintPaged(o) {
    const {mod, root} = o, targets = [], actives = []; let missing = false;
    if (!o.compatible) { mod.setTargets(root, []); return; }
    const add = (item, classes, active) => { const t = anchorTarget(item); if (!t) { if (active) missing = true; return; } targets.push({...t, classes, active}); actives.push(active); };
    for (const h of OD.highlights) if (h.anchor) add(h, hlClasses(h), OD.cite?.highlight === h.id);
    if (OD.cite?.anchor) add(OD.cite, ['citation-range', 'current-citation'], true);
    const placed = mod.setTargets(root, targets);
    placed.forEach((ok, i) => { if (!ok && actives[i]) missing = true; });
    const active = targets.find((t, i) => t.active && placed[i]);
    if (active && o.revealed !== OD.cite) { o.revealed = OD.cite; mod.reveal(root, active); }   // once per citation: the reader's own scrolling is never undone
    if (missing && OD.cite?.anchor && !OD.cite.told) { OD.cite.told = true; toast(o.kind === 'pptx' ? 'This citation could not be placed on the slide, so it cannot be highlighted here.' : 'This citation has no cell location in this spreadsheet, so it cannot be highlighted here.'); }
  }
  async function loadHighlights(signal, stale) {
    OD.load.highlights = 'loading';
    try { const r = await api().highlights.list(OD.org, OD.id, signal); if (stale()) return; OD.highlights = r.highlights || []; OD.load.highlights = 'ready'; }
    catch (e) { if (stale()) return; OD.load.highlights = 'failed'; }
    if (!stale()) { paintDoc(); paintNotes(); }
  }
  async function loadHistory(signal, stale) {
    OD.load.history = 'loading';
    try { const r = await api().chat.history(OD.org, OD.id, undefined, signal); if (stale()) return; OD.messages = cap(live().mergeMessages(OD.messages, (r.messages || []).filter(live().messageOk))); OD.load.history = 'ready'; settleAsking(); }
    catch (e) { if (stale()) return; OD.load.history = 'failed'; }
    if (!stale()) paintChat(true);
  }
  async function loadNotes(signal, stale) {
    OD.load.notes = 'loading';
    try { const r = await api().notes.list(OD.org, OD.id, signal); if (stale()) return; setNotes(r.notes || []); OD.load.notes = 'ready'; }
    catch (e) { if (stale()) return; OD.load.notes = 'failed'; }
    if (!stale()) paintNotes();
  }
  function setNotes(list) {
    const mine = list.find(n => n.author_id === userId());
    OD.notes = list;
    if (mine && mine.revision >= OD.my.revision) { OD.my = {revision: mine.revision, content: mine.content, id: mine.id}; if (OD.noteState === 'saved' && !isEditingNote()) OD.draft = mine.content; }
  }
  const isEditingNote = () => document.activeElement?.id === 'my-note';

  // ---------- the live channel ----------
  function startLive() {
    if (!active()) return;
    const chat = api().chat, mine = epoch;
    OD.client = live().client({
      url: chat.url(),
      ticket: async () => (await chat.ticket(OD.org, OD.id)).ticket,
      catchUp: async after => {
        if (!speaks()) return {messages: []};
        const all = []; let cursor = after;
        for (;;) { const r = await chat.history(OD.org, OD.id, cursor, OD.ctl.signal); all.push(...(r.messages || [])); if (!r.has_more || !r.messages?.length) break; cursor = r.messages.at(-1).seq; }
        return {messages: all};
      },
      on: {
        state: s => { OD.conn = s; paintConn(); },
        hello: h => { OD.members = h.members || []; OD.present = new Set((h.presence || []).map(p => p.id || p)); paintPresence(); paintChat(false); },
        history: list => { if (mine !== epoch) return; dropPending(list); OD.messages = cap(live().mergeMessages(OD.messages, list.filter(live().messageOk))); settleAsking(); paintChat(false); refreshShared(); },
        reactions: f => { if (mine !== epoch) return; const m = OD.messages.find(x => x.id === f.message_id); if (m && !OD.rxSending.has(m.id)) { m.reactions = f.reactions; paintRx(m.id); } },
        message: m => { if (mine !== epoch) return; dropPending([m]); OD.messages = cap(live().mergeMessages(OD.messages, [m])); settleAsking(); const remote = m.author_id !== userId(); if (remote) OD.newSince++; paintChatSoon(remote); },
        highlight: h => { if (!OD.highlights.some(x => x.id === h.id)) OD.highlights.push(h); paintDoc(); paintNotes(); },
        highlight_deleted: id => { OD.highlights = OD.highlights.filter(h => h.id !== id); paintDoc(); paintNotes(); },
        note: n => { if (n.author_id === userId()) return; const i = OD.notes.findIndex(x => x.id === n.id); i < 0 ? OD.notes.push(n) : (OD.notes[i] = n); paintNotes(); },
        note_deleted: id => { OD.notes = OD.notes.filter(n => n.id !== id); paintNotes(); },
        // A member's avatar, name or role changed (or someone joined): the desk redraws every picture from the new cards.
        members: list => { OD.members = list; paintPresence(); paintChat(false); paintNotes(); },
        presence: users => { OD.present = new Set((users || []).map(p => p.id || p)); for (const u of users || []) if (u.name && !OD.members.some(m => m.id === u.id)) OD.members.push({id: u.id, name: u.name}); paintPresence(); },
        typing: f => showTyping(f.user, f.ms),
        // My role changed: what I may do is read again from the server, and the desk opens again as that role.
        role: () => { const mine = epoch, id = OD.id; void orgLoad().then(() => { if (mine !== epoch) return; toast('Your role in this organization changed.'); void open(id); }); },
      },
    });
    if (OD.messages.length) OD.client.setCursor(OD.messages.reduce((a, m) => Math.max(a, m.seq || 0), 0));
    OD.client.open();
    on(window, 'online', () => OD.client?.net(true));
    on(window, 'offline', () => OD.client?.net(false));
  }
  // After a reconnect the missed highlights and notes are read again over HTTP (frames sent while away are gone).
  function refreshShared() { const stale = (m => () => m !== epoch)(epoch); void loadHighlights(OD.ctl.signal, stale); if (speaks()) void loadNotes(OD.ctl.signal, stale); }
  function settleAsking() { for (const id of [...OD.asking]) if (OD.messages.some(m => m.reply_to === id)) OD.asking.delete(id); }
  function showTyping(user, ms) {
    if (!user || user.id === userId()) return;
    OD.typing.set(user.id, user.name || nameOf(user.id));
    clearTimeout(typingTimers.get(user.id));
    typingTimers.set(user.id, setTimeout(() => { OD.typing.delete(user.id); paintTyping(); }, Math.min(Number(ms) || 5000, 10000)));
    paintTyping();
  }

  // ---------- markup ----------
  const connChip = () => {
    const s = OD.conn, w = {connecting: 'Connecting', live: 'Live', reconnecting: 'Reconnecting · try ' + Math.max(1, s.tries), offline: 'Offline', stopped: stoppedWord(s), idle: 'Connecting'}[s.name];
    const kind = ['connecting', 'reconnecting', 'idle'].includes(s.name) ? 'spin' : s.name === 'live' ? 'dot' : 'off';
    const action = s.name === 'offline' ? `<button class="link" data-act="live-retry">Retry</button>` : s.name === 'stopped' && s.reason !== 'closed' ? `<button class="link" data-act="live-retry">${s.reason === 'replaced' ? 'Use here' : 'Retry'}</button>` : '';
    return `<span class="conn" data-state="${s.name === 'idle' ? 'connecting' : s.name}" role="status">${kind === 'spin' ? '<span class="spin" aria-hidden="true"></span>' : kind === 'off' ? RD.ico('off', 'i i-sm') : '<span class="status-dot"></span>'}${esc(w)}</span>${action}`;
  };
  const stoppedWord = s => ({replaced: 'Open in another window', not_allowed: 'Not allowed', closed: 'Organization closed', too_large: 'Message too large', auth: 'Sign-in needed'}[s.reason] || 'Stopped');
  const meterChip = () => { const q = ORG.allow?.organization?.questions, m = q && (q.five_hour || q.day), p = m && meterPct(m.used_percent); if (typeof p !== 'number') return ''; return `<span class="meter-chip" title="Organization 5-hour limit">5-hour limit <b>${p}%</b><span class="mini-bar"><i style="width:${p}%"></i></span></span>`; };
  const presenceHTML = () => { const ids = [...OD.present].filter(id => OD.members.some(m => m.id === id)); return `<span class="av-group" aria-label="${ids.length} ${ids.length === 1 ? 'person' : 'people'} here">${ids.slice(0, 5).map(id => `<span title="${esc(nameOf(id))}">${authorAv(id, nameOf(id))}</span>`).join('')}${ids.length > 5 ? `<span class="more">+${ids.length - 5}</span>` : ''}</span>`; };
  const mentionHTML = t => esc(t).replace(/(^|[^\w@])(@citely)(?![\w@])/gi, '$1<span class="mention">$2</span>');
  const citedHTML = (m) => {
    const src = Array.isArray(m.sources) ? m.sources : [];
    // Citations become tokens first, so the markdown builder (citely.js, the same one the personal desk uses) never splits one.
    const chips = [];
    // #64 Overlapping passages are one reference (citationReferences, the personal desk's rule): one chip, numbered in order of first use.
    const {refOf, number} = citationReferences(src);
    const chip = c => { const n = number.get(c), i = src.indexOf(c) + 1; return '\u0001' + (chips.push(`<button class="cite" data-cite="${i}" data-mid="${esc(m.id)}" aria-label="Open source ${n}, page ${esc(c.page)}">${n}</button>`) - 1) + '\u0002'; };
    const text = esc(String(m.body).replace(/[\u0001\u0002]/g, '')).replace(/\[\d+\](?:[\s,]*\[\d+\])*/g, run => {
      const refs = [...new Set(run.match(/\d+/g).map(n => refOf.get(src[n - 1])))];
      return refs.includes(undefined) ? run : refs.map(chip).join('');
    });
    return mdBlocks(text).replace(/\u0001(\d+)\u0002/g, (_, i) => chips[Number(i)] ?? '');
  };
  // "Asha, entropy never..." reads on from the name; an answer that opens with a list or a table gets the name on its own line.
  const greeted = (name, html) => !name ? html : html.startsWith('<p>') ? `<p>${esc(first(name))}, ${lowerFirst(html.slice(3))}` : `<p>${esc(first(name))},</p>${html}`;
  // Replies (2026-12-10). OD.replyTo is the message the box answers (null: a plain message). A reply shows what it quotes as the server
  // read it; a click on the quote brings the quoted message into view when it is loaded.
  // An answer is written in markdown; a quote of it is plain words (no asterisks, backticks, headings, bullets or [1] markers).
  const plainWords = t => String(t).replace(/^[\s|:-]+$/gm, '').replace(/\|/g, ' ').replace(/\[\d+(?:\s*,\s*\d+)*\]/g, '').replace(/^\s{0,3}(?:#{1,6}|[-*+]|\d+\.)\s+/gm, '').replace(/__([^_]+)__/g, '$1').replace(/[*`~]+/g, '').replace(/\s+/g, ' ').trim();
  const quoteHTML = qt => qt ? `<button class="quote" type="button" data-act="quote-go" data-qid="${esc(qt.id)}" aria-label="Replying to ${esc(qt.author_name)}: show that message"><b>${esc(qt.author_name)}</b><span>${esc(plainWords(qt.excerpt))}</span></button>` : '';
  const quoteOf = m => ({id: m.id, kind: m.kind, author_name: m.kind === 'citely' ? 'Citely' : (m.author_name || 'Former member'), excerpt: plainWords(String(m.body).slice(0, 160))});
  const replyBtn = m => speaks() ? `<button class="link reply-btn" type="button" data-act="reply" data-mid="${esc(m.id)}" aria-label="Reply to ${esc(quoteOf(m).author_name)}">Reply</button>` : '';
  function msgHTML(m, prev) {
    const day = dayLabel(m.created_at), pd = prev ? dayLabel(prev.created_at) : null;
    const divider = day && day !== pd ? `<div class="sys divider" role="separator">${esc(day)}</div>` : '';
    if (m.kind === 'citely') {
      const asker = (m.greeting || '');
      if (m.error_code) {
        const retry = m.error_code === 'answer_failed' ? `<div class="actions"><button class="btn sm" data-act="retry-answer" data-mid="${esc(m.reply_to)}">${RD.ico('refresh')}Try again</button></div>` : '';
        return `${divider}<div class="m citely" data-mid="${esc(m.id)}">${citelyAv('sad')}<div class="body" style="max-width:100%"><div class="notice warn" role="status">${RD.ico('clock')}<div><strong>Citely</strong><div>${esc(m.body)}</div>${retry}</div></div></div></div>`;
      }
      const cached = m.cache_hit ? `<span class="tag free">${RD.ico('clock', 'i i-sm')}Repeat answer · no charge</span>` : '';
      return `${divider}<div class="m citely" data-mid="${esc(m.id)}">${citelyAv(CitelyChatBuddy.look({latest: m.id === latestCitely()}))}<div class="body"><div class="who">Citely <span class="role">Assistant</span></div><div class="bubble md">${greeted(asker, citedHTML(m))}</div><div class="meta"><span class="ok">${RD.ico('check', 'i i-sm')}</span>Answered · <time>${hhmm(m.created_at)}</time>${cached}${(m.sources || []).length ? `<button class="link" type="button" data-act="keep" data-mid="${esc(m.id)}">Keep citations</button>` : ''}${replyBtn(m)}</div></div></div>`;
    }
    const own = m.author_id === userId();
    const who = m.author_name || 'Former member';
    const rx = OrgReactions.html(m, userId(), OD.rxOpen === m.id);   // #72
    if (own) return `${divider}<div class="m own" data-mid="${esc(m.id)}"><div class="body">${quoteHTML(m.quoted)}<div class="bubble">${mentionHTML(m.body)}${rx}</div><div class="meta"><time>${hhmm(m.created_at)}</time><span class="ok">${RD.ico('check', 'i i-sm')}</span>Sent${replyBtn(m)}</div></div></div>`;
    return `${divider}<div class="m other" data-mid="${esc(m.id)}">${authorAv(m.author_id, who)}<div class="body"><div class="who">${esc(who)} <time>${hhmm(m.created_at)}</time>${replyBtn(m)}</div>${quoteHTML(m.quoted)}<div class="bubble">${mentionHTML(m.body)}${rx}</div></div></div>`;
  }
  function pendingHTML(p) {
    const again = p.quoteGone ? `<button class="link" data-act="resend-plain" data-key="${esc(p.key)}">Send without the quote</button>` : `<button class="link" data-act="resend" data-key="${esc(p.key)}">Retry</button>`;
    const status = p.state === 'failed' ? `<span class="err">${RD.ico('alert', 'i i-sm')}${esc(p.error || 'Not sent')}</span>${again}` : `<span>${RD.ico('clock', 'i i-sm')}</span>Sending`;
    // #62 Citely is thinking from the moment an @citely message is sent, not from the server's reply.
    const thinking = p.state === 'sending' && TAG.test(p.body) ? answeringHTML(p.key) : '';
    return `<div class="m own" data-key="${esc(p.key)}"><div class="body">${quoteHTML(p.quoted)}<div class="bubble">${mentionHTML(p.body)}</div><div class="meta"><time>${hhmm(p.at)}</time>${status}</div></div></div>${thinking}`;
  }
  const answeringHTML = id => `<div class="m citely" data-asking="${esc(id)}">${citelyAv('thinking')}<div class="body"><div class="who">Citely <span class="role">Assistant</span></div><div class="state-row"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span>Citely is answering…</div>${CitelyChatBuddy.quips('thinking')}</div></div>`;
  function chatListHTML() {
    if (OD.load.history === 'loading') return '<p class="pop-empty" role="status">Loading the conversation…</p>';
    if (OD.load.history === 'failed') return `<div class="notice err" role="alert">${RD.ico('alert')}<div><strong>The conversation could not be loaded.</strong><div class="actions"><button class="btn sm" data-act="retry-history">${RD.ico('refresh')}Try again</button></div></div></div>`;
    let html = '', prev = null;
    for (const m of OD.messages) { html += msgHTML(m, prev); prev = m; if (m.author_id === userId() && OD.asking.has(m.id)) html += answeringHTML(m.id); }
    for (const p of OD.pending) html += pendingHTML(p);
    return html || `<div class="m citely dx-welcome">${citelyAv('idle')}<div class="body"><div class="who">Citely <span class="role">Assistant</span></div><div class="bubble">Say hello to your group, or mention <b>@citely</b> to ask about <b>${esc(OD.filename)}</b>.</div></div></div>`;
  }
  function composerHTML() {
    if (!speaks()) return `<div class="composer"><div class="locked">${RD.ico('lock')}<div><strong>You're watching this conversation.</strong> Read-only members can read the document and add their own highlights. Ask the owner to make you an editor to chat or ask Citely.</div></div></div>`;
    if (OD.conn.name === 'offline') return `<div class="composer"><div class="locked">${RD.ico('off')}<div><strong>You're offline.</strong> Messages can't be sent until the connection is back. Nothing you typed is lost.</div></div></div>`;
    return `<div class="composer"><div class="tmenu" id="tmenu" role="listbox" aria-label="Mention"><button class="opt" role="option" aria-selected="true" data-act="pick-citely" id="opt-citely">${citelyAv('idle')}<span class="t"><strong>@citely</strong><small>Ask Citely about ${esc(curOrg().name)}'s files. Uses your questions.</small></span></button><div class="foot">${RD.ico('info', 'i i-sm')}Only messages with @citely ask Citely. Other messages are free.</div></div>
      <div id="replybar">${replyBarHTML()}</div><div class="cbox"><label class="sr" for="msg">Message ${esc(curOrg().name)}</label><textarea id="msg" rows="2" maxlength="${MSG_MAX}" placeholder="Message ${esc(curOrg().name)}… Type @citely to ask" aria-controls="tmenu" aria-autocomplete="list"></textarea>
      <div class="crow"><button class="ibtn sm" data-act="open-mention" aria-label="Mention Citely">${RD.ico('at')}</button><span class="count" id="count">0 / ${MSG_MAX.toLocaleString()}</span><button class="send" data-act="send" aria-label="Send message" disabled>${RD.ico('send')}</button></div></div>
      <div class="chint"><kbd>Enter</kbd> to send · <kbd>Shift</kbd>+<kbd>Enter</kbd> for a new line</div></div>`;
  }
  const replyBarHTML = () => OD.replyTo ? `<div class="reply-bar" role="status"><span class="t">Replying to <b>${esc(OD.replyTo.author_name)}</b><span>${esc(OD.replyTo.excerpt)}</span></span><button class="ibtn sm" type="button" data-act="reply-cancel" aria-label="Cancel reply">${RD.ico('close', 'i i-sm')}</button></div>` : '';
  function setReply(m) { OD.replyTo = m ? quoteOf(m) : null; const s = q('#replybar'); if (s) s.innerHTML = replyBarHTML(); q('#msg')?.focus(); }
  const typingHTML = () => { const names = [...OD.typing.values()].map(first); if (!names.length) return ''; const text = names.length === 1 ? names[0] + ' is typing' : names.length === 2 ? names.join(' and ') + ' are typing' : 'Several people are typing'; return `<span class="dots" aria-hidden="true"><i></i><i></i><i></i></span><span>${esc(text)}</span>`; };
  const legendHTML = () => {
    const ids = [...new Set(OD.highlights.filter(h => h.page_number === OD.page).map(h => h.author_id))];
    return ids.length ? `<div class="hl-legend" aria-label="Who highlighted">${ids.map(id => { const n = id ? (nameOf(id) || OD.highlights.find(h => h.author_id === id)?.author_name) : 'Former member'; return `<span style="color:${id ? colourOf(id) : 'var(--muted)'}">${RD.shapeSvg(id ? shapeFor(id) : 'ring')}<b style="color:var(--text);font-weight:600">${esc(first(n))}</b></span>`; }).join('')}</div>` : '';
  };
  const MEMBER = ['#8a5a00', '#2459c4', '#276b43', '#7a3fb5', '#b3321f', '#0f7480'], SHAPES = ['circle', 'tri', 'square', 'diamond', 'bar', 'ring'];
  const shapeFor = id => SHAPES[Math.max(0, MEMBER.indexOf(colourOf(id)))];
  const pagerHTML = () => { const n = Math.max(1, OD.pages.length); return `<button class="ibtn sm" data-act="page" data-d="-1" aria-label="Previous page" ${OD.page <= 1 ? 'disabled' : ''}>${RD.ico('chevl')}</button> ${OD.page} <em>/ ${n}</em> <button class="ibtn sm" data-act="page" data-d="1" aria-label="Next page" ${OD.page >= n ? 'disabled' : ''}>${RD.ico('chevr')}</button>`; };


  const bannerHTML = () => OrgExports.bannerHTML();   // the same warning in the library and on the desk (public/citely-org-exports.js)

  const hlToolHTML = () => `<button class="mi${OD.tool ? ' on' : ''}" role="menuitemcheckbox" data-act="hl-tool" aria-pressed="${OD.tool}" aria-checked="${OD.tool}">${tico('highlighter')}<span class="t"><strong>Highlighter</strong><small>${OD.tool ? 'On · select text to highlight' : 'Select text to highlight it'}</small></span>${OD.tool ? RD.ico('check', 'i i-sm') : ''}</button>`;

  function html() {
    const o = curOrg(), r = role();
    return `<div class="rd desk org-desk" data-org-desk data-role="${r}" data-epoch="${epoch}">
  <nav class="rail dx-rail" aria-label="Workspace"><span class="rail-brand" role="img" aria-label="Citely">${CITELY_MARK}</span><button class="ibtn" data-od-go="overview" aria-label="Overview">${RD.ico('home')}</button><button class="ibtn on" data-act="focus-chat" aria-current="page" aria-label="Conversation">${RD.ico('chat')}</button><span class="rail-grow"></span><button class="ibtn" type="button" data-field-guide aria-label="Field guide" title="Field guide">${RD.ico('info')}</button><button class="ibtn" type="button" data-quick-settings aria-label="Settings" title="Quick settings">${RD.ico('settings')}</button><button class="dx-avatar ibtn" type="button" data-od-account aria-haspopup="dialog" aria-label="Account"><span class="lx-avatar" data-avatar-peek>${RDAV.avatarHTML(catalog.profile?.avatar, 30, displayName())}</span></button></nav>
  <header class="topbar"><button class="ibtn" data-od-go="home" aria-label="Back to the library">${RD.ico('back')}</button><span class="doc-title">${deskFileLabel(OD.filename)}</span><span class="crumb-sep">/</span><small class="crumb">${esc(o.name)} · ${r==='owner'?'Owner':r==='editor'?'Editor':'Read-only'}</small>
    <div class="top-end"><span id="presence">${presenceHTML()}</span><span id="conn">${connChip()}</span><span id="meter">${meterChip()}</span></div></header>
  <div class="dwrap" style="display:flex;flex-direction:column;min-height:0;min-width:0"><div id="banner">${bannerHTML()}</div>
  <div class="ptabs" role="tablist" aria-label="Panels"><button role="tab" data-act="pane" data-pane="chat" aria-selected="${OD.pane === 'chat'}">${RD.ico('chat', 'i i-sm')}Chat</button><button role="tab" data-act="pane" data-pane="doc" aria-selected="${OD.pane === 'doc'}">${RD.ico('doc', 'i i-sm')}Document</button><button role="tab" data-act="pane" data-pane="notes" aria-selected="${OD.pane === 'notes'}">${RD.ico('note', 'i i-sm')}Notes</button></div>
  <div class="cols" data-pane="${OD.pane}" style="flex:1;min-height:0">
    <section class="chat" aria-label="Group chat"><div class="chat-head"><div><span class="label">01 / Group chat</span><h2>${esc(o.name)}</h2></div><div class="here"><span id="here">${OD.present.size ? OD.present.size + ' here now' : ''}</span></div></div>
      <div class="msgs" id="msgs" tabindex="-1" role="log" aria-live="polite" aria-label="Messages">${speaks() ? chatListHTML() : `<p class="pop-empty">The group chat is for editors and the owner. You can read the document and add your own highlights.</p>`}</div>
      <div class="typing${OD.typing.size ? ' on' : ''}" id="typing" aria-live="polite">${typingHTML()}</div>
      <button class="new-pill" data-act="jump" id="newpill">${RD.ico('down', 'i i-sm')}<span>New messages</span></button>
      <div id="composer">${composerHTML()}</div></section>
    <section class="doc dx-doc" aria-label="Document"><div class="dbar"><span id="od-file">${fileToolHTML()}</span><span class="pager" id="pager">${pagerHTML()}</span>
      <span class="tools-wrap"><button class="ibtn sm" data-act="outline" aria-haspopup="menu" aria-expanded="false" aria-label="Outline">${RD.ico('list')}</button>${deskToolsButton('data-act="tools" aria-controls="od-tools"')}
      <div class="pop od-outline" id="od-outline" role="menu" hidden></div>
      <div class="pop od-tools" id="od-tools" role="menu" aria-label="Document tools" hidden>
        ${hlToolHTML()}
        <div id="od-zoom">${zoomHTML()}</div>
      </div></span></div><div id="legend">${legendHTML()}</div><div class="canvas" id="canvas"></div></section>
    <aside class="notes" id="notes" aria-label="Notes and highlights"></aside>
    <div class="drawer-scrim" data-act="close-drawer"></div><aside class="drawer" id="drawer" aria-label="Revision history" aria-hidden="true"></aside>
  </div></div></div>`;
  }

  // #66 Zoom and page orientation, as on the personal desk. A device preference, like the pane widths: the personal desk keeps
  // them in the person's records, which an organization does not have.
  const pref = (key, fallback) => { try { return localStorage.getItem('citely-od-' + key) ?? fallback; } catch { return fallback; } };
  const setPref = (key, value) => { try { localStorage.setItem('citely-od-' + key, value); } catch { /* private window: this visit only */ } };
  const zoomNow = () => Math.min(180, Math.max(50, Number(OD.zoom ?? pref('zoom', 100)) || 100));
  const sideways = () => (OD.sideways ?? pref('landscape', '0') === '1');
  const fileToolHTML = () => OD.tool ? `<button class="chip hl-chip" data-act="hl-off" aria-label="Turn the highlighter off">${RD.ico('pen','i i-sm')}Highlighting · select text${RD.ico('close','i i-sm')}</button>` : deskFileChip(OD.filename);
  const zoomHTML = () => `<div class="mi od-zoom">${tico('zoom-in')}<span class="t"><strong>Zoom</strong></span>
    <button class="ibtn sm" type="button" data-od-zoom="-10" aria-label="Zoom out" ${zoomNow()<=50?'disabled':''}>${tico('zoom-out')}</button><output aria-live="polite">${zoomNow()}%</output>
    <button class="ibtn sm" type="button" data-od-zoom="10" aria-label="Zoom in" ${zoomNow()>=180?'disabled':''}>${tico('zoom-in')}</button><button class="ibtn sm" data-od-zoom="reset" aria-label="Reset zoom">${RD.ico('refresh')}</button></div>
    ${['landscape','portrait'].map(layout=>`<button type="button" class="mi" data-od-layout="${layout}" aria-pressed="${sideways()===(layout==='landscape')}">${RD.ico('doc')}<span class="t"><strong>${layout==='landscape'?'Landscape':'Portrait'} page</strong></span>${sideways()===(layout==='landscape')?RD.ico('check','i i-sm'):''}</button>`).join('')}`;
  function applyView() {
    const z = zoomNow() / 100, canvas = q('#canvas'), bar = q('#od-zoom'); if (bar) bar.innerHTML = zoomHTML();
    if (!canvas) return;
    canvas.style.setProperty('--od-zoom', String(z));
    const o = OD.orig; if (o?.state !== 'shown') return;
    const paged = o.kind === 'xlsx' || o.kind === 'pptx';
    if (paged) o.mod.setZoom?.(o.root, z);
    else { canvas.querySelector('.original-paper')?.style.setProperty('--zoom', String(z)); o.mod.setZoom?.(o.root, z); }
    if (o.sideways !== sideways()) { o.sideways = sideways(); void o.mod.setOrientation?.(o.root, o.sideways); }
  }

  // #66 The account menu, as on the personal desk.
  function accountMenu() {
    const item = (attr, icon, label) => `<button type="button" class="btn od-account-item" ${attr}>${RD.ico(icon, 'i i-sm')}${label}</button>`;
    modal('Account', `<div class="rd"><div class="od-account"><div class="od-account-who"><span class="lx-avatar">${RDAV.avatarHTML(catalog.profile?.avatar, 48, displayName())}</span><span><strong>${esc(displayName())}</strong><small>${esc(directory[0].email || '')}</small></span></div>${item('data-quick-settings', 'settings', 'Settings')}${item('data-od-howto', 'info', 'How it works')}${item('data-od-trusted', 'lock', 'Trusted browsers')}${item('data-od-signout', 'logout', 'Sign out')}</div></div>`);
    q('[data-od-howto]').onclick = () => { closeModal(); tourModal(0); };
    q('[data-od-trusted]').onclick = () => { closeModal(); void trustedBrowsersModal(); };
    q('[data-od-signout]').onclick = () => window.CitelyAPI.logout();
  }

  // #66 Kept citations: this member's own. The server owns them; this holds the last list it read.
  const keptHere = () => (Array.isArray(OD.kept) ? OD.kept : []).filter(a => a.document_id === OD.id);   // OD.kept: null (loading), 'failed' or the list
  async function loadKept(stale = () => false) {
    const mine = epoch;
    try { const r = await api().citations.list(OD.org); if (mine !== epoch || stale()) return; OD.kept = r.citations; }
    catch { if (mine !== epoch) return; OD.kept = OD.kept || 'failed'; }
    paintNotes();
  }
  function keepPickerFor(mid) {
    const m = OD.messages.find(x => x.id === mid), src = m?.sources || []; if (!src.length) return;
    const {refOf, number} = citationReferences(src), refs = [...new Set(src.map(c => refOf.get(c)))];
    const kept = c => Array.isArray(OD.kept) && OD.kept.some(a => a.document_id === OD.id && a.citation_id === c.citation_id);
    modal('Keep citations', `<form id="od-keep"><p class="modal-description">Choose the passages to keep. Only you see the ones you keep; they are in the Citations tab and on the Citations page.</p><div class="keep-list">${refs.map(c => `<label class="keep-item${kept(c) ? ' done' : ''}"><input type="checkbox" name="keep" value="${src.indexOf(c) + 1}" ${kept(c) ? 'disabled' : 'checked'}><span><strong>[${number.get(c)}] Page ${esc(c.page)}</strong><small>${esc(c.quote || c.content || '')}</small>${kept(c) ? '<em>Kept</em>' : ''}</span></label>`).join('')}</div><p class="form-error" role="alert"></p><button class="button primary" type="submit" id="od-keep-go">Keep</button></form>`);
    const form = q('#od-keep'), boxes = () => [...form.querySelectorAll('input[name=keep]:not(:disabled)')];
    const sync = () => { const n = boxes().filter(b => b.checked).length, go = q('#od-keep-go'); go.textContent = n ? `Keep ${n} ${n === 1 ? 'citation' : 'citations'}` : 'Keep'; go.disabled = !n; };
    boxes().forEach(b => { b.onchange = sync; }); sync();
    form.onsubmit = async e => {
      e.preventDefault();
      const picked = boxes().filter(b => b.checked).map(b => Number(b.value)); if (!picked.length) return;
      q('#od-keep-go').disabled = true;
      try { const r = await api().citations.keep(OD.org, OD.id, mid, picked); closeModal(); OD.tab = 'cites'; await loadKept(); toast(r.added === 1 ? 'Citation kept.' : `${r.added} citations kept.`); }
      catch (err) { const line = form.querySelector('.form-error'); if (line) line.textContent = err?.message || 'The citations were not kept. Try again.'; sync(); }
    };
  }
  async function dropKept(id) {
    if (OD.keptBusy.has(id)) return; OD.keptBusy.add(id); paintNotes();
    try { await api().citations.remove(OD.org, id); if (Array.isArray(OD.kept)) OD.kept = OD.kept.filter(a => a.id !== id); }
    catch (e) { toast(e?.message || 'That citation was not deleted.'); }
    finally { OD.keptBusy.delete(id); paintNotes(); }
  }
  // Where a citation lands: an area of a scan, characters of the page, or (spreadsheet, slide) a cell or shape anchor.
  function citeAt(src, {start, end}) {
    const cite = src.region ? {page: OD.page, region: src.region} : Number.isInteger(start) && Number.isInteger(end) ? {page: OD.page, start, end} : null;
    if (src.anchor?.format && !src.anchor.evidence_region) return {...(cite || {page: OD.page}), anchor: src.anchor, extraction_version: src.extraction_version, page_number: OD.page};
    return cite;
  }
  function showPassage(at) {
    OD.page = Math.min(Math.max(1, at.page), Math.max(1, OD.pages.length));
    const region = at.region || (at.anchor?.evidence_region ? {page: Number(at.anchor.page ?? at.page), box: at.anchor.box} : null);
    OD.cite = citeAt({...at, region}, {start: at.start, end: at.end});
    paintDoc(); scrollCanvasTo(q('.page .hl.cur') || q('#canvas .current-citation'), 'center');
  }
  const keptHTML = () => OD.kept === 'failed' ? `<p class="pop-empty" role="alert">Your kept citations could not be loaded. <button class="link" data-act="kept-retry">Try again</button></p>`
    : OD.kept === null ? '<p class="pop-empty" role="status">Loading…</p>'
    : keptHere().length ? keptHere().map(a => `<article class="ncard od-kept"><div class="ncard-head"><div class="nm"><strong>Page ${a.page_number}</strong></div></div><p>${esc(a.quote)}</p>${citeTagsHTML(a, true)}<div class="actions"><button class="link" data-act="kept-open" data-id="${esc(a.id)}">Show in document</button><button class="link" data-act="kept-delete" data-id="${esc(a.id)}" ${OD.keptBusy.has(a.id) ? 'disabled' : ''} aria-label="Delete citation from page ${a.page_number}">Delete</button></div></article>`).join('')
    : '<p class="pop-empty">No kept citations for this file yet. Use <b>Keep citations</b> under an answer.</p>';

  // ---------- partial repaints (a typed message, a scroll position and a selection survive them) ----------
  const q = s => document.querySelector(s);
  const atEnd = el => !el || el.scrollHeight - el.scrollTop - el.clientHeight < 60;
  function paintChat(force, remote) {
    const el = q('#msgs'); if (!el || !speaks()) return;
    const stick = force || atEnd(el), before = el.querySelectorAll('.m').length;
    el.innerHTML = chatListHTML();
    if (stick) { el.scrollTop = el.scrollHeight; OD.unseen = 0; OD.newSince = 0; q('#newpill')?.classList.remove('on'); }
    else if (remote) { OD.unseen += Math.max(1, OD.newSince); OD.newSince = 0; const p = q('#newpill'); if (p) { p.querySelector('span').textContent = OD.unseen + (OD.unseen === 1 ? ' new message' : ' new messages'); p.classList.add('on'); } }
  }
  // Messages that arrive in a burst are drawn once per frame, not once each.
  function paintChatSoon(remote) { if (OD.paintQueued) return; OD.paintQueued = true; requestAnimationFrame(() => { OD.paintQueued = false; if (active()) paintChat(false, remote); }); }
  function paintConn() { const c = q('#conn'); if (c) c.innerHTML = connChip(); const k = q('#composer'); if (k && OD.conn.name !== 'live') { const had = q('#msg')?.value || ''; if (OD.conn.name === 'offline' || q('.composer .locked')) { OD.draft = had || OD.draft; k.innerHTML = composerHTML(); const ta = q('#msg'); if (ta) { ta.value = OD.draft; updateCount(); } } } else if (k && q('.composer .locked') && speaks()) { k.innerHTML = composerHTML(); const ta = q('#msg'); if (ta) { ta.value = OD.draft; updateCount(); } } }
  function paintPresence() { const p = q('#presence'); if (p) p.innerHTML = presenceHTML(); const h = q('#here'); if (h) h.textContent = OD.present.size ? OD.present.size + ' here now' : ''; }
  function paintTyping() { const t = q('#typing'); if (!t) return; t.innerHTML = typingHTML(); t.classList.toggle('on', OD.typing.size > 0); }
  function paintBanner() { const b = q('#banner'); if (b) b.innerHTML = bannerHTML(); }

  // The page text is built from DOM text nodes (never HTML), so the offsets a selection gives are the offsets in the server's page text.
  function paintDoc() { paintDocBody(); applyView(); }
  // The outline: the personal desk's menu (public/citely.js outlineMenuHTML), opened under its button.
  const outlinePop = () => q('#od-outline');
  function paintOutline() { const pop = outlinePop(); if (pop) pop.innerHTML = outlineMenuHTML({id: OD.id}); }
  function showOutline(open) { const pop = outlinePop(), b = q('[data-act="outline"]'); if (!pop) return;
    pop.hidden = !open; b?.setAttribute('aria-expanded', String(open)); if (open) { loadOutline(OD.id, paintOutline); paintOutline(); } }
  function showTools(open) {
    const pop=q('#od-tools'),trigger=q('[data-act="tools"]');
    pop.hidden=!open;
    trigger.setAttribute('aria-expanded',String(open));
    if(open){showOutline(false);pop.querySelector('button').focus();}
  }
  function paintDocBody() {
    const canvas = q('#canvas'); if (!canvas) return;
    const pg = q('#pager'); if (pg) pg.innerHTML = pagerHTML();
    const lg = q('#legend'); if (lg) lg.innerHTML = legendHTML();
    if (OD.load.pages === 'loading') { canvas.innerHTML = '<p class="pop-empty" role="status">Opening…</p>'; return; }
    if (OD.load.pages === 'failed') { canvas.innerHTML = `<div class="notice err" role="alert">${RD.ico('alert')}<div><strong>${esc(OD.pagesError)}</strong><div class="actions"><button class="btn sm" data-act="retry-pages">${RD.ico('refresh')}Try again</button></div></div></div>`; return; }
    canvas.classList.remove('orig-on');
    if (OD.orig?.state === 'loading') { canvas.innerHTML = '<p class="pop-empty" role="status">Opening the original…</p>'; return; }
    const page = OD.pages.find(p => p.page === OD.page) || OD.pages[0];
    // Epic 04 T4.1.6.1: a page from a file attached inside the PDF is not in the original, so it is shown as its text, labelled.
    const attached = page?.attachment;
    if (OD.orig?.state === 'shown') { if (!attached) { paintOriginal(canvas); return; } OD.orig.shownPage = 0; }
    canvas.innerHTML = `${OD.orig?.note ? `<p class="orig-note" role="status">${RD.ico('info', 'i i-sm')}${esc(OD.orig.note)}</p>` : ''}<article class="page${OD.tool ? ' hl-on' : ''}" aria-label="Page ${OD.page} of ${esc(OD.filename)}"><small>${attached ? `ATTACHED FILE · ${esc(String(attached.name).toUpperCase())} · PAGE ${Number(attached.page)} OF ${Number(attached.pages)}` : `PAGE ${OD.page}`}</small><div class="pgtext" id="pgtext"></div></article>`;
    const box = q('#pgtext');
    if (!page) { box.textContent = 'This file has no text to show.'; return; }
    box.dataset.page = String(page.page); box.dataset.ev = page.extraction_version || '';
    const ranges = OD.highlights.filter(h => h.page_number === page.page && h.page_char_end <= page.text.length && page.text.slice(h.page_char_start, h.page_char_end) === h.quote && h.extraction_version === page.extraction_version)
      .map(h => ({s: h.page_char_start, e: h.page_char_end, h}));
    if (OD.cite && OD.cite.page === page.page && Number.isInteger(OD.cite.start)) ranges.push({s: OD.cite.start, e: OD.cite.end, cite: true});
    const cuts = [...new Set([0, page.text.length, ...ranges.flatMap(r => [r.s, r.e])])].sort((a, b) => a - b);
    for (let i = 0; i < cuts.length - 1; i++) {
      const a = cuts[i], b = cuts[i + 1], text = page.text.slice(a, b), covering = ranges.filter(r => r.s <= a && r.e >= b);
      if (!covering.length) { box.append(document.createTextNode(text)); continue; }
      const top = covering.find(r => r.cite) || covering.find(r => r.h?.author_id === userId()) || covering[0];
      const span = document.createElement('span');
      span.className = 'hl' + (top.cite || top.h?.id === OD.cite?.highlight ? ' cur' : '') + (top.h?.author_id === userId() ? ' mine' : '');
      if (top.h) { span.style.setProperty('--c', top.h.author_id ? colourOf(top.h.author_id) : 'var(--muted)'); span.dataset.hid = top.h.id; span.title = (top.h.author_name || 'Former member') + (canRemove(top.h) ? '. Click to remove this highlight.' : ''); }
      else span.style.setProperty('--c', 'var(--blue)');
      span.append(document.createTextNode(text)); box.append(span);
    }
  }
  const canRemove = h => h.author_id === userId() || role() === 'owner';

  function noteTabs() { return speaks() ? [['mine', 'My note', null], ['all', 'Everyone’s notes', OD.notes.filter(n => n.author_id !== userId()).length], ['hls', 'Highlights', OD.highlights.length], ['cites', 'Citations', keptHere().length]] : [['hls', 'Highlights', OD.highlights.length]]; }
  function notesHTML() {
    const tab = noteTabs().some(t => t[0] === OD.tab) ? OD.tab : noteTabs()[0][0];
    const tabs = noteTabs().map(([k, t, n]) => `<button role="tab" aria-selected="${tab === k}" data-act="notes-tab" data-tab="${k}">${esc(t)}${n ? ` <span class="n">${n}</span>` : ''}</button>`).join('');
    let body;
    if (tab === 'mine') {
      const status = OD.load.notes === 'loading' ? 'Loading…' : OD.load.notes === 'failed' ? 'Could not load' : OD.noteState === 'saving' ? 'Saving…' : OD.noteState === 'error' ? 'Not saved' : OD.noteState === 'conflict' ? 'Changed elsewhere' : OD.noteState === 'dirty' ? 'Unsaved changes' : `Saved · revision ${OD.my.revision}`;
      body = `<div class="note-ed"><label class="sr" for="my-note">My note</label><textarea id="my-note" maxlength="${NOTE_MAX}" ${OD.load.notes !== 'ready' ? 'disabled' : ''}>${esc(OD.draft)}</textarea>
        <div class="note-row"><span class="saved" id="note-saved" data-state="${OD.noteState}"><span class="status-dot${OD.noteState === 'error' || OD.noteState === 'conflict' ? ' red' : ''}"></span>${esc(status)}</span><span class="grow"></span><span class="count" style="font-variant-numeric:tabular-nums" id="note-count">${OD.draft.length.toLocaleString()} / ${NOTE_MAX.toLocaleString()}</span><button class="ibtn sm" data-act="history" aria-label="Revision history" ${OD.my.id ? '' : 'disabled'}>${RD.ico('history')}</button></div>
        ${OD.noteError ? `<p class="form-error" role="alert">${esc(OD.noteError)} ${OD.noteState === 'conflict' ? '<button class="link" data-act="note-reload">Load the latest</button>' : OD.noteState === 'error' ? '<button class="link" data-act="note-retry">Try again</button>' : ''}</p>` : ''}
        <p class="note-row" style="min-height:0">${RD.ico('eye', 'i i-sm')}Everyone in ${esc(curOrg().name)} can read your note. Only you can edit it.</p></div>`;
    } else if (tab === 'all') {
      const others = OD.notes.filter(n => n.author_id !== userId());
      body = OD.load.notes === 'failed' ? `<div class="notice err" role="alert">${RD.ico('alert')}<div><strong>Notes could not be loaded.</strong><div class="actions"><button class="btn sm" data-act="retry-notes">${RD.ico('refresh')}Try again</button></div></div></div>`
        : others.length ? others.map((n, i) => `<article class="ncard" style="--i:${i}" data-note="${esc(n.id)}"><div class="ncard-head">${authorAv(n.author_id, n.author_name)}<div class="nm"><strong>${esc(n.author_name || 'Former member')}</strong><small>${n.author_id ? '' : 'Shared note · '}${esc(new Date(typeof n.updated_at === 'number' ? n.updated_at * 1000 : n.updated_at).toLocaleString([], {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}))}</small></div><div class="end"><span class="ro">${RD.ico('lock', 'i i-sm')}Read-only</span>${role() === 'owner' ? `<button class="ibtn sm" data-act="note-delete" data-note-id="${esc(n.id)}" aria-label="Delete ${esc(n.author_name || 'the former member')}'s note">${RD.ico('trash')}</button>` : ''}</div></div><p style="white-space:pre-wrap">${esc(n.content)}</p></article>`).join('')
        : '<p class="pop-empty">No one else has written a note yet.</p>';
    } else if (tab === 'cites') {
      body = keptHTML();
    } else {
      body = OD.load.highlights === 'failed' ? `<div class="notice err" role="alert">${RD.ico('alert')}<div><strong>Highlights could not be loaded.</strong><div class="actions"><button class="btn sm" data-act="retry-highlights">${RD.ico('refresh')}Try again</button></div></div></div>`
        : OD.highlights.length ? OD.highlights.map((h, i) => `<article class="ncard" style="--i:${i}" data-hl="${esc(h.id)}"><div class="ncard-head">${authorAv(h.author_id, h.author_name)}<div class="nm"><strong>${h.author_id === userId() ? 'Your highlight' : esc(h.author_name || 'Former member')}</strong><small>Page ${esc(h.page_number)}</small></div><button class="ibtn sm" data-act="go-hl" data-hid="${esc(h.id)}" aria-label="Go to page ${esc(h.page_number)}">${RD.ico('arrow', 'i i-sm')}</button>${canRemove(h) ? `<button class="ibtn sm" data-act="hl-del" data-hid="${esc(h.id)}" aria-label="Remove this highlight">${RD.ico('trash', 'i i-sm')}</button>` : ''}</div><p>“${esc(h.quote)}”</p></article>`).join('')
          : '<p class="pop-empty">No highlights yet. Turn on the highlighter and select text.</p>';
    }
    return `<div class="notes-tabs" role="tablist">${tabs}</div><div class="notes-body">${body}</div>`;
  }
  function paintNotes() { const n = q('#notes'); if (!n) return; const focus = document.activeElement?.id === 'my-note'; const pos = focus ? [q('#my-note').selectionStart, q('#my-note').selectionEnd] : null; n.innerHTML = notesHTML(); if (focus) { const t = q('#my-note'); if (t) { t.focus(); try { t.setSelectionRange(pos[0], pos[1]); } catch {} } } }
  function paintDrawer() {
    const d = q('#drawer'); if (!d) return;
    const list = OD.revisions;
    d.innerHTML = `<div class="drawer-head"><h3>Revision history</h3><button class="ibtn" data-act="close-drawer" aria-label="Close">${RD.ico('close')}</button></div><div class="drawer-body">${list === null ? '<p class="pop-empty" role="status">Loading…</p>' : list === 'failed' ? `<p class="form-error" role="alert">Revisions could not be loaded. <button class="link" data-act="history">Try again</button></p>` : [...list].sort((a, b) => b.revision - a.revision).map((r, i) => `<div class="rev"><span class="t"><strong>Revision ${r.revision}${i === 0 ? ' · current' : ''}</strong><small>${esc(new Date(typeof r.updated_at === 'number' ? r.updated_at * 1000 : r.updated_at).toLocaleString())}</small></span>${i ? `<button class="btn sm ghost end" data-act="restore" data-rev="${r.revision}">Restore</button>` : ''}</div>`).join('') + `<p class="note-row" style="padding:8px">${RD.ico('info', 'i i-sm')}Restoring adds a new revision. Nothing is overwritten.</p>`}</div>`;
    d.classList.toggle('open', OD.histOpen); q('.drawer-scrim')?.classList.toggle('open', OD.histOpen); d.setAttribute('aria-hidden', String(!OD.histOpen));
  }
  function updateCount() { const ta = q('#msg'), c = q('#count'), s = q('.send'); if (!ta) return; const n = ta.value.length; c.textContent = n.toLocaleString() + ' / ' + MSG_MAX.toLocaleString(); c.classList.toggle('show', n > 3200); c.classList.toggle('near', n > 3600); c.classList.toggle('over', n >= MSG_MAX); s.disabled = !ta.value.trim(); OD.draft = ta.value; }
  function menu(open) { const t = q('#tmenu'); if (!t) return; OD.menuOpen = open; t.classList.toggle('open', open); q('#msg')?.setAttribute('aria-expanded', String(open)); }
  function pickCitely() { const ta = q('#msg'); const base = ta.value.replace(/@\w*$/, ''); ta.value = base + (base && !/\s$/.test(base) ? ' ' : '') + '@citely '; menu(false); ta.focus(); updateCount(); }

  // #61 The live copy of my own message can arrive before the reply to my post: it settles the pending bubble with the same key.
  // A settled @citely question keeps Citely thinking until the answer arrives (settleAsking clears it).
  function dropPending(list) {
    const mine = new Map(list.filter(m => m && m.author_id === userId() && m.client_message_id).map(m => [m.client_message_id, m]));
    if (!mine.size) return;
    OD.pending = OD.pending.filter(p => { const m = mine.get(p.key); if (!m) return true; if (TAG.test(p.body)) OD.asking.add(m.id); return false; });
  }
  // Only the reaction block of one message is redrawn: the bubble, its text and every other message stay as they are (nothing replays).
  function paintRx(mid) {
    const m = mid && OD.messages.find(x => x.id === mid), box = m && q(`#msgs .m[data-mid="${CSS.escape(mid)}"] .rx`);
    if (!box) return;
    const t = document.createElement('template'); t.innerHTML = OrgReactions.html(m, userId(), OD.rxOpen === mid);
    const next = t.content.firstElementChild;
    // Patched in place: moving an element back into the page would restart its pop-in animation.
    box.className = next.className;
    const pill = box.querySelector('.rx-pill'), nextPill = next.querySelector('.rx-pill');
    if (pill && nextPill) { pill.replaceChildren(...nextPill.childNodes); pill.className = nextPill.className; for (const a of ['aria-label', 'aria-expanded']) pill.setAttribute(a, nextPill.getAttribute(a)); }
    else if (pill) pill.remove();
    else if (nextPill) box.prepend(nextPill);
    box.querySelector('.rx-btn')?.setAttribute('aria-expanded', String(OD.rxOpen === mid));
    const row = box.querySelector('.rx-palette'), nextRow = next.querySelector('.rx-palette');
    if (row) row.remove();
    if (nextRow) box.append(nextRow);
  }
  function openRx(mid) { const was = OD.rxOpen; OD.rxOpen = mid; if (was && was !== mid) paintRx(was); paintRx(mid); }
  // #72 A reaction shows at once and the server's answer settles it; a refusal puts it back and says why. One change at a time
  // per message, so a quick double tap cannot cross an add with a remove, and a live frame never overwrites a change in flight.
  async function react(mid, emoji) {
    const m = OD.messages.find(x => x.id === mid); if (!m || OD.rxSending.has(mid)) return;
    const before = m.reactions || [], on = !before.some(r => r.emoji === emoji && r.user_id === userId());
    OD.rxOpen = null; OD.rxSending.add(mid); m.reactions = OrgReactions.toggled(before, emoji, userId(), on); paintRx(mid);
    try { const r = await api().chat.react(OD.org, OD.id, mid, emoji, on); m.reactions = r.reactions; }
    catch (e) { m.reactions = before; if (e?.status !== 401) toast(e?.message || 'Your reaction was not saved.'); }
    finally { OD.rxSending.delete(mid); if (active()) paintRx(mid); }
  }
  // ---------- doing things (each action has its own failure, and its own retry key) ----------
  async function sendMessage(retryKey, plain) {
    let p = retryKey && OD.pending.find(x => x.key === retryKey);
    if (plain && p) { OD.pending = OD.pending.filter(x => x !== p); p = {key: newKey(), body: p.body, at: Date.now() / 1000, state: 'sending', quoted: null}; OD.pending.push(p); }   // a new message: the refused one keeps its key
    else if (!p) {
      const ta = q('#msg'); if (!ta) return;
      const body = ta.value.trim(); if (!body || body.length > MSG_MAX) return;
      p = {key: newKey(), body, at: Date.now() / 1000, state: 'sending', quoted: OD.replyTo};   // seconds, like the server's times (hhmm)
      OD.pending.push(p); ta.value = ''; updateCount(); setReply(null);
    } else { p.state = 'sending'; p.error = ''; }
    paintChat(true);
    try {
      const msg = await api().chat.post(OD.org, OD.id, p.key, p.body, p.quoted?.id);
      if (!live().messageOk(msg)) throw new Error('bad reply');
      OD.pending = OD.pending.filter(x => x !== p);
      OD.messages = cap(live().mergeMessages(OD.messages, [msg]));
      if (TAG.test(p.body) && !OD.messages.some(m => m.reply_to === msg.id)) OD.asking.add(msg.id);
      paintChat(true);
    } catch (e) {
      if (OD.id == null) return;
      p.quoteGone = !!p.quoted && e?.status === 404 && e?.code === 'not_found';
      p.state = 'failed'; p.error = p.quoteGone ? 'The message you replied to is gone' : e?.status === 404 ? 'Not allowed' : e?.status === 422 ? 'Not sent: ' + (e.message || 'invalid message') : 'Not sent';
      if (e?.status === 401) return;
      paintChat(true);
    }
  }
  async function retryAnswer(messageId) {
    try { const r = await api().chat.retry(OD.org, OD.id, messageId); if (r.reply && live().messageOk(r.reply)) { OD.messages = cap(live().mergeMessages(OD.messages, [r.reply])); paintChat(false); } }
    catch (e) { toast(e?.message || 'Citely could not answer. Try again.'); }
  }
  function onSelect() {
    if (!OD.tool) return;
    if (OD.orig?.state === 'shown') return selectOnOriginal();
    const sel = window.getSelection(), box = q('#pgtext');
    if (!sel || sel.rangeCount === 0 || sel.isCollapsed || !box || !box.contains(sel.anchorNode) || !box.contains(sel.focusNode)) return;
    const r = sel.getRangeAt(0), pre = document.createRange();
    pre.selectNodeContents(box); pre.setEnd(r.startContainer, r.startOffset);
    const start = pre.toString().length, end = start + r.toString().length;
    const page = OD.pages.find(p => p.page === Number(box.dataset.page)); if (!page) return;
    const quote = page.text.slice(start, end);
    sel.removeAllRanges();
    if (end <= start || quote.trim().length < 2) return;
    const key = newKey();
    void saveHighlight({client_id: key, page_number: page.page, quote, page_char_start: start, page_char_end: end, extraction_version: page.extraction_version});
  }
  // A selection on the original becomes page-text offsets (the personal desk's locateOnPages), so the server keeps one kind of highlight.
  function selectOnOriginal() {
    const {mod, root, compatible, kind} = OD.orig, sel = window.getSelection();
    if (kind === 'xlsx') return;                              // cells arrive as viewer-select, not as text
    if (!sel || sel.rangeCount === 0 || sel.isCollapsed || !root.contains(sel.anchorNode) || !root.contains(sel.focusNode)) return;
    if (kind === 'pptx') {
      if (!compatible) { toast('Highlights on this file can be made in its text view only.'); return; }
      const {anchor, error} = mod.selectionAnchor(root, sel.getRangeAt(0));
      if (error) { toast(error); return; }
      return saveAnchored(anchor.slide_index + 1, anchor.quote, anchor, () => sel.removeAllRanges());
    }
    if (!mod.locateOnPages || !compatible) { toast('Highlights on this file can be made in its text view only.'); return; }
    const anchor = mod.selectionAnchor(root, mod.collectText(root), sel.getRangeAt(0));
    if (!anchor || anchor.quote.trim().length < 2) return;
    const spot = mod.locateOnPages(anchor, OD.pages.filter(p => p.extraction_version).map(p => ({page: p.page, text: p.text})));
    if (spot.status !== 'resolved') { toast(spot.status === 'ambiguous' ? 'That text appears more than once. Select a little more around it.' : 'That passage could not be matched to the file’s text, so it was not saved.'); return; }
    const page = OD.pages.find(p => p.page === spot.page);
    sel.removeAllRanges();
    void saveHighlight({client_id: newKey(), page_number: spot.page, quote: page.text.slice(spot.start, spot.end), page_char_start: spot.start, page_char_end: spot.end, extraction_version: page.extraction_version});
  }
  function saveCellHighlight(root, a) {
    const {mod, compatible} = OD.orig;
    if (!compatible) { toast('Highlights on this file can be made in its text view only.'); return; }
    if (!a.quote) { toast('Select cells that contain values to highlight them.'); return; }
    saveAnchored(a.sheet_index + 1, a.quote.slice(0, 20000), {format: 'xlsx', sheet_name: a.sheet_name, sheet_index: a.sheet_index, range: a.range}, () => mod.clearSelection?.(root));
  }
  // A cell or slide highlight is kept with its anchor, against the extraction it was made on, and with no page offsets.
  function saveAnchored(pageNo, quote, anchor, done) {
    const page = OD.pages.find(p => p.page === pageNo);
    if (!page?.extraction_version) { toast('This page is still loading. Select again in a moment.'); return; }
    done(); void saveHighlight({client_id: newKey(), page_number: pageNo, quote, extraction_version: page.extraction_version, anchor});
  }
  async function saveHighlight(h) {
    try { const saved = await api().highlights.add(OD.org, OD.id, h); if (!OD.highlights.some(x => x.id === saved.id)) OD.highlights.push(saved); paintDoc(); paintNotes(); }
    catch (e) { toast(e?.status === 409 ? 'This page changed. Reload it and select again.' : e?.message || 'The highlight could not be saved.'); }
  }
  async function removeHighlight(id) {
    const h = OD.highlights.find(x => x.id === id); if (!h || !canRemove(h)) return;
    try { await api().highlights.remove(OD.org, id); OD.highlights = OD.highlights.filter(x => x.id !== id); paintDoc(); paintNotes(); }
    catch (e) { toast(e?.message || 'The highlight could not be removed.'); }
  }
  // My note: one writer (me, in any tab), the server compares revisions. A stale revision is never overwritten: it is shown with a way to load the latest.
  function noteInput() {
    const ta = q('#my-note'); if (!ta) return; OD.draft = ta.value; OD.noteState = 'dirty'; OD.noteError = '';
    const s = q('#note-saved'); if (s) { s.dataset.state = 'dirty'; s.lastChild.textContent = 'Unsaved changes'; }
    const c = q('#note-count'); if (c) c.textContent = OD.draft.length.toLocaleString() + ' / ' + NOTE_MAX.toLocaleString();
    clearTimeout(noteTimer); noteTimer = setTimeout(saveNote, SAVE_DELAY);
  }
  async function saveNote() {
    clearTimeout(noteTimer); noteTimer = null;
    if (OD.noteState === 'saving' || OD.draft === OD.my.content && OD.noteState !== 'error') { if (OD.noteState === 'dirty') OD.noteState = 'saved'; paintNotes(); return; }
    const sent = OD.draft; OD.noteState = 'saving'; paintNotesStatus();
    try {
      const n = await api().notes.saveMine(OD.org, OD.id, sent, OD.my.revision);
      OD.my = {revision: n.revision, content: n.content, id: n.id}; OD.noteState = OD.draft === sent ? 'saved' : 'dirty';
      const i = OD.notes.findIndex(x => x.id === n.id); i < 0 ? OD.notes.push(n) : (OD.notes[i] = n);
      if (OD.noteState === 'dirty') noteTimer = setTimeout(saveNote, SAVE_DELAY);
    } catch (e) {
      if (e?.status === 409) { OD.noteState = 'conflict'; OD.noteError = 'Your note was changed somewhere else (another tab?). Your text is still here.'; OD.conflict = e.body?.note || null; }
      else { OD.noteState = 'error'; OD.noteError = e?.status === 404 ? 'You can no longer edit notes here.' : 'Your note could not be saved.'; }
    }
    paintNotes();
  }
  function paintNotesStatus() { const s = q('#note-saved'); if (s) { s.dataset.state = OD.noteState; s.lastChild.textContent = OD.noteState === 'saving' ? 'Saving…' : ''; } }
  async function openHistory() {
    OD.histOpen = true; OD.revisions = null; paintDrawer();
    try { OD.revisions = (await api().notes.revisions(OD.org, OD.id, OD.my.id)).revisions; } catch { OD.revisions = 'failed'; }
    paintDrawer();
  }
  function confirmDialog(title, text, action, label) {
    modal(title, `<p>${esc(text)}</p><div class="row" style="display:flex;gap:8px;justify-content:flex-end;margin-top:16px"><button class="btn" data-close>Cancel</button><button class="btn danger solid" id="od-confirm">${esc(label)}</button></div>`);
    q('#od-confirm').onclick = async () => { q('#od-confirm').disabled = true; try { await action(); closeModal(); } catch (e) { closeModal(); toast(e?.message || 'That did not work. Try again.'); } };
  }
  function citeTo(mid, n) {
    const m = OD.messages.find(x => x.id === mid), s = m?.sources?.[n - 1]; if (!s) return;
    const page = Number(s.page) || 1;
    OD.page = Math.min(Math.max(1, page), Math.max(1, OD.pages.length));
    const region = s.anchor?.evidence_region ? {page: Number(s.anchor.page ?? s.page), box: s.anchor.box} : null;
    OD.cite = citeAt({...s, region}, {start: s.page_char_start, end: s.page_char_end});
    if (!OD.cite && OD.orig?.state === 'shown' && (OD.orig.kind === 'xlsx' || OD.orig.kind === 'pptx')) toast(OD.orig.kind === 'pptx' ? 'This citation could not be placed on the slide, so it cannot be highlighted here.' : 'This citation has no cell location in this spreadsheet, so it cannot be highlighted here.');
    OD.pane = OD.pane === 'chat' ? 'doc' : OD.pane;
    const cols = q('.org-desk .cols'); if (cols && matchMedia('(max-width:767px)').matches) { cols.dataset.pane = 'doc'; document.querySelectorAll('.ptabs [role=tab]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.pane === 'doc'))); }
    paintDoc(); scrollCanvasTo(q('.page .hl.cur') || q('#canvas .current-citation'), 'center');
  }

  // ---------- events ----------
  function bind() {
    const root = q('.org-desk'); if (!root || root.dataset.bound === String(epoch)) return; root.dataset.bound = String(epoch);
    paintDoc(); paintNotes(); paintDrawer();
    // the same pane edges as the personal desk (#23, #24): collapse with the pill, drag to resize
    const toggle = side => { OD.collapsed = {...OD.collapsed, [side]: !OD.collapsed?.[side]}; root.classList.toggle(side === 'left' ? 'dx-cl' : 'dx-cr', !!OD.collapsed[side]); root.querySelectorAll('.dx-edge').forEach(e => { const l = `${OD.collapsed?.[e.dataset.edge] ? 'Show' : 'Hide'} the ${e.dataset.edge === 'left' ? 'chat' : 'notes'}`; const b = e.querySelector('button'); b.setAttribute('aria-label', l); b.title = l; }); };
    window.CitelyPanes?.attach(root.querySelector('.cols'), side => !!OD.collapsed?.[side], toggle);
    root.classList.toggle('dx-cl', !!OD.collapsed?.left); root.classList.toggle('dx-cr', !!OD.collapsed?.right);
    if (speaks()) { const el = q('#msgs'); if (el) { el.scrollTop = el.scrollHeight; el.onscroll = () => { if (atEnd(el)) { OD.unseen = 0; q('#newpill')?.classList.remove('on'); } }; } }
    root.oninput = e => {
      if (e.target.id === 'msg') { updateCount(); OD.client?.typing(); const v = e.target.value; menu(/(^|\s)@\w*$/.test(v) && !/@citely\s$/.test(v)); }
      if (e.target.id === 'my-note') noteInput();
    };
    root.onfocusout = e => { if(e.relatedTarget && !q('#od-tools').hidden && !e.relatedTarget.closest('#od-tools,[data-act="tools"]'))showTools(false); };
    root.onkeydown = e => {
      if(e.key==='Escape'&&!q('#od-tools').hidden){showTools(false);q('[data-act="tools"]').focus();return;}

      if (e.target.id === 'msg') {
        const open = q('#tmenu')?.classList.contains('open');
        if (open && (e.key === 'Enter' || e.key === 'Tab')) { e.preventDefault(); pickCitely(); return; }
        if (open && e.key === 'Escape') { e.preventDefault(); menu(false); return; }
        if (e.key === 'Escape' && OD.replyTo) { e.preventDefault(); setReply(null); return; }
        if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); void sendMessage(); }
      }
      if (e.key === 'Escape' && OD.rxOpen) { const was = OD.rxOpen; OD.rxOpen = null; paintRx(was); }
      if (e.key === 'Escape' && OD.histOpen) { OD.histOpen = false; paintDrawer(); }
    };
    root.onmouseup = () => onSelect();
    root.ontouchend = () => setTimeout(onSelect, 50);
    root.onclick = e => {
      if(!q('#od-tools').hidden && !e.target.closest('#od-tools,[data-act="tools"]'))showTools(false);
      const hl = e.target.closest('.hl[data-hid]');
      if (hl && !OD.tool && window.getSelection()?.isCollapsed !== false) { const h = OD.highlights.find(x => x.id === hl.dataset.hid); if (h && canRemove(h)) { void removeHighlight(h.id); return; } }
      if (e.target.closest('[data-od-account]')) { accountMenu(); return; }
      const zoomBy = e.target.closest('[data-od-zoom]'); if (zoomBy) { OD.zoom = zoomBy.dataset.odZoom === 'reset' ? 100 : Math.min(180, Math.max(50, zoomNow() + Number(zoomBy.dataset.odZoom))); setPref('zoom', String(OD.zoom)); applyView(); q(`[data-od-zoom="${zoomBy.dataset.odZoom}"]:not(:disabled)`)?.focus(); return; }
      const layout=e.target.closest('[data-od-layout]');
      if (layout) { OD.sideways = layout.dataset.odLayout==='landscape'; setPref('landscape', OD.sideways ? '1' : '0'); applyView(); return; }
      const go = e.target.closest('[data-od-go]');
      if (go) { goTo(go.dataset.odGo); return; }
      const cite = e.target.closest('.cite'); if (cite) { citeTo(cite.dataset.mid, Number(cite.dataset.cite)); return; }
      const pick = e.target.closest('[data-rx-pick]'); if (pick) { openRx(OD.rxOpen === pick.dataset.rxPick ? null : pick.dataset.rxPick); if (!OD.rxOpen) paintRx(pick.dataset.rxPick); return; }
      const rx = e.target.closest('[data-rx-react]'); if (rx) { void react(rx.dataset.mid, rx.dataset.rxReact); return; }
      if (OD.rxOpen && !e.target.closest('.rx-palette')) { const was = OD.rxOpen; OD.rxOpen = null; paintRx(was); }
      const entry = e.target.closest('[data-outline-page]');
      if (entry) { showOutline(false); OD.page = Math.min(Math.max(1, Number(entry.dataset.outlinePage)), Math.max(1, OD.pages.length)); OD.cite = null; OD.pane = 'doc'; paintDoc(); return; }
      const again = e.target.closest('[data-outline-retry]');
      // Repainted after this click is handled, so the click-outside check below still finds the button inside the menu.
      if (again) { outlines.delete(OD.id); loadOutline(OD.id, paintOutline); setTimeout(paintOutline); return; }
      if (outlinePop() && !outlinePop().hidden && !e.target.closest('#od-outline,[data-act="outline"]')) showOutline(false);
      const a = e.target.closest('[data-act]'); if (!a) return;
      const act = a.dataset.act;
      if(act==='tools'){showTools(q('#od-tools').hidden);return;}
      if (act === 'outline') { showOutline(outlinePop()?.hidden !== false); return; }
      if (act === 'send') void sendMessage();
      else if (act === 'resend') void sendMessage(a.dataset.key);
      else if (act === 'resend-plain') void sendMessage(a.dataset.key, true);
      else if (act === 'reply') { const m = OD.messages.find(x => x.id === a.dataset.mid); if (m && !m.error_code) setReply(m); }
      else if (act === 'reply-cancel') setReply(null);
      else if (act === 'quote-go') { const el = q(`#msgs .m[data-mid="${CSS.escape(a.dataset.qid)}"]`); if (!el) toast('That message is further back in the conversation.'); else { el.scrollIntoView({block: 'center', behavior: 'smooth'}); el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash'); setTimeout(() => el.classList.remove('flash'), 1600); } }
      else if (act === 'keep') keepPickerFor(a.dataset.mid);
      else if (act === 'kept-delete') void dropKept(a.dataset.id);
      else if (act === 'kept-retry') { OD.kept = null; paintNotes(); void loadKept(); }
      else if (act === 'kept-open') { const k = keptHere().find(x => x.id === a.dataset.id); if (k) showPassage({page: k.page_number, start: k.page_char_start, end: k.page_char_end}); }
      else if (act === 'open-mention') { const ta = q('#msg'); ta.value += (/\S$/.test(ta.value) ? ' ' : '') + '@'; ta.focus(); menu(true); }
      else if (act === 'pick-citely') pickCitely();
      else if (act === 'retry-answer') void retryAnswer(a.dataset.mid);
      else if (act === 'retry-history') void loadHistory(OD.ctl.signal, (m => () => m !== epoch)(epoch));
      else if (act === 'retry-pages') void loadPages(OD.ctl.signal, (m => () => m !== epoch)(epoch));
      else if (act === 'retry-notes') void loadNotes(OD.ctl.signal, (m => () => m !== epoch)(epoch));
      else if (act === 'retry-highlights') void loadHighlights(OD.ctl.signal, (m => () => m !== epoch)(epoch));
      else if (act === 'live-retry') OD.client?.retry();
      else if (act === 'page') { OD.page = Math.min(Math.max(1, OD.page + Number(a.dataset.d)), Math.max(1, OD.pages.length)); OD.cite = null; paintDoc(); }
      else if (act === 'hl-tool' || act === 'hl-off') {
        OD.tool = !OD.tool;
        const hlBtn = q('[data-act="hl-tool"]'); if (hlBtn) hlBtn.outerHTML = hlToolHTML();
        q('#od-file').innerHTML = fileToolHTML(); showTools(false); q('[data-act="tools"]').focus();
        q('.page')?.classList.toggle('hl-on', OD.tool);
        q('#canvas')?.classList.toggle('hl-on', OD.tool);
      }
      else if (act === 'notes-tab') { OD.tab = a.dataset.tab; paintNotes(); }
      else if (act === 'pane') { OD.pane = a.dataset.pane; q('.org-desk .cols').dataset.pane = OD.pane; document.querySelectorAll('.ptabs [role=tab]').forEach(b => b.setAttribute('aria-selected', String(b === a))); }
      else if (act === 'jump') { const m = q('#msgs'); m.scrollTop = m.scrollHeight; q('#newpill').classList.remove('on'); OD.unseen = 0; }
      else if (act === 'focus-chat') q('#msg')?.focus();
      else if (act === 'go-hl') { const h = OD.highlights.find(x => x.id === a.dataset.hid); if (h) { OD.page = h.page_number; OD.cite = {page: h.page_number, highlight: h.id}; OD.pane = 'doc'; paintDoc(); scrollCanvasTo(q('#canvas .current-citation'), 'center'); } }
      else if (act === 'hl-del') void removeHighlight(a.dataset.hid);
      else if (act === 'history') void openHistory();
      else if (act === 'close-drawer') { OD.histOpen = false; paintDrawer(); }
      else if (act === 'restore') { const r = OD.revisions.find(x => x.revision === Number(a.dataset.rev)); if (r) { OD.draft = r.content; OD.histOpen = false; paintDrawer(); OD.noteState = 'dirty'; void saveNote(); } }
      else if (act === 'note-retry') void saveNote();
      else if (act === 'note-reload') { const n = OD.conflict; if (n) { OD.my = {revision: n.revision, content: n.content, id: n.id}; OD.draft = n.content; } else { OD.my = {revision: 0, content: '', id: null}; } OD.noteState = 'saved'; OD.noteError = ''; void loadNotes(OD.ctl.signal, (m => () => m !== epoch)(epoch)); paintNotes(); }
      else if (act === 'note-delete') { const id = a.dataset.noteId, n = OD.notes.find(x => x.id === id); confirmDialog('Delete this note for everyone?', `The note and its revision history will be removed from ${curOrg().name}. This can’t be undone.`, async () => { await api().notes.remove(OD.org, OD.id, id); OD.notes = OD.notes.filter(x => x.id !== id); paintNotes(); toast('Note deleted'); }, 'Delete note'); void n; }
    };
    on(document, 'selectionchange', () => {});
  }
  function goTo(where, section) {
    leave(true); ORG.reading = null; ORG.readText = null;
    if (where === 'settings') { ORG.ui.view = 'settings'; ORG.view = section || 'general'; } else ORG.ui.view = where;
    render(); void orgLoadLibrary({loading: false}).then(render);
  }
  function refresh() { paintConn(); paintPresence(); const m = q('#meter'); if (m) m.innerHTML = meterChip(); paintBanner(); }

  const mounted = () => document.querySelector('.org-desk')?.dataset.epoch === String(epoch);
  window.OrgDesk = {open, leave, html, bind, active, refresh, mounted, goTo, state: OD, paintBanner, paintPresence};
})();
