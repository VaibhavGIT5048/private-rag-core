/** What GET /catalog said, as the workspace uses it. The server owns the catalog (T3.1.2); this only decides which of
 *  its three answers a person is in and puts the catalog in the shape the page already renders.
 *    legacy    the browser-written `catalog` record is still the truth (an older server answers 404 for /catalog too)
 *    migrating the person's folders are moving to the server right now: reload in a moment
 *    server    the server's rows are the truth */

/** The page shows `added` (a date); the server sends `ingestedAt`. A copy: the input is not changed. */
export function withAdded(catalog) {
  const copy = structuredClone(catalog);
  for (const org of copy.orgs) for (const space of org.spaces) for (const doc of space.docs)
    if (doc.ingestedAt) doc.added = new Date(doc.ingestedAt).toLocaleDateString();
  return copy;
}

/** @param {() => Promise<any>} get  the GET /catalog call (it throws an error carrying `status` on a failed response)
 *  @returns {Promise<{mode:'legacy'}|{mode:'migrating'}|{mode:'server',catalog:any,revision:number}>} */
export async function readCatalog(get) {
  let reply;
  try { reply = await get(); }
  catch (e) { if (e?.status === 404) return { mode: 'legacy' }; throw e; }      // only "not found" means an older server; anything else is a real failure
  if (reply?.mode === 'legacy' || reply?.mode === 'migrating') return { mode: reply.mode };
  if (reply?.mode === 'server' && Array.isArray(reply.catalog?.orgs))
    return { mode: 'server', catalog: withAdded(reply.catalog), revision: reply.profile_revision ?? 0 };
  throw new Error('The answer about your folders was not understood. Reload the page.');
}
