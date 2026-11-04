// The visitor's cookie choice. Two answers only: "essential" (what the site needs to work) or "analytics"
// (also Cloudflare Web Analytics on public pages). The choice itself is kept in this browser's localStorage,
// which is the one thing stored before a choice exists, because it is how the choice is remembered.
// Only an exact, current record counts; anything else means no choice, so the visitor is asked again.
import { countsPage } from './analytics-pages.mjs';

export const CONSENT_KEY = 'citely.consent';
export const CONSENT_OPEN = 'citely:consent-open';          // asks the notice to show (footer "Cookie settings")
export const CONSENT_CHANGED = 'citely:consent-changed';    // tells the analytics loader a choice was saved

/** 'unset' | 'essential' | 'analytics' */
export function readConsent(storage = globalThis.localStorage) {
  try {
    const record = JSON.parse(storage.getItem(CONSENT_KEY) || 'null');
    if (record && !Array.isArray(record) && record.v === 1 && typeof record.analytics === 'boolean') return record.analytics ? 'analytics' : 'essential';
  } catch { /* unreadable or blocked: no choice */ }
  return 'unset';
}

/** Saves a choice. False if storage is blocked (the visitor is simply asked again next time). */
export function saveConsent(choice, storage = globalThis.localStorage, now = new Date()) {
  if (choice !== 'essential' && choice !== 'analytics') throw new Error(`Unknown choice: ${choice}`);
  try {
    storage.setItem(CONSENT_KEY, JSON.stringify({ v: 1, analytics: choice === 'analytics', at: now.toISOString() }));
    return true;
  } catch { return false; }
}

/** Whether the visit counter may load: the build has its token, the page is a public one, and the visitor accepted it. */
export function beaconWanted({ token, path, consent }) {
  return /^[a-f0-9]{32}$/.test(token || '') && countsPage(path) && consent === 'analytics';
}
