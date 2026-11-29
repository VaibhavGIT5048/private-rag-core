// Organizations (Story A; docs/EPIC3-ORG-STORY-A-DESIGN.md, section 10): the words and small decisions the workspace page draws,
// as pure functions. The server owns every fact (roles, the actions map with its reasons, seats, invitations); this module only
// turns what it sent into what the screen shows. A person is shown by name with the email below; with no name, by the email alone.

/** Up to two initials from a name ("Priya Shah" -> "PS") or an email's local part ("priya.shah@x" -> "PS"), whole characters only. */
export function initialsOf(email) {
  const local = String(email || '').split('@')[0];
  const parts = local.split(/[\s._\-+]+/).filter(Boolean);
  const first = (s) => Array.from(s)[0] || '';
  const text = parts.length > 1 ? first(parts[0]) + first(parts[1]) : Array.from(local).slice(0, 2).join('');
  return text.toUpperCase() || '?';
}

// White text is readable (AA) on every one of these, in light and dark themes.
const PALETTE = ['#8a5a00', '#2459c4', '#276b43', '#7a3fb5', '#b3321f', '#0f7480'];
const NEUTRAL = '#6b6b66';
/** A colour for a person, decided by their user id (the same everywhere); a former member has none. */
export function colourOf(id) {
  if (!id) return NEUTRAL;
  let h = 0;
  for (const c of String(id)) h = (h * 31 + c.codePointAt(0)) >>> 0;
  return PALETTE[h % PALETTE.length];
}

/** Whether this row may be deleted, from the server's delete_document action. Allowed with a reason means "only your own files"
 *  (an editor): the row is compared with who uploaded it. The server still decides when the request arrives. */
export function deleteLock(action, doc, meId) {
  if (!action || !action.allowed) return { allowed: false, reason: action?.reason || 'You do not have access to this.' };
  if (action.reason && (!doc?.uploaded_by?.id || doc.uploaded_by.id !== meId)) return { allowed: false, reason: action.reason };
  return { allowed: true, reason: null };
}

/** The seat bar: one cell per place, from the server's seats (members include the owner; invitations hold a place). */
export function seatCells(seats) {
  if (!seats || !(seats.limit > 0)) return [];
  return Array.from({ length: seats.limit }, (_, i) => i < seats.members ? 'member' : i < seats.members + seats.invitations ? 'held' : 'free');
}

const OUTCOMES = {
  wrong_email: ['This invitation is for another address', 'Sign in with the address that was invited. Nothing was changed.'],
  email_unverified: ['Verify your email first', 'Sign in with Google or GitHub using the invited address, so it is verified. Nothing was changed.'],
  not_allowed: ['This invitation cannot be used', 'Your account cannot join an organization right now. Nothing was changed.'],
  unlock_limit: ['This invitation cannot be used', null],
  not_found: ['This invitation is no longer available', 'It may have been withdrawn or the organization was deleted. Nothing was changed.'],
  used: ['This invitation was already used', 'It cannot be used twice. If you joined, the organization is in your workspace list. Nothing was changed.'],
  revoked: ['This invitation was withdrawn', 'The owner revoked it. Ask them to send a new one. Nothing was changed.'],
  already_member: ['You are already in an organization', 'You can be in one organization at a time. Leave it first, then accept again. Nothing was changed.'],
  org_full: ['This organization is full', 'Every place is in use. Ask the owner to make room. Nothing was changed.'],
  expired: ['This invitation has expired', 'Invitations last 7 days. Ask the owner to send a new one. Nothing was changed.'],
};
/** What a refused Accept says: a title and one line. The server's own words are used where the page has none. */
export function invitationOutcome(code, detail) {
  const o = OUTCOMES[code];
  if (!o) return { title: 'The invitation could not be accepted', text: detail || 'Nothing was changed. Try again.' };
  return { title: o[0], text: o[1] || detail || 'Nothing was changed.' };
}

const DAY = 86400000;
/** "expires in 5 days" from the server's expiry time. */
export function expiresText(iso, now = Date.now()) {
  const at = Date.parse(iso);
  if (Number.isNaN(at)) return '';
  const left = at - now;
  if (left <= 0) return 'expired';
  const days = Math.round(left / DAY);
  return days < 1 ? 'expires today' : `expires in ${days} ${days === 1 ? 'day' : 'days'}`;
}

/** The owner's "Last viewed" cell. */
export function viewedText(iso, who, now = Date.now()) {
  const at = Date.parse(iso);
  if (!iso || Number.isNaN(at)) return 'Never opened';
  const s = Math.max(0, (now - at) / 1000);
  const ago = s < 60 ? 'just now' : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : `${Math.floor(s / 86400)} ${Math.floor(s / 86400) === 1 ? 'day' : 'days'} ago`;
  return `${who || 'Former member'} · ${ago}`;
}

const ROLES = { owner: 'Owner', editor: 'Editor', reader: 'Read-only' };
export const roleWord = (role) => ROLES[role] || role;

/** How a person is written: the name as the title with the email below, or the email alone when they have no name. */
export function personLabel(name, email) {
  const n = typeof name === 'string' ? name.trim() : '';
  if (n) return { title: n, sub: email || '' };
  return { title: email || 'Unnamed member', sub: '' };
}
