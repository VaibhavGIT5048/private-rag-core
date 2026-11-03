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
from xml.etree import ElementTree

MAX_MEMBERS = int(os.getenv("OOXML_MAX_MEMBERS", "5000"))
# zipfile builds one object per entry from the directory's BYTES, ignoring the entry count in the end
# record, so the byte size is what is bounded, before zipfile sees the file. A real Office part's entry
# (name, flags, extra fields) is far under 1 KB.
MAX_DIRECTORY_BYTES = int(os.getenv("OOXML_MAX_DIRECTORY_BYTES", str(MAX_MEMBERS * 1024)))
MAX_EXPANDED_BYTES = int(os.getenv("OOXML_MAX_EXPANDED_BYTES", str(500 * 1024 * 1024)))
RATIO_CHECK_FROM_BYTES = 10 * 1024 * 1024        # small parts compress hugely and harmlessly (a blank sheet)
MAX_RATIO = 200
_BLOCK = 1024 * 1024                            # how much of a part is read at a time when scanning it
_OFFICE_SUFFIXES = (".docx", ".pptx", ".xlsx")
_ZIP_MAGIC = b"PK\x03\x04"
# An XML document type declaration (the way entities are defined), in every encoding an XML parser detects.
_MARKERS = tuple(
    text.encode(encoding)
    for text in ("<!DOCTYPE", "<!ENTITY")
    for encoding in ("ascii", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be")
)
_MARKER_LONGEST = max(map(len, _MARKERS))


class UnsafeDocument(ValueError):
    """Refused before parsing; the message is shown to the person who uploaded it."""


def _directory_bytes(raw: bytes) -> int | None:
    """The size of the central directory as zipfile will read it: from the end record, or its zip64
    form when that one says so. None when there is no end record (zipfile will refuse the file itself)."""
    window = raw[-(65535 + 22):]
    end = window.rfind(b"PK\x05\x06")
    if end < 0 or len(window) < end + 22:
        return None
    size = struct.unpack_from("<I", window, end + 12)[0]
    entries = struct.unpack_from("<H", window, end + 10)[0]
    if size == 0xFFFFFFFF or entries == 0xFFFF:
        position = len(raw) - len(window) + end
        locator = raw[max(position - 20, 0):position]
        if locator[:4] == b"PK\x06\x07":
            record_at = struct.unpack_from("<Q", locator, 8)[0]
            record = raw[record_at:record_at + 56]
            if record[:4] == b"PK\x06\x06" and len(record) >= 56:
                size = struct.unpack_from("<Q", record, 40)[0]
    return size


def _declares_entities(part) -> bool:
    """Whether the part holds a DOCTYPE or ENTITY declaration anywhere, read in blocks (a marker
    split across two blocks is still found)."""
    carry = b""
    while block := part.read(_BLOCK):
        data = carry + block
        if any(marker in data for marker in _MARKERS):
            return True
        carry = data[-(_MARKER_LONGEST - 1):]
    return False


_XML_TYPES = ("application/xml", "text/xml")


def _is_xml_type(content_type: str) -> bool:
    return content_type.endswith("+xml") or content_type in _XML_TYPES


def _xml_part_names(archive: zipfile.ZipFile) -> set[str]:
    """The parts a parser will read as XML: by name (.xml, .rels, the OPC convention) and by what
    the file's own content-types list says, so a part cannot hide under another name."""
    names = {m.filename for m in archive.infolist() if m.filename.lower().endswith((".xml", ".rels"))}
    if "[Content_Types].xml" not in names:
        return names
    with archive.open("[Content_Types].xml") as part:
        listing = part.read(_BLOCK)                 # a real one is a few KB; scanned below like any other XML part
    if any(marker in listing for marker in _MARKERS):
        raise UnsafeDocument("This file contains an XML declaration that Office documents never use.")
    try:
        root = ElementTree.fromstring(listing)
    except ElementTree.ParseError:
        return names                                # its parser will refuse it too
    xml_extensions = {e.get("Extension", "").lower() for e in root if e.tag.endswith("Default") and _is_xml_type(e.get("ContentType", ""))}
    for e in root:
        if e.tag.endswith("Override") and _is_xml_type(e.get("ContentType", "")):
            names.add(e.get("PartName", "").lstrip("/"))
    names |= {m.filename for m in archive.infolist() if m.filename.rsplit(".", 1)[-1].lower() in xml_extensions}
    return names


def preflight(raw: bytes, filename: str) -> None:
    """Raises UnsafeDocument for an archive that should not be opened. Anything that is
    not a zip and not named like an Office file is left to its own parser."""
    if not filename.lower().endswith(_OFFICE_SUFFIXES) and not raw.startswith(_ZIP_MAGIC):
        return
    directory = _directory_bytes(raw)
    if directory is not None and directory > MAX_DIRECTORY_BYTES:
        raise UnsafeDocument("This file has too many parts to be a normal document.")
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
        # Every part a parser reads as XML. Not every part: real files carry binary parts that hold
        # a DOCTYPE legitimately (a PowerPoint's printer settings embed an Apple plist) and are never parsed.
        # The reads stop at the first declaration, and the total was bounded above.
        xml_names = _xml_part_names(archive)
        for member in members:
            if member.file_size and member.filename in xml_names:
                with archive.open(member) as part:
                    if _declares_entities(part):
                        raise UnsafeDocument("This file contains an XML declaration that Office documents never use.")
