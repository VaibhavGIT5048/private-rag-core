// The loader's motion (GSAP + MorphSVG), attached to markup from
// lib/citely-loader.ts. Browser only: Next pages import it dynamically from an
// effect, and the workspace bundle (studio-api.ts) imports it directly.
import { gsap } from "gsap";
import { MorphSVGPlugin } from "gsap/MorphSVGPlugin";
import { C_PATH, CHIP, DOT_PATH, LOADER_MESSAGES, LS, MESSAGE_MS, PALETTE, TILE, TILE_X, chipXY, isDarkNow, watchTheme, type LoaderKind } from "./citely-loader";

gsap.registerPlugin(MorphSVGPlugin);

export type LoaderMotion = {
  /** What it waited for is ready: the C emerges, holds a moment, then the overlay fades. */
  ready(): void;
  /** It can't be loaded: the mark stops and the message (with a retry button) shows. */
  error(message: string, retry: () => void, retryLabel?: string): void;
  /** Back to loading after an error (the retry is running). */
  restart(): void;
  /** Fades out straight away, without the finish (the page took over). */
  cancel(): void;
  destroy(): void;
};

export type MotionOptions = {
  kind?: LoaderKind;
  /** Called once the overlay has faded out; the caller removes it. */
  onDone?: () => void;
  /** How long the finished logo holds before fading (ms). */
  exitDelay?: number;
  /** After this long without being ready, a note says it is taking longer. */
  slowAfterMs?: number;
};

// One loading sequence can span a page change (the sign-in page, then /home,
// then the workspace): each page's loader continues from where the last one
// was instead of starting the animation again.
const HANDOFF_KEY = "citely.loader.started";
const HANDOFF_MS = 20_000;
function startedAt(): number {
  const now = Date.now();
  try {
    const t0 = Number(sessionStorage.getItem(HANDOFF_KEY));
    if (t0 && now - t0 >= 0 && now - t0 < HANDOFF_MS) return t0;
    sessionStorage.setItem(HANDOFF_KEY, String(now));
  } catch { /* private browsing: each page starts afresh */ }
  return now;
}
const endHandoff = () => { try { sessionStorage.removeItem(HANDOFF_KEY); } catch { /* nothing stored */ } };

const reducedMotion = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const FADE_MS = 470;

function buildTimeline(svg: SVGSVGElement, dark: boolean, isReady: () => boolean): gsap.core.Timeline {
  const c = PALETTE[dark ? "dark" : "light"];
  const q = gsap.utils.selector(svg);
  // Inline opacity replaces the stylesheet's hidden first frame.
  gsap.set(q(".rc-chip, .rc-chiptext, .rc-bar"), { opacity: 1 });
  gsap.set(q(".rc-tile"), { fill: c.panel, stroke: c.edge, strokeWidth: 1.6 / LS });
  gsap.set(q(".rc-chip"), { fill: c.coral });
  gsap.set(q(".rc-letter"), { fill: c.ink, opacity: 0, y: 30 });
  gsap.set(q(".rc-bar"), { scaleX: 0, transformOrigin: "0% 50%" });
  gsap.set(q(".rc-chip, .rc-chiptext"), { scale: 0, transformOrigin: "50% 50%" });
  gsap.set(q(".rc-qclip"), { attr: { width: 0 } });
  gsap.set(q(".rc-card"), { opacity: 0, y: 14, transformOrigin: "50% 50%" });
  gsap.set(q(".rc-tilegroup, .rc-label"), { opacity: 0, y: 10 });
  gsap.set(q(".rc-shine"), { opacity: 0, attr: { x: -260 } });

  const tl = gsap.timeline({
    paused: true,
    onComplete: () => { if (!isReady()) tl.restart(); },
  });
  tl.to(q(".rc-card"), { opacity: 1, y: 0, duration: 0.6, ease: "expo.out" })
    .to(q(".rc-tilegroup, .rc-label"), { opacity: 1, y: 0, duration: 0.5, stagger: 0.06, ease: "expo.out" }, "<0.1")
    .to(q(".rc-qclip"), { attr: { width: 300 }, duration: 0.9, ease: "steps(30)" }, "<0.1")
    .addLabel("answer");
  [0, 1, 2].forEach((i) => {
    tl.to(q(`.rc-bar-${i}`), { scaleX: 1, duration: 0.5, stagger: 0.12, ease: "power3.out" }, i ? ">-0.15" : "answer")
      .to(q(`.rc-chip-${i}, .rc-chiptext-${i}`), { scale: 1, duration: 0.45, ease: "back.out(3)" }, ">-0.1");
  });
  tl.addLabel("fly", "+=0.25");
  [0, 1, 2].forEach((i) => {
    const [cx, cy] = chipXY(i);
    const dx = (TILE_X[i] - CHIP.w / 2 - cx) / LS;
    const dy = (TILE.y - 14 - cy) / LS;
    tl.to(q(`.rc-chip-${i}`), { x: dx, duration: 0.7, ease: "power2.inOut" }, `fly+=${i * 0.12}`)
      .to(q(`.rc-chip-${i}`), { y: dy, duration: 0.7, ease: "back.in(1.4)" }, "<")
      .to(q(`.rc-chiptext-${i}`), { scale: 0, duration: 0.25 }, "<")
      .to(q(`.rc-tile-${i}`), { stroke: c.coral, fill: c.soft, duration: 0.25 }, ">-0.08")
      .to(q(`.rc-tile-${i}`), { scale: 1.08, transformOrigin: "50% 50%", yoyo: true, repeat: 1, duration: 0.14 }, "<");
  });
  tl.addLabel("merge", "+=0.15")
    .to(q(".rc-card"), { opacity: 0, scale: 0.94, y: -18, duration: 0.6, ease: "power3.in" }, "merge")
    .to(q(".rc-label"), { opacity: 0, y: 8, duration: 0.3 }, "merge")
    .to(q(".rc-tile"), { morphSVG: C_PATH, fill: c.ink, stroke: c.ink, strokeWidth: 0, scale: 1, duration: 1.05, stagger: 0.07, ease: "expo.inOut" }, "merge+=0.1")
    .to(q(".rc-chip"), { morphSVG: DOT_PATH, x: 0, y: 0, fill: c.point, duration: 1.05, stagger: 0.07, ease: "expo.inOut" }, "merge+=0.1")
    .to(q(".rc-letter"), { opacity: 1, y: 0, duration: 0.55, stagger: 0.05, ease: "expo.out" }, ">-0.45")
    .addLabel("logo")
    .set(q(".rc-shine"), { opacity: 1 }, "logo")
    .to(q(".rc-shine"), { attr: { x: 700 }, duration: 0.9, ease: "power2.inOut" }, "logo")
    .set(q(".rc-shine"), { opacity: 0 })
    .to({}, { duration: 1.4 })
    .to(q(".rc-logo"), { opacity: 0, scale: 0.97, transformOrigin: "50% 50%", duration: 0.45, ease: "power2.in" });
  return tl;
}

/** Starts the loader animation on `root` (the `.crl` element from loaderMarkup). */
export function animateLoader(root: HTMLElement, { kind = "workspace", onDone, exitDelay = 600, slowAfterMs = 10_000 }: MotionOptions = {}): LoaderMotion {
  const svg = root.querySelector<SVGSVGElement>(".crl-svg")!;
  const messages = LOADER_MESSAGES[kind];
  const t0 = startedAt();
  let phase: "loading" | "finishing" | "failed" | "leaving" | "gone" = "loading";
  let tl: gsap.core.Timeline | null = null;
  let ctx: gsap.Context | null = null;
  const timers = new Set<ReturnType<typeof setTimeout>>();
  const later = (fn: () => void, ms: number) => { const t = setTimeout(() => { timers.delete(t); fn(); }, ms); timers.add(t); };

  const setTheme = (dark: boolean) => { root.classList.toggle("crl-dark", dark); root.classList.toggle("crl-light", !dark); };

  // (Re)builds the timeline for the theme, keeping its place: the theme can
  // be switched while it plays.
  const build = (dark: boolean) => {
    const prev = tl ? tl.time() : ((Date.now() - t0) / 1000);
    tl?.kill();
    ctx?.revert();
    setTheme(dark);
    ctx = gsap.context(() => { tl = buildTimeline(svg, dark, () => phase !== "loading"); }, svg);
    const t = tl!;
    if (reducedMotion() || phase !== "loading") { t.seek("logo"); return; }
    t.seek(prev % t.duration());
    t.play();
  };
  build(isDarkNow());
  const unwatch = watchTheme(build);

  // Messages and the "taking longer" note follow the shared start time, so a
  // sequence continued on a new page doesn't repeat its first message.
  const msgIndex = () => Math.floor((Date.now() - t0) / MESSAGE_MS) % messages.length;
  let shown = msgIndex();
  const showMessage = (text: string) => {
    const p = root.querySelector(".crl-msg");
    if (!p) return;
    const next = p.cloneNode(true) as HTMLElement;   // a new node replays the fade-in
    next.querySelector(".crl-msg-text")!.textContent = text;
    p.replaceWith(next);
  };
  if (shown) showMessage(messages[shown]);
  const ticker = setInterval(() => {
    if (phase !== "loading") return;
    const i = msgIndex();
    if (i !== shown) { shown = i; showMessage(messages[i]); }
  }, 250);
  later(() => { root.dataset.slow = "true"; }, Math.max(0, slowAfterMs - (Date.now() - t0)));

  const leave = () => {
    if (phase === "leaving" || phase === "gone") return;
    phase = "leaving";
    endHandoff();
    root.classList.add("crl-leaving");
    later(() => { phase = "gone"; onDone?.(); }, reducedMotion() ? 220 : FADE_MS);
  };

  return {
    ready() {
      if (phase !== "loading" && phase !== "failed") return;
      phase = "finishing";
      root.dataset.ready = "true";
      root.dataset.failed = "false";
      root.setAttribute("aria-busy", "false");
      root.querySelector<HTMLElement>(".crl-error")!.hidden = true;
      showMessage("Ready.");
      const t = tl!;
      if (reducedMotion()) { t.seek("logo"); later(leave, 150); return; }
      // Ready quickly: a short move to the finished mark, not the whole story.
      const logo = t.labels.logo;
      const duration = clamp(Math.abs(t.time() - logo) / 2.5 + 0.35, 0.5, 1.1);
      t.tweenTo(logo, {
        duration, ease: "power2.inOut",
        onComplete: () => {
          if (phase !== "finishing") return;
          t.tweenFromTo(logo, logo + 0.9, { duration: Math.min(0.9, exitDelay / 1000), ease: "power2.inOut" });   // the shine
          later(leave, exitDelay);
        },
      });
    },
    error(message, retry, retryLabel = "Try again") {
      if (phase === "leaving" || phase === "gone") return;
      phase = "failed";
      endHandoff();
      root.dataset.failed = "true";
      root.setAttribute("aria-busy", "false");
      tl?.pause();
      tl?.seek("logo");
      const box = root.querySelector<HTMLElement>(".crl-error")!;
      box.querySelector(".crl-error-text")!.textContent = message;
      const button = box.querySelector<HTMLButtonElement>(".crl-retry")!;
      button.textContent = retryLabel;
      button.onclick = () => retry();
      box.hidden = false;
      button.focus({ preventScroll: true });
    },
    restart() {
      if (phase !== "failed") return;
      phase = "loading";
      root.dataset.failed = "false";
      root.setAttribute("aria-busy", "true");
      root.querySelector<HTMLElement>(".crl-error")!.hidden = true;
      if (!reducedMotion()) tl?.restart();
    },
    cancel: leave,
    destroy() {
      phase = "gone";
      for (const t of timers) clearTimeout(t);
      timers.clear();
      clearInterval(ticker);
      unwatch();
      tl?.kill();
      ctx?.revert();
    },
  };
}
