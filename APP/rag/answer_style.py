"""What kind of answer was asked for, and how it should look.

Two things are decided here, both without a model call:

- Is it a question about the whole document ("summarise this", "key points")?
  Those can't be answered from the few passages that happen to match the
  question's words, so retrieval samples the document from start to end.
- How should the answer be laid out: a word count ("in about 300 words"), a
  list, a numbered list, a table, a paragraph, brief?

The style only ever changes the SHAPE of an answer. It reaches the model as
a fixed sentence built from a small set of choices and one number, never as
the person's own words, so it cannot carry instructions; and every rule of
grounding (answer only from the passages, a verbatim quote for each claim,
the evidence check afterwards) is unchanged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

LAYOUTS = ("bullets", "numbered", "table", "paragraphs")
MIN_WORDS, MAX_WORDS = 20, 800
BRIEF_WORDS = 80
ONE_SENTENCE_WORDS = 35
TOLERANCE = 0.15            # "about N words" means within 15 % of N


@dataclass(frozen=True)
class AnswerStyle:
    words: int | None = None          # the number asked for
    mode: str = "about"               # "about", "at_most" or "at_least"
    layout: str | None = None         # one of LAYOUTS, or None for the model's choice
    brief: bool = False               # asked for it short, no number given

    @property
    def custom(self) -> bool:
        return bool(self.words or self.layout or self.brief)


# --------------------------------------------------------------------------- #
# Reading the question
# --------------------------------------------------------------------------- #

_AT_MOST = r"(?:under|below|less than|fewer than|at most|no more than|max(?:imum)?(?: of)?|up to|within|not (?:more|longer) than)"
_AT_LEAST = r"(?:at least|minimum(?: of)?|more than|over|no (?:fewer|less) than)"
_WORDS = re.compile(rf"(?:\b(?P<pre>{_AT_MOST}|{_AT_LEAST}|about|around|approximately|approx\.?|roughly|exactly|in|of)\s+)?"
                    r"(?P<n>\d{1,4})[\s-]*(?:words?|w)\b", re.I)

_LAYOUT_PATTERNS = (
    ("table", re.compile(r"\b(?:table|tabular|in a grid|as a grid)\b", re.I)),
    ("numbered", re.compile(r"\b(?:numbered|numbering|number(?:ed)? (?:list|points|bullets)|step[- ]by[- ]step|steps?\b|ordered list)", re.I)),
    ("bullets", re.compile(r"\b(?:bullet(?:ed|s)?(?: points?| list)?|bulleted|key points|dot points|point[- ]wise|in points|as a list|list (?:of|the))\b", re.I)),
    ("paragraphs", re.compile(r"\b(?:in (?:a|one|two|three|\d) paragraphs?|as (?:a )?paragraphs?|prose|flowing text|essay)\b", re.I)),
)
_ONE_SENTENCE = re.compile(r"\b(?:in|as) (?:one|a single|1) (?:sentence|line)\b|\bone[- ](?:sentence|liner)\b|\btl;?dr\b", re.I)
_BRIEF = re.compile(r"\b(?:brief(?:ly)?|short(?:ly)?|concise(?:ly)?|quick(?:ly)?|in a nutshell|succinct(?:ly)?)\b", re.I)

_OVERVIEW = re.compile(
    r"\b(?:summar(?:y|ise|ize|ies|ising|izing)|overview|tl;?dr|synopsis|abstract|gist|recap|"
    r"(?:key|main|major|important|core) (?:points?|takeaways?|findings?|ideas?|themes?|conclusions?|highlights?|messages?)|"
    r"highlights|takeaways|"
    r"what(?:'s| is| are) (?:this|the|that) (?:document|doc|file|report|paper|deck|presentation|sheet|spreadsheet|pdf|article|text)(?: about)?|"
    r"what (?:does|do) (?:this|the|that) (?:document|doc|file|report|paper|deck|presentation|sheet|spreadsheet|pdf|article) "
    r"(?:say|cover|contain|discuss|describe|talk about)|"
    r"(?:explain|describe|walk me through|go through) (?:this|the|that) (?:document|doc|file|report|paper|deck|presentation|sheet|spreadsheet|pdf|article))\b",
    re.I)


def _clamp(n: int) -> int:
    return max(MIN_WORDS, min(MAX_WORDS, n))


def parse_style(question: str, answer_format: str | None = None, target_words: int | None = None) -> AnswerStyle:
    """The style asked for. The format controls are a standing default; what
    the question itself asks for ("in 100 words", "as a table") wins over it."""
    text = question or ""
    words, mode = None, "about"
    found = _WORDS.search(text)
    if found:
        n = int(found.group("n"))
        pre = (found.group("pre") or "").lower()
        if n >= MIN_WORDS // 2:                      # "3 words" is a phrase, not a length
            words = _clamp(n)
            mode = "at_most" if re.fullmatch(_AT_MOST, pre) else "at_least" if re.fullmatch(_AT_LEAST, pre) else "about"
    layout = next((name for name, pattern in _LAYOUT_PATTERNS if pattern.search(text)), None)
    brief = False
    if words is None:
        if _ONE_SENTENCE.search(text):
            words, mode = ONE_SENTENCE_WORDS, "at_most"
        elif _BRIEF.search(text):
            brief = True
    if layout is None and answer_format in LAYOUTS:
        layout = answer_format
    if words is None and not brief and target_words:
        words, mode = _clamp(int(target_words)), "about"
    return AnswerStyle(words=words, mode=mode, layout=layout, brief=brief and not words)


def is_overview(question: str) -> bool:
    """A question about the document as a whole, not about one thing in it."""
    return bool(_OVERVIEW.search(question or ""))


# --------------------------------------------------------------------------- #
# Telling the model (fixed wording; only choices and one number go in)
# --------------------------------------------------------------------------- #

def bounds(style: AnswerStyle) -> tuple[int, int] | None:
    """The word range an answer should land in, or None when no length was asked for."""
    if style.words:
        n = style.words
        if style.mode == "at_most":
            return (1, n)
        if style.mode == "at_least":
            return (n, int(n * 1.5))
        return (int(n * (1 - TOLERANCE)), int(n * (1 + TOLERANCE)) + 1)
    if style.brief:
        return (1, BRIEF_WORDS)
    return None


_LAYOUT_TEXT = {
    "bullets": "Write the answer as a markdown bullet list, one '- ' item per point, each item ending with the passage ID or IDs it relies on, such as [C1].",
    "numbered": "Write the answer as a markdown numbered list ('1.', '2.', ...), one point per item, each item ending with the passage ID or IDs it relies on, such as [C1].",
    "table": ("Write the answer as a markdown table: a header row, a separator row (| --- | --- |), then one row per item. "
              "Put one fact in each cell, only facts the passages support, and end each row's last cell with the passage ID or IDs it relies on, such as [C1]."),
    "paragraphs": "Write the answer as plain paragraphs, citing the passage ID or IDs, such as [C1], after each claim.",
}


def length_text(style: AnswerStyle) -> str:
    low_high = bounds(style)
    if not low_high:
        return ""
    low, high = low_high
    if style.words and style.mode == "at_most":
        return f"Use at most {style.words} words."
    if style.words and style.mode == "at_least":
        return f"Use at least {style.words} words, as far as the passages allow."
    if style.words:
        return f"Aim for about {style.words} words (between {low} and {high}); the words of the passage IDs do not count."
    return f"Keep it brief: at most {BRIEF_WORDS} words."


OVERVIEW_TEXT = ("These passages are sampled in order from across the whole document, so summarise the document's main points from them. "
                 "Say only what the passages support, and cite each point. If the document clearly covers more than they show, say that the summary reflects the sampled passages.")


def instruction(style: AnswerStyle, overview: bool = False) -> str:
    """The extra sentence(s) for the model's request; empty when nothing special was asked."""
    parts = []
    if overview:
        parts.append(OVERVIEW_TEXT)
    if style.layout:
        parts.append(_LAYOUT_TEXT[style.layout])
    length = length_text(style)
    if length:
        parts.append(length)
    return " ".join(parts)


def max_tokens(style: AnswerStyle, default: int = 1200) -> int:
    """Room for the answer asked for (about 1.4 tokens a word, JSON and quotes on top)."""
    if style.words and style.mode != "at_most":
        return min(2600, max(default, int(style.words * 2.4) + 400))
    return default


# --------------------------------------------------------------------------- #
# Checking the length of what came back
# --------------------------------------------------------------------------- #

_MARKERS = re.compile(r"\[(?:C\d+|\d+)\]")
_MARKDOWN = re.compile(r"[|#*_`>]|^\s*[-+]\s+|^\s*\d+\.\s+|-{3,}", re.M)


def word_count(answer: str) -> int:
    """Words of the answer itself: citation markers and markdown symbols don't count."""
    text = _MARKDOWN.sub(" ", _MARKERS.sub(" ", answer or ""))
    return len(re.findall(r"\b[\w'’-]+\b", text))


def length_problem(style: AnswerStyle, answer: str) -> str | None:
    """"long" or "short" when the answer is outside the range asked for, else None."""
    low_high = bounds(style)
    if not low_high:
        return None
    count = word_count(answer)
    low, high = low_high
    if style.mode == "at_most" or style.brief:
        return "long" if count > int(high * 1.05) else None
    if count > high:
        return "long"
    return "short" if count < low else None


def length_note(style: AnswerStyle, answer: str) -> str:
    """The note for the one retry: how far off the last answer was, no text of it."""
    problem = length_problem(style, answer)
    return (f"A previous attempt had {word_count(answer)} words, which is too {problem}. " if problem else "") + length_text(style)


# --------------------------------------------------------------------------- #
# Sampling a whole document
# --------------------------------------------------------------------------- #

def spread_indices(total: int, pick: int) -> list[int]:
    """`pick` positions spread evenly from the first to the last of `total`
    (both ends always included), in order and without repeats."""
    if total <= 0 or pick <= 0:
        return []
    if pick >= total:
        return list(range(total))
    if pick == 1:
        return [0]
    return sorted({round(i * (total - 1) / (pick - 1)) for i in range(pick)})
