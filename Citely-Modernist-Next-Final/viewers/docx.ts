// Lazily loaded: only fetched when a DOCX original is opened, so the
// workspace's own bundle does not grow by the renderer.
import { renderAsync } from 'docx-preview';
import { collectText, locate, clearMarks, paintMarks, selectionAnchor } from '../lib/viewer-dom.mjs';
import { anchorFromRaw, locateOnPages } from '../lib/anchor.mjs';
import { safeHref } from '../lib/safe-link.mjs';

export { collectText, locate, clearMarks, paintMarks, selectionAnchor, anchorFromRaw, locateOnPages };

/** Renders a .docx into a fresh element. Its CSS is scoped by docx-preview to
 *  `.docx` selectors and kept inside the element, so it cannot restyle Citely. */
export async function render(data: ArrayBuffer): Promise<HTMLElement> {
  const root = document.createElement('div');
  root.className = 'original-docx';
  await renderAsync(data, root, root, {
    inWrapper: true,
    breakPages: true,
    ignoreLastRenderedPageBreak: true,
    useBase64URL: true,            // images as data URLs: nothing to revoke later
    experimental: false,
    renderAltChunks: false,        // embedded HTML would become a frame that shares this page's origin
  });
  // Word headings arrive as styled paragraphs; give assistive technology the
  // document outline they represent.
  root.querySelectorAll<HTMLElement>('p[class*="docx_heading"]').forEach(p => {
    const level = Number(/docx_heading(\d)/.exec(p.className)?.[1]);
    if (level >= 1 && level <= 6) { p.setAttribute('role', 'heading'); p.setAttribute('aria-level', String(level)); }
  });
  // Links from an untrusted document: only web, mail and in-page links, always a separate tab.
  root.querySelectorAll<HTMLAnchorElement>('a[href]').forEach(a => {
    const href = safeHref(a.getAttribute('href'));
    if (href === null) { a.removeAttribute('href'); return; }
    if (!href.startsWith('#')) { a.target = '_blank'; a.rel = 'noopener noreferrer'; }
  });
  return root;
}

/** One element per rendered page, for the page control. */
export const pages = (root: HTMLElement) => [...root.querySelectorAll<HTMLElement>('section.docx')];

/** Toggles Portrait vs Landscape orientation on rendered DOCX pages by swapping cached natural dimensions. */
export function setOrientation(root: HTMLElement, landscape: boolean) {
  const next = Boolean(landscape);
  root.classList.toggle('landscape', next);
  for (const section of pages(root)) {
    if (!section.dataset.pw) {
      const rect = section.getBoundingClientRect();
      section.dataset.pw = section.style.width || `${rect.width || 816}px`;
    }
    if (!section.dataset.ph) {
      const rect = section.getBoundingClientRect();
      section.dataset.ph = section.style.minHeight || section.style.height || `${rect.height || 1056}px`;
    }
    section.style.width = next ? section.dataset.ph : section.dataset.pw;
    section.style.minHeight = next ? section.dataset.pw : section.dataset.ph;
  }
}

/** The first page for the file list. Later pages are dropped straight away so
 *  a long document costs one page of DOM, not all of them. */
export async function thumbnail(data: ArrayBuffer): Promise<{ element: HTMLElement; width: number; height: number }> {
  const root = document.createElement('div');
  root.className = 'original-docx thumb-docx';
  await renderAsync(data, root, root, { inWrapper: false, breakPages: true, ignoreLastRenderedPageBreak: true, useBase64URL: true, experimental: false, renderAltChunks: false });
  const pages = [...root.querySelectorAll<HTMLElement>('section.docx')];
  pages.slice(1).forEach(p => p.remove());
  root.querySelectorAll('a[href]').forEach(a => a.removeAttribute('href'));
  const first = pages[0];
  const width = parseFloat(first?.style.width || '') || 816;
  const height = parseFloat(first?.style.minHeight || first?.style.height || '') || 1056;
  return { element: root, width, height };
}
