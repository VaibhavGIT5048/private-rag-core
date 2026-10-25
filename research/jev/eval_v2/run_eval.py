"""Tag every synthetic test document with a category/subcategory three ways and
save each answer.

  A. jev_flat    one Jev choice question over all 100 subcategories
  B. jev_fanout  one Jev request: a category question (50 options) plus every
                 category's subcategory question; keep the one under the winner
  C. gpt5mini    gpt-5-mini structured output, forced to one of the 100 ids

Plus an option-order check: jev_flat again with the options reversed.

Keys are read from the environment only (TYPESAFE_API_KEY; AZURE_OPENAI_*),
never printed. Results go to results/<approach>.jsonl, one line per document,
so an interrupted run resumes where it stopped.

  python run_eval.py [jev_flat|jev_fanout|gpt5mini|jev_flat_reversed|all]
"""
from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]   # the docs_* batches; research/jev for poc.LiveJev
import poc  # noqa: E402

TAX = json.loads((HERE / "taxonomy_v2.json").read_text())
PARENT = {s: c for c, v in TAX.items() for s in v["subcategories"]}
SUB_DESC = {s: d for v in TAX.values() for s, d in v["subcategories"].items()}
RESULTS = HERE / "results"
MAX_CHARS = 8000
WORKERS = 4


def load_docs() -> list[dict]:
    docs = []
    for batch in "abcde":
        mod = __import__(f"docs_{batch}")
        for sub, difficulty, lang, text in mod.DOCS:
            assert sub in PARENT, f"unknown subcategory {sub}"
            docs.append({"id": f"doc_{len(docs) + 1:03d}", "sub": sub, "cat": PARENT[sub],
                         "difficulty": difficulty, "lang": lang, "text": text.strip()})
    return docs


def state_for(doc: dict) -> str:
    # What the upload hook would send: a neutral file name and the opening text.
    return f"File name: {doc['id']}.pdf\n\n{doc['text'][:MAX_CHARS]}"


# --------------------------------------------------------------------------- Jev

def flat_question(reverse: bool = False) -> dict:
    items = list(SUB_DESC.items())
    if reverse:
        items.reverse()
    return {"type": "choice",
            "instructions": "What type of document is this? Pick the single best match.",
            "criteria": {f"{s}": f"{TAX[PARENT[s]]['label']}: {d}" for s, d in items}}


def fanout_questions() -> dict:
    qs = {"category": {"type": "choice",
                       "instructions": "Which category best describes this document as a whole?",
                       "criteria": {c: f"{v['label']}: {v['description']}" for c, v in TAX.items()}}}
    for c, v in TAX.items():
        qs[f"sub__{c}"] = {"type": "choice",
                           "instructions": f"Assuming this is a {v['label']} document, which type is it?",
                           "criteria": dict(v["subcategories"])}
    return qs


def make_jev():
    return poc.LiveJev(os.environ["TYPESAFE_API_KEY"])


def run_jev_flat(doc, jev, reverse=False):
    r = jev.system_one(state_for(doc), {"doc_type": flat_question(reverse)})
    a = r.answers["doc_type"]
    return {"sub": a["choice"], "cat": PARENT.get(a["choice"]), "confidence": a.get("confidence"),
            "top3": sorted(a.get("probabilities", {}).items(), key=lambda kv: -kv[1])[:3],
            "latency_ms": round(r.latency_ms), "input_tokens": r.input_tokens, "model": r.model}


def run_jev_fanout(doc, jev):
    r = jev.system_one(state_for(doc), fanout_questions())
    cat = r.answers["category"]
    sub = r.answers[f"sub__{cat['choice']}"]
    return {"cat": cat["choice"], "sub": sub["choice"], "confidence": cat.get("confidence"),
            "sub_confidence": sub.get("confidence"),
            "top3": sorted(cat.get("probabilities", {}).items(), key=lambda kv: -kv[1])[:3],
            "latency_ms": round(r.latency_ms), "input_tokens": r.input_tokens, "model": r.model}


# ---------------------------------------------------------------------- gpt-5-mini

def make_gpt():
    from openai import OpenAI
    base = os.environ["AZURE_OPENAI_ENDPOINT"].rstrip("/")
    if base.endswith("/responses"):
        base = base.rsplit("/responses", 1)[0]
    return OpenAI(api_key=os.environ["AZURE_OPENAI_API_KEY"], base_url=base)


GPT_SYSTEM = ("You classify documents for a document library. Read the document and pick the single "
              "subcategory that best describes it. Subcategories:\n" +
              "\n".join(f"- {s}: {TAX[PARENT[s]]['label']}: {d}" for s, d in SUB_DESC.items()))
GPT_SCHEMA = {"name": "doc_type", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["subcategory"],
    "properties": {"subcategory": {"type": "string", "enum": list(SUB_DESC)}}}}


def run_gpt(doc, client):
    started = time.perf_counter()
    for attempt in range(5):
        try:
            resp = client.chat.completions.create(
                model=os.environ.get("AZURE_OPENAI_MODEL", "gpt-5-mini"),
                reasoning_effort=os.environ.get("AZURE_OPENAI_REASONING_EFFORT", "minimal"),
                messages=[{"role": "system", "content": GPT_SYSTEM},
                          {"role": "user", "content": state_for(doc)}],
                response_format={"type": "json_schema", "json_schema": GPT_SCHEMA})
            break
        except Exception as exc:                       # 429s: back off and retry, else surface
            if "429" in str(exc) and attempt < 4:
                time.sleep(2 ** attempt)
                continue
            raise
    sub = json.loads(resp.choices[0].message.content)["subcategory"]
    u = resp.usage
    return {"sub": sub, "cat": PARENT.get(sub), "latency_ms": round((time.perf_counter() - started) * 1000),
            "input_tokens": u.prompt_tokens, "output_tokens": u.completion_tokens, "model": resp.model}


# ------------------------------------------------------------------------- runner

APPROACHES = {
    "jev_flat": (make_jev, lambda d, c: run_jev_flat(d, c)),
    "jev_fanout": (make_jev, run_jev_fanout),
    "gpt5mini": (make_gpt, run_gpt),
    "jev_flat_reversed": (make_jev, lambda d, c: run_jev_flat(d, c, reverse=True)),
}


def run(name: str, docs: list[dict]) -> None:
    make, fn = APPROACHES[name]
    out = RESULTS / f"{name}.jsonl"
    done = set()
    if out.exists():
        done = {json.loads(line)["id"] for line in out.read_text().splitlines() if line.strip()}
    todo = [d for d in docs if d["id"] not in done]
    print(f"{name}: {len(done)} done, {len(todo)} to go", flush=True)
    client = make()

    def one(doc):
        try:
            res = fn(doc, client)
            res["error"] = None
        except Exception as exc:                       # recorded, counted as wrong, shown in the summary
            res = {"sub": None, "cat": None, "error": str(exc)[:300]}
        res.update(id=doc["id"], expected_sub=doc["sub"], expected_cat=doc["cat"],
                   difficulty=doc["difficulty"], lang=doc["lang"])
        return res

    with ThreadPoolExecutor(WORKERS) as pool, out.open("a") as fh:
        for i, res in enumerate(pool.map(one, todo), 1):
            fh.write(json.dumps(res) + "\n")
            fh.flush()
            mark = "ok " if res["sub"] == res["expected_sub"] else ("ERR" if res["error"] else "XX ")
            print(f"  [{i:3d}/{len(todo)}] {mark} {res['id']} expected {res['expected_sub']:<26} got {res['sub']}",
                  flush=True)


if __name__ == "__main__":
    RESULTS.mkdir(exist_ok=True)
    docs = load_docs()
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    names = ["jev_flat", "jev_fanout", "gpt5mini"] if which == "all" else [which]
    if which == "jev_flat_reversed":
        docs = docs[::4]                               # every 4th document: ~33 docs
    for n in names:
        run(n, docs)
