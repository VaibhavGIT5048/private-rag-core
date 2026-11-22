"""A parse target for tests/pentest_safety.py: what an OCR adapter does just before its paid call (APP/parsers/adapters.py)."""
from APP.ops import paid


def ocr_probe() -> str:
    paid.mark("ocr")
    return "the paid OCR call went out"
