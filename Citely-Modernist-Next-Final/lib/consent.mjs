// The visitor's cookie choice. Two answers only: "essential" (what the site needs to work) or "analytics"
// (also Cloudflare Web Analytics on public pages). The choice itself is kept in this browser's localStorage,
// which is the one thing stored before a choice exists, because it is how the choice is remembered.
// Only an exact, current record counts; anything else means no choice, so the visitor is asked again.
// This module is the one owner of the choice: readConsent is the only reader of the record, saveConsent the only
// move (unset or either answer, to either answer), and onConsentChange the only way to hear about a move, whether
// it was made in this tab or in another one. What the choice switches on is derived from it (lib/beacon.mjs).

export const CONSENT_KEY = 'citely.consent';
export const CONSENT_OPEN = 'citely:consent-open';          // asks the notice to show (footer "Cookie settings")
export const CONSENT_CHANGED = 'citely:consent-changed';    // a choice was saved in this tab
export const CONSENT_STATES = ['unset', 'essential', 'analytics'];

/** 'unset' | 'essential' | 'analytics' */
export function readConsent(storage = globalThis.localStorage) {
  try {
    const record = JSON.parse(storage.getItem(CONSENT_KEY) || 'null');
    if (record && !Array.isArray(record) && record.v === 1 && typeof record.analytics === 'boolean') return record.analytics ? 'analytics' : 'essential';
  } catch { /* unreadable or blocked: no choice */ }
  return 'unset';
}

/** Saves a choice and tells this tab (other tabs hear it from the browser's storage event).
 *  False if storage is blocked (the visitor is simply asked again next time). */
export function saveConsent(choice, storage = globalThis.localStorage, now = new Date(), win = globalThis) {
  if (choice !== 'essential' && choice !== 'analytics') throw new Error(`Unknown choice: ${choice}`);
  try {
    storage.setItem(CONSENT_KEY, JSON.stringify({ v: 1, analytics: choice === 'analytics', at: now.toISOString() }));
  } catch { return false; }
  win.dispatchEvent(new Event(CONSENT_CHANGED));
  return true;
}

/** Calls back with the saved choice whenever it changes, in this tab or another. Returns the unsubscribe.
 *  @param {(consent: 'unset' | 'essential' | 'analytics') => void} callback */
export function onConsentChange(callback, win = globalThis) {
  const changed = () => callback(readConsent(win.localStorage));
  const stored = (e) => { if (e.storageArea === win.localStorage && (e.key === CONSENT_KEY || e.key === null)) changed(); };
  win.addEventListener(CONSENT_CHANGED, changed);
  win.addEventListener('storage', stored);
  return () => { win.removeEventListener(CONSENT_CHANGED, changed); win.removeEventListener('storage', stored); };
}
