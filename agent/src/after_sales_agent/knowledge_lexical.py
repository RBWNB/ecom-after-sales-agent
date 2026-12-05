"""Deterministic, rebuildable lexical index construction; never an authority for source text."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
import re
import unicodedata

LEXICAL_VERSION = 'lexical-v1'
_WORD = re.compile(r'[a-z0-9]+(?:[-_.][a-z0-9]+)*', re.I)
_HAN = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]+')
_UNIT = re.compile(r'\d+(?:\.\d+)?\s*(?:%|kg|mg|mm|cm|ml|km|g|m|l|小时|分钟|秒|天|克|千克|毫米|厘米|米|毫升|升)', re.I)


def lexical_tokens(text: str) -> list[str]:
    """Keep complete alphanumeric identifiers, numeric units and Chinese character bigrams."""
    text = unicodedata.normalize('NFC', text).casefold()
    tokens = [item.group() for item in _WORD.finditer(text)]
    tokens.extend(re.sub(r'\s+', '', item.group()) for item in _UNIT.finditer(text))
    for item in _HAN.finditer(text):
        value = item.group()
        tokens.extend(value[i:i + 2] for i in range(len(value) - 1))
        if len(value) == 1:
            tokens.append(value)
    return tokens


def canonical_hash(value: object) -> str:
    """Fingerprint a JSON manifest with fixed Unicode and key ordering, independent of paths."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def build_lexical_index(chunks: list[dict]) -> dict:
    """Build BM25 statistics only from supplied immutable blocks; no lookup or publication side effect.

    Index records contain source references and term statistics, not a second
    authoritative text store. The caller must revalidate references through Java.
    """
    if len(chunks) > 1000:
        raise ValueError('KNOWLEDGE_BLOCK_LIMIT')
    documents, postings, sources = {}, {}, []
    for chunk in sorted(chunks, key=lambda item: item['chunk_id']):
        chunk_id, digest = chunk['chunk_id'], chunk['text_hash']
        if chunk_id in documents or not isinstance(chunk_id, str) or not chunk_id:
            raise ValueError('KNOWLEDGE_DUPLICATE_BLOCK')
        if hashlib.sha256(chunk['text'].encode('utf-8')).hexdigest() != digest:
            raise ValueError('KNOWLEDGE_BLOCK_HASH_MISMATCH')
        frequencies = Counter(lexical_tokens(chunk['text']))
        documents[chunk_id] = sum(frequencies.values())
        sources.append({'chunk_id': chunk_id, 'text_hash': digest})
        for term, frequency in sorted(frequencies.items()):
            postings.setdefault(term, {})[chunk_id] = frequency
    count = len(documents)
    return {'schema_version': 1, 'lexical_version': LEXICAL_VERSION,
        'parameters': {'k1': 1.5, 'b': .75}, 'document_count': count,
        'average_length': sum(documents.values()) / count if count else 0,
        'lengths': documents, 'postings': postings,
        'idf': {term: math.log(1 + (count - len(rows) + .5) / (len(rows) + .5))
                for term, rows in sorted(postings.items())},
        'sources': sources, 'manifest_hash': canonical_hash(sources)}
