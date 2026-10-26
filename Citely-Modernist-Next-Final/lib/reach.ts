import * as api from '@/services/api';
import { TIMEOUTS } from '@/config';
import { createReach, ReachCancelledError, ServerUnavailableError } from './reach-core.mjs';

export { ReachCancelledError, ServerUnavailableError };

// "Reachable" means the server answers at all. Signing in and opening the
// workspace need nothing more than that.
async function probe(timeoutMs: number): Promise<{ ready: boolean }> {
  try {
    await api.getLive(timeoutMs);
    return { ready: true };
  } catch {
    return { ready: false };
  }
}

// /warmup loads the AI models in the background, so the first question after
// a restart doesn't wait for them.
const reach = createReach({ probe, warmup: () => { void api.warmup(); }, budgetMs: TIMEOUTS.reach });

/** Resolves once the API answers (quietly retrying through a restart);
 *  rejects with ServerUnavailableError when it doesn't within the budget,
 *  or ReachCancelledError if `signal` aborts. */
export function ensureReachable(opts: { signal?: AbortSignal } = {}): Promise<void> {
  return reach.ensureReachable(opts);
}

export const markServerReady = reach.markReady;
export const markServerUnknown = reach.markUnknown;
