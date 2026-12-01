from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, model_validator


class SourceChunk(BaseModel):
    region_id: str | None = None
    evidence_record_id: str | None = None
    provenance: Literal['native', 'ocr', 'generated'] = 'native'
    content_type: str = 'text'
    evidence_location: dict[str, Any] | None = None
    chunk_id: int | str | None = None
    source: str = "unknown"
    page: int | str | None = None
    score: float | None = None
    content: str
    # Which document this passage came from. Only a folder-wide answer can mix
    # documents, but it is always populated so a citation can be resolved to a
    # file without matching on filename.
    document_id: str | None = None

    # Stable identity for this citation, so the reader can anchor, scroll to
    # and save it without relying on its position in the list.
    citation_id: str | None = None

    # Where the passage sits inside the page's extracted text, as returned by
    # /documents/{id}/pages. Both None means the exact location could not be
    # resolved — the reader must say so rather than highlight the whole page.
    page_char_start: int | None = None
    page_char_end: int | None = None

    # The supporting text itself. Kept separate from `content` so that merging
    # overlapping passages can widen the quote without losing the raw chunk.
    quote: str | None = None

    # Which extraction produced these offsets. A saved annotation carrying an
    # older version must be relocated by quote rather than trusted blindly.
    extraction_version: str | None = None
    # Legacy persisted sources omit this field and used Python code points.
    offset_unit: Literal["codepoint", "utf16"] = "codepoint"
    evidence_role: Literal["cited", "legacy-context"] = "legacy-context"
    # Where the passage sits in the original file, for documents parsed
    # natively: {"format": "xlsx", "sheet_name", "sheet_index", "range",
    # "cells"} or {"format": "pptx", "slide_index", "shape_id", "row", "col"}.
    # None for everything else, which keeps page offsets only.
    anchor: dict[str, Any] | None = None


class IngestResponse(BaseModel):
    request_id: str
    document_id: str
    collection_name: str
    filename: str
    file_type: str
    pdfs: int | None = None
    pages: int = 0
    chunks: int = 0
    passed_chunks: int = 0
    # NOT dropped from the index — every non-empty chunk is indexed. This
    # counts chunks that scored below the quality threshold and therefore
    # carry a 0.7 ranking multiplier at retrieval (apply_quality_penalty).
    penalised_chunks: int = 0
    indexed_chunks: int = 0
    # Which parser tier produced the text, so a user can see when a paid
    # OCR fallback was reached instead of free local extraction.
    parser_used: str | None = None
    # The automatic category tag (APP/categorize); None when untagged.
    category: str | None = None
    subcategory: str | None = None
    category_label: str | None = None


class IngestJobStatus(BaseModel):
    """Status of an async ingest. `result` is the full IngestResponse
    payload once status is "succeeded", None before that."""
    job_id: str
    status: str
    filename: str
    result: dict | None = None
    error: str | None = None
    created_at: float
    updated_at: float


class PresenceSignal(BaseModel):
    """One workspace tab reporting where it stands (APP/accounts/presence.py). `tab` is
    made when the page loads, `browser` is kept by the browser; `seq` grows
    with every signal from the tab. `first` marks the start of a visit."""
    state: Literal["active", "idle", "hidden", "closed", "signed_out"]
    browser: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    tab: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{8,64}$")
    seq: int = Field(default=0, ge=0, le=2**53)
    first: bool = False
    timezone: str | None = Field(default=None, max_length=64)
    path: str | None = Field(default=None, max_length=200)


CONVERSATION_ID_PATTERN = r"^[A-Za-z0-9_-]{1,80}:[A-Za-z0-9_-]{1,80}$"   # "<space>:<desk>"


# What a person says they would pay for on the Plus interest form: the keys the server accepts, in the order the form shows them.
UPGRADE_CHOICES = {"documents": "More documents and pages", "questions": "Higher question limits",
                   "files": "Bigger files", "team": "A shared team workspace"}


class UpgradeFeedbackRequest(BaseModel):
    """The Plus interest form: what they found useful, what they would pay for, and whether to email them. One of the first two is
    required. `pay` keeps the order given and refuses an unknown or repeated choice."""
    model_config = ConfigDict(extra="forbid")
    submission_id: UUID
    feedback: StrictStr = Field(default="", max_length=1000)
    pay: list[Literal["documents", "questions", "files", "team"]] = Field(default_factory=list, max_length=4)
    notify: StrictBool = False

    @model_validator(mode="after")
    def something_was_said(self):
        if len(set(self.pay)) != len(self.pay):
            raise ValueError("Each choice can be picked once.")
        if "\0" in self.feedback:
            raise ValueError("The text has a character that is not allowed.")
        if not self.feedback.strip() and not self.pay:
            raise ValueError("Tell us at least one thing.")
        return self


class QueryRequest(BaseModel):
    document_id: str = Field(max_length=64)
    question: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=4, ge=1, le=20)
    # Folder-wide conversations ask across every ready document in a folder.
    # `document_id` stays the primary document — it anchors stored history and
    # the saved turn — while retrieval runs over this whole set.
    document_ids: list[Annotated[str, Field(max_length=64)]] = Field(default_factory=list, max_length=25)
    # Made by the browser once per question and sent again on a retry: the server answers and charges it once.
    client_question_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{8,64}$")
    # The conversation this question belongs to (the workspace's "<space>:<desk>"): its turn is saved there, and
    # the question is read in that conversation's context. The server is the only writer of chat history.
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)


class QueryResponse(BaseModel):
    request_id: str
    answer: str
    turn_id: str | None = None            # the chat turn the server saved this answer as
    sources: list[SourceChunk] = Field(default_factory=list)
    model: str
    collection_name: str


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #

class OAuthCallbackRequest(BaseModel):
    code: str = Field(min_length=1)
    trusted_browsers: list[str] = Field(default_factory=list, max_length=10)


class GoogleOAuthCallbackRequest(OAuthCallbackRequest):
    redirect_uri: str = Field(min_length=1)


# Every email address a request carries: at most 254 characters, the
# longest a real address can be. Bounds what each route stores or keys on.
EmailAddress = Annotated[str, Field(min_length=3, max_length=254)]
# A password as typed. Strength is checked in APP/accounts/access_control.
Password = Annotated[str, Field(min_length=1, max_length=128)]
# A random id the browser makes for one sign-up and sends with sign-up,
# verify and resend: a code only completes the sign-up of the browser that
# asked for it (APP/db.py hold_pending_signup). Only its hash is stored.
SignupId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{16,64}$")]


class SignupRequest(BaseModel):
    email: EmailAddress
    # Cloudflare Turnstile response, required when TURNSTILE_SECRET_KEY is set. No password yet: it is chosen
    # on the page the emailed link opens, once the inbox is proven.
    turnstile_token: str | None = Field(default=None, max_length=4096)


LinkToken = Annotated[str, Field(min_length=20, max_length=200)]


class EmailLinkRequest(BaseModel):
    token: LinkToken


class SignupCompleteRequest(BaseModel):
    token: LinkToken
    # Strength is checked in APP/access_control.password_problem, which gives a message the form can show;
    # this only bounds the size.
    password: Password


class SignupCompleteResponse(BaseModel):
    detail: str
    email: str            # the address the account was made for: the sign-in page can offer it


class LoginRequest(BaseModel):
    email: EmailAddress
    password: Password
    trusted_browser: str | None = Field(default=None, max_length=200)


class LoginCodeRequest(BaseModel):
    ticket: str = Field(min_length=10, max_length=2000)
    code: str = Field(pattern=r"^\d{6}$")
    trust_browser: bool = False
    browser_label: str | None = Field(default=None, max_length=120)


class LoginCodeResendRequest(BaseModel):
    ticket: str = Field(min_length=10, max_length=2000)


class RequestPasswordResetRequest(BaseModel):
    email: EmailAddress


class ResetPasswordRequest(BaseModel):
    email: EmailAddress
    token: str = Field(min_length=20, max_length=200)
    new_password: Password


class AuthTokenResponse(BaseModel):
    # None while a sign-in still needs its emailed code (code_required).
    access_token: str | None = None
    user_id: str
    email: str
    # approved | pending | declined: a pending or declined account is signed
    # in but only sees its own status.
    status: str = "approved"
    code_required: bool = False
    ticket: str | None = None          # carries the sign-in to /auth/login-code
    sent_to: str | None = None         # the masked address the code went to
    # Deprecated response field retained for wire compatibility. New servers
    # keep the credential only in the HttpOnly citely_trusted_browser cookie.
    trusted_browser: str | None = None
    # False until the user has agreed to the current PRIVACY_POLICY_VERSION —
    # the frontend uses this to gate the mandatory consent modal without a
    # separate round-trip right after signing in.
    privacy_policy_accepted: bool = False
    # The version this account accepted (None: none yet); the browser compares it with the text it shows.
    accepted_privacy_policy_version: str | None = None


class PrivacyPolicyAcceptanceRequest(BaseModel):
    version: str = Field(min_length=1, max_length=32)


class PrivacyPolicyAcceptanceResponse(BaseModel):
    detail: str
    privacy_policy_version: str


# --------------------------------------------------------------------------- #
# Documents / chat history
# --------------------------------------------------------------------------- #

class DocumentSummary(BaseModel):
    id: str
    filename: str
    ingested_at: str
    pages: int | None = None
    chunks: int | None = None
    indexed_chunks: int | None = None
    # A retained original exists (GET /documents/{id}/file). False for every
    # document ingested before originals were kept.
    has_original: bool = False
    # The original reproduces the stored extraction exactly, so existing
    # offsets and annotations describe it. None when there is no original.
    original_compatible: bool | None = None
    # The automatic category tag, e.g. category_label "Education › Maths".
    # None until the document has been tagged (or when it could not be).
    category: str | None = None
    subcategory: str | None = None
    category_label: str | None = None
    # todo, tagged, uncategorized (a classifier answered, nothing fits) or failed (outages used up the retries).
    category_state: str | None = None


class ChatTurnSummary(BaseModel):
    id: str
    client_question_id: str | None = None
    question: str
    answer: str
    sources: list[SourceChunk] = Field(default_factory=list)
    created_at: str


class DeleteDocumentResponse(BaseModel):
    document_id: str
    deleted: bool


DependencyStateName = Literal["starting", "unknown", "up", "down", "paused"]


class DependencyState(BaseModel):
    state: DependencyStateName
    # When the background probe last finished, and how long ago. Both None
    # while the first probe is still running ("starting").
    checked_at: str | None = None
    age_s: float | None = None


class HealthStatus(BaseModel):
    # Process liveness: "ok" whenever this process can answer at all. It no
    # longer reflects dependencies — `readiness` and /ready do.
    status: str
    service: str
    # Kept for existing consumers; mirror dependencies[...].state.
    qdrant: str
    openai: str
    collection_name: str | None = None
    ready: bool = False
    readiness: Literal["ready", "starting", "degraded"] = "starting"
    dependencies: dict[str, DependencyState] = Field(default_factory=dict)
    # The running image's content tag (content-<hash of the backend files>);
    # the same image serves dev and production, so this alone can't tell
    # deploys apart.
    version: str = "unknown"
    # The commit this deployment was made from, set by the deploy; the smoke
    # test waits for it to prove the new revision is the one answering.
    commit: str = "unknown"


# --------------------------------------------------------------------------- #
# Workspace state
# --------------------------------------------------------------------------- #

class StateRecord(BaseModel):
    """A stored workspace record. `revision` 0 means the key has never been
    written — the client treats that as an empty starting state, not an error."""

    value: Any = None
    revision: int = 0


class StateWriteRequest(BaseModel):
    value: Any = None
    # The revision the client last read. The write is rejected if the stored
    # row has moved on, so a stale tab cannot overwrite newer work.
    revision: int = Field(default=0, ge=0)


class StateWriteResult(BaseModel):
    revision: int
    updated: str


class DocumentPage(BaseModel):
    page: int
    text: str
    # Empty for documents ingested before page text was stored: their offsets
    # cannot be trusted, so citations against them must degrade honestly.
    extraction_version: str = ""


# --------------------------------------------------------------------------- #
# Annotations and notes
# --------------------------------------------------------------------------- #

class BoundingBox(BaseModel):
    page_number: int
    x: float
    y: float
    width: float
    height: float


class XlsxAnchor(BaseModel):
    """A highlight made in the spreadsheet viewer: cells, not characters."""
    model_config = ConfigDict(extra="forbid")
    format: Literal["xlsx"]
    sheet_name: str = Field(min_length=1, max_length=255)
    sheet_index: int = Field(ge=0, le=10_000)
    range: str = Field(pattern=r"^[A-Z]{1,3}[1-9][0-9]{0,6}(:[A-Z]{1,3}[1-9][0-9]{0,6})?$")


class PptxAnchor(BaseModel):
    """A highlight made on a slide: characters inside one shape or table cell."""
    model_config = ConfigDict(extra="forbid")
    format: Literal["pptx"]
    slide_index: int = Field(ge=0, le=10_000)
    shape_id: int = Field(ge=0)
    row: int | None = Field(default=None, ge=0)
    col: int | None = Field(default=None, ge=0)
    quote: str = Field(min_length=1, max_length=20_000)
    # Which occurrence of the quote inside that shape or cell (0 = first), or —
    # for a kept citation — where the quote starts in that shape's text.
    occurrence: int = Field(default=0, ge=0)
    offset: int | None = Field(default=None, ge=0)


class AnnotationCreate(BaseModel):
    document_id: str = Field(max_length=64)
    workspace_id: str = Field(default="", max_length=200)
    # "citation" is a kept answer passage; "manual-highlight" is a selection
    # the reader made themselves. Same anchoring, different provenance.
    kind: Literal["citation", "manual-highlight"]
    page_number: int = Field(ge=1)
    quote: str = Field(min_length=1, max_length=20_000)
    citation_id: str | None = Field(default=None, max_length=200)
    page_char_start: int | None = Field(default=None, ge=0)
    page_char_end: int | None = Field(default=None, ge=0)
    bounding_boxes: list[BoundingBox] | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=20_000)
    extraction_version: str = Field(default="", max_length=100)
    # Where the highlight sits in the original file, for viewers that address
    # their own units (spreadsheet cells). Optional; text highlights omit it.
    anchor: Annotated[XlsxAnchor | PptxAnchor, Field(discriminator="format")] | None = None


class AnnotationUpdate(BaseModel):
    note: str | None = Field(default=None, max_length=20_000)
    quote: str | None = Field(default=None, min_length=1, max_length=20_000)


class Annotation(BaseModel):
    id: str
    workspace_id: str
    conversation_id: str
    document_id: str
    kind: str
    citation_id: str | None = None
    page_number: int
    quote: str
    page_char_start: int | None = None
    page_char_end: int | None = None
    bounding_boxes: list[BoundingBox] | None = None
    note: str | None = None
    extraction_version: str = ""
    anchor: dict[str, Any] | None = None
    created_at: str
    updated_at: str


class NoteSaveRequest(BaseModel):
    content: str = Field(max_length=500_000)
    # The revision the client last read. A mismatch is a 409, never a silent
    # overwrite of someone else's edit.
    expected_revision: int = Field(default=0, ge=0)
    workspace_id: str = Field(default="", max_length=200)


class SheetCell(BaseModel):
    """One edited cell (#44). The value is the text the person typed: it is never evaluated."""
    model_config = ConfigDict(extra="forbid", strict=True)
    sheet: int = Field(ge=0, le=999)
    row: int = Field(ge=0, le=1_048_575)
    col: int = Field(ge=0, le=16_383)
    value: str = Field(max_length=32_767, pattern=r"^[^\x00]*$")


class SheetEditsSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_revision: int = Field(ge=0, le=2**62, strict=True)
    cells: list[SheetCell] = Field(max_length=5000)

    @model_validator(mode="after")
    def one_value_per_cell_and_a_size_limit(self):
        if len({(c.sheet, c.row, c.col) for c in self.cells}) != len(self.cells):
            raise ValueError("A cell appears twice.")
        if sum(len(c.value.encode()) for c in self.cells) > 512 * 1024:
            raise ValueError("These edits are too large to save.")
        return self


class Note(BaseModel):
    conversation_id: str
    workspace_id: str = ""
    revision: int
    content: str
    updated_at: str | None = None
    updated_by: str | None = None


class NoteRevisionSummary(BaseModel):
    revision: int
    content: str
    created_by: str | None = None
    created_at: str

