"""Expiring Redis references to authorized, grounded chat turns."""

import hashlib
import json
import os
import re
from uuid import UUID

from psycopg import Error as DatabaseError
from pydantic import BaseModel, ConfigDict, ValidationError
from redis import RedisError
import structlog

from APP import db
from APP.extraction import store as evidence_store
from APP.rag import cache as doc_cache
from APP.rag.vector_store import document_index_dir
from APP.schemas import QueryRequest, QueryResponse
from APP.security import sanitize_input

log = structlog.get_logger(__name__)
TTL_SECONDS = 24 * 60 * 60
MAX_REFERENCE_BYTES = 2048
_FOLLOWUP = re.compile(r"\b(it|its|they|them|their|that|those|these|former|latter)\b|^\s*(?:what|how) about\b", re.I)


def can_rewrite(question: str) -> bool:
    return bool(_FOLLOWUP.search(question))


def earlier_context(history: list, question: str) -> list:
    """Identical consecutive follow-ups still refer to the preceding exchange."""
    end = len(history)
    while end and sanitize_input(history[end - 1]["question"]).strip() == question.strip():
        end -= 1
    return history[:end]


def _key(owner: str, request: QueryRequest) -> str:
    workspace = db._ws(owner)
    documents = tuple(dict.fromkeys((request.document_id, *request.document_ids)))
    revisions = []
    for document in documents:
        revision = evidence_store.revision(workspace, document)
        index = document_index_dir(workspace, document) / (f"bm25.r{revision}.pkl" if revision else "bm25.pkl")
        try:
            stat = index.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except FileNotFoundError:
            stamp = None
        revisions.append((document, revision, stamp))
    question = sanitize_input(request.question).strip()
    context = []
    if can_rewrite(question):
        turns = earlier_context(db.context_turns(request.document_id, owner, request.conversation_id), question)
        context = [turn["id"] for turn in turns]
    model_settings = [os.getenv(name) for name in ("AZURE_OPENAI_MODEL", "OPENAI_CHAT_MODEL", "MAX_CONTEXT_TOKENS")]
    material = [workspace, owner, request.conversation_id, revisions, question, request.top_k, context, model_settings, request.mode]
    return "answer:v2:" + hashlib.sha256(json.dumps(material).encode()).hexdigest()


class _TurnReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn_id: UUID
    request_id: str
    model: str
    collection_name: str


class Repeat:
    """One cache lookup and, on a miss, an expiring single-writer lock."""

    def __init__(self, owner: str, request: QueryRequest, *, enabled: bool, timeout: int):
        self.owner = owner
        self.request = request
        self.client = doc_cache._get_redis() if enabled else None
        self.key = _key(owner, request) if self.client else ""
        self.documents = {request.document_id, *request.document_ids}
        self.lock = None
        self.busy = False
        self.answer = None
        if self.client is None:
            return
        try:
            self.answer = self._get()
            if self.answer is not None:
                return
            lock = self.client.lock(self.key + ":lock", timeout=timeout, blocking_timeout=12, thread_local=False)
            if not lock.acquire():
                self.answer = self._get()
                self.busy = self.answer is None
                return
            self.lock = lock
            self.answer = self._get()
            if self.answer is not None:
                self.close()
        except RedisError:
            log.warning("answer_cache_unavailable")
            self.close()
            self.client = None

    def _get(self) -> QueryResponse | None:
        raw = self.client.get(self.key)
        if not raw or len(raw) > MAX_REFERENCE_BYTES:
            return None
        try:
            ref = _TurnReference.model_validate_json(raw)
            row = db.get_repeat_chat_turn(str(ref.turn_id), self.owner, self.request.document_id, self.request.conversation_id)
            if row is None or sanitize_input(row["question"]).strip() != sanitize_input(self.request.question).strip():
                return None
            answer = QueryResponse(
                request_id=ref.request_id, turn_id=str(ref.turn_id), model=ref.model,
                collection_name=ref.collection_name, answer=row["answer"], sources=json.loads(row["sources_json"] or "[]"),
            )
        except DatabaseError:
            log.warning("answer_cache_turn_unavailable")
            return None
        except ValueError:
            log.warning("answer_cache_invalid_entry")
            return None
        return answer if self._grounded(answer) and self._still_current() else None

    def _grounded(self, answer: QueryResponse) -> bool:
        return bool(answer.sources) and all(source.document_id in self.documents for source in answer.sources)

    def _still_current(self) -> bool:
        try:
            return self.key == _key(self.owner, self.request)
        except (DatabaseError, OSError):
            log.warning("answer_cache_revision_unavailable")
            return False

    def save(self, answer: QueryResponse) -> None:
        if self.lock is None or not answer.turn_id or not self._grounded(answer) or not self._still_current():
            return
        try:
            ref = _TurnReference(
                turn_id=answer.turn_id, request_id=answer.request_id, model=answer.model,
                collection_name=answer.collection_name,
            )
        except ValidationError:
            log.warning("answer_cache_invalid_reference")
            return
        body = ref.model_dump_json().encode()
        if len(body) > MAX_REFERENCE_BYTES:
            return
        try:
            self.client.set(self.key, body, ex=TTL_SECONDS)
        except RedisError:
            log.warning("answer_cache_write_failed")

    def close(self) -> None:
        if self.lock is None:
            return
        try:
            self.lock.release()
        except RedisError:
            log.warning("answer_cache_release_failed")
        finally:
            self.lock = None
