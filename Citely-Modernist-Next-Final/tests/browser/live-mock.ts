import {Page} from '@playwright/test';
import {ME, Role} from './org-mock';

/** The server side of Story B (docs/Story B contract.txt) in the browser: group chat, shared notes and highlights, the live ticket and socket,
 *  exports and Keep. Register it AFTER orgApi (the later route wins). Like the server it is stateful, it answers 404 to a role that may not use a
 *  route, and it records every request (`calls`) and every frame the page sent over the socket (`frames`). */

export type Msg = {id: string; seq: number; body: string; author_id: string | null; author_name: string; created_at: string; reply_to: string | null; kind: 'user' | 'citely';
  greeting?: string | null; sources?: any[]; cache_hit?: boolean; error_code?: string | null; client_message_id?: string | null;
  reactions?: {emoji: string; user_id: string}[];
  /** A reply: the message it quotes, as the server reads it now (null when it quotes none or the quoted one is gone). */
  quoted?: {id: string; kind: 'user' | 'citely'; author_name: string; excerpt: string} | null};
export type Answer = {body: string; sources?: any[]; error_code?: string | null};
export type LiveOptions = {
  org?: string; doc?: string; role?: Role;
  messages?: Msg[]; notes?: any[]; highlights?: any[]; exports?: any[];
  /** The library payload's inactivity block is read by the page from orgApi; exports and Keep are answered here. */
  answerMs?: number; answer?: (question: string) => Answer;
  pages?: {page: number; text: string; extraction_version: string}[];
  ticketFails?: number;
  /** Holds the POST reply this long after the live copy is pushed, so the socket echo reaches the page first. */
  postReplyMs?: number;
  /** Saved profile avatars by member id, sent in hello like the server's member cards. */
  avatars?: Record<string, any>;
  /** Tickets start with this (default 'tk-'): the local preview tells two files' sockets apart by it. */
  ticketPrefix?: string;
};

export const PAGE1 = 'Reversible processes pass through equilibrium states.\nIrreversible processes generate entropy; free expansion is the standard example.';
export const DEFAULT_PAGES = () => [{page: 1, text: PAGE1, extraction_version: 'v1'}, {page: 2, text: PAGE2, extraction_version: 'v1'}];
export const PAGE2 = 'The second law: the total entropy of an isolated system never decreases.';
const who: Record<string, string> = {u1: 'Test User', 'u-asha': 'Asha Rao', 'u-priya': 'Priya Shah', 'u-arjun': 'Arjun'};
const iso = (offsetMs = 0) => new Date(Date.now() + offsetMs).toISOString();

export function userMsg(seq: number, by: string, body: string, extra: Partial<Msg> = {}): Msg {
  return {id: 'm' + seq, seq, body, author_id: by, author_name: who[by] || by, created_at: iso(-3600_000 + seq * 1000), reply_to: null, kind: 'user', ...extra};
}
export function citelyMsg(seq: number, to: Msg, body: string, sources: any[] = [], extra: Partial<Msg> = {}): Msg {
  return {id: 'c' + seq, seq, body, author_id: null, author_name: 'Citely', created_at: iso(-3590_000 + seq * 1000), reply_to: to.id, kind: 'citely', greeting: to.author_name, sources, ...extra};
}

export async function liveApi(page: Page, opts: LiveOptions = {}) {
  const org = opts.org || 'org-sg', docId = opts.doc || 'od1', role: Role = opts.role || 'owner';
  const speaks = role !== 'reader';
  const messages: Msg[] = [...(opts.messages || [])];
  const notes: any[] = [...(opts.notes || [])];
  const highlights: any[] = [...(opts.highlights || [])];
  const exportsList: any[] = [...(opts.exports || [])];
  const pages = opts.pages || [];   // pages are served here only when given (otherwise orgApi serves them and keeps Last viewed)
  const calls: {method: string; path: string; query: string; body: any}[] = [];
  const frames: any[] = [];
  const socketUrls: string[] = [];   // the address of every socket the page opened
  const tickets = new Set<string>();
  const sockets: {send: (f: any) => void; close: (code: number) => void}[] = [];
  const hooks = {onCatchUp: null as null | (() => void), helloDelayMs: 0, refuseUpgrade: 0, closeAfterHello: 0, noPong: false};
  let nextSeq = Math.max(0, ...messages.map(m => m.seq)) + 1, ticketN = 0, ticketFails = opts.ticketFails ?? 0, connections = 0, exportN = 0;
  const clientIds = new Map<string, Msg>();
  const hlIds = new Map<string, any>();
  let nextHighlight = 1;
  const push = (frame: any, only?: (role: Role) => boolean) => { for (const s of sockets) s.send(frame); void only; };
  const pushChat = (frame: any) => { if (speaks) push(frame); };

  const base = `/orgs/${org}`;
  await page.route(/127\.0\.0\.1:8000/, async route => {
    const req = route.request(), url = new URL(req.url()), path = decodeURIComponent(url.pathname), method = req.method();
    const mine = path.startsWith(base + '/documents/' + docId) || path.startsWith(base + '/highlights/') || path === base + '/exports' || path === base + '/keep' || path.startsWith('/exports');
    const isPages = opts.pages !== undefined && path === `/documents/${docId}/pages`;
    if (!mine && !isPages) return route.fallback();
    let body: any; try { body = req.postDataJSON(); } catch { body = undefined; }
    if (!isPages) calls.push({method, path, query: url.search, body});
    const answer = (status: number, json: any) => route.fulfill({status, json}).catch(() => {});
    const notFound = () => answer(404, {detail: 'Not found'});
    if (isPages) { if (method === 'GET') return answer(200, pages); return route.fallback(); }
    let m: RegExpExecArray | null;
    const chatPath = `${base}/documents/${docId}/chat`;
    if (path === chatPath && method === 'GET') {
      if (!speaks) return notFound();
      const after = url.searchParams.get('after');
      if (after !== null) hooks.onCatchUp?.();
      const limit = Number(url.searchParams.get('limit') || 100);
      const list = after === null ? messages.slice(-limit) : messages.filter(x => x.seq > Number(after)).slice(0, limit);
      return answer(200, {messages: list, head: messages.at(-1)?.seq ?? 0, has_more: after !== null && messages.filter(x => x.seq > Number(after)).length > limit});
    }
    if (path === chatPath + '/messages' && method === 'POST') {
      if (!speaks) return notFound();
      const prior = clientIds.get(body.client_message_id);
      if (prior) return (prior.body === body.body.trim() && (prior.quoted?.id ?? null) === (body.quoted_message_id ?? null)) ? answer(200, prior) : answer(409, {detail: 'This message ID was already used for different text.', code: 'id_reused'});
      if (typeof body.body !== 'string' || !body.body.trim() || body.body.length > 4000) return answer(422, {detail: 'Message is empty or too long.'});
      let quoted = null;
      if (body.quoted_message_id != null) {   // like the server: a message of this chat that is not a failed answer
        const q = messages.find(x => x.id === body.quoted_message_id && !x.error_code);
        if (!q) return answer(404, {detail: 'That message is no longer in this chat.', code: 'not_found'});
        quoted = {id: q.id, kind: q.kind, author_name: q.author_name, excerpt: q.body.slice(0, 160)};
      }
      const msg = userMsg(nextSeq++, ME.id, body.body, {created_at: iso(), client_message_id: body.client_message_id, quoted});
      messages.push(msg); clientIds.set(body.client_message_id, msg);
      pushChat({t: 'message', message: msg});
      if (/(^|[^\w@])@citely(?![\w@])/i.test(body.body)) {
        const question = body.body.replace(/@citely/gi, '').trim();
        const make: (q: string) => Answer = opts.answer || (() => ({body: 'A reversible process can be undone with no net change [1].', sources: [{citation_id: 'cit1', page: 1, quote: 'Reversible processes pass through equilibrium states.', page_char_start: 0, page_char_end: 53, document_id: docId}]}));
        const result = make(question);
        setTimeout(() => {
          const reply = citelyMsg(nextSeq++, msg, result.body, result.sources || [], {error_code: result.error_code ?? null, created_at: iso()});
          messages.push(reply); pushChat({t: 'message', message: reply});
        }, opts.answerMs ?? 150);
      }
      if (opts.postReplyMs) await new Promise(r => setTimeout(r, opts.postReplyMs));
      return answer(201, msg);
    }
    if ((m = new RegExp(`^${chatPath}/messages/([^/]+)/reactions/([^/]+)$`).exec(path)) && (method === 'PUT' || method === 'DELETE')) {   // #72
      if (!speaks) return notFound();
      const msg = messages.find(x => x.id === m![1]); if (!msg) return notFound();
      if (!['thumbs_up', 'heart', 'party', 'joy', 'fire', 'clap'].includes(m[2])) return answer(422, {detail: 'That reaction is not available.'});
      const rest = (msg.reactions || []).filter(r => !(r.emoji === m![2] && r.user_id === ME.id));
      msg.reactions = method === 'PUT' ? [...rest, {emoji: m[2], user_id: ME.id}] : rest;
      pushChat({t: 'reactions', message_id: msg.id, reactions: msg.reactions});
      return answer(200, {message_id: msg.id, reactions: msg.reactions});
    }
    if ((m = new RegExp(`^${chatPath}/messages/([^/]+)/retry$`).exec(path)) && method === 'POST') {
      if (!speaks) return notFound();
      const q = messages.find(x => x.id === m![1]); if (!q) return notFound();
      const idx = messages.findIndex(x => x.reply_to === q.id && x.error_code);
      const retryMake: (q: string) => Answer = opts.answer || (() => ({body: 'Retried: it works [1].', sources: []}));
      const result = retryMake(q.body);
      const reply = citelyMsg(idx >= 0 ? messages[idx].seq : nextSeq++, q, result.body, result.sources || [], {id: idx >= 0 ? messages[idx].id : 'c' + nextSeq, error_code: result.error_code ?? null});
      if (idx >= 0) messages[idx] = reply; else messages.push(reply);
      pushChat({t: 'message', message: reply});
      return answer(200, {reply});
    }
    if (path === `${base}/documents/${docId}/live-ticket` && method === 'POST') {
      if (ticketFails > 0) { ticketFails--; return answer(503, {detail: 'Live updates unavailable'}); }
      const ticket = (opts.ticketPrefix ?? 'tk-') + (++ticketN); tickets.add(ticket);
      return answer(200, {ticket, expires_in: 30});
    }
    if (path === `${base}/documents/${docId}/notes` && method === 'GET') { if (!speaks) return notFound(); return answer(200, {notes}); }
    if (path === `${base}/documents/${docId}/notes/mine` && method === 'PUT') {
      if (!speaks) return notFound();
      const own = notes.find(n => n.author_id === ME.id);
      const have = own ? own.revision : 0;
      if (body.expected_revision !== have) return answer(409, {code: 'revision_conflict', note: own || null});
      if (typeof body.content !== 'string' || body.content.length > 20000) return answer(422, {detail: 'Too long.'});
      const note = own ? Object.assign(own, {revision: have + 1, content: body.content, updated_at: iso()}) : {id: 'n-me', document_id: docId, author_id: ME.id, author_name: who[ME.id], revision: 1, content: body.content, updated_at: iso()};
      if (!own) notes.push(note);
      return answer(200, note);
    }
    if ((m = new RegExp(`^${base}/documents/${docId}/notes/([^/]+)/revisions$`).exec(path)) && method === 'GET') {
      if (!speaks) return notFound();
      const n = notes.find(x => x.id === m![1]); if (!n) return notFound();
      return answer(200, {revisions: Array.from({length: n.revision}, (_, i) => ({...n, revision: i + 1, content: i + 1 === n.revision ? n.content : 'Earlier text ' + (i + 1)}))});
    }
    if ((m = new RegExp(`^${base}/documents/${docId}/notes/([^/]+)$`).exec(path)) && method === 'DELETE') {
      if (role !== 'owner') return notFound();
      const i = notes.findIndex(x => x.id === m![1]); if (i < 0) return notFound();
      const [gone] = notes.splice(i, 1); pushChat({t: 'note_deleted', id: gone.id});
      return answer(200, {deleted: true});
    }
    if (path === `${base}/documents/${docId}/highlights` && method === 'GET') return answer(200, {highlights});
    if (path === `${base}/documents/${docId}/highlights` && method === 'POST') {
      const prior = hlIds.get(body.client_id); if (prior) return answer(200, prior);
      const p = pages.find(x => x.page === body.page_number);
      if (!p || p.extraction_version !== body.extraction_version) return answer(409, {detail: 'The document extraction changed. Reload the page before highlighting.'});
      // Like the server: a cell or slide highlight carries its anchor and no offsets; a text highlight carries offsets and no anchor.
      if (body.anchor) { const at = body.anchor.format === 'xlsx' ? body.anchor.sheet_index : body.anchor.slide_index; if (body.page_number !== at + 1 || body.page_char_start != null) return answer(422, {detail: 'page_number must be the anchor\'s sheet or slide position + 1'}); }
      else if (p.text.slice(body.page_char_start, body.page_char_end) !== body.quote) return answer(422, {detail: 'Highlight range and quote must match the exact page text (UTF-16 offsets).'});
      const h = {id: 'h' + nextHighlight++, document_id: docId, author_id: ME.id, author_name: who[ME.id], created_at: iso(), page_number: body.page_number, quote: body.quote,
        ...(body.anchor ? {anchor: body.anchor} : {page_char_start: body.page_char_start, page_char_end: body.page_char_end}), extraction_version: body.extraction_version};
      highlights.push(h); hlIds.set(body.client_id, h); push({t: 'highlight', highlight: h});
      return answer(201, h);
    }
    if ((m = new RegExp(`^${base}/highlights/([^/]+)$`).exec(path)) && method === 'DELETE') {
      const i = highlights.findIndex(x => x.id === m![1]); if (i < 0) return notFound();
      if (highlights[i].author_id !== ME.id && role !== 'owner') return notFound();
      highlights.splice(i, 1); push({t: 'highlight_deleted', id: m[1]});
      return answer(200, {deleted: true});
    }
    if (path === `${base}/exports` && method === 'POST') {
      if (role !== 'owner') return notFound();
      const prior = exportsList.find(e => e.client_id === body.client_id); if (prior) return answer(202, prior);
      const e = {id: 'ex' + (++exportN), client_id: body.client_id, org_id: org, org_name: 'Study Group', status: 'queued', created_at: Date.now() / 1000, error: null, expires_at: null};
      exportsList.push(e); return answer(202, e);
    }
    if (path === '/exports' && method === 'GET') return answer(200, {exports: exportsList.map(({client_id, ...e}) => e)});
    if ((m = /^\/exports\/([^/]+)\/download$/.exec(path)) && method === 'GET') {
      const e = exportsList.find(x => x.id === m![1]); if (!e || e.status !== 'ready') return notFound();
      return route.fulfill({status: 200, body: 'PK-zip-bytes', headers: {'content-type': 'application/zip'}});
    }
    if (path === `${base}/keep` && method === 'POST') { if (role !== 'owner') return notFound(); return answer(200, {kept: true}); }
    return route.fallback();
  });

  await page.routeWebSocket(/\/ws\/orgs$/, ws => {
    connections++; socketUrls.push(ws.url());
    let authed = false;
    const send = (f: any) => { try { ws.send(JSON.stringify(f)); } catch {} };
    const entry = {send: (f: any) => { if (authed) send(f); }, close: (code: number) => { try { ws.close({code, reason: 'test'}); } catch {} }};
    ws.onMessage(data => {
      let frame: any; try { frame = JSON.parse(String(data)); } catch { return ws.close({code: 4403}); }
      frames.push(frame);
      if (!authed) {
        if (frame.t !== 'auth' || !tickets.delete(frame.ticket)) return ws.close({code: 4401});
        if (hooks.refuseUpgrade > 0) { hooks.refuseUpgrade--; return ws.close({code: 4403}); }
        authed = true; sockets.push(entry);
        const hello = () => {
          const members = [ME.id, 'u-asha', 'u-priya', 'u-arjun'].map(id => ({id, name: who[id], avatar: opts.avatars?.[id] ?? null}));
          send({t: 'hello', you: {id: ME.id, name: who[ME.id], role}, members, presence: [{id: ME.id}, {id: 'u-asha'}],
            ...(speaks ? {head: messages.at(-1)?.seq ?? 0, limits: {message_chars: 4000, typing_ms: 5000}} : {})});
          if (hooks.closeAfterHello) { const code = hooks.closeAfterHello; hooks.closeAfterHello = 0; setTimeout(() => entry.close(code), 50); }
        };
        if (hooks.helloDelayMs) setTimeout(hello, hooks.helloDelayMs); else hello();
      }
    });
    ws.onClose(() => { const i = sockets.indexOf(entry); if (i >= 0) sockets.splice(i, 1); });
  });

  return {
    calls, frames, socketUrls, messages, notes, highlights, exports: exportsList, hooks,
    push: (frame: any) => push(frame), pushMessage: (m: Msg) => { messages.push(m); pushChat({t: 'message', message: m}); },
    addMessageQuietly: (m: Msg) => { messages.push(m); },   // committed but not announced (the gap between the history read and the subscription)
    closeAll: (code: number) => { for (const s of [...sockets]) s.close(code); },
    connections: () => connections, open: () => sockets.length,
    on: (method: string, suffix: string) => calls.filter(c => c.method === method && c.path.endsWith(suffix)),
  };
}
