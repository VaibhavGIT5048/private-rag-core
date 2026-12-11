import * as api from './services/api';
import { adapter } from './lib/adapter';
import { asset, INGEST_DEFAULTS, TIMEOUTS, STORAGE_KEYS } from './config';
const pendingFiles = new Map<string, File>();
import type { DocumentPage, DocumentOutline, Annotation, AnnotationCreate, Note, NoteRevision, ChatTurnSummary } from './types/api';
import * as ranges from './lib/ranges.mjs';
import * as orgKit from './lib/org-people.mjs';
import {pollUpload} from './lib/upload-poll.mjs';
import {readCatalog} from './lib/catalog-reply.mjs';
import {startUpload as startUploadSafely} from './lib/upload-start.mjs';
import {workspacePresence, whilePresent} from './lib/presence.mjs';
import {clearSnapshots} from './lib/snapshot.mjs';
import { ensureReachable, markServerReady, markServerUnknown } from './lib/reach';
import { loaderMarkup, type LoaderKind } from './lib/citely-loader';
import { animateLoader, type LoaderMotion } from './lib/citely-loader-motion';
/** The Citely loader over the workspace while something loads. `graceMs`
 *  holds it back briefly, so something that loads at once never flashes it. */
function showLoader(kind: LoaderKind, graceMs = 0) {
  let motion: LoaderMotion | null = null;
  const mount = () => {
    // One loader at a time: a page change started while the last loader is still lifting replaces it.
    document.querySelectorAll('[data-citely-loader]').forEach((old) => old.remove());
    const box = document.createElement('div');
    box.innerHTML = loaderMarkup({ kind });
    const el = box.firstElementChild as HTMLElement;
    document.body.appendChild(el);
    const m = animateLoader(el, { kind, onDone: () => { m.destroy(); el.remove(); } });
    motion = m;
  };
  const timer = graceMs ? setTimeout(mount, graceMs) : undefined;
  if (!graceMs) mount();
  return {
    ready() { clearTimeout(timer); motion?.ready(); },
    error(message: string, retry: () => void) { clearTimeout(timer); if (!motion) mount(); motion!.error(message, retry); },
    cancel() { clearTimeout(timer); motion?.cancel(); },
  };
}
// Shown from the first moment the workspace page runs (this script is
// parser-blocking, at the end of <body>); citely.js finishes it once the
// workspace (and the conversation in the address, if any) is on screen.
const bootLoader = showLoader(new URLSearchParams(location.search).get('desk') ? 'document' : 'workspace');
const pages = new Map<string, DocumentPage[]>();
const pagesInFlight = new Map<string, Promise<DocumentPage[]>>();
// Writes (and answers being generated) currently in flight. The workspace only
// swaps views in-page when this is zero: a write's continuation updates local
// bookkeeping for the view that started it, so it must not outlive that view.
// Reads are not counted — their continuations check they are still current.
let inflightWrites = 0;
const viewerModules: Record<string, Promise<any>> = {};
const trackWrite = <T>(p: Promise<T>): Promise<T> => { inflightWrites++; return p.finally(() => { inflightWrites--; }); };
const send = <T>(path:string, method:string, value:unknown, signal?:AbortSignal, extraHeaders?:Record<string,string>) => api.request<T>(path, {method,headers:api.authHeaders({'Content-Type':'application/json',...extraHeaders}),body:value === undefined ? undefined : JSON.stringify(value),timeout:TIMEOUTS.query,signal});
/** Reads are retried after a transient failure (no response, 502/503/504),
 *  waiting quietly for the server to answer in between (a deploy restart). Writes are never retried
 *  here: they are revision-checked, and an ambiguous failure is reconciled by
 *  re-reading (the existing 409 path), not by sending the write again. */
async function retryRead<T>(run: () => Promise<T>, signal?: AbortSignal): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try { const value = await run(); markServerReady(); return value; }
    catch (e) {
      if (!(e instanceof api.ApiError) || !e.isTransient || attempt >= 2) throw e;
      markServerUnknown();
      await ensureReachable({ signal });
    }
  }
}
const request = <T>(path:string, method='GET', value?:unknown, signal?:AbortSignal, extraHeaders?:Record<string,string>): Promise<T> =>
  method === 'GET' ? retryRead(() => send<T>(path, method, value, signal, extraHeaders), signal) : trackWrite(send<T>(path, method, value, signal, extraHeaders));
const enc = encodeURIComponent;
// The folder catalog's calls (T3.1.2). Each is one action; the id the page supplies is its retry key.
const catalogCall = <T = {ok: boolean}>(path:string, method:string, value?:unknown, workspace:string | null = null) => request<T>('/catalog' + path, method, value, undefined, api.workspaceHeader(workspace));
const statePath = (key:string) => '/state/' + encodeURIComponent(key);
// Workspace requests carry their workspace id. Account state and the legacy personal catalog record keep their own scope.
const scoped = () => api.workspaceHeader();
// A request about one document acts in the workspace that holds it (services/api.ts documentWorkspace), not the one the page is in.
const scopedFor = (documentId:string) => api.workspaceHeader(api.documentWorkspace(documentId));
const stateScope = (key:string) => key.startsWith('chat:') ? api.workspaceHeader() : undefined;

const bridge = {
 asset, pages, pendingFiles, ranges, development: process.env.NODE_ENV !== 'production',
 // Formats rendered from the original file. Off unless enabled at build time.
 viewers: { docx: process.env.NEXT_PUBLIC_VIEWER_DOCX === 'true', pdf: process.env.NEXT_PUBLIC_VIEWER_PDF === 'true', xlsx: process.env.NEXT_PUBLIC_VIEWER_XLSX === 'true', pptx: process.env.NEXT_PUBLIC_VIEWER_PPTX === 'true' },
 loadViewer: (kind: 'docx' | 'xlsx' | 'pptx' | 'pdf') => (viewerModules[kind] ||= import(/* webpackIgnore: true */ asset(`/viewers/${kind}.js`))),
 originalFile: (id: string, signal?: AbortSignal, workspace?:string) => api.fetchOriginal(id, signal, workspace),
 whilePresent: (options: Parameters<typeof whilePresent>[0]) => whilePresent(options),
 inflightWrites: () => inflightWrites,
 /** Demo allowance for the signed-in account (404 from an older backend reads as unlimited). */
 usage: () => retryRead(() => api.getUsage()),
 /** The page names, once, how to read the team workspace it is in (a function, read when each request is sent). */
 useWorkspace: api.useWorkspace,
 /** ...and how to find the workspace that holds a document (null for the personal one), read when a document's request is sent. */
 useDocumentWorkspace: api.useDocumentWorkspace,
 /** The workspace's allowance (story 3.2). Cancelled by `signal` when a newer read replaces it. */
 allowance: (workspaceId?: string | null, signal?: AbortSignal) => retryRead(() => api.getAllowance(workspaceId, signal), signal),
 sendUpgradeFeedback: api.sendUpgradeFeedback,
 /** The signed-in user from this device's session, without asking the
  *  server — null when signed out or the privacy policy is not accepted. */
 async sessionUser() { const s = await adapter.session(); return s?.acceptedPrivacyVersion ? s.user : null; },
 // `show`: a page change the person asked for (into or out of an organization): the loader at once, no grace.
 loader: { boot: bootLoader, open: (kind: LoaderKind) => showLoader(kind, 250), show: (kind: LoaderKind) => showLoader(kind) },
 /** Organizations (Story A). Reads are retried like every read; writes never are (each is one deliberate action, and the page
  *  sends it once: a double click is ignored while it is on its way). The server decides every permission. */
 orgKit,
 orgs: {
  workspaces: (signal?: AbortSignal) => retryRead(() => api.listMyWorkspaces(signal), signal),
  invitations: (signal?: AbortSignal) => retryRead(() => api.listMyInvitations(signal), signal),
  library: (id: string, signal?: AbortSignal) => retryRead(() => api.orgLibrary(id, signal), signal),
  members: (id: string, signal?: AbortSignal) => retryRead(() => api.orgMembers(id, signal), signal),
  create: (name: string) => trackWrite(api.createOrg(name)),
  accept: (id: string) => trackWrite(api.acceptInvitation(id)),
  decline: (id: string) => trackWrite(api.declineInvitation(id)),
  rename: (id: string, name: string) => trackWrite(api.renameOrg(id, name)),
  remove: (id: string, confirm: string) => trackWrite(api.deleteOrg(id, confirm)),
  leave: (id: string) => trackWrite(api.leaveOrg(id)),
  setRole: (id: string, userId: string, role: 'editor' | 'reader') => trackWrite(api.setMemberRole(id, userId, role)),
  removeMember: (id: string, userId: string) => trackWrite(api.removeMember(id, userId)),
  invite: (id: string, email: string, role: 'editor' | 'reader') => trackWrite(api.inviteMember(id, email, role)),
  resend: (id: string, invitationId: string) => trackWrite(api.resendInvitation(id, invitationId)),
  revoke: (id: string, invitationId: string) => trackWrite(api.revokeInvitation(id, invitationId)),
  setMyName: (name: string | null) => trackWrite(api.setMyName(name)),
  setIcon: (id: string, icon: api.OrgIconSetting) => trackWrite(api.setOrgIcon(id, icon)),
  uploadLogo: (id: string, image: Blob) => trackWrite(api.uploadOrgLogo(id, image)),
  removeLogo: (id: string) => trackWrite(api.deleteOrgLogo(id)),
  logo: (id: string, signal?: AbortSignal) => api.fetchOrgLogo(id, signal),
  invitationLogo: (invitationId: string, signal?: AbortSignal) => api.fetchInvitationLogo(invitationId, signal),
  citations: {
   list: (orgId: string) => api.orgKeptCitations(orgId),
   keep: (orgId: string, docId: string, messageId: string, sources: number[]) => trackWrite(api.orgKeepCitations(orgId, docId, messageId, sources)),
   remove: (orgId: string, id: string) => trackWrite(api.orgDropCitation(orgId, id)),
   reference: (orgId: string, docId: string) => api.orgReference(orgId, docId),
   saveReference: (orgId: string, docId: string, value: Record<string, string>, revision: number) => trackWrite(api.orgSaveReference(orgId, docId, value, revision)),
  },
  chat: {
   history: (orgId: string, docId: string, after?: number, signal?: AbortSignal) => api.orgChatHistory(orgId, docId, after, signal),
   post: (orgId: string, docId: string, clientMessageId: string, body: string, quotedMessageId?: string | null) => trackWrite(api.orgPostMessage(orgId, docId, clientMessageId, body, quotedMessageId)),
   retry: (orgId: string, docId: string, messageId: string) => trackWrite(api.orgRetryAnswer(orgId, docId, messageId)),
   react: (orgId: string, docId: string, messageId: string, emoji: string, on: boolean) => trackWrite(api.orgReactMessage(orgId, docId, messageId, emoji, on)),
   ticket: (orgId: string, docId: string) => api.orgLiveTicket(orgId, docId),
   url: () => api.orgLiveUrl(),
  },
  notes: {
   list: (orgId: string, docId: string, signal?: AbortSignal) => api.orgNotes(orgId, docId, signal),
   revisions: (orgId: string, docId: string, noteId: string) => api.orgNoteRevisions(orgId, docId, noteId),
   saveMine: (orgId: string, docId: string, content: string, expectedRevision: number) => trackWrite(api.orgSaveMyNote(orgId, docId, content, expectedRevision)),
   remove: (orgId: string, docId: string, noteId: string) => trackWrite(api.orgDeleteNote(orgId, docId, noteId)),
  },
  highlights: {
   list: (orgId: string, docId: string, signal?: AbortSignal) => api.orgHighlights(orgId, docId, signal),
   add: (orgId: string, docId: string, highlight: Parameters<typeof api.orgAddHighlight>[2]) => trackWrite(api.orgAddHighlight(orgId, docId, highlight)),
   remove: (orgId: string, highlightId: string) => trackWrite(api.orgDeleteHighlight(orgId, highlightId)),
  },
  exports: {
   create: (orgId: string, clientId: string) => trackWrite(api.createOrgExport(orgId, clientId)),
   list: (signal?: AbortSignal) => api.listMyExports(signal),
   download: (exportId: string) => api.fetchExportZip(exportId),
  },
  keep: (orgId: string) => trackWrite(api.keepOrg(orgId)),
 },
 async init() {
  const session = await adapter.session();
  if (!session) { location.replace(asset('/signin/')); throw Error('Please sign in to open your workspace.'); }
  if (!session.acceptedPrivacyVersion) { location.replace(asset('/home/')); throw Error('Review the privacy policy to continue.'); }
  clearSnapshots();   // copies left by the old instant-open workspace
  // Presence: while the workspace is visible and in use, this tab tells the
  // server about once a minute, and says so when it is hidden or closed.
  // That is the admin console's "online". It stops 10 minutes after the last
  // input. Until the server has answered it is a plain health read.
  // The first signal of the visit also records it, with the timezone.
  let reachable = false;
  const tab = crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36);
  const timezone = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || undefined; } catch { return undefined; } })();
  const presence = workspacePresence({
   ready: () => reachable,
   warm: () => { void api.getHealth().then(() => markServerReady(), () => {}); },
   send: (signal, leaving) => {
    const sent = api.sendPresence({...signal, state: signal.state as api.PresenceState, tab, ...(signal.first ? {timezone, path: location.pathname} : {})}, leaving);
    // A failed signal is retried by the next one; a transient failure
    // means the server may be restarting, so check it the way reads do.
    return sent?.then(() => markServerReady(), e => { if (e instanceof api.ApiError && e.isTransient) markServerUnknown(); throw e; });
   },
  });
  // Signed out in this tab: nothing more. (Signing out in another tab of
  // this browser removes the token, so this one has nothing to send with,
  // and the server has already stopped counting every tab of the browser.)
  window.addEventListener('rag:signed-out', () => presence.stop());
  // A restart during a deploy is waited out quietly (the loader keeps
  // playing); a server that stays down rejects, and boot() shows why.
  await ensureReachable();
  reachable = true;
  presence.beat();
  // One owner for a person's name: the account's display name. An older name kept in the profile record is only a fallback until the
  // person saves one; it is never written again.
  const [me, profile] = await Promise.all([retryRead(() => api.getMe()), bridge.read('profile')]);
  return {...session.user,name:me.name || profile.value?.name || session.user.email.split('@')[0],hasName:!!me.name};
 },
 // Replaced, not added: Back from the sign-in page must not bring the workspace back.
 async logout() { await adapter.signOut(); location.replace(asset('/signin/')); },
 // Browsers trusted to skip the emailed sign-in code, and "sign out everywhere".
 trustedBrowsers: async () => (await api.listTrustedBrowsers()).items,
 removeTrustedBrowser: (id: string) => api.removeTrustedBrowser(id),
 // Signing out fires rag:signed-out, whose listener below goes to /signin/.
 async signOutEverywhere() { await adapter.signOutEverywhere(); },
 async read(key:string) { return request<{value:any;revision:number}>(statePath(key), 'GET', undefined, undefined, stateScope(key)); },
 async write(key:string,value:unknown,revision:number) { return request<{revision:number;updated:string}>(statePath(key),'PUT',{value,revision},undefined,stateScope(key)); },
 /** Which of legacy / migrating / server the person's folders are in, and in server mode the catalog (see lib/catalog-reply.mjs).
  *  Naming this client is what lets the server start moving a person's folders; a 404 is an older server (legacy). */
 catalog: (workspace:string | null = null, signal?:AbortSignal) => readCatalog(() => request<any>('/catalog', 'GET', undefined, signal, {'X-Citely-Client': 'catalog-1', ...api.workspaceHeader(workspace)})),
 createSpace: (id:string, name:string) => catalogCall('/spaces', 'POST', {id, name}),
 renameSpace: (id:string, name:string) => catalogCall('/spaces/' + enc(id), 'PATCH', {name}),
 /** documentIds are moved into the new folder in the same step. */
 createFolder: (id:string, spaceId:string, name:string, documentIds:string[] = [], workspace?:string) => catalogCall('/folders', 'POST', {id, space_id: spaceId, name, document_ids: documentIds}, workspace),
 /** The folder's documents are kept and move to the space's root. */
 deleteFolder: (id:string, workspace?:string) => catalogCall<{deleted:boolean}>('/folders/' + enc(id), 'DELETE', undefined, workspace),
 moveDocuments: (spaceId:string, folderId:string|null, documentIds:string[], workspace?:string) => catalogCall('/placements', 'PUT', {space_id: spaceId, folder_id: folderId, document_ids: documentIds}, workspace),
 createCollection: (id:string, spaceId:string, name:string, documentIds:string[], workspace?:string) => catalogCall('/collections', 'POST', {id, space_id: spaceId, name, document_ids: documentIds}, workspace),
 /** Replaces the sources (and/or the name). */
 updateCollection: (id:string, change:{name?:string; documentIds?:string[]}, workspace?:string) => catalogCall('/collections/' + enc(id), 'PUT', {...(change.name !== undefined ? {name: change.name} : {}), ...(change.documentIds !== undefined ? {document_ids: change.documentIds} : {})}, workspace),
 addToCollection: (id:string, documentIds:string[], workspace?:string) => catalogCall('/collections/' + enc(id) + '/documents', 'POST', {document_ids: documentIds}, workspace),
 deleteCollection: (id:string, workspace?:string) => catalogCall<{deleted:boolean}>('/collections/' + enc(id), 'DELETE', undefined, workspace),
 /** label '' is a category the person cleared by hand. */
 setCategory: (documentId:string, label:string, workspace:string | null = null) => request<{ok:boolean}>('/documents/' + enc(documentId) + '/category', 'PATCH', {label}, undefined, api.workspaceHeader(workspace)),
 saveProfile: (profile:Record<string,unknown>, revision:number) => request<{revision:number}>('/me/profile', 'PUT', {profile, revision}),
 /** A copied or imported workspace bundle, applied all or none. */
 importBundle: (bundle:{new_space:{id:string;name:string}|null; target_space_id:string|null; folders:{id:string;name:string}[]; collections:{id:string;name:string;document_ids:string[]}[]; placements:{document_id:string;folder_id:string|null}[]}) => catalogCall('/import', 'POST', bundle),
 /** `workspace`: the one whose documents to list (null = personal); left out, the one the page is in. */
 documents: (workspace?: string | null, signal?:AbortSignal) => retryRead(() => api.listDocuments(signal, workspace), signal),
 deleteDocument: api.deleteDocument,
 previewPage: (id:string, workspace:string) => request<DocumentPage[]>('/documents/' + enc(id) + '/pages?preview=true', 'GET', undefined, undefined, api.workspaceHeader(workspace)),
 /** Epic 04 T4.1.6.1: the document's sections, tables and attached files, and the attached files read or not. */
 outline: (id:string) => request<DocumentOutline>('/documents/'+encodeURIComponent(id)+'/outline','GET',undefined,undefined,scopedFor(id)),
 // One request per document's page text at a time: a reader, a thumbnail and a citation asking together share it. A caller with
 // its own abort signal gets its own request, so cancelling it never cancels anyone else's.
 loadPages(id:string, signal?:AbortSignal, workspace?:string): Promise<DocumentPage[]> {
  const key=id+'|'+(workspace||''),shared=!signal&&pagesInFlight.get(key);if(shared)return shared;
  const p=(async()=>{ pages.set(id,await request<DocumentPage[]>('/documents/'+encodeURIComponent(id)+'/pages','GET',undefined,signal,workspace?api.workspaceHeader(workspace):scopedFor(id))); return pages.get(id)!; })();
  if(!signal){pagesInFlight.set(key,p);p.then(()=>pagesInFlight.delete(key),()=>pagesInFlight.delete(key))}
  return p; },
 annotations: (conversation:string) => request<Annotation[]>('/conversations/'+encodeURIComponent(conversation)+'/annotations','GET',undefined,undefined,scoped()),
 createAnnotation: (conversation:string, value:AnnotationCreate) => request<Annotation>('/conversations/'+encodeURIComponent(conversation)+'/annotations','POST',value,undefined,scoped()),
 deleteAnnotation: (id:string) => request('/annotations/'+encodeURIComponent(id),'DELETE',undefined,undefined,scoped()),
 deleteConversationAnnotations: (conversation:string) => request('/conversations/'+encodeURIComponent(conversation)+'/annotations','DELETE',undefined,undefined,scoped()),
 note: (conversation:string) => request<Note>('/conversations/'+encodeURIComponent(conversation)+'/notes','GET',undefined,undefined,scoped()),
 saveNote: (conversation:string, content:string, expected_revision:number, workspace_id:string) => request<Note>('/conversations/'+encodeURIComponent(conversation)+'/notes','PUT',{content,expected_revision,workspace_id},undefined,scoped()),
 deleteNote: (conversation:string) => request('/conversations/'+encodeURIComponent(conversation)+'/notes','DELETE',undefined,undefined,scoped()),
 noteHistory: (conversation:string) => request<NoteRevision[]>('/conversations/'+encodeURIComponent(conversation)+'/notes/versions','GET',undefined,undefined,scoped()),
 restoreNote: (conversation:string, revision:number) => request<Note>('/conversations/'+encodeURIComponent(conversation)+'/notes/versions/'+revision+'/restore','POST',undefined,undefined,scoped()),
 history: (id:string) => retryRead(() => api.getChatHistory(id)),
 // A conversation's messages: the server saves each answer as a turn and is their only writer.
 turns: (conversation:string) => retryRead(() => request<ChatTurnSummary[]>('/conversations/'+encodeURIComponent(conversation)+'/turns','GET',undefined,undefined,scoped())),
 deleteTurns: (conversation:string) => request('/conversations/'+encodeURIComponent(conversation)+'/turns','DELETE',undefined,undefined,scoped()),
 deleteHistory: (id:string) => request('/documents/'+encodeURIComponent(id)+'/history','DELETE',undefined,undefined,scopedFor(id)),
 async deleteConversation(spaceId:string, deskId:string, deskType:'file'|'folder') {
  // Order matters only in that each step is independently safe to retry: if
  // one fails partway, re-running this deletes what's left rather than
  // erroring on an already-gone row.
  await Promise.all([
   bridge.deleteState('chat:'+spaceId+':'+deskId),
   bridge.deleteNote(spaceId+':'+deskId),
   bridge.deleteConversationAnnotations(spaceId+':'+deskId),
   bridge.deleteTurns(spaceId+':'+deskId),
   deskType==='file' ? bridge.deleteHistory(deskId) : Promise.resolve(),
  ]);
 },
 deleteState: (key:string) => request(statePath(key),'DELETE',undefined,undefined,stateScope(key)),
 stopQuestion: (questionId:string) => api.stopQuestion(questionId),
 async ask(ids:string[],question:string,progress:api.AnswerProgress={}) {
  if (!ids.length) throw Error('Add a ready document before asking a question.');
  if (ids.length > 25) throw Error('Folder conversations support up to 25 connected documents.');
  return trackWrite(api.queryStream(ids[0],question,INGEST_DEFAULTS.topK,ids.slice(1),progress));
 },
 /** destination: where the server places the document once it is ready (server-mode catalog only; an older server ignores it). */
 startUpload: (file:File,signal?:AbortSignal,clientUploadId?:string,onWait?:(text:string)=>void,destination?:{spaceId:string;folderId:string|null;collectionIds?:string[]},workspace?:string|null) => trackWrite(startUploadSafely(
  s => api.ingestAsync({file,...INGEST_DEFAULTS,clientUploadId,...destination},s,workspace),
  {signal,onWait,isTransient:(e:unknown) => { const t = e instanceof api.ApiError && e.isTransient; if (t) markServerUnknown(); return t; },
   reachable:({signal}:{signal?:AbortSignal}) => ensureReachable({signal})})),
 // Samples the admin offers in Upload. Listed once the server answers;
 // using one is an upload (same retry-safe start, job and limits).
 samples: async () => { await ensureReachable(); return (await api.listSamples()).groups; },
 startSample: (sampleId:string,signal?:AbortSignal,clientUploadId?:string,onWait?:(text:string)=>void,workspace?:string|null,collectionIds?:string[]) => trackWrite(startUploadSafely(
  s => api.useSample(sampleId,clientUploadId,s,workspace,collectionIds),
  {signal,onWait,isTransient:(e:unknown) => { const t = e instanceof api.ApiError && e.isTransient; if (t) markServerUnknown(); return t; },
   reachable:({signal}:{signal?:AbortSignal}) => ensureReachable({signal})})),
 // `options.workspace`: the workspace that started the job (a poll goes on after the person switches).
 pollUpload: (job:any,options:any) => pollUpload(job,(id:string,signal?:AbortSignal) => api.getIngestJob(id,signal,options?.workspace),{timeout:TIMEOUTS.ingest,...options}),
 // How one upload job ended (the server keeps jobs, so this works after a reload too).
 job: (jobId:string,workspace?:string|null) => api.getIngestJob(jobId,undefined,workspace),
};
(window as any).CitelyAPI = bridge;
window.addEventListener('rag:signed-out',()=>location.replace(asset('/signin/')));
// Back can bring this page from the back-forward cache, exactly as it was, after a sign-out elsewhere in this browser.
// Nothing of the old library is shown: with no session stored the page is hidden and goes to the sign-in page at once;
// otherwise the server is asked, and a session it ended goes there too (a server that can't be reached is not a sign-out).
window.addEventListener('pageshow',e=>{
 if(!e.persisted)return;
 let stored:string|null=null;try{stored=localStorage.getItem(STORAGE_KEYS.user)}catch{}
 if(!stored){document.documentElement.style.visibility='hidden';location.replace(asset('/signin/'));return}
 void adapter.session().then(s=>{if(!s)location.replace(asset('/signin/'))},()=>{});
});
// Another account signed in from another tab: everything open here belongs to the old one, so start again as the new one.
window.addEventListener('rag:identity-changed',()=>location.reload());
// Tells services/api that this page already redirects when the session ends.
(window as any).__citelySignOutRedirects = true;
