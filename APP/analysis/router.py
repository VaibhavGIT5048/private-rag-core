"""Which way a question is answered (Epic 04 T4.1.6.10), decided in code, with no model call:
passages (ordinary retrieval), multi_part (retrieval for each part), overview (the whole document, summarised), or
whole_document (every page read, records extracted and counted by code). The person can always choose the other way."""
from __future__ import annotations

import re

_CALCULATE = re.compile(r"\b(totals?|totall?ed|sum|sums|add(?:ed)?\s+up|add\s+together|combined|aggregate|average|mean|count|how many|highest|lowest|largest|"
                        r"smallest|maximum|minimum|consolidat\w+|break\s?down|tabulate)\b", re.I)
_RECORDS = re.compile(r"\b(invoices|receipts|bills|transactions|orders|payments|expenses|records|entries|statements|purchases|claims|line items)\b", re.I)
_SCOPE = re.compile(r"\b(all(?:\s+(?:the|of\s+the|these))?|every|each|across|entire|whole)\b", re.I)
_GROUPED = re.compile(r"\b(total|spend|amount|sum|count|average)\w*\b.{0,40}\b(per|by|for each)\s+(vendor|supplier|month|category|customer|client|date)\b", re.I)
_LISTING = re.compile(r"\b(table|list|spreadsheet|extract|pull out)\b.{0,80}\b(all|every|each)\b|\b(extract|tabulate)\b.{0,60}\b(invoices|receipts|bills|records|transactions)\b", re.I)
_ONE_RECORD = re.compile(r"\b(this|the first|the second|the last|that)\s+(invoice|receipt|bill|record|transaction)\b|\b(invoice|receipt|bill)\s+(?:no\.?\s*|number\s+|#\s*)?[A-Z]{1,6}-?\d", re.I)
_NOT_RECORDS = re.compile(r"\bhow many (pages|words|sections|chapters)\b", re.I)
_PART_BREAK = re.compile(r"(?<=\?)\s+(?:and\s+|also\s+|then\s+)?|\s+(?:and also|and then also)\s+|\n+", re.I)


def is_calculation(question: str) -> bool:
    text = question or ""
    if _NOT_RECORDS.search(text):
        return False
    many = bool(_RECORDS.search(text))
    scope = bool(_SCOPE.search(text))
    if _ONE_RECORD.search(text) and not scope:
        return False
    if _GROUPED.search(text) or _LISTING.search(text):
        return True
    return bool(_CALCULATE.search(text)) and (many or (scope and bool(re.search(r"\bpages\b", text, re.I))))


def parts(question: str) -> list[str]:
    """The separate questions in one message. Short fragments stay with their neighbour."""
    found = [p.strip() for p in _PART_BREAK.split(question or "") if p and p.strip()]
    if len(found) < 2 or any(len(p.split()) < 3 for p in found):
        return [(question or "").strip()]
    return found[:4]


def split_for_calculation(question: str) -> tuple[str, str]:
    """(the calculation part, the other questions) of one message."""
    pieces = parts(question)
    calc = [p for p in pieces if is_calculation(p)]
    if not calc:
        return question.strip(), ""
    return " ".join(calc), " ".join(p for p in pieces if p not in calc)


def strategy(question: str, mode: str = "auto") -> str:
    if mode == "whole_document":
        return "whole_document"
    if mode != "passages" and is_calculation(question):
        return "whole_document"
    from APP.rag import answer_style      # here: importing APP.rag imports the service, which imports this module

    if answer_style.is_overview(question):
        return "overview"
    return "multi_part" if len(parts(question)) > 1 else "passages"
