import test from 'node:test';
import assert from 'node:assert/strict';
import { collectText, locate, paintMarks, selectionAnchor } from '../lib/viewer-dom.mjs';

function makeFakeDoc() {
  let nextId = 1;
  const byId = new Map();

  class FakeNode {
    constructor(nodeType) {
      this.nodeType = nodeType;
      this.parentNode = null;
      this.parentElement = null;
      this.childNodes = [];
      this.ownerDocument = doc;
    }
    contains(other) {
      let cur = other;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentNode;
      }
      return false;
    }
  }

  class FakeText extends FakeNode {
    constructor(value) {
      super(3);
      this.nodeValue = String(value);
    }
    get textContent() { return this.nodeValue; }
    set textContent(v) { this.nodeValue = String(v); }
    replaceWith(...nodes) {
      const p = this.parentNode;
      if (!p) return;
      const flat = [];
      for (const n of nodes) {
        if (n instanceof FakeFragment) flat.push(...n.childNodes);
        else flat.push(n);
      }
      const idx = p.childNodes.indexOf(this);
      p.childNodes.splice(idx, 1, ...flat);
      for (const c of flat) { c.parentNode = p; c.parentElement = p instanceof FakeElement ? p : null; }
      this.parentNode = null;
      this.parentElement = null;
    }
  }

  class FakeFragment extends FakeNode {
    constructor() { super(11); }
    append(...nodes) {
      for (const n of nodes) {
        if (n instanceof FakeFragment) { this.append(...n.childNodes); continue; }
        n.parentNode = this;
        this.childNodes.push(n);
      }
    }
  }

  class FakeElement extends FakeNode {
    constructor(tagName) {
      super(1);
      this.tagName = tagName.toUpperCase();
      this.dataset = {};
      this._className = '';
      this._id = '';
      this.tabIndex = 0;
    }
    get className() { return this._className; }
    set className(v) { this._className = String(v); }
    get classList() {
      const self = this;
      return {
        contains: c => self._className.split(/\s+/).includes(c),
        add: c => { const s = new Set(self._className.split(/\s+/).filter(Boolean)); s.add(c); self._className = [...s].join(' '); },
      };
    }
    get id() { return this._id; }
    set id(v) {
      if (this._id && byId.get(this._id) === this) byId.delete(this._id);
      this._id = String(v);
      if (this._id) byId.set(this._id, this);
    }
    get textContent() { return this.childNodes.map(c => c.textContent).join(''); }
    set textContent(v) {
      this.childNodes = [];
      if (v) this.append(doc.createTextNode(String(v)));
    }
    append(...nodes) {
      for (const n of nodes) {
        if (n instanceof FakeFragment) { this.append(...n.childNodes); continue; }
        n.parentNode = this;
        n.parentElement = this;
        this.childNodes.push(n);
      }
    }
    matches(sel) {
      return sel.split(',').map(s => s.trim()).some(part => {
        if (part === '[data-page]') return 'page' in this.dataset;
        if (part === 'section.docx') return this.tagName === 'SECTION' && this.classList.contains('docx');
        if (part === 'mark') return this.tagName === 'MARK';
        if (part.startsWith('.')) return this.classList.contains(part.slice(1));
        return this.tagName === part.toUpperCase();
      });
    }
    closest(sel) {
      let cur = this;
      while (cur) {
        if (cur instanceof FakeElement && cur.matches(sel)) return cur;
        cur = cur.parentElement;
      }
      return null;
    }
    querySelectorAll(sel) {
      const out = [];
      const walk = el => {
        for (const c of el.childNodes) {
          if (c instanceof FakeElement) {
            if (c.matches(sel)) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    }
  }

  const doc = {
    createElement: tag => new FakeElement(tag),
    createTextNode: text => new FakeText(text),
    createDocumentFragment: () => new FakeFragment(),
    getElementById: id => byId.get(id) || null,
    createTreeWalker(root, what, filter) {
      const nodes = [];
      const walk = n => {
        for (const c of n.childNodes) {
          if (c.nodeType === 3 && (what & 4)) {
            if (!filter || filter.acceptNode(c) === 1) nodes.push(c);
          }
          if (c.childNodes.length) walk(c);
        }
      };
      walk(root);
      let i = -1;
      return { nextNode: () => (++i < nodes.length ? nodes[i] : null) };
    },
    _nextId: () => nextId++,
  };
  globalThis.NodeFilter = { SHOW_TEXT: 4, FILTER_ACCEPT: 1, FILTER_REJECT: 2 };
  return doc;
}

function el(doc, tag, opts = {}, children = []) {
  const e = doc.createElement(tag);
  if (opts.className) e.className = opts.className;
  if (opts.dataset) Object.assign(e.dataset, opts.dataset);
  for (const c of children) e.append(typeof c === 'string' ? doc.createTextNode(c) : c);
  return e;
}

function makeRange(startNode, startOffset, endNode, endOffset, commonAncestor) {
  const allNodes = [];
  const collect = n => { allNodes.push(n); for (const c of n.childNodes) collect(c); };
  collect(commonAncestor);
  const sIdx = allNodes.indexOf(startNode);
  const eIdx = allNodes.indexOf(endNode);
  return {
    collapsed: startNode === endNode && startOffset === endOffset,
    commonAncestorContainer: commonAncestor,
    startContainer: startNode,
    startOffset,
    endContainer: endNode,
    endOffset,
    intersectsNode(n) {
      const idx = allNodes.indexOf(n);
      return idx >= sIdx && idx <= eIdx;
    },
  };
}

test('collectText inserts spaces between adjacent .pdf-text and .ocr-text spans without breaking segment offsets', () => {
  const doc = makeFakeDoc();
  const root = el(doc, 'div', { className: 'original-pdf' }, [
    el(doc, 'section', { className: 'pdf-page', dataset: { page: '1' } }, [
      el(doc, 'div', { className: 'textLayer pdf-text' }, [
        el(doc, 'span', {}, ['Quarterly']),
        el(doc, 'span', {}, ['revenue']),
        el(doc, 'span', {}, ['grew.']),
      ]),
    ]),
    el(doc, 'section', { className: 'pdf-page', dataset: { page: '2' } }, [
      el(doc, 'div', { className: 'textLayer pdf-text ocr-text' }, [
        el(doc, 'span', {}, ['Total']),
        el(doc, 'span', {}, ['$42']),
      ]),
    ]),
  ]);

  const collected = collectText(root);
  assert.equal(collected.map.text, 'Quarterly revenue grew. Total $42');
  assert.equal(collected.segments.length, 5);
  assert.equal(collected.raw.slice(collected.segments[0].start, collected.segments[0].end), 'Quarterly');
  assert.equal(collected.raw.slice(collected.segments[1].start, collected.segments[1].end), 'revenue');
  assert.equal(collected.raw.slice(collected.segments[3].start, collected.segments[3].end), 'Total');
  assert.equal(collected.raw.slice(collected.segments[4].start, collected.segments[4].end), '$42');
});

test('collectText does NOT insert spaces between inline DOCX spans', () => {
  const doc = makeFakeDoc();
  const root = el(doc, 'div', { className: 'original-docx' }, [
    el(doc, 'section', { className: 'docx' }, [
      el(doc, 'p', {}, [
        el(doc, 'span', {}, ['caf']),
        el(doc, 'span', {}, ['é']),
      ]),
    ]),
  ]);

  const collected = collectText(root);
  assert.equal(collected.map.text, 'café');
});

test('locate and paintMarks highlight across spaced PDF spans cleanly', () => {
  const doc = makeFakeDoc();
  const span1 = el(doc, 'span', {}, ['Quarterly']);
  const span2 = el(doc, 'span', {}, ['revenue']);
  const span3 = el(doc, 'span', {}, ['grew.']);
  const root = el(doc, 'div', { className: 'original-pdf' }, [
    el(doc, 'section', { className: 'pdf-page', dataset: { page: '1' } }, [
      el(doc, 'div', { className: 'textLayer pdf-text' }, [span1, span2, span3]),
    ]),
  ]);

  const collected = collectText(root);
  const hit = locate(collected, { quote: 'Quarterly revenue', before: '', after: ' grew.' });
  assert.equal(hit.status, 'resolved');
  paintMarks(root, collected, [{ start: hit.start, end: hit.end, classes: ['permanent-mark'] }]);
  const marks = root.querySelectorAll('mark');
  assert.equal(marks.length, 2);
  assert.equal(marks[0].textContent, 'Quarterly');
  assert.equal(marks[1].textContent, 'revenue');
  assert.equal(span3.textContent, 'grew.');
});

test('selectionAnchor emits pageHint and occurrence for 1-char and repeated selections inside paged containers', () => {
  const doc = makeFakeDoc();
  const t1 = doc.createTextNode('a alpha');
  const t2 = doc.createTextNode('a beta a gamma');
  const root = el(doc, 'div', { className: 'original-pdf' }, [
    el(doc, 'section', { className: 'pdf-page', dataset: { page: '1' } }, [
      el(doc, 'div', { className: 'textLayer pdf-text' }, [el(doc, 'span', {}, [t1])]),
    ]),
    el(doc, 'section', { className: 'pdf-page', dataset: { page: '2' } }, [
      el(doc, 'div', { className: 'textLayer pdf-text' }, [el(doc, 'span', {}, [t2])]),
    ]),
  ]);

  const collected = collectText(root);
  // Select the 2nd 'a' on page 2 (index 7 in 'a beta a gamma')
  const secondA = t2.nodeValue.indexOf('a gamma');
  const range = makeRange(t2, secondA, t2, secondA + 1, root);
  const anchor = selectionAnchor(root, collected, range);
  assert.equal(anchor.quote, 'a');
  assert.equal(anchor.pageHint, 2);
  assert.equal(anchor.occurrence, 1);

  // Also works inside section.docx (1-based section index)
  const dt1 = doc.createTextNode('x');
  const dt2 = doc.createTextNode('x y x');
  const docxRoot = el(doc, 'div', { className: 'original-docx' }, [
    el(doc, 'section', { className: 'docx' }, [el(doc, 'p', {}, [dt1])]),
    el(doc, 'section', { className: 'docx' }, [el(doc, 'p', {}, [dt2])]),
  ]);
  const docxCollected = collectText(docxRoot);
  const secondX = dt2.nodeValue.lastIndexOf('x');
  const docxAnchor = selectionAnchor(docxRoot, docxCollected, makeRange(dt2, secondX, dt2, secondX + 1, docxRoot));
  assert.equal(docxAnchor.quote, 'x');
  assert.equal(docxAnchor.pageHint, 2);
  assert.equal(docxAnchor.occurrence, 1);
});
