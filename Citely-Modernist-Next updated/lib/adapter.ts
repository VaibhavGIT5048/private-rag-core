import * as api from './api'
import {
  AUTH_CALLBACK_URL,
  GITHUB_CLIENT_ID,
  GOOGLE_CLIENT_ID,
  STORAGE_KEYS,
  siteConfig,
} from './config'
import type { AuthTokenResponse } from './types'

export type Session = {
  user: { id: string; email: string };
  acceptedPrivacyVersion?: string;
};
export type Document = {
  id: string;
  filename: string;
  ingested_at: string;
  pages: number | null;
  indexed_chunks: number | null;
};
export type Source = {
  source: string;
  page: number | string | null;
  score: number | null;
  content: string;
  chunk_id?: number | string | null;
};
export type Turn = {
  id: string;
  question: string;
  answer?: string;
  sources: Source[];
  pending: boolean;
  error?: string;
  model?: string;
  requestId?: string;
  createdAt?: string;
};
export type UploadStatus = {
  name: string;
  progress: number;
  status: string;
  error?: string;
};
export interface CitelyAdapter {
  session(): Promise<Session | null>;
  connectivity(): Promise<"online" | "offline" | "unconfigured">;
  signIn(email: string, password: string): Promise<Session>;
  signUp(email: string, password: string): Promise<void>;
  signOut(): Promise<void>;
  oauthStart(provider: "google" | "github"): Promise<string>;
  oauthCallback(query: URLSearchParams): Promise<Session>;
  verifyEmail(email: string, code: string): Promise<Session>;
  resendCode(email: string): Promise<void>;
  forgotPassword(email: string): Promise<void>;
  resetPassword(email: string, token: string, password: string): Promise<void>;
  acceptPrivacy(version: string): Promise<Session>;
  documents(): Promise<Document[]>;
  deleteDocument(id: string): Promise<void>;
  history(id: string): Promise<Turn[]>;
}
export class IntegrationRequired extends Error {
  constructor() {
    super("Connect the existing backend adapter to use this action.");
  }
}

type StoredUser = { id: string; email: string; privacyPolicyAccepted: boolean }

function toSession(user: StoredUser): Session {
  return {
    user: { id: user.id, email: user.email },
    acceptedPrivacyVersion: user.privacyPolicyAccepted ? siteConfig.privacyVersion : undefined,
  }
}

function readStoredSession(): Session | null {
  if (typeof window === 'undefined') return null
  try {
    const token = localStorage.getItem(STORAGE_KEYS.jwt)
    const raw = localStorage.getItem(STORAGE_KEYS.user)
    if (!token || !raw) return null
    return toSession(JSON.parse(raw) as StoredUser)
  } catch {
    return null
  }
}

function persist(token: AuthTokenResponse): Session {
  const user: StoredUser = {
    id: token.user_id,
    email: token.email,
    privacyPolicyAccepted: token.privacy_policy_accepted,
  }
  try {
    localStorage.setItem(STORAGE_KEYS.jwt, token.access_token)
    localStorage.setItem(STORAGE_KEYS.user, JSON.stringify(user))
  } catch {
    // Private browsing: the session works for this tab but won't survive a reload.
  }
  return toSession(user)
}

function message(e: unknown, fallback: string): string {
  if (e instanceof api.ApiError) return e.detail || fallback
  if (e instanceof Error) return e.message || fallback
  return fallback
}

export const adapter: CitelyAdapter = {
  session: async () => readStoredSession(),

  connectivity: async () => {
    try {
      await api.getHealth(undefined, false)
      return 'online'
    } catch {
      return 'offline'
    }
  },

  signIn: async (email, password) => {
    try {
      return persist(await api.signInEmail(email, password))
    } catch (e) {
      throw new Error(message(e, 'Sign in failed.'))
    }
  },

  signUp: async (email, password) => {
    try {
      await api.signUpEmail(email, password)
    } catch (e) {
      throw new Error(message(e, 'Sign up failed.'))
    }
  },

  signOut: async () => {
    try {
      localStorage.removeItem(STORAGE_KEYS.jwt)
      localStorage.removeItem(STORAGE_KEYS.user)
    } catch {
      /* ignore */
    }
  },

  oauthStart: async (provider) => {
    const clientId = provider === 'github' ? GITHUB_CLIENT_ID : GOOGLE_CLIENT_ID
    if (!clientId) {
      throw new Error(
        `${provider === 'github' ? 'GitHub' : 'Google'} sign-in isn't configured for this deployment.`,
      )
    }
    // `state` does double duty: CSRF defence, and it tells the shared callback
    // route which provider to exchange the code with.
    const state = `${provider}:${crypto.randomUUID()}`
    try {
      sessionStorage.setItem(STORAGE_KEYS.oauthState, state)
    } catch {
      /* private browsing — the callback falls back to parsing the prefix */
    }
    return provider === 'github'
      ? `https://github.com/login/oauth/authorize?client_id=${encodeURIComponent(clientId)}` +
          `&redirect_uri=${encodeURIComponent(AUTH_CALLBACK_URL)}&scope=read:user%20user:email&state=${encodeURIComponent(state)}`
      : `https://accounts.google.com/o/oauth2/v2/auth?client_id=${encodeURIComponent(clientId)}` +
          `&redirect_uri=${encodeURIComponent(AUTH_CALLBACK_URL)}&response_type=code` +
          `&scope=${encodeURIComponent('openid email profile')}&state=${encodeURIComponent(state)}`
  },

  oauthCallback: async (query) => {
    const code = query.get('code')
    const state = query.get('state') ?? ''
    const providerError = query.get('error_description') ?? query.get('error')
    if (providerError) throw new Error(providerError)
    if (!code) throw new Error('No authorization code was returned.')

    let stored: string | null = null
    try {
      stored = sessionStorage.getItem(STORAGE_KEYS.oauthState)
      sessionStorage.removeItem(STORAGE_KEYS.oauthState)
    } catch {
      /* private browsing */
    }
    if (stored && stored !== state) {
      throw new Error('Sign-in state did not match. Please start again.')
    }
    const provider = state.split(':')[0] === 'google' ? 'google' : 'github'
    try {
      const token =
        provider === 'google'
          ? await api.signInWithGoogle(code, AUTH_CALLBACK_URL)
          : await api.signInWithGithub(code)
      return persist(token)
    } catch (e) {
      throw new Error(message(e, 'Sign-in failed. Please try again.'))
    }
  },

  verifyEmail: async (email, code) => {
    try {
      return persist(await api.verifyOtp(email, code))
    } catch (e) {
      throw new Error(message(e, 'Verification failed.'))
    }
  },

  resendCode: async (email) => {
    try {
      await api.resendOtp(email)
    } catch (e) {
      throw new Error(message(e, 'Could not resend the code.'))
    }
  },

  forgotPassword: async (email) => {
    // Enumeration-safe on the backend: this call does not distinguish unknown
    // or OAuth-only addresses, so the UI response is uniform by construction.
    await api.requestPasswordReset(email)
  },

  resetPassword: async (email, token, password) => {
    try {
      await api.resetPassword(email, token, password)
    } catch (e) {
      throw new Error(message(e, 'Could not reset your password.'))
    }
  },

  acceptPrivacy: async () => {
    try {
      const result = await api.acceptPrivacyPolicy()
      const current = readStoredSession()
      if (!current) throw new Error('You have been signed out.')
      try {
        const raw = localStorage.getItem(STORAGE_KEYS.user)
        const user = raw ? (JSON.parse(raw) as StoredUser) : null
        if (user) {
          user.privacyPolicyAccepted = true
          localStorage.setItem(STORAGE_KEYS.user, JSON.stringify(user))
        }
      } catch {
        /* ignore */
      }
      return { ...current, acceptedPrivacyVersion: result.privacy_policy_version }
    } catch (e) {
      throw new Error(message(e, 'Could not record your acceptance.'))
    }
  },

  documents: async () => {
    try {
      return await api.listDocuments()
    } catch (e) {
      throw new Error(message(e, 'Could not load your documents.'))
    }
  },

  deleteDocument: async (id) => {
    try {
      await api.deleteDocument(id)
    } catch (e) {
      throw new Error(message(e, 'Could not delete the document.'))
    }
  },

  history: async (id) => {
    try {
      const turns = await api.getChatHistory(id)
      return turns.map((t) => ({
        id: t.id,
        question: t.question,
        answer: t.answer,
        sources: t.sources,
        pending: false,
        createdAt: t.created_at,
      }))
    } catch (e) {
      throw new Error(message(e, 'Could not load this conversation.'))
    }
  },
};
