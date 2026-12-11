"""Files embedded in an uploaded PDF (Epic 04 T4.1.6.1; owner's decision, 2026-12-01: read at upload, every kind, paid OCR charged
like the pages of any upload). Runs inside the parse child (APP/parsers/isolation.py), on an untrusted person's bytes: names are
reduced to a plain file name, at most MAX_ATTACHMENTS are opened, each at most MAX_ATTACHMENT_BYTES, and an attachment's own
attachments are never opened. Anything not read is reported with its reason, never dropped in silence."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

MAX_ATTACHMENTS = 20
MAX_LISTED = 100                       # files named in the result, read or not
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
MAX_NAME = 120


@dataclass
class Attachment:
    name: str
    data: bytes | None          # None when it is not read (status says why)
    status: str                 # ok, too_many, too_large, unsupported


def _plain(name: str, index: int) -> str:
    base = PurePosixPath(str(name).replace("\\", "/")).name
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip()
    return base[:MAX_NAME] or f"attachment-{index + 1}"


def pages(raw: bytes) -> int:
    """How many pages the readable attachments add (run in the parse child: APP/accounts/usage.py page_count). An attached PDF
    counts its own pages only (its attachments are never opened); any other file counts as its format says, else one."""
    from pypdf import PdfReader
    from APP.accounts.usage import page_count

    total = 0
    for item in embedded(raw):
        if item.status != "ok":
            continue
        try:
            total += len(PdfReader(io.BytesIO(item.data)).pages) if item.name.lower().endswith(".pdf") else (page_count(item.data, item.name) or 1)
        except Exception:  # noqa: BLE001 — a file that cannot be opened adds no page; its parse reports it as not read
            continue
    return total


def embedded(raw: bytes) -> list[Attachment]:
    """The files embedded in a PDF, in the order the PDF lists them. A PDF that cannot be opened has none.

    Unpacking a file means decompressing an untrusted stream, so only a file that will be read is unpacked: one of a kind that can
    be read, within the first MAX_ATTACHMENTS of those, and not declaring itself too large (the real size is checked as well)."""
    from pypdf import PdfReader
    from APP.parsers.router import SUPPORTED_EXTENSIONS

    out: list[Attachment] = []
    taken = 0
    try:
        for entry in PdfReader(io.BytesIO(raw)).attachment_list:
            if len(out) >= MAX_LISTED:
                break
            plain = _plain(entry.name or entry.alternative_name, len(out))
            if PurePosixPath(plain).suffix.lower() not in SUPPORTED_EXTENSIONS:
                out.append(Attachment(plain, None, "unsupported"))
            elif taken >= MAX_ATTACHMENTS:
                out.append(Attachment(plain, None, "too_many"))
            elif isinstance(entry.size, int) and entry.size > MAX_ATTACHMENT_BYTES:
                out.append(Attachment(plain, None, "too_large"))
            else:
                taken += 1                     # counted before unpacking: a file found too large still used one of the places
                try:
                    data = bytes(entry.content)
                except Exception:  # noqa: BLE001 — one broken stream must not cost the others
                    out.append(Attachment(plain, None, "unreadable"))
                    continue
                out.append(Attachment(plain, None, "too_large") if len(data) > MAX_ATTACHMENT_BYTES else Attachment(plain, data, "ok"))
    except Exception:  # noqa: BLE001 — the main parse reports an unreadable PDF; whatever was listed before it failed is kept
        pass
    return out
