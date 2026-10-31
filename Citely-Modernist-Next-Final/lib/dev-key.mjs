// The dev API refuses requests without a secret X-Dev-Key header (deploy/oracle/site-block.sh).
// A device is unlocked once by opening any dev page, or the admin console, with #unlock=<key>:
// the key is kept in this browser's localStorage and removed from the address bar.
export const DEV_KEY_STORAGE = 'citely.devkey';
const VALID = /^[A-Za-z0-9]{24,128}$/;      // the same shape the server accepts

function stored(storage) {
  try { const key = storage.getItem(DEV_KEY_STORAGE); return key && VALID.test(key) ? key : ''; } catch { return ''; }
}

export function captureUnlock(location, storage, history) {
  const match = /^#unlock=([A-Za-z0-9]+)$/.exec(location.hash || '');
  if (!match || !VALID.test(match[1])) return false;
  try { storage.setItem(DEV_KEY_STORAGE, match[1]); } catch { return false; }
  history.replaceState(null, '', location.pathname + location.search);
  return true;
}

export function withDevKey(headers, storage = globalThis.localStorage) {
  const key = storage ? stored(storage) : '';
  return key ? { ...headers, 'X-Dev-Key': key } : { ...headers };
}

if (typeof window !== 'undefined') captureUnlock(window.location, window.localStorage, window.history);
