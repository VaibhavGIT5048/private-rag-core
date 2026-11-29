"use client";
import { useEffect } from "react";
import { asset } from "@/lib/config";
import { Logo } from "./Shell";

declare global { interface Window { CitelyBuddy?: { start(): void; stop(): void; setMode(mode: string, say?: string): void } } }
// The buddy (Blobatar, MIT) is plain scripts from /public: loaded once, drawn into the markup below, stopped when the page is left.
const loadScript = (src: string) => new Promise<void>((resolve, reject) => {
  const found = document.querySelector<HTMLScriptElement>(`script[data-buddy="${src}"]`);
  if (found) { found.dataset.done ? resolve() : found.addEventListener("load", () => resolve()); return; }
  const tag = document.createElement("script");
  tag.src = asset(src); tag.dataset.buddy = src;
  tag.onload = () => { tag.dataset.done = "1"; resolve(); };
  tag.onerror = () => reject(new Error("The buddy could not load"));
  document.head.appendChild(tag);
});
const BUDDY_PAGE = '<svg viewBox="0 0 60 76" aria-hidden="true"><path d="M6 2h34l14 14v54a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4V6a4 4 0 0 1 4-4z" fill="#fff" stroke="#f3c7bf" stroke-width="2"/><path d="M40 2v10a4 4 0 0 0 4 4h10" fill="#fde3dd"/><rect x="10" y="10" width="18" height="9" rx="2" fill="#d9301a"/><text x="19" y="17.2" font-size="6.5" font-weight="800" fill="#fff" text-anchor="middle" font-family="Arial,sans-serif">PDF</text><rect x="10" y="26" width="40" height="3" rx="1.5" fill="#e6c9c3"/><rect x="10" y="34" width="40" height="3" rx="1.5" fill="#e6c9c3"/><rect x="10" y="42" width="30" height="3" rx="1.5" fill="#e6c9c3"/><rect x="10" y="52" width="40" height="3" rx="1.5" fill="#f2a89d"/><rect x="10" y="60" width="26" height="3" rx="1.5" fill="#e6c9c3"/></svg>';
export default function Editorial() {
  useEffect(() => {
    let alive = true;
    loadScript("/citely-blobatar.js").then(() => loadScript("/citely-buddy.js")).then(() => { if (alive) window.CitelyBuddy?.start(); }).catch(() => { /* the panel is complete without it */ });
    return () => { alive = false; window.CitelyBuddy?.stop(); };
  }, []);
  return (
    <aside className="auth-editorial">
      <Logo />
      <div className="auth-story">
        <span className="tiny-label">A LITTLE CONTEXT. A LOT OF CLARITY.</span>
        <h1>
          Your next
          <br />
          good question
          <br />
          starts <em>here.</em>
          <sup>[1]</sup>
          <span className="bd-home" aria-hidden="true"></span>
        </h1>
        <p className="buddy-note" aria-hidden="true"><b>[1]</b><span id="buddy-say">Hi! I’ll look away while you type.</span></p>
        <div className="auth-evidence">
          <span>01 / SOURCE</span>
          <div className="evidence-lines" aria-hidden="true">
            <i></i>
            <i></i>
            <i></i>
            <i></i>
          </div>
          <p>
            “Good decisions begin
            <br />
            with something you can <mark>point to.</mark>”
          </p>
          <span>
            02 / UNDERSTANDING <b>↗</b>
          </span>
        </div>
      </div>
      <div className="auth-editorial-foot">
        <span>GROUNDED ANSWERS, CITED.</span>
        <a href={asset("/")}>Back to website ↗</a>
      </div>
      <div className="auth-running-type" aria-hidden="true">
        source. answer. clarity.
      </div>
      <div className="bd-stage" aria-hidden="true"><div className="bd-actor" id="bd-actor" data-prop="none" title="Citely’s buddy"><div className="bd-body" id="buddy"></div><div className="bd-prop" dangerouslySetInnerHTML={{ __html: BUDDY_PAGE }} /><span className="bd-say" id="bd-say"></span></div></div>
    </aside>
  );
}
