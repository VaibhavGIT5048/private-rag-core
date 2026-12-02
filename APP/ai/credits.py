"""What a paid call costs, in credit points (100 = one average question). Pure functions, no database (Epic 03, story 3.2, T3.2.4).
Every function refuses a negative or non-integer count with ValueError (a bool is not an integer here)."""

W_REF = 6800                 # the weighted size (input tokens + 8 x output tokens) that costs exactly 100 points: the real
                             # median over 20 questions on the dev VM, 2026-11-21 (docs/MEASUREMENTS-3.2.md)
FLOOR = 40                   # the least a question can cost
CEILING = 250                # the most a question can cost
OUTPUT_WEIGHT = 8
TYPICAL_COMPLETION = 350     # the completion size assumed before the answer is known
OCR_PAGE_POINTS = 150        # placeholder price per scanned page until OCR is measured
CHARGED_ZERO = {"repair", "categorize", "system"}


def _count(name: str, value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a whole number of at least 0")
    return value


def question_points(input_tokens, output_tokens) -> int:
    weighted = _count("input_tokens", input_tokens) + OUTPUT_WEIGHT * _count("output_tokens", output_tokens)
    return min(max(round(100 * weighted / W_REF), FLOOR), CEILING)


def estimate_question_points(prompt_tokens) -> int:
    return question_points(prompt_tokens, TYPICAL_COMPLETION)


def embedding_points(billed_tokens) -> int:
    return round(1.1 * _count("billed_tokens", billed_tokens) / 1000)


def ocr_points(pages) -> int:
    return _count("pages", pages) * OCR_PAGE_POINTS


def charge_points(feature: str, points) -> int:
    _count("points", points)
    return 0 if feature in CHARGED_ZERO else points


def analysis_points(input_tokens, output_tokens) -> int:
    """A whole-document calculation (Epic 04 T4.1.6): the same rate as a question, with no per-question ceiling, because it
    reads every page. The page cap bounds it; the plan's own limits can still refuse it before it starts."""
    weighted = _count("input_tokens", input_tokens) + OUTPUT_WEIGHT * _count("output_tokens", output_tokens)
    return max(round(100 * weighted / W_REF), FLOOR)
