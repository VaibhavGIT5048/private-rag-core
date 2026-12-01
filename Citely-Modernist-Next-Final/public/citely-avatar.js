/* The avatar picker and the avatar drawing, copied from the saved design (docs/previews/astryx/source/app.js, "avatars") and joined to the account:
   the picked settings are the profile's `avatar` (exactly {theme, skin, hairColor, bg, parts, initials}, the shape the server validates).
   The picker's own screen state (tab, part group) is kept apart and never saved. Drawing needs citely-avatune.js (Avatune, MIT; art credits in Settings). */
(function () {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const SKIN = [['#F7DDC9', 'Tone 1, very light'], ['#F1C9A5', 'Tone 2, light'], ['#E8B48F', 'Tone 3, light warm'], ['#D9A066', 'Tone 4, medium light'], ['#C68642', 'Tone 5, medium'], ['#B37446', 'Tone 6, medium warm'], ['#9C6339', 'Tone 7, medium deep'], ['#8D5524', 'Tone 8, tan deep'], ['#6E4228', 'Tone 9, deep'], ['#5A3825', 'Tone 10, deep warm'], ['#452A1B', 'Tone 11, very deep'], ['#2F1D14', 'Tone 12, deepest']];
  const HAIRC = [['#1B1311', 'Black'], ['#3B2416', 'Dark brown'], ['#6A4328', 'Brown'], ['#8E3B22', 'Auburn'], ['#C2672F', 'Ginger'], ['#D9B26A', 'Blonde'], ['#EEE3C4', 'Platinum'], ['#8E8E8E', 'Grey'], ['#F2F2F2', 'White'], ['#3E63DD', 'Blue'], ['#D6409F', 'Pink'], ['#8E4EC6', 'Purple'], ['#2E9E6E', 'Green']];
  const BGS = ['#FDE6E0', '#E6EEFF', '#E3F4EA', '#F3E8FF', '#FFF4D6', '#E2F3F5', '#ECEBE6', '#2B2C26'];
  const THEMES = [['micah', 'Micah'], ['kyute', 'Kyute'], ['ashley', 'Ashley Seo'], ['nevmstas', 'Nevmstas'], ['miniavs', 'Miniavs'], ['yanliu', 'Yan Liu'], ['ashleyy', 'Ashleyy'], ['pacovqzz', 'Paco'], ['pawel', 'Pawel Olek']];
  const HAPPY = {micah: ['smile', 'laughing', 'smirk'], kyute: ['smile1', 'smile2', 'smileOpen', 'lipsSmile', 'openDimples'], ashley: ['gapSmile', 'openedSmile', 'teethSmile', 'awkwardSmile'], nevmstas: ['smile', 'bigSmile', 'laugh'], miniavs: ['standard', 'toothless'], yanliu: ['smile'], ashleyy: ['smile', 'standard'], pacovqzz: ['happy'], pawel: ['smile', 'tongue1', 'small']};
  const CATS = [['hair', 'Hair'], ['eyes', 'Eyes'], ['mouth', 'Mouth'], ['faceHair', 'Facial hair'], ['glasses', 'Glasses'], ['accessories', 'Accessories'], ['body', 'Clothes']];
  const DEFAULT = {theme: 'micah', skin: 6, hairColor: 0, bg: 0, parts: {mouth: 'smile'}, initials: false};
  const ico = (n, c) => window.RD ? window.RD.ico(n, c) : '';
  const themeOf = n => typeof AvatuneKit !== 'undefined' ? AvatuneKit.themes[n] : null;
  const optionsOf = (n, cat) => { const t = themeOf(n); return t && t[cat] ? Object.keys(t[cat]) : []; };
  const FIXED = {   // theme -> category -> part -> the hard-coded hair colours it ignores the chosen colour for
    ashley: {hair: {shortHair: ['#E9B729', '#DFAF27']}},
    pacovqzz: {hair: Object.fromEntries(['curly', 'long', 'medium', 'mohawk', 'short'].map(p => [p, ['#000']]))},
    pawel: {hair: Object.fromEntries(['bald', 'curly', 'elvis', 'mediumTopknot', 'shortTopknot', 'stylish'].map(p => [p, ['#2B2B2B']]))},
    micah: {faceHair: {scruff: ['#000']}},
    kyute: {eyebrows: {thin: ['#150C0C'], thinCurly: ['#150C0C'], thinWide: ['#150C0C']}},
  };
  const HEADWEAR = {micah: ['turban'], ashley: ['hijab'], yanliu: ['hijab'], pacovqzz: ['curlyBandana', 'longBeanie', 'mediumCap'], pawel: ['beanie']};
  (() => {
    if (typeof AvatuneKit === 'undefined') return;
    for (const [th, cats] of Object.entries(FIXED)) for (const [cat, parts] of Object.entries(cats)) for (const [name, hexes] of Object.entries(parts)) {
      const part = AvatuneKit.themes[th]?.[cat]?.[name];
      if (!part || part.code.citelyRecoloured) continue;
      const original = part.code, re = new RegExp(hexes.map(h => h.replace('#', '#') + '(?![0-9a-f])').join('|'), 'gi');
      part.code = function (o, ...rest) { const out = original.call(this, o, ...rest); return o && o.color ? out.replace(re, o.color) : out; };
      part.code.citelyRecoloured = true;
    }
  })();
  let drawn = 0;                                    // Avatune and its part files use fixed ids, so two copies of one avatar on a page would clip each other
  const ui = {tab: 'suggest', cat: null};
  const R = window.RDAV = {SKIN, HAIRC, BGS, THEMES, CATS, DEFAULT, onChange: () => {}, rerender: () => {}, initialsOf: s => s, current: () => DEFAULT};

  R.clean = cfg => ({theme: cfg.theme, skin: cfg.skin, hairColor: cfg.hairColor, bg: cfg.bg, parts: {...cfg.parts}, initials: !!cfg.initials});
  R.valid = cfg => !!cfg && typeof cfg === 'object' && THEMES.some(t => t[0] === cfg.theme) && Number.isInteger(cfg.skin) && cfg.skin >= 0 && cfg.skin < 12 && Number.isInteger(cfg.hairColor) && cfg.hairColor >= 0 && cfg.hairColor < 13 && Number.isInteger(cfg.bg) && cfg.bg >= 0 && cfg.bg < 8;
  const pick = (list, i) => list[Number.isInteger(i) && i >= 0 && i < list.length ? i : 0];
  R.hasHeadwear = cfg => !!(cfg && cfg.parts && (HEADWEAR[cfg.theme] || []).includes(cfg.parts.hair));
  R.draw = (cfg, size) => {
    const T = cfg && typeof cfg === 'object' ? themeOf(cfg.theme) : null;
    if (!T) return '';
    const hair = pick(HAIRC, cfg.hairColor)[0];
    const a = {theme: T, seed: 'citely-' + (cfg.seed || 'me'), size, headColor: pick(SKIN, cfg.skin)[0], hairColor: hair, forelockColor: hair, faceHairColor: hair, eyebrowsColor: hair, backgroundColor: pick(BGS, cfg.bg), borderRadius: '50%'};
    for (const [c] of CATS) { const o = optionsOf(cfg.theme, c), v = cfg.parts && cfg.parts[c]; if (v && o.includes(v)) a[c] = v; }
    try {
      const svg = AvatuneKit.avatar(a), p = 'av' + (++drawn) + '-', ids = new Set([...svg.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]));
      return svg.replace(/(\sid="|url\(#|href="#)([^")]+)/g, (m, x, id) => ids.has(id) ? x + p + id : m);
    } catch { return ''; }
  };
  // The person's avatar at a size: the picked picture, or their initials on the design's monogram when they chose initials or nothing is saved.
  R.avatarHTML = (cfg, size, name) => {
    if (cfg && R.valid(cfg) && !cfg.initials) { const svg = R.draw(cfg, size); if (svg) return `<span class="mono-ic rd-avatar" style="width:${size}px;height:${size}px;display:inline-grid;overflow:hidden;border-radius:50%">${svg}</span>`; }
    return `<span class="mono-ic" style="width:${size}px;height:${size}px;font-size:${Math.round(size * .38)}px;border-radius:50%">${esc(R.initialsOf(name))}</span>`;
  };
  const suggestions = () => { const out = []; for (let k = 0; k < 36; k++) { const th = THEMES[k % THEMES.length][0], hair = optionsOf(th, 'hair'); out.push({theme: th, skin: (k * 5) % 12, hairColor: [0, 1, 2, 3, 4, 5, 7, 0, 1, 6, 10, 9][k % 12], bg: k % 7, seed: 's' + k, parts: {hair: hair[(k * 3) % Math.max(1, hair.length)], mouth: HAPPY[th][k % HAPPY[th].length]}}); } return out; };
  const partsHTML = (cfg, tiles) => {
    const cats = CATS.filter(([c]) => optionsOf(cfg.theme, c).length); if (!cats.length) return '';
    const cur = cats.some(c => c[0] === ui.cat) ? ui.cat : cats[0][0];
    return `<div class="av-parts"><div class="av-chips" role="tablist" aria-label="Parts">${cats.map(([c, n]) => `<button type="button" role="tab" aria-selected="${c === cur}" data-av="cat" data-v="${c}">${n}</button>`).join('')}</div>${tiles(cur)}</div>`;
  };
  R.pickerHTML = (cfg, name) => {
    cfg = {...DEFAULT, ...cfg, parts: {...(cfg && cfg.parts)}};
    const sw = (arr, key, sel) => `<div class="swatches" role="radiogroup">${arr.map(([c, l], i) => `<button type="button" class="swatch" role="radio" aria-checked="${sel === i}" aria-label="${esc(l)}" data-av="${key}" data-i="${i}" style="--sw:${c}"></button>`).join('')}</div>`;
    const tiles = cat => { const o = optionsOf(cfg.theme, cat); if (!o.length) return ''; return `<div class="av-tiles">${o.map((v, i) => `<button type="button" class="av-tile" aria-pressed="${(cfg.parts[cat] || '') === v}" aria-label="${CATS.find(c => c[0] === cat)[1]} ${i + 1}" data-av="part" data-cat="${cat}" data-v="${esc(v)}">${R.draw({...cfg, parts: {...cfg.parts, [cat]: v}}, 48)}</button>`).join('')}</div>`; };
    const body = ui.tab === 'suggest' ? `<div class="av-tiles suggest">${suggestions().map((s, i) => `<button type="button" class="av-tile" data-av="sugg" data-i="${i}" aria-label="Suggestion ${i + 1}">${R.draw(s, 64)}</button>`).join('')}</div>`
      : `<div class="av-custom"><div class="av-row"><span class="av-lbl">Style</span><div class="av-chips" role="group" aria-label="Style">${THEMES.map(([k, n]) => `<button type="button" data-av="theme" data-v="${k}" aria-pressed="${cfg.theme === k}">${n}</button>`).join('')}</div></div>
      <div class="av-colours"><div class="av-row"><span class="av-lbl">Skin tone</span>${sw(SKIN, 'skin', cfg.skin)}</div><div class="av-row"><span class="av-lbl">Hair colour</span>${sw(HAIRC, 'hairColor', cfg.hairColor)}${R.hasHeadwear(cfg) ? '<span class="tag grey av-headwear-note">Covered by headwear</span>' : ''}</div><div class="av-row"><span class="av-lbl">Background</span>${sw(BGS.map(c => [c, 'Background']), 'bg', cfg.bg)}</div></div>
      ${partsHTML(cfg, tiles)}</div>`;
    return `<div class="avpick" data-avk="me"><div class="av-preview"><div class="av-big" id="av-big">${cfg.initials ? `<span class="mono-ic" style="width:152px;height:152px;font-size:56px">${esc(R.initialsOf(name))}</span>` : R.draw(cfg, 152)}</div><div class="row"><button type="button" class="btn sm" data-av="shuffle">${ico('refresh')}Shuffle</button><button type="button" class="btn sm ghost" data-av="initials" aria-pressed="${!!cfg.initials}">Use initials</button></div></div>
    <div class="av-side"><div class="tabs" role="tablist"><button type="button" role="tab" aria-selected="${ui.tab === 'suggest'}" data-av="tab" data-v="suggest">Suggestions</button><button type="button" role="tab" aria-selected="${ui.tab === 'custom'}" data-av="tab" data-v="custom">Customize</button></div>${body}</div></div>`;
  };
  document.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest('[data-av]'), p = b && b.closest('.avpick'); if (!p) return;
    const A = R.current(), k = b.dataset.av; let a = {...DEFAULT, ...A, parts: {...(A && A.parts)}};
    if (k === 'tab') ui.tab = b.dataset.v;
    if (k === 'cat') ui.cat = b.dataset.v;
    if (k === 'theme') { a.theme = b.dataset.v; a.parts = {}; }
    if (k === 'skin') a.skin = +b.dataset.i;
    if (k === 'hairColor') a.hairColor = +b.dataset.i;
    if (k === 'bg') a.bg = +b.dataset.i;
    if (k === 'part') a.parts = {...a.parts, [b.dataset.cat]: b.dataset.v};
    if (k === 'sugg') { const s = suggestions()[+b.dataset.i]; a = {...a, theme: s.theme, skin: s.skin, hairColor: s.hairColor, bg: s.bg, parts: s.parts}; ui.tab = 'custom'; }
    if (k === 'shuffle') { const r = n => Math.floor(Math.random() * n); a.theme = THEMES[r(THEMES.length)][0]; a.skin = r(12); a.hairColor = r(13); a.bg = r(BGS.length); a.parts = {mouth: HAPPY[a.theme][0]}; for (const [c] of CATS) { const o = optionsOf(a.theme, c); if (o.length && c !== 'mouth') a.parts[c] = o[r(o.length)]; } }
    if (k === 'initials') a.initials = true; else if (!['tab', 'cat'].includes(k)) a.initials = false;
    if (!['tab', 'cat'].includes(k)) R.onChange(R.clean(a)); else R.rerender();
  });
})();
