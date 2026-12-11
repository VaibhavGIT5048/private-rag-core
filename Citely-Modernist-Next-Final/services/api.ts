// The only place in the app that calls fetch. Every function is typed, every
// request has an AbortController timeout, and every failure surfaces the
// FastAPI `detail` string plus the X-Request-ID for debuggability.

import { clearSnapshots } from '@/lib/snapshot.mjs'
import { withDevKey } from '@/lib/dev-key.mjs'
import { API_BASE_URL, BEARER_SESSION, BYO_OPENAI_KEY_HEADER, ROUTES, STORAGE_KEYS, TIMEOUTS, asset } from '@/config'
import type {
  AccountStatus,
  AuthTokenResponse,
  TrustedBrowser,
  ChatTurnSummary,
  DeleteDocumentResponse,
  DocumentSummary,
  HealthStatus,
  IngestJobStatus,
  IngestParams,
  IngestResponse,
  QueryResponse,
} from '@/types/api'

/** The body every limit refusal carries (docs/EPIC3-3.2-API.md). Only present when the server named a `limit_key`. */
export interface Refusal { limitKey: string; retryAfterSeconds: number | null; resetsAt: string | null; plan: string | null }
export function refusalFrom(body: unknown): Refusal | null {
  const b = (body ?? {}) as Record<string, unknown>
  if (typeof b.limit_key !== 'string' || !b.limit_key) return null
  return {
    limitKey: b.limit_key,
    retryAfterSeconds: typeof b.retry_after_seconds === 'number' ? b.retry_after_seconds : null,
    resetsAt: typeof b.resets_at === 'string' ? b.resets_at : null,
    plan: typeof b.plan === 'string' ? b.plan : null,
  }
}

export class ApiError extends Error {
  readonly status: number | null
  readonly detail: string
  readonly requestId: string | null
  /** Which demo limit refused this request ("question-account", "upload-daily", …), if any. */
  readonly limit: string | null
  /** The refusal body of story 3.2: which limit (`limit_key`), how long to wait, when it resets. Null when the server sent none. */
  readonly refusal: Refusal | null
  /** The stable `code` of a refused organization move ("already_owner", "org_full", …); null when the server sent none. */
  readonly code: string | null

  constructor(status: number | null, detail: string, requestId: string | null, limit: string | null = null, refusal: Refusal | null = null, code: string | null = null) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.requestId = requestId
    this.limit = limit
    this.refusal = refusal
    this.code = code
  }

  /** 404 from /query means the document has no index yet — an empty state, not an error. */
  get isNotIngested() {
    return this.status === 404
  }

  /** 401 means the stored token is missing, expired, or was issued by another environment. */
  get isUnauthorized() {
    return this.status === 401
  }

  /** 429 from the per-user rate limiter. */
  get isRateLimited() {
    return this.status === 429
  }

  /** The caller cancelled (navigation, unmount) — not a failure to report. */
  get isCancelled() {
    return this.status === null && this.detail === CANCELLED
  }

  /** Worth waiting for the server and trying again: no response at all
   *  (network error or timeout) or a gateway/availability status while the
   *  server restarts. A 4xx is a real answer and is never "transient". */
  get isTransient() {
    if (this.isCancelled) return false
    return this.status === null || this.status === 502 || this.status === 503 || this.status === 504
  }
}

const CANCELLED = 'Request cancelled'
/** The dev API's lock (Caddy, and the API behind it) names itself in X-Citely-Lock: say so, not "HTTP 403". */
const NOT_UNLOCKED = 'This browser is not unlocked for the dev environment. Open the unlock link you were given, then try again.'
const UNREACHABLE = 'Could not reach the server. Check your connection and try again.'

interface RequestOptions {
  method?: string
  body?: BodyInit
  headers?: Record<string, string>
  timeout: number
  signal?: AbortSignal
  /** Auth endpoints must not trigger the global sign-out on 401 — a wrong
   *  password is a normal outcome there, not an expired session. */
  skipAuthRedirect?: boolean
}

/** Whether this browser has a session. The session itself is the API's HttpOnly cookie, which no script
 *  can read; all this holds is the non-secret record of who signed in (email, flags). */
export function hasSession(): boolean {
  if (typeof window === 'undefined') return false
  try {
    return !!localStorage.getItem(STORAGE_KEYS.user) && (!BEARER_SESSION || !!localStorage.getItem(STORAGE_KEYS.jwt))
  } catch {
    return false
  }
}

/** One-time move for a browser that still holds a token stored by an earlier version: the token is sent
 *  once as a Bearer header, the API answers with the cookie, and the stored token is deleted. A network
 *  failure keeps it for the next load; any answer from the API ends it (a refused token ends the session). */
export async function adoptStoredToken(): Promise<void> {
  if (BEARER_SESSION) return
  let token: string | null = null
  try { token = localStorage.getItem(STORAGE_KEYS.jwt) } catch { return }
  if (!token) return
  try {
    await request<void>(ROUTES.session, { method: 'POST', headers: { Authorization: 'Bearer ' + token }, timeout: TIMEOUTS.auth, skipAuthRedirect: true })
  } catch (err) {
    if (!(err instanceof ApiError) || err.status === null || err.status >= 500) throw err
    clearSession()
  }
  try { localStorage.removeItem(STORAGE_KEYS.jwt) } catch { /* private browsing */ }
}

/** Ends the session on the API: it clears the cookie. */
export function logout() {
  return request<{ signed_out: boolean }>(ROUTES.logout, { method: 'POST', headers: authHeaders(), timeout: TIMEOUTS.auth, skipAuthRedirect: true })
}

/** Cleared on 401 so a stale token can't wedge the UI in a signed-in state
 *  that every request rejects. The listener lets useAuth react without this
 *  module importing React. */
/** A one-time note for the sign-in page (why the session ended). */
export const SIGNIN_NOTICE_KEY = 'citely.signin-notice'

function clearSession() {
  try {
    localStorage.removeItem(STORAGE_KEYS.jwt)
    localStorage.removeItem(STORAGE_KEYS.user)
    clearSnapshots()
  } catch {
    /* private browsing */
  }
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event('rag:signed-out'))
  }
}

// Every tab of this browser follows the same session. The browser tells the other tabs when one of them
// changes the stored record: removed means signed out ('rag:signed-out', as in this tab), a different
// account means someone else signed in ('rag:identity-changed': the page reloads as that account).
const userIdOf = (raw: string | null): string | null => {
  try { return raw ? (JSON.parse(raw)?.id ?? null) : null } catch { return null }
}
if (typeof window !== 'undefined') {
  window.addEventListener('storage', event => {
    if (event.storageArea !== localStorage || (event.key !== null && event.key !== STORAGE_KEYS.user)) return
    let now: string | null = null
    try { now = userIdOf(localStorage.getItem(STORAGE_KEYS.user)) } catch { /* private browsing */ }
    const before = event.key === null ? null : userIdOf(event.oldValue)
    if (!now) { if (before || event.key === null) window.dispatchEvent(new Event('rag:signed-out')) }
    else if (now !== before) window.dispatchEvent(new Event('rag:identity-changed'))
  })
}

export async function request<T>(path: string, opts: RequestOptions): Promise<T> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), opts.timeout)

  // Respect an externally supplied signal (component unmount) as well as the timeout.
  const onExternalAbort = () => controller.abort()
  if (opts.signal?.aborted) controller.abort()
  opts.signal?.addEventListener('abort', onExternalAbort)

  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: opts.method ?? 'GET',
      body: opts.body,
      headers: withDevKey(opts.headers),
      credentials: BEARER_SESSION ? 'omit' : 'include',
      signal: controller.signal,
    })
  } catch (err) {
    const aborted = err instanceof DOMException && err.name === 'AbortError'
    // An abort is either our timeout or the caller cancelling; only the
    // former is a timeout worth reporting.
    if (aborted && opts.signal?.aborted) throw new ApiError(null, CANCELLED, null)
    throw new ApiError(
      null,
      aborted
        ? `Request timed out after ${Math.round(opts.timeout / 1000)}s`
        : UNREACHABLE,
      null,
    )
  } finally {
    clearTimeout(timer)
    opts.signal?.removeEventListener('abort', onExternalAbort)
  }

  let payload: unknown = null
  try {
    payload = await response.json()
  } catch {
    // Some error paths return an empty body; fall through with payload = null.
  }

  if (!response.ok) failFrom(response, payload, opts)
  return payload as T
}

/** Throws the ApiError for a failed response, after the side effects every
 *  caller needs: a 401 signs out, an account that can't use the workspace
 *  is sent to the screen that says why. */
function failFrom(response: Response, payload: unknown, opts: { skipAuthRedirect?: boolean }): never {
  const headerRequestId = response.headers.get('X-Request-ID')
  const bodyRecord = (payload ?? {}) as Record<string, unknown>
  const bodyRequestId = typeof bodyRecord.request_id === 'string' ? bodyRecord.request_id : null
  if (response.status === 403 && response.headers.get('X-Citely-Lock') === 'dev') {
    throw new ApiError(403, NOT_UNLOCKED, headerRequestId)       // before any account or sign-out handling: it says nothing about the account
  }
  if (response.status === 401 && !opts.skipAuthRedirect) clearSession()
  // The account can't use the workspace (any more): show why, instead of
  // a broken page. Pending or declined -> the review screen; suspended ->
  // signed out, with the reason on the sign-in page.
  const account = response.headers.get('X-Citely-Account')
  if (response.status === 403 && account && !opts.skipAuthRedirect && typeof window !== 'undefined') {
    if (account === 'suspended') {
      // One navigation only: the workspace's own sign-out listener already
      // goes to /signin/ when the session is cleared, so the reason travels
      // as a note the sign-in page reads. Elsewhere, navigate here.
      try { sessionStorage.setItem(SIGNIN_NOTICE_KEY, 'suspended') } catch { /* private browsing */ }
      clearSession()
      // The workspace marks that its own listener redirects on sign-out (by
      // flag, not by URL: hosts may serve studio.html as /studio).
      if (!(window as any).__citelySignOutRedirects) window.location.assign(asset('/signin/') + '?reason=suspended')
    }
    // The current privacy policy is not accepted yet: /home asks for it, then continues to the workspace.
    else if (account === 'privacy') { if (!window.location.pathname.includes('/home')) window.location.assign(asset('/home/')) }
    else if (!window.location.pathname.includes('/review')) window.location.assign(asset('/review/'))
  }
  const detail =
    typeof bodyRecord.detail === 'string'
      ? bodyRecord.detail
      : `HTTP ${response.status} ${response.statusText}`.trim()
  throw new ApiError(response.status, detail, bodyRequestId ?? headerRequestId, response.headers.get('X-Citely-Limit'), refusalFrom(payload),
    typeof bodyRecord.code === 'string' ? bodyRecord.code : null)
}

/** Bearer token on every authenticated route. Replaces the old X-Api-Key
 *  shared secret, which was a static string rather than real auth. */
// ---------------------------------------------------------------------------
// Presence (the admin console's "online"; see lib/presence.mjs)
// ---------------------------------------------------------------------------

export type PresenceState = 'active' | 'idle' | 'hidden' | 'closed' | 'signed_out'
export type PresenceSignal = { state: PresenceState; seq?: number; first?: boolean; tab?: string; timezone?: string; path?: string }

let pageBrowserId: string | null = null
const randomId = () => (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36))

/** One id per browser (all its tabs share the session, so signing out ends
 *  all of them). Private browsing without storage: one per page. */
export function presenceBrowser(): string {
  try {
    let id = localStorage.getItem(STORAGE_KEYS.presenceBrowser)
    if (!id) { id = randomId(); localStorage.setItem(STORAGE_KEYS.presenceBrowser, id) }
    return id
  } catch {
    return (pageBrowserId ||= randomId())
  }
}

/** A workspace tab's signal. Active and idle go through request(), so an
 *  expired session or a blocked account is handled like any other call.
 *  Leaving signals use keepalive so they finish while the page unloads;
 *  nothing waits for them. */
export function sendPresence(signal: PresenceSignal, leaving = false): Promise<void> | undefined {
  if (!hasSession()) return undefined
  const body = JSON.stringify({ ...signal, browser: presenceBrowser() })
  if (leaving) {
    try {
      void fetch(API_BASE_URL + ROUTES.presence, { method: 'POST', keepalive: true, body,
        credentials: BEARER_SESSION ? 'omit' : 'include',
        headers: withDevKey(authHeaders({ 'Content-Type': 'application/json' })) }).catch(() => {})
    } catch { /* unloading: best effort; the server's 150-second window covers it */ }
    return undefined
  }
  return request<void>(ROUTES.presence, { method: 'POST', body, headers: authHeaders(jsonHeaders), timeout: TIMEOUTS.health })
    .then(() => { try { localStorage.setItem(STORAGE_KEYS.presenceContact, String(Date.now())) } catch { /* private browsing */ } })
}

/** Signing out in this browser: every workspace tab here stops counting as
 *  online at once. Only sent when a tab here reached the server in the last
 *  30 minutes (beyond that the server no longer shows this browser at all). */
export function sendSignedOut() {
  let contact = 0
  try { contact = Number(localStorage.getItem(STORAGE_KEYS.presenceContact)) || 0; localStorage.removeItem(STORAGE_KEYS.presenceContact) } catch { /* private browsing */ }
  if (Date.now() - contact <= 30 * 60_000) sendPresence({ state: 'signed_out' }, true)
}

/** The session travels as the cookie (request() sends it), so there is no token to add. Kept so callers
 *  still say which calls need a signed-in user. */
export function authHeaders(extra?: Record<string, string>): Record<string, string> {
  if (!BEARER_SESSION) return { ...extra }
  let token: string | null = null
  try { token = localStorage.getItem(STORAGE_KEYS.jwt) } catch { /* private browsing */ }
  return { ...(token ? { Authorization: 'Bearer ' + token } : {}), ...extra }
}

/** The workspace a request acts in. `undefined` is the one the page is in right now; `null` the personal one; an id names a
 *  team workspace. A request fixes it when it is sent: switching workspace never changes a request already on its way. */
export type Workspace = string | null | undefined
let workspaceNow: () => string | null = () => null
/** The page tells this module, once, where to read the team workspace it is working in (null for the personal one). */
export function useWorkspace(source: () => string | null) { workspaceNow = source }
/** The header that names the workspace, or nothing for the personal one. Only workspace-scoped calls add it: never sign-in,
 *  /me, /me/usage, presence, admin, privacy or the legacy personal catalog record. */
export function workspaceHeader(workspace?: Workspace): Record<string, string> {
  const id = workspace === undefined ? workspaceNow() : workspace
  return id ? { 'X-Citely-Workspace': id } : {}
}
/** The page tells this module, once, how to find the workspace that holds a document (null for the personal one, also for a
 *  document it does not know). A request about one document acts there, not in the workspace the page is in: the server answers 404
 *  when the header names a different workspace than the document's owner. Until told, a document is in the page's workspace. */
let workspaceOfDocument: (documentId: string) => string | null = () => workspaceNow()
export function useDocumentWorkspace(source: (documentId: string) => string | null) { workspaceOfDocument = source }
export const documentWorkspace = (documentId: string): Workspace => workspaceOfDocument(documentId)
const workspaceHeaders = (workspace?: Workspace, extra?: Record<string, string>) => authHeaders({ ...workspaceHeader(workspace), ...extra })

const jsonHeaders = { 'Content-Type': 'application/json' }
const signInHeaders = () => BEARER_SESSION ? { ...jsonHeaders, 'X-Session-Transport': 'bearer' } : jsonHeaders

// ---------------------------------------------------------------------------
// Health
// ---------------------------------------------------------------------------

export function getHealth(signal?: AbortSignal) {
  return request<HealthStatus>(ROUTES.health, { timeout: TIMEOUTS.health, signal })
}

/** Liveness with a caller-chosen budget: answers as soon as the server
 *  process is up, whatever the state of its dependencies. */
export function getLive(timeout: number, signal?: AbortSignal) {
  return request<HealthStatus>(ROUTES.health, { timeout, signal })
}

/** Starts loading the AI models in the background (after a restart they
 *  load on first use), so the first question doesn't wait for them. Hits
 *  /warmup, which returns immediately. */
export function warmup() {
  return request<{ status: string }>(ROUTES.warmup, {
    method: 'POST',
    timeout: TIMEOUTS.health,
  }).catch(() => null)
}

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------

export function signUpEmail(email: string, turnstileToken?: string) {
  return request<{ detail: string }>(ROUTES.authSignup, {
    method: 'POST',
    headers: jsonHeaders,
    // No password yet: it is chosen on the page the emailed link opens.
    body: JSON.stringify({ email, turnstile_token: turnstileToken || undefined }),
    timeout: TIMEOUTS.auth,
    skipAuthRedirect: true,
  })
}

/** What an emailed link is for (and whose it is), so its page can say so. Opening a link uses nothing. */
export function inspectEmailLink(token: string) {
  return request<{ purpose: 'signup' | 'signin'; email: string }>(ROUTES.authEmailLinkInspect, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ token }),
    timeout: TIMEOUTS.auth,
    skipAuthRedirect: true,
  })
}

/** Uses a sign-up link and sets the password in one step. Nobody is signed in by it: the person signs in the normal way. */
export function completeSignup(token: string, password: string) {
  return request<{ detail: string; email: string }>(ROUTES.authSignupComplete, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ token, password }),
    timeout: TIMEOUTS.auth,
    skipAuthRedirect: true,
  })
}

export function requestPasswordReset(email: string) {
  return request<{ detail: string; admin_reset?: boolean }>(ROUTES.authRequestPasswordReset, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ email }),
    timeout: TIMEOUTS.auth,
    skipAuthRedirect: true,
  })
}

export function resetPassword(email: string, token: string, newPassword: string) {
  return request<{ detail: string }>(ROUTES.authResetPassword, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ email, token, new_password: newPassword }),
    timeout: TIMEOUTS.auth,
    skipAuthRedirect: true,
  })
}

export function signInEmail(email: string, password: string) {
  return request<AuthTokenResponse>(ROUTES.authLogin, {
    method: 'POST',
    headers: signInHeaders(),
    body: JSON.stringify({ email, password }),
    timeout: TIMEOUTS.auth,
    skipAuthRedirect: true,
  })
}

export function signInWithGithub(code: string) {
  return request<AuthTokenResponse>(ROUTES.authGithub, {
    method: 'POST',
    headers: signInHeaders(),
    body: JSON.stringify({ code }),
    timeout: TIMEOUTS.auth,
    skipAuthRedirect: true,
  })
}

export function signInWithGoogle(code: string, redirectUri: string) {
  return request<AuthTokenResponse>(ROUTES.authGoogle, {
    method: 'POST',
    headers: signInHeaders(),
    // Google validates redirect_uri again at token exchange, so the backend
    // must be told the exact value the browser used.
    body: JSON.stringify({ code, redirect_uri: redirectUri }),
    timeout: TIMEOUTS.auth,
    skipAuthRedirect: true,
  })
}

/** Finishes a sign-in that needed its emailed code. */
export function enterLoginCode(ticket: string, code: string, trustBrowser: boolean, browserLabel?: string) {
  return request<AuthTokenResponse>(ROUTES.authLoginCode, {
    method: 'POST',
    headers: signInHeaders(),
    body: JSON.stringify({ ticket, code, trust_browser: trustBrowser, browser_label: browserLabel }),
    timeout: TIMEOUTS.auth,
    skipAuthRedirect: true,
  })
}

export function resendLoginCode(ticket: string) {
  return request<{ ticket: string; sent_to: string }>(ROUTES.authLoginCodeResend, {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify({ ticket }),
    timeout: TIMEOUTS.auth,
    skipAuthRedirect: true,
  })
}

/** Who this session is, as the server knows it now: the only source for identity, status and policy acceptance. */
export function getMe() {
  return request<{ id: string; email: string; name: string | null; status: AccountStatus; is_admin: boolean; privacy_policy_accepted: boolean;
    privacy_policy_version: string; accepted_privacy_policy_version: string | null }>(ROUTES.me, {
    headers: authHeaders(),
    timeout: TIMEOUTS.auth,
  })
}

export function listTrustedBrowsers() {
  return request<{ items: TrustedBrowser[] }>(ROUTES.trustedBrowsers, { headers: authHeaders(), timeout: TIMEOUTS.auth })
}

export function removeTrustedBrowser(id: string) {
  return request<{ removed: boolean }>(ROUTES.trustedBrowsers + '/' + encodeURIComponent(id), {
    method: 'DELETE',
    headers: authHeaders(),
    timeout: TIMEOUTS.auth,
  })
}

export function signOutEverywhere() {
  return request<{ signed_out: boolean }>(ROUTES.signOutEverywhere, { method: 'POST', headers: authHeaders(), timeout: TIMEOUTS.auth })
}

/** `version` is the policy text this page showed; the server refuses it (409) unless it is the current one. */
export function acceptPrivacyPolicy(version: string) {
  return request<{ detail: string; privacy_policy_version: string }>(ROUTES.authAcceptPrivacyPolicy, {
    method: 'POST',
    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify({ version }),
    timeout: TIMEOUTS.auth,
  })
}

// ---------------------------------------------------------------------------
// Documents
// ---------------------------------------------------------------------------

/** The retained original file's bytes (owner only). 404 when the document
 *  has no original, so callers fall back to the extracted text. */
export async function fetchOriginal(documentId: string, signal?: AbortSignal, workspace = documentWorkspace(documentId)): Promise<ArrayBuffer> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), TIMEOUTS.query)
  const onAbort = () => controller.abort()
  signal?.addEventListener('abort', onAbort)
  try {
    const response = await fetch(`${API_BASE_URL}/documents/${encodeURIComponent(documentId)}/file`, {
      headers: withDevKey(workspaceHeaders(workspace)), credentials: BEARER_SESSION ? 'omit' : 'include', signal: controller.signal,
    })
    if (!response.ok) {
      if (response.status === 401) clearSession()
      throw new ApiError(response.status, response.status === 404 ? 'Original file not available' : `HTTP ${response.status}`, response.headers.get('X-Request-ID'))
    }
    return await response.arrayBuffer()
  } catch (err) {
    if (err instanceof ApiError) throw err
    if (signal?.aborted) throw new ApiError(null, CANCELLED, null)
    throw new ApiError(null, 'The original file could not be downloaded.', null)
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', onAbort)
  }
}

/** The documents of one workspace: `workspace` names it (null is the personal one); left out it is the one the page is in. */
export function listDocuments(signal?: AbortSignal, workspace?: Workspace) {
  return request<DocumentSummary[]>(ROUTES.documents, {
    headers: workspaceHeaders(workspace),
    timeout: TIMEOUTS.health,
    signal,
  })
}

export function getChatHistory(documentId: string, signal?: AbortSignal) {
  return request<ChatTurnSummary[]>(ROUTES.documentHistory(documentId), {
    headers: workspaceHeaders(documentWorkspace(documentId)),
    timeout: TIMEOUTS.health,
    signal,
  })
}

export function deleteDocument(documentId: string, workspace = documentWorkspace(documentId)) {
  return request<DeleteDocumentResponse>(ROUTES.document(documentId), {
    method: 'DELETE',
    headers: workspaceHeaders(workspace),
    timeout: TIMEOUTS.health,
  })
}

// ---------------------------------------------------------------------------
// Ingest + query
// ---------------------------------------------------------------------------

function ingestForm({ file, chunkSize, chunkOverlap, qualityThreshold, clientUploadId, spaceId, folderId, collectionIds }: IngestParams) {
  const form = new FormData()
  if (clientUploadId) form.append('client_upload_id', clientUploadId)
  // Where the document goes once it is ready (the server places it). An older server ignores both fields.
  if (spaceId) form.append('space_id', spaceId)
  if (folderId) form.append('folder_id', folderId)
  for (const id of collectionIds ?? []) form.append('collection_id', id)
  form.append('file', file)
  form.append('chunk_size', String(chunkSize))
  form.append('chunk_overlap', String(chunkOverlap))
  form.append('quality_threshold', String(qualityThreshold))
  return form
}

export function ingest(params: IngestParams) {
  // No Content-Type header: the browser must set the multipart boundary itself.
  return request<IngestResponse>(ROUTES.ingest, {
    method: 'POST',
    body: ingestForm(params),
    headers: workspaceHeaders(),
    timeout: TIMEOUTS.ingest,
  })
}

/** Returns a job id immediately. Preferred for large files: a synchronous
 *  ingest is bounded by the hosting platform's request timeout, this isn't. */
export function ingestAsync(params: IngestParams, signal?: AbortSignal, workspace?: Workspace) {
  return request<IngestJobStatus>(ROUTES.ingestAsync, {
    method: 'POST',
    body: ingestForm(params),
    headers: workspaceHeaders(workspace),
    timeout: TIMEOUTS.upload,
    signal,
  })
}

/** A sample document the admin offers in Upload ("Use a sample"). */
export interface SampleDocument { id: string; name: string; filename: string; kind: string; bytes: number }

export function listSamples(signal?: AbortSignal) {
  return request<{ groups: { kind: string; items: SampleDocument[] }[] }>('/samples', { headers: authHeaders(), timeout: TIMEOUTS.health, signal })
}

/** Adds a sample to the account like an upload (same job, limits and
 *  retry-safe client upload id); only the file comes from the server. */
export function useSample(sampleId: string, clientUploadId?: string, signal?: AbortSignal, workspace?: Workspace, collectionIds: string[] = []) {
  const params = new URLSearchParams()
  if (clientUploadId) params.set('client_upload_id', clientUploadId)
  for (const id of collectionIds) params.append('collection_id', id)
  const query = params.size ? '?' + params : ''
  return request<IngestJobStatus>(`/samples/${encodeURIComponent(sampleId)}/use${query}`, {
    method: 'POST',
    headers: workspaceHeaders(workspace),
    timeout: TIMEOUTS.upload,
    signal,
  })
}

export interface UsageSnapshot {
  limited: boolean
  max_upload_mb?: number
  max_pages?: number
  uploads?: { used: number; limit: number; remaining: number; daily_exhausted: boolean }
  questions?: { used: number; limit: number; remaining: number; daily_exhausted: boolean }
}

/** The account's demo allowance; `limited: false` for the admin or when limits are off. */
export function getUsage(signal?: AbortSignal) {
  return request<UsageSnapshot>('/me/usage', { headers: authHeaders(), timeout: TIMEOUTS.health, signal })
}

/** What a workspace allows and how much of it is used (story 3.2; docs/EPIC3-3.2-API.md). A limit that is null means no limit. */
type QuestionMeter = { used_percent: number | null; resets_at: string | null }
type QuestionWindows = { five_hour?: QuestionMeter | null; day: QuestionMeter | null; week: QuestionMeter | null }

export interface AllowanceSnapshot {
  workspace: { id: string; name: string; kind: string }
  plan: { id: string; name: string }
  questions: QuestionWindows
  scope?: 'member'
  organization?: { members: number; questions: QuestionWindows }
  documents: { used: number; limit: number | null }
  pages: { used: number; limit: number | null }
  storage: { used_mb: number; limit_mb: number | null }
  questions_per_document: { limit: number | null }
  members: { limit: number | null }
  upgrade: { payments: boolean; interest_form: boolean }
}

/** The allowance of the workspace the request acts in: `workspaceId` names a team workspace, none means the personal one.
 *  An older backend answers 404: the caller falls back to getUsage(). */
export function getAllowance(workspaceId?: string | null, signal?: AbortSignal) {
  return request<AllowanceSnapshot>('/workspace/allowance', {
    headers: workspaceHeaders(workspaceId ?? null), timeout: TIMEOUTS.health, signal })
}

export type UpgradeFeedback = { feedback: string; pay: string[]; notify: boolean }
export function sendUpgradeFeedback(submissionId: string, form: UpgradeFeedback, workspaceId: string | null, signal: AbortSignal) {
  return request<{saved: boolean}>('/workspace/upgrade-feedback', {
    method: 'POST', headers: { ...jsonHeaders, ...workspaceHeaders(workspaceId) },
    body: JSON.stringify({ submission_id: submissionId, ...form }), timeout: TIMEOUTS.health, signal,
  })
}

/** A job is read in the workspace that started it, which is not always the one the page is in now. */
export function getIngestJob(jobId: string, signal?: AbortSignal, workspace?: Workspace) {
  return request<IngestJobStatus>(ROUTES.ingestJob(jobId), {
    headers: workspaceHeaders(workspace),
    timeout: TIMEOUTS.health,
    signal,
  })
}

export function query(documentId: string, question: string, topK: number, byoOpenAiKey?: string, documentIds: string[] = [], workspace?: Workspace) {
  const extra: Record<string, string> = { ...jsonHeaders }
  if (byoOpenAiKey) extra[BYO_OPENAI_KEY_HEADER] = byoOpenAiKey

  return request<QueryResponse>(ROUTES.query, {
    method: 'POST',
    headers: workspaceHeaders(workspace, extra),
    body: JSON.stringify({ document_id: documentId, question, top_k: topK, document_ids: documentIds }),
    timeout: TIMEOUTS.query,
  })
}

/** What a streamed answer reports while it is written. `onDelta` gets the
 *  checked answer so far (whole sentences; replace, don't append); `onReset`
 *  means that text is set aside while the answer is written again. */
export interface AnswerProgress {
  onDelta?: (text: string) => void
  onReset?: () => void
  /** The question's own id, the same on every retry of it: the server answers and charges it once. */
  questionId?: string
  /** Aborting it stops waiting for the answer (Stop); the request ends with a cancelled ApiError. */
  signal?: AbortSignal
  /** The conversation ("<space>:<desk>") the server saves the answer to. */
  conversationId?: string
  /** The person asked for the other way of answering; unset lets Citely decide. */
  mode?: 'passages' | 'whole_document'
  /** The server said this is a whole-document run it can stop (stopQuestion); Stop then asks it to, instead of only stopping waiting. */
  onStoppable?: () => void
}

/** Asks the server to stop a whole-document run before its next model call; it is charged for the work done and its stream ends
 *  with a "cancelled" line. Resolves when the stop is asked for, not when the run has ended. */
export function stopQuestion(questionId: string, workspace?: Workspace) {
  return request<{ requested: boolean }>(`${ROUTES.query}/cancel`, {
    method: 'POST', body: JSON.stringify({ client_question_id: questionId }),
    headers: workspaceHeaders(workspace, { ...jsonHeaders }), timeout: TIMEOUTS.health,
  })
}

/** The same answer as query(), shown while it is written. Falls back to
 *  query() against a server without the streaming route. */
export async function queryStream(documentId: string, question: string, topK: number, documentIds: string[] = [], progress: AnswerProgress = {}): Promise<QueryResponse> {
  const workspace = workspaceNow()   // fixed now: the ordinary-route fallback below acts in the same workspace
  const controller = new AbortController()
  // The time limit is for silence: every piece of the answer (a whole-document run reports its progress) starts it again.
  let timer = setTimeout(() => controller.abort(), TIMEOUTS.query)
  const heard = () => { clearTimeout(timer); timer = setTimeout(() => controller.abort(), TIMEOUTS.query) }
  const stop = () => controller.abort()
  if (progress.signal?.aborted) controller.abort()
  progress.signal?.addEventListener('abort', stop)
  const stopped = () => progress.signal?.aborted ? new ApiError(null, CANCELLED, null) : null
  try {
    let response: Response
    try {
      response = await fetch(`${API_BASE_URL}${ROUTES.query}/stream`, {
        method: 'POST',
        headers: withDevKey(workspaceHeaders(workspace, { ...jsonHeaders })),
        credentials: BEARER_SESSION ? 'omit' : 'include',
        body: JSON.stringify({ document_id: documentId, question, top_k: topK, document_ids: documentIds,
          ...(progress.questionId ? { client_question_id: progress.questionId } : {}),
          ...(progress.conversationId ? { conversation_id: progress.conversationId } : {}),
          ...(progress.mode ? { mode: progress.mode } : {}) }),
        signal: controller.signal,
      })
    } catch (err) {
      const cancelled = stopped(); if (cancelled) throw cancelled
      const aborted = err instanceof DOMException && err.name === 'AbortError'
      throw new ApiError(null, aborted ? `Request timed out after ${Math.round(TIMEOUTS.query / 1000)}s`
        : UNREACHABLE, null)
    }
    if (!response.ok) {
      let payload: unknown = null
      try { payload = await response.json() } catch { /* empty body */ }
      // An older server without the streaming route: ask the ordinary way.
      if ((response.status === 404 || response.status === 405) && (payload as any)?.detail === (response.status === 404 ? 'Not Found' : 'Method Not Allowed')) {
        clearTimeout(timer)
        return query(documentId, question, topK, undefined, documentIds, workspace)
      }
      failFrom(response, payload, {})
    }
    if (!response.body) throw new ApiError(null, 'The answer could not be read. Please ask again.', null)
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    for (;;) {
      let chunk: ReadableStreamReadResult<Uint8Array>
      try { chunk = await reader.read() }
      catch { throw stopped() ?? new ApiError(null, controller.signal.aborted ? `Request timed out after ${Math.round(TIMEOUTS.query / 1000)}s` : 'The answer was interrupted. Please ask again.', null) }
      if (chunk.done) break
      heard()
      buffer += decoder.decode(chunk.value, { stream: true })
      let newline: number
      while ((newline = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, newline).trim()
        buffer = buffer.slice(newline + 1)
        if (!line) continue
        let event: any
        try { event = JSON.parse(line) }
        catch { throw new ApiError(null, 'The answer could not be read. Please ask again.', response.headers.get('X-Request-ID')) }
        if (event.type === 'started') { if (event.stoppable) progress.onStoppable?.() }
        else if (event.type === 'cancelled') throw new ApiError(null, CANCELLED, response.headers.get('X-Request-ID'))   // the run was stopped on the server
        else if (event.type === 'delta') progress.onDelta?.(event.text)
        else if (event.type === 'reset') progress.onReset?.()
        else if (event.type === 'done') return event.response as QueryResponse
        else if (event.type === 'error') throw new ApiError(event.status ?? null, event.detail || 'The question could not be answered.', response.headers.get('X-Request-ID'), event.limit_key ?? null, refusalFrom(event))
      }
    }
    throw new ApiError(null, 'The answer was interrupted. Please ask again.', response.headers.get('X-Request-ID'))
  } finally {
    clearTimeout(timer)
    progress.signal?.removeEventListener('abort', stop)
  }
}

// ---------------------------------------------------------------------------
// Organizations (Story A; docs/EPIC3-ORG-STORY-A-DESIGN.md, section 10). The path names the organization, so none of these send
// X-Citely-Workspace. A refusal carries `code` (ApiError.code); a route the caller may not use answers 404.
// ---------------------------------------------------------------------------

export type OrgRole = 'owner' | 'editor' | 'reader'
export type OrgAction = { allowed: boolean; reason: string | null }
export type MyWorkspace = { id: string; name: string; kind: 'personal' | 'org'; role: OrgRole; state: string; actions: Record<string, OrgAction> }
export type InvitationForMe = { id: string; org_name: string; invited_by: string | null; invited_by_name?: string | null; role: 'editor' | 'reader'; expires_at: string }
export type OrgMember = { id: string; email: string; name: string | null; role: OrgRole; joined_at: string }
export type OrgInvitation = { id: string; email: string; role: 'editor' | 'reader'; created_at: string; expires_at: string }
export type OrgSeats = { members: number; invitations: number; used: number; limit: number }
export type OrgDocument = { id: string; filename: string; ingested_at: string; pages: number; uploaded_by: { id: string | null; email: string | null; name: string | null; former: boolean }; last_viewed_at?: string | null; last_viewer?: string | null; last_viewer_name?: string | null }

const orgCall = <T>(method: string, path: string, value?: unknown, signal?: AbortSignal) => request<T>(path, {
  method, headers: authHeaders(value === undefined ? undefined : jsonHeaders), body: value === undefined ? undefined : JSON.stringify(value), timeout: TIMEOUTS.health, signal,
})
const org = (id: string) => '/orgs/' + encodeURIComponent(id)

export const listMyWorkspaces = (signal?: AbortSignal) => orgCall<{ workspaces: MyWorkspace[]; invitations: InvitationForMe[] }>('GET', '/me/workspaces', undefined, signal)
/** The person's own name (never the email). An empty name clears it. */
export const setMyName = (name: string | null) => orgCall<{ name: string | null }>('PATCH', '/me/name', { name })
/** An organization's icon: a Lucide icon on a colour, or initials on a colour. A logo is only ever set by uploadOrgLogo. */
export type OrgIconSetting = { kind: 'mono'; color: number } | { kind: 'icon'; set: string; name: string; color: number }
export type OrgIconValue = OrgIconSetting | { kind: 'photo'; v: string }
export const setOrgIcon = (id: string, icon: OrgIconSetting) => orgCall<{ icon: OrgIconValue }>('PUT', org(id) + '/icon', icon)
export const deleteOrgLogo = (id: string) => orgCall<{ icon: OrgIconValue }>('DELETE', org(id) + '/icon/logo')
/** The raw image bytes as the body (PNG, JPEG or WebP, up to 1 MB); the server checks the bytes, redraws and stores a PNG. */
export const uploadOrgLogo = (id: string, image: Blob) => request<{ icon: OrgIconValue }>(org(id) + '/icon/logo', {
  method: 'POST', headers: authHeaders({ 'Content-Type': image.type }), body: image, timeout: TIMEOUTS.query,
})
// The logo is a protected image, so it is fetched with the session and shown from a blob address (the page's CSP allows blob: images).
async function imageBlob(path: string, signal?: AbortSignal, what = 'logo'): Promise<Blob> {
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, { headers: withDevKey(authHeaders()), credentials: BEARER_SESSION ? 'omit' : 'include', signal })
  } catch {
    throw new ApiError(null, signal?.aborted ? CANCELLED : `The ${what} could not be loaded.`, null)
  }
  if (!response.ok) {
    if (response.status === 401) clearSession()
    throw new ApiError(response.status, `The ${what} could not be loaded.`, response.headers.get('X-Request-ID'))
  }
  return response.blob()
}
export const fetchOrgLogo = (id: string, signal?: AbortSignal) => imageBlob(org(id) + '/icon/logo', signal)
export const fetchInvitationLogo = (invitationId: string, signal?: AbortSignal) => imageBlob('/me/invitations/' + encodeURIComponent(invitationId) + '/logo', signal)
export const listMyInvitations = (signal?: AbortSignal) => orgCall<{ invitations: InvitationForMe[] }>('GET', '/me/invitations', undefined, signal)
export const createOrg = (name: string) => orgCall<{ id: string; name: string }>('POST', '/orgs', { name })
export const acceptInvitation = (id: string) => orgCall<{ org_id: string }>('POST', '/invitations/accept', { id })
export const declineInvitation = (id: string) => orgCall<{ declined: boolean }>('POST', '/invitations/decline', { id })
export const renameOrg = (id: string, name: string) => orgCall<{ name: string }>('PATCH', org(id), { name })
export const deleteOrg = (id: string, confirm: string) => orgCall<{ deleted: boolean }>('DELETE', org(id), { confirm })
export const leaveOrg = (id: string) => orgCall<{ left: boolean }>('POST', org(id) + '/leave')
export const orgMembers = (id: string, signal?: AbortSignal) => orgCall<{ members: OrgMember[]; invitations?: OrgInvitation[]; seats?: OrgSeats }>('GET', org(id) + '/members', undefined, signal)
export const setMemberRole = (id: string, userId: string, role: 'editor' | 'reader') => orgCall<{ role: string }>('PATCH', org(id) + '/members/' + encodeURIComponent(userId), { role })
export const removeMember = (id: string, userId: string) => orgCall<{ removed: boolean }>('DELETE', org(id) + '/members/' + encodeURIComponent(userId))
export const inviteMember = (id: string, email: string, role: 'editor' | 'reader') => orgCall<{ id: string; email: string; role: string; expires_at: string; emailed: boolean }>('POST', org(id) + '/invitations', { email, role })
export const resendInvitation = (id: string, invitationId: string) => orgCall<{ resent: boolean; emailed: boolean }>('POST', org(id) + '/invitations/' + encodeURIComponent(invitationId) + '/resend')
export const revokeInvitation = (id: string, invitationId: string) => orgCall<{ revoked: boolean }>('DELETE', org(id) + '/invitations/' + encodeURIComponent(invitationId))
export const orgLibrary = (id: string, signal?: AbortSignal) => orgCall<{ documents: OrgDocument[] }>('GET', org(id) + '/library', undefined, signal)

// ---------- Story B: group chat, shared notes and highlights, live ticket, exports, Keep (contract: docs/Story B contract.txt) ----------
export type OrgChatMessage = { id: string; seq: number; body: string; author_id: string | null; author_name: string; created_at: string | number; reply_to: string | null; kind: 'user' | 'citely'; greeting?: string | null; sources?: unknown; cache_hit?: boolean; error_code?: string | null; quoted?: OrgQuote | null }
/** A reply's quote: the message it answers, as the server reads it now (null when that message is gone). */
export type OrgQuote = { id: string; kind: 'user' | 'citely'; author_name: string; excerpt: string }
export type OrgNote = { id: string; document_id: string; author_id: string | null; author_name: string; revision: number; content: string; updated_at: string | number }
export type OrgHighlight = { id: string; document_id: string; author_id: string | null; author_name: string; created_at: string | number; page_number: number; quote: string; page_char_start: number; page_char_end: number; extraction_version: string }
export type OrgExport = { id: string; org_id: string; org_name: string; status: string; created_at: number; error: string | null; expires_at: number | null }
const doc = (orgId: string, docId: string) => org(orgId) + '/documents/' + encodeURIComponent(docId)
export const orgChatHistory = (orgId: string, docId: string, after?: number, signal?: AbortSignal) =>
  orgCall<{ messages: OrgChatMessage[]; head: number; has_more: boolean }>('GET', doc(orgId, docId) + '/chat' + (after === undefined ? '' : '?after=' + after + '&limit=100'), undefined, signal)
export const orgPostMessage = (orgId: string, docId: string, clientMessageId: string, body: string, quotedMessageId?: string | null) =>
  orgCall<OrgChatMessage>('POST', doc(orgId, docId) + '/chat/messages', quotedMessageId ? { client_message_id: clientMessageId, body, quoted_message_id: quotedMessageId } : { client_message_id: clientMessageId, body })
/** #72: one reaction (from a fixed set of names) on a chat message; PUT adds, DELETE removes, both idempotent. The message's reactions come back. */
export type ChatReaction = { emoji: string; user_id: string }
export const orgReactMessage = (orgId: string, docId: string, messageId: string, emoji: string, on: boolean) =>
  orgCall<{ message_id: string; reactions: ChatReaction[] }>(on ? 'PUT' : 'DELETE', doc(orgId, docId) + '/chat/messages/' + encodeURIComponent(messageId) + '/reactions/' + encodeURIComponent(emoji))
export const orgRetryAnswer = (orgId: string, docId: string, messageId: string) =>
  orgCall<{ reply: OrgChatMessage | null }>('POST', doc(orgId, docId) + '/chat/messages/' + encodeURIComponent(messageId) + '/retry')
/** #66 Kept citations on the organization desk: the member's own. The server copies the quote from its stored answer. */
export type OrgKeptCitation = { id: string; document_id: string; kind: 'citation'; citation_id: string | null; page_number: number; quote: string; page_char_start: number | null; page_char_end: number | null; extraction_version: string; anchor: Record<string, unknown> | null; created_at: string }
export type OrgReference = { reference: Record<string, string>; revision: number }
export const orgKeptCitations = (orgId: string) => orgCall<{ citations: OrgKeptCitation[] }>('GET', org(orgId) + '/citations')
export const orgKeepCitations = (orgId: string, docId: string, messageId: string, sources: number[]) => orgCall<{ added: number; already: number }>('POST', doc(orgId, docId) + '/citations', { message_id: messageId, sources })
export const orgDropCitation = (orgId: string, id: string) => orgCall<{ deleted: boolean }>('DELETE', org(orgId) + '/citations/' + encodeURIComponent(id))
export const orgReference = (orgId: string, docId: string) => orgCall<OrgReference>('GET', doc(orgId, docId) + '/reference')
export const orgSaveReference = (orgId: string, docId: string, value: Record<string, string>, expectedRevision: number) => orgCall<OrgReference>('PUT', doc(orgId, docId) + '/reference', { ...value, expected_revision: expectedRevision })
export const orgLiveTicket = (orgId: string, docId: string) => orgCall<{ ticket: string; expires_in: number }>('POST', doc(orgId, docId) + '/live-ticket')
export const orgNotes = (orgId: string, docId: string, signal?: AbortSignal) => orgCall<{ notes: OrgNote[] }>('GET', doc(orgId, docId) + '/notes', undefined, signal)
export const orgNoteRevisions = (orgId: string, docId: string, noteId: string) => orgCall<{ revisions: OrgNote[] }>('GET', doc(orgId, docId) + '/notes/' + encodeURIComponent(noteId) + '/revisions')
export const orgSaveMyNote = (orgId: string, docId: string, content: string, expectedRevision: number) =>
  orgCall<OrgNote>('PUT', doc(orgId, docId) + '/notes/mine', { content, expected_revision: expectedRevision })
export const orgDeleteNote = (orgId: string, docId: string, noteId: string) => orgCall<{ deleted: boolean }>('DELETE', doc(orgId, docId) + '/notes/' + encodeURIComponent(noteId))
export const orgHighlights = (orgId: string, docId: string, signal?: AbortSignal) => orgCall<{ highlights: OrgHighlight[] }>('GET', doc(orgId, docId) + '/highlights', undefined, signal)
export const orgAddHighlight = (orgId: string, docId: string, highlight: { client_id: string; page_number: number; quote: string; page_char_start: number; page_char_end: number; extraction_version: string }) =>
  orgCall<OrgHighlight>('POST', doc(orgId, docId) + '/highlights', highlight)
export const orgDeleteHighlight = (orgId: string, highlightId: string) => orgCall<{ deleted: boolean }>('DELETE', org(orgId) + '/highlights/' + encodeURIComponent(highlightId))
export const createOrgExport = (orgId: string, clientId: string) => orgCall<OrgExport>('POST', org(orgId) + '/exports', { client_id: clientId })
export const listMyExports = (signal?: AbortSignal) => orgCall<{ exports: OrgExport[] }>('GET', '/exports', undefined, signal)
export const keepOrg = (orgId: string) => orgCall<{ kept: boolean }>('POST', org(orgId) + '/keep')
/** The ZIP is fetched with the session (and the Dev key) and saved from a blob address; a plain link could not carry the session in every mode. */
export const fetchExportZip = (exportId: string) => imageBlob('/exports/' + encodeURIComponent(exportId) + '/download', undefined, 'export')
/** The live channel's address: the API's origin with ws or wss, and the exact path the server accepts. */
export const orgLiveUrl = () => API_BASE_URL.replace(/^http/, 'ws') + '/ws/orgs'
