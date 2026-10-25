"""Summarise results/*.jsonl into a table and write results/summary.json."""
import json
import statistics
from pathlib import Path

RES = Path(__file__).resolve().parent / "results"
# Input prices per million tokens. Jev: typesafe.ai pricing ($0.042/M, output free).
# gpt-5-mini: OpenAI list price ($0.25/M in, $2.00/M out); Azure Global Standard is
# assumed equal - an estimate, not read from the Azure bill.
PRICE = {"jev": (0.042, 0.0), "gpt": (0.25, 2.00)}


def load(name):
    return [json.loads(line) for line in (RES / f"{name}.jsonl").read_text().splitlines() if line.strip()]


def pct(n, d):
    return f"{n}/{d} ({100 * n / d:.1f}%)" if d else "-"


def p95(xs):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))]


summary = {}
for name in ["jev_flat", "jev_fanout", "gpt5mini"]:
    rows = load(name)
    ok = [r for r in rows if not r["error"]]
    sub = sum(r["sub"] == r["expected_sub"] for r in rows)
    cat = sum(r["cat"] == r["expected_cat"] for r in rows)
    hard = [r for r in rows if r["difficulty"] != "easy"]
    lat = [r["latency_ms"] for r in ok]
    tin = statistics.mean(r["input_tokens"] for r in ok)
    tout = statistics.mean(r.get("output_tokens", 0) for r in ok)
    pin, pout = PRICE["jev" if name.startswith("jev") else "gpt"]
    cost_per_1k = 1000 * (tin * pin + tout * pout) / 1e6
    s = {"documents": len(rows), "errors": len(rows) - len(ok),
         "subcategory": pct(sub, len(rows)), "category": pct(cat, len(rows)),
         "hard_cases_subcategory": pct(sum(r["sub"] == r["expected_sub"] for r in hard), len(hard)),
         "latency_ms_median": round(statistics.median(lat)), "latency_ms_p95": p95(lat),
         "input_tokens_mean": round(tin), "output_tokens_mean": round(tout),
         "usd_per_1000_uploads": round(cost_per_1k, 4),
         "misses": [(r["id"], r["expected_sub"], r["sub"]) for r in rows if r["sub"] != r["expected_sub"]]}
    if name.startswith("jev"):
        conf = [r["confidence"] for r in ok if r.get("confidence") is not None]
        s["confidence_median"] = round(statistics.median(conf), 3)
        s["confidence_min"] = round(min(conf), 3)
        for t in (0.5, 0.7, 0.9):
            kept = [r for r in ok if (r.get("confidence") or 0) >= t]
            s[f"at_confidence_{t}"] = {"kept": pct(len(kept), len(rows)),
                                       "correct_of_kept": pct(sum(r["sub"] == r["expected_sub"] for r in kept), len(kept))}
        low = sorted(ok, key=lambda r: r.get("confidence") or 0)[:5]
        s["least_confident"] = [(r["id"], r["expected_sub"], r["sub"], r.get("confidence"), r.get("top3")) for r in low]
    summary[name] = s

rev = load("jev_flat_reversed")
flat = {r["id"]: r for r in load("jev_flat")}
summary["order_check"] = {"re_asked": len(rev), "answer_changed": sum(r["sub"] != flat[r["id"]]["sub"] for r in rev)}
(RES / "summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))
