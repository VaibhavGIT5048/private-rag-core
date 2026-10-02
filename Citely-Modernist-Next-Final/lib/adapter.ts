import * as api from '@/services/api';
import { AUTH_CALLBACK_URL, GITHUB_CLIENT_ID, GOOGLE_CLIENT_ID, STORAGE_KEYS } from '@/config';
import { siteConfig } from './config';
import type { AuthTokenResponse } from '@/types/api';
import { ensureAwake, markServerReady } from './wake';
export type Session = { user: { id: string; email: string }; acceptedPrivacyVersion?: string };
export type Connectivity = 'online' | 'waking' | 'degraded' | 'offline';
export async function session(): Promise<Session | null> {
 try {
  const token = api.getToken();
  const user = JSON.parse(localStorage.getItem(STORAGE_KEYS.user) || 'null');
  if (!token || !user || JSON.parse(atob(token.split('.')[1].replace(/-/g,'+').replace(/_/g,'/'))).exp * 1000 <= Date.now()) return null;
  return { user, acceptedPrivacyVersion: user.privacyPolicyAccepted ? siteConfig.privacyVersion : undefined };
 } catch { return null; }
}
function store(payload: AuthTokenResponse): Session {
 const user = { id: payload.user_id, email: payload.email, privacyPolicyAccepted: payload.privacy_policy_accepted };
 localStorage.setItem(STORAGE_KEYS.jwt, payload.access_token);
 localStorage.setItem(STORAGE_KEYS.user, JSON.stringify(user));
 return { user, acceptedPrivacyVersion: user.privacyPolicyAccepted ? siteConfig.privacyVersion : undefined };
}
export const adapter = {
 session,
 /** Reports `online | waking | degraded | offline` through `report`, which may
  *  be called twice: "waking" straight away, then the outcome of the wake. */
 connectivity: async (report: (state: Connectivity) => void) => {
  try {
   const health = await api.getHealth();
   if (health.readiness === 'degraded') return report('degraded');
   if (health.readiness === 'starting') report('waking');
   else { markServerReady(); return report('online'); }
  } catch {
   // No answer within the warm budget: a scale-to-zero replica is most likely
   // starting. Say so, and only call it offline once a bounded wake gives up.
   report('waking');
  }
  try { await ensureAwake(); report('online'); }
  catch { report('offline'); }
 },
 signIn: async (email: string, password: string) => store(await api.signInEmail(email,password)),
 signUp: async (email: string, password: string, fullName: string) => { await api.signUpEmail(email,password); sessionStorage.setItem("citely.pending-profile",JSON.stringify({email,name:fullName.trim()})); },
 signOut: async () => { localStorage.removeItem(STORAGE_KEYS.jwt); localStorage.removeItem(STORAGE_KEYS.user); window.dispatchEvent(new Event('rag:signed-out')); },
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
  return store(await (state.startsWith('google:') ? api.signInWithGoogle(code,AUTH_CALLBACK_URL) : api.signInWithGithub(code)));
 },
 verifyEmail: async (email: string, code: string) => {
  const result = store(await api.verifyOtp(email,code));
  return result;
 },
 resendCode: async (email: string) => { await api.resendOtp(email); },
 forgotPassword: async (email: string) => { await api.requestPasswordReset(email); },
 resetPassword: async (email: string, token: string, password: string) => { await api.resetPassword(email,token,password); },
 acceptPrivacy: async (_version: string) => {
  await api.acceptPrivacyPolicy();
  const user = JSON.parse(localStorage.getItem(STORAGE_KEYS.user) || 'null');
  if (!user) throw Error('Please sign in again.');
  localStorage.setItem(STORAGE_KEYS.user,JSON.stringify({...user,privacyPolicyAccepted:true}));
  return {user,acceptedPrivacyVersion:siteConfig.privacyVersion};
 },
};
