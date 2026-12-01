// Lazily loaded: only fetched when a PDF original is opened.
//
// Every page is a picture of the page (drawn lazily, only near the viewport)
// with a transparent text layer over it. The text layer is what makes the
// original behave like the Word viewer: the shared helpers read its text, find
// a cited passage in it and highlight that passage in place. A scanned page has
// no text layer; evidence read from a picture is shown as a marked region of
// the page instead (see paintRegions).
import * as pdfjs from 'pdfjs-dist';
import { collectText, locate, clearMarks, paintMarks, selectionAnchor } from '../lib/viewer-dom.mjs';
import { anchorFromRaw, locateOnPages } from '../lib/anchor.mjs';
import { normalizeBox, rotateBox, unrotateBox, formatBoxStyle, effectiveRotation, computeOcrSpanLayout } from '../lib/pdf-regions.mjs';

export { collectText, locate, clearMarks, paintMarks, selectionAnchor, anchorFromRaw, locateOnPages };

// The worker sits beside this module (copied there by the studio build).
pdfjs.GlobalWorkerOptions.workerSrc = new URL('pdf.worker.min.js', import.meta.url).href;
const standardFontDataUrl = new URL('pdfjs/standard_fonts/', import.meta.url).href;
const cMapUrl = new URL('pdfjs/cmaps/', import.meta.url).href;

/** CSS pixels per PDF point. The page is later fitted to its container. */
const SCALE = 1.25;
/** Pages whose text layer is built at the same time. */
const TEXT_CONCURRENCY = 6;
/** Rendered page images kept at once; farther ones are released. */
const MAX_DRAWN = 10;
/** Minimum drag extent in CSS pixels to emit a region highlight. */
const MIN_DRAG_PX = 6;

export interface OcrWord {
  text: string;
  box: number[];
  start?: number;
  end?: number;
}

export interface PdfPageMeta {
  page: number;
  text?: string;
  ocr_words?: OcrWord[] | null;
}

export interface PdfRegion {
  page: number;
  box?: number[];
  boxes?: number[][];
  classes: string[];
  id?: string;
}

export interface RegionSelection {
  page: number;
  box: number[];
}

export interface RegionSelectOptions {
  enabled: boolean;
  mode?: 'auto' | 'box';
  onSelect?: (selection: RegionSelection) => void;
}

interface DragState {
  pointerId: number;
  page: number;
  sectionEl: HTMLElement;
  draftEl: HTMLElement;
  rect: DOMRect;
  startX: number;
  startY: number;
  currentX: number;
  currentY: number;
}

interface State {
  pdf: pdfjs.PDFDocumentProxy;
  pages: Map<number, pdfjs.PDFPageProxy>;
  drawn: number[];                       // page numbers with a canvas, oldest first
  drawing: Set<number>;
  nativeTextPages: Set<number>;
  ocrPages: Map<number, OcrWord[]>;
  regions: PdfRegion[];
  landscape: boolean;
  orientationEpoch: number;
  renderTasks: Map<number, pdfjs.RenderTask>;
  textTasks: Set<pdfjs.TextLayer>;
  observer?: IntersectionObserver;
  resize?: ResizeObserver;
  zoom: number;                          // the workspace's zoom: pictures are drawn sharp enough for it
  sharpen?: number;
  regionSelect: { enabled: boolean; mode: 'auto' | 'box'; onSelect?: (selection: RegionSelection) => void } | null;
  drag: DragState | null;
  cleanupListeners?: () => void;
}
const states = new WeakMap<HTMLElement, State>();

function open(data: ArrayBuffer) {
  // pdf.js takes ownership of the bytes it is given: hand it a copy.
  return pdfjs.getDocument({ data: new Uint8Array(data.slice(0)), enableXfa: false, stopAtErrors: false, standardFontDataUrl, cMapUrl, cMapPacked: true }).promise;
}

/** Runs `work` over `items`, `limit` at a time. */
async function pool<T>(items: T[], limit: number, work: (item: T) => Promise<void>) {
  let next = 0;
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, async () => {
    while (next < items.length) await work(items[next++]);
  }));
}

function fit(root: HTMLElement, state: State) {
  const host = root.parentElement;
  if (!host) return;
  const widest = Math.max(...pages(root).map(p => parseFloat(p.style.width) || 0), 1);
  // The pane's width as it is at 100%: the host sits inside the zoomed paper, so its own width shrinks as the zoom grows,
  // and fitting to that would cancel the zoom.
  root.style.setProperty('--pdf-fit', String(Math.min(1, Math.max(0.3, (host.clientWidth * state.zoom - 24) / widest))));
}

function applyOcrLayer(state: State, section: HTMLElement, container: HTMLElement, n: number, viewport: pdfjs.PageViewport) {
  const words = state.ocrPages.get(n);
  if (!words || !words.length) return;
  container.replaceChildren();
  container.classList.add('ocr-text');
  section.dataset.scanned = 'true';
  const deltaRot = state.landscape ? 90 : 0;
  const frag = document.createDocumentFragment();
  for (const w of words) {
    const layout = computeOcrSpanLayout(w, viewport.width, viewport.height, deltaRot);
    if (!layout || !layout.text) continue;
    const span = document.createElement('span');
    span.setAttribute('role', 'presentation');
    span.textContent = layout.text;
    span.style.left = `${layout.left}px`;
    span.style.top = `${layout.top}px`;
    span.style.width = `${layout.width}px`;
    span.style.height = `${layout.height}px`;
    span.style.fontSize = `${layout.fontSize}px`;
    span.style.lineHeight = `${layout.height}px`;
    frag.append(span);
  }
  container.append(frag);
  fitWordsToTheirBoxes(container);
}

/** The invisible text of a scanned word keeps its natural width, which is rarely the width of the word as printed: bold or wide
 *  type is wider, so a highlight or a cited passage covered only part of it (65 to 80 percent on a real invoice). Each span is
 *  stretched sideways to its box, as the text layer of a typed page is. All reads happen before any write, so a page of 200 words
 *  is laid out twice, not 200 times. Nothing changes where a word has no layout yet (it keeps its box and natural width). */
function fitWordsToTheirBoxes(container: HTMLElement) {
  const spans = Array.from(container.children) as HTMLElement[];
  const box = spans.map(span => span.getBoundingClientRect().width);                  // the word's box, at the zoom it is shown at
  const own = spans.map(span => span.style.width);
  for (const span of spans) { span.style.width = 'max-content'; span.style.transformOrigin = '0 0'; }
  const natural = spans.map(span => span.getBoundingClientRect().width);              // the text's own width, at the same zoom
  spans.forEach((span, i) => {
    const ratio = box[i] / natural[i];
    if (!(box[i] > 0) || !(natural[i] > 0) || !Number.isFinite(ratio)) { span.style.width = own[i]; span.style.transformOrigin = ''; return; }
    span.style.transform = `scaleX(${Math.min(4, Math.max(0.25, ratio))})`;
  });
}

async function buildTextOrOcrLayer(root: HTMLElement, state: State, n: number, epoch: number) {
  if (states.get(root) !== state || state.orientationEpoch !== epoch) return;
  const page = state.pages.get(n);
  const section = root.querySelector<HTMLElement>(`section.pdf-page[data-page="${n}"]`);
  const container = section?.querySelector<HTMLElement>('.pdf-text');
  if (!page || !section || !container) return;

  const viewport = page.getViewport({ scale: SCALE, rotation: effectiveRotation(page.rotate, state.landscape) });
  container.replaceChildren();
  container.classList.remove('ocr-text');
  delete section.dataset.scanned;

  const layer = new pdfjs.TextLayer({ textContentSource: page.streamTextContent(), container, viewport });
  state.textTasks.add(layer);
  try {
    await layer.render();
  } catch {
    return;
  } finally {
    state.textTasks.delete(layer);
  }

  if (states.get(root) !== state || state.orientationEpoch !== epoch) return;
  // The text helpers separate text that sits in different blocks. Every line of a
  // text layer shares one parent, so without this the end of one line would fuse
  // with the start of the next ("end" + "Next" = "endNext").
  container.querySelectorAll('br').forEach(br => br.replaceWith(document.createTextNode(' ')));
  container.querySelectorAll('.endOfContent').forEach(el => el.remove());

  if (container.querySelectorAll('span').length > 0) {
    state.nativeTextPages.add(n);
  } else {
    state.nativeTextPages.delete(n);
    if (state.ocrPages.get(n)?.length) {
      applyOcrLayer(state, section, container, n, viewport);
    }
  }
}

function updateRegionSelectTargets(root: HTMLElement, state: State) {
  for (const section of pages(root)) {
    const n = Number(section.dataset.page);
    const active = Boolean(state.regionSelect?.enabled) && (state.regionSelect?.mode === 'box' || !state.nativeTextPages.has(n));
    if (active) section.dataset.regionSelect = 'true';
    else delete section.dataset.regionSelect;
  }
}

function renderRegions(root: HTMLElement, state: State | undefined) {
  root.querySelectorAll('[data-viewer-region]').forEach(el => el.remove());
  const regions = state?.regions || [];
  const deltaRot = state?.landscape ? 90 : 0;
  for (const r of regions) {
    const section = root.querySelector<HTMLElement>(`section.pdf-page[data-page="${r.page}"]`);
    if (!section) continue;
    const rawBoxes = Array.isArray(r.boxes) && r.boxes.length ? r.boxes : r.box ? [r.box] : [];
    let firstForRegion = true;
    for (const rawBox of rawBoxes) {
      const norm = normalizeBox(rawBox);
      if (!norm) continue;
      const projected = rotateBox(norm, deltaRot);
      if (!projected) continue;
      const mark = document.createElement('div');
      mark.className = ['pdf-region', ...r.classes].join(' ');
      mark.dataset.viewerRegion = '';
      Object.assign(mark.style, formatBoxStyle(projected));
      if (r.id && firstForRegion && !document.getElementById(r.id)) {
        mark.id = r.id;
        mark.tabIndex = -1;
      }
      firstForRegion = false;
      section.append(mark);
    }
  }
}

function cancelDrag(state: State) {
  const drag = state.drag;
  if (!drag) return;
  drag.draftEl.remove();
  try { drag.sectionEl.releasePointerCapture?.(drag.pointerId); } catch { /* ignore */ }
  state.drag = null;
}

function attachDragListeners(root: HTMLElement, state: State) {
  if (state.cleanupListeners) return;

  const clampPt = (clientX: number, clientY: number, rect: DOMRect) => ({
    x: Math.max(rect.left, Math.min(rect.right, clientX)),
    y: Math.max(rect.top, Math.min(rect.bottom, clientY)),
  });

  const dragBoxFraction = (drag: DragState): number[] | null => {
    const w = drag.rect.width;
    const h = drag.rect.height;
    if (w <= 0 || h <= 0) return null;
    const left = (Math.min(drag.startX, drag.currentX) - drag.rect.left) / w;
    const top = (Math.min(drag.startY, drag.currentY) - drag.rect.top) / h;
    const bw = Math.abs(drag.currentX - drag.startX) / w;
    const bh = Math.abs(drag.currentY - drag.startY) / h;
    return normalizeBox([left, top, bw, bh]);
  };

  const onPointerDown = (e: PointerEvent) => {
    if (!state.regionSelect?.enabled || e.button !== 0 || state.drag !== null) return;
    const target = e.target as HTMLElement | null;
    const section = target?.closest?.('section.pdf-page') as HTMLElement | null;
    if (!section || !root.contains(section)) return;
    const pageNum = Number(section.dataset.page);
    if (!Number.isInteger(pageNum) || pageNum < 1) return;
    if (state.regionSelect.mode !== 'box') {
      if (target?.closest?.('.textLayer span')) return;
      if (state.nativeTextPages.has(pageNum)) return;
    }
    const rect = section.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const pt = clampPt(e.clientX, e.clientY, rect);
    const draftEl = document.createElement('div');
    draftEl.className = 'pdf-region pdf-region-draft';
    Object.assign(draftEl.style, formatBoxStyle([
      (pt.x - rect.left) / rect.width,
      (pt.y - rect.top) / rect.height,
      0,
      0,
    ]));
    section.append(draftEl);
    try { section.setPointerCapture?.(e.pointerId); } catch { /* ignore */ }
    state.drag = {
      pointerId: e.pointerId,
      page: pageNum,
      sectionEl: section,
      draftEl,
      rect,
      startX: pt.x,
      startY: pt.y,
      currentX: pt.x,
      currentY: pt.y,
    };
    e.preventDefault();
  };

  const onPointerMove = (e: PointerEvent) => {
    const drag = state.drag;
    if (!drag || e.pointerId !== drag.pointerId) return;
    const pt = clampPt(e.clientX, e.clientY, drag.rect);
    drag.currentX = pt.x;
    drag.currentY = pt.y;
    const left = Math.min(drag.startX, drag.currentX) - drag.rect.left;
    const top = Math.min(drag.startY, drag.currentY) - drag.rect.top;
    const bw = Math.abs(drag.currentX - drag.startX);
    const bh = Math.abs(drag.currentY - drag.startY);
    Object.assign(drag.draftEl.style, formatBoxStyle([
      left / drag.rect.width,
      top / drag.rect.height,
      bw / drag.rect.width,
      bh / drag.rect.height,
    ]));
  };

  const onPointerUp = (e: PointerEvent) => {
    const drag = state.drag;
    if (!drag || e.pointerId !== drag.pointerId) return;
    const pt = clampPt(e.clientX, e.clientY, drag.rect);
    drag.currentX = pt.x;
    drag.currentY = pt.y;
    const dx = Math.abs(drag.currentX - drag.startX);
    const dy = Math.abs(drag.currentY - drag.startY);
    const boxDisplay = dx >= MIN_DRAG_PX && dy >= MIN_DRAG_PX ? dragBoxFraction(drag) : null;
    const page = drag.page;
    const cb = state.regionSelect?.onSelect;
    cancelDrag(state);
    if (boxDisplay && cb) {
      const canonical = unrotateBox(boxDisplay, state.landscape ? 90 : 0);
      if (canonical) cb({ page, box: canonical });
    }
  };

  const onPointerAbort = (e: PointerEvent) => {
    if (state.drag && e.pointerId === state.drag.pointerId) cancelDrag(state);
  };

  root.addEventListener('pointerdown', onPointerDown);
  root.addEventListener('pointermove', onPointerMove);
  root.addEventListener('pointerup', onPointerUp);
  root.addEventListener('pointercancel', onPointerAbort);
  root.addEventListener('lostpointercapture', onPointerAbort);

  state.cleanupListeners = () => {
    root.removeEventListener('pointerdown', onPointerDown);
    root.removeEventListener('pointermove', onPointerMove);
    root.removeEventListener('pointerup', onPointerUp);
    root.removeEventListener('pointercancel', onPointerAbort);
    root.removeEventListener('lostpointercapture', onPointerAbort);
  };
}

/** Renders a .pdf into a fresh element. */
export async function render(data: ArrayBuffer, opts?: { pages?: PdfPageMeta[]; landscape?: boolean }): Promise<HTMLElement> {
  const pdf = await open(data);
  const root = document.createElement('div');
  const landscape = Boolean(opts?.landscape);
  root.className = landscape ? 'original-pdf landscape' : 'original-pdf';
  const ocrPages = new Map<number, OcrWord[]>();
  if (Array.isArray(opts?.pages)) {
    for (const p of opts.pages) {
      if (Number.isInteger(p?.page) && Array.isArray(p.ocr_words) && p.ocr_words.length) {
        ocrPages.set(p.page, p.ocr_words);
      }
    }
  }
  const state: State = {
    pdf,
    pages: new Map(),
    drawn: [],
    drawing: new Set(),
    nativeTextPages: new Set(),
    ocrPages,
    regions: [],
    landscape,
    orientationEpoch: 0,
    renderTasks: new Map(),
    textTasks: new Set(),
    zoom: 1,
    regionSelect: null,
    drag: null,
  };
  states.set(root, state);

  const numbers = Array.from({ length: pdf.numPages }, (_, i) => i + 1);
  // Sizes first (cheap), so the scrollbar is right before any text arrives.
  for (const n of numbers) {
    const page = await pdf.getPage(n);
    state.pages.set(n, page);
    const viewport = page.getViewport({ scale: SCALE, rotation: effectiveRotation(page.rotate, landscape) });
    const section = document.createElement('section');
    section.className = 'pdf-page';
    section.dataset.page = String(n);
    section.setAttribute('aria-label', `Page ${n}`);
    section.style.width = `${viewport.width}px`;
    section.style.height = `${viewport.height}px`;
    section.style.setProperty('--scale-factor', String(SCALE));
    const text = document.createElement('div');
    text.className = 'textLayer pdf-text';
    section.append(text);
    root.append(section);
  }
  const epoch = state.orientationEpoch;
  // Then every page's text, so any citation can be found wherever it is.
  await pool(numbers, TEXT_CONCURRENCY, n => buildTextOrOcrLayer(root, state, n, epoch));
  return root;
}

/** Supplies or updates OCR word bounding boxes for scanned pages (those with 0 native spans). */
export function setOcrLayout(root: HTMLElement, ocrPages: PdfPageMeta[]) {
  const state = states.get(root);
  if (!state) return;
  if (Array.isArray(ocrPages)) {
    for (const p of ocrPages) {
      if (!Number.isInteger(p?.page)) continue;
      if (Array.isArray(p.ocr_words) && p.ocr_words.length) state.ocrPages.set(p.page, p.ocr_words);
      else state.ocrPages.delete(p.page);
    }
  }
  for (const [n, page] of state.pages) {
    if (state.nativeTextPages.has(n)) continue;
    const section = root.querySelector<HTMLElement>(`section.pdf-page[data-page="${n}"]`);
    const container = section?.querySelector<HTMLElement>('.pdf-text');
    if (!section || !container) continue;
    const words = state.ocrPages.get(n);
    if (words && words.length) {
      const vp = page.getViewport({ scale: SCALE, rotation: effectiveRotation(page.rotate, state.landscape) });
      applyOcrLayer(state, section, container, n, vp);
    } else if (container.classList.contains('ocr-text')) {
      container.replaceChildren();
      container.classList.remove('ocr-text');
      delete section.dataset.scanned;
    }
  }
  updateRegionSelectTargets(root, state);
}

/** Enables or disables pointer drag-box region selection, emitting canonical [0..1] { page, box }. */
export function setRegionSelect(root: HTMLElement, opts: RegionSelectOptions | null) {
  const state = states.get(root);
  if (!state) return;
  cancelDrag(state);
  if (!opts || !opts.enabled) {
    state.regionSelect = null;
    updateRegionSelectTargets(root, state);
    return;
  }
  attachDragListeners(root, state);
  state.regionSelect = { enabled: true, mode: opts.mode || 'auto', onSelect: opts.onSelect };
  updateRegionSelectTargets(root, state);
}

export function onRegionSelect(root: HTMLElement, cb: ((selection: RegionSelection) => void) | null) {
  setRegionSelect(root, cb ? { enabled: true, mode: 'auto', onSelect: cb } : null);
}

/** One element per page, for the page control. */
export const pages = (root: HTMLElement) => [...root.querySelectorAll<HTMLElement>('section.pdf-page')];

async function draw(root: HTMLElement, n: number) {
  const state = states.get(root);
  if (!state || state.drawing.has(n) || state.drawn.includes(n)) return;
  const epoch = state.orientationEpoch;
  const section = root.querySelector<HTMLElement>(`section.pdf-page[data-page="${n}"]`);
  const page = state.pages.get(n);
  if (!section || !page) return;
  state.drawing.add(n);
  try {
    const canvas = await picture(root, state, page, n, epoch);
    if (!canvas || states.get(root) !== state || state.orientationEpoch !== epoch) return;
    section.prepend(canvas);
    state.drawn.push(n);
    // Release the oldest pictures: a long document must not hold them all.
    while (state.drawn.length > MAX_DRAWN) release(root, state.drawn.shift()!);
  } catch { /* a page that cannot be drawn keeps its text layer */ }
  finally { state.drawing.delete(n); }
}

/** How many canvas pixels a page needs for each CSS pixel: the screen's density, and more when zoomed in. */
const wantedResolution = (state: State) => Math.min(4, Math.min(2, window.devicePixelRatio || 1) * Math.max(1, state.zoom));

/** One page's picture, drawn finely enough for the screen and the zoom it is seen at. */
async function picture(root: HTMLElement, state: State, page: pdfjs.PDFPageProxy, n: number, epoch: number): Promise<HTMLCanvasElement | null> {
  const res = wantedResolution(state);
  const viewport = page.getViewport({ scale: SCALE, rotation: effectiveRotation(page.rotate, state.landscape) });
  const canvas = document.createElement('canvas');
  canvas.className = 'pdf-canvas';
  canvas.width = Math.floor(viewport.width * res);
  canvas.height = Math.floor(viewport.height * res);
  canvas.dataset.res = String(res);
  canvas.setAttribute('aria-hidden', 'true');
  const prev = state.renderTasks.get(n);
  if (prev) { try { prev.cancel(); } catch { /* ignore */ } }
  const task = page.render({ canvas, viewport, transform: res === 1 ? undefined : [res, 0, 0, res, 0, 0] });
  state.renderTasks.set(n, task);
  try {
    await task.promise;
  } finally {
    if (state.renderTasks.get(n) === task) state.renderTasks.delete(n);
  }
  if (states.get(root) !== state || state.orientationEpoch !== epoch) {
    canvas.width = canvas.height = 0;
    return null;
  }
  return canvas;
}

async function redraw(root: HTMLElement, state: State, n: number, force = false) {
  const epoch = state.orientationEpoch;
  const old = root.querySelector<HTMLCanvasElement>(`section.pdf-page[data-page="${n}"] > canvas.pdf-canvas`);
  const page = state.pages.get(n);
  if (!old || !page || state.drawing.has(n) || (!force && Number(old.dataset.res) >= wantedResolution(state))) return;
  state.drawing.add(n);
  try {
    const sharp = await picture(root, state, page, n, epoch);
    if (!sharp || states.get(root) !== state || state.orientationEpoch !== epoch) return;
    if (old.isConnected) { old.replaceWith(sharp); old.width = old.height = 0; }
  } catch { /* the coarser picture stays on screen */ }
  finally { state.drawing.delete(n); }
}

/** Zooming scales the pictures already on screen at once (the workspace's CSS does that). Once the zoom has been still for a
 *  moment, pictures too coarse for it are drawn again and swapped in, so a page is never blank. */
export function setZoom(root: HTMLElement, zoom: number) {
  const state = states.get(root);
  if (!state || Math.abs(state.zoom - zoom) < 0.001) return;
  state.zoom = zoom;
  window.clearTimeout(state.sharpen);
  state.sharpen = window.setTimeout(() => { for (const n of [...state.drawn]) void redraw(root, state, n); }, 250);
}

/** Toggles Portrait vs Landscape (like Acrobat / macOS Preview: +90 deg viewport rotation), epoch-guarded. */
export async function setOrientation(root: HTMLElement, landscape: boolean): Promise<void> {
  const state = states.get(root);
  if (!state) return;
  const next = Boolean(landscape);
  if (state.landscape === next) return;
  state.landscape = next;
  const epoch = ++state.orientationEpoch;

  cancelDrag(state);
  for (const task of state.renderTasks.values()) { try { task.cancel(); } catch { /* ignore */ } }
  state.renderTasks.clear();
  for (const task of state.textTasks) { try { task.cancel(); } catch { /* ignore */ } }
  state.textTasks.clear();
  state.drawing.clear();

  root.classList.toggle('landscape', next);
  for (const [n, page] of state.pages) {
    const section = root.querySelector<HTMLElement>(`section.pdf-page[data-page="${n}"]`);
    if (!section) continue;
    const viewport = page.getViewport({ scale: SCALE, rotation: effectiveRotation(page.rotate, next) });
    section.style.width = `${viewport.width}px`;
    section.style.height = `${viewport.height}px`;
    section.style.setProperty('--scale-factor', String(SCALE));
  }
  fit(root, state);
  renderRegions(root, state);

  const allPages = [...state.pages.keys()];
  const textWork = pool(allPages, TEXT_CONCURRENCY, n => buildTextOrOcrLayer(root, state, n, epoch));
  const canvasWork = Promise.all([...state.drawn].map(n => redraw(root, state, n, true)));
  await Promise.all([textWork, canvasWork]);
}

function release(root: HTMLElement, n: number) {
  const canvas = root.querySelector<HTMLCanvasElement>(`section.pdf-page[data-page="${n}"] > canvas.pdf-canvas`);
  if (canvas) { canvas.width = canvas.height = 0; canvas.remove(); }
}

/** Called each time the original is put on screen: draws pages as they come
 *  near the viewport and keeps the page fitted to its container. */
export function attached(root: HTMLElement) {
  const state = states.get(root);
  if (!state) return;
  state.observer?.disconnect();
  state.resize?.disconnect();
  state.observer = new IntersectionObserver(entries => {
    for (const e of entries) {
      const n = Number((e.target as HTMLElement).dataset.page);
      if (e.isIntersecting) void draw(root, n);
    }
  }, { rootMargin: '900px 0px' });
  pages(root).forEach(p => state.observer!.observe(p));
  const onResize = () => fit(root, state);
  onResize();
  state.resize = new ResizeObserver(onResize);
  if (root.parentElement) state.resize.observe(root.parentElement);
}

/** Marks regions of pages: evidence read from a picture or a scanned page, which
 *  has no text to highlight. Each region is {page, box: [x, y, w, h] as fractions
 *  of the page, classes, id?}. */
export function paintRegions(root: HTMLElement, regions: PdfRegion[]) {
  const state = states.get(root);
  if (state) state.regions = Array.isArray(regions) ? regions.slice() : [];
  else if (!regions?.length) { clearRegions(root); return; }

  if (state) {
    renderRegions(root, state);
  } else {
    clearRegions(root);
    for (const r of regions) {
      const section = root.querySelector<HTMLElement>(`section.pdf-page[data-page="${r.page}"]`);
      if (!section) continue;
      const rawBoxes = Array.isArray(r.boxes) && r.boxes.length ? r.boxes : r.box ? [r.box] : [];
      let firstForRegion = true;
      for (const rawBox of rawBoxes) {
        const norm = normalizeBox(rawBox);
        if (!norm) continue;
        const mark = document.createElement('div');
        mark.className = ['pdf-region', ...r.classes].join(' ');
        mark.dataset.viewerRegion = '';
        Object.assign(mark.style, formatBoxStyle(norm));
        if (r.id && firstForRegion && !document.getElementById(r.id)) { mark.id = r.id; mark.tabIndex = -1; }
        firstForRegion = false;
        section.append(mark);
      }
    }
  }
}

export function clearRegions(root: HTMLElement) {
  const state = states.get(root);
  if (state) state.regions = [];
  root.querySelectorAll('[data-viewer-region]').forEach(el => el.remove());
}

/** Frees the pdf.js document and everything drawn. */
export function destroy(root: HTMLElement) {
  const state = states.get(root);
  if (!state) return;
  state.orientationEpoch++;
  window.clearTimeout(state.sharpen);
  cancelDrag(state);
  state.cleanupListeners?.();
  for (const task of state.renderTasks.values()) { try { task.cancel(); } catch { /* ignore */ } }
  state.renderTasks.clear();
  for (const task of state.textTasks) { try { task.cancel(); } catch { /* ignore */ } }
  state.textTasks.clear();
  state.observer?.disconnect();
  state.resize?.disconnect();
  state.drawn.forEach(n => release(root, n));
  void state.pdf.loadingTask.destroy();   // pdf.js 6 moved destroy() from the document to its loading task
  states.delete(root);
}

/** The first page for the file list, at its natural size. */
export async function thumbnail(data: ArrayBuffer): Promise<{ element: HTMLElement; width: number; height: number }> {
  const pdf = await open(data);
  try {
    const page = await pdf.getPage(1);
    const viewport = page.getViewport({ scale: 1 });
    const canvas = document.createElement('canvas');
    canvas.width = Math.floor(viewport.width);
    canvas.height = Math.floor(viewport.height);
    await page.render({ canvas, viewport }).promise;
    const element = document.createElement('div');
    element.className = 'original-pdf thumb-pdf';
    element.style.background = '#fff';
    element.append(canvas);
    return { element, width: viewport.width, height: viewport.height };
  } finally { void pdf.loadingTask.destroy(); }
}
