import {Page} from '@playwright/test';

/** A stateful, in-browser mock of the backend for reliability tests.
 *  Records every request, can fail any path once, delay any path, and script
 *  /ready as a sequence of status codes to simulate a restart. */
export type MockOptions = {
  readySequence?: number[];          // status per /health (and /ready) call; last value repeats
  failOnce?: string[];               // path prefixes answering 503 the first time
  delayMs?: Record<string, number>;  // path prefix -> artificial latency
  queryDelayMs?: number;
  queryFailures?: number;            // leading /query(/stream) calls answering 503
  chatSaveFailures?: number;         // leading saves of a conversation record (chat:*) answering 500
  chatConflictOnce?: boolean | 'deleted';   // the first conversation save meets a newer record (another tab added a message), or none ('deleted')
  answer?: string;                  // the text every /query answers with (default 'ANSWER FOR <document>')
  loginFailures?: number;            // leading /auth/login calls answering 503
  logoutStatus?: number;             // /auth/logout response (default 200)
  signupStatus?: number;
  /** What happens to each POST /ingest/async attempt, in order (then success):
   *  'abort' — never reached the server; '503' — answered unavailable;
   *  'lost'  — reached the server (a job exists) but the response was lost. */
  uploadAttempts?: ('abort' | '503' | 'lost')[];
  ingestDelayMs?: number;            // the first POST /ingest/async is slow to answer (the page can be put away meanwhile)
  catalogPutDelayMs?: number;        // slow catalog saves
  catalogPutLostOnce?: boolean;      // the first catalog save is stored, but its response is lost
  usage?: any;                       // /me/usage body (absent = not limited; 'error' = the request fails)
  annotations?: Record<string, any[]>; // GET /conversations/{id}/annotations by conversation id (default none)
  /** GET /samples: the groups offered under "Try a sample" (default none), or 'error'. */
  samples?: {kind: string; items: {id: string; name: string; filename: string; kind: string; bytes: number}[]}[] | 'error';
  queryLimit?: {header: string; message: string};   // every /query answers 429 with this demo limit
  /** Account behaviour: its status, whether sign-in asks for the emailed code,
   *  and a workspace refusing it (403). */
  account?: {status?: 'approved' | 'pending' | 'declined'; codeRequired?: boolean; blocked?: 'pending' | 'declined' | 'suspended' | 'privacy'};
  acceptStatus?: number;
  /** The server's automatic category tag by file name, as /documents and a finished upload report it. */
  categories?: Record<string, string>;
  categoryStates?: Record<string, string>;   // a document's server-side category state (failed, uncategorized, ...)
  /** Each upload job answers 'running' (no result yet) for this many status checks before it succeeds. */
  jobRunningPolls?: number;
  /** Upload jobs for these file names end 'failed' instead of succeeding. */
  jobFailsFor?: string[];
  /** POST /ingest/async answers 429 with this demo limit (X-Citely-Limit). */
  uploadLimit?: {header: string; message: string};
  /** GET /workspace/allowance (story 3.2): the body, or a function of the X-Citely-Workspace header; 'error' answers 500 and
   *  'missing' (the default) answers 404, as an older backend does. */
  allowance?: any;
  allowanceDelayMs?: Record<string, number>;   // slow answer, by X-Citely-Workspace value ('' = no header)
  /** Every /query (and /query/stream) answers this refusal, for its first `times` calls (default every call). */
  queryRefusal?: {status?: number; body: any; headers?: Record<string, string>; times?: number};
  /** How the server says an unforced question was answered (Epic 04 T4.1.6.10); a forced mode is echoed. */
  strategy?: string;
  /** The sources an answer carries. */
  sources?: any[];
  /** /query/stream starts an answer (the partial text), then ends it with this error line. */
  streamRefusal?: {partial: string; line: any};
  /** POST /ingest/async refuses these file names (by name) with this response. */
  uploadRefusals?: Record<string, {status: number; body: any; headers?: Record<string, string>}>;
  /** Which workspace owns each document (a document not named here is personal). Set, the mock behaves like the server:
   *  GET /documents lists only the documents of the workspace the X-Citely-Workspace header names (none = personal), and a
   *  request about one document that names a different workspace than its owner's is a 404. */
  documentOwners?: Record<string, string>;
  /** POST /workspace/upgrade-feedback: 'fail-twice' answers the first two posts with a 500, then saves; 'rate-limited' answers 429,
   *  'rejected' answers 422, and 'slow' saves after 700 ms (so the form can be looked at while it is sending). */
  upgradeFeedback?: 'fail-twice' | 'rate-limited' | 'rejected' | 'slow';
  /** Who GET /me says is signed in (the server's view; default u1, test@example.com, policy accepted). */
  me?: {id?: string; email?: string; acceptedVersion?: string | null};
};

export async function mockApi(page: Page, opts: MockOptions = {}) {
  const tagged = (filename: string) => ({...(opts.categories?.[filename] ? {category_label: opts.categories[filename]} : {}), ...(opts.categoryStates?.[filename] ? {category_state: opts.categoryStates[filename]} : {})});
  const docs: {id: string; filename: string; pages: number; ingested_at: string; category_label?: string; category_state?: string}[] = [
    {id: 'doc1', filename: 'Alpha report.txt', pages: 1, ingested_at: '2026-10-01', ...tagged('Alpha report.txt')},
    {id: 'doc2', filename: 'Beta report.txt', pages: 1, ingested_at: '2026-10-01', ...tagged('Beta report.txt')},
  ];
  // POST /me/presence, in arrival order: {state, browser, tab, seq, first?, timezone?, path?}.
  const presence: any[] = [];
  const account = {status: opts.account?.status || 'approved', trusted: [] as any[], trustedDevice: false, signedOutEverywhere: 0, name: (opts.me as any)?.name ?? null as string | null};
  const signedInAs = (email: string, extra: any = {}) => ({access_token: null, user_id: 'u1', email, privacy_policy_accepted: true, accepted_privacy_policy_version: '1.4', status: account.status, ...extra});
  const challengeOr = (email: string) => opts.account?.codeRequired && account.status === 'approved' && !account.trustedDevice
    ? {access_token: null, user_id: 'u1', email, privacy_policy_accepted: true, accepted_privacy_policy_version: '1.4', status: 'approved', code_required: true, ticket: 'ticket-1', sent_to: email[0] + '••••@' + email.split('@')[1]}
    : signedInAs(email);
  const records = new Map<string, {value: any; revision: number}>([
    ['catalog', {value: {orgs: [{id: 'personal', name: 'Personal', spaces: [{id: 'org', name: 'My workspace', folders: [],
      docs: docs.map(({category_label, category_state, ...d}) => ({...d, name: d.filename, status: 'Ready', folder: null}))}]}]}, revision: 1}],
  ]);
  // Chat turns per conversation, as the server saves them (its only writer): each answer with a conversation_id.
  const turns = new Map<string, {id: string; client_question_id?: string; question: string; answer: string; sources: any[]; created_at: string}[]>();
  const notes = new Map<string, {content: string; revision: number}>([
    ['org:doc1', {content: 'Notes for ALPHA', revision: 1}],
    ['org:doc2', {content: 'Notes for BETA', revision: 1}],
  ]);
  const log: {method: string; path: string; body?: any; t: number; status?: number; auth?: string; workspace?: string}[] = [];
  let allowanceNow: any = opts.allowance, queryRefusals = 0, feedbackPosts = 0;
  const refusal = (r: {status?: number; body: any; headers?: Record<string, string>}) => ({status: r.status ?? 429, contentType: 'application/json',
    headers: {'Access-Control-Expose-Headers': 'X-Citely-Limit, Retry-After', ...(r.body?.limit_key ? {'X-Citely-Limit': r.body.limit_key} : {}), ...(r.headers || {})}, body: JSON.stringify(r.body)});
  const failed = new Set<string>();
  let readyCalls = 0, loginCalls = 0, uploadCalls = 0, queryCalls = 0, chatSaves = 0;
  const jobs = new Map<string, {id: string; filename: string; doc: string; polls?: number}>();   // by client_upload_id
  const ingested: string[] = [];
  const t0 = Date.now();

  await page.route(/(127\.0\.0\.1:8000|rag-api-staging\.)/, async route => {
    const req = route.request(), path = decodeURIComponent(new URL(req.url()).pathname), method = req.method();
    let body: any; try { body = req.postDataJSON(); } catch { body = undefined; }
    log.push({method, path, body, t: Date.now() - t0, auth: req.headers()['authorization'], workspace: req.headers()['x-citely-workspace']});
    const delay = Object.entries(opts.delayMs || {}).find(([p]) => path.startsWith(p))?.[1];
    if (delay) await new Promise(r => setTimeout(r, delay));
    const failPrefix = (opts.failOnce || []).find(p => path.startsWith(p) && !failed.has(p));
    if (failPrefix && method === 'GET') { failed.add(failPrefix); return route.fulfill({status: 503, json: {detail: 'Temporarily unavailable'}}); }

    if (path === '/ingest/async' && method === 'POST') {
      const refused = opts.uploadRefusals?.[/filename="([^"]*)"/.exec(req.postData() || '')?.[1] || ''];
      if (refused) return route.fulfill(refusal(refused));
      if (opts.uploadLimit) return route.fulfill({status: 429, contentType: 'application/json', headers: {'X-Citely-Limit': opts.uploadLimit.header, 'Access-Control-Expose-Headers': 'X-Citely-Limit'}, body: JSON.stringify({detail: opts.uploadLimit.message})});
      const form = req.postData() || '';
      const key = /name="client_upload_id"\r\n\r\n([^\r]*)/.exec(form)?.[1] || 'none-' + uploadCalls;
      const filename = /filename="([^"]*)"/.exec(form)?.[1] || 'upload';
      const outcome = (opts.uploadAttempts || [])[uploadCalls++];
      if (outcome === 'abort') return route.abort('failed');
      if (outcome === '503') return route.fulfill({status: 503, json: {detail: 'Service unavailable'}});
      let job = jobs.get(key);
      if (!job) { job = {id: 'job-' + key, filename, doc: 'up-' + key}; jobs.set(key, job); ingested.push(filename); }
      if (outcome === 'lost') return route.abort('timedout');
      if (opts.ingestDelayMs && uploadCalls === 1) { await new Promise(r => setTimeout(r, opts.ingestDelayMs)); try { return await route.fulfill({status: 202, json: {job_id: job.id, status: 'queued', filename, created_at: 0, updated_at: 0}}); } catch { return; } }   // the page may have left meanwhile
      return route.fulfill({status: 202, json: {job_id: job.id, status: 'queued', filename, created_at: 0, updated_at: 0}});
    }
    if (path === '/samples' && method === 'GET') {
      if (opts.samples === 'error') return route.fulfill({status: 500, json: {detail: 'Samples are unavailable right now.'}});
      return route.fulfill({status: 200, json: {groups: opts.samples || []}});
    }
    const sampleUse = /^\/samples\/([^/]+)\/use$/.exec(path);
    if (sampleUse && method === 'POST') {
      const sample = (Array.isArray(opts.samples) ? opts.samples : []).flatMap(g => g.items).find(i => i.id === sampleUse[1]);
      if (!sample) return route.fulfill({status: 404, json: {detail: 'Sample not found.'}});
      const key = new URL(req.url()).searchParams.get('client_upload_id') || 'sample-' + uploadCalls++;
      let job = jobs.get(key);
      if (!job) { job = {id: 'job-' + key, filename: sample.filename, doc: 'up-' + key}; jobs.set(key, job); ingested.push(sample.filename); }
      return route.fulfill({status: 202, json: {job_id: job.id, status: 'queued', filename: sample.filename, created_at: 0, updated_at: 0}});
    }
    if (path.startsWith('/ingest/jobs/')) {
      const job = [...jobs.values()].find(j => j.id === path.slice('/ingest/jobs/'.length));
      if (!job) return route.fulfill({status: 404, json: {detail: 'Job not found'}});
      if ((job.polls = (job.polls || 0) + 1) <= (opts.jobRunningPolls || 0)) return route.fulfill({status: 200, json: {job_id: job.id, status: 'running', filename: job.filename, created_at: 0, updated_at: 0}});
      if (opts.jobFailsFor?.includes(job.filename)) return route.fulfill({status: 200, json: {job_id: job.id, status: 'failed', filename: job.filename, error: 'No text could be extracted.', created_at: 0, updated_at: 0}});
      if (!docs.some(d => d.id === job.doc)) docs.push({id: job.doc, filename: job.filename, pages: 1, ingested_at: '2026-10-04', ...tagged(job.filename)});
      return route.fulfill({status: 200, json: {job_id: job.id, status: 'succeeded', filename: job.filename, result: {document_id: job.doc, pages: 1, ...tagged(job.filename)}, created_at: 0, updated_at: 0}});
    }
    if (path === '/state/catalog' && method === 'PUT' && opts.catalogPutDelayMs) await new Promise(r => setTimeout(r, opts.catalogPutDelayMs));
    if (path === '/state/catalog' && method === 'PUT' && opts.catalogPutLostOnce && !failed.has('lost-catalog')) {
      failed.add('lost-catalog');
      const rec = records.get('catalog')!;
      if (body.revision === rec.revision) records.set('catalog', {value: body.value, revision: rec.revision + 1});
      return route.abort('timedout');
    }

    let status = 200, data: any = {};

    const headers: Record<string, string> = {'Access-Control-Expose-Headers': 'X-Citely-Account'};
    const seq = opts.readySequence || [200];
    // A cold replica does not answer at all; the platform returns 503 until it does.
    if (path === '/health' || path === '/ready') {
      status = seq[Math.min(readyCalls++, seq.length - 1)];
      log[log.length - 1].status = status;
      data = status === 200 ? {status: 'ok', ready: true, readiness: 'ready'} : {detail: 'Service unavailable'};
    }
    else if (path === '/warmup') data = {status: 'warming'};
    else if (path === '/auth/login') {
      loginCalls++;
      if (loginCalls <= (opts.loginFailures || 0)) { status = 503; data = {detail: 'Service unavailable'}; }
      else data = challengeOr(body?.email);
    }
    else if (path === '/auth/signup') { status = opts.signupStatus || 201; data = status < 300 ? {detail: 'If this address can sign up, a link to finish was sent'} : {detail: 'Service unavailable'}; }
    else if (path === '/auth/reset-password') data = {detail: 'Password reset. Please sign in with your new password.'};
    else if (path === '/auth/email-link/inspect') {
      const t = String(body?.token || '');
      if (t.startsWith('bad')) { status = 400; data = {detail: 'This link is invalid or has expired. Ask for a new one.'}; }
      else data = {purpose: 'signup', email: 'new.person@acme-corp.example'};
    }
    else if (path === '/auth/signup/complete') {
      if (String(body?.token || '').startsWith('bad')) { status = 400; data = {detail: 'This link is invalid or has expired. Ask for a new one.'}; }
      else if (body?.password === 'weak') { status = 400; data = {detail: 'Use at least 12 characters.'}; }
      else data = {detail: 'Account created. Sign in with your email and password.', email: 'new.person@acme-corp.example'};   // no session: nobody is signed in
    }
    else if (path === '/auth/google/callback' || path === '/auth/github/callback')
      data = challengeOr('oauth@example.com');
    else if (path === '/auth/login-code') {
      if (body?.code !== '123456') { status = 400; data = {detail: "That code isn't right. Check the email and try again."}; }
      else { account.trustedDevice = !!body?.trust_browser; data = signedInAs(body?.ticket === 'ticket-oauth' ? 'oauth@example.com' : 'test@example.com'); }
    }
    else if (path === '/auth/login-code/resend') data = {ticket: 'ticket-2', sent_to: 't••••@example.com'};
    else if (path === '/auth/session' && method === 'POST') data = {signed_in: true};
    else if (path === '/auth/logout' && method === 'POST') {
      status = opts.logoutStatus || 200;
      data = status < 300 ? {signed_out: true} : {detail: 'Could not end the server session.'};
    }
    else if (path === '/me/name' && method === 'PATCH') {
      const name = String(body?.name ?? '').trim();
      if (/citely|@|<|>/i.test(name) || name.length > 60) { status = 422; data = {detail: 'The name must be up to 60 characters of plain text, without links, addresses or the word Citely.', code: 'name_invalid'}; }
      else { account.name = name || null; data = {name: account.name}; }
    }
    else if (path === '/me') data = {id: opts.me?.id ?? 'u1', email: opts.me?.email ?? 'test@example.com', name: account.name, status: account.status, is_admin: false,
      privacy_policy_accepted: (opts.me?.acceptedVersion === undefined ? '1.4' : opts.me.acceptedVersion) === '1.4', privacy_policy_version: '1.4',
      accepted_privacy_policy_version: opts.me?.acceptedVersion === undefined ? '1.4' : opts.me.acceptedVersion};
    else if (path === '/auth/accept-privacy-policy' && method === 'POST') {
      status = opts.acceptStatus || (body?.version === '1.4' ? 200 : 409);
      data = status === 200 ? {detail: 'Privacy policy acceptance recorded', privacy_policy_version: '1.4'}
        : status === 409 ? {detail: 'The privacy policy has changed. Reload the page to read the current version.'} : {detail: 'Session no longer valid'};
    }
    else if (path === '/me/trusted-browsers' && method === 'GET') data = {items: account.trusted};
    else if (path.startsWith('/me/trusted-browsers/') && method === 'DELETE') { account.trusted = account.trusted.filter(b => b.id !== path.split('/').pop()); data = {removed: true}; }
    else if (path === '/me/sign-out-everywhere') { account.signedOutEverywhere++; account.trusted = []; account.trustedDevice = false; data = {signed_out: true}; }
    else if (opts.account?.blocked && (path.startsWith('/state/') || path === '/documents')) {
      status = 403; data = {detail: 'Blocked'}; headers['X-Citely-Account'] = opts.account.blocked;
    }
    else if (opts.documentOwners && /^\/documents\/[^/]+(\/|$)/.test(path) && req.headers()['x-citely-workspace'] && req.headers()['x-citely-workspace'] !== opts.documentOwners[path.split('/')[2]]) {
      status = 404; data = {detail: 'Not found'};
    }
    else if (/^\/documents\/[^/]+$/.test(path) && method === 'DELETE') {
      const at = docs.findIndex(d => d.id === path.split('/')[2]);
      if (at < 0) { status = 404; data = {detail: 'Document not found'}; } else { docs.splice(at, 1); data = {deleted: true}; }
    }
    else if (path === '/documents') data = opts.documentOwners ? docs.filter(d => (opts.documentOwners![d.id] || '') === (req.headers()['x-citely-workspace'] || '')) : docs;
    else if (path.endsWith('/pages')) { const id = path.split('/')[2]; data = [{page: 1, text: `Page text of ${id}.`, extraction_version: 'v1'}]; }
    else if (path.endsWith('/outline')) data = {sections: [], attachments: []};          // Epic 04 T4.1.6.1: a document with no sections
    else if (path.endsWith('/history')) data = [];
    else if (path.startsWith('/state/')) {
      const key = path.slice(7), rec = records.get(key) || {value: null, revision: 0};
      const chatSave = method === 'PUT' && key.startsWith('chat:') && ++chatSaves;
      if (chatSave && chatSave <= (opts.chatSaveFailures || 0)) { status = 500; data = {detail: 'Internal server error'}; }
      else if (chatSave === 1 && opts.chatConflictOnce === 'deleted') { records.delete(key); status = 409; data = {detail: 'conflict'}; }
      else if (chatSave === 1 && opts.chatConflictOnce) {
        const other = {...(body.value || {}), messages: [{id: 'other-tab', role: 'user', name: 'You', text: 'Asked in another tab', time: '', citations: []}]};
        records.set(key, {value: other, revision: rec.revision + 1}); status = 409; data = {detail: 'conflict'};
      }
      else if (method === 'PUT') {
        if (body.revision !== rec.revision) { status = 409; data = {detail: 'conflict'}; }
        else { records.set(key, {value: body.value, revision: rec.revision + 1}); data = {revision: rec.revision + 1, updated: 'now'}; }
      } else if (method === 'DELETE') { records.delete(key); data = {deleted: true}; }
      else data = rec;
    }
    else if (path.endsWith('/turns')) {
      const conv = path.split('/')[2];
      if (method === 'DELETE') { data = {deleted: (turns.get(conv) || []).length}; turns.delete(conv); }
      else data = turns.get(conv) || [];
    }
    else if (path.endsWith('/annotations')) data = (opts.annotations || {})[path.split('/')[2]] || [];
    else if (path.endsWith('/notes/versions')) data = [];
    else if (path.endsWith('/notes')) {
      const conv = path.split('/')[2];
      if (method === 'PUT') { const n = notes.get(conv) || {content: '', revision: 0}; notes.set(conv, {content: body.content, revision: n.revision + 1}); data = {conversation_id: conv, ...notes.get(conv)}; }
      else data = {conversation_id: conv, workspace_id: 'org', ...(notes.get(conv) || {content: '', revision: 0})};
    }
    else if (path === '/me/presence') { presence.push(req.postDataJSON()); return route.fulfill({status: 204, headers}); }
    else if (path === '/workspace/upgrade-feedback') {
      if (opts.upgradeFeedback === 'slow') await new Promise(r => setTimeout(r, 700));
      if (opts.upgradeFeedback === 'fail-twice' && ++feedbackPosts <= 2) { status = 500; data = {detail: 'Internal server error'}; }
      else if (opts.upgradeFeedback === 'rate-limited') { status = 429; data = {detail: 'Rate limit exceeded: 8 per 1 hour'}; }
      else if (opts.upgradeFeedback === 'rejected') { status = 422; data = {detail: [{msg: 'Value error, Tell us at least one thing.'}]}; }
      else data = {saved: true};
    }
    else if (path === '/workspace/allowance') {
      const workspace = req.headers()['x-citely-workspace'] || '';
      const wait = opts.allowanceDelayMs?.[workspace];
      if (wait) await new Promise(r => setTimeout(r, wait));
      const value = typeof allowanceNow === 'function' ? allowanceNow(workspace) : allowanceNow;
      if (value === undefined || value === 'missing') { status = 404; data = {detail: 'Not Found'}; }
      else if (value === 'error') { status = 500; data = {detail: 'Internal server error'}; }
      else data = value;
    }
    else if (path === '/me/usage') {
      if (opts.usage === 'error') { status = 500; data = {detail: 'Internal server error'}; }
      else data = opts.usage || {limited: false};
    }
    else if ((path === '/query' || path === '/query/stream') && opts.queryRefusal && ++queryRefusals <= (opts.queryRefusal.times ?? Infinity)) {
      return route.fulfill(refusal(opts.queryRefusal));
    }
    else if (path === '/query/stream' && opts.streamRefusal) {
      const lines = [{type: 'delta', text: opts.streamRefusal.partial}, opts.streamRefusal.line];
      return route.fulfill({status: 200, contentType: 'application/x-ndjson', headers, body: lines.map(l => JSON.stringify(l)).join('\n') + '\n'});
    }
    else if ((path === '/query' || path === '/query/stream') && opts.queryLimit) {
      return route.fulfill({status: 429, contentType: 'application/json', headers: {'X-Citely-Limit': opts.queryLimit.header, 'Access-Control-Expose-Headers': 'X-Citely-Limit'}, body: JSON.stringify({detail: opts.queryLimit.message})});
    }
    else if ((path === '/query' || path === '/query/stream') && ++queryCalls <= (opts.queryFailures || 0)) {
      status = 503; data = {detail: 'Service unavailable'};
    }
    else if (path === '/query' || path === '/query/stream') {
      if (opts.queryDelayMs) await new Promise(r => setTimeout(r, opts.queryDelayMs));
      const strategy = body.mode === 'whole_document' ? 'whole_document' : body.mode === 'passages' ? 'passages' : opts.strategy;
      data = {request_id: 'q', answer: opts.answer ?? 'ANSWER FOR ' + body.document_id, sources: opts.sources || [], model: 'm', collection_name: 'c', ...(strategy ? {strategy} : {})};
      if (body.conversation_id) {
        const list = turns.get(body.conversation_id) || [], id = 'turn-' + (list.length + 1);
        list.push({id, client_question_id: body.client_question_id, question: body.question, answer: data.answer, sources: data.sources, created_at: '2026-11-15T10:00:00Z', ...(strategy ? {strategy} : {})});
        turns.set(body.conversation_id, list);
        data.turn_id = id;
      }
      if (path === '/query/stream') {
        // The whole stream at once (a route can't send it in pieces): the
        // answer so far, then the final answer, one JSON object per line.
        const lines = [{type: 'delta', text: data.answer.split('\n')[0]}, {type: 'done', response: data}];
        return route.fulfill({status: 200, contentType: 'application/x-ndjson', headers, body: lines.map(l => JSON.stringify(l)).join('\n') + '\n'});
      }
    }
    else { status = 404; data = {detail: 'Unexpected mock path ' + path}; }
    await route.fulfill({status, contentType: 'application/json', headers, body: JSON.stringify(data)});
  });
  /** Each tab's latest state, as the server keeps it (later seq wins; signed out is final). */
  const tabs = () => {
    const out = new Map<string, {state: string; seq: number; browser: string}>();
    for (const p of presence) {
      if (p.state === 'signed_out') { for (const [k, t] of out) if (t.browser === p.browser) out.set(k, {...t, state: 'signed_out'}); continue; }
      const t = out.get(p.tab);
      if (!t || (t.state !== 'signed_out' && p.seq > t.seq)) out.set(p.tab, {state: p.state, seq: p.seq, browser: p.browser});
    }
    return out;
  };
  const online = () => [...tabs().values()].some(t => t.state === 'active');
  const setAllowance = (value: any) => { allowanceNow = value; };
  return {log, records, notes, turns, ingested, presence, tabs, online, account, setAllowance};
}

export async function signedIn(page: Page) {
  await page.addInitScript(() => {
    // The same account GET /me answers with (u1): a different id is another account, and every tab reloads as it.
    localStorage.setItem('rag.user', JSON.stringify({id: 'u1', email: 'test@example.com', acceptedPrivacyVersion: '1.4'}));
  });
}

/** Survives in-page navigation, vanishes on a real page load. */
export async function markDocument(page: Page) {
  await page.evaluate(() => { (window as any).__sameDocument = true; });
}
export const isSameDocument = (page: Page) => page.evaluate(() => (window as any).__sameDocument === true);
