import test from 'node:test';
import assert from 'node:assert/strict';
import { GB, MB, PLANNED_VOLUME_BYTES, ROW_USERS, capacityGuide, exactSafeMb, formatMb, limitWarning, minimumMb, nearestRowIndex,
  roundDownMb, roundDownSettingMb, safeMbFor, volumeBasis } from '../lib/capacity.mjs';

const table = (guide) => guide.rows.map((r) => [r.users, formatMb(r.minimumMb), formatMb(r.safeMb), formatMb(r.maximumMb), formatMb(r.suggestedMb)]);

test('without a server size the guide is based on the planned 102 GB and reproduces the hosting plan', () => {
  const guide = capacityGuide({ largestFileMb: 10 });
  assert.deepEqual(guide.volume, { source: 'planned', bytes: 102 * GB, gb: 102 });
  assert.equal(guide.budgetBytes, 76.5 * GB);                     // a quarter kept free
  // The plan's figures (handoff section 10): safe = budget / 3 / users, maximum = safe / 0.2.
  assert.deepEqual(table(guide), [
    [5, '100 MB', '5 GB', '25 GB', '5 GB'],
    [10, '100 MB', '2.5 GB', '12 GB', '2 GB'],
    [25, '100 MB', '1 GB', '5 GB', '1 GB'],
    [50, '100 MB', '500 MB', '2.5 GB', '500 MB'],
    [100, '100 MB', '250 MB', '1.2 GB', '500 MB'],
    [200, '100 MB', '125 MB', '600 MB', '250 MB'],
    [500, '100 MB', '50 MB', '250 MB', '100 MB'],
  ]);
  assert.deepEqual(guide.rows.map((r) => r.belowMinimum), [false, false, false, false, false, false, true]);
});

test('the arithmetic before rounding: 102 GB × 0.75 / 3 per account', () => {
  assert.equal(exactSafeMb(10, PLANNED_VOLUME_BYTES), 2.55 * 1024);
  assert.equal(exactSafeMb(25, PLANNED_VOLUME_BYTES), 1.02 * 1024);
  assert.ok(Math.abs(exactSafeMb(50, PLANNED_VOLUME_BYTES) - 522.24) < 1e-9);
});

test('a size the server reports replaces the planned one', () => {
  const guide = capacityGuide({ totalBytes: 10 * GB, largestFileMb: 10 });
  assert.deepEqual(guide.volume, { source: 'server', bytes: 10 * GB, gb: 10 });
  // A tenth of the volume: 10 accounts get 255 MB safely, 1.2 GB at typical use.
  assert.deepEqual(table(guide)[1], [10, '100 MB', '250 MB', '1.2 GB', '250 MB']);
  for (const bad of [null, undefined, 0, -5, NaN, Infinity, '102000000000']) assert.equal(volumeBasis(bad).source, 'planned', String(bad));
});

test('rounding goes down to round figures', () => {
  assert.equal(roundDownMb(522.24), 500);
  assert.equal(roundDownMb(130.56), 125);
  assert.equal(roundDownMb(653), 600);
  assert.equal(roundDownMb(1024), 1024);
  assert.equal(roundDownMb(1.275 * 1024), 1.2 * 1024);
  assert.equal(roundDownMb(12.75 * 1024), 12 * 1024);
  assert.equal(roundDownSettingMb(2.55 * 1024), 2 * 1024);
  assert.equal(roundDownSettingMb(261), 250);
  assert.equal(roundDownMb(0), 0);
  assert.equal(formatMb(1500), '1.46 GB');
  assert.equal(formatMb(256), '256 MB');
});

test('the minimum is ten files at the largest allowed size, never under 100 MB', () => {
  assert.equal(minimumMb(10), 100);
  assert.equal(minimumMb(50), 500);
  assert.equal(minimumMb(undefined), 100);
  const guide = capacityGuide({ largestFileMb: 50 });
  assert.equal(guide.rows[3].belowMinimum, false);                // 50 accounts: 500 MB safe, 500 MB minimum
  assert.equal(guide.rows[4].belowMinimum, true);
  assert.equal(guide.rows[4].suggestedMb, 500);                   // the suggestion never goes below the minimum
});

test('the highlighted row is the one closest to the number of accounts; ties go to the larger row', () => {
  assert.equal(nearestRowIndex(ROW_USERS, 0), 0);
  assert.equal(nearestRowIndex(ROW_USERS, 7), 0);
  assert.equal(nearestRowIndex(ROW_USERS, 8), 1);
  assert.equal(nearestRowIndex(ROW_USERS, 75), 4);               // 25 from 50 and from 100: the larger
  assert.equal(nearestRowIndex(ROW_USERS, 120), 4);
  assert.equal(nearestRowIndex(ROW_USERS, 5000), 6);
  assert.equal(nearestRowIndex(ROW_USERS, null), null);
  assert.equal(nearestRowIndex(ROW_USERS, NaN), null);
  assert.equal(capacityGuide({ users: 24 }).nearest, 2);
  assert.equal(capacityGuide({}).nearest, null);
});

test('a warning when the allowance is above the safe value for the current number of accounts', () => {
  // 120 accounts on 102 GB: 25.5 GB / 120 = 217.6 MB, rounded down to 200 MB.
  assert.equal(safeMbFor(120, PLANNED_VOLUME_BYTES), 200);
  assert.deepEqual(limitWarning(1024, 120, PLANNED_VOLUME_BYTES), { limitMb: 1024, users: 120, safeMb: 200 });
  assert.equal(limitWarning(200, 120, PLANNED_VOLUME_BYTES), null);   // at the safe value: fine
  assert.deepEqual(limitWarning(201, 120, PLANNED_VOLUME_BYTES)?.safeMb, 200);
  assert.equal(limitWarning(1024, 0, PLANNED_VOLUME_BYTES), null);    // nobody yet
  assert.equal(limitWarning(null, 120, PLANNED_VOLUME_BYTES), null);
  assert.equal(capacityGuide({ users: 7, limitMb: 1024 }).warning, null);              // 7 accounts: 3.6 GB safe
  assert.deepEqual(capacityGuide({ users: 120, limitMb: 1024, totalBytes: 10 * GB }).warning, { limitMb: 1024, users: 120, safeMb: 20 });
  assert.equal(MB * 1024, GB);
});
