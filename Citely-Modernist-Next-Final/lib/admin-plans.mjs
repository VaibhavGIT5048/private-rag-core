// The admin console's plan, override and ledger screens: the states of one change, declared in one place
// (docs/IMPLICIT-STATE-MACHINES.md), and the pure helpers that turn the server's values into text and back.
// The server owns every value; this module only says what the screen shows and what it may send.

/** The phases of one change (a plan edit, a plan switch, an override set or cleared). One flow per change, never a pile of booleans. */
export const FLOW_PHASES = Object.freeze(['idle', 'editing', 'confirming', 'saving', 'saved', 'refused', 'failed']);

// The only moves. `confirm` is allowed from `confirming` and from `failed` (the retry) and nowhere else, so a second click while
// saving is refused and the same change can never be sent twice at once.
const MOVES = {
  idle: { edit: 'editing' },
  editing: { edit: 'editing', review: 'confirming', reset: 'idle' },
  confirming: { cancel: 'editing', confirm: 'saving' },
  saving: { ok: 'saved', refuse: 'refused', fail: 'failed' },
  saved: { edit: 'editing', reset: 'idle' },
  refused: { edit: 'editing', review: 'confirming', cancel: 'editing', reset: 'idle' },
  failed: { confirm: 'saving', cancel: 'editing', edit: 'editing', reset: 'idle' },
};

/** The one transition function. Returns the same object when the move is refused. */
export function flowTransition(current, event) {
  const to = MOVES[current?.phase]?.[event?.type];
  if (!to) return current;
  if (to === 'refused') return { phase: to, message: event.message || 'The server refused this change.', errors: event.errors || {} };
  if (to === 'failed') return { phase: to, message: event.message || 'Something went wrong.' };
  return { phase: to };
}

/** The confirmation dialog is a function of the phase: open while confirming, saving or retrying, and when the reason itself was refused. */
export function showsDialog(state) {
  return state.phase === 'confirming' || state.phase === 'saving' || state.phase === 'failed' || (state.phase === 'refused' && !!state.errors?.reason);
}

/** What a list screen shows: exactly one of loading, error, empty, ready. */
export function loadPhase({ data, error }, isEmpty) {
  if (error) return 'error';
  if (data === null || data === undefined) return 'loading';
  return isEmpty(data) ? 'empty' : 'ready';
}

// ---- values ----------------------------------------------------------------

/** The registry's "no limit" (APP/accounts/entitlements.py COUNT_MAX). */
export const NO_LIMIT = 1_000_000_000;

const KEY_META = {
  uploads: ['Documents held', 'int'], pages_held: ['Pages held', 'int'], questions_per_document: ['Questions per document', 'int'],
  questions_per_hour: ['Questions per hour', 'int'], uploads_per_day: ['Uploads per day', 'int'], max_upload_mb: ['Largest file', 'int'],
  max_pages_per_document: ['Most pages per file', 'int'], storage_mb: ['Storage', 'int'], members: ['Members', 'int'],
  features: ['Features', 'list'], max_concurrent_ai: ['Concurrent AI requests', 'int'], credits_per_day: ['Credits per 5 hours', 'int'],
  credits_per_week: ['Credits per week', 'int'], models_allowed: ['Models allowed', 'list'],
};
/** Every key the registry has, in reading order: what a plan editor offers even where a plan stores no value for it yet. */
export const KNOWN_KEYS = Object.freeze(Object.keys(KEY_META));
const UNITS = { storage_mb: 'MB', max_upload_mb: 'MB' };

/** A key's label and kind. A key this list does not know (the server grew one) shows under its own name, its kind read from its value. */
export function describeKey(key, value) {
  const known = KEY_META[key];
  if (known) return { label: known[0], kind: known[1] };
  return { label: key, kind: Array.isArray(value) ? 'list' : 'int' };
}

export function formatValue(key, value) {
  if (value === undefined || value === null) return 'Default';
  if (Array.isArray(value)) return value.length ? value.join(', ') : 'none';
  if (value >= NO_LIMIT) return 'No limit';
  return UNITS[key] ? `${value} ${UNITS[key]}` : String(value);
}

/** A typed value as the registry wants it: a whole number or a list of names. The server still checks the range. */
export function parseValue(kind, text) {
  const t = String(text ?? '').trim();
  if (kind === 'list') return { ok: true, value: t.split(',').map(s => s.trim()).filter(Boolean) };
  if (!/^\d+$/.test(t)) return { ok: false, error: 'Enter a whole number, 0 or more.' };
  return { ok: true, value: Number(t) };
}

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** What to send for an edit: only the values the admin changed. A number left empty is left alone; so is a list that has no stored value. */
export function changedValues(current, draft) {
  const values = {}, errors = {};
  for (const [key, text] of Object.entries(draft)) {
    const { kind } = describeKey(key, current[key]);
    if (String(text).trim() === '' && (current[key] === undefined || kind === 'int')) continue;
    const parsed = parseValue(kind, text);
    if (!parsed.ok) { errors[key] = parsed.error; continue; }
    if (!same(parsed.value, current[key])) values[key] = parsed.value;
  }
  return { ok: Object.keys(errors).length === 0, values, errors };
}

/** Micro-dollars (millionths) as dollars: cents for a normal amount, four places for a tiny one. */
export function costText(micro) {
  if (micro === null || micro === undefined) return '—';
  const dollars = micro / 1_000_000;
  return '$' + (dollars === 0 || dollars >= 0.01 ? dollars.toFixed(2) : dollars.toFixed(4));
}
