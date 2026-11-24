// The admin console's data layer: which environments exist, signing in to
// each one, and calling its /admin API. Each environment (prod, dev, hack)
// is a separate server with its own database and accounts, so the console
// holds one session per environment and never mixes them.

import { API_BASE_URL, GOOGLE_CLIENT_ID, asset } from '@/config'
import { withDevKey } from '@/lib/dev-key.mjs'
import { usesCookie, requestAuth, requireProductionAdminEnv, sessionEpoch, bumpSessionEpoch } from '@/lib/admin-session.mjs'

export type AdminEnv = { id: string; name: string; site: string; api: string }
export type AccountStatus = 'approved' | 'pending' | 'declined' | 'suspended' | 'member_only'

/** Set at build time for admin.citelyapp.tech (NEXT_PUBLIC_ADMIN_ENVS, JSON).
 *  Without it (tests, local runs) the console manages this site's own API. */
export function adminEnvs(): AdminEnv[] {
  try {
    const raw = process.env.NEXT_PUBLIC_ADMIN_ENVS
    const list = raw ? (JSON.parse(raw) as AdminEnv[]) : []
    const valid = list.filter(e => e && e.id && e.name && /^https?:\/\//.test(e.api || ''))
    if (valid.length) return requireProductionAdminEnv(valid.map(e => ({ ...e, api: e.api.replace(/\/+$/, ''), site: (e.site || '').replace(/\/+$/, '') })), process.env.NEXT_PUBLIC_ADMIN_SITE === 'true')
  } catch { /* fall through to this site's API */ }
  if (process.env.NEXT_PUBLIC_ADMIN_SITE === 'true') throw new Error('NEXT_PUBLIC_ADMIN_ENVS is missing or invalid for the admin site.')
  return [{ id: 'this', name: 'This site', site: '', api: API_BASE_URL }]
}

/** The API origins the admin site talks to, for preconnect hints. */
export const adminApiOrigins = () => [...new Set(adminEnvs().map(e => { try { return new URL(e.api).origin } catch { return '' } }).filter(Boolean))]

// Google returns to /auth/callback/, which is the console only on the admin build.
export const googleEnabled = () => !!GOOGLE_CLIENT_ID && process.env.NEXT_PUBLIC_ADMIN_SITE === 'true'
const callbackUrl = () => location.origin + asset('/auth/callback/')

// ---- sessions (per environment, on this device only) -----------------------

const key = (env: string, what: string) => `citely.admin.${env}.${what}`
const read = (k: string) => { try { return localStorage.getItem(k) } catch { return null } }
const write = (k: string, v: string | null) => { try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v) } catch { /* private browsing */ } }

// The console signs in to several environments' APIs from its own site, so it keeps the Bearer token
// (the API's cookie belongs to the workspace sites). It lives in this tab's sessionStorage, not
// localStorage: it ends with the tab. A token an earlier version left in localStorage moves here once.
const sread = (k: string) => { try { return sessionStorage.getItem(k) } catch { return null } }
const swrite = (k: string, v: string | null) => { try { v === null ? sessionStorage.removeItem(k) : sessionStorage.setItem(k, v) } catch { /* private browsing */ } }
const setToken = (env: string, v: string | null) => { swrite(key(env, 'token'), v); write(key(env, 'token'), null) }

// The Bearer token of an environment that keeps one (hack, and this site's own API in tests). Cookie environments never reach this.
const bearerFor = (env: string) => {
  const legacy = read(key(env, 'token'))
  if (legacy) setToken(env, legacy)
  const t = sread(key(env, 'token'))
  if (!t) return null
  try {
    const exp = JSON.parse(atob(t.split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))).exp
    if (exp * 1000 <= Date.now()) { setToken(env, null); return null }
  } catch { return null }
  return t
}
// Whether this tab is signed in to the environment. A cookie environment keeps no token in the page: a non-secret
// flag says a sign-in finished, a token an earlier version left in localStorage is removed, and the API's own
// answer (a 401 in call()) ends the session when the cookie has expired.
export const hasSession = (env: string) => {
  if (!usesCookie(env)) return !!bearerFor(env)
  write(key(env, 'token'), null)
  return sread(key(env, 'signedin')) === '1'
}
// The console listens here: every end of a session (any 401 from the API, or signing out) reaches it in this one place.
const signedOutListeners = new Set<(env: string) => void>()
export const onSignedOut = (fn: (env: string) => void) => { signedOutListeners.add(fn); return () => { signedOutListeners.delete(fn) } }
export const signOutOf = (env: string) => {
  setToken(env, null); swrite(key(env, 'signedin'), null); swrite(key(env, 'ok'), null); write(key(env, 'email'), null); forgetEnv(env)
  bumpSessionEpoch(env)
  for (const fn of signedOutListeners) fn(env)
}
/** Ends the console's session on the API (a cookie environment has its own logout, which never touches the
 *  workspace's session), then here. A session the server already ended counts as signed out, not as an error. */
export const logoutOf = async (env: AdminEnv) => {
  try { await call(env, usesCookie(env.id) ? '/admin/session/logout' : '/auth/logout', { method: 'POST' }) }
  catch (e) { if (!(e instanceof AdminError && e.status === 401)) throw e }
  signOutOf(env.id)
}
export const emailFor = (env: string) => read(key(env, 'email'))

// ---- requests ---------------------------------------------------------------

export class AdminError extends Error {
  // `key` and `errors` come from a 422 on a plan, override or ledger request: which setting (or "reason") was refused, and every refused key's message.
  constructor(public status: number | null, message: string, public key?: string, public errors?: Record<string, string>) { super(message) }
}

async function call<T>(env: AdminEnv, path: string, init: { method?: string; body?: unknown; form?: FormData; auth?: boolean; timeout?: number; signal?: AbortSignal } = {}): Promise<T> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), init.timeout ?? 30_000)
  // The caller can cancel (a view that moved on): the request stops and its AbortError reaches the caller, never a message.
  const cancel = () => controller.abort()
  init.signal?.addEventListener('abort', cancel)
  const epoch = sessionEpoch(env.id)
  const headers: Record<string, string> = {}
  const auth = requestAuth(env.id, init.auth !== false && !usesCookie(env.id) ? bearerFor(env.id) : null)
  Object.assign(headers, auth.headers)
  if (init.body !== undefined) headers['Content-Type'] = 'application/json'
  if (env.id === 'dev') Object.assign(headers, withDevKey({}))   // the dev API is locked; never sent to prod or hack
  let response: Response
  try {
    response = await fetch(env.api + path, { method: init.method ?? 'GET', headers, signal: controller.signal, credentials: auth.credentials as RequestCredentials,
      body: init.form ?? (init.body !== undefined ? JSON.stringify(init.body) : undefined) })
  } catch (e) {
    if (init.signal?.aborted) throw e
    throw new AdminError(null, `Couldn't reach ${env.name}'s server. Check your connection and try again.`)
  } finally { clearTimeout(timer); init.signal?.removeEventListener('abort', cancel) }
  let data: any = null
  try { data = await response.json() } catch { /* empty body */ }
  if (!response.ok) {
    // The session this request was sent with has ended: sign out here too (only if no newer sign-in replaced it).
    if (response.status === 401 && init.auth !== false && sessionEpoch(env.id) === epoch) signOutOf(env.id)
    const detail = typeof data?.detail === 'string' ? data.detail : `HTTP ${response.status}`
    throw new AdminError(response.status, detail, typeof data?.key === 'string' ? data.key : undefined,
      data?.errors && typeof data.errors === 'object' ? data.errors : undefined)
  }
  // A change (approve, save limits, delete…) can alter any of this
  // environment's views: keep showing them, but load each afresh on its next view.
  if ((init.method ?? 'GET') !== 'GET' && init.auth !== false) markStale(env.id)
  return data as T
}

// ---- shared answers ---------------------------------------------------------
// What the console has loaded, per environment and view ("dev:overview"), for
// this tab. A view shows its last answer at once while it refreshes; identical
// requests in flight are one request (the signed-in check and the Overview
// share theirs); and the background prefetch fills it for the other signed-in
// environments, so switching to one shows its data without waiting.

type Entry = { data?: unknown; at?: number; pending?: Promise<unknown>; seq: number }
const store = new Map<string, Entry>()

/** An answer this young is used as it is: no request (it was just prefetched). */
export const FRESH_MS = 15_000

export function cached<T>(key: string): { data: T; at: number } | undefined {
  const e = store.get(key)
  return e && e.at !== undefined ? { data: e.data as T, at: e.at } : undefined
}

/** The answer for `key`: the request already in flight for it, or the stored
 *  answer if it is younger than maxAgeMs, or a new request. `force` always
 *  sends a new request (after a change); a slower, older one then can't
 *  overwrite its answer. */
export function load<T>(key: string, fetcher: () => Promise<T>, { maxAgeMs = 0, force = false } = {}): Promise<T> {
  const e = store.get(key) ?? { seq: 0 }
  if (!force && e.pending) return e.pending as Promise<T>
  if (!force && e.at !== undefined && Date.now() - e.at < maxAgeMs) return Promise.resolve(e.data as T)
  const seq = e.seq + 1
  const pending = fetcher().then(data => {
    const now = store.get(key)
    if (now && now.seq === seq) store.set(key, { data, at: Date.now(), seq })
    return data
  }, err => {
    const now = store.get(key)
    if (now && now.seq === seq) store.set(key, { data: now.data, at: now.at, seq })
    throw err
  })
  store.set(key, { data: e.data, at: e.at, pending, seq })
  return pending
}

/** Store an answer the page already has (a save's reply, a longer list). */
export function remember(key: string, data: unknown) {
  const e = store.get(key)
  store.set(key, { data, at: Date.now(), seq: (e?.seq ?? 0) + 1 })
}

/** Everything of one environment loads afresh next time (still shown meanwhile). */
export function markStale(envId: string) {
  for (const [k, e] of store) if (k.startsWith(envId + ':') && e.at !== undefined) store.set(k, { ...e, at: 0 })
}

/** Signed out of an environment: nothing of it stays on this page. */
export function forgetEnv(envId: string) {
  for (const k of [...store.keys()]) if (k.startsWith(envId + ':')) store.delete(k)
}

// ---- sign-in ----------------------------------------------------------------

export type SignInStep = { done: true } | { done: false; ticket: string; sentTo: string }

function finish(env: AdminEnv, r: any): SignInStep {
  if (r.code_required && r.ticket) return { done: false, ticket: r.ticket, sentTo: r.sent_to || r.email }
  if (usesCookie(env.id)) { swrite(key(env.id, 'signedin'), '1'); setToken(env.id, null) }   // the cookie holds the session
  else {
    if (!r.access_token) throw new AdminError(null, 'Sign-in did not complete.')
    setToken(env.id, r.access_token)
  }
  write(key(env.id, 'email'), r.email)
  write(key(env.id, 'trusted'), null)
  bumpSessionEpoch(env.id)
  return { done: true }
}

export async function signIn(env: AdminEnv, email: string, password: string): Promise<SignInStep> {
  return finish(env, await call(env, '/auth/login', { method: 'POST', auth: false, body: { email, password } }))
}

export async function enterCode(env: AdminEnv, ticket: string, code: string, trust: boolean): Promise<SignInStep> {
  return finish(env, await call(env, '/auth/login-code', { method: 'POST', auth: false, body: { ticket, code, trust_browser: trust, browser_label: 'Admin console' } }))
}

export const resendCode = (env: AdminEnv, ticket: string) =>
  call<{ ticket: string; sent_to: string }>(env, '/auth/login-code/resend', { method: 'POST', auth: false, body: { ticket } })

/** Google sign-in for one environment: the provider's code is exchanged by
 *  that environment's server (it can be used once). */
export function googleUrl(env: AdminEnv): string {
  const state = 'admin:' + env.id + ':' + crypto.randomUUID()
  try { sessionStorage.setItem('citely.admin.oauth', state) } catch { /* private browsing */ }
  const url = new URL('https://accounts.google.com/o/oauth2/v2/auth')
  url.search = new URLSearchParams({ client_id: GOOGLE_CLIENT_ID, redirect_uri: callbackUrl(), state,
    scope: 'openid email profile', response_type: 'code' }).toString()
  return url.href
}

export async function googleCallback(params: URLSearchParams): Promise<{ env: AdminEnv; step: SignInStep } | null> {
  const state = params.get('state') || '', code = params.get('code')
  if (!state.startsWith('admin:') || !code) return null
  let stored = null
  try { stored = sessionStorage.getItem('citely.admin.oauth'); sessionStorage.removeItem('citely.admin.oauth') } catch { /* */ }
  if (stored !== state) throw new AdminError(null, 'Sign-in state did not match. Please start again.')
  const env = adminEnvs().find(e => e.id === state.split(':')[1])
  if (!env) throw new AdminError(null, 'Unknown environment.')
  const r = await call(env, '/auth/google/callback', { method: 'POST', auth: false,
    body: { code, redirect_uri: callbackUrl() } })
  return { env, step: finish(env, r) }
}

// ---- admin API ----------------------------------------------------------------

/** The site-wide daily limits as they stand today, per kind (upload, question). */
export type SharedToday = Record<string, { used: number; limit: number; left: number }>

export function sharedNote(shared?: SharedToday): string {
  if (!shared) return ''
  const parts = []
  if (shared.question?.used > 0) parts.push(`${shared.question.left} question points`)
  if (shared.upload?.used > 0) parts.push(`${shared.upload.left} uploads`)
  return parts.length ? ` Today's shared pool has ${parts.join(' and ')} left.` : ''
}

export type PlanRow = { id: string; name: string; visible: boolean; sort_order: number; values: Record<string, any> }
export type WorkspaceEntitlements = { plan: string | null; effective: Record<string, any>; overrides: Record<string, { value: any; reason: string; set_by: string; set_at: string }> }
export type LedgerRow = { day: string; feature: string; entries: number; credits: number; input_tokens: number; output_tokens: number; estimated_micro_usd: number }
export type Ledger = { rows: LedgerRow[]; today: { credits: number; estimated_micro_usd: number }; month: { credits: number; estimated_micro_usd: number } }
export type SafetySwitch = { scope_kind: string; scope_id: string; label: string; reason: string; changed_by: string; changed_at: string }
export type SafetyKey = { name: string; label: string; rotated_on: string | null; age_days: number | null; overdue: boolean }
export type Safety = {
  budget: { configured: boolean; state: string; since: string | null; warning_percent: number; pause_percent: number; day_percent: number; month_percent: number }
  switches: SafetySwitch[]; keys: SafetyKey[]; features: { id: string; label: string }[]; plans: { id: string; label: string }[]
}
const enc = encodeURIComponent

export const api = {
  // A sleeping server takes ~30 s to answer; pass a longer timeout to wait for it.
  health: (env: AdminEnv, timeout = 15_000) => call<any>(env, '/health', { auth: false, timeout }),
  overview: (env: AdminEnv) => call<any>(env, '/admin/overview'),
  users: (env: AdminEnv, q: { query?: string; status?: string; offset?: number }) =>
    call<{ total: number; items: any[] }>(env, '/admin/users?' + new URLSearchParams(
      Object.entries({ query: q.query || '', status: q.status || '', offset: String(q.offset || 0), limit: '50' }).filter(([, v]) => v !== '') as [string, string][])),
  user: (env: AdminEnv, id: string) => call<any>(env, '/admin/users/' + encodeURIComponent(id)),
  setStatus: (env: AdminEnv, id: string, action: string, reason?: string) =>
    call<any>(env, `/admin/users/${encodeURIComponent(id)}/status`, { method: 'POST', body: { action, ...(reason ? { reason } : {}) } }),
  deleteUser: (env: AdminEnv, id: string, confirm: string) =>
    call<any>(env, `/admin/users/${encodeURIComponent(id)}/delete`, { method: 'POST', body: { confirm } }),
  passwordReset: (env: AdminEnv, id: string) => call<any>(env, `/admin/users/${encodeURIComponent(id)}/password-reset`, { method: 'POST' }),
  resetUsage: (env: AdminEnv, id: string, reason: string) => call<{ id: string; email: string; cleared: any; shared?: SharedToday }>(env, `/admin/users/${encodeURIComponent(id)}/reset-usage`, { method: 'POST', body: { reason, operation_id: crypto.randomUUID() } }),
  resetToday: (env: AdminEnv, reason: string) => call<{ cleared: Record<string, number>; shared: SharedToday }>(env, '/admin/limits/reset-today', { method: 'POST', body: { reason, operation_id: crypto.randomUUID() } }),
  revokeBrowsers: (env: AdminEnv, id: string) => call<any>(env, `/admin/users/${encodeURIComponent(id)}/revoke-browsers`, { method: 'POST' }),
  demoRequests: (env: AdminEnv) => call<{ items: any[] }>(env, '/admin/demo-requests'),
  approveRequest: (env: AdminEnv, id: string) => call<any>(env, `/admin/demo-requests/${encodeURIComponent(id)}/approve`, { method: 'POST' }),
  events: (env: AdminEnv, q: { type?: string; user_id?: string; before_id?: number }, signal?: AbortSignal) =>
    call<{ items: any[] }>(env, '/admin/events?' + new URLSearchParams(
      Object.entries({ type: q.type === 'group:audit' ? '' : q.type || '', group: q.type === 'group:audit' ? 'audit' : '', user_id: q.user_id || '', before_id: q.before_id ? String(q.before_id) : '', limit: '50' }).filter(([, v]) => v !== '') as [string, string][]), { signal }),
  database: (env: AdminEnv) => call<any>(env, '/admin/database'),
  // Documents the classifiers could not tag (failed = outages used up the retries; uncategorized = nothing fit), and the admin's retry.
  categorization: (env: AdminEnv) => call<{ counts: Record<string, number>; items: any[] }>(env, '/admin/categorization'),
  retryCategorization: (env: AdminEnv, documentIds?: string[]) => call<{ queued: number }>(env, '/admin/categorization/retry', { method: 'POST', body: documentIds ? { document_ids: documentIds } : {} }),
  // Admin notifications: the address (masked), recent outcomes, failures; with testId, how that test went.
  notifications: (env: AdminEnv, testId?: string) => call<any>(env, '/admin/notifications' + (testId ? '?test_id=' + encodeURIComponent(testId) : '')),
  testNotification: (env: AdminEnv) => call<{ test_id: string; state: string; recipient: string | null }>(env, '/admin/notifications/test', { method: 'POST' }),
  testAlert: (env: AdminEnv) => call<{ test_id: string; state: string; recipient: string | null }>(env, '/admin/notifications/test-alert', { method: 'POST' }),
  server: (env: AdminEnv) => call<any>(env, '/admin/server'),
  uptime: (env: AdminEnv) => call<any>(env, '/admin/uptime', { timeout: 40_000 }),
  uptimeCheck: (env: AdminEnv) => call<any>(env, '/admin/uptime/check', { method: 'POST', timeout: 40_000 }),
  traffic: (env: AdminEnv, days: number) => call<any>(env, '/admin/traffic?days=' + days, { timeout: 40_000 }),
  // Plans, per-workspace entitlements and the ledger (docs/EPIC3-3.2-API.md "Admin"). Every change carries the admin's reason.
  plans: (env: AdminEnv) => call<PlanRow[]>(env, '/admin/plans'),
  savePlan: (env: AdminEnv, id: string, values: Record<string, any>, reason: string) =>
    call<PlanRow>(env, `/admin/plans/${enc(id)}`, { method: 'PUT', body: { values, reason } }),
  workspaceEntitlements: (env: AdminEnv, id: string) => call<WorkspaceEntitlements>(env, `/admin/workspaces/${enc(id)}/entitlements`),
  setOverride: (env: AdminEnv, id: string, key: string, value: any, reason: string) =>
    call<WorkspaceEntitlements>(env, `/admin/workspaces/${enc(id)}/overrides/${enc(key)}`, { method: 'PUT', body: { value, reason } }),
  clearOverride: (env: AdminEnv, id: string, key: string, reason: string) =>
    call<WorkspaceEntitlements>(env, `/admin/workspaces/${enc(id)}/overrides/${enc(key)}?reason=${enc(reason)}`, { method: 'DELETE' }),
  setWorkspacePlan: (env: AdminEnv, id: string, planId: string, reason: string) =>
    call<WorkspaceEntitlements>(env, `/admin/workspaces/${enc(id)}/plan`, { method: 'PUT', body: { plan_id: planId, reason } }),
  ledger: (env: AdminEnv, q: { workspace_id?: string; feature?: string; day?: string }) =>
    call<Ledger>(env, '/admin/ledger?' + new URLSearchParams(Object.entries(q).filter(([, v]) => v) as [string, string][])),
  // Platform safety (story 3.3): the budget state, the kill switches that are on, the key rotation dates. A change answers with the new whole view.
  safety: (env: AdminEnv) => call<Safety>(env, '/admin/safety'),
  setSwitch: (env: AdminEnv, body: Record<string, unknown>) => call<Safety>(env, '/admin/safety/switch', { method: 'PUT', body }),
  recordKey: (env: AdminEnv, body: Record<string, unknown>) => call<Safety>(env, '/admin/safety/key', { method: 'PUT', body }),
  samples: (env: AdminEnv) => call<{ items: any[] }>(env, '/admin/samples'),
  addSample: (env: AdminEnv, file: File) => { const f = new FormData(); f.append('file', file); return call<any>(env, '/admin/samples', { method: 'POST', form: f, timeout: 180_000 }) },
  renameSample: (env: AdminEnv, id: string, name: string) => call<any>(env, `/admin/samples/${encodeURIComponent(id)}/rename`, { method: 'POST', body: { name } }),
  deleteSample: (env: AdminEnv, id: string) => call<any>(env, `/admin/samples/${encodeURIComponent(id)}/delete`, { method: 'POST' }),
}
