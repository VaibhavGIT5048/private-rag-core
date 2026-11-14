// The address a sign-up used, kept in this tab (sessionStorage) while the person moves from the sign-up
// form to the verify-email page. It used to travel in the page address (/verify-email?email=...), which
// browser history, referrers and the analytics script (which reports each page address, including after
// in-app navigation) would all keep. Same pattern as the sign-up id (lib/signup-id.mjs).
export const PENDING_EMAIL_STORAGE = 'rag.pendingEmail';
const LOOKS_LIKE_AN_ADDRESS = /^[^\s<>"'@]+@[^\s<>"'@]+$/;

export function rememberPendingEmail(email, storage = globalThis.sessionStorage) {
  try { storage.setItem(PENDING_EMAIL_STORAGE, String(email).trim()); } catch { /* storage blocked: the verify page asks for the address */ }
}

/** The remembered address, or '' (nothing remembered, or storage blocked, or not an address). */
export function pendingEmail(storage = globalThis.sessionStorage) {
  try {
    const value = storage.getItem(PENDING_EMAIL_STORAGE) || '';
    return LOOKS_LIKE_AN_ADDRESS.test(value) ? value : '';
  } catch { return ''; }
}

/** Called once the account is verified: the address has done its job and is not kept any longer. */
export function forgetPendingEmail(storage = globalThis.sessionStorage) {
  try { storage.removeItem(PENDING_EMAIL_STORAGE); } catch { /* storage blocked: nothing was kept */ }
}
