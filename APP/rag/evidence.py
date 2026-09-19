"""Map model-selected evidence to exact canonical page ranges.

Extraction/index offsets use Python code points. The API explicitly sends
UTF-16 code units, the indexing convention used by browser text.slice().
"""
import json
import re
from uuid import NAMESPACE_URL, uuid5

from APP.rag.chunking import _normalise_with_map
from APP.schemas import SourceChunk

LIMITED_CONTEXT = "I couldn't find enough information in the retrieved passages to answer that. This does not establish that the information is absent from the document."


def utf16_offset(text: str, index: int) -> int:
    return len(text[:index].encode('utf-16-le')) // 2


def codepoint_offset(text: str, index: int) -> int | None:
    count = 0
    for i, char in enumerate(text):
        if count == index:
            return i
        count += 2 if ord(char) > 0xFFFF else 1
    return len(text) if count == index else None


def unique_quote_range(text: str, quote: str) -> tuple[int, int] | None:
    normalized, offsets = _normalise_with_map(text)
    needle = _normalise_with_map(quote)[0].strip()
    if not needle:
        return None
    start = normalized.find(needle)
    if start < 0 or normalized.find(needle, start + 1) >= 0:
        return None
    return offsets[start], offsets[start + len(needle) - 1] + 1


def selected_evidence(raw: str, kept: list) -> tuple[str, list[tuple[int, str | None]]]:
    """Never mistake the context inventory for evidence cited by the answer."""
    quotes = {}
    answer = raw
    try:
        payload = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', raw.strip()))
        if isinstance(payload, dict) and isinstance(payload.get('answer'), str):
            answer = payload['answer']
            for citation in payload.get('citations', []) or []:
                if isinstance(citation, dict) and isinstance(citation.get('quote'), str) and citation['quote'].strip():
                    ident = str(citation.get('id', ''))
                    quotes.setdefault(ident, [])
                    if citation['quote'] not in quotes[ident]:
                        quotes[ident].append(citation['quote'])
            # Some providers explicitly select evidence in the JSON array
            # but omit inline markers. Attach those selected IDs, never the
            # retrieval inventory, as answer-level references.
            if not re.search(r'\[C\d+\]', answer):
                markers = [ident for ident in quotes if re.fullmatch(r'C[1-9]\d*', ident)
                           and int(ident[1:]) <= len(kept)]
                if markers:
                    answer += ' ' + ''.join(f'[{ident}]' for ident in markers)
    except (ValueError, TypeError):
        if raw.lstrip().startswith(('{', '```')):
            return LIMITED_CONTEXT, []
    chosen = []
    for marker in dict.fromkeys(re.findall(r'\[C(\d+)\]', answer)):
        index = int(marker) - 1
        if 0 <= index < len(kept):
            chosen.extend((index, quote) for quote in quotes.get('C' + marker, [None]))
    # Compatibility with older providers: filename/page is only usable when
    # it identifies ONE supplied passage. Never turn one page marker into ten.
    if not chosen:
        for name, page in re.findall(r'\[Source:\s*(.*?)\s*\|\s*Page:\s*(.*?)\]', answer):
            matches = [i for i, (doc, _) in enumerate(kept)
                       if doc.metadata.get('source', 'unknown') == name and str(doc.metadata.get('page', '?')) == page]
            if len(matches) == 1 and (matches[0], None) not in chosen:
                chosen.append((matches[0], None))
    return answer, chosen


def source_for(document, score, page: dict | None, quote: str | None = None) -> SourceChunk:
    meta = document.metadata
    source = SourceChunk(chunk_id=meta.get('chunk_id'), document_id=meta.get('document_id'),
                         source=meta.get('source', 'unknown'), page=meta.get('page'), score=score,
                         content=document.page_content, quote=quote or document.page_content,
                         extraction_version=meta.get('extraction_version'), offset_unit='utf16', evidence_role='cited')
    preview = bool(page and page.get('extraction_version', '').startswith('legacy-preview-'))
    if page and page.get('extraction_version') and (preview or meta.get('extraction_version') in (None, '', page['extraction_version'])):
        text = page['text']
        start, end = meta.get('page_char_start'), meta.get('page_char_end')
        valid = not preview and type(start) is int and type(end) is int and 0 <= start < end <= len(text)
        if valid and _normalise_with_map(text[start:end])[0].strip() != _normalise_with_map(document.page_content)[0].strip():
            valid = False
        if not valid:
            found = unique_quote_range(text, document.page_content)
            start, end = found if found else (None, None)
        if start is not None:
            if quote:
                found = unique_quote_range(text[start:end], quote)
                if found:
                    start, end = start + found[0], start + found[1]
                else:
                    start = end = None
            if start is not None:
                source.page_char_start = utf16_offset(text, start)
                source.page_char_end = utf16_offset(text, end)
                source.quote = text[start:end]
                source.extraction_version = page['extraction_version']
    identity = [source.document_id, source.page, source.extraction_version,
                source.page_char_start, source.page_char_end, source.quote]
    source.citation_id = str(uuid5(NAMESPACE_URL, json.dumps(identity, ensure_ascii=False)))
    return source


def bounded_absence(answer: str) -> str:
    # A top-k query cannot prove document-wide absence. This also catches
    # plausible-looking but unsupported denials returned by the provider.
    denial = r"(?:does(?:n't| not)|do(?:n't| not)|is(?:n't| not)|are(?:n't| not))\s+(?:explicitly\s+)?(?:mention|contain|discuss|describe|present|found|include)|\bno (?:mention|reference|information|evidence)\b"
    return LIMITED_CONTEXT if re.search(denial, answer, re.I) else answer
