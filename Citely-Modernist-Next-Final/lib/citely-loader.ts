// The Citely loading screen ("Receipts"): its markup, styles and theme, with
// no animation library. Both the Next pages (components/CitelyLoader.tsx) and
// the workspace (studio.html, through studio-api.ts) render this same markup;
// the motion is lib/citely-loader-motion.ts, loaded on the client only.
//
// A question types itself, the answer lines draw, and each sentence earns a
// [n] chip. The chips fly to the files they came from; the three files slide
// together and morph into the C while the chips fuse into the evidence point,
// then the letters set in one by one. Everything lives in one viewBox, so it
// scales and centres cleanly at any size.

/* ── Brand: Citely "Source Point" logo paths (viewBox 0 0 674 256) ─────────── */
export const C_PATH = "M208 32H108A76 76 0 0 0 32 108V148A76 76 0 0 0 108 224H208V188H112A44 44 0 0 1 68 144V112A44 44 0 0 1 112 68H208Z";
export const DOT_PATH = "M172 108h48v40h-48Z";
// C, i, t, e, l, y
export const LETTER_PATHS = [
  "M316.32 176.09Q301.31 176.09 290.53 169.54Q279.74 162.99 273.96 151.25Q268.17 139.5 268.17 123.96Q268.17 108.42 273.96 96.67Q279.74 84.93 290.53 78.38Q301.31 71.83 316.32 71.83Q333.58 71.83 345.19 80.44Q356.8 89.05 361.49 103.71L343.74 108.6Q340.91 99.08 334.05 93.76Q327.2 88.43 316.32 88.43Q306.46 88.43 299.89 92.84Q293.32 97.24 290.01 105.23Q286.7 113.22 286.69 123.96Q286.67 134.7 289.98 142.68Q293.29 150.67 299.88 155.08Q306.46 159.49 316.32 159.49Q327.2 159.49 334.05 154.13Q340.91 148.77 343.74 139.32L361.49 144.21Q356.8 158.87 345.19 167.48Q333.58 176.09 316.32 176.09Z",
  "M374.19 87.95V72.04H391.79V87.95ZM374.19 174V98.94H391.79V174Z",
  "M453.03 174Q445.46 175.44 438.19 175.25Q430.92 175.06 425.2 172.61Q419.48 170.16 416.52 164.74Q413.85 159.75 413.7 154.58Q413.56 149.42 413.56 142.86V78.09H431.15V141.86Q431.15 146.29 431.26 149.75Q431.36 153.21 432.68 155.35Q435.19 159.41 440.67 159.84Q446.15 160.27 453.03 159.31ZM400.28 112.66V98.94H453.03V112.66Z",
  "M499.85 176.09Q488.4 176.09 479.72 171.13Q471.04 166.18 466.15 157.44Q461.26 148.7 461.26 137.35Q461.26 125.04 466.06 115.96Q470.85 106.88 479.31 101.87Q487.77 96.85 498.85 96.85Q510.56 96.85 518.77 102.35Q526.98 107.84 530.95 117.83Q534.92 127.82 533.86 141.39H516.41V134.94Q516.36 123 512.36 117.6Q508.36 112.2 499.6 112.2Q489.57 112.2 484.74 118.37Q479.9 124.54 479.9 136.47Q479.9 147.52 484.74 153.57Q489.57 159.61 498.85 159.61Q504.79 159.61 509.05 156.99Q513.32 154.36 515.61 149.41L533.11 154.57Q528.84 164.78 519.77 170.43Q510.71 176.09 499.85 176.09ZM474.4 141.39V128.17H525.3V141.39Z",
  "M546.85 174V71.83H564.45V174Z",
  "M591.04 207.36 605.51 167.66 605.78 179.34 573.08 98.94H591.36L614.07 157.39H609.63L631.91 98.94H649.55L607.46 207.36Z",
];

export const PALETTE = {
  light: { panel: "#fafaf8", ink: "#171918", edge: "#cfcfcb", coral: "#e8432e", point: "#EB503D", soft: "#fbcabe" },
  dark: { panel: "#292927", ink: "#efefed", edge: "#3d3d3a", coral: "#ff5f4c", point: "#F45B45", soft: "#8a3a2d" },
};

/* ── Theme ─────────────────────────────────────────────────────────────────── */
// The site sets <html data-theme="light|dark"> (app/layout.tsx, ThemeButton);
// the workspace sets data-mode on <html> before it draws and keeps
// <body data-mode> current when the theme is switched (public/citely.js).
// Both read localStorage "citely-modernist-mode". The body's value wins
// because it is the one the workspace updates.
export function isDarkNow(): boolean {
  if (typeof document === "undefined") return false;
  const html = document.documentElement, body = document.body;
  const mode = body?.dataset.mode || html.dataset.mode;
  return mode ? mode === "dark" : html.dataset.theme === "dark";
}

/** Calls `onChange` whenever the page's theme changes; returns the unsubscribe. */
export function watchTheme(onChange: (dark: boolean) => void): () => void {
  let last = isDarkNow();
  const read = () => { const now = isDarkNow(); if (now !== last) { last = now; onChange(now); } };
  const mo = new MutationObserver(read);
  const attributeFilter = ["data-theme", "data-mode"];
  mo.observe(document.documentElement, { attributes: true, attributeFilter });
  if (document.body) mo.observe(document.body, { attributes: true, attributeFilter });
  return () => mo.disconnect();
}

/* ── Layout (viewBox units) ───────────────────────────────────────────────── */
export const VB_W = 640;
export const VB_H = 440;
// logo group: wordmark (logo units) centred in the viewBox
export const LS = 0.6;
const TX = VB_W / 2 - 340 * LS;
const TY = VB_H / 2 - 128 * LS;
const g = (x: number, y: number) => [(x - TX) / LS, (y - TY) / LS]; // viewBox -> logo units
const rectPath = (x: number, y: number, w: number, h: number) => {
  const [a, b] = g(x, y);
  return `M${a} ${b}h${w / LS}v${h / LS}h${-w / LS}Z`;
};

const CARD = { x: 150, y: 46, w: 340, h: 214 };
const SENT = [0, 1, 2].map((i) => ({ y: CARD.y + 66 + i * 48, w2: [150, 196, 112][i] }));
const BAR_X = CARD.x + 26;
const BAR_W = CARD.w - 52;
export const TILE = { w: 46, h: 56, y: 300 };
export const TILE_X = [262, 320, 378];
const LABELS = ["PDF", "DOCX", "CSV"];
export const CHIP = { w: 28, h: 18 };
export const chipXY = (i: number) => [BAR_X + SENT[i].w2 + 10, SENT[i].y + 16 - 5];

/* ── Messages ─────────────────────────────────────────────────────────────── */
export const LOADER_MESSAGES = {
  workspace: ["Opening your library", "Lining up your sources", "Checking every citation"],
  document: ["Opening the document", "Lining up your sources", "Checking every citation"],
  signin: ["Signing you in", "Opening your library", "Lining up your sources"],
  review: ["Checking your account", "Lining up your sources"],
  admin: ["Opening the console", "Lining up the numbers"],
  approve: ["Opening the request", "Checking the link"],
} as const;
export type LoaderKind = keyof typeof LOADER_MESSAGES;
/** How long each message shows before the next one. */
export const MESSAGE_MS = 2600;

/* ── Styles ───────────────────────────────────────────────────────────────── */
// The overlay sits above the page, which renders underneath while it plays;
// fading the overlay out is what reveals the page (no blank frame between).
// Initial states below match the first frame of the timeline, so the static
// markup (prerendered, or drawn before the motion module arrives) never flashes
// the finished artwork.
const CSS = `
.crl{--bg:#ececea;--grid:#e1e1de;--ink:#171918;--muted:#656861;--s1:#fde6e0;--s2:#fbcabe;--s3:#f7a493;--s4:#f07b65;--pt:#EB503D;--rc-ink:#171918;--rc-panel:#fafaf8;--rc-edge:#cfcfcb;--rc-line:#e1e1dd;--rc-muted:#656861;--rc-chipfg:#fff}
html[data-theme="dark"] .crl:not(.crl-light),.crl.crl-dark{--bg:#1f1f1d;--grid:#292927;--ink:#efefed;--muted:#979692;--s1:#3a2723;--s2:#5a2f27;--s3:#8a3a2d;--s4:#c54a37;--pt:#F45B45;--rc-ink:#efefed;--rc-panel:#292927;--rc-edge:#3d3d3a;--rc-line:#3a3a37;--rc-muted:#979692;--rc-chipfg:#171918}
.crl{position:fixed;inset:0;z-index:1000;display:flex;flex-direction:column;overflow:hidden;font-family:"Helvetica Neue",Helvetica,Arial,sans-serif;color:var(--ink);background-color:var(--bg);background-image:linear-gradient(var(--grid) 1px,transparent 1px),linear-gradient(90deg,var(--grid) 1px,transparent 1px);background-size:80px 80px;background-position:center;transition:opacity .45s ease}
.crl.crl-contained{position:absolute}
.crl.crl-leaving{opacity:0;pointer-events:none}
.crl.crl-leaving .crl-stage-inner{transform:scale(1.015);transition:transform .45s ease}
.crl-head{margin:0 16px;flex-shrink:0;display:flex;align-items:center;justify-content:space-between;border-bottom:1.5px solid var(--ink);padding:14px 0}
.crl-head svg{height:24px;width:auto}
.crl-tag{font-size:13px;color:var(--muted)}
.crl-stage{position:relative;flex:1;min-height:0}
.crl-stage-inner{position:absolute;inset:0;display:flex;align-items:center;justify-content:center}
.crl-svg{width:100%;height:100%;max-width:920px}
.crl-foot{flex-shrink:0;display:flex;flex-direction:column;align-items:center;text-align:center;padding:8px 24px 24px}
.crl-bar{display:grid;grid-template-columns:repeat(4,1fr);width:min(70vw,20rem);margin-bottom:16px}
.crl-bar>div{height:5px;overflow:hidden;background:var(--grid)}
.crl-bar>div>div{height:100%;transform-origin:left;animation:crl-seg 2.8s cubic-bezier(.6,0,.3,1) infinite}
.crl[data-ready="true"] .crl-bar>div>div,.crl[data-failed="true"] .crl-bar>div>div{animation:none}
.crl-msg{margin:0;color:var(--ink);display:flex;align-items:baseline;font-size:20px;font-weight:700;letter-spacing:-.03em;animation:crl-fade .45s cubic-bezier(.2,.8,.3,1) both}
.crl-dot{animation:crl-dot 1.2s infinite}
.crl[data-ready="true"] .crl-dots,.crl[data-failed="true"] .crl-dots{display:none}
.crl-slow{margin:6px 0 0;min-height:1.25rem;font-size:14px;color:var(--muted);opacity:0;transition:opacity .5s}
.crl[data-slow="true"]:not([data-ready="true"]):not([data-failed="true"]) .crl-slow{opacity:1}
.crl-error{display:flex;flex-direction:column;align-items:center;gap:12px;margin-top:4px}
.crl-error[hidden]{display:none}
.crl-error p{margin:0;max-width:34rem;font-size:15px;line-height:1.45;color:var(--ink)}
.crl-retry{font:inherit;font-size:14px;font-weight:700;padding:9px 18px;border:1.5px solid var(--ink);background:var(--ink);color:var(--bg);cursor:pointer}
.crl-retry:focus-visible{outline:2px solid var(--pt);outline-offset:3px}
.crl[data-failed="true"] .crl-msg,.crl[data-failed="true"] .crl-slow{display:none}
.rc-card,.rc-tilegroup,.rc-label,.rc-letter,.rc-chip,.rc-chiptext,.rc-bar{opacity:0}
@media (min-width:640px){.crl-head{margin:0 32px;padding:16px 0}.crl-head svg{height:28px}.crl-msg{font-size:28px}.crl-foot{padding-bottom:40px}}
@media (max-width:639px){.crl-tag{display:none}}
@keyframes crl-seg{0%,8%{transform:scaleX(0)}38%,72%{transform:scaleX(1)}100%{transform:scaleX(1);opacity:0}}
@keyframes crl-fade{0%{opacity:0;transform:translateY(8px)}100%{opacity:1;transform:none}}
@keyframes crl-dot{0%,80%,100%{opacity:.2}40%{opacity:1}}
@media (prefers-reduced-motion:reduce){.crl-msg,.crl-dot,.crl-bar>div>div{animation:none}.crl{transition-duration:.2s}.crl.crl-leaving .crl-stage-inner{transform:none}}
`;

const paths = (list: string[], cls: (i: number) => string, extra = "") =>
  list.map((d, i) => `<path class="${cls(i)}" d="${d}"${extra}/>`).join("");

function wordmark(): string {
  return `<svg viewBox="24 24 632 204" role="img" aria-label="Citely"><path d="${C_PATH}" fill="currentColor"/><path d="${DOT_PATH}" fill="var(--pt)"/>${LETTER_PATHS.map((d) => `<path d="${d}" fill="currentColor"/>`).join("")}</svg>`;
}

function stage(): string {
  const ink = "fill:var(--rc-ink)";
  const sentences = SENT.map((s, i) =>
    `<rect class="rc-bar rc-bar-${i}" x="${BAR_X}" y="${s.y}" width="${BAR_W}" height="8" style="fill:var(--rc-line)"/>` +
    `<rect class="rc-bar rc-bar-${i}" x="${BAR_X}" y="${s.y + 16}" width="${s.w2}" height="8" style="fill:var(--rc-line)"/>`).join("");
  const labels = TILE_X.map((x, i) =>
    `<text class="rc-label" x="${x}" y="${TILE.y + TILE.h + 20}" text-anchor="middle" style="fill:var(--rc-muted);font-size:11px;font-weight:600;letter-spacing:.04em">${LABELS[i]}</text>`).join("");
  const tiles = TILE_X.map((x, i) => `<path class="rc-tile rc-tile-${i}" d="${rectPath(x - TILE.w / 2, TILE.y, TILE.w, TILE.h)}" style="fill:var(--rc-panel);stroke:var(--rc-edge);stroke-width:${1.6 / LS}"/>`).join("");
  const chips = SENT.map((_, i) => { const [x, y] = chipXY(i); return `<path class="rc-chip rc-chip-${i}" d="${rectPath(x, y, CHIP.w, CHIP.h)}" style="fill:var(--pt)"/>`; }).join("");
  const chipText = SENT.map((_, i) => { const [x, y] = chipXY(i);
    return `<text class="rc-chiptext rc-chiptext-${i}" x="${x + CHIP.w / 2}" y="${y + 13}" text-anchor="middle" style="fill:var(--rc-chipfg);font-size:11px;font-weight:700">[${i + 1}]</text>`; }).join("");
  return `<svg viewBox="0 0 ${VB_W} ${VB_H}" class="crl-svg" preserveAspectRatio="xMidYMid meet" aria-hidden="true">` +
    `<defs><clipPath id="rc-qclip"><rect class="rc-qclip" x="${BAR_X}" y="${CARD.y + 18}" width="0" height="26"/></clipPath>` +
    `<clipPath id="rc-logoclip"><path d="${C_PATH}"/><path d="${DOT_PATH}"/>${LETTER_PATHS.map((d) => `<path d="${d}"/>`).join("")}</clipPath>` +
    `<linearGradient id="rc-shine-g" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset="0.5" stop-color="#fff" stop-opacity="0.55"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>` +
    `<g class="rc-card"><rect x="${CARD.x}" y="${CARD.y}" width="${CARD.w}" height="${CARD.h}" style="fill:var(--rc-panel);stroke:var(--rc-edge)"/><rect x="${CARD.x}" y="${CARD.y}" width="${CARD.w}" height="2" style="${ink}"/>` +
    `<text x="${BAR_X}" y="${CARD.y + 36}" clip-path="url(#rc-qclip)" style="${ink};font-size:14px;font-weight:600;letter-spacing:-.01em">Where does the contract renew?</text>${sentences}</g>` +
    labels +
    `<g class="rc-logo" transform="translate(${TX} ${TY}) scale(${LS})"><g class="rc-tilegroup">${tiles}</g>${chips}` +
    paths(LETTER_PATHS, () => "rc-letter", ` style="${ink}"`) +
    `<g clip-path="url(#rc-logoclip)"><rect class="rc-shine" x="-260" y="20" width="160" height="220" fill="url(#rc-shine-g)" transform="skewX(-18)" opacity="0"/></g></g>` +
    chipText + `</svg>`;
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

/** The whole loader as static HTML (styles included). Safe to prerender. */
export function loaderMarkup({ kind = "workspace", contained = false }: { kind?: LoaderKind; contained?: boolean } = {}): string {
  const first = LOADER_MESSAGES[kind][0];
  return `<div class="crl${contained ? " crl-contained" : ""}" role="status" aria-live="polite" aria-busy="true" data-ready="false" data-citely-loader="${kind}">` +
    `<style>${CSS}</style>` +
    `<header class="crl-head">${wordmark()}<span class="crl-tag">Grounded answers, cited.</span></header>` +
    `<div class="crl-stage"><div class="crl-stage-inner">${stage()}</div></div>` +
    `<footer class="crl-foot"><div class="crl-bar" aria-hidden="true">${[1, 2, 3, 4].map((n) =>
      `<div><div style="background:var(--s${n});animation-delay:${((n - 1) * 0.16).toFixed(2)}s"></div></div>`).join("")}</div>` +
    `<p class="crl-msg"><span class="crl-msg-text">${esc(first)}</span><span class="crl-dots" aria-hidden="true">${[0, 1, 2].map((d) =>
      `<span class="crl-dot" style="animation-delay:${(d * 0.18).toFixed(2)}s">.</span>`).join("")}</span></p>` +
    `<p class="crl-slow">Taking a little longer than usual. Still working on it.</p>` +
    `<div class="crl-error" role="alert" hidden><p class="crl-error-text"></p><button type="button" class="crl-retry">Try again</button></div>` +
    `</footer></div>`;
}
