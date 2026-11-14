// Cloudflare Web Analytics in this page: the one place that loads its script. Whether it runs is derived each
// time from the visitor's choice (lib/consent.mjs) and the page address (lib/analytics-pages.mjs); nothing else
// stores it. The script itself is the one fact that cannot be undone: once loaded it stays for the life of the
// page and reports every address the page shows (on load, on each in-app move, on back and forward, and again
// when the page is hidden), so the rule is about the page, not the moment:
//   - it loads only into a page that has never shown an uncounted address (back would show that one to it);
//   - while it is in the page, a move to an uncounted address is a full page load instead, so the page holding
//     the script never shows it. The new page starts without the script and does not load it;
//   - when the choice stops being "analytics" (here or in another tab), the page is loaded afresh without it.
// And every report is gated at the moment it is sent (sendBeacon, fetch, XHR to Cloudflare's host): it goes out
// only while the choice is "analytics", the page shows a counted address, and the page is not leaving for an
// uncounted one. So the report a loaded script sends as the page unloads (after a withdrawal, or on the way to a
// private page) never leaves, whatever address the script reads or is told about.
import { countsPage } from './analytics-pages.mjs';

export const BEACON_SRC = 'https://static.cloudflareinsights.com/beacon.min.js';
const TAG = 'script[data-cf-beacon]';

/** Whether the script may be loaded now: the build has its token, the visitor accepted it, and the address
 *  (without the base path) is a counted one. */
export function beaconWanted({ token, path, consent }) {
  return /^[a-f0-9]{32}$/.test(token || '') && consent === 'analytics' && countsPage(path);
}

/** Starts watching this page's address. Returns update(consent), to call with every consent value. */
export function startAnalytics({ win, token, basePath = '' }) {
  if (!/^[a-f0-9]{32}$/.test(token || '')) return () => {};
  // The address without the base path ('' when outside it, which is never counted).
  const path = (u = new URL(win.location.href)) =>
    u.pathname === basePath || u.pathname.startsWith(basePath + '/') ? (u.pathname.slice(basePath.length) || '/') + u.search : '';
  const loaded = () => !!win.document.querySelector(TAG);
  let onlyCounted = countsPage(path());              // this page has shown only counted addresses so far
  let consentNow = null, leaving = false;
  const allowed = () => consentNow === 'analytics' && !leaving && countsPage(path());
  gateReports(win, allowed);
  // A move to an uncounted page (a link, the address bar, a form) seen by the Navigation API before the script is:
  // from then on nothing is reported. Registered first, so it runs before the script's own listener.
  win.navigation?.addEventListener?.('navigate', (e) => {
    const to = e.destination?.url;
    if (to && !e.destination.sameDocument && !countsPage(path(new URL(to)))) leaving = true;
  });
  // In-app moves go through history.pushState and replaceState (Next.js calls them at the moment of the move).
  // Wrapped again once the script has run, because the script wraps them too and this check must come first.
  const guard = () => {
    for (const [name, leave] of [['pushState', 'assign'], ['replaceState', 'replace']]) {
      const inner = win.history[name];
      win.history[name] = function (state, unused, url) {
        const to = url == null ? null : new URL(url, win.location.href);
        // Another origin is left to the browser, which refuses it.
        if (to && to.origin === new URL(win.location.href).origin && !countsPage(path(to))) {
          onlyCounted = false;
          if (loaded()) { leaving = true; return void win.location[leave](url); }
        }
        return inner.call(this, state, unused, url);
      };
    }
  };
  guard();
  return function update(consent) {
    consentNow = consent;                            // first: a withdrawal closes the gate before the reload
    if (loaded()) { if (consent !== 'analytics') { leaving = true; win.location.reload(); } return; }
    if (!onlyCounted || !beaconWanted({ token, path: path(), consent })) return;
    const s = win.document.createElement('script');
    s.defer = true;
    s.src = BEACON_SRC;
    s.dataset.cfBeacon = JSON.stringify({ token });
    s.onload = guard;
    win.document.head.appendChild(s);
  };
}

const isReport = (win, url) => {
  try { const host = new URL(String(url), win.location.href).hostname; return host === 'cloudflareinsights.com' || host.endsWith('.cloudflareinsights.com'); }
  catch { return false; }
};

/** Wraps the ways a script can send a report so one to Cloudflare goes out only while allowed() says so. */
function gateReports(win, allowed) {
  const nav = win.navigator;
  if (nav?.sendBeacon) {
    const send = nav.sendBeacon.bind(nav);
    nav.sendBeacon = (url, data) => (isReport(win, url) && !allowed() ? true : send(url, data));
  }
  if (win.fetch) {
    const fetchFn = win.fetch;
    win.fetch = function (input, init) {
      const url = typeof input === 'string' || input instanceof URL ? input : input?.url;
      if (isReport(win, url) && !allowed()) return Promise.resolve(typeof Response === 'function' ? new Response(null, { status: 204 }) : { ok: true, status: 204 });
      return fetchFn.apply(win, arguments);
    };
  }
  const proto = win.XMLHttpRequest?.prototype;
  if (proto) {
    const open = proto.open, send = proto.send;
    proto.open = function (method, url) { this.__citelyReport = isReport(win, url); return open.apply(this, arguments); };
    proto.send = function () { if (this.__citelyReport && !allowed()) return; return send.apply(this, arguments); };
  }
}
