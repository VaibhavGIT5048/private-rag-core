"""Reading an uploaded document happens in a child process, never in the API.

Parsers (openpyxl, python-pptx, PDF and image libraries) run on bytes an
untrusted person chose. If one of them is driven into using gigabytes, or into
a crash or a loop, it takes only its own process: the child has a memory cap
and a time limit, and is the first thing the kernel's out-of-memory killer
picks, so the API survives and the upload fails with a plain message.

The child gets its input as a pickle from the parent (trusted: the parent
wrote it) and answers with a pickle that the parent reads through an
allow-list. The child is the part exposed to a hostile document, so what it
sends back is never trusted: only plain values, langchain Documents and the
inventory classes can be rebuilt.

Run it as `isolation.run("package.module:function", *args)`. Later this can
become a separate worker container with the same call.
"""

from __future__ import annotations

import importlib
import io
import os
import pickle
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import structlog

from APP.ops import paid as paid_work

logger = structlog.get_logger("rag_api.isolation")

PARSE_MEMORY_MB = int(os.getenv("PARSE_MEMORY_MB", "2048"))
PARSE_TIMEOUT_SECONDS = int(os.getenv("PARSE_TIMEOUT_SECONDS", "900"))
OCR_MAX_PAGES = 100_000
OCR_MAX_MICRO_USD = 2_000_000_000
_MAX_ANSWER_BYTES = 256 * 1024 * 1024
_ROOT = str(Path(__file__).resolve().parents[2])


class ParseFailed(RuntimeError):
    """The child stopped, ran too long or ran out of memory. The API is unaffected."""


# What a parse may hand back. Anything else in the answer is refused.
_ALLOWED = {
    ("builtins", name) for name in ("list", "dict", "tuple", "set", "frozenset", "str", "int", "float", "bool", "bytes", "NoneType")
} | {
    ("langchain_core.documents.base", "Document"),
    ("APP.extraction.inventory", "Inventory"),
    ("APP.extraction.inventory", "Visual"),
}


class _Answer(pickle.Unpickler):
    def find_class(self, module: str, name: str):
        if (module, name) not in _ALLOWED:
            raise pickle.UnpicklingError(f"{module}.{name} is not allowed in a parse result")
        return super().find_class(module, name)


def run(target: str, *args, timeout: int | None = None):
    """Calls `target` ("module:function") with `args` in a child and returns its result.
    ValueError and RuntimeError raised there are raised here with the same message;
    anything else, and any crash or timeout, is ParseFailed."""
    limit = timeout or PARSE_TIMEOUT_SECONDS
    signal_in, signal_out = os.pipe()          # the child writes a byte when it is about to make a paid call
    refused = paid_work.ocr_refusal()          # asked here: the parent hears of the child's paid call only after the child has exited
    try:
        with tempfile.TemporaryFile() as errors:
            child = subprocess.Popen([sys.executable, "-m", "APP.parsers.isolation", str(PARSE_MEMORY_MB)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, cwd=_ROOT,
                                     pass_fds=(signal_out,), env={**os.environ, paid_work.CHILD_FD: str(signal_out),
                                                          **({paid_work.CHILD_OCR_REFUSED: refused} if refused else {})})
            os.close(signal_out)
            signal_out = -1
            try:
                answer, _ = child.communicate(pickle.dumps((target, args), protocol=4), timeout=limit)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate()
                _carry_child_signals(signal_in)
                raise ParseFailed("Reading this document took too long and was stopped.") from None
            _carry_child_signals(signal_in)
            result = _read_answer(child, errors, answer, target)
    finally:
        os.close(signal_in)
        if signal_out >= 0:
            os.close(signal_out)
    return result


def _carry_child_signals(signal_in: int) -> None:
    """What the child said on the pipe: a byte `P` when it was about to make a paid call (the request has made one), and a line
    `O <pages> <micro_usd>` for each paid OCR read it finished (the request records it)."""
    os.set_blocking(signal_in, False)
    data = b""
    try:
        while chunk := os.read(signal_in, 65536):
            data += chunk
    except BlockingIOError:
        pass
    reads = re.findall(rb"O (\d{1,12}) (\d{1,18})\n", data)
    if b"P" in re.sub(rb"O \d+ \d+\n", b"", data):
        paid_work.mark()
    for pages, micro_usd in reads:      # a hostile document may drive the child, so what it claims is capped (the ledger columns are 32-bit)
        paid_work.record_ocr(min(int(pages), OCR_MAX_PAGES), min(int(micro_usd), OCR_MAX_MICRO_USD))


def _read_answer(child, errors, answer: bytes, target: str):
    """The child's reply through the allow-list, or the failure it amounts to."""
    if child.returncode != 0 or not answer or len(answer) > _MAX_ANSWER_BYTES:
        errors.seek(max(0, errors.seek(0, os.SEEK_END) - 2000))
        logger.warning("parse_child_stopped", target=target, code=child.returncode, stderr=errors.read().decode("utf-8", "replace"))
        raise ParseFailed("Reading this document stopped unexpectedly (it may be too large or damaged).")
    try:
        kind, *rest = _Answer(io.BytesIO(answer)).load()
    except Exception as exc:  # noqa: BLE001 — a malformed or forbidden answer is a failed parse
        logger.warning("parse_answer_refused", target=target, error=str(exc))
        raise ParseFailed("Reading this document produced an unusable result.") from None
    if kind == "ok":
        return rest[0]
    error_type, message = rest
    if error_type in ("ValueError", "UnsafeDocument", "UnicodeDecodeError"):
        raise ValueError(message)
    if error_type == "MemoryError":
        raise ParseFailed("Reading this document needed more memory than is allowed (it may be too large or damaged).")
    if error_type == "RuntimeError":
        raise RuntimeError(message)
    raise ParseFailed(message or error_type)


def own_oom_score_adj() -> int:
    """Test hook: what the kernel was told about this process."""
    return int(Path("/proc/self/oom_score_adj").read_text())


def _confine(memory_mb: int) -> None:
    import resource
    if sys.platform.startswith("linux"):
        cap = memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
        try:
            Path("/proc/self/oom_score_adj").write_text("1000")    # the first thing the kernel kills
        except OSError:
            pass
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _child(memory_mb: int) -> None:
    answer = os.dup(1)
    os.dup2(2, 1)                          # whatever a parser prints goes to the log, not the answer
    _confine(memory_mb)
    try:
        target, args = pickle.load(sys.stdin.buffer)
        module, _, name = target.partition(":")
        payload = ("ok", getattr(importlib.import_module(module), name)(*args))
    except BaseException as exc:  # noqa: BLE001 — everything is reported to the parent
        payload = ("err", type(exc).__name__, str(exc)[:500])
    with os.fdopen(answer, "wb") as out:
        pickle.dump(payload, out, protocol=4)


if __name__ == "__main__":
    _child(int(sys.argv[1]))
