"""Run the same unittest discovery passes in CI, with module timing and optional sharding."""
import argparse
from collections import Counter
from contextvars import Context
import json
from pathlib import Path
import sys
import time
import unittest


SHARD_COUNT = 4
TIMINGS = Path(__file__).with_name("backend-test-seconds.json")


def test_cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from test_cases(item)
        else:
            yield item


def assign_modules(modules, seconds):
    """Pack the largest modules first, keeping each module on exactly one runner."""
    shards = [[] for _ in range(SHARD_COUNT)]
    totals = [0] * SHARD_COUNT

    def weight(module):
        return seconds.get(module, len(modules[module]))

    for module in sorted(modules, key=lambda name: (-weight(name), name)):
        shard = min(range(SHARD_COUNT), key=totals.__getitem__)
        shards[shard].append(module)
        totals[shard] += weight(module)

    assigned_ids = Counter(case.id() for shard in shards for module in shard for case in modules[module])
    discovered_ids = Counter(case.id() for cases in modules.values() for case in cases)
    if assigned_ids != discovered_ids or any(count != 1 for count in assigned_ids.values()):
        raise ValueError("Backend shard assignments are missing or duplicate test IDs")
    return shards


class RecordedResult(unittest.TextTestResult):
    def __init__(self, *args):
        super().__init__(*args)
        self.executed = []

    def startTest(self, test):
        super().startTest(test)
        self.executed.append(test.id())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pattern", choices=["test*.py", "pentest_*.py"])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true")
    mode.add_argument("--shard", type=int, choices=range(1, SHARD_COUNT + 1))
    args = parser.parse_args()

    # unittest -m starts with the repo root on sys.path. Running a file starts
    # with its script directory instead.
    sys.path.insert(0, str(Path.cwd()))
    loader = unittest.TestLoader()
    suite = loader.discover("tests", pattern=args.pattern)
    if loader.errors:
        sys.exit("\n".join(loader.errors))

    modules = {}
    for case in test_cases(suite):
        modules.setdefault(type(case).__module__, []).append(case)
    if not modules:
        sys.exit(f"No backend tests discovered for {args.pattern}")

    seconds = json.loads(TIMINGS.read_text()) if TIMINGS.exists() else {}
    shards = assign_modules(modules, seconds)
    if args.list:
        for cases in modules.values():
            for case in cases:
                print(case.id())
        return 0

    selected = modules if args.shard is None else shards[args.shard - 1]
    if not selected:
        return 0

    runner = unittest.TextTestRunner(verbosity=0, resultclass=RecordedResult)
    success = True
    for module in sorted(selected):
        cases = modules[module]
        start = time.monotonic()
        # Some tests run request workers inline, leaving request-local ContextVars set.
        result = Context().run(runner.run, unittest.TestSuite(cases))
        elapsed = time.monotonic() - start
        expected = Counter(case.id() for case in cases)
        observed = Counter(result.executed)
        if expected != observed:
            print(f"Backend test IDs differ for {module}: "
                  f"missing={dict(expected - observed)} extra={dict(observed - expected)}", file=sys.stderr)
            success = False
        success &= result.wasSuccessful()
        print("BACKEND_MODULE " + json.dumps({
            "module": module,
            "seconds": round(elapsed, 3),
            "executed": result.executed,
            "skipped": [case.id() for case, reason in result.skipped],
        }), flush=True)
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
