// The admin console's state per environment, declared in one place (docs/IMPLICIT-STATE-MACHINES.md #15).
// The server owns the session; this machine only says what the console shows for each environment, and
// every change goes through envTransition, so no combination of flags can show an impossible screen.

export const ENV_STATES = Object.freeze(['checking', 'signin', 'ready', 'notadmin', 'unavailable', 'error']);

// The only moves. Anything not listed is refused (the state stays as it was). signin accepts only `check`
// (a session now exists): a late answer from before a sign-out can never bring the console back.
const MOVES = {
  checking: { check: 'checking', ok: 'ready', unauthorized: 'signin', forbidden: 'notadmin', missing: 'unavailable', failed: 'error', signedOut: 'signin' },
  signin: { check: 'checking' },
  ready: { check: 'ready', ok: 'ready', unauthorized: 'signin', forbidden: 'notadmin', missing: 'unavailable', failed: 'error', signedOut: 'signin' },
  notadmin: { check: 'checking', unauthorized: 'signin', signedOut: 'signin' },
  unavailable: { check: 'checking', unauthorized: 'signin', signedOut: 'signin' },
  error: { check: 'checking', ok: 'ready', unauthorized: 'signin', signedOut: 'signin' },
};

/** Where an environment starts in this tab: confirmed as its admin earlier (shown at once, still checked),
 *  a session to check, or the sign-in form. */
export function initialEnvState({ hasSession, confirmed }) {
  return { state: !hasSession ? 'signin' : confirmed ? 'ready' : 'checking' };
}

/** The one transition function. Returns the same object when the move is refused. */
export function envTransition(current, event) {
  const to = MOVES[current?.state]?.[event?.type];
  if (!to) return current;
  if (to === 'error') return { state: 'error', message: event.message || 'Something went wrong.' };
  return to === current.state && current.message === undefined ? current : { state: to };
}

/** The event a failed admin request means. Any 401 signs out, wherever it came from; a server that can't be
 *  reached keeps a confirmed console on screen (null: no move), and the sections say what failed. */
export function eventForFailure(status, state) {
  if (status === 401) return 'unauthorized';
  if (status === 403) return 'forbidden';
  if (status === 404) return 'missing';
  if (status === null && state === 'ready') return null;
  return 'failed';
}

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** A form after the server sent `next`: a field the admin left as it was in `base` (what the form was loaded
 *  from) takes the server's value; a field the admin edited and did not save is kept. */
export function rebaseForm(form, base, next) {
  if (!form || !base) return { ...next };
  const out = {};
  for (const k of new Set([...Object.keys(next), ...Object.keys(form)])) {
    const edited = !same(form[k], base[k]);
    if (edited) out[k] = form[k];
    else if (k in next) out[k] = next[k];
  }
  return out;
}
