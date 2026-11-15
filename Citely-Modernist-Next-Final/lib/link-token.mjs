// The token of an emailed link (sign-up or sign-in), taken from the address the person opened. It is in the fragment
// (#token=...): browsers never send a fragment to any server or put it in a referrer, and it is removed from the
// address bar here at once, so it does not stay in history or on screen. A token in the query is never accepted.
const SHAPE = /^[A-Za-z0-9_-]{20,200}$/;      // what the server issues (url-safe base64) and accepts

/** The token in this page's fragment, or '' (none, or not shaped like one). Always clears fragment and query. */
export function takeLinkToken(win = globalThis) {
  const match = /^#token=([^&]*)$/.exec(win.location.hash || '');
  const token = match && SHAPE.test(match[1]) ? match[1] : '';
  win.history.replaceState(null, '', win.location.pathname);
  return token;
}

/** A password-reset link's address and token from the fragment (#email=...&token=...), or null. Clears the address bar. */
export function takeResetLink(win = globalThis) {
  const params = new URLSearchParams((win.location.hash || '').replace(/^#/, ''));
  const email = params.get('email') || '', token = params.get('token') || '';
  win.history.replaceState(null, '', win.location.pathname);
  return /^[^\s<>"'@]+@[^\s<>"'@]+$/.test(email) && SHAPE.test(token) ? { email, token } : null;
}
