/* Story B: the owner's export, the inactivity warning (Keep it, Export, Delete now) and the Your exports page.
   The server owns every export and its status (queued, running, ready, failed, expired). This page keeps a copy of the list, re-reads it while
   anything is queued or running, and never decides a status. Retry keys: one client_id per click of Export, kept for the request's life, so a
   double click or a repeat reuses the first export (the server returns it). Try again after a failure is a NEW click and a new key.
   Exit from "waiting": the poll stops when nothing is queued or running, when no export list is on the screen, or on a failed read (the person can
   re-open). The ZIP is fetched with the session and saved from a blob address; its size is bounded by the server (300 MB). */
(function () {
  const X = {list: null, load: 'idle', busy: false, error: '', timer: null, note: ''};
  const key = () => (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36)).replace(/[^A-Za-z0-9_-]/g, '').slice(0, 40).padEnd(8, '0');
  const active = e => e.status === 'queued' || e.status === 'running';
  const when = s => new Date(s * 1000).toLocaleString([], {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
  const mb = b => b >= 1048576 ? (b / 1048576).toFixed(b >= 10485760 ? 0 : 1) + ' MB' : Math.max(1, Math.round(b / 1024)) + ' KB';

  function rowHTML(e, showOrg) {
    const org = showOrg ? esc(e.org_name || 'Organization') + ' · ' : '';
    if (e.status === 'queued') return `<div class="xrow" data-export="${esc(e.id)}"><span class="t"><strong>Queued</strong><small>${org}Waiting to start · requested ${esc(when(e.created_at))}</small></span><span class="tag grey">${RD.ico('clock', 'i i-sm')}Queued</span></div>`;
    if (e.status === 'running') return `<div class="xrow" data-export="${esc(e.id)}"><span class="t"><strong>Building</strong><small>${org}Collecting files, chat, notes and highlights</small></span><span class="prog" aria-label="Building"><i></i></span></div>`;
    if (e.status === 'ready') return `<div class="xrow" data-export="${esc(e.id)}"><span class="t"><strong>Ready</strong><small>${org}${e.size_bytes ? esc(mb(e.size_bytes)) + ' · ' : ''}expires ${esc(e.expires_at ? when(e.expires_at) : 'soon')}</small></span><button class="btn sm primary" data-export-download="${esc(e.id)}">${RD.ico('download')}Download</button></div>`;
    if (e.status === 'expired') return `<div class="xrow" data-export="${esc(e.id)}"><span class="t"><strong>Expired</strong><small>${org}Kept for 7 days, then removed</small></span><span class="tag grey">Expired</span></div>`;
    return `<div class="xrow" data-export="${esc(e.id)}"><span class="t"><strong>Failed</strong><small>${org}${esc(e.error || 'The export could not be finished. Nothing was lost.')}</small></span><button class="btn sm" data-export-now="${esc(e.org_id)}">${RD.ico('refresh')}Try again</button></div>`;
  }
  const order = list => [...list].sort((a, b) => b.created_at - a.created_at);
  function rowsHTML(orgId) {
    if (X.load === 'loading' && !X.list) return '<p class="pop-empty" role="status">Loading…</p>';
    if (X.load === 'failed' && !X.list) return `<div class="notice err" role="alert">${RD.ico('alert')}<div><strong>Your exports could not be loaded.</strong><div class="actions"><button class="btn sm" data-exports-retry>${RD.ico('refresh')}Try again</button></div></div></div>`;
    const list = order((X.list || []).filter(e => !orgId || e.org_id === orgId));
    return list.length ? list.map(e => rowHTML(e, !orgId)).join('') : '<p class="pop-empty">No exports yet.</p>';
  }
  const facts = () => `<div class="facts"><span>${RD.ico('clock', 'i i-sm')}Kept 7 days</span><span>${RD.ico('refresh', 'i i-sm')}Up to 3 a day</span><span>${RD.ico('download', 'i i-sm')}Up to 300 MB</span><span>${RD.ico('mail', 'i i-sm')}We email you a link to Your exports</span></div>`;
  /** The card in organization General settings (owner only). */
  function cardHTML(orgId) {
    return `<div class="card export-card" data-exports data-export-org="${esc(orgId)}"><h4>Export everything</h4><p>A ZIP with the original files, the group chat, every member’s notes and highlights, and the member list with names, roles and emails. Only you can download it.</p>${facts()}<div class="row"><button class="btn primary" data-export-now="${esc(orgId)}" ${X.busy ? 'disabled' : ''}>${RD.ico('export')}Export everything</button></div><p class="form-error" role="alert">${esc(X.error)}</p><div id="xrows">${rowsHTML(orgId)}</div></div>`;
  }
  /** The Your exports page in Settings (the export email opens it). */
  function pageHTML() {
    return `<div class="panel" style="padding:4px 20px" data-exports-page data-exports><div class="form-row"><div class="l"><strong>Your exports</strong><small>Exports of organizations you own. Each is kept 7 days.</small></div></div>${facts()}<p class="form-error" role="alert">${esc(X.error)}</p><div id="xrows">${rowsHTML('')}</div></div>`;
  }
  function repaint() { document.querySelectorAll('[data-exports]').forEach(box => { const rows = box.querySelector('#xrows'); if (rows) rows.innerHTML = rowsHTML(box.dataset.exportOrg || ''); const err = box.querySelector('.form-error'); if (err) err.textContent = X.error; box.querySelectorAll('[data-export-now]').forEach(b => { if (b.closest('.row')) b.disabled = X.busy; }); }); }

  async function reload() {
    if (X.load === 'loading') return;
    X.load = 'loading'; if (!X.list) repaint();
    try { X.list = (await window.CitelyAPI.orgs.exports.list()).exports || []; X.load = 'ready'; }
    catch { X.load = 'failed'; }
    repaint(); schedule();
  }
  // The poll lives only while an export list is on screen and something is queued or running.
  function schedule() {
    clearTimeout(X.timer); X.timer = null;
    if (X.load !== 'ready' || !document.querySelector('[data-exports]') || !(X.list || []).some(active)) return;
    X.timer = setTimeout(() => { X.timer = null; if (document.querySelector('[data-exports]')) void reload(); }, 3000);
  }
  async function create(orgId, button) {
    if (X.busy) return;
    X.busy = true; X.error = ''; repaint();
    try { const made = await window.CitelyAPI.orgs.exports.create(orgId, key()); (X.list ||= []); if (!X.list.some(e => e.id === made.id)) X.list.push(made); }
    catch (e) { X.error = e?.status === 404 ? 'Only the owner can export.' : (e?.message || 'The export could not be started. Try again.'); }
    X.busy = false; repaint(); schedule(); void button;
  }
  async function download(id, button) {
    if (button.disabled) return; button.disabled = true;
    try {
      const blob = await window.CitelyAPI.orgs.exports.download(id);
      const url = URL.createObjectURL(blob), a = document.createElement('a');
      a.href = url; a.download = 'citely-organization.zip'; document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
    } catch (e) { toast(e?.message || 'The export could not be loaded.'); }
    finally { button.disabled = false; }
  }
  /** Called each time a screen that shows exports has been drawn. */
  function bind() {
    if (!document.querySelector('[data-exports]')) { clearTimeout(X.timer); X.timer = null; return; }
    if (X.load === 'idle' || X.load === 'failed') void reload(); else { repaint(); schedule(); }
  }

  // ---------- the inactivity warning ----------
  function bannerHTML() {
    const inact = ORG.inactivity; if (!inact || !ORG.active) return '';
    const dl = new Date(inact.deadline).toLocaleString([], {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}), name = esc(curOrg().name);
    return inact.controls
      ? `<div class="banner-wrap open" data-inactivity><div><div class="banner" role="status">${RD.ico('clock')}<div class="txt"><strong>No activity in ${name} for 3 days.</strong> It will be deleted on ${esc(dl)} unless you keep it.</div><div class="actions"><button class="btn sm primary" data-od-keep>${RD.ico('shield')}Keep it</button><button class="btn sm" data-od-export>${RD.ico('export')}Export</button><button class="btn sm danger" data-od-delete>${RD.ico('trash')}Delete now</button></div></div></div></div>`
      : `<div class="banner-wrap open" data-inactivity><div><div class="banner" role="status">${RD.ico('clock')}<div class="txt"><strong>${name} is scheduled for deletion on ${esc(dl)}</strong> unless the owner keeps it. Any activity here, such as a message or a highlight, also keeps it.</div></div></div></div>`;
  }
  const hideBanner = () => { document.querySelectorAll('[data-inactivity]').forEach(b => b.remove()); };
  async function keep(button) {
    if (button.disabled) return; button.disabled = true;
    try { await window.CitelyAPI.orgs.keep(ORG.id); ORG.inactivity = null; hideBanner(); toast('Kept. The countdown starts over.'); }
    catch (e) { button.disabled = false; toast(e?.message || 'That did not work. Try again.'); }
  }
  function toExport() { OrgDesk.leave(true); ORG.reading = null; ORG.readText = null; ORG.ui.view = 'settings'; ORG.view = 'general'; render(); }

  document.addEventListener('click', e => {
    const t = e.target.closest('[data-export-now],[data-export-download],[data-exports-retry],[data-od-keep],[data-od-export],[data-od-delete]'); if (!t) return;
    if (t.matches('[data-export-now]')) void create(t.dataset.exportNow, t);
    else if (t.matches('[data-export-download]')) void download(t.dataset.exportDownload, t);
    else if (t.matches('[data-exports-retry]')) { X.load = 'idle'; void reload(); }
    else if (t.matches('[data-od-keep]')) void keep(t);
    else if (t.matches('[data-od-export]')) toExport();
    else if (t.matches('[data-od-delete]')) { OrgDesk.leave(true); ORG.reading = null; ORG.readText = null; render(); orgDeleteOrgModal(); }
  });

  window.OrgExports = {cardHTML, pageHTML, bind, bannerHTML, reload};
})();
