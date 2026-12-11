"""What the parse child runs for an upload (APP/parsers/isolation.py): the parser choice that
used to sit inside RAGService, as a module-level function the child can import."""

from __future__ import annotations

import io
import os
from pathlib import Path

from langchain_core.documents import Document

from APP.extraction.worker import enabled as enrichment_enabled
from APP.ops import paid as paid_work
from APP.parsers import parse_document


def load(filename: str, raw_bytes: bytes) -> tuple[list[Document], str]:
    """Extracts text via the parser router, returning the documents and which parser produced them. A PDF's embedded files
    (APP/parsers/attachments.py) follow its own pages: see _with_attachments."""
    documents, parser = _load_one(filename, raw_bytes)
    if Path(filename).suffix.lower() == ".pdf":
        documents = _with_attachments(raw_bytes, documents)
    return documents, parser


def _with_attachments(raw_bytes: bytes, documents: list[Document]) -> list[Document]:
    """Each readable attachment's pages, numbered after the PDF's own pages, each saying which attachment and which of its pages
    it is. Its parse escalates like any upload's (paid OCR included, behind the same gate and record). One that cannot be read is
    listed on the first document as `attachments_unread` (name, reason); ingest takes that list off before anything is indexed."""
    from pypdf import PdfReader
    from APP.parsers import attachments

    found = attachments.embedded(raw_bytes)
    if not found:
        return documents
    next_page = len(PdfReader(io.BytesIO(raw_bytes)).pages) + 1
    added, unread = [], []
    for item in found:
        if item.status != "ok":
            unread.append({"name": item.name, "reason": item.status})
            continue
        try:
            pieces, _ = _load_one(item.name, item.data)      # never _with_attachments: an attachment's own attachments stay closed
        except ValueError as exc:
            _refuse_if_paid_reading_was_refused(exc)
            pieces = []
        except Exception:  # noqa: BLE001 — a broken attachment must not cost the document; it is listed as not read
            unread.append({"name": item.name, "reason": "unreadable"})
            continue
        pieces = [p for p in pieces if p.page_content.strip()]
        if not pieces:
            unread.append({"name": item.name, "reason": "no_text"})
            continue
        own = lambda p: int(p.metadata.get("page", 1) or 1)
        total = max(own(p) for p in pieces)
        for piece in pieces:
            number = own(piece)
            piece.metadata.update(page=next_page + number - 1, attachment=item.name, attachment_page=number, attachment_pages=total)
            added.append(piece)
        next_page += total
    documents = documents + added
    if unread and documents:
        documents[0].metadata["attachments_unread"] = unread
    return documents


def _refuse_if_paid_reading_was_refused(failure: Exception) -> None:
    """A paid read refused (a kill switch or the budget pause) is the same for an attachment as for an upload (owner, 2026-12-01):
    the upload fails with that reason, never goes on with the attachment quietly left out."""
    refused = os.environ.get(paid_work.CHILD_OCR_REFUSED) or paid_work.ocr_refusal()
    if refused and refused in str(failure):
        raise ValueError(refused) from failure


def _load_one(filename: str, raw_bytes: bytes) -> tuple[list[Document], str]:
    if enrichment_enabled():
        from APP.parsers.adapters import LocalPdfParser
        from APP.parsers.docx_native import LocalDocxParser
        from APP.parsers.pptx_native import LocalPptxParser
        from APP.parsers.xlsx_native import LocalXlsxParser
        suffix = Path(filename).suffix.lower()
        parser = {".pptx": LocalPptxParser, ".xlsx": LocalXlsxParser, ".docx": LocalDocxParser, ".pdf": LocalPdfParser}.get(suffix)
        if parser:
            instance = parser()
            return instance.parse(raw_bytes, filename), instance.name
        if suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff"):
            return [], "visual-inventory"
    result = parse_document(raw_bytes, filename)
    return result.documents, result.parser
