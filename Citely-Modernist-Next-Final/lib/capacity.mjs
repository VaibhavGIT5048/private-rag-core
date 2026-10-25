// The admin console's capacity guide (Limits → Capacity guide, production
// only): how much storage each account can be allowed for a given number of
// accounts, worked out from the size of the server's data volume.
//
// The reasoning, from the hosting plan:
// - Keep a quarter of the volume free (the database, logs, upgrades and
//   headroom), so three quarters is the budget for people's data.
// - The per-account allowance counts only the original files. Each document
//   also keeps its extracted text, search index and vectors, which together
//   make it take about three times its counted size.
// - Safe: what every account can be given even if every one of them fills it.
// - Maximum: the same space shared out assuming people use about a fifth of
//   their allowance on average (what accounts typically do). Going beyond it
//   is overcommitting: the disk fills if use is even slightly above average.
// - Minimum: below this the workspace isn't useful (room for ten files at the
//   largest size an account may upload, and never under 100 MB).
// - Suggested: the safe value for a small number of accounts, where one heavy
//   user can fill their share; twice the safe value above 50 accounts, where
//   everyone filling their allowance at once is very unlikely (still only 40%
//   of the maximum). Never below the minimum.
//
// Sizes are binary (1 GB = 1024 MB), as the console shows them, and are
// rounded down to round figures people would type.

export const MB = 1024 ** 2;
export const GB = 1024 ** 3;
/** The production volume as planned, used until the server reports its own. */
export const PLANNED_VOLUME_BYTES = 102 * GB;
export const KEEP_FREE = 0.25;
export const STORED_PER_COUNTED = 3;
export const TYPICAL_USE = 0.2;
export const MINIMUM_FLOOR_MB = 100;
export const FILES_AT_MINIMUM = 10;
/** Above this many accounts the suggestion allows twice the safe value. */
export const SHARED_RISK_FROM = 50;
export const ROW_USERS = [5, 10, 25, 50, 100, 200, 500];

// Round steps within each power of ten. Under 1 GB, MB steps that halve
// evenly (500, 250, 125); from 1 GB, GB steps (1, 1.2, 1.5, 2, 2.5 …).
const FINE_MB = [1, 1.25, 2, 2.5, 3, 4, 5, 6, 7.5];
const FINE_GB = [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8];
// Coarser steps for a suggested setting: 100, 250, 500 MB, 1, 2, 5, 10 GB …
const COARSE_MB = [1, 2.5, 5];
const COARSE_GB = [1, 2, 5];

/** The largest step × 10^k that is not above value (value > 0). */
function floorToSteps(value, steps) {
  const decade = 10 ** Math.floor(Math.log10(value));
  for (let i = steps.length - 1; i >= 0; i--) {
    const candidate = steps[i] * decade;
    if (candidate <= value * (1 + 1e-9)) return candidate;
  }
  return value;                                   // unreachable: steps start at 1
}

function floorMb(mb, mbSteps, gbSteps) {
  if (!(mb > 0)) return 0;
  return mb >= 1024 ? floorToSteps(mb / 1024, gbSteps) * 1024 : floorToSteps(mb, mbSteps);
}

/** A size in MB rounded down to a round figure (522 → 500, 13056 → 12 GB). */
export const roundDownMb = (mb) => floorMb(mb, FINE_MB, FINE_GB);
/** A size in MB rounded down to a setting-sized figure (2611 → 2 GB). */
export const roundDownSettingMb = (mb) => floorMb(mb, COARSE_MB, COARSE_GB);

/** "500 MB", "1.2 GB", "12 GB". */
export function formatMb(mb) {
  if (mb >= 1024) return `${Number((mb / 1024).toFixed(2))} GB`;
  return `${Number(mb.toFixed(1))} MB`;
}


/** The volume the guide is based on: the server's own when it reported a size. */
export function volumeBasis(totalBytes) {
  const server = typeof totalBytes === 'number' && Number.isFinite(totalBytes) && totalBytes > 0;
  const bytes = server ? totalBytes : PLANNED_VOLUME_BYTES;
  return { source: server ? 'server' : 'planned', bytes, gb: Math.round(bytes / GB) };
}

/** Counted MB per account if every one of `users` accounts fills it, unrounded. */
export function exactSafeMb(users, volumeBytes) {
  const budgetMb = (volumeBytes * (1 - KEEP_FREE)) / MB;
  return budgetMb / STORED_PER_COUNTED / users;
}

/** The safe allowance for exactly `users` accounts, rounded down. */
export const safeMbFor = (users, volumeBytes) => roundDownMb(exactSafeMb(users, volumeBytes));

/** The minimum useful allowance: ten files at the largest allowed size, at least 100 MB. */
export function minimumMb(largestFileMb) {
  const largest = typeof largestFileMb === 'number' && largestFileMb > 0 ? largestFileMb : 0;
  return Math.max(MINIMUM_FLOOR_MB, FILES_AT_MINIMUM * largest);
}

/** One row of the guide. */
export function capacityRow(users, volumeBytes, minMb) {
  const exact = exactSafeMb(users, volumeBytes);
  const safe = roundDownMb(exact);
  const maximum = roundDownMb(exact / TYPICAL_USE);
  const suggested = Math.max(minMb, roundDownSettingMb(exact * (users > SHARED_RISK_FROM ? 2 : 1)));
  return { users, minimumMb: minMb, safeMb: safe, maximumMb: maximum, suggestedMb: suggested, belowMinimum: safe < minMb };
}

/** The row closest to `users` accounts; a tie goes to the larger row (the
 *  safer reading). null without a count. */
export function nearestRowIndex(rowUsers, users) {
  if (typeof users !== 'number' || !Number.isFinite(users) || users < 0 || !rowUsers.length) return null;
  let best = 0;
  rowUsers.forEach((n, i) => { if (Math.abs(n - users) <= Math.abs(rowUsers[best] - users)) best = i; });
  return best;
}

/** A warning when the allowance is above the safe value for the current
 *  number of accounts; null when it isn't, or either is unknown. */
export function limitWarning(limitMb, users, volumeBytes) {
  if (typeof limitMb !== 'number' || !Number.isFinite(limitMb) || typeof users !== 'number' || !(users > 0)) return null;
  const safe = safeMbFor(users, volumeBytes);
  return limitMb > safe ? { limitMb, users, safeMb: safe } : null;
}

/** Everything the guide shows.
 *  @param {{ totalBytes?: number | null, users?: number | null, limitMb?: number | null, largestFileMb?: number | null }} input */
export function capacityGuide({ totalBytes = null, users = null, limitMb = null, largestFileMb = null } = {}) {
  const volume = volumeBasis(totalBytes);
  const minMb = minimumMb(largestFileMb ?? 0);
  const rows = ROW_USERS.map((n) => capacityRow(n, volume.bytes, minMb));
  return {
    volume,
    budgetBytes: volume.bytes * (1 - KEEP_FREE),
    minimumMb: minMb,
    rows,
    nearest: nearestRowIndex(ROW_USERS, users ?? NaN),
    warning: limitWarning(limitMb ?? NaN, users ?? NaN, volume.bytes),
  };
}
