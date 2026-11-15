"use client";
// Cloudflare Web Analytics: page views and visits without cookies or any account data, counted in the browser
// so a visitor never calls the API. Only the public pages listed in lib/analytics-pages.mjs are counted, never an
// address carrying personal data, and only after the visitor accepted analytics in the cookie notice
// (lib/consent.mjs). The rules, including what happens on in-app moves and in other tabs, are in lib/beacon.mjs.
import { useEffect } from "react";
import { onConsentChange, readConsent } from "@/lib/consent.mjs";
import { startAnalytics } from "@/lib/beacon.mjs";

const TOKEN = process.env.NEXT_PUBLIC_CF_BEACON_TOKEN || "";
const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH || "";

export function WebAnalytics() {
  useEffect(() => {
    const update = startAnalytics({ win: window, token: TOKEN, basePath: BASE_PATH });
    update(readConsent());
    return onConsentChange(update);
  }, []);
  return null;
}
