"""Shared answers use the existing ledger and the authorized organization evidence."""
from __future__ import annotations

import hashlib
import json
import os
import re
from functools import partial

import redis
import structlog

from APP import db, org_live
from fastapi import HTTPException

from APP.accounts import authz, usage
from APP.ai import gateway
from APP.analysis import router as analysis_router
from APP.extraction import store as evidence_store
from APP.rag.vector_store import document_index_dir
from APP.schemas import QueryRequest
from APP.security import sanitize_input

log = structlog.get_logger(__name__)
REPLY_MAX_CHARS = 262144            # the column's limit for an answer (APP/db.py, org_messages)
TOO_LONG = "\n\n_The rest of this answer is too long for the chat. Ask about fewer pages, or about one vendor or month._"
_TAG = re.compile(r"(?<![\w@])@(?ai:citely)(?![\w@])")


def question_text(body: str) -> str | None:
    """Find an exact tag in ordinary chat text, skipping quotes and code."""
    text = []
    in_fence = False
    mentioned = False
    for line in body.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence or stripped.startswith(">"):
            continue
        parts = line.split("`")
        for index in range(0, len(parts), 2):
            parts[index], matches = _TAG.subn("", parts[index])
            mentioned = mentioned or matches > 0
        text.append("`".join(parts))
    return "\n".join(text).strip() if mentioned else None


def evidence_key(org_id: str, doc_id: str, question: str, top_k: int) -> str:
    revision = evidence_store.revision(org_id, doc_id)
    index = document_index_dir(org_id, doc_id) / (f"bm25.r{revision}.pkl" if revision else "bm25.pkl")
    try:
        stamp = index.stat()
        file_stamp = (stamp.st_size, stamp.st_mtime_ns)
    except FileNotFoundError:
        file_stamp = None
    normalized = " ".join(sanitize_input(question).casefold().split())
    models = [os.getenv(name) for name in ("AZURE_OPENAI_MODEL", "OPENAI_CHAT_MODEL", "MAX_CONTEXT_TOKENS")]
    return hashlib.sha256(json.dumps([org_id, doc_id, revision, file_stamp, normalized, top_k, models]).encode()).hexdigest()


def follow_up_context(org_id: str, doc_id: str, actor: str, message_id: str, mode: str) -> list[dict]:
    """The asker's own earlier questions in this file's chat, shaped as the follow-up resolver reads a person's turns (a question and
    how it was answered). Whether one was a calculation is decided from its words, as the router decides it for a new question."""
    asked = (question_text(body) for body in db.org_earlier_questions(org_id, doc_id, actor, message_id))
    return [{"question": q, "strategy": "whole_document" if analysis_router.strategy(q, mode) == "whole_document" else "passages"}
            for q in asked if q]


def respond(request, org_id: str, doc_id: str, user, message_id: str, *, retry: bool = False) -> dict | None:
    from APP.main import QUESTION_RESERVATION_SECONDS, _answer_metered, _open_question, _refusal_parts, get_service, whole_run_points

    actor = user["id"]
    if not authz.authorize(actor, "chat_post", tenant_id=org_id, only_kind="org").allowed:
        if retry:
            raise db.OrgError("not_found", "Not found")
        return None
    try:
        lock = org_live.redis_client().lock(f"orgws:answer:{org_id}:{message_id}",
                                          timeout=QUESTION_RESERVATION_SECONDS, blocking=False)
        if not lock.acquire():
            return None
    except redis.RedisError:
        log.warning("org_answer_lock_unavailable")
        return None

    def save(body: str, sources: list | None = None, key: str | None = None, cached: bool = False, error: str | None = None):
        if len(body) > REPLY_MAX_CHARS:     # a calculation over many records can be longer than the column holds
            body = body[:REPLY_MAX_CHARS - len(TOO_LONG)].rstrip() + TOO_LONG
        reply = db.org_save_reply(org_id, doc_id, actor, message_id, body, sources or [], key, cached, error)
        org_live.publish_message(org_id, doc_id, reply)
        return reply

    try:
        with db.as_tenant(org_id, actor):
            parent = db.org_question(org_id, doc_id, actor, message_id)
            if parent["answer_id"] and not parent["error_code"]:
                return None
            question = question_text(parent["body"])
            if question is None:
                if retry:
                    raise db.OrgError("not_found", "Not found")
                return None
            if not question:
                return save("What would you like to ask about this document?", error="question_empty")
            if db.get_document(doc_id, actor) is None:
                raise db.OrgError("not_found", "Not found")
            payload = QueryRequest(document_id=doc_id, question=question)
            # The same decision personal chat makes: a calculation reads every page, is sized and priced as a run, and is never
            # answered from (or kept in) the repeat cache. A follow-up carries the asker's own last calculation.
            routed = analysis_router.routed(question, lambda: follow_up_context(org_id, doc_id, actor, message_id, payload.mode))
            whole = analysis_router.strategy(routed, payload.mode) == "whole_document"
            key = evidence_key(org_id, doc_id, question, payload.top_k)
            cached = None if whole else db.org_cached_reply(org_id, doc_id, actor, key)
            if cached and evidence_key(org_id, doc_id, question, payload.top_k) == key:
                return save(cached["body"], cached["sources"], cached=True)
            request_key = f"org-question:{message_id}"
            if db.ledger_attempts(org_id, request_key) >= 3:
                return save("This answer has reached its retry limit.", error="retry_limit")
            try:
                service = get_service(request)
                try:
                    run = whole_run_points(service, actor, [doc_id], routed, payload.mode, org_id, usage.is_limited(user))
                except HTTPException as refused:
                    if refused.status_code == 404:
                        raise db.OrgError("not_found", "Not found") from None
                    return save(refused.detail, error="run_too_large")
                manager, call = _open_question(org_id, actor, request_key, (doc_id,), usage.is_limited(user), run)
                response = _answer_metered(manager, call, partial(service.answer, shared=True, routed=routed), actor, payload, whole_run=run)
            except gateway.Refused as error:
                detail = "One answer at a time." if error.key == "concurrent" else _refusal_parts(error, org_id)[1]["detail"]
                return save(detail, error=error.key)
            except Exception:
                log.warning("org_answer_failed")
                return save("Citely couldn't answer this question. Try again.", error="answer_failed")
            sources = [source.model_dump(mode="json") for source in response.sources if source.document_id == doc_id]
            grounded = not whole and sources and evidence_key(org_id, doc_id, question, payload.top_k) == key
            return save(response.answer, sources, key if grounded else None)
    except db.OrgError:
        if retry:
            raise
        return None
    finally:
        try:
            lock.release()
        except redis.RedisError:
            log.warning("org_answer_lock_release_failed")
