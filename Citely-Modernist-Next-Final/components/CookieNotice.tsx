"use client";
// Asks once what the site may store beyond what it needs to work (lib/consent.mjs). Not a wall: the page behind
// it stays usable. Both answers are the same size and style. "Cookie settings" in the footer opens it again.
import { useEffect, useState } from "react";
import Link from "next/link";
import { CONSENT_OPEN, onConsentChange, readConsent, saveConsent } from "@/lib/consent.mjs";

export function CookieNotice() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    setOpen(readConsent() === "unset");
    const show = () => setOpen(true);
    window.addEventListener(CONSENT_OPEN, show);
    // Answered in another tab: this one stops asking.
    const stop = onConsentChange((consent) => { if (consent !== "unset") setOpen(false); });
    return () => { window.removeEventListener(CONSENT_OPEN, show); stop(); };
  }, []);
  if (!open) return null;
  const choose = (choice: "essential" | "analytics") => {
    saveConsent(choice);           // what the choice switches on or off follows from it (lib/beacon.mjs)
    setOpen(false);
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
