// The Content-Security-Policy of the workspace page (studio.html). A page served from GitHub Pages cannot
// send headers, so it is a <meta> tag, added after the build (scripts/add-csp.mjs) because the one thing
// that differs between builds is the API this build talks to.
//
// script-src 'self' only: no inline script and no eval, so markup that reaches the page from a document or a
// chat answer cannot run code. Styles stay inline (the document viewers write styles into the page).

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
    `connect-src 'self' ${apiOrigin(apiAddress)}`,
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
