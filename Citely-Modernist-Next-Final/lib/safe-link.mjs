// Which links from an uploaded document may stay clickable. The browser's own URL parser decides what
// the scheme is (it strips tabs, newlines and leading control characters, which a pattern would miss),
// and only web and mail links pass. Everything else loses its href.
const ALLOWED = new Set(['http:', 'https:', 'mailto:']);

/** The link itself if it is safe to open, otherwise null. */
export function safeHref(href) {
  if (typeof href !== 'string') return null;
  if (href.startsWith('#')) return href;          // a jump inside the document
  try {
    return ALLOWED.has(new URL(href).protocol) ? href : null;
  } catch {
    return null;                                  // no scheme (relative), or not a URL at all
  }
}
