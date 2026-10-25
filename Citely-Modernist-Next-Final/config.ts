// Single source of truth for anything environment- or endpoint-shaped.
// Pointing the app at a different backend must only require changing
// NEXT_PUBLIC_API_BASE_URL — nothing here is duplicated elsewhere.

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/+$/, '') || 'http://localhost:8000'

export const SITE_URL =
  process.env.NEXT_PUBLIC_SITE_URL?.replace(/\/+$/, '') ||
  'https://vaibhavgit5048.github.io/private-rag-core'

export const REPO_URL =
  'https://github.com/VaibhavGIT5048/private-rag-core'

// GitHub Pages serves this app from a subpath; a plain `<video src="/x.mp4">`
// or similar literal string is NOT rewritten for that the way next/image is,
// so any reference to a file under public/ must go through this helper.
export const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH?.replace(/\/+$/, '') ?? ''
export function asset(path: string): string {
  return `${BASE_PATH}${path.startsWith('/') ? path : `/${path}`}`
}

// OAuth client IDs are public by design — they identify the app to the
// provider and appear in the redirect URL anyway. The *secrets* live only on
// the backend, which is what performs the code-for-token exchange.
// The hackathon environment approves every new account at once, so it has no
// demo-request flow: those links become "create an account" (set in its build).
export const OPEN_SIGNUP = process.env.NEXT_PUBLIC_OPEN_SIGNUP === 'true'

export const GITHUB_CLIENT_ID = process.env.NEXT_PUBLIC_GITHUB_CLIENT_ID || ''
export const GOOGLE_CLIENT_ID = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID || ''

// Must match exactly what is registered with GitHub and Google — a trailing
// slash difference is enough to fail with redirect_uri_mismatch. Derived from
// SITE_URL so dev and prod each get their own without extra configuration.
export const AUTH_CALLBACK_URL = `${SITE_URL}/auth/callback/`

// Header for an optional user-supplied OpenAI key. Stored client-side only and
// sent per request — never persisted server-side. Swaps the CHAT model only;
// embeddings always stay on the backend's default, since a document's vectors
// are permanently tied to whichever model indexed them.
export const BYO_OPENAI_KEY_HEADER = 'X-OpenAI-Api-Key'

export const ROUTES = {
  health: '/health',
  ready: '/ready',
  warmup: '/warmup',
  ingest: '/ingest',
  ingestAsync: '/ingest/async',
  ingestJob: (id: string) => `/ingest/jobs/${encodeURIComponent(id)}`,
  query: '/query',
  documents: '/documents',
  document: (id: string) => `/documents/${encodeURIComponent(id)}`,
  documentHistory: (id: string) => `/documents/${encodeURIComponent(id)}/history`,
  authGithub: '/auth/github/callback',
  authGoogle: '/auth/google/callback',
  authSignup: '/auth/signup',
  authVerifyOtp: '/auth/verify-otp',
  authResendOtp: '/auth/resend-otp',
  authLogin: '/auth/login',
  authLoginCode: '/auth/login-code',
  authLoginCodeResend: '/auth/login-code/resend',
  me: '/me',
  trustedBrowsers: '/me/trusted-browsers',
  signOutEverywhere: '/me/sign-out-everywhere',
  presence: '/me/presence',
  authAcceptPrivacyPolicy: '/auth/accept-privacy-policy',
  authRequestPasswordReset: '/auth/request-password-reset',
  authResetPassword: '/auth/reset-password',
  accessApproval: '/access/approval',
} as const

// /health is cheap (server-side cached) but crosses the network; ingest runs one
// embedding call per chunk and legitimately takes minutes on a real PDF.
export const TIMEOUTS = {
  health: 8_000,
  // Auth calls (sign-in, sign-up, OTP, OAuth callback, privacy-policy
  // acceptance) can send an email or hash a password; a few seconds is normal.
  auth: 30_000,
  query: 120_000,
  // Sending a file to /ingest/async (which answers as soon as the file has
  // arrived). Sized for a 50 MB upload on a slow connection.
  upload: 300_000,
  ingest: 600_000,
  // How long to keep quietly retrying a server that doesn't answer before
  // saying it is down (lib/reach.ts): covers a restart during a deploy.
  reach: 30_000,
} as const

export const INGEST_DEFAULTS = {
  chunkSize: 1000,
  chunkOverlap: 150,
  qualityThreshold: 4.0,
  topK: 4,
} as const

// Mirrors the backend parser router's supported extensions.
export const ACCEPTED_EXTENSIONS = [
  '.pdf', '.txt', '.md', '.csv', '.json',
  '.docx', '.pptx', '.xlsx',
  '.png', '.jpg', '.jpeg', '.webp',
] as const

export const STORAGE_KEYS = {
  theme: 'rag.theme',
  pipelineOpen: 'rag.pipelineOpen',
  hasConnected: 'rag.hasConnected',
  byoOpenAiKey: 'rag.byoOpenAiKey',
  jwt: 'rag.jwt',
  user: 'rag.user',
  // Which provider started an OAuth round-trip, checked against the `state`
  // returned by the provider to defend against CSRF.
  oauthState: 'rag.oauthState',
  // Browsers this device has trusted to skip the sign-in code, per account.
  trustedBrowsers: 'citely.trusted-browsers.v1',
  // This browser's presence id (one per browser, so signing out ends every
  // tab of it), and when a workspace tab here last reached the server.
  presenceBrowser: 'citely.presence-browser',
  presenceContact: 'citely.presence-contact',
} as const
