"""Automatic category tagging of uploaded documents.

Each upload is tagged with one subcategory from taxonomy.json (its category
follows from it), shown in the workspace as "Category › Subcategory".

TypeSafe's Jev answers first: one choice question over every subcategory,
which in our evaluation (research/jev/eval_v2) beat asking for the category
first and beat gpt-5-mini on accuracy, speed and cost. When Jev is not
configured, fails, or is unsure, gpt-5-mini (the chat model the service
already uses) answers instead. When neither can, the document stays
uncategorised; tagging never fails an upload.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import structlog

logger = structlog.get_logger("categorize")

TAXONOMY: dict = json.loads((Path(__file__).with_name("taxonomy.json")).read_text(encoding="utf-8"))
PARENT = {sub: cat for cat, c in TAXONOMY.items() for sub in c["subcategories"]}

JEV_URL = os.getenv("JEV_URL", "https://api.typesafe.ai/v1/systemone")
# Pinned: the "latest" alias moves, and a new model would shift confidences.
JEV_MODEL = os.getenv("JEV_MODEL", "jev-1.14.0")
JEV_TIMEOUT_SECONDS = float(os.getenv("JEV_TIMEOUT_SECONDS", "15"))
# Below this Jev's answer is a near tie between subcategories; gpt-5-mini decides.
JEV_MIN_CONFIDENCE = float(os.getenv("JEV_MIN_CONFIDENCE", "0.5"))
# What is sent: the file name and the opening of the extracted text.
MAX_TEXT_CHARS = 8000


def enabled() -> bool:
    return os.getenv("AUTO_CATEGORIZE", "true").strip().lower() not in {"0", "false", "no", "off"}


def label_for(subcategory: str) -> str:
    category = PARENT[subcategory]
    return f'{TAXONOMY[category]["label"]} › {TAXONOMY[category]["subcategories"][subcategory]["label"]}'


@dataclass(frozen=True, slots=True)
class Categorization:
    category: str
    subcategory: str
    label: str
    confidence: float | None
    source: str                     # "jev" or the fallback chat model's name


def _state(filename: str, text: str) -> str:
    return f"File name: {filename}\n\n{(text or '').strip()[:MAX_TEXT_CHARS]}"


def _options() -> dict[str, str]:
    return {sub: f'{TAXONOMY[PARENT[sub]]["label"]}: {c["description"]}'
            for cat in TAXONOMY.values() for sub, c in cat["subcategories"].items()}


class JevError(RuntimeError):
    pass


class JevUnassignable(JevError):
    """Jev answered, but with nothing in the taxonomy: an answer, not an outage."""


class Unassignable(ValueError):
    """The chat model answered, but with nothing in the taxonomy: an answer, not an outage."""


class _Unassignable:
    def __repr__(self) -> str:
        return "UNASSIGNABLE"


# What categorize returns when a classifier answered and none could name a category. None means no answer (an
# outage, a timeout, a rate limit): the document is tried again later, bounded, and ends "failed" if it never works.
UNASSIGNABLE = _Unassignable()


def ask_jev(filename: str, text: str, api_key: str) -> tuple[str, float]:
    """(subcategory, confidence) from Jev. Raises JevError on any failure."""
    body = json.dumps({"model": JEV_MODEL, "state": _state(filename, text), "questions": {"doc_type": {
        "type": "choice",
        "instructions": "What type of document is this? Pick the single best match.",
        "criteria": _options(),
    }}}).encode("utf-8")
    delay = 1.0
    for attempt in range(3):
        request = urllib.request.Request(JEV_URL, data=body, method="POST", headers={
            "Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=JEV_TIMEOUT_SECONDS) as response:
                answer = json.loads(response.read().decode("utf-8"))["answers"]["doc_type"]
            choice = answer.get("choice")
            if choice not in PARENT:
                raise JevUnassignable(f"Jev answered with an unknown option: {choice!r}")
            return choice, float(answer.get("confidence") or 0.0)
        except urllib.error.HTTPError as exc:
            # 429 (rate limit) and 529 (overloaded) are worth a short retry.
            if exc.code in (429, 529) and attempt < 2:
                time.sleep(delay)
                delay *= 2
                continue
            raise JevError(f"Jev returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
            raise JevError(f"Jev request failed: {exc}") from exc
    raise JevError("Jev kept answering 429/529")


def ask_chat_model(filename: str, text: str, chat_provider) -> str:
    """A subcategory from the service's chat model, forced to a valid option."""
    schema = {"name": "doc_type", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": ["subcategory"],
        "properties": {"subcategory": {"type": "string", "enum": list(PARENT)}}}}
    system = ("You classify documents for a document library. Read the document and pick the single "
              "subcategory that best describes it. Subcategories:\n"
              + "\n".join(f"- {sub}: {description}" for sub, description in _options().items()))
    kwargs = {"model": chat_provider.chat_model,
              "messages": [{"role": "system", "content": system},
                           {"role": "user", "content": _state(filename, text)}],
              "response_format": {"type": "json_schema", "json_schema": schema}}
    effort = getattr(chat_provider, "reasoning_effort", None)
    if effort:
        kwargs["reasoning_effort"] = effort
    from APP.providers.chat import structured_completion
    subcategory = json.loads(structured_completion(chat_provider, kwargs, "categorize") or "{}").get("subcategory")
    if subcategory not in PARENT:
        raise Unassignable(f"The chat model answered with an unknown option: {subcategory!r}")
    return subcategory


def categorize(filename: str, text: str, chat_provider=None):
    """A Categorization from Jev first, the chat model as fallback. None when no classifier could answer (outage,
    timeout, rate limit: retry later); UNASSIGNABLE when a classifier answered and none could name a category.
    Propagates a policy refusal when there is no usable Jev result."""
    from APP.ai import gateway

    api_key = os.getenv("TYPESAFE_API_KEY", "").strip()
    jev_guess: tuple[str, float] | None = None
    unassignable = outage = False
    if api_key:
        try:
            jev_guess = ask_jev(filename, text, api_key)
            if jev_guess[1] >= JEV_MIN_CONFIDENCE:
                return Categorization(PARENT[jev_guess[0]], jev_guess[0], label_for(jev_guess[0]), jev_guess[1], "jev")
            logger.info("categorize_jev_unsure", extension=Path(filename).suffix.lower(), choice=jev_guess[0], confidence=jev_guess[1])
        except JevUnassignable as exc:
            unassignable = True
            logger.warning("categorize_jev_unassignable", extension=Path(filename).suffix.lower(), error=str(exc))
        except JevError as exc:
            outage = True
            logger.warning("categorize_jev_failed", extension=Path(filename).suffix.lower(), error=str(exc))
    if chat_provider is not None:
        try:
            subcategory = ask_chat_model(filename, text, chat_provider)
            return Categorization(PARENT[subcategory], subcategory, label_for(subcategory), None,
                                  str(getattr(chat_provider, "chat_model", "chat")))
        except Unassignable as exc:
            unassignable = True
            logger.warning("categorize_fallback_unassignable", extension=Path(filename).suffix.lower(), error=str(exc))
        except gateway.Refused:
            if jev_guess is None:
                raise
        except Exception as exc:  # noqa: BLE001 — logged; the upload must still succeed
            outage = True
            logger.warning("categorize_fallback_failed", extension=Path(filename).suffix.lower(), error=str(exc))
    if jev_guess is not None:
        # Both asked and the fallback failed: an unsure Jev answer still beats none.
        return Categorization(PARENT[jev_guess[0]], jev_guess[0], label_for(jev_guess[0]), jev_guess[1], "jev")
    # An outage anywhere means a classifier might still name it later: only when nobody failed is it unassignable.
    return UNASSIGNABLE if unassignable and not outage else None
