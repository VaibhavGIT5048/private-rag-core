"""The background half of an organization's life (Story A): the purge of deleted organizations.

The moves themselves are in APP/db.py (docs/EPIC3-ORG-STORY-A-DESIGN.md): an organization is closed first (access ends on the next
request), and an hour later this job removes its files, vectors and rows, one organization at a time, resumably: a failure leaves
the organization closed and the next minute's tick tries again. It is found by age, never by a sweep at startup."""
from __future__ import annotations

import logging

from APP import db
from APP.ops import metrics

log = logging.getLogger("citely.orgs")
REMOVER = None          # set at startup: callable(document_id, tenant_id) removing a document's vectors, files and caches (idempotent)


def purge_due() -> int:
    """Purges the closed organizations whose hour has passed. Returns how many were purged. A failure is logged at error level and
    counted, and that organization is tried again next time."""
    if REMOVER is None:
        return 0
    purged = 0
    for org_id in db.orgs_due_for_purge():
        try:
            purged += bool(db.purge_org(org_id, lambda document_id, org=org_id: REMOVER(document_id, org)))
        except Exception:  # noqa: BLE001 — logged and counted; the organization stays closed and the next tick resumes it
            log.error("organization purge failed (org=%s)", org_id, exc_info=True)
            metrics.incr("safety.evaluate_failed", where="org_purge")
    return purged


def purge_owned(user_id: str, service, *, actor: str) -> int:
    """Used before an account that owns an organization is deleted."""
    from APP.accounts import org_exports

    return db.purge_owned_orgs(user_id, lambda document_id: service.purge_document_artifacts(document_id, _tenant_of(document_id)),
                               actor=actor, before_purge=org_exports.cancel_for_account)


def _tenant_of(document_id: str) -> str:
    return db.resource_tenant("document", document_id) or ""
