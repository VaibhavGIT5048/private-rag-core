"use client";
// Asks once what the site may store beyond what it needs to work (lib/consent.mjs). Not a wall: the page behind
// it stays usable. Both answers are the same size and style. "Cookie settings" in the footer opens it again.
import { useEffect, useState } from "react";
import Link from "next/link";
import { CONSENT_CHANGED, CONSENT_OPEN, readConsent, saveConsent } from "@/lib/consent.mjs";

export function CookieNotice() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    setOpen(readConsent() === "unset");
    const show = () => setOpen(true);
    window.addEventListener(CONSENT_OPEN, show);
    return () => window.removeEventListener(CONSENT_OPEN, show);
  }, []);
  if (!open) return null;
  const choose = (choice: "essential" | "analytics") => {
    const counting = !!document.querySelector("script[data-cf-beacon]");
    saveConsent(choice);
    window.dispatchEvent(new Event(CONSENT_CHANGED));
    setOpen(false);
    // The visit counter, once loaded, cannot be unloaded: leave it by loading the page afresh.
    if (choice === "essential" && counting) window.location.reload();
  };
  return (
    <section className="consent-notice" role="region" aria-label="Cookies and storage" data-testid="consent-notice">
      <p>
        <strong>Cookies and storage.</strong> The site stores only what it needs to work: your sign-in, your light or dark choice and this
        answer. Cloudflare Web Analytics, which counts visits to our public pages without cookies, runs only if you accept it. See the{" "}
        <Link href="/privacy#policy-section-3">privacy policy</Link>.
      </p>
      <div className="consent-actions">
        <button type="button" className="consent-btn" onClick={() => choose("essential")}>Essential only</button>
        <button type="button" className="consent-btn" onClick={() => choose("analytics")}>Accept analytics</button>
      </div>
    </section>
  );
}
