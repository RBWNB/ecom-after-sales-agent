"""Deterministic structural splitting of an immutable, confirmed Java snapshot."""
from __future__ import annotations

import hashlib
from after_sales_agent.knowledge_lexical import canonical_hash


def split_snapshot(version_id: str, snapshot: dict, encoding, *, maximum=600, overlap=50, block_limit=1000) -> list[dict]:
    """Keep exact Unicode source spans; never combine parents or split table row context.

    Short paragraphs are valid short chunks. Large table rows are rejected
    rather than losing headers or manufacturing a discontinuous quotation.
    """
    if not 300 <= maximum <= 600 or not 0 <= overlap <= 50:
        raise ValueError('KNOWLEDGE_SPLIT_CONFIGURATION')
    if snapshot.get('schema_version') != 1 or snapshot.get('parser_version') != 'parser-v1':
        raise ValueError('KNOWLEDGE_SNAPSHOT_VERSION')
    chunks = []

    def add(identifier, parent, text, locator, metadata):
        if len(chunks) >= block_limit:
            raise ValueError('KNOWLEDGE_BLOCK_LIMIT')
        chunks.append(dict(chunk_id=identifier, ordinal=len(chunks), parent_id=parent, text=text,
            text_hash=hashlib.sha256(text.encode()).hexdigest(), locator=locator, metadata=metadata))

    def prefix_end(text, start, limit):
        low, high = start + 1, len(text)
        end = start
        while low <= high:
            middle = (low + high) // 2
            if len(encoding.encode_ordinary(text[start:middle])) <= limit:
                end, low = middle, middle + 1
            else:
                high = middle - 1
        return end

    for source_ordinal, block in enumerate(snapshot['blocks']):
        if block['ordinal'] != source_ordinal or not block['text']:
            raise ValueError('KNOWLEDGE_SNAPSHOT_INVALID')
        text = block['text']
        parent = f'{version_id}:p:{source_ordinal}'
        metadata = dict(source_ordinal=source_ordinal, heading_path=block['heading_path'], source_kind=block['kind'])
        add(parent, None, text, block['locator'], {**metadata, 'kind': 'parent', 'start': 0, 'end': len(text)})
        if block['kind'].startswith('table') and len(encoding.encode_ordinary(text)) > maximum:
            raise ValueError('KNOWLEDGE_TABLE_ROW_TOO_LARGE')
        start, child = 0, 0
        while start < len(text):
            end = prefix_end(text, start, maximum)
            if end <= start:
                raise ValueError('KNOWLEDGE_SPLIT_NO_PROGRESS')
            add(f'{parent}:c:{child}', parent, text[start:end], block['locator'],
                {**metadata, 'kind': 'child', 'start': start, 'end': end})
            if end == len(text):
                break
            # Exact character boundaries preserve raw-source quotation even when tokens encode partial UTF-8.
            next_start = end
            while next_start > start + 1 and len(encoding.encode_ordinary(text[next_start - 1:end])) <= overlap:
                next_start -= 1
            start, child = next_start, child + 1
    return chunks


def chunk_manifest(chunks: list[dict]) -> dict:
    """Bind ordering, parentage, source spans and content hashes to the entire version."""
    entries = [{key: row[key] for key in ('chunk_id', 'ordinal', 'parent_id', 'text_hash', 'locator', 'metadata')}
               for row in chunks]
    return {'entries': entries, 'manifest_hash': canonical_hash(entries)}
