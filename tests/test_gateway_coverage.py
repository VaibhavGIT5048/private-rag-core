"""Epic 03, story 3.2, T3.2.6 part b2: no paid provider is called except through the gateway.

Fails when a module outside APP/ai/ and APP/providers/ calls a provider client directly, and names every place that may. A new
call site must be added here WITH a reason (and, when it is gateway-wrapped, it must really open a gateway call), or be moved
into APP/providers/ so every caller gets the same metering. A listed place that no longer calls the provider is stale and fails too,
so the list cannot rot."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Whole folders that ARE the provider layer (they meter their own calls, APP/ai/meter.py and APP/ai/embedding_meter.py).
PROVIDER_LAYER = ("APP/ai/", "APP/providers/")

# What a direct provider call looks like in source.
CALLS = {
    "a chat completion": r"\.chat\.completions\.create\b",
    "the Cloudflare embedding request": r"api\.cloudflare\.com/client/v4/accounts",
    "Azure Document Intelligence": r"begin_analyze_document",
    "Mistral OCR": r"api\.mistral\.ai",
    "the TypeSafe classifier": r"api\.typesafe\.ai",
}

# (call, file) -> (opens a gateway call itself, why this place may call the provider)
ALLOWED = {
    ("the TypeSafe classifier", "APP/categorize/__init__.py"):
        (False, "the URL of the classifier; the call is made inside RAGService.categorize_document, which opens the gateway call (feature categorize, 0 points)"),
    ("Azure Document Intelligence", "APP/parsers/adapters.py"):
        (False, "upload OCR runs in the parse child process; it marks the upload paid (APP/ops/paid.py), so the upload's gateway entry is settled, never released, and it reports the pages read and the estimated cost back through the same pipe, which the request records as the upload's own `ocr` ledger line (0 points)"),
    ("Mistral OCR", "APP/parsers/adapters.py"):
        (False, "upload OCR runs in the parse child process; it marks the upload paid (APP/ops/paid.py), so the upload's gateway entry is settled, never released, and it reports the pages read and the estimated cost back through the same pipe, which the request records as the upload's own `ocr` ledger line (0 points)"),
    ("Azure Document Intelligence", "APP/extraction/worker.py"):
        (True, "picture OCR; every request is inside gateway.call(..., 'ocr_image') after the extraction caps reserve"),
}


def source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def found() -> dict:
    """{(call, file): True} for every module outside the provider layer that matches a call pattern."""
    out = {}
    for path in sorted((ROOT / "APP").rglob("*.py")):
        relative = path.relative_to(ROOT).as_posix()
        if relative.startswith(PROVIDER_LAYER):
            continue
        text = source(path)
        for name, pattern in CALLS.items():
            if re.search(pattern, text):
                out[(name, relative)] = True
    return out


class NoProviderIsCalledOutsideTheGateway(unittest.TestCase):
    def test_every_direct_provider_call_outside_the_provider_layer_is_listed_with_a_reason(self):
        unlisted = sorted(set(found()) - set(ALLOWED))
        self.assertEqual(unlisted, [], "a module calls a provider directly: move the call into APP/providers/ or list it in ALLOWED "
                                       "with the reason it is metered")

    def test_a_listed_place_that_no_longer_calls_the_provider_is_removed_from_the_list(self):
        stale = sorted(set(ALLOWED) - set(found()))
        self.assertEqual(stale, [])

    def test_a_place_listed_as_gateway_wrapped_really_opens_a_gateway_call(self):
        for (call, relative), (wrapped, reason) in ALLOWED.items():
            self.assertTrue(reason.strip(), (call, relative))
            if wrapped:
                self.assertIn("gateway.call(", source(ROOT / relative), f"{relative} says its {call} is gateway-wrapped")

    def test_the_categorizer_goes_through_the_providers_not_the_chat_client_directly(self):
        self.assertNotRegex(source(ROOT / "APP/categorize/__init__.py"), r"\.chat\.completions\.create")

    def test_the_pattern_list_really_finds_a_call(self):
        # A pattern that matched nothing anywhere would make the checks above pass for nothing.
        for name, pattern in CALLS.items():
            hits = [p for p in (ROOT / "APP").rglob("*.py") if re.search(pattern, source(p))]
            self.assertTrue(hits, f"no file in APP/ matches {name}: the pattern is stale")


if __name__ == "__main__":
    unittest.main()
