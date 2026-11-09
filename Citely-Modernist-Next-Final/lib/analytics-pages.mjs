// Which pages the analytics script may count: only these public ones. A list of what is allowed, not
// of what is excluded, so a page added later (or one whose address can carry a code, token or address)
// is not counted until someone decides it should be. The script reports each page address, including
// after in-app navigation, so nothing private may ever be an address the visitor lands on.
export const PUBLIC_PAGES = [
  '/', '/about', '/ai-document-question-answering', '/blog', '/document-chat-source-citations', '/documentation',
  '/evidence-grounded-research-assistant', '/faq', '/features', '/how-it-works', '/privacy', '/rag-vs-chatbot',
  '/signin', '/try-demo', '/verify-ai-answers',
];

export const countsPage = (path) => {
  const p = path.replace(/\/+$/, '') || '/';
  return PUBLIC_PAGES.some((page) => p === page || (page !== '/' && p.startsWith(page + '/')));
};
