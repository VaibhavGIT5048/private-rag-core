/* The sign-in buddy (Blobatar) in the coral panel, ported from the saved preview (docs/previews/astryx/source/app.js).
   One owner (BUDDY) and declared modes, changed only by setMode():
     wander  -> hops between spots in the panel; sometimes pops a file and reads it (reading), then wanders on
     reading -> reads a page beside it, then wanders on
     privacy -> runs home and holds a page over its eyes while an email or password is typed
     peek    -> looks over the page (password shown)
     cheer   -> tosses the page and jumps (success)
     sad     -> droops (an error), then wanders on
   Every timed mode ends on its own; reduced motion keeps the buddy home with expression changes only.
   The page asks for a mode with: window.dispatchEvent(new CustomEvent('citely-buddy', {detail: {mode, say}})). Nothing here touches the form. */
(function () {
  'use strict';
  let ROOT = document;                       // the sign-in page is drawn inside a shadow root: the buddy looks there
  const $ = s => ROOT.querySelector(s);
  const first = e => (e.composedPath ? e.composedPath()[0] : e.target);
  const PANEL = '.auth-panel';
  const BUDDY = {name: 'citely-buddy', opts: {animate: 'always', hue: 12, background: 'none'}, svg: null, g: null, gz: null, expr: 'idle', timer: null, sayT: null, mode: 'wander', spot: 'home', xy: null, wt: null, size: 140, bound: false};
  const MODES = ['wander', 'reading', 'privacy', 'peek', 'cheer', 'sad'];
  const PINK = '#ef8191', whiten = h => h.split(PINK).join('#FFFFFF');
  const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const pick = a => a[Math.floor(Math.random() * a.length)];
  const READS = ['Hmm, page 3 is the good part.', 'Citing this one. [2]', 'Ooh, a footnote!', 'This source checks out.', 'Reading the fine print…', 'Highlight-worthy!'];
  const IDLE_SAYS = ['I read sources for fun.', 'Every answer needs a citation.', 'Psst: that quote below? Footnote [1].', 'Click me. I dare you.'];
  const TYPE_SAYS = ['I’m reading, carry on!', 'Busy reading. Keep typing.', 'Page 4 is gripping…', 'Not looking, promise!', 'Mm-hm, still reading.'];
  const PAGE = '<svg viewBox="0 0 60 76" aria-hidden="true"><path d="M6 2h34l14 14v54a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4V6a4 4 0 0 1 4-4z" fill="#fff" stroke="#f3c7bf" stroke-width="2"/><path d="M40 2v10a4 4 0 0 0 4 4h10" fill="#fde3dd"/><rect x="10" y="10" width="18" height="9" rx="2" fill="#d9301a"/><text x="19" y="17.2" font-size="6.5" font-weight="800" fill="#fff" text-anchor="middle" font-family="Arial,sans-serif">PDF</text><rect x="10" y="26" width="40" height="3" rx="1.5" fill="#e6c9c3"/><rect x="10" y="34" width="40" height="3" rx="1.5" fill="#e6c9c3"/><rect x="10" y="42" width="30" height="3" rx="1.5" fill="#e6c9c3"/><rect x="10" y="52" width="40" height="3" rx="1.5" fill="#f2a89d"/><rect x="10" y="60" width="26" height="3" rx="1.5" fill="#e6c9c3"/></svg>';

  function buddy(expr, say, ms) {
    if (!BUDDY.g || typeof BlobatarKit === 'undefined') return;
    clearTimeout(BUDDY.timer);
    const K = BlobatarKit, q = K.parts(BUDDY.name, {...BUDDY.opts, expression: K.expressions[expr] || K.expressions.idle});
    BUDDY.g.setAttribute('class', q.cls);
    const qi = whiten(q.inner); if (BUDDY.g.innerHTML !== qi) BUDDY.g.innerHTML = qi;
    BUDDY.expr = expr;
    if (say) {
      const s = $('#buddy-say'); if (s) { s.classList.remove('said'); void s.offsetWidth; s.textContent = say; s.classList.add('said'); }
      const b = $('#bd-say'); if (b) { b.textContent = say; b.classList.remove('show'); void b.offsetWidth; b.classList.add('show'); clearTimeout(BUDDY.sayT); BUDDY.sayT = setTimeout(() => b.classList.remove('show'), 2400); }
    }
    if (ms) BUDDY.timer = setTimeout(() => { if (BUDDY.mode === 'wander') buddy('idle'); }, ms);
  }
  const look = t => { if (BUDDY.gz) BUDDY.gz.lookAt(t); };
  function spots() {
    const panel = $(PANEL), act = $('#bd-actor');
    if (!panel || !act || !panel.offsetParent) return {};
    const P = panel.getBoundingClientRect(), S = BUDDY.size, r = sel => { const e = $(sel); return e && e.offsetParent ? e.getBoundingClientRect() : null; };
    const clamp = (x, y) => [Math.round(Math.max(12, Math.min(P.width - S - 12, x))), Math.round(Math.max(12, Math.min(P.height - S - 12, y)))];
    const home = r(PANEL + ' h2 em'), bars = r(PANEL + ' .bars'), src = r(PANEL + ' .src'), k = r(PANEL + ' .k'), o = {};
    if (home) o.home = clamp(home.right - P.left - 6, home.bottom - P.top - S * .8);
    if (bars) o.bars = clamp(bars.right - P.left - S * .5, bars.top - P.top - S * .92);
    if (src) o.quote = clamp(src.right - P.left + 14, src.top - P.top - 6);
    if (k) o.sky = clamp(P.width - S - 48, k.top - P.top - S - 24);
    o.corner = clamp(P.width * .6, P.height - S - 96);
    o.free = clamp(P.width * (.5 + Math.random() * .42), P.height * (.12 + Math.random() * .7));
    return o;
  }
  function place(name, instant) {
    const a = $('#bd-actor'); if (!a) return;
    const sp = spots(), xy = sp[name] || sp.home; if (!xy) return;
    const prev = BUDDY.xy || xy, still = instant || calm();
    if (xy[0] < prev[0] - 4) a.classList.add('face-left'); else if (xy[0] > prev[0] + 4) a.classList.remove('face-left');
    a.classList.toggle('instant', still); a.classList.toggle('say-right', name === 'home' || name === 'bars'); a.classList.toggle('say-below', name !== 'home' && name !== 'bars' && xy[1] < 120);
    if (!still) { a.classList.remove('hopping'); void a.offsetWidth; a.classList.add('hopping'); setTimeout(() => a.classList.remove('hopping'), 1000); }
    a.style.transform = `translate(${xy[0]}px,${xy[1]}px)`; BUDDY.xy = xy; BUDDY.spot = name;
  }
  function setProp(state) {
    const a = $('#bd-actor'); if (!a) return;
    a.dataset.prop = state; const r = a.getBoundingClientRect();
    if (state === 'side' || state === 'cover') setTimeout(() => look({x: r.left + r.width * (state === 'side' ? .8 : .5), y: r.top + r.height * 1.25}), 120); else look('pointer');
  }
  function bump(cls) { const a = $('#bd-actor'); if (!a || calm()) return; a.classList.remove(cls); void a.offsetWidth; a.classList.add(cls); }
  function setMode(mode, say) {
    if (!MODES.includes(mode) || !$('#bd-actor')) return;
    BUDDY.mode = mode; clearTimeout(BUDDY.wt); $('#bd-actor').dataset.mode = mode;
    if (mode === 'wander') { setProp('none'); buddy('idle', say); idle(); }
    if (mode === 'reading') { setProp('side'); buddy('thinking', say || pick(READS)); BUDDY.wt = setTimeout(() => { if (BUDDY.mode === 'reading') setMode('wander'); }, 3400); }
    if (mode === 'privacy') { if (BUDDY.spot !== 'home') place('home'); setTimeout(() => { if (BUDDY.mode === 'privacy') setProp('cover'); }, BUDDY.spot === 'home' ? 0 : 600); buddy('thinking', say); }
    if (mode === 'peek') { setProp('peek'); buddy('surprised', say || 'Peeking! Just a little.'); BUDDY.wt = setTimeout(() => { if (BUDDY.mode === 'peek') buddy('wink'); }, 800); }
    if (mode === 'cheer') { setProp('toss'); buddy('love', say); bump('jump'); BUDDY.wt = setTimeout(() => { if (BUDDY.mode === 'cheer') setMode('wander'); }, 2600); }
    if (mode === 'sad') { setProp('none'); buddy('sad', say); bump('droop'); BUDDY.wt = setTimeout(() => { if (BUDDY.mode === 'sad') setMode('wander'); }, 2800); }
  }
  function idle() {
    clearTimeout(BUDDY.wt);
    if (BUDDY.mode !== 'wander' || calm() || !$('#bd-actor')) return;
    BUDDY.wt = setTimeout(() => {
      if (BUDDY.mode !== 'wander' || !$('#bd-actor')) return;
      const names = Object.keys(spots()).filter(n => n !== BUDDY.spot); if (names.length) place(pick(names));
      BUDDY.wt = setTimeout(() => { if (BUDDY.mode !== 'wander') return; if (Math.random() < .55) setMode('reading'); else { buddy(pick(['wink', 'smug', 'happy']), Math.random() < .5 ? pick(IDLE_SAYS) : null, 1500); idle(); } }, 1100);
    }, 2800 + Math.random() * 1800);
  }
  const inForm = t => t instanceof HTMLInputElement && t.closest('.auth-card');
  function onFocusIn(e) { const t = first(e); if (!inForm(t)) return; if (t.type === 'password') setMode('privacy', 'I’m reading, carry on!'); else if (t.type === 'email' || t.type === 'text') setMode('privacy', 'Reading my page. Type away!'); }
  function onInput(e) { const t = first(e); if (!inForm(t)) return; if (BUDDY.mode === 'privacy') { bump('flip'); if (t.value.length % 8 === 0 && t.value) buddy(pick(['thinking', 'smug', 'happy']), pick(TYPE_SAYS)); } }
  // leaving the field or its Show button (peeking) ends privacy and peek
  const inFormOrReveal = t => inForm(t) || (t instanceof HTMLButtonElement && t.closest('.auth-card .input'));
  function onFocusOut(e) { if (inFormOrReveal(first(e))) { look('pointer'); if (BUDDY.mode === 'privacy' || BUDDY.mode === 'peek') setMode('wander'); } }
  const onAsk = e => setMode(e.detail?.mode, e.detail?.say);
  const onResize = () => { if ($('#bd-actor')) place(BUDDY.spot, true); };

  /** Draws the buddy into the panel (the markup from stageHTML() is already there) and starts listening. Call stop() to leave. */
  function start(root) {
    ROOT = root || document;
    const host = $('#buddy'); if (!host) return;
    if (typeof BlobatarKit === 'undefined') { host.textContent = ''; return; }
    const K = BlobatarKit, p = K.parts(BUDDY.name, {...BUDDY.opts, expression: K.expressions.idle});
    p.vars = {...p.vars, '--mo-head': '#FFFFFF'}; p.inner = whiten(p.inner);
    const vars = Object.entries(p.vars || {}).map(([k, v]) => `${k}:${v}`).join(';');
    host.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" style="${vars};--mo-track-travel:3.2px"><g class="${p.cls}">${p.inner}</g></svg>`;
    BUDDY.svg = host.firstElementChild; BUDDY.g = BUDDY.svg.querySelector('g'); BUDDY.expr = 'idle'; BUDDY.xy = null;
    try { BUDDY.gz && BUDDY.gz.stop(); } catch {}
    BUDDY.gz = calm() ? null : K.gaze(BUDDY.svg, {target: 'pointer'});
    BUDDY.mode = 'wander'; place('home', true); setTimeout(() => { if (BUDDY.spot === 'home') place('home', true); }, 900); idle();
    setTimeout(() => { if (BUDDY.mode === 'wander' && $('#bd-actor')) buddy('happy', 'Hi! I’ll look away while you type.', 1600); }, 500);
    if (!BUDDY.bound) { BUDDY.bound = true; document.addEventListener('focusin', onFocusIn); document.addEventListener('input', onInput); document.addEventListener('focusout', onFocusOut); window.addEventListener('citely-buddy', onAsk); window.addEventListener('resize', onResize); }
  }
  function stop() {
    clearTimeout(BUDDY.wt); clearTimeout(BUDDY.timer); clearTimeout(BUDDY.sayT);
    try { BUDDY.gz && BUDDY.gz.stop(); } catch {} BUDDY.gz = null;
    if (BUDDY.bound) { BUDDY.bound = false; document.removeEventListener('focusin', onFocusIn); document.removeEventListener('input', onInput); document.removeEventListener('focusout', onFocusOut); window.removeEventListener('citely-buddy', onAsk); window.removeEventListener('resize', onResize); }
  }
  window.CitelyBuddy = {start, stop, setMode};
})();
