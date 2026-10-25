// Waiting, briefly and quietly, for the API to answer.
//
// The API runs all the time, but a deploy restarts it, and for ~10–30 s
// requests get no answer (or a 502). Instead of showing an error for that, a
// caller waits here: a few probes with backoff over a short budget, nothing
// shown (the loader keeps playing). If the server still isn't answering
// after that, it is genuinely down and the caller shows a plain error.
//
// Actions that can't simply be repeated (an OAuth code exchange, sending an
// email) wait here *before* acting, so they are never spent mid-restart.
//
// Dependency-injected so the timing logic is testable without a network or a
// real clock: `probe(timeoutMs)` resolves {ready}, `warmup()` is fire-and-forget.

export class ServerUnavailableError extends Error {
  constructor() {
    super("Citely's server isn't answering right now. Please try again in a minute.")
    this.name = 'ServerUnavailableError'
  }
}

export class ReachCancelledError extends Error {
  constructor() {
    super('Cancelled')
    this.name = 'ReachCancelledError'
  }
}

const defaultSleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

export function createReach({
  probe,
  warmup = () => {},
  now = () => Date.now(),
  sleep = defaultSleep,
  // How long to keep trying: covers a restart during a deploy.
  budgetMs = 30_000,
  // A server confirmed reachable this recently is assumed still reachable,
  // so every click doesn't pay a round trip.
  readyTtlMs = 60_000,
  maxProbeMs = 8_000,
  firstDelayMs = 500,
  maxDelayMs = 5_000,
}) {
  let inflight = null
  let readyAt = -Infinity

  async function run() {
    const deadline = now() + budgetMs
    try { warmup() } catch { /* best effort */ }
    let delay = firstDelayMs
    for (;;) {
      const remaining = deadline - now()
      if (remaining <= 0) throw new ServerUnavailableError()
      let ready = false
      try {
        ready = (await probe(Math.min(remaining, maxProbeMs)))?.ready === true
      } catch {
        ready = false
      }
      if (ready) {
        readyAt = now()
        return
      }
      const wait = Math.min(delay, Math.max(0, deadline - now()))
      if (wait <= 0) throw new ServerUnavailableError()
      await sleep(wait)
      delay = Math.min(delay * 2, maxDelayMs)
    }
  }

  function ensureReachable({ signal } = {}) {
    if (signal?.aborted) return Promise.reject(new ReachCancelledError())
    if (now() - readyAt < readyTtlMs) return Promise.resolve()
    // Single flight: concurrent callers share one check instead of each
    // polling the server on its own.
    if (!inflight) inflight = run().finally(() => { inflight = null })
    const shared = inflight
    if (!signal) return shared
    return new Promise((resolve, reject) => {
      const onAbort = () => reject(new ReachCancelledError())
      signal.addEventListener('abort', onAbort, { once: true })
      shared.then(
        () => { signal.removeEventListener('abort', onAbort); resolve() },
        (err) => { signal.removeEventListener('abort', onAbort); reject(err) },
      )
    })
  }

  return {
    ensureReachable,
    /** Any successful API response proves the server is up. */
    markReady: () => { readyAt = now() },
    /** A transient failure means our "recently reachable" belief is stale. */
    markUnknown: () => { readyAt = -Infinity },
    isChecking: () => inflight !== null,
  }
}
