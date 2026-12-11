import {Page} from '@playwright/test';

/** The server side of the folder catalog (T3.1.2), in the browser: GET /catalog and the one-call-per-action writes.
 *  Register it AFTER mockApi (the later route wins); every other path falls through to mockApi.
 *  The catalog is kept in the shape the server sends (no `added`). Names are unique per space, as on the server. */
export type CatalogOptions = {
  mode?: 'legacy' | 'migrating' | 'server' | 'missing';   // missing: GET /catalog answers 404 (an older server)
  catalogStatus?: number;                                  // GET /catalog answers this failure instead
  profileRevision?: number;
  fail?: Record<string, {status: number; detail: string}>;   // "METHOD /path" -> answered instead (every time)
};

const entry = (id: string, name: string, folder: string | null = null, extra: object = {}) =>
  ({id, name, pages: 1, size: '—', kind: 'document', status: 'Ready', folder, ingestedAt: '2026-10-01', ...extra});

export const serverCatalog = () => ({
  orgs: [{id: 'personal', name: 'Personal', spaces: [
    {id: 'org', name: 'My workspace', docs: [entry('doc1', 'Alpha report.txt'), entry('doc2', 'Beta report.txt')], folders: [], collections: []},
    {id: 'sp2', name: 'Research', docs: [entry('doc1', 'Alpha report.txt')], folders: [], collections: []},
  ]}],
  profile: {name: 'Server Ada'},
});

export async function catalogApi(page: Page, opts: CatalogOptions = {}) {
  const mode = opts.mode ?? 'server';
  const catalog: any = serverCatalog();
  let revision = opts.profileRevision ?? 3;
  /** Every catalog write the page made, in order: {method, path, body}. */
  const calls: {method: string; path: string; body: any}[] = [];
  const gets: {client: string | undefined}[] = [];
  const uploads: {space_id?: string; folder_id?: string; client_upload_id?: string; collection_ids?: string[]}[] = [];
  const legacy: {method: string; path: string}[] = [];      // requests for the browser-written catalog record
  const spaceOf = (id: string) => catalog.orgs.flatMap((o: any) => o.spaces).find((s: any) => s.id === id);
  const spaceHolding = (kind: 'folders' | 'collections', id: string) =>
    catalog.orgs.flatMap((o: any) => o.spaces).find((s: any) => s[kind].some((x: any) => x.id === id));
  const named = (list: any[], name: string, except?: string) => list.some(x => x.id !== except && x.name.toLowerCase() === name.toLowerCase());
  const place = (space: any, folder: string | null, ids: string[]) => { for (const d of space.docs) if (ids.includes(d.id)) d.folder = folder; };

  await page.route(/127\.0\.0\.1:8000/, async route => {
    const req = route.request(), url = new URL(req.url()), path = decodeURIComponent(url.pathname), method = req.method();
    if (path === '/state/catalog') legacy.push({method, path});
    if (path === '/ingest/async' && method === 'POST') {
      const form = req.postData() || '', field = (n: string) => new RegExp(`name="${n}"\\r\\n\\r\\n([^\\r]*)`).exec(form)?.[1];
      uploads.push({space_id: field('space_id'), folder_id: field('folder_id'), client_upload_id: field('client_upload_id'),
        collection_ids: [...form.matchAll(/name="collection_id"\r\n\r\n([^\r]*)/g)].map(m => m[1])});
      return route.fallback();
    }
    const isCatalog = path === '/catalog' || path.startsWith('/catalog/') || /^\/documents\/[^/]+\/category$/.test(path) || path === '/me/profile';
    if (!isCatalog) return route.fallback();
    const answer = (status: number, json: any) => route.fulfill({status, json});
    if (path === '/catalog' && method === 'GET') {
      gets.push({client: req.headers()['x-citely-client']});
      if (opts.catalogStatus) return answer(opts.catalogStatus, {detail: 'Internal server error'});
      if (mode === 'missing') return answer(404, {detail: 'Not Found'});
      if (mode === 'legacy') return answer(200, {mode: 'legacy', migration: 'pending', error: null});
      if (mode === 'migrating') return answer(200, {mode: 'migrating'});
      return answer(200, {mode: 'server', catalog, profile_revision: revision});
    }
    let body: any; try { body = req.postDataJSON(); } catch { body = undefined; }
    calls.push({method, path, body});
    const failure = opts.fail?.[`${method} ${path}`];
    if (failure) return answer(failure.status, {detail: failure.detail});
    const ok = () => answer(200, {ok: true});
    let m: RegExpExecArray | null;
    if (path === '/catalog/spaces' && method === 'POST') {
      const org = catalog.orgs[0];
      if (named(org.spaces, body.name)) return answer(409, {detail: 'A workspace with that name already exists.'});
      if (!org.spaces.some((s: any) => s.id === body.id)) org.spaces.push({id: body.id, name: body.name, docs: [], folders: [], collections: []});
      return ok();
    }
    if ((m = /^\/catalog\/spaces\/([^/]+)$/.exec(path)) && method === 'PATCH') {
      const s = spaceOf(m[1]); if (!s) return answer(404, {detail: 'No such workspace.'});
      if (named(catalog.orgs[0].spaces, body.name, s.id)) return answer(409, {detail: 'A workspace with that name already exists.'});
      s.name = body.name; return ok();
    }
    if (path === '/catalog/folders' && method === 'POST') {
      const s = spaceOf(body.space_id); if (!s) return answer(404, {detail: 'No such workspace.'});
      if (named(s.folders, body.name)) return answer(409, {detail: 'A folder with that name already exists.'});
      if (!s.folders.some((f: any) => f.id === body.id)) { s.folders.push({id: body.id, name: body.name}); place(s, body.id, body.document_ids || []); }
      return ok();
    }
    if ((m = /^\/catalog\/folders\/([^/]+)$/.exec(path)) && method === 'DELETE') {
      const s = spaceHolding('folders', m[1]); if (!s) return answer(200, {deleted: false});
      s.folders = s.folders.filter((f: any) => f.id !== m![1]); for (const d of s.docs) if (d.folder === m[1]) d.folder = null;
      return answer(200, {deleted: true});
    }
    if (path === '/catalog/placements' && method === 'PUT') { place(spaceOf(body.space_id), body.folder_id, body.document_ids); return ok(); }
    if (path === '/catalog/collections' && method === 'POST') {
      const s = spaceOf(body.space_id);
      if (named(s.collections, body.name)) return answer(409, {detail: 'A collection with that name already exists.'});
      if (!s.collections.some((c: any) => c.id === body.id)) s.collections.push({id: body.id, name: body.name, documentIds: body.document_ids});
      return ok();
    }
    if ((m = /^\/catalog\/collections\/([^/]+)$/.exec(path)) && method === 'PUT') {
      const c = spaceHolding('collections', m[1])?.collections.find((x: any) => x.id === m![1]); if (!c) return answer(404, {detail: 'No such collection.'});
      if (body.name !== undefined) c.name = body.name; if (body.document_ids !== undefined) c.documentIds = body.document_ids;
      return ok();
    }
    if ((m = /^\/catalog\/collections\/([^/]+)\/documents$/.exec(path)) && method === 'POST') {
      const c = spaceHolding('collections', m[1])?.collections.find((x: any) => x.id === m![1]); if (!c) return answer(404, {detail: 'No such collection.'});
      c.documentIds = [...new Set([...c.documentIds, ...body.document_ids])]; return ok();
    }
    if ((m = /^\/catalog\/collections\/([^/]+)$/.exec(path)) && method === 'DELETE') {
      const s = spaceHolding('collections', m[1]); if (s) s.collections = s.collections.filter((c: any) => c.id !== m![1]);
      return answer(200, {deleted: !!s});
    }
    if ((m = /^\/documents\/([^/]+)\/category$/.exec(path)) && method === 'PATCH') {
      for (const s of catalog.orgs.flatMap((o: any) => o.spaces)) for (const d of s.docs) if (d.id === m[1]) { d.category = body.label; d.categorySource = 'user'; }
      return ok();
    }
    if (path === '/me/profile' && method === 'PUT') {
      if (body.revision !== revision) return answer(409, {detail: 'Your profile was saved elsewhere. Reload to continue.'});
      catalog.profile = body.profile; revision += 1; return answer(200, {revision});
    }
    if (path === '/catalog/import' && method === 'POST') {
      let target = body.target_space_id ? spaceOf(body.target_space_id) : null;
      if (body.new_space) { target = {id: body.new_space.id, name: body.new_space.name, docs: [], folders: [], collections: []}; catalog.orgs[0].spaces.push(target); }
      if (!target) return answer(404, {detail: 'No such workspace.'});
      target.folders.push(...body.folders);
      target.collections.push(...body.collections.map((c: any) => ({id: c.id, name: c.name, documentIds: c.document_ids})));
      for (const p of body.placements) target.docs.push(entry(p.document_id, p.document_id, p.folder_id));
      return ok();
    }
    return answer(404, {detail: 'Unexpected catalog path ' + path});
  });
  return {catalog, calls, gets, uploads, legacy, revision: () => revision, setRevision: (n: number) => { revision = n; },
    /** The profile saved by another tab or device: the server's copy changes and its revision moves, as a real save does. */
    saveElsewhere: (profile: object) => { catalog.profile = profile; revision += 1; }};
}
