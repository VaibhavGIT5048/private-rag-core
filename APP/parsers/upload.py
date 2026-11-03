"""What the parse child runs for an upload (APP/parsers/isolation.py): the parser choice that
used to sit inside RAGService, as a module-level function the child can import."""

from __future__ import annotations

from pathlib import Path

from langchain_core.documents import Document

from APP.extraction.worker import enabled as enrichment_enabled
from APP.parsers import parse_document


def load(filename: str, raw_bytes: bytes) -> tuple[list[Document], str]:
    """Extracts text via the parser router, returning the documents and which parser produced them."""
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
