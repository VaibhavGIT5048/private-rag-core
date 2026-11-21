"""Durable evidence, jobs and a conservative micro-USD spending ledger.

Source locations and extraction outputs never mutate. Publication revision is
independent of the page extraction version used by existing citations.
"""
from __future__ import annotations
import hashlib
import json
import time
from datetime import datetime, timezone
from uuid import uuid4, uuid5, NAMESPACE_URL
from APP import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS evidence_files (
 document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
 owner_id TEXT NOT NULL, file_version TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
 total_pages INTEGER NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence_inventoried (
 document_id TEXT PRIMARY KEY REFERENCES evidence_files(document_id) ON DELETE CASCADE, at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence_regions (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES evidence_files(document_id) ON DELETE CASCADE,
 location TEXT NOT NULL, asset_hash TEXT, asset_path TEXT, state TEXT NOT NULL,
 error TEXT, mode TEXT NOT NULL DEFAULT 'read', created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence_records (
 id TEXT PRIMARY KEY, region_id TEXT NOT NULL REFERENCES evidence_regions(id) ON DELETE CASCADE,
 provenance TEXT NOT NULL, content_type TEXT NOT NULL, extractor TEXT NOT NULL,
 settings TEXT NOT NULL, text TEXT NOT NULL, confidence TEXT, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence_jobs (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES evidence_files(document_id) ON DELETE CASCADE,
 region_id TEXT NOT NULL UNIQUE REFERENCES evidence_regions(id) ON DELETE CASCADE,
 state TEXT NOT NULL, updated REAL NOT NULL, error TEXT
);
CREATE TABLE IF NOT EXISTS extraction_charges (
 id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, document_id TEXT NOT NULL,
 cache_key TEXT NOT NULL, day TEXT NOT NULL, reserved INTEGER NOT NULL CHECK(reserved>0),
 actual INTEGER, state TEXT NOT NULL CHECK(state IN ('reserved','released','pending','reconciled')),
 created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS extraction_charge_cache ON extraction_charges(owner_id,cache_key,state);
-- 'pending' was a dead end for jobs; it is the visible, retryable 'failed' now (see JOB_MOVES).
UPDATE evidence_regions SET state='failed' WHERE state='pending';
UPDATE evidence_jobs SET state='failed' WHERE state='pending';
CREATE TABLE IF NOT EXISTS extraction_cache (
 owner_id TEXT NOT NULL, cache_key TEXT NOT NULL, result TEXT NOT NULL, created REAL NOT NULL,
 PRIMARY KEY(owner_id,cache_key)
);
"""

def identity(*parts):
    return str(uuid5(NAMESPACE_URL, json.dumps(parts, sort_keys=True, ensure_ascii=False)))


# Every function below is handed `workspace`: the id of the workspace that owns the document (db.storage_key), the same string the
# document's files are filed under. A row also keeps `owner_id`, the PERSON who created it (the insert rule checks it is the
# acting user); for a personal workspace the two are the same string. Reads filter on the workspace, never on the creator.
def _file_row(workspace, creator):
    return creator or workspace, workspace


def register(workspace, document, raw, total_pages, creator=None):
    version = hashlib.sha256(raw).hexdigest()
    created_by, tenant = _file_row(workspace, creator)
    with db._immediate() as conn:
        conn.execute('INSERT OR IGNORE INTO evidence_files (document_id, owner_id, file_version, revision, total_pages, created, tenant_id) '
                     'VALUES (?,?,?,0,?,?,?)', (document, created_by, version, total_pages, time.time(), tenant))
    return version


def register_existing(workspace, document, page_payload, original_sha256=None, creator=None):
    """Brings a document uploaded before evidence records existed into them,
    without changing anything it already has. The document becomes file
    version 1 (identified by its original's hash when it has one); each page
    becomes a native source region with one immutable extraction record that
    holds the page text exactly as the viewer shows it, under the very
    extraction_version its existing citations and saved highlights carry.
    Idempotent: ids are derived from content, so running it again adds
    nothing. The revision stays 0, so search and caches are untouched."""
    pages = page_payload.get('pages') or {}
    extraction_version = page_payload.get('extraction_version') or ''
    version = original_sha256 or identity('legacy-file', document)
    created_by, tenant = _file_row(workspace, creator)
    with db._immediate() as conn:
        conn.execute('INSERT OR IGNORE INTO evidence_files (document_id, owner_id, file_version, revision, total_pages, created, tenant_id) '
                     'VALUES (?,?,?,0,?,?,?)', (document, created_by, version, len(pages), time.time(), tenant))
    for number, text in sorted(pages.items(), key=lambda item: int(item[0])):
        region = add_region(document, version, {'page': int(number), 'kind': 'page_text'}, state='done')
        add_record(region, text, provenance='native', content_type='text', extractor='native:page-text',
                   settings={'extraction_version': extraction_version})
    return version


def record_for_page(workspace, document, page, extraction_version):
    """The extraction record an existing citation or saved highlight points
    at: the native page text under that extraction_version. Later OCR or
    description records never match, so they can't change what an old
    citation resolves to. None when that version was never recorded."""
    with db._connect() as conn:
        for row in conn.execute("""SELECT e.id,e.text,e.settings,r.id AS region_id FROM evidence_records e
                JOIN evidence_regions r ON r.id=e.region_id JOIN evidence_files f ON f.document_id=r.document_id
                WHERE f.tenant_id=? AND f.document_id=? AND e.provenance='native' AND e.extractor='native:page-text'""", (workspace, document)):
            if json.loads(row['settings']).get('extraction_version') == extraction_version and json.loads(
                    conn.execute('SELECT location FROM evidence_regions WHERE id=?', (row['region_id'],)).fetchone()['location']).get('page') == int(page):
                return dict(row)
    return None


def add_region(document, version, location, *, asset_hash=None, asset_path=None, state='queued', error=None, mode='read'):
    rid = identity(document, version, location)
    with db._immediate() as conn:
        conn.execute('INSERT OR IGNORE INTO evidence_regions VALUES (?,?,?,?,?,?,?,?,?)',
                     (rid, document, json.dumps(location, sort_keys=True), asset_hash, asset_path, state, error, mode, time.time()))
        if state == 'queued':
            conn.execute('INSERT OR IGNORE INTO evidence_jobs VALUES (?,?,?,?,?,NULL)',
                         (str(uuid4()), document, rid, 'queued', time.time()))
    return rid


def add_record(region, text, *, provenance='ocr', content_type='text', extractor='azure-read:2024-11-30', settings=None, confidence=None):
    config = json.dumps(settings or {}, sort_keys=True)
    rid = identity(region, provenance, extractor, config, text)
    with db._immediate() as conn:
        conn.execute('INSERT OR IGNORE INTO evidence_records VALUES (?,?,?,?,?,?,?,?,?)',
                     (rid, region, provenance, content_type, extractor, config, text, json.dumps(confidence), time.time()))
    return rid


def revision(workspace, document):
    with db._connect() as conn:
        row = conn.execute('SELECT revision FROM evidence_files WHERE document_id=? AND tenant_id=?', (document, workspace)).fetchone()
    return row['revision'] if row else 0


def publish(workspace, document, expected):
    with db._immediate() as conn:
        updated = conn.execute('UPDATE evidence_files SET revision=revision+1 WHERE document_id=? AND tenant_id=? AND revision=?',
                               (document, workspace, expected)).rowcount
        if updated != 1:
            raise RuntimeError('Evidence changed during publication; retry indexing.')
        conn.execute("UPDATE evidence_jobs SET state='done',updated=? WHERE document_id=? AND state='indexed_pending'", (time.time(),document))


PUBLISH_MAX_WAIT_SECONDS = 90


def documents_ready_to_publish(now=None, max_wait=PUBLISH_MAX_WAIT_SECONDS):
    """Documents with picture text waiting to be published: (workspace, document).
    A document with pictures still being read waits for the batch to finish, so
    thirty pictures make one publish, not thirty (each publish rewrites the
    keyword index and clears the caches). It never waits longer than max_wait
    seconds past its oldest finished picture, so searches see the first results
    of a long batch."""
    now = now or time.time()
    with db._connect() as conn:
        rows = conn.execute("""SELECT f.tenant_id, j.document_id,
                 SUM(CASE WHEN j.state IN ('queued','running') THEN 1 ELSE 0 END) AS busy,
                 MIN(CASE WHEN j.state='indexed_pending' THEN j.updated END) AS oldest
               FROM evidence_jobs j JOIN evidence_files f ON f.document_id=j.document_id
               GROUP BY j.document_id, f.tenant_id HAVING SUM(CASE WHEN j.state='indexed_pending' THEN 1 ELSE 0 END) > 0""").fetchall()
    return [(r['tenant_id'], r['document_id']) for r in rows if not r['busy'] or now - r['oldest'] >= max_wait]


def settle_jobs(document):
    """Finishes the jobs whose evidence turned out to be already searchable."""
    with db._immediate() as conn:
        conn.execute("UPDATE evidence_jobs SET state='done',updated=? WHERE document_id=? AND state='indexed_pending'", (time.time(), document))


def records(workspace, document):
    with db._connect() as conn:
        return [dict(r) for r in conn.execute('''SELECT e.*, r.location,r.asset_path,r.asset_hash,r.document_id
          FROM evidence_records e JOIN evidence_regions r ON r.id=e.region_id
          JOIN evidence_files f ON f.document_id=r.document_id WHERE f.tenant_id=? AND f.document_id=? ORDER BY e.created,e.id''',(workspace,document))]


def mark_inventoried(document):
    """The inventory ran, whatever it found (a document with no pictures is done too)."""
    with db._immediate() as conn:
        conn.execute('INSERT OR IGNORE INTO evidence_inventoried VALUES (?,?)', (document, time.time()))


def has_inventory(workspace, document):
    """Whether this document's pictures were already inventoried. Backfilled
    page text alone does not count: the inventory is a separate step. Marked
    done even when it found no pictures, so it is never repeated for nothing."""
    with db._connect() as conn:
        return conn.execute("SELECT 1 FROM evidence_files f WHERE f.tenant_id=? AND f.document_id=? AND ("
                            "EXISTS (SELECT 1 FROM evidence_inventoried i WHERE i.document_id=f.document_id) OR "
                            "EXISTS (SELECT 1 FROM evidence_regions r WHERE r.document_id=f.document_id AND r.asset_hash IS NOT NULL))",
                            (workspace, document)).fetchone() is not None


def status(workspace, document):
    with db._connect() as conn:
        f = conn.execute('SELECT * FROM evidence_files WHERE tenant_id=? AND document_id=?',(workspace,document)).fetchone()
        if not f: return {'revision':0,'state':'not_started','regions':[]}
        rows = [dict(r) for r in conn.execute('SELECT id,state,error,location,mode FROM evidence_regions WHERE document_id=? AND asset_hash IS NOT NULL',(document,))]
        jobs = conn.execute("SELECT COUNT(*) FROM evidence_jobs WHERE document_id=? AND state IN ('queued','running','indexed_pending')",(document,)).fetchone()[0]
    for r in rows: r['location']=json.loads(r['location'])
    failed=sum(r['state'] not in ('done','queued','running') for r in rows)
    return {'revision':f['revision'],'state':'processing' if jobs else ('partial' if failed else 'complete'),
            'total':len(rows),'failed':failed,'completed':sum(r['state']=='done' for r in rows),'regions':rows}


class BudgetExceeded(ValueError): pass
class RequestUncertain(ValueError): pass

def reserve(owner, document, cache_key, amount, upload_cap, daily_cap):
    if amount<=0 or upload_cap<=0 or daily_cap<=0:
        raise BudgetExceeded('Extraction prices and spending caps must be configured before paid processing.')
    day=datetime.now(timezone.utc).date().isoformat()
    with db._immediate() as conn:
        if conn.execute("SELECT 1 FROM extraction_charges WHERE owner_id=? AND cache_key=? AND state IN ('reserved','pending')",(owner,cache_key)).fetchone():
            raise RequestUncertain('An earlier request is in flight or its billing is uncertain; it will not be submitted twice.')
        # Pending/reserved charges remain counted across days until reconciled.
        daily=conn.execute("SELECT COALESCE(SUM(CASE WHEN state='reconciled' THEN actual ELSE reserved END),0) FROM extraction_charges WHERE state!='released' AND (day=? OR state IN ('pending','reserved'))",(day,)).fetchone()[0]
        upload=conn.execute("SELECT COALESCE(SUM(CASE WHEN state='reconciled' THEN actual ELSE reserved END),0) FROM extraction_charges WHERE document_id=? AND state!='released'",(document,)).fetchone()[0]
        if daily+amount>daily_cap or upload+amount>upload_cap:
            raise BudgetExceeded('Image processing paused: extraction spending cap reached.')
        cid=str(uuid4())
        conn.execute('INSERT INTO extraction_charges VALUES (?,?,?,?,?,?,NULL,?,?)',(cid,owner,document,cache_key,day,amount,'reserved',time.time()))
    return cid


def charge_state(cid, state, actual=None):
    if state not in ('pending','released','reconciled') or (state=='reconciled' and (actual is None or actual<0)):
        raise ValueError('Invalid charge state')
    with db._immediate() as conn:
        row=conn.execute('SELECT state FROM extraction_charges WHERE id=?',(cid,)).fetchone()
        if not row or row['state'] not in ('reserved','pending'): raise ValueError('Charge already finalized')
        if state=='released' and row['state']=='pending': raise ValueError('An uncertain dispatched request cannot be automatically released')
        conn.execute('UPDATE extraction_charges SET state=?,actual=? WHERE id=?',(state,actual,cid))


def cached(owner,key):
    with db._connect() as conn:
        row=conn.execute('SELECT result FROM extraction_cache WHERE owner_id=? AND cache_key=?',(owner,key)).fetchone()
    return json.loads(row['result']) if row else None


def cache(owner,document,key,result):
    # Only while the document still exists: a result that finishes after the user deleted it must not outlive it.
    with db._immediate() as conn:
        conn.execute('INSERT OR IGNORE INTO extraction_cache SELECT ?,?,?,? WHERE EXISTS (SELECT 1 FROM documents WHERE id=? AND owner_id=?)',
                     (owner,key,json.dumps(result),time.time(),document,owner))


# The job machine. Each state, and the states it may be entered from; move_job is the only writer of a job's
# state, and writes its region's state from it (indexed_pending reads as done) in the same transaction.
# indexed_pending -> done for a whole document is publish()/settle_jobs(), the same move in bulk.
JOB_MOVES = {
    'running': ('queued',),                       # claimed by a worker
    'indexed_pending': ('running',),              # text recorded, waiting to be published
    'done': ('indexed_pending',),
    'blocked': ('running',),                      # stopped before anything was sent (no credentials, a cap)
    'failed': ('running',),                       # anything else, including an uncertain request; never resent by itself
    'queued': ('blocked', 'done', 'failed'),      # the person asks again
}


def move_job(conn, job_id, to, *, error=None, mode=None) -> bool:
    """Moves one job to `to` if its current state allows it; returns whether it moved."""
    if to not in JOB_MOVES:
        raise ValueError(f'Unknown evidence job state: {to}')
    allowed = JOB_MOVES[to]
    row = conn.execute(f"UPDATE evidence_jobs SET state=?,error=?,updated=? WHERE id=? AND state IN ({','.join('?' * len(allowed))}) "
                       "RETURNING region_id", (to, error, time.time(), job_id, *allowed)).fetchone()
    if row is None:
        return False
    region_state = 'done' if to == 'indexed_pending' else to
    if mode is None:
        conn.execute('UPDATE evidence_regions SET state=?,error=? WHERE id=?', (region_state, error, row['region_id']))
    else:
        conn.execute('UPDATE evidence_regions SET state=?,error=?,mode=? WHERE id=?', (region_state, error, mode, row['region_id']))
    return True


def claim():
    with db._immediate() as conn:
        row=conn.execute("""SELECT j.*,r.location,r.asset_path,r.asset_hash,r.mode,f.owner_id,f.tenant_id AS workspace_id
          FROM evidence_jobs j JOIN evidence_regions r ON r.id=j.region_id JOIN evidence_files f ON f.document_id=j.document_id
          JOIN documents d ON d.id=j.document_id WHERE j.state='queued' AND d.status='ready' ORDER BY j.updated LIMIT 1""").fetchone()
        if not row or not move_job(conn, row['id'], 'running'): return None
    return dict(row)


def finish(job, state, error=None) -> bool:
    """Ends the worker's run of a job. Refused (False) when the job is no longer running, e.g. it was found
    interrupted meanwhile: a late worker never undoes that."""
    with db._immediate() as conn:
        moved = move_job(conn, job['id'], state, error=error)
    if not moved:
        import logging
        logging.getLogger(__name__).warning('Evidence job %s was no longer running; its result was not applied', job['id'])
    return moved


def requeue(document, mode, region_id=None) -> int:
    """The person asks again: blocked, done and failed jobs of a document (or one region) go back to the queue.
    An uncertain charge for the same picture still blocks a second paid request (reserve refuses it)."""
    with db._immediate() as conn:
        query = "SELECT id FROM evidence_jobs WHERE document_id=? AND state IN ('blocked','done','failed')"
        args = [document]
        if region_id:
            query += ' AND region_id=?'; args.append(region_id)
        moved = sum(move_job(conn, row['id'], 'queued', mode=mode) for row in conn.execute(query, args).fetchall())
        # Jobs still waiting take the new mode too (not a state move).
        conn.execute("UPDATE evidence_regions SET mode=? WHERE id IN (SELECT region_id FROM evidence_jobs WHERE document_id=? AND state='queued')"
                     + (' AND id=?' if region_id else ''), (mode, document, *([region_id] if region_id else [])))
        return moved


# A job running longer than this was interrupted (a crash or restart): well past the provider's timeout.
JOB_STALE_SECONDS = 1800
# A charge is marked pending right before its request is sent, so one still reserved after this was never sent.
RESERVED_STALE_SECONDS = 600


def reconcile(now: float | None = None) -> None:
    """Gives interrupted work an end, by age, so it is safe with several replicas (a live job elsewhere is
    younger than the limit). An interrupted job may have been sent: it fails and is never resent by itself;
    its charge, already pending, stays counted. A charge never sent is released."""
    now = now or time.time()
    with db._immediate() as conn:
        for row in conn.execute("SELECT id FROM evidence_jobs WHERE state='running' AND updated < ?", (now - JOB_STALE_SECONDS,)).fetchall():
            move_job(conn, row['id'], 'failed', error='Processing was interrupted. Its charge, if it was sent, is kept. Retry to process it again.')
        conn.execute("UPDATE extraction_charges SET state='released' WHERE state='reserved' AND created < ?", (now - RESERVED_STALE_SECONDS,))


# How long a charge may stay uncertain before it is settled as billed.
UNRESOLVED_AFTER_SECONDS = 24 * 3600


def settle_unresolved(now: float | None = None) -> int:
    """Uncertain charges older than UNRESOLVED_AFTER_SECONDS are assumed
    billed at their reserved (maximum) amount: the conservative answer for a
    spending cap, so they stop being 'pending' without ever being counted as
    free. Document Intelligence reports pages, not a bill, so nothing better
    can be learned by waiting longer. Their jobs stay failed, never retried.
    Returns how many were settled."""
    cutoff = (now or time.time()) - UNRESOLVED_AFTER_SECONDS
    with db._immediate() as conn:
        return conn.execute("UPDATE extraction_charges SET state='reconciled', actual=reserved WHERE state='pending' AND created < ?",
                            (cutoff,)).rowcount
