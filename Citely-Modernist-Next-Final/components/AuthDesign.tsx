"use client";
// The sign-in and account pages in the saved design (docs/previews/astryx/source/app.js: authShell, modeHTML, provHTML, pwField, AUTH).
// Markup, class names and copy are the design's; the design's stylesheet (public/citely-redesign.css, scoped under .rd) draws it.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { asset } from "@/lib/config";
import { WORDMARK_DEFS } from "@/lib/citely-wordmark";

declare global { interface Window { CitelyBuddy?: { start(root: ParentNode): void; stop(): void; setMode(mode: string, say?: string): void } } }
const P: Record<string, string> = {
  back: "M19 12H5M11 6l-6 6 6 6", arrow: "M7 17L17 7M8 7h9v9", eye: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  alert: "M12 3L2 20h20zM12 10v4M12 17h.01", info: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 11v6M12 7.5h.01", mail: "M3 6h18v12H3zM3 7l9 6 9-6",
  check: "M5 12.5l4.5 4.5L19 7", clock: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2", refresh: "M20 12a8 8 0 1 1-2.3-5.7M20 4v5h-5", off: "M3 3l18 18",
};
export function Ico({ k, small = false }: { k: keyof typeof P | string; small?: boolean }) {
  return (
    <svg className={small ? "i i-sm" : "i"} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={P[k] || P.info} />
    </svg>
  );
}
const GOOGLE = (
  <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path fill="#4285F4" d="M23 12.3c0-.8-.1-1.6-.2-2.3H12v4.4h6.2a5.3 5.3 0 0 1-2.3 3.5v2.9h3.7c2.2-2 3.4-5 3.4-8.5z" /><path fill="#34A853" d="M12 23.5c3.1 0 5.7-1 7.6-2.8l-3.7-2.9c-1 .7-2.4 1.1-3.9 1.1-3 0-5.5-2-6.4-4.7H1.8v3A11.5 11.5 0 0 0 12 23.5z" /><path fill="#FBBC05" d="M5.6 14.2a6.9 6.9 0 0 1 0-4.4v-3H1.8a11.5 11.5 0 0 0 0 10.4z" /><path fill="#EA4335" d="M12 5.1c1.7 0 3.2.6 4.4 1.7l3.3-3.3A11.5 11.5 0 0 0 1.8 6.8l3.8 3C6.5 7.1 9 5.1 12 5.1z" /></svg>
);
const GITHUB = (
  <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 .5a11.5 11.5 0 0 0-3.6 22.4c.6.1.8-.3.8-.6v-2c-3.2.7-3.9-1.5-3.9-1.5-.5-1.3-1.3-1.7-1.3-1.7-1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1 1.8 2.8 1.3 3.5 1 .1-.8.4-1.3.7-1.6-2.6-.3-5.3-1.3-5.3-5.7 0-1.3.5-2.3 1.2-3.1-.1-.3-.5-1.5.1-3.1 0 0 1-.3 3.2 1.2a11 11 0 0 1 5.8 0c2.2-1.5 3.2-1.2 3.2-1.2.6 1.6.2 2.8.1 3.1.8.8 1.2 1.9 1.2 3.1 0 4.4-2.7 5.4-5.3 5.7.4.4.8 1.1.8 2.2v3.3c0 .3.2.7.8.6A11.5 11.5 0 0 0 12 .5z" /></svg>
);
const BUDDY_PAGE = '<svg viewBox="0 0 60 76" aria-hidden="true"><path d="M6 2h34l14 14v54a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4V6a4 4 0 0 1 4-4z" fill="#fff" stroke="#f3c7bf" stroke-width="2"/><path d="M40 2v10a4 4 0 0 0 4 4h10" fill="#fde3dd"/><rect x="10" y="10" width="18" height="9" rx="2" fill="#d9301a"/><text x="19" y="17.2" font-size="6.5" font-weight="800" fill="#fff" text-anchor="middle" font-family="Arial,sans-serif">PDF</text><rect x="10" y="26" width="40" height="3" rx="1.5" fill="#e6c9c3"/><rect x="10" y="34" width="40" height="3" rx="1.5" fill="#e6c9c3"/><rect x="10" y="42" width="30" height="3" rx="1.5" fill="#e6c9c3"/><rect x="10" y="52" width="40" height="3" rx="1.5" fill="#f2a89d"/><rect x="10" y="60" width="26" height="3" rx="1.5" fill="#e6c9c3"/></svg>';
const loadScript = (src: string) => new Promise<void>((resolve, reject) => {
  const found = document.querySelector<HTMLScriptElement>(`script[data-buddy="${src}"]`);
  if (found) { found.dataset.done ? resolve() : found.addEventListener("load", () => resolve()); return; }
  const tag = document.createElement("script");
  tag.src = asset(src); tag.dataset.buddy = src;
  tag.onload = () => { tag.dataset.done = "1"; resolve(); };
  tag.onerror = () => reject(new Error("The buddy could not load"));
  document.head.appendChild(tag);
});
/** Tells the buddy what happened. It never reads or touches the form. */
export const buddyAsk = (mode: string, say?: string) => { if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("citely-buddy", { detail: { mode, say } })); };

/** authShell: the coral panel (with the buddy) beside the card.
 *  The page is drawn inside a shadow root: the site's own global stylesheet cannot reach into it, so the design's stylesheet (public/citely-redesign.css,
 *  scoped under .rd) draws it exactly as in the saved preview. React still owns the markup and its events (a portal into the shadow root). */
export function AuthShell({ children }: { children: ReactNode }) {
  const host = useRef<HTMLDivElement>(null);
  const [root, setRoot] = useState<ShadowRoot | null>(null);
  const [mode, setMode] = useState<"light" | "dark">("light");
  const [styled, setStyled] = useState(false);
  useEffect(() => {
    const el = host.current as HTMLDivElement;
    setRoot(el.shadowRoot ?? el.attachShadow({ mode: "open" }));
    // the design's dark tokens hang on data-mode; the site's own switch is data-theme
    setMode(document.documentElement.dataset.theme === "dark" ? "dark" : "light");
  }, []);
  useEffect(() => {
    if (!root || !styled) return;
    let alive = true;
    loadScript("/citely-blobatar.js").then(() => loadScript("/citely-buddy.js")).then(() => { if (alive) window.CitelyBuddy?.start(root); }).catch(() => { /* the panel is complete without it */ });
    return () => { alive = false; window.CitelyBuddy?.stop(); };
  }, [root, styled]);
  return (
    <>
      <div ref={host} style={{ display: "contents" }} />
      {root && createPortal(
        <div data-mode={mode} style={{ visibility: styled ? "visible" : "hidden" }}>
          <link rel="stylesheet" href={asset("/citely-redesign.css")} onLoad={() => setStyled(true)} onError={() => setStyled(true)} />
          <div style={{ position: "absolute", width: 0, height: 0, overflow: "hidden" }} aria-hidden="true" dangerouslySetInnerHTML={{ __html: WORDMARK_DEFS }} />
          <div className="rd" style={{ background: "var(--col)", minHeight: "100dvh" }}>
            <div className="rd auth" style={{ background: "transparent", color: "inherit", minHeight: "100dvh" }}>
              <aside className="auth-panel">
                <div className="auth-life" aria-hidden="true"><i className="glow g1" /><i className="glow g2" /><span className="doc d1"><b>PDF</b><u /><u /><u className="hot" /></span><span className="doc d2"><b>DOCX</b><u /><u className="hot" /></span><span className="doc d3"><b>PDF</b><u /><u className="hot" /><u /></span><span className="fn f1">[1]</span><span className="fn f2">[2]</span><span className="fn f3">[3]</span><i className="ripple" /></div>
                <span className="logo"><svg viewBox="24 24 632 204" role="img" aria-label="Citely"><use href="#citely-wm" /></svg></span>
                <span className="k">A little context. A lot of clarity.</span>
                <h2>Your next good question starts<br /><em>here.</em><span className="bd-home" id="bd-home" aria-hidden="true" /></h2>
                <div className="bars"><i /><i /><i /><i /></div>
                <p className="buddy-note" aria-hidden="true"><b>[1]</b><span id="buddy-say">Hi! I’ll look away while you type.</span></p>
                <div className="src"><span>01 / Source</span><q>Good decisions begin with something you can <mark>point to.</mark></q></div>
                <div className="foot"><span>Grounded answers, cited.</span><a href={asset("/")}>Back to website <Ico k="arrow" small /></a></div>
                <span className="ghost-word" aria-hidden="true">source.</span>
                <div className="bd-stage" aria-hidden="true"><div className="bd-actor" id="bd-actor" data-prop="none" title="Citely’s buddy"><div className="bd-body" id="buddy" /><div className="bd-prop" dangerouslySetInnerHTML={{ __html: BUDDY_PAGE }} /><span className="bd-say" id="bd-say" /></div></div>
              </aside>
              <section className="auth-side">
                <div className="auth-top"><a href={asset("/")}><Ico k="back" small />Back to Citely</a></div>
                <div className="auth-main"><div className="auth-card">{children}</div></div>
                <div className="auth-foot"><span>Citely · Grounded answers, cited.</span><a href={asset("/") + "#faq"} className="link" style={{ fontWeight: 500 }}>Have a question?</a></div>
              </section>
            </div>
          </div>
        </div>,
        root,
      )}
    </>
  );
}

export function Heading({ k, title, sub }: { k: string; title: string; sub?: ReactNode }) {
  return (
    <div>
      <span className="k">{k}</span>
      <h1>{title}</h1>
      {sub !== undefined && <p className="sub" style={{ marginTop: 8 }}>{sub}</p>}
    </div>
  );
}
/** modeHTML */
export function ModeSwitch({ mode, busy, onSwitch }: { mode: "signin" | "signup"; busy: boolean; onSwitch: (m: "signin" | "signup") => void }) {
  return (
    <div className="mode" data-mode={mode} role="group" aria-label="Sign in or create an account">
      <span className="knob" />
      <button type="button" aria-pressed={mode === "signin"} disabled={busy} onClick={() => onSwitch("signin")}>Sign in</button>
      <button type="button" aria-pressed={mode === "signup"} disabled={busy} onClick={() => onSwitch("signup")}>Create account</button>
    </div>
  );
}
/** provHTML */
export function Providers({ busy, onPick }: { busy: boolean; onPick: (p: "google" | "github") => void }) {
  return (
    <div className="prov">
      <button type="button" className="btn" disabled={busy} onClick={() => onPick("google")}>{GOOGLE}Continue with Google</button>
      <button type="button" className="btn" disabled={busy} onClick={() => onPick("github")}>{GITHUB}Continue with GitHub</button>
    </div>
  );
}
export const Or = ({ children }: { children: ReactNode }) => <div className="or">{children}</div>;
export function Field({ id, label, type = "text", value, onChange, placeholder, autoComplete, children, invalid, maxLength, required = true, minLength }: {
  id: string; label: string; type?: string; value: string; onChange: (v: string) => void; placeholder?: string; autoComplete?: string; children?: ReactNode; invalid?: boolean; maxLength?: number; required?: boolean; minLength?: number;
}) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className={"input" + (invalid ? " err" : "")}>
        <input id={id} type={type} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} autoComplete={autoComplete} maxLength={maxLength} required={required} minLength={minLength} />
        {children}
      </div>
    </div>
  );
}
export function Cta({ busy, children, disabled }: { busy?: boolean; children: ReactNode; disabled?: boolean }) {
  return <button className="btn primary cta" type="submit" disabled={disabled} data-busy={busy ? "true" : undefined}>{children}{!busy && <Ico k="arrow" />}</button>;
}
export const Links = ({ children, end = false }: { children: ReactNode; end?: boolean }) => <div className="auth-links" style={end ? { justifyContent: "flex-end" } : undefined}>{children}</div>;
export const LinkButton = ({ children, onClick, disabled, href }: { children: ReactNode; onClick?: () => void; disabled?: boolean; href?: string }) =>
  href ? <Link href={href}>{children}</Link> : <button type="button" onClick={onClick} disabled={disabled}>{children}</button>;
export const Glyph = ({ k, tone }: { k: string; tone?: "green" | "red" }) => (
  <span className="mailglyph" style={tone ? { background: `var(--${tone}T)`, color: `var(--${tone})` } : undefined}><Ico k={k} /></span>
);
