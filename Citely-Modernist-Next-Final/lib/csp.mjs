// The Content-Security-Policy of the workspace page (studio.html). A page served from GitHub Pages cannot
// send headers, so it is a <meta> tag, added after the build (scripts/add-csp.mjs) because the one thing
// that differs between builds is the API this build talks to.
//
// script-src 'self' only: no inline script and no eval, so markup that reaches the page from a document or a
// chat answer cannot run code. Styles stay inline (the document viewers write styles into the page).
//
// The admin console (admin.citelyapp.tech, a static site on Cloudflare Pages with no server to write a nonce)
// cannot use 'self' alone: Next.js writes 8 or so inline scripts into every page. Those are fixed at build time,
// so each page's policy lists their SHA-256 hashes instead (scripts/add-admin-csp.mjs). Anything not in that list
// is blocked, and the build fails if a page has an inline script its policy does not cover.
import { createHash } from 'node:crypto';

/** The API's origin, from the build's address for it. Anything else would widen the policy, so it is refused. */
function apiOrigin(address) {
  let url;
  try { url = new URL(String(address)); } catch { throw new Error(`The API address "${address}" is not a URL`); }
  const plain = (url.protocol === 'https:' || url.protocol === 'http:') && !/[\s;,'"]/.test(String(address).trim());
  if (!plain || !url.hostname) throw new Error(`The API address "${address}" is not a plain web address`);
  return url.origin;
}

export function workspaceCsp(apiAddress) {
  return [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    "media-src 'self' blob: data:",
    `connect-src 'self' ${apiOrigin(apiAddress)} ${apiOrigin(apiAddress).replace(/^http/, 'ws')}`,   // the socket origin is separate: http(s) does not cover ws(s)
    "worker-src 'self' blob:",
    "frame-src 'none'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
  ].join('; ');
}

/** The page with the policy as the first thing in its head (a policy only covers what comes after it). */
export function injectCsp(html, policy) {
  if (html.includes('http-equiv="Content-Security-Policy"')) return html;
  if (!/<head[^>]*>/i.test(html)) throw new Error('The page has no head to put the policy in');
  const meta = `<meta http-equiv="Content-Security-Policy" content="${policy.replace(/"/g, '&quot;')}">`;
  return html.replace(/<head[^>]*>/i, (head) => head + meta);
}

// ---- the admin console ----------------------------------------------------------------------------

/** A script's hash as a CSP source: SHA-256 of its exact text, base64, in quotes. */
export function sha256Source(text) {
  return `'sha256-${createHash('sha256').update(text, 'utf8').digest('base64')}'`;
}

const SCRIPT = /<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi;
const runs = (attrs) => {
  const type = /\stype\s*=\s*["']?([^"'\s>]+)/i.exec(' ' + attrs);
  return !type || /^(text\/javascript|application\/javascript|module)$/i.test(type[1]);   // JSON and other data blocks never run
};

/** The text of every inline script that would run (no src), in page order. */
export function inlineScripts(html) {
  return [...html.matchAll(SCRIPT)].filter(m => !/\ssrc\s*=/i.test(' ' + m[1]) && runs(m[1])).map(m => m[2]);
}

/** The environments' API origins from the build's NEXT_PUBLIC_ADMIN_ENVS (JSON), each checked like the workspace's. */
export function adminApiOrigins(rawEnvs) {
  let list;
  try { list = JSON.parse(rawEnvs); } catch { list = null; }
  if (!Array.isArray(list) || !list.length) throw new Error('NEXT_PUBLIC_ADMIN_ENVS is missing or empty: the admin policy needs the API of every environment');
  return [...new Set(list.map(e => apiOrigin(e && e.api)))];
}

export function adminCsp(hashes, apiOrigins) {
  return [
    "default-src 'self'",
    `script-src 'self' ${hashes.join(' ')}`.trim(),
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    "media-src 'self' blob:",
    `connect-src 'self' ${apiOrigins.join(' ')}`.trim(),
    "frame-src 'none'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    // frame-ancestors is not here: a <meta> tag ignores it. public/_headers sends it for Cloudflare Pages.
  ].join('; ');
}

const META = /<meta http-equiv="Content-Security-Policy" content="([^"]*)">/i;

/** The page with its own policy in place: the hashes of the inline scripts it contains. Run twice, it changes nothing. */
export function protectAdminPage(html, apiOrigins) {
  if (META.test(html)) return html;
  return injectCsp(html, adminCsp(inlineScripts(html).map(sha256Source), apiOrigins));
}

/** Inline scripts the page's own policy does not list (all of them when it has no policy). */
export function uncoveredScripts(html) {
  const policy = (META.exec(html) || [])[1] || '';
  const listed = new Set((/script-src ([^;]*)/.exec(policy.replace(/&quot;/g, '"')) || [])[1]?.split(/\s+/) || []);
  return inlineScripts(html).filter(text => !listed.has(sha256Source(text)));
}
