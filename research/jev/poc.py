"""Jev (TypeSafe System One) proof-of-concept harness for Citely. RESEARCH ONLY.

This file is not part of the production pipeline. It imports nothing from APP/;
the few Citely pieces it mirrors (BM25 tokeniser, RRF weights, flashrank model)
are copied here so the experiment runs standalone.

Two experiments:

  classify   Classify the synthetic documents in samples/ into taxonomy.yaml
             (category -> subcategory) and extract metadata, then score the
             answers against samples/manifest.json.
  rerank     Rebuild Citely's retrieval over a synthetic chunk corpus
             (rerank_set.json): BM25 + optional bge-m3 dense, RRF fusion
             (0.65 dense / 0.35 BM25, k=15, as in APP/rag/vector_store.py),
             then rerank the candidate pool with each available reranker and
             report hit@k / MRR.

Jev backends:

  --jev live   Calls POST https://api.typesafe.ai/v1/systemone. Needs
               TYPESAFE_API_KEY (the variable named in TypeSafe's quick start;
               JEV_API_KEY is accepted as an alias). Real numbers.
  --jev mock   No network. A deterministic lexical stand-in that returns
               responses in Jev's exact schema so the pipeline runs end to end.
               Its answers say NOTHING about Jev's quality and are labelled
               MOCK everywhere they appear.
  --jev off    Skip Jev entirely (baselines only).

Usage (repo venv, no extra installs):
  PY=.../.venv/bin/python
  $PY research/jev/poc.py classify --jev mock
  $PY research/jev/poc.py rerank --jev mock --dense
  TYPESAFE_API_KEY=... $PY research/jev/poc.py all --jev live --dense
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SAMPLES = HERE / "samples"
RESULTS = HERE / "results"

# Published by TypeSafe (https://docs.typesafe.ai/models.md), checked 2026-10-25.
JEV_PRICE_PER_M_INPUT = 0.042  # USD per million input tokens; output tokens are free
JEV_PER_QUESTION_CONTEXT = 32_000
JEV_PER_REQUEST_CONTEXT = 64_000
JEV_MAX_CHOICE_OPTIONS = 255
JEV_MAX_SCORE_LEVELS = 10

DEFAULT_ENDPOINT = "https://api.typesafe.ai"
DEFAULT_MODEL = "jev-1.14.0"  # pinned rather than jev-latest so thresholds stay valid

MAX_STATE_CHARS = 8000  # Jev docs: irrelevant state costs accuracy ("context rot")


# --------------------------------------------------------------------------- tokens

def _tokenizer():
    try:
        import tiktoken
        return tiktoken.get_encoding("cl100k_base")
    except Exception:
        return None


_ENC = _tokenizer()


def approx_tokens(obj: Any) -> int:
    """Token estimate with cl100k (a proxy: Jev's tokenizer is not published)."""
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    if _ENC is not None:
        return len(_ENC.encode(text))
    return max(1, len(text) // 4)


# --------------------------------------------------------------------------- Jev clients

class JevError(RuntimeError):
    pass


@dataclass
class JevResult:
    answers: dict
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    mock: bool


def validate_request(state: Any, questions: dict) -> None:
    """Local checks for the documented request rules, so a bad request fails here
    with a clear message instead of as a 422 from the API."""
    if not questions:
        raise JevError("at least one question is required")
    for name, q in questions.items():
        t = q.get("type")
        if t == "choice":
            n = len(q.get("criteria") or {})
            if not 1 <= n <= JEV_MAX_CHOICE_OPTIONS:
                raise JevError(f"{name}: choice needs 1..{JEV_MAX_CHOICE_OPTIONS} options, got {n}")
        elif t == "score":
            n = len(q.get("criteria") or [])
            if not 1 <= n <= JEV_MAX_SCORE_LEVELS:
                raise JevError(f"{name}: score needs 1..{JEV_MAX_SCORE_LEVELS} levels, got {n}")
        elif t != "noul":
            raise JevError(f"{name}: unsupported question type {t!r}")
    state_tokens = approx_tokens(state)
    q_tokens = {n: approx_tokens(q) for n, q in questions.items()}
    if state_tokens + max(q_tokens.values()) > JEV_PER_QUESTION_CONTEXT:
        raise JevError("state + largest question exceeds the 32k per-question context (cl100k estimate)")
    if state_tokens + sum(q_tokens.values()) > JEV_PER_REQUEST_CONTEXT:
        raise JevError("state + all questions exceed the 64k per-request context (cl100k estimate)")


class LiveJev:
    label = "jev"
    mock = False

    def __init__(self, api_key: str, endpoint: str = DEFAULT_ENDPOINT, model: str = DEFAULT_MODEL,
                 timeout: float = 60.0, max_retries: int = 5):
        self.api_key = api_key
        self.url = endpoint.rstrip("/") + "/v1/systemone"
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries

    def system_one(self, state: Any, questions: dict) -> JevResult:
        validate_request(state, questions)
        body = json.dumps({"model": self.model, "state": state, "questions": questions}).encode("utf-8")
        delay = 1.0
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(self.url, data=body, method="POST", headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            })
            started = time.perf_counter()
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                latency = (time.perf_counter() - started) * 1000
                usage = payload.get("usage") or {}
                return JevResult(payload["answers"], payload.get("model", self.model),
                                 int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0),
                                 latency, mock=False)
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:500]
                # 429 rate limit and 529 overload are retryable per docs.typesafe.ai/api/errors.md
                if exc.code in (429, 529) and attempt < self.max_retries:
                    retry_after = exc.headers.get("retry-after")
                    time.sleep(float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else delay)
                    delay = min(delay * 2, 30)
                    continue
                raise JevError(f"HTTP {exc.code} from TypeSafe: {detail}") from exc
            except urllib.error.URLError as exc:
                if attempt < self.max_retries:
                    time.sleep(delay)
                    delay = min(delay * 2, 30)
                    continue
                raise JevError(f"network error calling TypeSafe: {exc}") from exc
        raise JevError("retries exhausted")


WORD = re.compile(r"[^\W_]+", re.UNICODE)
STOP = set("the a an of to and or in on for is are be by this that with as at from it its was what which "
           "does do document option options state text any not stated".split())


def _words(text: str) -> set[str]:
    return {w for w in WORD.findall(str(text).lower()) if w not in STOP and len(w) > 1}


def _softmax(scores: list[float], temp: float = 0.6) -> list[float]:
    m = max(scores)
    ex = [math.exp((s - m) / temp) for s in scores]
    total = sum(ex)
    return [e / total for e in ex]


class MockJev:
    """Deterministic stand-in with Jev's response schema. Lexical overlap only.
    It exists so the harness runs end to end without a key. Its outputs are NOT
    Jev results and must never be reported as such."""

    label = "jev[MOCK]"
    mock = True
    model = "mock-lexical-0"

    def system_one(self, state: Any, questions: dict) -> JevResult:
        validate_request(state, questions)
        state_text = state if isinstance(state, str) else json.dumps(state, ensure_ascii=False)
        lines = [ln for ln in state_text.splitlines() if ln.strip()] or [state_text]
        state_words = _words(state_text)
        answers = {}
        for name, q in questions.items():
            instr = _words(json.dumps(q.get("instructions") or ""))
            if q["type"] == "choice":
                opts = list(q["criteria"].items())
                scores = []
                for key, desc in opts:
                    if key == "none":
                        scores.append(0.15)
                        continue
                    # candidate-pick: reward options whose line also mentions the field
                    line_bonus = 0.0
                    for ln in lines:
                        if str(key) in ln:
                            line_bonus = max(line_bonus, len(_words(ln) & instr) / (len(instr) or 1))
                    desc_words = _words(f"{key} {desc if isinstance(desc, str) else ''}")
                    overlap = len(desc_words & state_words) / (len(desc_words) or 1)
                    scores.append(overlap + 2.0 * line_bonus)
                probs = _softmax(scores)
                best = max(range(len(opts)), key=lambda i: probs[i])
                answers[name] = {"type": "choice", "choice": opts[best][0], "confidence": round(probs[best], 3),
                                 "probabilities": {k: round(p, 4) for (k, _), p in zip(opts, probs)}}
            elif q["type"] == "noul":
                if isinstance(state, dict) and "query" in state and "passage" in state:
                    qw, pw = _words(state["query"]), _words(state["passage"])
                    ratio = len(qw & pw) / (len(qw) or 1)
                else:
                    ratio = len(instr & state_words) / (len(instr) or 1)
                answers[name] = {"type": "noul", "noul": round(1 / (1 + math.exp(-6 * (ratio - 0.35))), 4)}
            else:  # score
                levels = q["criteria"]
                answers[name] = {"type": "score", "score": 0.0, "confidence": 1.0,
                                 "legend": {str(i): v for i, v in enumerate(levels)},
                                 "probabilities": {str(i): (1.0 if i == 0 else 0.0) for i in range(len(levels))}}
        tokens = approx_tokens(state) + sum(approx_tokens(q) for q in questions.values())
        return JevResult(answers, self.model, tokens, 0, 0.0, mock=True)


def build_jev(mode: str):
    if mode == "off":
        return None
    if mode == "mock":
        return MockJev()
    key = os.environ.get("TYPESAFE_API_KEY") or os.environ.get("JEV_API_KEY")
    if not key:
        sys.exit("--jev live needs TYPESAFE_API_KEY (or JEV_API_KEY). No key found; use --jev mock for a dry run.")
    return LiveJev(key, os.environ.get("TYPESAFE_ENDPOINT", DEFAULT_ENDPOINT), os.environ.get("JEV_MODEL", DEFAULT_MODEL))


# --------------------------------------------------------------------------- taxonomy

def load_taxonomy() -> dict:
    import yaml
    return yaml.safe_load((HERE / "taxonomy.yaml").read_text())


# --------------------------------------------------------------------------- candidate finders

MONTHS = {m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August", "September",
     "October", "November", "December"], 1)}
_MONTH_RE = "(?:January|February|March|April|May|June|July|August|September|October|November|December)"
DATE_RE = re.compile(rf"\b(\d{{1,2}} {_MONTH_RE} \d{{4}}|{_MONTH_RE} \d{{1,2}}, \d{{4}}|\d{{4}}-\d{{2}}-\d{{2}})\b")
MONEY_RE = re.compile(r"(?:\b(?:EUR|USD|GBP|CHF|INR|JPY)\s?|[€$£])\d{1,3}(?:,\d{3})*(?:\.\d{2})?\b|\b\d{1,3}(?:,\d{3})+\.\d{2}\b|\b\d+\.\d{2}\b")
# Spaces only (not \s): a heading on the previous line must not join the name.
ORG_RE = re.compile(r"\b(?:[A-Z][\w&.'-]* +(?:& +)?){0,4}(?:[A-Z][\w&.'-]* +)(?:Inc|LLC|Ltd|GmbH|AG|SA|SAS|BV|plc|Air|College|University|Laboratory)\b")
ID_RE = re.compile(r"\b(?=[A-Z0-9-]*\d)(?=[A-Z0-9-]*[A-Z])[A-Z0-9]{2,}(?:-[A-Z0-9]+)+\b|\b(?=\w*\d)(?=\w*[A-Z])[A-Z0-9]{6}\b")
VERSION_RE = re.compile(r"\bv\d+(?:\.\d+){1,3}\b")
DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s]+\b")
KV_RE = re.compile(r"^\s*([A-Z][A-Za-z /()-]{1,40}):\s+(.{2,120}?)\s*$", re.M)


def parse_date(span: str) -> str | None:
    """Code, not the model, turns a picked span into a date (Jev 1.13 jaggedness guide)."""
    span = span.strip()
    for fmt in ("%Y-%m-%d", "%d %B %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(span, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _dedupe(items) -> list[str]:
    seen, out = set(), []
    for it in items:
        it = it.strip().rstrip(".,;")
        if it and it not in seen:
            seen.add(it)
            out.append(it)
    return out


def find_candidates(text: str) -> dict[str, list[str]]:
    kv_values = [v for _, v in KV_RE.findall(text)]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return {
        "date": _dedupe(DATE_RE.findall(text)),
        "money": _dedupe(MONEY_RE.findall(text)),
        "org": _dedupe(ORG_RE.findall(text) + [v for v in kv_values if not DATE_RE.search(v) and len(v) < 80]),
        "id": _dedupe(ID_RE.findall(text)),
        "version": _dedupe(VERSION_RE.findall(text)),
        "doi": _dedupe(DOI_RE.findall(text)),
        "title": _dedupe([ln for ln in lines[:4] if len(ln) < 120] + [ln for ln in lines if ln.isupper() and len(ln) < 120]),
        "text": _dedupe(kv_values),
    }


def pool_for(field_name: str, spec: dict) -> str:
    t = spec.get("type", "string")
    if t == "date":
        return "date"
    if t == "money":
        return "money"
    if field_name == "doi":
        return "doi"
    if field_name == "version":
        return "version"
    if field_name == "title":
        return "title"
    if any(k in field_name for k in ("number", "reference", "standard_id")):
        return "id"
    if t in ("org", "org_or_person", "person") or field_name in ("parties", "authors", "affiliations"):
        return "org"
    return "text"


# --------------------------------------------------------------------------- classify

def classification_questions(tax: dict) -> dict:
    cats = tax["categories"]
    qs = {"category": {
        "type": "choice",
        "instructions": "Which category best describes this document as a whole?",
        "criteria": {name: c["description"] for name, c in cats.items()},
    }}
    # Speculative fan-out (docs.typesafe.ai/patterns/fan-out.md): ask every
    # category's subcategory question in the same call; code keeps the one
    # under the winning category. One request instead of two.
    for name, c in cats.items():
        qs[f"sub__{name}"] = {
            "type": "choice",
            "instructions": f"Assuming this is a {name.replace('_', ' ')} document, which type is it?",
            "criteria": dict(c["subcategories"]),
        }
    return qs


def field_label(name: str) -> str:
    return name.replace("_", " ")


def metadata_questions(fields: dict, cands: dict, tax: dict) -> tuple[dict, dict]:
    """Returns (questions, plan). Plan records how each field is answered so the
    report can say which fields Jev cannot do at all."""
    qs, plan = {}, {}
    for fname, spec in fields.items():
        method = spec.get("extract")
        if fname == "document_type":
            plan[fname] = "from_subcategory"
            continue
        if method == "generative":
            plan[fname] = "needs_generative_llm"
            continue
        if method == "closed_choice":
            values = spec.get("values") or tax.get(spec.get("values_ref", ""), [])
            criteria = {v: None for v in values}
            criteria.setdefault("not_stated", "The document does not say.")
            qs[f"md__{fname}"] = {"type": "choice", "criteria": criteria,
                                  "instructions": f"What is the {field_label(fname)} of this document?"}
            plan[fname] = "closed_choice"
        elif method == "boolean":
            qs[f"md__{fname}"] = {"type": "noul",
                                  "instructions": f"Is this statement true of the document: {field_label(fname)}?"}
            plan[fname] = "boolean"
        elif method == "candidate_pick":
            options = cands.get(pool_for(fname, spec), [])[:60]
            if fname == "parties":
                for role in ("party_a", "party_b"):
                    if options:
                        crit = {o[:200]: None for o in options}
                        crit["none"] = "The document does not name this."
                        qs[f"md__{role}"] = {"type": "choice", "criteria": crit,
                                             "instructions": f"Which option is the {'first' if role == 'party_a' else 'second'} contracting party named in the document?"}
                plan[fname] = "candidate_pick(party_a, party_b)" if options else "no_candidates"
                continue
            if not options:
                plan[fname] = "no_candidates"
                continue
            crit = {o[:200]: None for o in options}
            crit["none"] = "None of the options is the requested value, or the document does not state it."
            qs[f"md__{fname}"] = {"type": "choice", "criteria": crit,
                                  "instructions": f"Which option is the {field_label(fname)} stated in the document?"}
            plan[fname] = "candidate_pick"
    return qs, plan


def normalise(fname: str, spec: dict, value: str) -> str:
    if spec.get("type") == "date":
        return parse_date(value) or value
    return value


def run_classify(jev, args) -> dict:
    tax = load_taxonomy()
    manifest = json.loads((SAMPLES / "manifest.json").read_text())["documents"]
    cls_qs = classification_questions(tax)
    families = tax["metadata_families"]
    rows, totals = [], {"input_tokens": 0, "latency_ms": 0.0, "calls": 0}
    for entry in manifest:
        text = (SAMPLES / entry["file"]).read_text()[:MAX_STATE_CHARS]
        cands = find_candidates(text)
        common_q, common_plan = metadata_questions(families["common"], cands, tax)
        r1 = jev.system_one(text, {**cls_qs, **common_q})
        cat = r1.answers["category"]["choice"]
        cat_conf = r1.answers["category"]["confidence"]
        sub_ans = r1.answers[f"sub__{cat}"]
        fam_name = tax["categories"][cat]["family"]
        fam_fields = families.get(fam_name, {}) if fam_name != "common" else {}
        fam_q, fam_plan = metadata_questions(fam_fields, cands, tax)
        r2 = jev.system_one(text, fam_q) if fam_q else None
        answers = {**r1.answers, **(r2.answers if r2 else {})}

        all_fields = {**families["common"], **fam_fields}
        metadata, confidences = {}, {}
        for qname, ans in answers.items():
            if not qname.startswith("md__"):
                continue
            fname = qname[4:]
            spec = all_fields.get(fname, all_fields.get("parties", {}) if fname.startswith("party_") else {})
            if ans["type"] == "noul":
                metadata[fname] = ans["noul"] >= 0.5
                confidences[fname] = round(abs(ans["noul"] - 0.5) * 2, 3)
            else:
                choice = ans["choice"]
                if choice in ("none", "not_stated"):
                    continue
                metadata[fname] = normalise(fname, spec, choice)
                confidences[fname] = ans["confidence"]

        # Confidence gating as in docs.typesafe.ai/cookbooks/classification_using_confidence.md:
        # report the parent category when the subcategory is uncertain.
        sub = sub_ans["choice"] if sub_ans["confidence"] >= args.sub_threshold else None
        expected_md = entry.get("metadata", {})
        # Candidate recall: is the expected value among the spans offered to Jev?
        # Measured without Jev; it caps what candidate_pick extraction can reach.
        cand_fields = {**families["common"], **families.get(tax["categories"][entry["category"]]["family"], {})}
        cand_total = cand_hit = 0
        for k, v in expected_md.items():
            spec = cand_fields.get(k, cand_fields.get("parties", {}) if k.startswith("party_") else {})
            if spec.get("extract") != "candidate_pick":
                continue
            cand_total += 1
            pool = cands.get(pool_for("parties" if k.startswith("party_") else k, spec), [])
            values = {parse_date(c) or c for c in pool} if spec.get("type") == "date" else set(pool)
            cand_hit += v in values
        md_hits = sum(1 for k, v in expected_md.items() if str(metadata.get(k, "")).strip().lower() == str(v).strip().lower())
        calls = 1 + (1 if r2 else 0)
        in_tok = r1.input_tokens + (r2.input_tokens if r2 else 0)
        lat = r1.latency_ms + (r2.latency_ms if r2 else 0)
        totals["input_tokens"] += in_tok
        totals["latency_ms"] += lat
        totals["calls"] += calls
        rows.append({
            "file": entry["file"],
            "expected": f"{entry['category']}/{entry['subcategory']}",
            "predicted": f"{cat}/{sub_ans['choice']}",
            "category_confidence": cat_conf,
            "subcategory_confidence": sub_ans["confidence"],
            "reported_label": f"{cat}/{sub}" if sub else f"{cat}/(uncertain)",
            "category_correct": cat == entry["category"],
            "subcategory_correct": cat == entry["category"] and sub_ans["choice"] == entry["subcategory"],
            "metadata": metadata,
            "metadata_confidence": confidences,
            "metadata_expected": expected_md,
            "metadata_exact_matches": f"{md_hits}/{len(expected_md)}",
            "candidate_recall": f"{cand_hit}/{cand_total}",
            "field_plan": {**common_plan, **fam_plan},
            "calls": calls,
            "input_tokens": in_tok,
            "latency_ms": round(lat, 1),
            "est_cost_usd": round(in_tok / 1e6 * JEV_PRICE_PER_M_INPUT, 8),
        })
    n = len(rows)
    md_total = sum(len(r["metadata_expected"]) for r in rows)
    md_hit = sum(int(r["metadata_exact_matches"].split("/")[0]) for r in rows)
    summary = {
        "backend": jev.label,
        "model": getattr(jev, "model", None),
        "is_mock": jev.mock,
        "documents": n,
        "category_accuracy": round(sum(r["category_correct"] for r in rows) / n, 3),
        "subcategory_accuracy": round(sum(r["subcategory_correct"] for r in rows) / n, 3),
        "metadata_exact_match": f"{md_hit}/{md_total}",
        "candidate_recall_no_jev": "{}/{}".format(sum(int(r["candidate_recall"].split("/")[0]) for r in rows),
                                                  sum(int(r["candidate_recall"].split("/")[1]) for r in rows)),
        "calls": totals["calls"],
        "input_tokens": totals["input_tokens"],
        "token_source": "TypeSafe usage field" if not jev.mock else "cl100k estimate (proxy)",
        "est_cost_usd_total": round(totals["input_tokens"] / 1e6 * JEV_PRICE_PER_M_INPUT, 6),
        "mean_latency_ms_per_doc": round(totals["latency_ms"] / n, 1) if not jev.mock else None,
    }
    return {"summary": summary, "documents": rows}


# --------------------------------------------------------------------------- rerank

TOKEN_PATTERN = re.compile(r"[^\W_]+(?:'[^\W_]+)?", re.UNICODE)  # copied from APP/rag/vector_store.py


def tokenize_for_bm25(text: str) -> list[str]:
    return TOKEN_PATTERN.findall(text.lower())


class Dense:
    def __init__(self, model_name: str = "BAAI/bge-m3"):
        os.environ.setdefault("HF_HUB_OFFLINE", "1")  # use the local cache; never download silently
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(model_name, device="cpu")

    def encode(self, texts: list[str]):
        return self.model.encode(texts, normalize_embeddings=True, batch_size=8, show_progress_bar=False)


def hybrid_pool(query: str, passages: list[dict], bm25, dense_vecs, dense, pool_k: int) -> list[int]:
    """Mirror of APP/rag/vector_store.hybrid_retrieve without the quality penalty
    (all synthetic chunks pass) and before the reranker."""
    import numpy as np
    rrf_k, dense_w, bm25_w = 15, 0.65, 0.35
    kw = bm25.get_scores(tokenize_for_bm25(query))
    kw_rank = [i for i in np.argsort(kw)[::-1][:pool_k] if kw[i] > 0]
    scores: dict[int, float] = {}
    for rank, i in enumerate(kw_rank, 1):
        scores[int(i)] = scores.get(int(i), 0) + bm25_w / (rrf_k + rank)
    if dense is not None:
        qv = dense.encode([query])[0]
        sims = dense_vecs @ qv
        for rank, i in enumerate(np.argsort(sims)[::-1][:pool_k], 1):
            scores[int(i)] = scores.get(int(i), 0) + dense_w / (rrf_k + rank)
    return [i for i, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)][:pool_k]


class FlashRank:
    """Citely's current reranker: flashrank's default ms-marco-TinyBERT-L-2-v2."""
    label = "flashrank(TinyBERT-L-2, current Citely)"

    def __init__(self, cache_dir: str):
        from flashrank import Ranker, RerankRequest
        self._req = RerankRequest
        self.ranker = Ranker(cache_dir=cache_dir)

    def rerank(self, query, texts):
        ranked = self.ranker.rerank(self._req(query=query, passages=[{"id": str(i), "text": t} for i, t in enumerate(texts)]))
        return [int(r["id"]) for r in ranked], {}


class BgeReranker:
    label = "bge-reranker-v2-m3"

    def __init__(self):
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from sentence_transformers import CrossEncoder
        # BGE_RERANKER_PATH lets a locally downloaded snapshot be used without the HF cache.
        self.model = CrossEncoder(os.environ.get("BGE_RERANKER_PATH", "BAAI/bge-reranker-v2-m3"), device="cpu")

    def rerank(self, query, texts):
        scores = self.model.predict([(query, t) for t in texts], show_progress_bar=False)
        return sorted(range(len(texts)), key=lambda i: -scores[i]), {}


RELEVANCE_Q = {
    "type": "noul",
    "instructions": "Does `passage` contain the information needed to answer `query`?",
    "criteria": {
        "true": "The passage states the specific fact, rule or number the query asks for.",
        "false": "The passage is only on a related topic, or answers a different question.",
    },
}


class JevReranker:
    """One Noul per (query, passage) pair, as in docs.typesafe.ai/cookbooks/rerank_typesafe.md.
    Also returns per-passage nouls so the chunk-filter experiment can reuse them."""

    def __init__(self, jev, workers: int = 8):
        self.jev = jev
        self.label = jev.label + " noul rerank"
        self.workers = workers

    def rerank(self, query, texts):
        from concurrent.futures import ThreadPoolExecutor
        def one(t):
            return self.jev.system_one({"query": query, "passage": t}, {"relevant": RELEVANCE_Q})
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            results = list(pool.map(one, texts))
        wall = (time.perf_counter() - started) * 1000
        nouls = [r.answers["relevant"]["noul"] for r in results]
        order = sorted(range(len(texts)), key=lambda i: -nouls[i])
        return order, {"nouls": nouls, "input_tokens": sum(r.input_tokens for r in results),
                       "wall_ms": wall, "call_latencies_ms": [r.latency_ms for r in results]}


def metrics(ranks: list[int | None], ks=(1, 3, 5)) -> dict:
    n = len(ranks)
    out = {f"hit@{k}": round(sum(1 for r in ranks if r is not None and r <= k) / n, 3) for k in ks}
    out["MRR"] = round(sum(1 / r for r in ranks if r) / n, 3)
    return out


def run_rerank(jev, args) -> dict:
    from rank_bm25 import BM25Okapi
    data = json.loads((HERE / "rerank_set.json").read_text())
    passages, queries = data["passages"], data["queries"]
    texts = [p["text"] for p in passages]
    idx = {p["id"]: i for i, p in enumerate(passages)}
    bm25 = BM25Okapi([tokenize_for_bm25(t) for t in texts])

    dense = dense_vecs = None
    notes = []
    if args.dense:
        try:
            dense = Dense()
            dense_vecs = dense.encode(texts)
        except Exception as exc:
            notes.append(f"dense retrieval unavailable ({type(exc).__name__}: {exc}); pool is BM25-only")
            dense = None
    else:
        notes.append("pool is BM25-only (run with --dense to add bge-m3 as in production)")

    rerankers = []
    try:
        cache = args.flashrank_cache
        rerankers.append(FlashRank(cache))
    except Exception as exc:
        notes.append(f"flashrank unavailable: {type(exc).__name__}: {exc}")
    if args.bge_reranker:
        try:
            rerankers.append(BgeReranker())
        except Exception as exc:
            notes.append(f"bge-reranker-v2-m3 unavailable (not in local HF cache?): {type(exc).__name__}")
    if jev is not None:
        rerankers.append(JevReranker(jev))

    pool_ranks, base_ranks = [], []
    per = {r.label: {"ranks": [], "latency_ms": [], "input_tokens": 0, "filter": []} for r in rerankers}
    for item in queries:
        gold = idx[item["gold"]]
        pool = hybrid_pool(item["q"], passages, bm25, dense_vecs, dense, args.pool)
        pool_ranks.append(pool.index(gold) + 1 if gold in pool else None)
        base_ranks.append(pool.index(gold) + 1 if gold in pool else None)
        pool_texts = [texts[i] for i in pool]
        for rr in rerankers:
            started = time.perf_counter()
            order, extra = rr.rerank(item["q"], pool_texts)
            ms = (time.perf_counter() - started) * 1000
            ranked = [pool[i] for i in order]
            per[rr.label]["ranks"].append(ranked.index(gold) + 1 if gold in ranked else None)
            per[rr.label]["latency_ms"].append(round(extra.get("wall_ms", ms), 1))
            per[rr.label]["input_tokens"] += extra.get("input_tokens", 0)
            if "nouls" in extra:
                # Chunk-filter experiment: of the top_n chunks Citely would send to the
                # answer model, which would a noul threshold drop, and is gold kept?
                top = order[: args.top_n]
                kept = [i for i in top if extra["nouls"][i] >= args.noul_threshold]
                dropped_tokens = sum(approx_tokens(pool_texts[i]) for i in top if i not in kept)
                per[rr.label]["filter"].append({
                    "kept": len(kept), "of": len(top), "gold_kept": any(pool[i] == gold for i in kept),
                    "gold_in_top": any(pool[i] == gold for i in top), "tokens_dropped": dropped_tokens})

    out = {
        "notes": notes,
        "queries": len(queries),
        "corpus_passages": len(passages),
        "pool_k": args.pool,
        "pool_recall": round(sum(1 for r in pool_ranks if r) / len(queries), 3),
        "results": {"hybrid RRF order (no reranker)": metrics(base_ranks)},
        "latency_ms_median": {},
        "per_query_gold_rank": {"hybrid RRF order (no reranker)": base_ranks},
    }
    for label, d in per.items():
        out["results"][label] = metrics(d["ranks"])
        out["per_query_gold_rank"][label] = d["ranks"]
        lats = sorted(d["latency_ms"])
        is_mock_row = "[MOCK]" in label
        out["latency_ms_median"][label] = None if is_mock_row else (lats[len(lats) // 2] if lats else None)
        if d["input_tokens"]:
            out.setdefault("jev_cost", {})[label] = {
                "input_tokens": d["input_tokens"],
                "token_source": "TypeSafe usage field" if jev and not jev.mock else "cl100k estimate (proxy)",
                "est_usd_total": round(d["input_tokens"] / 1e6 * JEV_PRICE_PER_M_INPUT, 6),
                "est_usd_per_query": round(d["input_tokens"] / len(queries) / 1e6 * JEV_PRICE_PER_M_INPUT, 8),
            }
        if d["filter"]:
            f = d["filter"]
            out.setdefault("chunk_filter", {})[label] = {
                "threshold": args.noul_threshold,
                "top_n": args.top_n,
                "mean_chunks_kept": round(sum(x["kept"] for x in f) / len(f), 2),
                "gold_lost_by_filter": sum(1 for x in f if x["gold_in_top"] and not x["gold_kept"]),
                "mean_context_tokens_dropped": round(sum(x["tokens_dropped"] for x in f) / len(f), 1),
            }
    if jev is not None and jev.mock:
        out["notes"].append("Rows labelled jev[MOCK] come from a lexical stand-in, not Jev. Ignore their quality numbers.")
    return out


# --------------------------------------------------------------------------- main

def _print(title: str, obj: Any) -> None:
    print(f"\n=== {title} ===")
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("experiment", choices=["classify", "rerank", "all"])
    ap.add_argument("--jev", choices=["live", "mock", "off"], default="mock")
    ap.add_argument("--dense", action="store_true", help="add bge-m3 dense retrieval to the pool (local HF cache)")
    ap.add_argument("--bge-reranker", action="store_true", help="also run BAAI/bge-reranker-v2-m3 if cached locally")
    ap.add_argument("--flashrank-cache", default=os.environ.get("FLASHRANK_CACHE_DIR", str(HERE / ".flashrank_cache")))
    ap.add_argument("--pool", type=int, default=10, help="candidate pool handed to the reranker")
    ap.add_argument("--top-n", type=int, default=5, help="chunks Citely sends to the answer model (top_k default 5)")
    ap.add_argument("--noul-threshold", type=float, default=0.2)
    ap.add_argument("--sub-threshold", type=float, default=0.6, help="subcategory confidence gate")
    ap.add_argument("--save", action="store_true", help="write results JSON under research/jev/results/")
    args = ap.parse_args(argv)

    jev = build_jev(args.jev)
    if args.experiment in ("classify", "all") and jev is None:
        sys.exit("classify needs --jev live or --jev mock")
    report: dict[str, Any] = {"run_at": datetime.now().isoformat(timespec="seconds"), "jev_mode": args.jev,
                              "warning": "MOCK backend: quality numbers for Jev rows are NOT Jev results" if args.jev == "mock" else None}
    if args.experiment in ("classify", "all"):
        report["classify"] = run_classify(jev, args)
        _print("classify summary", report["classify"]["summary"])
        for row in report["classify"]["documents"]:
            print(f"  {row['file']:<28} expected {row['expected']:<42} got {row['predicted']:<42} "
                  f"cat_conf={row['category_confidence']:.2f} md={row['metadata_exact_matches']} cand={row['candidate_recall']}")
    if args.experiment in ("rerank", "all"):
        report["rerank"] = run_rerank(jev, args)
        _print("rerank", {k: v for k, v in report["rerank"].items() if k != "per_query_gold_rank"})
    if args.save:
        RESULTS.mkdir(exist_ok=True)
        path = RESULTS / f"{args.experiment}-{args.jev}{'-dense' if args.dense else ''}.json"
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False))
        print(f"\nsaved {path.relative_to(HERE.parent.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
