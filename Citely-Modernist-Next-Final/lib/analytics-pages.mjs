// Which pages the analytics script may count: only these public ones. A list of what is allowed, not
// of what is excluded, so a page added later (or one whose address can carry a code, token or address)
// is not counted until someone decides it should be. The script reports each page address, including
// after in-app navigation, so nothing private may ever be an address the visitor lands on.
export const PUBLIC_PAGES = [
  '/', '/about', '/ai-document-question-answering', '/blog', '/document-chat-source-citations', '/documentation',
  '/evidence-grounded-research-assistant', '/faq', '/features', '/how-it-works', '/privacy', '/rag-vs-chatbot',
  '/signin', '/try-demo', '/verify-ai-answers',
];

// The only query parameters a counted address may carry, each with the values it may have. Anything else
// (an email address, a code, a token, a tracking tag) makes the whole address uncounted. The fragment is never sent.
const QUERY = { mode: /^(signin|signup)$/, category: /^[A-Za-z ]{1,40}$/ };

/** Whether an address (path, optionally with ?query and #fragment, without the base path) may be counted. */
export const countsPage = (address) => {
  if (!/^\/(?![/\\])/.test(address)) return false;                 // a path, never '//host' or '/\host'
  const url = new URL(address, 'http://page.invalid');          // the path and query as the browser reads them
  const p = url.pathname.replace(/\/+$/, '') || '/';
  const params = [...url.searchParams];
  const keys = params.map(([k]) => k);
  if (new Set(keys).size !== keys.length || !params.every(([k, v]) => Object.hasOwn(QUERY, k) && QUERY[k].test(v))) return false;
  return PUBLIC_PAGES.some((page) => p === page || (page !== '/' && p.startsWith(page + '/')));
};
