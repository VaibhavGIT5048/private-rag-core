import * as api from '@/services/api';
import { AUTH_CALLBACK_URL, BEARER_SESSION, GITHUB_CLIENT_ID, GOOGLE_CLIENT_ID, STORAGE_KEYS } from '@/config';
import type { AccountStatus, AuthTokenResponse } from '@/types/api';
import { ensureReachable, markServerReady } from './reach';
import { clearSnapshots } from './snapshot.mjs';
export type Session = { user: { id: string; email: string; status?: AccountStatus }; acceptedPrivacyVersion?: string };
/** A sign-in that still needs the code emailed to the account's address. */
export type CodeChallenge = { codeRequired: true; ticket: string; sentTo: string; email: string };
/** A password sign-in that waits for the link emailed to the account's address (opened on the device to sign in). */
export type LinkChallenge = { linkSent: true; ticket: string; sentTo: string; email: string };
export type SignInResult = Session | CodeChallenge | LinkChallenge;
export const needsCode = (r: SignInResult): r is CodeChallenge => 'codeRequired' in r;
export const needsLink = (r: SignInResult): r is LinkChallenge => 'linkSent' in r;
/** Where a signed-in account belongs: the workspace, or the review screen. */
export const landingFor = (s: Session) => (s.user.status && s.user.status !== 'approved' ? '/review' : '/home');

/** "Chrome on macOS": how this browser is listed under Trusted browsers. */
function browserLabel(): string {
 const ua = navigator.userAgent;
 const browser = /Edg\//.test(ua) ? 'Edge' : /Firefox\//.test(ua) ? 'Firefox' : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : 'Browser';
 const os = /iPhone|iPad/.test(ua) ? 'iOS' : /Android/.test(ua) ? 'Android' : /Mac OS X/.test(ua) ? 'macOS' : /Windows/.test(ua) ? 'Windows' : /Linux/.test(ua) ? 'Linux' : '';
 return os ? `${browser} on ${os}` : browser;
}
export type Connectivity = 'online' | 'degraded' | 'offline';
// The version the server says this account accepted, never a yes/no read as "this page's version".
type StoredUser = { id: string; email: string; status?: AccountStatus; acceptedPrivacyVersion?: string };
const asSession = (user: StoredUser): Session =>
 ({ user: { id: user.id, email: user.email, status: user.status }, acceptedPrivacyVersion: user.acceptedPrivacyVersion || undefined });
/** Who is signed in is the server's answer: GET /me (identity, status, whether the current policy is accepted)
 *  replaces this browser's stored record on every read. The record is only a cache for when the server can't
 *  be asked right now (every request then checks the session again); a refusal ends the session. */
export async function session(): Promise<Session | null> {
 try {
  // A token stored by an earlier version is traded once for the cookie. If the API cannot be reached it
  // stays stored for the next load, and the session below is not checked now.
  let reachable = true;
  try { await api.adoptStoredToken(); } catch { reachable = false; }
  const cached: StoredUser | null = JSON.parse(localStorage.getItem(STORAGE_KEYS.user) || 'null');
  if (!cached) return null;
  if (!reachable) return asSession(cached);
  let me;
  try { me = await api.getMe(); }
  catch (e) {
   if (e instanceof api.ApiError && (e.status === 401 || e.status === 403)) return null;   // request() already ended a 401
   return asSession(cached);
  }
  const user: StoredUser = { id: me.id, email: me.email, status: me.status, acceptedPrivacyVersion: me.accepted_privacy_policy_version || undefined };
  localStorage.setItem(STORAGE_KEYS.user, JSON.stringify(user));
  return asSession(user);
 } catch { return null; }
}
function store(payload: AuthTokenResponse): Session {
 if (BEARER_SESSION && !payload.access_token) throw Error('Sign-in did not complete. Please try again.');
 const user: StoredUser = { id: payload.user_id, email: payload.email, status: payload.status, acceptedPrivacyVersion: payload.accepted_privacy_policy_version || undefined };
 localStorage.setItem(STORAGE_KEYS.user, JSON.stringify(user));
 if (BEARER_SESSION) localStorage.setItem(STORAGE_KEYS.jwt, payload.access_token!);
 else localStorage.removeItem(STORAGE_KEYS.jwt);
 // Delete the JavaScript-readable trusted-device credential left by older builds.
 localStorage.removeItem('citely.trusted-browsers.v1');
 return asSession(user);
}
function finish(payload: AuthTokenResponse): SignInResult {
 if (payload.link_sent && payload.ticket)
  return { linkSent: true, ticket: payload.ticket, sentTo: payload.sent_to || payload.email, email: payload.email };
 if (payload.code_required && payload.ticket)
  return { codeRequired: true, ticket: payload.ticket, sentTo: payload.sent_to || payload.email, email: payload.email };
 return store(payload);
}
function endSession() {
 localStorage.removeItem(STORAGE_KEYS.jwt); localStorage.removeItem(STORAGE_KEYS.user); localStorage.removeItem('citely.trusted-browsers.v1'); clearSnapshots();
 window.dispatchEvent(new Event('rag:signed-out'));
}
/** The account another tab of this browser just stored (the record a finished sign-in writes), without asking the
 *  server: the page it leads to (/home) checks it with /me before showing anything. */
function storedSession(): Session | null {
 try { const user: StoredUser | null = JSON.parse(localStorage.getItem(STORAGE_KEYS.user) || 'null'); return user ? asSession(user) : null; }
 catch { return null; }
}
export const adapter = {
 session,
 storedSession,
 /** Reports `online | degraded | offline` through `report`. A server that
  *  doesn't answer at once is given the short quiet retry (a restart during
  *  a deploy) before it is called offline. */
 connectivity: async (report: (state: Connectivity) => void) => {
  try {
   const health = await api.getHealth();
   markServerReady();
   return report(health.readiness === 'degraded' ? 'degraded' : 'online');
  } catch { /* checked again below */ }
  try { await ensureReachable(); report('online'); }
  catch { report('offline'); }
 },
 signIn: async (email: string, password: string) => finish(await api.signInEmail(email, password)),
 /** The emailed sign-in code; `trust` keeps this browser trusted for 30 days. */
 enterCode: async (ticket: string, code: string, trust: boolean) => store(await api.enterLoginCode(ticket, code, trust, browserLabel())),
 resendLoginCode: async (ticket: string) => api.resendLoginCode(ticket),
 /** Signs this account out on every device and forgets every trusted browser. */
 signOutEverywhere: async () => {
  await api.signOutEverywhere();          // the server ends presence on every device itself
  endSession();
 },
 signUp: async (email: string, turnstileToken?: string) => { await api.signUpEmail(email.trim(),turnstileToken); },
 /** Every sign-out on this device (workspace, site header, review page,
  *  privacy prompt) comes here: the admin console shows it offline at once. */
 // This browser always signs out. If the server refuses the revoke (already signed out, or suspended), a retry
 // would never succeed, so the local session ends regardless. A failed request leaves the server cookie valid
 // until it expires or sign-out everywhere revokes it.
 signOut: async () => { api.sendSignedOut(); try { await api.logout(); } catch { /* local sign-out still happens */ } finally { endSession(); } },
 oauthStart: async (provider: 'google' | 'github') => {
  const clientId = provider === 'google' ? GOOGLE_CLIENT_ID : GITHUB_CLIENT_ID;
  if (!clientId) throw Error(`${provider} authentication is not configured.`);
  const state = provider + ':' + crypto.randomUUID();
  sessionStorage.setItem(STORAGE_KEYS.oauthState,state);
  const url = new URL(provider === 'google' ? 'https://accounts.google.com/o/oauth2/v2/auth' : 'https://github.com/login/oauth/authorize');
  url.search = new URLSearchParams({client_id:clientId,redirect_uri:AUTH_CALLBACK_URL,state,scope:provider === 'google' ? 'openid email profile' : 'user:email',response_type:'code'}).toString();
  return url.href;
 },
 oauthCallback: async (params: URLSearchParams) => {
  if (params.get('error')) throw Error(params.get('error_description') || params.get('error')!);
  const state = params.get('state'), stored = sessionStorage.getItem(STORAGE_KEYS.oauthState), code = params.get('code');
  sessionStorage.removeItem(STORAGE_KEYS.oauthState);
  if (!stored || state !== stored || !code) throw Error('Sign-in state did not match. Please start again.');
  return finish(await (state.startsWith('google:') ? api.signInWithGoogle(code, AUTH_CALLBACK_URL) : api.signInWithGithub(code)));
 },
 /** The page an emailed link opens: what it is for, without using it. */
 inspectLink: (token: string) => api.inspectEmailLink(token),
 /** Sets the password with a sign-up link: the account is made and this device signed in. */
 completeSignup: async (token: string, password: string) => store(await api.completeSignup(token, password)),
 /** Signs this device in with a sign-in link. */
 confirmSignin: async (token: string, trust: boolean) => store(await api.completeSigninLink(token, trust, trust ? browserLabel() : undefined)),
 resendLink: (ticket: string) => api.resendSigninLink(ticket),
 forgotPassword: (email: string) => api.requestPasswordReset(email),
 resetPassword: async (email: string, token: string, password: string) => { await api.resetPassword(email,token,password); },
 acceptPrivacy: async (version: string) => {
  const accepted = await api.acceptPrivacyPolicy(version);
  const user: StoredUser | null = JSON.parse(localStorage.getItem(STORAGE_KEYS.user) || 'null');
  if (!user) throw Error('Please sign in again.');
  const updated = { ...user, acceptedPrivacyVersion: accepted.privacy_policy_version };
  localStorage.setItem(STORAGE_KEYS.user, JSON.stringify(updated));
  return asSession(updated);
 },
};
