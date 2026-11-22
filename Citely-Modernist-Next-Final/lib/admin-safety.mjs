// The admin console's Safety screen (story 3.3): the words and the checks, as pure functions. The server owns the budget state,
// the switches and the key dates; this module only says what the screen shows and what a form may send. Each change (add a switch,
// switch one back on, record a rotation) is one flow with the phases declared in lib/admin-plans.mjs (flowTransition).

const SCOPE_WORDS = { all_free: () => 'All free usage', plan: (s) => `Plan: ${s.label}`, feature: (s) => `Feature: ${s.label}`, user: (s) => `Person: ${s.label}` };

/** A switch's scope as plain words. A kind this screen does not know shows the label the server sent. */
export const scopeText = (sw) => (SCOPE_WORDS[sw.scope_kind] ? SCOPE_WORDS[sw.scope_kind](sw) : sw.label);

/** What turning the switch on stops, and for whom (the confirmation says it before anything is sent). */
export function stopsText(sw) {
  switch (sw.scope_kind) {
    case 'all_free': return 'Everyone on the Free plan is refused anything that costs money: questions, uploads, picture text and the like. They can still sign in and read their documents.';
    case 'plan': return `Everyone on the ${sw.label} plan is refused anything that costs money: questions, uploads, picture text and the like. They can still sign in and read their documents.`;
    case 'feature': return `${sw.label} stops for everyone. Other features keep working.`;
    case 'user': return `Blocks their paid calls only; they can still sign in and read their documents. To block the account completely use Users → Suspend.`;
    default: return `${sw.label} stops.`;
  }
}

/** What switching it back on restores. */
export function resumesText(sw) {
  switch (sw.scope_kind) {
    case 'all_free': return 'Free usage works again for everyone on the Free plan.';
    case 'plan': return `${sw.label} usage works again for everyone on that plan.`;
    case 'feature': return `${sw.label} works again for everyone.`;
    case 'user': return `Paid calls work again for ${sw.label}.`;
    default: return `${sw.label} works again.`;
  }
}

const BUDGET_STATES = {
  open: ['Open', 'up', 'Free usage is running normally. Everyone can ask questions and upload as usual.'],
  warning: ['Warning', 'degraded', 'Spending is close to the budget. Everything still works for everyone; if it reaches the pause mark, free usage stops until the budget resets.'],
  paused_free: ['Free usage paused', 'down', 'People on the Free plan are told that free answers are paused to protect the budget, and cannot use anything that costs money until it resets. Paid plans carry on.'],
};

/** Percent text with at most one decimal (12.5%), so a spend that exists never reads as a flat 0%. */
export function formatPercent(p) {
  if (p === null || p === undefined || Number.isNaN(Number(p))) return '—';
  const n = Number(p);
  return String(Number(n.toFixed(1))) + '%';
}

/** The budget block: a pill, a sentence, and two meters (width capped at the bar; the text is not). */
export function budgetView(b) {
  if (!b.configured) return { pill: null, tone: 'pending', sentence: 'No budget is configured and nothing is paused. Free usage is never held back by spend on this server.', meters: [] };
  const [pill, tone, sentence] = BUDGET_STATES[b.state] ?? [String(b.state), 'pending', 'The server reports a budget state this screen does not know.'];
  const meter = (name, cap, p) => ({ name, cap, text: formatPercent(p), width: Math.max(0, Math.min(100, Number(p) || 0)), warn: b.warning_percent, pause: b.pause_percent });
  return { pill, tone, sentence, meters: [meter('Today', 'daily', b.day_percent), meter('This month', 'monthly', b.month_percent)] };
}

/** The line the Overview banner shows, or null when nothing needs the owner (also while the data is not there). */
export function needsAttention(safety) {
  if (!safety?.budget) return null;
  const parts = [];
  if (safety.budget.configured && safety.budget.state === 'warning') parts.push('Spending is close to the budget.');
  if (safety.budget.configured && safety.budget.state === 'paused_free') parts.push('Free usage is paused to protect the budget.');
  const n = safety.switches?.length ?? 0;
  if (n) parts.push(n === 1 ? '1 switch is on and is stopping some usage.' : `${n} switches are on and are stopping some usage.`);
  return parts.length ? parts.join(' ') : null;
}

const REASON = 'Give a reason of 3 to 300 characters.';
const reasonOk = (r) => { const n = String(r ?? '').trim().length; return n >= 3 && n <= 300; };
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** What is wrong with the add-switch form, by field. Nothing is sent until this is empty. */
export function checkSwitchForm({ kind, target, reason }) {
  const errors = {};
  if (kind === 'plan' && !target) errors.target = 'Choose a plan.';
  if (kind === 'feature' && !target) errors.target = 'Choose a feature.';
  if (kind === 'user') {
    const email = String(target ?? '').trim();
    if (!email) errors.target = "Enter the person's email address.";
    else if (!EMAIL.test(email)) errors.target = 'Enter a full email address, like name@example.com.';
  }
  if (!reasonOk(reason)) errors.reason = REASON;
  return errors;
}

/** The PUT /admin/safety/switch body: only the field the scope needs. */
export function switchBody({ kind, target, reason }, on, operationId) {
  const scope = kind === 'user' ? { email: String(target).trim().toLowerCase() } : kind === 'all_free' ? {} : { scope_id: target };
  return { scope_kind: kind, ...scope, on, reason: String(reason).trim(), operation_id: operationId };
}

/** Switching one back on: the body names the same switch the list showed. A person is named by both id and email (the label is their email). */
export function reverseBody(sw, reason, operationId) {
  const scope = sw.scope_kind === 'all_free' ? {} : sw.scope_kind === 'user' ? { scope_id: sw.scope_id, email: sw.label } : { scope_id: sw.scope_id };
  return { scope_kind: sw.scope_kind, ...scope, on: false, reason: String(reason).trim(), operation_id: operationId };
}

/** What is wrong with the record-a-rotation form. `today` is a YYYY-MM-DD string (dates compare as text). */
export function checkRotation({ name, date, reason }, today) {
  const errors = {};
  if (!name) errors.name = 'Choose a key.';
  if (!date) errors.date = 'Choose the date it was rotated.';
  else if (date > today) errors.date = 'The date cannot be in the future.';
  if (!reasonOk(reason)) errors.reason = REASON;
  return errors;
}

export const ageText = (days) => (days === null || days === undefined ? '—' : days === 0 ? 'today' : days === 1 ? '1 day' : `${days} days`);

/** Today's date in the browser's own calendar, as YYYY-MM-DD. */
export const localToday = (now = new Date()) => `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** A YYYY-MM-DD date as "1 Nov 2026", read as text so no time zone can move the day. */
export function dayText(date) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date ?? '');
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` : 'Never recorded';
}
