"""Word positions from an OCR reply, for the document viewer (#21, #30, #32): with them a citation can be placed on a scanned
page and a passage selected there. They are a convenience on top of a paid read that has already happened, so nothing here
ever raises: a page whose words cannot be used simply has none."""
from __future__ import annotations

import math

MAX_WORDS_PER_PAGE = 5000
# How far ahead of the last placed word the next one may be found. Without a limit, one word that also occurs far down the
# page would jump there and leave everything between unplaceable.
_LOOK_AHEAD = 400


def from_azure_page(page) -> list[dict]:
    """[{text, box: [x, y, width, height]}] with the box as fractions of the page, in Azure's reading order."""
    try:
        width, height = float(page.width), float(page.height)
        if not (width > 0 and height > 0):
            return []
        words = list(page.words or [])[:MAX_WORDS_PER_PAGE]
    except (AttributeError, TypeError, ValueError):
        return []
    found = []
    for word in words:
        try:
            text, points = str(word.content or ""), [float(v) for v in word.polygon]
            if not text or len(points) < 8 or len(points) % 2 or not all(math.isfinite(v) for v in points):
                continue
            xs = [min(1.0, max(0.0, v / width)) for v in points[0::2]]
            ys = [min(1.0, max(0.0, v / height)) for v in points[1::2]]
        except (AttributeError, TypeError, ValueError):
            continue
        box = [round(min(xs), 5), round(min(ys), 5), round(max(xs) - min(xs), 5), round(max(ys) - min(ys), 5)]
        if box[2] > 0 and box[3] > 0:
            found.append({"text": text, "box": box})
    return found


def place(page_text: str, words: list[dict]) -> list[dict]:
    """Adds each word's character span in the stored page text, matching in order. A word that is not found just ahead is left out."""
    placed, cursor = [], 0
    for word in words:
        start = page_text.find(word["text"], cursor, cursor + _LOOK_AHEAD + len(word["text"]))
        if start < 0:
            continue
        cursor = start + len(word["text"])
        placed.append({"text": word["text"], "box": word["box"], "start": start, "end": cursor})
    return placed
