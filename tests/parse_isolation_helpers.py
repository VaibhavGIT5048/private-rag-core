"""Functions the parse child process runs in tests/test_parse_isolation.py (it imports
them by name, so they live in a module of their own)."""

import os
import signal
import time


def echo(*args):
    return args


def refuse(message):
    raise ValueError(message)


def sleep_forever():
    time.sleep(3600)


def die():
    os.kill(os.getpid(), signal.SIGKILL)


def eat_memory():
    hog = []
    while True:
        hog.append(bytearray(64 * 1024 * 1024))


def my_pid():
    return os.getpid()


def pay_then_die():
    from APP.ops import paid
    paid.mark()
    os.kill(os.getpid(), signal.SIGKILL)


def pay_then_return():
    from APP.ops import paid
    paid.mark()
    return "done"


def pay_read_pages_then_return(pages, micro_usd):
    from APP.ops import paid
    paid.mark()
    paid.record_ocr(pages, micro_usd)
    return "done"


def read_pages_then_die(pages, micro_usd):
    from APP.ops import paid
    paid.mark()
    paid.record_ocr(pages, micro_usd)
    os.kill(os.getpid(), signal.SIGKILL)
