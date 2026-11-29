/* Citely redesign helpers, taken from the saved previews (docs/previews/astryx/source/kit.js). Namespaced as RD because citely.js and
   citely-org.js share one global scope. Loaded before them. */
window.RD = (() => {
const P={
  send:'M5 12h13M12 5l7 7-7 7', at:'M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0zM16 12v1.5a2.5 2.5 0 0 0 5 0V12a9 9 0 1 0-3.5 7.1',
  lock:'M6 11h12v9H6zM9 11V8a3 3 0 0 1 6 0v3', history:'M3 12a9 9 0 1 0 3-6.7M3 4v5h5M12 7v5l3 2',
  pen:'M4 20h4L19 9l-4-4L4 16v4zM14 6l4 4', note:'M6 3h9l4 4v14H6zM14 3v5h5M9 13h7M9 17h5',
  chat:'M4 5h16v11H9l-5 4z', doc:'M6 3h9l4 4v14H6zM14 3v5h5', users:'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M2 21v-1a6 6 0 0 1 12 0v1M16 3.5a4 4 0 0 1 0 7.5M18 15a5 5 0 0 1 4 5v1',
  wifi:'M2 9a15 15 0 0 1 20 0M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M12 19.5h.01', off:'M3 3l18 18M8.5 16a5 5 0 0 1 5.5-1M5 12.5a10 10 0 0 1 4.6-2.5M2 9a15 15 0 0 1 6-3.4M12 19.5h.01M17 12.5a10 10 0 0 0-2-1.4',
  refresh:'M20 12a8 8 0 1 1-2.3-5.7M20 4v5h-5', download:'M12 3v12M7 10l5 5 5-5M4 19h16', upload:'M12 17V5M7 10l5-5 5 5M4 19h16',
  trash:'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6', more:'M5 12h.01M12 12h.01M19 12h.01', close:'M6 6l12 12M18 6L6 18',
  check:'M5 12.5l4.5 4.5L19 7', clock:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2', alert:'M12 3L2 20h20zM12 10v4M12 17h.01',
  info:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 11v6M12 7.5h.01', down:'M12 5v14M5 12l7 7 7-7', back:'M19 12H5M11 6l-6 6 6 6',
  export:'M12 3v12M7 8l5-5 5 5M5 14v6h14v-6', shield:'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z', spark:'M12 3v6M12 15v6M3 12h6M15 12h6M6 6l3 3M15 15l3 3M18 6l-3 3M9 15l-3 3',
  chev:'M6 9l6 6 6-6', chevr:'M9 6l6 6-6 6', chevl:'M15 6l-6 6 6 6', home:'M3 10l9-7 9 7v10H3zM9 20v-7h6v7', folder:'M3 6h7l2 3h9v11H3z',
  search:'M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM15 15l6 6', plus:'M12 5v14M5 12h14', grid:'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',
  list:'M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01', settings:'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z',
  quote:'M4 5h6v8H6c0 3-1 5-3 6M14 5h6v8h-4c0 3-1 5-3 6', panel:'M3 4h18v16H3zM9 4v16', tune:'M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0M14 4v4M8 10v4M16 16v4',
  sun:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.4 1.4M17.6 17.6L19 19M5 19l1.4-1.4M17.6 6.4L19 5', moon:'M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z',
  mail:'M3 6h18v12H3zM3 7l9 6 9-6', key:'M14 10a4 4 0 1 1-3.5-4M10.5 10L21 20M17 16l2-2M19 18l2-2', eye:'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z',
  arrow:'M7 17L17 7M8 7h9v9', google:'', github:'', tag:'M3 12V3h9l9 9-9 9zM7.5 7.5h.01', ext:'M14 4h6v6M20 4l-9 9M18 14v6H4V6h6',
  cite:'M5 4h14v16H5zM9 9h6M9 13h4', drag:'M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01', logout:'M15 4h4v16h-4M10 17l-5-5 5-5M5 12h11'
};
const ico=(k,cls='i')=>`<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${P[k]||P.doc}"/></svg>`;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const ORG_COLORS = ['#C93A26', '#2F62C9', '#1E7A45', '#7A4FB5', '#C05A14', '#0E7C86', '#9C3D6B', '#3B3B36'];
  const initials = n => String(n || '').trim().split(/\s+/).map(w => [...w][0] || '').join('').slice(0, 2).toUpperCase();
  /* An organization's icon: a Lucide icon on a colour, initials on a colour, or (photo) initials until the logo has loaded. */
  const orgIcon = (ic, size, name, orgId = '', inviteId = '') => {
    ic = ic || { kind: 'mono', color: 0 };
    const bg = ORG_COLORS[ic.color] || ORG_COLORS[0], box = `width:${size}px;height:${size}px`;
    if (ic.kind === 'icon') {
      const found = ((window.RD_ORG_ICONS || {})[ic.set] || []).find(x => x[0] === ic.name);
      if (found) return `<span class="org-ic" style="${box};background:${bg}"><svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${found[1]}</svg></span>`;
    }
    return `<span class="org-ic"${ic.kind === 'photo' ? (inviteId ? ` data-invite-logo="${esc(inviteId)}"` : ` data-org-logo="${esc(orgId)}"`) + ` data-logo-v="${esc(ic.v || '')}"` : ''} style="${box};background:${bg};font-size:${Math.round(size * .38)}px">${esc(initials(name))}</span>`;
  };
  const SHAPES = { circle: '<circle cx="12" cy="12" r="8" fill="currentColor"/>', tri: '<path d="M12 3l9 17H3z" fill="currentColor"/>', square: '<rect x="4" y="4" width="16" height="16" fill="currentColor"/>', diamond: '<path d="M12 2l10 10-10 10L2 12z" fill="currentColor"/>', ring: '<circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" stroke-width="4"/>', bar: '<rect x="3" y="8" width="18" height="8" fill="currentColor"/>' };
  const shapeSvg = s => `<svg viewBox="0 0 24 24" aria-hidden="true">${SHAPES[s] || SHAPES.circle}</svg>`;
  const MEMBER = ['#8a5a00', '#2459c4', '#276b43', '#7a3fb5', '#b3321f', '#0f7480'], MEMBER_SHAPE = ['circle', 'tri', 'square', 'diamond', 'bar', 'ring'];
  /* A person: initials on their colour with a shape, so colour is never the only cue (lib/org-people.mjs decides the colour). */
  const personAv = (colour, text, size = '', former = false) => former
    ? `<span class="av former ${size}" title="Former member" aria-hidden="true">–</span>`
    : `<span class="av ${size}" style="--c:${colour}" aria-hidden="true">${esc(text)}<span class="shape">${shapeSvg(MEMBER_SHAPE[Math.max(0, MEMBER.indexOf(colour))])}</span></span>`;
  const EXT = { PDF: '#B42318', DOCX: '#2F62C9', XLSX: '#1E7A45', PPTX: '#C05A14', TXT: '#5E5D59', PNG: '#7A4FB5', JPG: '#7A4FB5' };
  return { P, ico, esc, ORG_COLORS, initials, orgIcon, SHAPES, shapeSvg, personAv, EXT };
})();
