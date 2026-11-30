import {Page} from '@playwright/test';

/** The server side of personal organizations (Story A; docs/EPIC3-ORG-STORY-A-DESIGN.md, section 10), in the browser.
 *  Register it AFTER mockApi (the later route wins); every other path falls through to mockApi. Like the server, it is stateful:
 *  the actions map and its lock reasons come from the caller's role, a route the caller may not use answers 404, refusals carry
 *  `code`, and documents of an organization are listed, opened, uploaded and deleted with X-Citely-Workspace naming it. */

export const ME = {id: 'u1', email: 'test@example.com'};
export type Role = 'owner' | 'editor' | 'reader';
export type MockOrg = {
  id: string; name: string; state?: string;
  /** What the server keeps: {kind:'mono',color} or {kind:'icon',set,name,color} or {kind:'photo',v}. Default: initials on colour 0. */
  icon?: any;
  members: {id: string; email: string; name?: string | null; role: Role; joined_at?: string}[];
  invitations?: {id: string; email: string; role: 'editor' | 'reader'; created_at?: string; expires_at?: string}[];
  docs?: {id: string; filename: string; pages?: number; ingested_at?: string; uploaded_by: {id: string | null; email: string | null; name?: string | null; former: boolean}; last_viewed_at?: string | null; last_viewer?: string | null; last_viewer_name?: string | null}[];
  limit?: number; docLimit?: number; logo?: Buffer; logoCount?: number;
  /** The server's inactivity warning in the library payload (every member sees it; only the owner has the controls). */
  inactivity?: {deadline: string};
};
export type InvitationForMe = {id: string; org_name: string; invited_by: string | null; invited_by_name?: string | null; role: 'editor' | 'reader'; expires_at: string;
  /** What Accept answers: the code of a refusal (status as the server maps it), or join this organization (default: a new one). */
  outcome?: string; joins?: MockOrg};
export type Failure = {status: number; code?: string; detail: string; times?: number};
export type OrgMockOptions = {
  orgs?: MockOrg[];
  /** Quick notes already posted (P8), in the server's shape plus `to` for the audience check. */
  quickNotes?: any[];
  /** Both question windows have no limit (used_percent null). */
  unlimitedQuestions?: boolean;
  invitations?: InvitationForMe[];
  /** "METHOD /path" -> answered instead (`times` leading calls, default every call). */
  fail?: Record<string, Failure>;
  /** "METHOD /path" -> wait first (so the page can be looked at while it is sending). */
  delayMs?: Record<string, number>;
  /** Organization upload jobs answer 'running' this many times before they succeed. */
  jobRunningPolls?: number;
  jobFails?: number;
  samples?: {id: string; filename: string}[];
};

const STATUS: Record<string, number> = {name_invalid: 422, email_invalid: 422, not_approved: 403, already_owner: 409, already_member: 409, already_invited: 409,
  org_full: 409, last_owner: 409, not_found: 404, too_many: 429, used: 409, revoked: 409, expired: 410, wrong_email: 403, email_unverified: 403,
  not_allowed: 403, unlock_limit: 403};
const REASONS = {ask: 'Asking comes with the shared workspace.', upload: 'Only editors and the owner can upload.', delete_reader: 'Only the owner can delete files.',
  delete_editor: 'You can delete only the files you uploaded.', organize: 'Only editors and the owner can arrange files.', owner: 'Only the owner can do this.',
  activity: 'Only the owner can see this.'};
// A 1 x 1 PNG: what the mock serves as a logo.
export const LOGO_PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');
const inDays = (d: number) => new Date(Date.now() + d * 86400_000).toISOString();
const ok = (allowed: boolean, reason: string | null = null) => ({allowed, reason});

export function actionsFor(role: Role) {
  const owner = role === 'owner', editor = role === 'editor';
  return {
    list_documents: ok(true), upload: ok(owner || editor, owner || editor ? null : REASONS.upload),
    delete_document: owner ? ok(true) : editor ? ok(true, REASONS.delete_editor) : ok(false, REASONS.delete_reader),
    organize: ok(owner || editor, owner || editor ? null : REASONS.organize),
    manage_members: ok(owner, owner ? null : REASONS.owner), manage_workspace: ok(owner, owner ? null : REASONS.owner),
    view_activity: ok(owner, owner ? null : REASONS.activity), ask: ok(false, REASONS.ask), leave_organization: ok(true),
    chat_read: ok(owner || editor, owner || editor ? null : 'Only editors and the owner can use the group chat.'), chat_post: ok(owner || editor, owner || editor ? null : 'Only editors and the owner can use the group chat.'),
    export: ok(owner, owner ? null : REASONS.owner),
  };
}
/** A suspended organization is closed to everything but leaving it (the server's rule). */
export const suspendedActions = (role: Role) => Object.fromEntries(Object.entries(actionsFor(role)).map(([k, v]) => [k, k === 'leave_organization' ? v : ok(false, 'This organization is suspended.')]));

export const doc = (id: string, filename: string, by: {id: string | null; email: string | null; name?: string | null}, extra: object = {}) =>
  ({id, filename, pages: 3, ingested_at: '2026-11-12T10:00:00Z', uploaded_by: {...by, former: !by.id}, last_viewed_at: null, last_viewer: null, ...extra});

/** A ready-made organization: the caller (ME) in `role`, the owner and two more people, three files. */
export function studyGroup(role: Role = 'owner', over: Partial<MockOrg> = {}): MockOrg {
  const owner = role === 'owner' ? ME : {id: 'u-asha', email: 'asha.rao@example.com', name: 'Asha Rao'};
  const members: MockOrg['members'] = [{...owner, role: 'owner', joined_at: '2026-11-12T10:00:00Z'},
    {id: 'u-priya', email: 'priya.shah@example.com', name: 'Priya Shah', role: 'editor', joined_at: '2026-11-12T11:00:00Z'},
    {id: 'u-arjun', email: 'arjun@example.com', role: 'reader', joined_at: '2026-11-18T11:00:00Z'}];
  if (role !== 'owner') members.push({...ME, role, joined_at: '2026-11-20T11:00:00Z'});
  return {id: 'org-sg', name: 'Study Group', members,
    invitations: role === 'owner' ? [{id: 'inv-sam', email: 'sam@example.com', role: 'editor', created_at: '2026-11-22T10:00:00Z', expires_at: inDays(6)}] : [],
    docs: [doc('od1', 'Chapter 4 - Thermodynamics.pdf', {id: 'u-priya', email: 'priya.shah@example.com', name: 'Priya Shah'}, {last_viewed_at: new Date(Date.now() - 2 * 3600_000).toISOString(), last_viewer: 'arjun@example.com'}),
      doc('od2', 'Lab report draft v3.docx', {id: ME.id, email: ME.email}),
      doc('od3', 'Old notes.pdf', {id: null, email: null})],
    ...over};
}

export async function orgApi(page: Page, opts: OrgMockOptions = {}) {
  const orgs: MockOrg[] = (opts.orgs || []).map(o => ({state: 'active', invitations: [], docs: [], limit: 6, docLimit: 10, ...o}));
  let invitations: InvitationForMe[] = [...(opts.invitations || [])];
  /** Every organization request the page made, in order. */
  const calls: {method: string; path: string; body: any; workspace?: string; contentType?: string}[] = [];
  const counts = new Map<string, number>();
  const catalogs = new Map<string, {
    folders: {id: string; name: string}[];
    collections: {id: string; name: string; documentIds: string[]}[];
    placements: Map<string, string | null>;
    categories: Map<string, string>;
  }>();
  const jobs = new Map<string, {org: string; filename: string; polls: number; doc: string}>();
  const roleIn = (o: MockOrg) => o.members.find(m => m.id === ME.id)?.role;
  const mine = (id: string) => orgs.find(o => o.id === id && o.state !== 'closed' && roleIn(o));
  const seats = (o: MockOrg) => ({members: o.members.length, invitations: o.invitations!.length, used: o.members.length + o.invitations!.length, limit: o.limit!});
  let nextId = 1, jobFails = opts.jobFails ?? 0;

  await page.route(/127\.0\.0\.1:8000/, async route => {
    const req = route.request(), url = new URL(req.url()), path = decodeURIComponent(url.pathname), method = req.method();
    const ws = req.headers()['x-citely-workspace'];
    const wsOrg = ws ? orgs.find(o => o.id === ws) : undefined;
    const isOrgRoute = path === '/me/workspaces' || path === '/me/name' || path === '/me/invitations' || path === '/orgs' || path.startsWith('/orgs/') || path.startsWith('/invitations/') || /^\/me\/invitations\/[^/]+\/logo$/.test(path);
    const isOrgJob = path.startsWith('/ingest/jobs/') && jobs.has(path.slice('/ingest/jobs/'.length));
    if (!isOrgRoute && !wsOrg && !isOrgJob) return route.fallback();
    let body: any; try { body = req.postDataJSON(); } catch { body = undefined; }
    calls.push({method, path, body, workspace: ws, contentType: req.headers()['content-type']});
    const key = `${method} ${path}`;
    const delay = opts.delayMs?.[key]; if (delay) await new Promise(r => setTimeout(r, delay));
    const n = (counts.get(key) || 0) + 1; counts.set(key, n);
    const failure = opts.fail?.[key];
    const answer = (status: number, json: any) => route.fulfill({status, json}).catch(() => {});
    if (failure && n <= (failure.times ?? Infinity)) return answer(failure.status, {detail: failure.detail, ...(failure.code ? {code: failure.code} : {})});
    const refuse = (code: string, detail: string) => answer(STATUS[code] || 400, {detail, code});
    const notFound = () => answer(404, {detail: 'Not found'});
    let m: RegExpExecArray | null;

    // ---- the documents of an organization (header-scoped, like the server) ----
    if (wsOrg && !isOrgJob) {
      if (!roleIn(wsOrg) || wsOrg.state === 'closed' || wsOrg.state === 'suspended') return answer(404, {detail: 'Workspace not available.'});
      const role = roleIn(wsOrg)!;
      if (!catalogs.has(wsOrg.id)) catalogs.set(wsOrg.id, {folders: [], collections: [], placements: new Map(), categories: new Map()});
      const catalog = catalogs.get(wsOrg.id)!;
      if (path === '/catalog' && method === 'GET') {
        const docs = wsOrg.docs!.map(d => ({
          id: d.id, name: d.filename, pages: d.pages, status: 'Ready', ingestedAt: d.ingested_at, folder: catalog.placements.get(d.id) ?? null,
          ...(catalog.categories.has(d.id) ? {category: catalog.categories.get(d.id), categorySource: 'user'} : {})
        }));
        return answer(200, {mode: 'server', catalog: {orgs: [{id: 'personal', spaces: [{id: 'org', name: 'My workspace',
          docs, folders: catalog.folders, collections: catalog.collections}]}]}});
      }
      if (path.startsWith('/catalog/') || /^\/documents\/[^/]+\/category$/.test(path)) {
        if (role === 'reader') return notFound();
        const docIds: string[] = body?.document_ids || [];
        if (docIds.some(id => !wsOrg.docs!.some(d => d.id === id))) return notFound();
        if (path === '/catalog/folders' && method === 'POST') {
          catalog.folders.push({id: body.id, name: body.name});
          docIds.forEach(id => catalog.placements.set(id, body.id));
        } else if ((m = /^\/catalog\/folders\/([^/]+)$/.exec(path)) && method === 'DELETE') {
          const id = m[1];
          catalog.folders = catalog.folders.filter(f => f.id !== id);
          for (const [doc, folder] of catalog.placements) if (folder === id) catalog.placements.set(doc, null);
        } else if (path === '/catalog/placements' && method === 'PUT') {
          docIds.forEach(id => catalog.placements.set(id, body.folder_id));
        } else if (path === '/catalog/collections' && method === 'POST') {
          catalog.collections.push({id: body.id, name: body.name, documentIds: docIds});
        } else if ((m = /^\/catalog\/collections\/([^/]+)(\/documents)?$/.exec(path))) {
          const c = catalog.collections.find(c => c.id === m![1]);
          if (!c) return notFound();
          if (method === 'DELETE') catalog.collections = catalog.collections.filter(item => item !== c);
          if (method === 'PUT') {
            if (body.name !== undefined) c.name = body.name;
            if (body.document_ids !== undefined) c.documentIds = docIds;
          }
          if (method === 'POST' && m[2]) c.documentIds = [...new Set([...c.documentIds, ...docIds])];
        } else if ((m = /^\/documents\/([^/]+)\/category$/.exec(path)) && method === 'PATCH') {
          if (!wsOrg.docs!.some(d => d.id === m![1])) return notFound();
          catalog.categories.set(m[1], body.label);
        } else return notFound();
        return answer(200, {ok: true, deleted: true});
      }
      if (path === '/documents' && method === 'GET') return answer(200, wsOrg.docs!.map(d => ({id: d.id, filename: d.filename, pages: d.pages, ingested_at: d.ingested_at})));
      if ((m = /^\/documents\/([^/]+)$/.exec(path)) && method === 'DELETE') {
        const d = wsOrg.docs!.find(x => x.id === m![1]);
        if (!d || role === 'reader' || (role === 'editor' && d.uploaded_by.id !== ME.id)) return notFound();
        wsOrg.docs = wsOrg.docs!.filter(x => x !== d); return answer(200, {deleted: true});
      }
      if ((m = /^\/documents\/([^/]+)\/pages$/.exec(path))) {
        const d = wsOrg.docs!.find(x => x.id === m![1]); if (!d) return notFound();
        if (url.searchParams.get('preview') !== 'true') { d.last_viewed_at = new Date().toISOString(); d.last_viewer = ME.email; }
        return answer(200, [{page: 1, text: `Page text of ${d.filename}.`, extraction_version: 'v1'}]);
      }
      if (/^\/documents\/[^/]+\/(?:file|original)$/.test(path)) return notFound();
      if (path === '/workspace/allowance') return answer(200, {workspace: {id: wsOrg.id, name: wsOrg.name, kind: 'org'}, plan: {id: 'organization', name: 'Organization'},
        scope: 'member', questions: opts.unlimitedQuestions ? {day: {used_percent: null}, week: {used_percent: null}} : {day: {used_percent: 100}, week: {used_percent: 50}},
        organization: {members: 5, questions: opts.unlimitedQuestions ? {day: {used_percent: null}, week: {used_percent: null}} : {day: {used_percent: 20}, week: {used_percent: 10}}},
        documents: {used: wsOrg.docs!.length, limit: wsOrg.docLimit}, pages: {used: 9, limit: 300}, storage: {used_mb: 4, limit_mb: 100},
        questions_per_document: {limit: 10}, members: {used: wsOrg.members.length, limit: wsOrg.limit}, upgrade: {payments: false, interest_form: true}});
      const sample = opts.samples?.find(item => path === '/samples/' + item.id + '/use');
      if ((path === '/ingest/async' || sample) && method === 'POST') {
        if (role === 'reader') return notFound();
        if (wsOrg.docs!.length >= wsOrg.docLimit!) return route.fulfill({status: 429, contentType: 'application/json', headers: {'X-Citely-Limit': 'documents', 'Access-Control-Expose-Headers': 'X-Citely-Limit'},
          body: JSON.stringify({detail: 'This workspace holds 10 documents.', limit_key: 'documents'})});
        const form = req.postData() || '', filename = sample?.filename || /filename="([^"]*)"/.exec(form)?.[1] || 'upload';
        const id = 'ojob-' + nextId++; jobs.set(id, {org: wsOrg.id, filename, polls: 0, doc: 'odoc-' + id});
        return answer(202, {job_id: id, status: 'queued', filename, created_at: 0, updated_at: 0});
      }
      // Asking and the private chat do not exist in an organization (Story A): the server answers 404.
      return notFound();
    }
    if (isOrgJob) {
      const id = path.slice('/ingest/jobs/'.length), job = jobs.get(id)!, o = orgs.find(x => x.id === job.org)!;
      if (!job.polls && jobFails > 0) {
        jobFails--;
        return answer(200, {job_id: id, status: 'failed', filename: job.filename, error: 'Processing failed.'});
      }
      if (++job.polls <= (opts.jobRunningPolls ?? 1)) return answer(200, {job_id: id, status: 'running', filename: job.filename, created_at: 0, updated_at: 0});
      if (!o.docs!.some(d => d.id === job.doc)) o.docs!.unshift(doc(job.doc, job.filename, ME, {ingested_at: new Date().toISOString()}));
      return answer(200, {job_id: id, status: 'succeeded', filename: job.filename, result: {document_id: job.doc, pages: 1}, created_at: 0, updated_at: 0});
    }

    // The name itself is kept by mockApi (one copy); this mock only records the call, delays or refuses it first.
    if (path === '/me/name') {
      // The server keeps one name per account, so every place this person appears follows it.
      const saved = String(body?.name ?? '').trim() || null;
      for (const o of orgs) {
        o.members.forEach(m => { if (m.id === ME.id) m.name = saved; });
        o.docs!.forEach(d => { if (d.uploaded_by.id === ME.id) d.uploaded_by.name = saved; });
      }
      return route.fallback();
    }
    // ---- the caller's own account ----
    if (path === '/me/workspaces' && method === 'GET') {
      return answer(200, {workspaces: [{id: ME.id, name: 'Personal', kind: 'personal', role: 'owner', state: 'active', actions: {...actionsFor('owner'), manage_members: ok(true), ask: ok(true)}},
        ...orgs.filter(o => o.state !== 'closed' && roleIn(o)).sort((a, b) => Number(roleIn(b) === 'owner') - Number(roleIn(a) === 'owner'))
          .map(o => ({id: o.id, name: o.name, kind: 'org', role: roleIn(o), state: o.state, icon: o.icon ?? {kind: 'mono', color: 0}, actions: o.state === 'suspended' ? suspendedActions(roleIn(o)!) : actionsFor(roleIn(o)!)}))],
        invitations: invitations.map(({outcome, joins, ...i}) => i)});
    }
    if ((m = /^\/me\/invitations\/([^/]+)\/logo$/.exec(path)) && method === 'GET') return invitations.some(i => i.id === m![1]) ? route.fulfill({status: 200, contentType: 'image/png', body: LOGO_PNG}).catch(() => {}) : notFound();
    if (path === '/me/invitations' && method === 'GET') return answer(200, {invitations: invitations.map(({outcome, joins, ...i}) => i)});
    if (path === '/orgs' && method === 'POST') {
      const name = String(body?.name ?? '').trim();
      if (!name || name.length > 40) return refuse('name_invalid', 'The name must be 1 to 40 characters of plain text.');
      if (orgs.some(o => o.state !== 'closed' && roleIn(o) === 'owner')) return refuse('already_owner', 'You already own an organization.');
      const o: MockOrg = {id: 'org-new-' + nextId++, name, state: 'active', members: [{...ME, role: 'owner', joined_at: new Date().toISOString()}], invitations: [], docs: [], limit: 6, docLimit: 10};
      orgs.push(o); return answer(201, {id: o.id, name});
    }
    if (path === '/invitations/accept' && method === 'POST') {
      const inv = invitations.find(i => i.id === body?.id); if (!inv) return refuse('not_found', 'Not found');
      if (inv.outcome) return refuse(inv.outcome, 'Refused: ' + inv.outcome);
      const o: MockOrg = {state: 'active', invitations: [], docs: [], limit: 6, docLimit: 10,
        ...(inv.joins || {id: 'org-joined', name: inv.org_name, members: [{id: 'u-owner', email: inv.invited_by || 'owner@example.com', role: 'owner'}]})};
      o.members = [...o.members, {...ME, role: inv.role, joined_at: new Date().toISOString()}];
      orgs.push(o); invitations = invitations.filter(i => i !== inv);
      return answer(200, {org_id: o.id});
    }
    if (path === '/invitations/decline' && method === 'POST') {
      const had = invitations.some(i => i.id === body?.id); invitations = invitations.filter(i => i.id !== body?.id);
      return answer(200, {declined: had});
    }

    // ---- routes that name an organization: 404 for anyone who may not use them ----
    if (!(m = /^\/orgs\/([^/]+)(\/.*)?$/.exec(path))) return notFound();
    const o = mine(m[1]), rest = m[2] || '';
    if (!o) return notFound();
    const role = roleIn(o)!, owner = role === 'owner';
    if (o.state === 'suspended' && !(rest === '/leave' && method === 'POST')) return notFound();
    if (rest === '' && method === 'PATCH') {
      if (!owner) return notFound();
      const name = String(body?.name ?? '').trim();
      if (!name || name.length > 40) return refuse('name_invalid', 'The name must be 1 to 40 characters of plain text.');
      o.name = name; return answer(200, {name});
    }
    if (rest === '' && method === 'DELETE') {
      if (!owner) return notFound();
      if (body?.confirm !== o.name) return answer(400, {detail: "Type the organization's name exactly to confirm.", code: 'confirm'});
      o.state = 'closed'; o.invitations = []; return answer(200, {deleted: true});
    }
    if (rest === '/leave' && method === 'POST') {
      if (owner) return refuse('last_owner', 'The owner cannot leave. Delete the organization instead.');
      o.members = o.members.filter(x => x.id !== ME.id); return answer(200, {left: true});
    }
    if (rest === '/icon' && method === 'PUT') {
      if (!owner) return notFound();
      const ok = body?.kind === 'mono' ? Number.isInteger(body.color) && body.color >= 0 && body.color < 8
        : body?.kind === 'icon' && typeof body.set === 'string' && typeof body.name === 'string' && Number.isInteger(body.color) && body.color >= 0 && body.color < 8;
      if (!ok) return answer(422, {detail: 'That is not an icon the picker offers.', code: 'icon_invalid'});
      o.icon = body; return answer(200, {icon: body});
    }
    if (rest === '/icon/logo' && method === 'POST') {
      if (!owner) return notFound();
      const bytes = req.postDataBuffer() ?? Buffer.alloc(0), type = req.headers()['content-type'];
      if (!['image/png', 'image/jpeg', 'image/webp'].includes(type)) return answer(415, {detail: 'Use a PNG, JPEG or WebP image.'});
      if (bytes.length > 1024 * 1024) return answer(413, {detail: 'The logo can be up to 1 MB.'});
      if (bytes.subarray(0, 4).toString('hex') !== '89504e47') return answer(422, {detail: 'That is not a usable image.'});
      o.icon = {kind: 'photo', v: 'a'.repeat(15) + String((o.logoCount = (o.logoCount || 0) + 1) % 10)}; o.logo = bytes;
      return answer(200, {icon: o.icon});
    }
    if (rest === '/icon/logo' && method === 'DELETE') {
      if (!owner) return notFound();
      o.icon = {kind: 'mono', color: 0}; o.logo = undefined; return answer(200, {icon: o.icon});
    }
    if (rest === '/icon/logo' && method === 'GET') {
      return o.icon?.kind === 'photo' ? route.fulfill({status: 200, contentType: 'image/png', body: o.logo ?? LOGO_PNG}).catch(() => {}) : notFound();
    }
    // Quick notes (P8): the server's contract. Only recipients, the author and the owner are answered a note.
    const quick: any[] = ((o as any).quick ||= (opts.quickNotes || []).map(n => ({reactions: [], audience: 'everyone', to: [], ...n})));
    const view = (n: any) => ({id: n.id, author: n.author, text: n.text, audience: n.audience, created_at: n.created_at, expires_at: n.expires_at, reactions: n.reactions,
      ...(n.audience === 'chosen' && (n.author.id === ME.id || owner) ? {recipients: n.to} : {})});
    const sees = (n: any) => Date.parse(n.expires_at) > Date.now() && (owner || n.author.id === ME.id || n.audience === 'everyone' || n.to.includes(ME.id));
    if (rest === '/quick-notes' && method === 'GET') return answer(200, {notes: quick.filter(sees).map(view)});
    if (rest === '/quick-notes/mine' && method === 'PUT') {
      let note = quick.find(n => n.author.id === ME.id && n.client_id === body.client_id);
      if (!note) {
        for (let i = quick.length - 1; i >= 0; i--) if (quick[i].author.id === ME.id) quick.splice(i, 1);
        note = {id: 'qn-' + (quick.length + 1) + '-' + Date.now(), client_id: body.client_id, author: {id: ME.id, name: o.members.find(x => x.id === ME.id)?.name ?? null}, text: body.text, audience: body.audience,
          to: body.recipients || [], created_at: new Date().toISOString(), expires_at: new Date(Date.now() + 86400_000).toISOString(), reactions: []};
        quick.unshift(note);
      }
      return answer(200, {note: view(note)});
    }
    let q: RegExpExecArray | null;
    if ((q = /^\/quick-notes\/([^/]+)$/.exec(rest)) && method === 'DELETE') {
      const i = quick.findIndex(n => n.id === q![1] && (owner || n.author.id === ME.id));
      if (i < 0) return notFound();
      quick.splice(i, 1); return answer(200, {deleted: true});
    }
    if ((q = /^\/quick-notes\/([^/]+)\/reactions\/([a-z_]+)$/.exec(rest))) {
      const n = quick.find(n => n.id === q![1] && sees(n)); if (!n) return notFound();
      let r = n.reactions.find((x: any) => x.emoji === q![2]);
      if (method === 'PUT') { if (!r) n.reactions.push(r = {emoji: q[2], count: 0, mine: false}); if (!r.mine) { r.mine = true; r.count++; } }
      else if (r?.mine) { r.mine = false; if (!--r.count) n.reactions = n.reactions.filter((x: any) => x !== r); }
      return answer(200, {reactions: n.reactions});
    }
    if (rest === '/library' && method === 'GET') {
      return answer(200, {documents: o.docs!.map(({last_viewed_at, last_viewer, last_viewer_name, ...d}) => owner ? {...d, last_viewed_at, last_viewer, last_viewer_name: last_viewer_name ?? null} : d),
        ...(o.inactivity ? {inactivity: {deadline: o.inactivity.deadline, controls: owner}} : {})});
    }
    if (rest === '/members' && method === 'GET') {
      const members = o.members.map(x => ({id: x.id, ...(owner ? {email: x.email} : {}), name: x.name ?? null, role: x.role, joined_at: x.joined_at || '2026-11-12T10:00:00Z'}));
      return answer(200, owner ? {members, invitations: o.invitations, seats: seats(o)} : {members});
    }
    if (!owner) return notFound();
    if ((m = /^\/members\/([^/]+)$/.exec(rest))) {
      const who = o.members.find(x => x.id === m![1]);
      if (!who || who.role === 'owner') return notFound();
      if (method === 'PATCH') { who.role = body.role; return answer(200, {role: body.role}); }
      if (method === 'DELETE') { o.members = o.members.filter(x => x !== who); return answer(200, {removed: true}); }
    }
    if (rest === '/invitations' && method === 'GET') return answer(200, {invitations: o.invitations});
    if (rest === '/invitations' && method === 'POST') {
      const email = String(body?.email || '').trim().toLowerCase();
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return refuse('email_invalid', 'Enter a valid email address.');
      if (o.members.some(x => x.email === email)) return refuse('already_member', 'That person is already in this organization.');
      if (o.invitations!.some(x => x.email === email)) return refuse('already_invited', 'That address already has an invitation.');
      if (seats(o).used >= o.limit!) return refuse('org_full', 'All places in this organization are in use.');
      const inv = {id: 'inv-' + nextId++, email, role: body.role, created_at: new Date().toISOString(), expires_at: inDays(7)};
      o.invitations!.push(inv); return answer(201, {...inv, emailed: true});
    }
    if ((m = /^\/invitations\/([^/]+)\/resend$/.exec(rest)) && method === 'POST') {
      return o.invitations!.some(x => x.id === m![1]) ? answer(200, {resent: true, emailed: true}) : notFound();
    }
    if ((m = /^\/invitations\/([^/]+)$/.exec(rest)) && method === 'DELETE') {
      if (!o.invitations!.some(x => x.id === m![1])) return notFound();
      o.invitations = o.invitations!.filter(x => x.id !== m![1]); return answer(200, {revoked: true});
    }
    return notFound();
  });
  return {orgs, calls, invitations: () => invitations, setInvitations: (list: InvitationForMe[]) => { invitations = list; },
    count: (method: string, path: string) => calls.filter(c => c.method === method && c.path === path).length};
}
