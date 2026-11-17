import test from 'node:test';
import assert from 'node:assert/strict';
import { readCatalog, withAdded } from '../lib/catalog-reply.mjs';

const serverReply = { mode: 'server', profile_revision: 4, catalog: { orgs: [{ id: 'personal', name: 'Personal', spaces: [{ id: 's1', name: 'Work',
  docs: [{ id: 'd1', name: 'A.pdf', ingestedAt: '2026-10-01T10:00:00Z', folder: null }, { id: 'd2', name: 'B.pdf', folder: 'f1' }], folders: [], collections: [] }] }], profile: { name: 'Ada' } } };
const apiError = status => Object.assign(Error('x'), { status });

test('a server reply gives the catalog, the profile revision, and an added date derived from ingestedAt', async () => {
  const r = await readCatalog(async () => structuredClone(serverReply));
  assert.equal(r.mode, 'server');
  assert.equal(r.revision, 4);
  const [a, b] = r.catalog.orgs[0].spaces[0].docs;
  assert.equal(a.added, new Date('2026-10-01T10:00:00Z').toLocaleDateString());
  assert.equal('added' in b, false);                         // nothing to derive it from: not invented
  assert.deepEqual(r.catalog.profile, { name: 'Ada' });
});

test('legacy and migrating replies carry only the mode', async () => {
  assert.deepEqual(await readCatalog(async () => ({ mode: 'legacy', migration: 'pending', error: null })), { mode: 'legacy' });
  assert.deepEqual(await readCatalog(async () => ({ mode: 'migrating' })), { mode: 'migrating' });
});

test('a 404 (an older server) is legacy, and only a 404', async () => {
  assert.deepEqual(await readCatalog(async () => { throw apiError(404); }), { mode: 'legacy' });
  for (const status of [401, 403, 500, 502, null]) {
    await assert.rejects(readCatalog(async () => { throw apiError(status); }), e => e.status === status);
  }
});

test('an unknown mode or a server reply without a catalog is an error, never a guess', async () => {
  await assert.rejects(readCatalog(async () => ({ mode: 'weird' })), /not understood/i);
  await assert.rejects(readCatalog(async () => ({ mode: 'server' })), /not understood/i);
  await assert.rejects(readCatalog(async () => null), /not understood/i);
});

test('withAdded does not change its input', () => {
  const input = structuredClone(serverReply.catalog);
  withAdded(input);
  assert.equal('added' in input.orgs[0].spaces[0].docs[0], false);
});
