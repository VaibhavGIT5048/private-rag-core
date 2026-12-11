"""Which way a question is answered (Epic 04 T4.1.6.10), decided in code, with no model call:
passages (ordinary retrieval), multi_part (retrieval for each part), overview (the whole document, summarised), or
whole_document (every page read, records extracted and counted by code). The person can always choose the other way."""
from __future__ import annotations

import re

_CALCULATE = re.compile(r"\b(totals?|totall?ed|sum|sums|add(?:ed)?\s+up|add\s+together|combined|aggregate|average|avg|mean|count|how many|highest|lowest|largest|"
                        r"smallest|maximum|minimum|consolidat\w+|break\s?down|tabulate|how\s+much|come\s+to|overall|owed|"
                        r"percent(?:age)?s?|per\s?cent|share|discount(?:ed)?|margins?|mark-?ups?|(?:with|without|including|excluding|plus|minus|inclusive\s+of|exclusive\s+of)\s+(?:\d+(?:\.\d+)?\s*(?:%|percent)\s*)?(?:tax|gst|vat)|proportion|ratio|medians?|variance|std\.?\s*dev\w*|standard\s+deviation|percentiles?|quantiles?|weighted)\b|%", re.I)
# Words that ask for a figure but, alone, not for every page to be read ("how much did the company earn according to the statements?").
# They count only with a word for all of them (all, every, each, across, entire, whole).
_WEAK = re.compile(r"\b(how\s+much|come\s+to|owed|overall|discount(?:ed)?|margins?|mark-?ups?|(?:with|without|including|excluding|plus|minus|inclusive\s+of|exclusive\s+of)\s+(?:\d+(?:\.\d+)?\s*(?:%|percent)\s*)?(?:tax|gst|vat))\b", re.I)
_RECORDS = re.compile(r"\b(invoices|receipts|bills|transactions|orders|payments|expenses|records|entries|statements|purchases|claims|line items)\b|"
                      r"\b(?:invoice|receipt|bill|payment|transaction|order|expense)\s+(?:totals?|amounts?|values?|figures?)\b|"
                      r"\b(?:every|each|per|average|avg|mean)\s+(?:invoice|receipt|bill|transaction|order|payment|expense|record|entry|statement|purchase|claim)\b", re.I)
_SCOPE = re.compile(r"\b(all(?:\s+(?:the|of\s+the|these))?|every|each|across|entire|whole)\b", re.I)
_GROUPED = re.compile(r"\b(total|spen[dt]|paid|pay|cost|amount|sum|count|average)\w*\b.{0,40}\b(per|by|(?:for|with|on|to|from)\s+each)\s+(vendor|supplier|month|category|customer|client|date)\b", re.I)
_RANKED = re.compile(r"\bwhich\s+(vendor|supplier|customer|client|category|month)\b.{0,50}\b(most|least|highest|lowest|largest|smallest|biggest)\b", re.I)
_LISTING = re.compile(r"\b(table|list|spreadsheet|extract|pull out)\b.{0,80}\b(all|every|each)\b|\b(extract|tabulate)\b.{0,60}\b(invoices|receipts|bills|records|transactions)\b", re.I)
_ONE_RECORD = re.compile(r"\b(this|the first|the second|the last|that)\s+(invoice|receipt|bill|record|transaction)\b|\b(invoice|receipt|bill)\s+(?:no\.?\s*|number\s+|#\s*)?[A-Z]{1,6}-?\d", re.I)
_NOT_RECORDS = re.compile(r"\bhow many (pages|words|sections|chapters)\b", re.I)
_PART_BREAK = re.compile(r"(?<=\?)\s+(?:and\s+|also\s+|then\s+)?|\s+(?:and also|and then also)\s+|\n+", re.I)

# Words the routing depends on. A word one letter away from exactly one of them (a typo: "totl", "invoces", "avrage") is read as it,
# for routing only: the model is still given the person's own words.
_ROUTING_WORDS = ("total", "totals", "average", "invoices", "receipts", "transactions", "payments", "expenses", "statements", "purchases",
                  "percent", "percentage")
# Real words one edit from a routing word, which are never typos of it.
_LEFT_ALONE = frozenset(("invoice", "receipt", "transaction", "payment", "expense", "statement", "purchase", "percents", "totaled"))
_WORD = re.compile(r"[A-Za-z]{4,}")
# A follow-up refers back ("those", "it") or continues ("and the average?", "what about the highest?").
_REFERS_BACK = re.compile(r"\b(it|its|they|them|their|that|those|these|same|ones?)\b|^\s*(?:and|also|then|now|what about|how about)\b", re.I)
MAX_RESOLVED_CHARS = 1200
FOLLOW_UP = "\nFollow-up: "    # joins a follow-up to the calculation it follows; such a question is one calculation, never split
MAX_CHAIN = 3              # follow-ups of follow-ups followed back at most this far
FOLLOWED = ("whole_document", "combined")


def _one_edit(a: str, b: str) -> bool:
    """True if a becomes b by one insertion, deletion, substitution, or swap of two neighbouring letters."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long = (a, b) if len(a) < len(b) else (b, a)
    return any(long[:i] + long[i + 1:] == short for i in range(len(long)))


def normal(question: str) -> str:
    """The question with each typo of a routing word corrected, when exactly one routing word is one edit away."""
    def fix(match):
        word = match[0]
        if word.casefold() in _ROUTING_WORDS or word.casefold() in _LEFT_ALONE:
            return word
        near = [w for w in _ROUTING_WORDS if _one_edit(word.casefold(), w)]
        if len(near) != 1:
            return word
        return near[0].capitalize() if word[0].isupper() else near[0]
    return _WORD.sub(fix, question or "")


def may_follow(question: str) -> bool:
    """Cheap first test: only a question that refers back and asks for a calculation can be a follow-up to one."""
    text = question or ""
    return bool(_REFERS_BACK.search(text)) and bool(_CALCULATE.search(normal(text))) and not is_calculation(text)


def routed(question: str, earlier) -> str:
    """resolve(), reading the earlier turns only when the question could follow one. earlier: a callable returning them."""
    return resolve(question, [dict(t) for t in earlier()]) if may_follow(question) else (question or "").strip()


def resolve(question: str, earlier: list, _depth: int = 0) -> str:
    """The question to route, plan and price, for a follow-up to a calculation: "and the average for those?" right after "total of all
    invoices from Acme" keeps that scope. Only the latest earlier turn is followed, only when it was itself a calculation, and only
    when the new question asks for a calculation and refers back to it. The pages are read again: the earlier answer's figures are
    never reused. `earlier`: the conversation's turns before this one, oldest first, each with its question and strategy."""
    text = (question or "").strip()
    if not earlier or not _REFERS_BACK.search(text) or not _CALCULATE.search(normal(text)):
        return text
    last = earlier[-1]
    previous = str(last.get("question") or "")
    if last.get("strategy") not in FOLLOWED or not previous.strip() or is_calculation(text):
        return text
    # The earlier question may itself have been a follow-up ("and the average for those?"): it carries what it followed.
    chained = resolve(previous, earlier[:-1], _depth + 1) if _depth < MAX_CHAIN else previous.strip()
    calculation = chained if chained != previous.strip() else split_for_calculation(previous)[0]
    room = MAX_RESOLVED_CHARS - len(text) - len(FOLLOW_UP)
    if room < 20:
        return text
    return f"{calculation.strip()[:room]}{FOLLOW_UP}{text}"


# A rate, a term and a way of asking ("calculate", "what would") together ask for interest, a loan payment or a present value; the words
# alone ("what is the interest rate in the agreement?") only look something up.
_FINANCE = re.compile(r"\b(compound\s+interest|simple\s+interest|interest|loan\s+payments?|(?:monthly|weekly|quarterly)\s+payments?|instal?lments?|emi|amorti[sz]\w*|present\s+value|future\s+value)\b", re.I)
_PERCENT = re.compile(r"\d\s*(?:%|percent\b|per\s?cent\b)", re.I)
_TERM = re.compile(r"\d\s*-?\s*(?:years?|yrs?|months?)\b", re.I)
_ASKS_TO_COMPUTE = re.compile(r"\b(calculate|compute|work\s+out|what\s+(?:would|will)|how\s+much\s+(?:would|will|is|are)|what\s+is\s+the)\b", re.I)


# Estimates (a what-if, scenarios, a forecast) are worked out from the records read, so they need records, and a lookup of the word
# ("what is the forecast in the report?") is not one.
_ESTIMATE = re.compile(r"\b(forecast\w*|project(?:ion|ed)?s?|extrapolat\w+|trend|scenarios?|what[- ]?if|estimate[sd]?|predict\w*)\b|\bif\b.{0,60}\d\s*(?:%|percent)", re.I)
# Probability and expected value are worked out from the records read: the words need a record to count.
_PROBABILITY = re.compile(r"\b(probabilit(?:y|ies)|chances?|likelihood|odds|expected\s+value)\b", re.I)
_A_RECORD = re.compile(r"\b(?:an?|any|one|each|every|the)\s+(?:invoice|receipt|bill|payment|transaction|order|expense|record|entry|claim|purchase)s?\b|"
                       r"\b(?:invoices|receipts|bills|payments|transactions|orders|expenses|records|entries|claims|purchases|outcomes?)\b", re.I)


# Arithmetic written out, a root or a power, or a unit conversion. Dates, page ranges and numbers like 978-3-16 are not arithmetic: an
# operator needs digits and spaces around it, except + * ^ which are only ever arithmetic between digits.
_ARITHMETIC = re.compile(r"\d\s*[+*^×÷x]\s*\d|\d\s+[-/]\s+\d|\)\s*[-+*/^]\s*[\d(]|\b(?:square|cube)\s+root\b|\bsqrt\b|\b(?:squared|cubed)\b|\bto\s+the\s+power\b", re.I)
_LOOKUP_PHRASE = re.compile(r"\b(according\s+to|stated\s+in|described\s+in|in\s+section|on\s+page|in\s+this\s+(?:guide|document|paper))\b", re.I)
_ARITHMETIC_ASK = re.compile(r"\b(calculate|compute|work\s+out|evaluate|solve|what\s+is|what's|how\s+much\s+is|what\s+would)\b", re.I)
_CONVERSION = re.compile(r"\b(?<![\d,.])(\d[\d,]{0,40}(?:\.\d{1,18})?)\s*([A-Za-z]+)\s+(?:to|in|into|as)\s+([A-Za-z]+)\b", re.I)


def _asks_for_arithmetic_or_units(text: str) -> bool:
    if _LOOKUP_PHRASE.search(text):
        return False
    if _ARITHMETIC.search(text) and _ARITHMETIC_ASK.search(text):
        return True
    if re.search(r"\bconvert\b", text, re.I) or _ASKS_TO_COMPUTE.search(text) or re.search(r"\bhow\s+many\b", text, re.I):
        return any(_unit_kind(a) and _unit_kind(a) == _unit_kind(b) for _, a, b in _CONVERSION.findall(text)) or \
            bool(re.search(r"\bhow\s+many\s+(\w+)\s+is\s+\d", text, re.I) and any(_unit_kind(w) for w in re.findall(r"[A-Za-z]+", text)))
    return False


def _unit_kind(word: str) -> str | None:
    from APP.analysis import expression
    unit = expression._unit(word)
    if unit in expression._TEMPERATURE:
        return "temperature"
    return next((kind for kind, table in expression._FACTORS.items() if unit in table), None)


def is_calculation(question: str) -> bool:
    text = normal(question)
    if _NOT_RECORDS.search(text):
        return False
    if _asks_for_arithmetic_or_units(text):
        return True
    if _ESTIMATE.search(text) and _A_RECORD.search(text) and not _ONE_RECORD.search(text) \
            and not re.search(r"\b(according\s+to|stated\s+in|described\s+in|in\s+section|does\s+the\s+(?:report|contract|agreement)|what\s+is\s+the\s+(?:forecast|projection|estimate))\b", text, re.I):
        return True
    if _PROBABILITY.search(text) and _A_RECORD.search(text) and not _ONE_RECORD.search(text) \
            and not re.search(r"\b(according\s+to|stated\s+in|described\s+in|in\s+section|the\s+(?:contract|agreement|policy)\s+say)\b", text, re.I):
        return True
    if _FINANCE.search(text) and _PERCENT.search(text) and _TERM.search(text) and _ASKS_TO_COMPUTE.search(text) \
            and not re.search(r"\b(according\s+to|stated\s+in|described\s+in|in\s+section)\b", text, re.I):
        return True
    many = bool(_RECORDS.search(text))
    scope = bool(_SCOPE.search(text))
    if _ONE_RECORD.search(text) and not scope:
        return False
    if _GROUPED.search(text) or _RANKED.search(text) or _LISTING.search(text):
        return True
    strong = bool(_CALCULATE.search(_WEAK.sub(" ", text)))
    asks = strong or (bool(_WEAK.search(text)) and scope)
    return asks and (many or (scope and bool(re.search(r"\bpages\b", text, re.I))))


def parts(question: str) -> list[str]:
    """The separate questions in one message. Short fragments stay with their neighbour."""
    found = [p.strip() for p in _PART_BREAK.split(question or "") if p and p.strip()]
    if len(found) < 2 or any(len(p.split()) < 3 for p in found):
        return [(question or "").strip()]
    return found[:4]


def split_for_calculation(question: str) -> tuple[str, str]:
    """(the calculation part, the other questions) of one message."""
    if FOLLOW_UP in (question or ""):
        # A follow-up joined to the calculation it follows ("<earlier>\nFollow-up: <new>"): the new text may hold other questions too
        # ("and the average of those? Also who signed it?"). Its follow-up part is planned with the earlier question; the rest is not.
        head, tail = question.split(FOLLOW_UP, 1)
        pieces = parts(tail)
        mine = next((p for p in pieces if _REFERS_BACK.search(p) and _CALCULATE.search(normal(p))), None)
        if mine is None:
            return question.strip(), ""
        return f"{head}{FOLLOW_UP}{mine}".strip(), " ".join(p for p in pieces if p is not mine)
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
