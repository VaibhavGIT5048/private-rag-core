"""A cheap look at an Office file's zip structure, before any parser opens it.

.docx, .pptx and .xlsx are zip archives, and a few kilobytes can declare
gigabytes of XML. This reads only the archive's table of contents (and the
first bytes of each XML part), so it costs almost nothing and expands nothing:

- the entry count is read from the end-of-archive record before the zip is
  parsed at all, so a million-entry directory is never loaded;
- too many parts, too much declared content, or an extreme compression ratio
  is refused;
- an XML part with a DTD or entity declaration is refused (the "billion
  laughs" expansion). Office files never contain one.

What gets past this still runs in the memory-capped child process
(APP/parsers/isolation.py).
"""

from __future__ import annotations

import io
import os
import struct
import zipfile

MAX_MEMBERS = int(os.getenv("OOXML_MAX_MEMBERS", "5000"))
MAX_EXPANDED_BYTES = int(os.getenv("OOXML_MAX_EXPANDED_BYTES", str(500 * 1024 * 1024)))
RATIO_CHECK_FROM_BYTES = 10 * 1024 * 1024        # small parts compress hugely and harmlessly (a blank sheet)
MAX_RATIO = 200
_XML_HEAD_BYTES = 16 * 1024                     # a DTD must come before the root element, so near the start
_OFFICE_SUFFIXES = (".docx", ".pptx", ".xlsx")
_ZIP_MAGIC = b"PK\x03\x04"


class UnsafeDocument(ValueError):
    """Refused before parsing; the message is shown to the person who uploaded it."""


def _declared_entries(raw: bytes) -> int | None:
    """The entry count in the end-of-archive record (and its zip64 form), or None when there is none."""
    tail = raw[-(65535 + 22 + 20 + 56):]
    end = tail.rfind(b"PK\x05\x06")
    if end < 0 or len(tail) < end + 22:
        return None
    entries = struct.unpack_from("<H", tail, end + 10)[0]
    if entries == 0xFFFF:
        big = tail.rfind(b"PK\x06\x06", 0, end)
        if big >= 0 and len(tail) >= big + 40:
            entries = struct.unpack_from("<Q", tail, big + 32)[0]
    return entries


def preflight(raw: bytes, filename: str) -> None:
    """Raises UnsafeDocument for an archive that should not be opened. Anything that is
    not a zip and not named like an Office file is left to its own parser."""
    if not filename.lower().endswith(_OFFICE_SUFFIXES) and not raw.startswith(_ZIP_MAGIC):
        return
    entries = _declared_entries(raw)
    if entries is not None and entries > MAX_MEMBERS:
        raise UnsafeDocument(f"This file has too many parts ({entries:,}) to be a normal document.")
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        return                   # not an archive, so nothing to expand: its parser reports it as unreadable
    with archive:
        members = archive.infolist()
        if len(members) > MAX_MEMBERS:
            raise UnsafeDocument(f"This file has too many parts ({len(members):,}) to be a normal document.")
        total = sum(m.file_size for m in members)
        if total > MAX_EXPANDED_BYTES:
            raise UnsafeDocument(f"This file expands to {total // (1024 * 1024):,} MB of content, which is more than can be read safely.")
        for member in members:
            if member.file_size > RATIO_CHECK_FROM_BYTES and member.file_size > MAX_RATIO * max(member.compress_size, 1):
                raise UnsafeDocument("This file is compressed in a way normal documents are not.")
        for member in members:
            if member.filename.lower().endswith((".xml", ".rels")):
                with archive.open(member) as part:
                    head = part.read(_XML_HEAD_BYTES)
                if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
                    raise UnsafeDocument("This file contains an XML declaration that Office documents never use.")
