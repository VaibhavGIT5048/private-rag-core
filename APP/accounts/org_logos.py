"""An organization's uploaded logo: checked by its bytes, re-encoded, stored per organization, removed when replaced or purged.

Nothing the owner sends is stored as it came. The bytes must be a PNG, JPEG or WebP by their content (never SVG, never trusting the header the
browser sent), small in bytes and in pixels before anything is decoded; the picture is then redrawn onto a new image (so metadata and trailing
data cannot survive), shrunk, and saved as a PNG. The file name carries a random version, so a new logo is a new address.
"""
from __future__ import annotations

import io
import os
import re
import secrets
import time
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from APP import db

MAX_BYTES = 1024 * 1024
MAX_SIDE = 256                    # stored size: the biggest the interface draws it is about 120 px, so this covers dense screens
MAX_DIM = 4096
MAX_PIXELS = 16_000_000           # checked from the header, before decoding: a small file can expand to a huge picture
ALLOWED_FORMATS = {"PNG", "JPEG", "WEBP"}
ALLOWED_TYPES = {"image/png", "image/jpeg", "image/webp"}
STRAY_AFTER = 600                 # a file this old that no organization points to is a leftover
_NAME = re.compile(r"^([A-Za-z0-9_-]{1,64})\.([0-9a-f]{16})\.png$")


class LogoError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def directory() -> Path:
    return Path(os.getenv("CITELY_ORG_LOGO_DIR", "data/org-logos"))


def path_for(org_id: str, version: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", org_id) or not re.fullmatch(r"[0-9a-f]{16}", version):
        raise LogoError(404, "Not found")
    return directory() / f"{org_id}.{version}.png"


def process(data: bytes) -> bytes:
    """The PNG to store, or LogoError."""
    if not data:
        raise LogoError(422, "Choose an image.")
    if len(data) > MAX_BYTES:
        raise LogoError(413, "The logo can be up to 1 MB.")
    try:
        picture = Image.open(io.BytesIO(data))
        if picture.format not in ALLOWED_FORMATS:
            raise LogoError(415, "Use a PNG, JPEG or WebP image.")
        width, height = picture.size
        if max(width, height) > MAX_DIM or width * height > MAX_PIXELS:
            raise LogoError(413, "That picture is too large.")
        picture.load()                                              # decodes fully: a truncated or corrupt file fails here
        clean = Image.new("RGBA", picture.size)
        clean.paste(picture.convert("RGBA"))                        # a new image: no metadata, no trailing bytes
    except LogoError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise LogoError(422, "That is not a usable image.") from None
    clean.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    clean.save(out, "PNG", optimize=True)
    return out.getvalue()


def store(org_id: str, png: bytes) -> str:
    """Writes the file under a new random version and returns it. Atomic: a reader never sees half a file."""
    version = secrets.token_hex(8)
    final = path_for(org_id, version)
    final.parent.mkdir(parents=True, exist_ok=True)
    temporary = final.with_suffix(".part")
    temporary.write_bytes(png)
    os.replace(temporary, final)
    return version


def remove(org_id: str, keep: str | None = None) -> None:
    """Deletes this organization's logo files, except the version to keep. Idempotent."""
    if not directory().exists():
        return
    for file in directory().glob(f"{org_id}.*.png"):
        match = _NAME.match(file.name)
        if match and match.group(1) == org_id and match.group(2) != keep:
            file.unlink(missing_ok=True)


def maintain() -> None:
    """The once-a-minute sweep: a file no organization points to, and older than ten minutes, is a leftover (a purged organization, a
    deleted account, an upload that never reached the database). Found by age, never by a sweep of everything at startup."""
    if not directory().exists():
        return
    current = db.org_logo_versions()
    now = time.time()
    for file in directory().iterdir():
        match = _NAME.match(file.name)
        if file.suffix == ".part":
            stale = now - file.stat().st_mtime > STRAY_AFTER
        else:
            stale = bool(match) and current.get(match.group(1)) != match.group(2) and now - file.stat().st_mtime > STRAY_AFTER
        if stale:
            file.unlink(missing_ok=True)
