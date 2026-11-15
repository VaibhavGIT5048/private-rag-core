// The demo-request page as one declared machine, so its views cannot combine into an impossible one.
//
//   form      the request form (nothing sent, or a request was dropped)
//   sent      a request went through but the server gave no id to track it with (preview, or an older server)
//   tracking  a request with an id: its status is unknown (null), pending, approved or declined
//
// The server owns the status. The browser keeps only the ticket (which request to ask about) and drops it
// when the server no longer knows the request, when the person moves on from it, or after TICKET_DAYS.
export const TICKET_KEY = 'citely.demoRequest';
export const TICKET_DAYS = 30;
export const ASK_AGAIN_DAYS = 7;          // after a decline, a new request is offered this long after the decision
const DAY = 86_400_000;

export const FORM = Object.freeze({ kind: 'form' });

/** event: sent{ticket?} | restore{ticket} | status{status, decidedAt} | gone | again{now} | used | reset */
export function flowReducer(flow, event) {
  switch (event.type) {
    case 'sent': return event.ticket ? { kind: 'tracking', ticket: event.ticket, status: null, decidedAt: null } : { kind: 'sent' };
    case 'restore': return flow.kind === 'form' ? { kind: 'tracking', ticket: event.ticket, status: null, decidedAt: null } : flow;
    case 'status': return flow.kind === 'tracking' ? { ...flow, status: event.status, decidedAt: event.decidedAt ?? null } : flow;
    case 'gone': return flow.kind === 'tracking' ? FORM : flow;
    case 'again': return flow.kind === 'tracking' && flow.status === 'declined' && canAskAgain(flow.decidedAt, event.now) ? FORM : flow;
    case 'used': return flow.kind === 'tracking' && flow.status === 'approved' ? FORM : flow;
    case 'reset': return flow.kind === 'sent' ? FORM : flow;       // the preview's "see the form again"
    default: return flow;
  }
}

export function askAgainAt(decidedAt) {
  const t = Date.parse(decidedAt || '');
  return Number.isNaN(t) ? null : new Date(t + ASK_AGAIN_DAYS * DAY);
}
export function canAskAgain(decidedAt, now = Date.now()) {
  const at = askAgainAt(decidedAt);
  return at !== null && now >= at.getTime();
}

export function readTicket(storage, now = Date.now()) {
  try {
    const t = JSON.parse(storage.getItem(TICKET_KEY) || 'null');
    if (!t?.id || !t?.token) { if (t) storage.removeItem(TICKET_KEY); return null; }
    if (typeof t.at !== 'number') { writeTicket(storage, t, now); return { ...t, at: now }; }     // saved before tickets expired: its clock starts now
    if (now - t.at > TICKET_DAYS * DAY) { storage.removeItem(TICKET_KEY); return null; }
    return t;
  } catch { return null; }
}
export function writeTicket(storage, ticket, now = Date.now()) {
  try { ticket ? storage.setItem(TICKET_KEY, JSON.stringify({ ...ticket, at: now })) : storage.removeItem(TICKET_KEY); } catch { /* private browsing: the request still went through */ }
}
