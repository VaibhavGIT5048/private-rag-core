export const PRODUCT_NAME = 'Citely';
export const CANONICAL_URL = 'https://citelyapp.tech/';
export const HOME_TITLE = 'Citely — AI Document Chat With Source Citations';
export const HOME_DESCRIPTION = 'Upload documents, ask questions, and inspect the source excerpts behind every answer with Citely.';
export const PRODUCT_DEFINITION = 'Citely is an AI document chat workspace that helps people ask questions about their files and inspect the source excerpts behind each answer.';
export const TAGLINE = 'Grounded answers, cited.';
export const STATUS = 'Currently in beta testing and refinement.';
// Official profiles, linked from the footer. Search engines use these to tie the brand together.
export const SOCIAL_PROFILES = ['https://www.instagram.com/citelyapp.tech/', 'https://x.com/Citelyapp26'];
// Approval of the policy has not been established. Keep it accessible but unindexed.
export const PUBLIC_ROUTES = ['/blog/', '/faq/', '/documentation/getting-started/', '/blog/how-citely-works/', '/blog/team-chat/', '/blog/organizations/', '/blog/personal-workspace/', '/blog/verify-ai-answers/', '/blog/rag-vs-chatbot/', '/blog/build-a-research-library/', '/blog/ai-document-question-answering/', '/blog/document-chat-source-citations/', '/blog/evidence-grounded-research-assistant/', '/', '/how-it-works/', '/features/document-chat/', '/features/source-citations/', '/about/', '/ai-document-question-answering/', '/document-chat-source-citations/', '/evidence-grounded-research-assistant/', '/verify-ai-answers/', '/rag-vs-chatbot/', '/documentation/', '/documentation/architecture/', '/documentation/ingestion-pipeline/', '/documentation/retrieval/', '/documentation/answer-generation/', '/documentation/source-viewers/', '/documentation/citations-annotations/', '/documentation/security-privacy/', '/documentation/interactive-demo/'];
export function absoluteFor(site, route) {
  if (!route.startsWith('/') || route.startsWith('//') || /[?#\\]/.test(route) || route.split('/').includes('..')) throw new Error('Expected a site-relative route');
  return site + route;
}
export function faqSchema(faq) {
  return {'@context':'https://schema.org','@type':'FAQPage',mainEntity:faq.map(({q,a})=>({'@type':'Question',name:q,acceptedAnswer:{'@type':'Answer',text:a}}))};
}
