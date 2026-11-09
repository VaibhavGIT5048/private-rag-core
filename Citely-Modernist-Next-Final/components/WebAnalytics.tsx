"use client";
// Cloudflare Web Analytics: page views and visits without cookies or any
// account data. Loaded once per page load, in the browser, so a visitor
// never calls the API. Pages whose address can carry a one-time code or
// token (sign-in return, password reset, email links) are never counted, and
// neither is the admin console: only the public pages listed in lib/analytics-pages.mjs are, and only after
// the visitor accepted analytics in the cookie notice (lib/consent.mjs).
import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { countsPage } from "@/lib/analytics-pages.mjs";
import { CONSENT_CHANGED, beaconWanted, readConsent } from "@/lib/consent.mjs";

const TOKEN = process.env.NEXT_PUBLIC_CF_BEACON_TOKEN || "";
export { countsPage };

export function WebAnalytics() {
  const path = usePathname();
  const [consent, setConsent] = useState("unset");
  useEffect(() => {
    setConsent(readConsent());
    const changed = () => setConsent(readConsent());
    window.addEventListener(CONSENT_CHANGED, changed);
    return () => window.removeEventListener(CONSENT_CHANGED, changed);
  }, []);
  useEffect(() => {
    if (!beaconWanted({ token: TOKEN, path, consent })) return;
    if (document.querySelector("script[data-cf-beacon]")) return;
    const s = document.createElement("script");
    s.defer = true;
    s.src = "https://static.cloudflareinsights.com/beacon.min.js";
    s.dataset.cfBeacon = JSON.stringify({ token: TOKEN });
    document.head.appendChild(s);
  }, [path, consent]);
  return null;
}
