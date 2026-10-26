"use client";
// The Citely loading screen for in-app pages (signing in, opening the
// workspace, the review screen, the admin console). Marketing pages never use
// it. The markup is static and prerendered, so the first paint is already the
// loader; the GSAP motion arrives with a dynamic import on the client.
//
// Usage: render it over the page while the page's own data loads, and set
// `ready` once that data is on screen underneath. The mark finishes, holds a
// moment and fades, revealing the page; `onDone` then lets the caller drop it.
import { useEffect, useMemo, useRef, useState } from "react";
import { isDarkNow, loaderMarkup, watchTheme, type LoaderKind } from "@/lib/citely-loader";
import type { LoaderMotion } from "@/lib/citely-loader-motion";

/** Whether the page is in dark mode, following theme switches live. */
export function useIsDark() {
  const [dark, setDark] = useState(false);
  useEffect(() => {
    setDark(isDarkNow());
    return watchTheme(setDark);
  }, []);
  return dark;
}

/** Used when the motion module can't be loaded: no animation, but the
 *  overlay still leaves once ready (or shows the error), never stuck. */
function staticMotion(root: HTMLElement, onDone: () => void): LoaderMotion {
  const box = () => root.querySelector<HTMLElement>(".crl-error")!;
  return {
    ready() { root.dataset.ready = "true"; root.classList.add("crl-leaving"); setTimeout(onDone, 470); },
    error(message, retry, label = "Try again") {
      root.dataset.failed = "true";
      box().querySelector(".crl-error-text")!.textContent = message;
      const b = box().querySelector<HTMLButtonElement>(".crl-retry")!;
      b.textContent = label; b.onclick = () => retry(); box().hidden = false;
    },
    restart() { root.dataset.failed = "false"; box().hidden = true; },
    cancel() { root.classList.add("crl-leaving"); setTimeout(onDone, 470); },
    destroy() {},
  };
}

export default function CitelyLoader({
  ready = false,
  kind = "workspace",
  error,
  onRetry,
  retryLabel,
  onDone,
  contained = false,
  exitDelay,
}: {
  ready?: boolean;
  kind?: LoaderKind;
  /** A plain message when loading failed; shown with a retry button. */
  error?: string;
  onRetry?: () => void;
  retryLabel?: string;
  onDone?: () => void;
  /** Fill the positioned parent instead of the viewport. */
  contained?: boolean;
  exitDelay?: number;
}) {
  const host = useRef<HTMLDivElement>(null);
  const motion = useRef<LoaderMotion | null>(null);
  const [gone, setGone] = useState(false);
  const latest = useRef({ ready, error, onRetry, retryLabel, onDone });
  latest.current = { ready, error, onRetry, retryLabel, onDone };
  const markup = useMemo(() => ({ __html: loaderMarkup({ kind, contained }) }), [kind, contained]);

  const apply = () => {
    const m = motion.current, s = latest.current;
    if (!m) return;
    if (s.error) m.error(s.error, () => s.onRetry?.(), s.retryLabel);
    else if (s.ready) m.ready();
    else m.restart();
  };

  useEffect(() => {
    let live = true;
    const root = host.current?.querySelector<HTMLElement>(".crl");
    if (!root) return;
    const done = () => { if (!live) return; setGone(true); latest.current.onDone?.(); };
    import("@/lib/citely-loader-motion")
      .then((m) => { if (live) motion.current = m.animateLoader(root, { kind, exitDelay, onDone: done }); })
      .catch((e) => {
        // Shown in the console, and the page still opens (without animation).
        console.error("Citely loader animation failed to load", e);
        if (live) motion.current = staticMotion(root, done);
      })
      .finally(() => { if (live) apply(); });
    return () => { live = false; motion.current?.destroy(); motion.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, exitDelay]);

  useEffect(apply, [ready, error]);

  if (gone) return null;
  return <div ref={host} style={{ display: "contents" }} dangerouslySetInnerHTML={markup} />;
}
