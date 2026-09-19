// The only place in this project that calls fetch against the Citely backend.

import { API_BASE_URL, ROUTES, STORAGE_KEYS, TIMEOUTS } from './config'
import type {
  AuthTokenResponse,
  ChatTurnSummary,
  DocumentSummary,
  HealthStatus,
} from './types'

export class ApiError extends Error {
  readonly status: number | null
  readonly detail: string

  constructor(status: number | null, detail: string) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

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

export function getToken(): string | null {
  if (typeof window === 'undefined') return null
  try {
    return localStorage.getItem(STORAGE_KEYS.jwt)
  } catch {
    return null
  }
}

function clearSession() {
  try {
    localStorage.removeItem(STORAGE_KEYS.jwt)
    localStorage.removeItem(STORAGE_KEYS.user)
  } catch {
    /* private browsing */
  }
}

async function request<T>(path: string, opts: RequestOptions): Promise<T> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), opts.timeout)
  const onExternalAbort = () => controller.abort()
  opts.signal?.addEventListener('abort', onExternalAbort)

  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: opts.method ?? 'GET',
      body: opts.body,
      headers: opts.headers,
      signal: controller.signal,
    })
  } catch (err) {
    const aborted = err instanceof DOMException && err.name === 'AbortError'
    throw new ApiError(
      null,
      aborted
        ? `Request timed out after ${Math.round(opts.timeout / 1000)}s`
        : 'Could not reach the backend. It may be waking up — try again in a moment.',
    )
  } finally {
    clearTimeout(timer)
    opts.signal?.removeEventListener('abort', onExternalAbort)
  }

  let payload: unknown = null
  try {
    payload = await response.json()
  } catch {
    // Some error paths return an empty body.
  }

  if (!response.ok) {
    const bodyRecord = (payload ?? {}) as Record<string, unknown>
    if (response.status === 401 && !opts.skipAuthRedirect) clearSession()
    const detail =
      typeof bodyRecord.detail === 'string'
        ? bodyRecord.detail
        : `HTTP ${response.status} ${response.statusText}`.trim()
    throw new ApiError(response.status, detail)
  }

  return payload as T
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const token = getToken()
  return token ? { ...extra, Authorization: `Bearer ${token}` } : { ...extra }
}

const jsonHeaders = { 'Content-Type': 'application/json' }

export function getHealth(signal?: AbortSignal, cold = false) {
  return request<HealthStatus>(ROUTES.health, {
    timeout: cold ? TIMEOUTS.healthCold : TIMEOUTS.health,
    signal,
  })
}

export function warmup() {
  return request<{ status: string }>(ROUTES.warmup, {
    method: 'POST',
    timeout: TIMEOUTS.healthCold,
  }).catch(() => null)
}

export function signUpEmail(email: string, password: string) {
  return request<{ detail: string }>(ROUTES.authSignup, {
    method: 'POST', headers: jsonHeaders, body: JSON.stringify({ email, password }),
    timeout: TIMEOUTS.auth, skipAuthRedirect: true,
  })
}

export function verifyOtp(email: string, code: string) {
  return request<AuthTokenResponse>(ROUTES.authVerifyOtp, {
    method: 'POST', headers: jsonHeaders, body: JSON.stringify({ email, code }),
    timeout: TIMEOUTS.auth, skipAuthRedirect: true,
  })
}

export function resendOtp(email: string) {
  return request<{ detail: string }>(ROUTES.authResendOtp, {
    method: 'POST', headers: jsonHeaders, body: JSON.stringify({ email }),
    timeout: TIMEOUTS.auth, skipAuthRedirect: true,
  })
}

export function requestPasswordReset(email: string) {
  return request<{ detail: string }>(ROUTES.authRequestPasswordReset, {
    method: 'POST', headers: jsonHeaders, body: JSON.stringify({ email }),
    timeout: TIMEOUTS.auth, skipAuthRedirect: true,
  })
}

export function resetPassword(email: string, token: string, newPassword: string) {
  return request<{ detail: string }>(ROUTES.authResetPassword, {
    method: 'POST', headers: jsonHeaders,
    body: JSON.stringify({ email, token, new_password: newPassword }),
    timeout: TIMEOUTS.auth, skipAuthRedirect: true,
  })
}

export function signInEmail(email: string, password: string) {
  return request<AuthTokenResponse>(ROUTES.authLogin, {
    method: 'POST', headers: jsonHeaders, body: JSON.stringify({ email, password }),
    timeout: TIMEOUTS.auth, skipAuthRedirect: true,
  })
}

export function signInWithGithub(code: string) {
  return request<AuthTokenResponse>(ROUTES.authGithub, {
    method: 'POST', headers: jsonHeaders, body: JSON.stringify({ code }),
    timeout: TIMEOUTS.auth, skipAuthRedirect: true,
  })
}

export function signInWithGoogle(code: string, redirectUri: string) {
  return request<AuthTokenResponse>(ROUTES.authGoogle, {
    method: 'POST', headers: jsonHeaders,
    // Google validates redirect_uri again at token exchange, so the backend
    // must be told the exact value the browser used.
    body: JSON.stringify({ code, redirect_uri: redirectUri }),
    timeout: TIMEOUTS.auth, skipAuthRedirect: true,
  })
}

export function acceptPrivacyPolicy() {
  return request<{ detail: string; privacy_policy_version: string }>(
    ROUTES.authAcceptPrivacyPolicy,
    { method: 'POST', headers: authHeaders(), timeout: TIMEOUTS.auth },
  )
}

export function listDocuments(signal?: AbortSignal) {
  return request<DocumentSummary[]>(ROUTES.documents, {
    headers: authHeaders(), timeout: TIMEOUTS.health, signal,
  })
}

export function getChatHistory(documentId: string, signal?: AbortSignal) {
  return request<ChatTurnSummary[]>(ROUTES.documentHistory(documentId), {
    headers: authHeaders(), timeout: TIMEOUTS.health, signal,
  })
}

export function deleteDocument(documentId: string) {
  return request<{ document_id: string; deleted: boolean }>(ROUTES.document(documentId), {
    method: 'DELETE', headers: authHeaders(), timeout: TIMEOUTS.health,
  })
}
