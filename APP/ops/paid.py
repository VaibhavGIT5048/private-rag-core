"""Whether a request's work has started paid calls (an OCR service, a language model).

A use that is reserved up front is given back when the work fails, but not once a paid
call has started: a failure after it still cost money, and "make it fail after the paid
call" must not be free use of the service (APP/accounts/usage.py release).

`track()` starts watching one request, `mark()` says a paid call is about to happen. Parsing
runs in a child process (APP/parsers/isolation.py), which cannot share memory with the
request: there `mark()` writes one byte to a pipe the parent passed down (CITELY_PAID_FD),
and the parent marks the request when it reads it, even if the child was killed afterwards. The same pipe carries what the paid
call really read: `record_ocr(pages, micro_usd)` writes one line `O <pages> <micro_usd>` there, and the parent hands it to the
request's `on_ocr` (it becomes the upload's `ocr` ledger line).
"""

from __future__ import annotations

import contextvars
import os

_box = contextvars.ContextVar("citely_paid_work", default=None)
CHILD_FD = "CITELY_PAID_FD"
CHILD_OCR_REFUSED = "CITELY_OCR_REFUSED"        # set in a parse child's environment to the pause message when OCR may not start


def track(on_paid=None, on_ocr=None, before_ocr=None) -> dict:
    """Starts watching one request. Call in the thread or task that will do the work. `on_paid()` runs once, when the first
    paid call is marked (it may raise to stop the call). `on_ocr(pages, micro_usd)` runs for each OCR read the work reports.
    `before_ocr()` returns None, or the message of a refusal (a kill switch is on for paid OCR); see `ocr_refusal`."""
    box = {"paid": False, "on_paid": on_paid, "on_ocr": on_ocr, "before_ocr": before_ocr}
    _box.set(box)
    return box


def ocr_refusal() -> str | None:
    """Whether paid OCR may start for this request: None, or the message it is refused with. Asked before a parse child starts
    (the parent only hears of a child's paid call after the child has exited, so the parent cannot stop it then) and carried into
    the child, where mark("ocr") refuses."""
    box = _box.get()
    return box["before_ocr"]() if box is not None and box.get("before_ocr") else None


def mark(kind: str | None = None) -> None:
    """A paid call is about to be made. `kind="ocr"` is an OCR read: refused (RuntimeError with the pause message) when OCR was
    refused for this request, in a parse child (its environment carries the message) or in the request's own process."""
    if kind == "ocr":
        message = os.environ.get(CHILD_OCR_REFUSED) or ocr_refusal()
        if message:
            raise RuntimeError(message)
    box = _box.get()
    if box is not None:
        first = not box["paid"]
        box["paid"] = True
        if first and box["on_paid"]:
            box["on_paid"]()
    fd = os.environ.get(CHILD_FD)
    if fd:
        try:
            os.write(int(fd), b"P")
        except OSError:
            pass            # the parent closed its end: it has already stopped listening


def record_ocr(pages: int, micro_usd: int) -> None:
    """A paid OCR read finished: `pages` really read, `micro_usd` the estimated cost. In a parse child this goes down the pipe;
    in the request's own process it goes straight to the watcher. Nothing watching and no pipe: nothing happens."""
    for name, value in (("pages", pages), ("micro_usd", micro_usd)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a whole number of at least 0")
    fd = os.environ.get(CHILD_FD)
    if fd:
        try:
            os.write(int(fd), f"O {pages} {micro_usd}\n".encode())
        except OSError:
            pass            # the parent closed its end: it has already stopped listening
        return
    box = _box.get()
    if box is not None and box["on_ocr"]:
        box["on_ocr"](pages, micro_usd)
