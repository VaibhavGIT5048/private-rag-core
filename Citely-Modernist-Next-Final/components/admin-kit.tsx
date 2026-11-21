"use client";
// Pieces the admin console's screens share: how a view is loaded and shown, and the small problem and loading notices.

import { useCallback, useEffect, useRef, useState } from "react";
import { FRESH_MS, cached, load, remember } from "@/lib/admin";

export const when = (iso?: string | null) => (iso ? new Date(iso).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "—");

export function Problem({ error, retry }: { error: string; retry?: () => void }) {
  return <div className="adm-problem" role="alert"><p>{error}</p>{retry && <button className="adm-btn" onClick={retry}>Try again</button>}</div>;
}
export function Loading() {
  return <p className="adm-muted" role="status">Loading…</p>;
}

/** One view's data: its key in the shared store (environment first, so
 *  signing out of one forgets only its views) and how to load it. Sections
 *  and the background prefetch build views the same way, so a prefetched
 *  answer is the one the section looks for. */
export type View<T = any> = { key: string; load: () => Promise<T> };

/** Loads a view: its last answer (prefetched, or from an earlier visit) shows
 *  at once; it is refreshed unless it is only seconds old; an identical
 *  request already in flight is shared. reload() always asks the server. */
export function useLoad<T>(v: View<T>, deps: unknown[]) {
  const key = v.key;
  const [data, setDataState] = useState<T | null>(() => cached<T>(key)?.data ?? null);
  const [error, setError] = useState(""), [busy, setBusy] = useState(true);
  const seq = useRef(0);
  const setData = useCallback((d: T) => { remember(key, d); setDataState(d); }, [key]);
  const run = useCallback(async (force: boolean) => {
    const n = ++seq.current; setBusy(true); setError("");
    setDataState(cached<T>(key)?.data ?? null);
    try { const d = await load(key, v.load, { maxAgeMs: FRESH_MS, force }); if (n === seq.current) setDataState(d); }
    catch (e) { if (n === seq.current) setError((e as Error).message); }
    finally { if (n === seq.current) setBusy(false); }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, key]);
  const reload = useCallback(() => run(true), [run]);
  useEffect(() => { void run(false); }, [run]);
  return { data, error, busy, reload, setData };
}
