// A sign-up is bound to the browser tab that asked for it. Each sign-up makes a
// random id, kept in sessionStorage while the person moves from the sign-up form
// to the verify-email page, and sent with sign-up, verify and resend. The server
// stores only its hash, so a code can only be entered, resent or guessed at from
// the browser that asked for it: nobody else can set the password of a sign-up
// or use up its guesses (APP/db.py hold_pending_signup).
export const SIGNUP_ID_STORAGE = 'rag.signupId';
const VALID = /^[A-Za-z0-9_-]{16,64}$/;     // the shape the server accepts

function random() {
  const bytes = new Uint8Array(24);
  globalThis.crypto.getRandomValues(bytes);
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
}

/** A fresh id for a new sign-up (replacing any earlier one in this tab). */
export function newSignupId(storage = globalThis.sessionStorage) {
  const id = random();
  try { storage.setItem(SIGNUP_ID_STORAGE, id); } catch { /* storage blocked: the id lives only for this sign-up call */ }
  return id;
}

/** The id this tab's sign-up used, for verify and resend. In a tab that did
 *  not start the sign-up there is none: a fresh, unrelated id is sent, which
 *  the server refuses like a wrong code, so the person signs up again here. */
export function currentSignupId(storage = globalThis.sessionStorage) {
  try { const id = storage.getItem(SIGNUP_ID_STORAGE); if (id && VALID.test(id)) return id; } catch { /* fall through */ }
  return random();
}

export function clearSignupId(storage = globalThis.sessionStorage) {
  try { storage.removeItem(SIGNUP_ID_STORAGE); } catch { /* nothing to clear */ }
}

/** Whether this tab started a sign-up (holds its id). Decided here, so a verify page opened in another tab
 *  can say so before anything is sent, and the server never says whether a sign-up exists for an address. */
export function hasSignupId(storage = globalThis.sessionStorage) {
  try { const id = storage.getItem(SIGNUP_ID_STORAGE); return !!id && VALID.test(id); } catch { return false; }
}
