import * as api from '@/services/api';
import { TIMEOUTS } from '@/config';
import { createWaker, WakeCancelledError, WakeTimeoutError } from './wake-core.mjs';

export { WakeCancelledError, WakeTimeoutError };
export type WakeState = 'waking' | 'ready';

async function probe(timeoutMs: number): Promise<{ ready: boolean }> {
  try {
    await api.getReady(undefined, timeoutMs);
    return { ready: true };
  } catch (e) {
    // A backend deployed before /ready existed answers 404. During that
    // window, a live /health is the best readiness signal available.
    if (e instanceof api.ApiError && e.status === 404) {
      await api.getHealth(undefined, true);
      return { ready: true };
    }
    return { ready: false };
  }
}

const waker = createWaker({ probe, warmup: () => { void api.warmup(); } });

/** Resolves once the backend reports ready; rejects with WakeTimeoutError
 *  after the configured budget, or WakeCancelledError if `signal` aborts. */
export function ensureAwake(
  opts: { signal?: AbortSignal; onState?: (s: WakeState) => void } = {},
): Promise<void> {
  return waker.ensureAwake({ ...opts, budgetMs: TIMEOUTS.wake });
}

export const markServerReady = waker.markReady;
export const markServerUnknown = waker.markUnknown;

export const WAKING_MESSAGE = 'Waking up the server — this can take up to a few minutes.';
