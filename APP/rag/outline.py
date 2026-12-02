"""A document's structure (Epic 04 T4.1.6.1): its sections, tables and attached files, in page order, found from the page text
stored at ingest. Worked out on every read and never stored, so a document uploaded before this has one too and nothing can go
stale. Headings use the same rules as section-aware chunking (APP/rag/structure_chunking.py): running headers are not sections,
and heading lines that follow one another are one wrapped title."""
from __future__ import annotations

import re

from langchain_core.documents import Document

from APP.analysis.engine import _CURRENCY
from APP.rag.structure_chunking import MAX_MERGED_HEADING_LINES, MD_HEADING, _detect_boilerplate, _is_heading

_SECTION_NUMBER = re.compile(r"^(?:\d+\.(?:\d+\.?)*|\d+\)|[IVXLC]+[.)])\s+\S")
MAX_ENTRIES = 200
MAX_TITLE = 120
_CELLS = re.compile(r"\t|\s*\|\s*|\s{2,}")
_TABLE_ROWS = 3                   # this many lines in a row with 3 or more cells each make a table


def _heading(line: str, boilerplate: set) -> tuple[bool, str | None]:
    """Chunking's heading test, keeping only its clear signals (a markdown heading, a numbered heading, ALL CAPS). Title Case alone
    is not enough for an outline: "Invoice LMT-001" or "Vendor: Lucerne" would split one invoice into sections."""
    found, text = _is_heading(line, boilerplate)
    if not found:
        return False, None
    stripped = line.strip()
    if MD_HEADING.match(stripped):
        return True, text
    letters = [c for c in stripped if c.isalpha()]
    # On real scans, "23 Example Business Avenue" and "TOTAL AMOUNT DUE INR 78,891.22" passed the chunking test. A numbered
    # heading needs a section number ("1.", "2.3", "IV)"), and a line that holds an amount, or mostly digits, is never one.
    if _CURRENCY.search(stripped) and any(c.isdigit() for c in stripped) or sum(c.isdigit() for c in stripped) >= len(letters):
        return False, None
    return (True, text) if _SECTION_NUMBER.match(stripped) or all(c.isupper() for c in letters) else (False, None)


def _is_row(line: str) -> bool:
    return len([c for c in _CELLS.split(line.strip()) if c]) >= 3


def outline(pages: list[dict]) -> list[dict]:
    """[{title, page, kind}], kind one of heading, table, attachment. `pages` as served: {page, text, attachment?}."""
    own = [p for p in pages if not p.get("attachment")]
    boilerplate = _detect_boilerplate([Document(page_content=p["text"], metadata={"page": p["page"]}) for p in own])
    found: list[dict] = []
    for page in sorted(pages, key=lambda p: int(p["page"])):
        if len(found) >= MAX_ENTRIES:
            break
        attached = page.get("attachment")
        if attached:
            if attached.get("page") == 1:
                found.append({"title": str(attached["name"])[:MAX_TITLE], "page": int(page["page"]), "kind": "attachment"})
            continue
        title, lines, rows, table_seen = None, 0, 0, False
        for line in page["text"].splitlines():
            row = _is_row(line)
            heading, text = (False, None) if row else _heading(line, boilerplate)      # a table's row is never a heading
            if heading and (title is None or lines >= MAX_MERGED_HEADING_LINES):
                found.append({"title": text[:MAX_TITLE], "page": int(page["page"]), "kind": "heading"})
                title, lines = found[-1], 1
            elif heading:
                title["title"] = f"{title['title']} {text}"[:MAX_TITLE]         # a title wrapped over lines
                lines += 1
            elif line.strip():
                title, lines = None, 0
            rows = rows + 1 if row else 0
            if rows == _TABLE_ROWS and not table_seen:
                found.append({"title": "Table", "page": int(page["page"]), "kind": "table"})
                table_seen = True
            if len(found) >= MAX_ENTRIES:
                break
    return found[:MAX_ENTRIES]


def section_of(found: list[dict], page: int) -> str | None:
    """The section a page belongs to: the last heading or attached file that starts at or before it (a table is not a section)."""
    current = None
    for entry in found:
        if entry["page"] > page:
            break
        if entry["kind"] != "table":
            current = entry["title"]
    return current
