"""Deterministic structural splitting of an immutable, confirmed Java snapshot."""
from __future__ import annotations

import hashlib
import re
from after_sales_agent.rag.documents.lexical import canonical_hash


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """Retain punctuation and whitespace; dots inside IDs, decimals and URLs are not sentence ends."""
    spans, start = [], 0
    # English punctuation ends a sentence only before whitespace/end, never inside a lexical token.
    boundary = re.compile(r'[。！？!?]+[”’"\')）]*\s*|(?<!\.)\.(?=\s|$)[”’"\')）]*\s*')
    protected = [(m.start(), m.end()) for m in re.finditer(r"(?:https?://|www\.)[^\s。！？]+", text)]
    for match in boundary.finditer(text):
        if any(a <= match.start() < b for a, b in protected):
            continue
        if match.end() > start:
            spans.append((start, match.end()))
            start = match.end()
    if start < len(text):
        spans.append((start, len(text)))
    return spans or [(0, len(text))]


def split_snapshot(version_id: str, snapshot: dict, encoding, *, maximum=600, overlap=0, block_limit=1000) -> list[dict]:
    """Keep exact Unicode source spans; never combine parents or split table row context.

    Short paragraphs are valid short chunks. Large table rows are rejected
    rather than losing headers or manufacturing a discontinuous quotation.
    """
    if not 1 <= maximum <= 600 or overlap != 0:
        raise ValueError('KNOWLEDGE_SPLIT_CONFIGURATION')
    if snapshot.get('schema_version') != 1 or snapshot.get('parser_version') != 'parser-v1':
        raise ValueError('KNOWLEDGE_SNAPSHOT_VERSION')
    chunks = []

    def add(identifier, parent, text, locator, metadata):
        if len(chunks) >= block_limit:
            raise ValueError('KNOWLEDGE_BLOCK_LIMIT')
        chunks.append(dict(chunk_id=identifier, ordinal=len(chunks), parent_id=parent, text=text,
            text_hash=hashlib.sha256(text.encode()).hexdigest(), locator=locator, metadata=metadata))

    for source_ordinal, block in enumerate(snapshot['blocks']):
        if block['ordinal'] != source_ordinal or not block['text']:
            raise ValueError('KNOWLEDGE_SNAPSHOT_INVALID')
        text = block['text']
        parent = f'{version_id}:p:{source_ordinal}'
        metadata = dict(source_ordinal=source_ordinal, heading_path=block['heading_path'], source_kind=block['kind'])
        add(parent, None, text, block['locator'], {**metadata, 'kind': 'parent', 'start': 0, 'end': len(text)})
        if block['kind'].startswith('table') and len(encoding.encode_ordinary(text)) > maximum:
            raise ValueError('KNOWLEDGE_TABLE_ROW_TOO_LARGE')
        list_starts = [match.start() for match in re.finditer(r'(?m)^[ \t]*(?:[-*+] |[0-9]+[.)、] )', text)]
        if list_starts:
            starts = sorted(set([0, *list_starts, len(text)]))
            groups = [(a, b) for a, b in zip(starts, starts[1:]) if a < b]
            spans = groups
            structural = True
        elif block['kind'] != 'paragraph' or re.search(r'(?m)^\s*\|.*\|\s*$', text):
            spans, structural = [(0, len(text))], True
        else:
            spans, structural = sentence_spans(text), False
        offset, child = 0, 0
        while offset < len(spans):
            remaining = len(spans) - offset
            size = 1 if structural else 2 if remaining == 4 else min(3, remaining)
            start, end = spans[offset][0], spans[offset + size - 1][1]
            if len(encoding.encode_ordinary(text[start:end])) > maximum:
                raise ValueError('KNOWLEDGE_SENTENCE_GROUP_TOO_LARGE')
            add(f'{parent}:c:{child}', parent, text[start:end], block['locator'],
                {**metadata, 'kind': 'child', 'start': start, 'end': end})
            offset, child = offset + size, child + 1
    return chunks


def chunk_manifest(chunks: list[dict]) -> dict:
    """Bind ordering, parentage, source spans and content hashes to the entire version."""
    entries = [{key: row[key] for key in ('chunk_id', 'ordinal', 'parent_id', 'text_hash', 'locator', 'metadata')}
               for row in chunks]
    return {'entries': entries, 'manifest_hash': canonical_hash(entries)}
