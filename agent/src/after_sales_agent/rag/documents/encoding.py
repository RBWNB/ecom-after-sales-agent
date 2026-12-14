"""Explicit local cl100k_base loading; never invoke tiktoken's download-capable factories."""
from __future__ import annotations

import base64
import hashlib
from pathlib import Path

VOCABULARY_HASH = '223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7'
# Frozen from the installed, locked tiktoken 0.14.0 cl100k_base definition.
_PATTERN = r"'(?i:[sdmt]|ll|ve|re)|[^\r\n\p{L}\p{N}]?+\p{L}++|\p{N}{1,3}+| ?[^\s\p{L}\p{N}]++[\r\n]*+|\s++$|\s*[\r\n]|\s+(?!\S)|\s"


def load_local_encoding(path: str | Path):
    """Load only a caller-selected, hash-pinned local vocabulary; absence is a hard failure."""
    path = Path(path)
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError('KNOWLEDGE_TOKENIZER_UNAVAILABLE')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != VOCABULARY_HASH:
        raise ValueError('KNOWLEDGE_TOKENIZER_HASH_MISMATCH')
    import tiktoken
    ranks = {}
    for line in raw.splitlines():
        token, rank = line.split()
        ranks[base64.b64decode(token, validate=True)] = int(rank)
    if len(ranks) != 100256 or set(ranks.values()) != set(range(100256)):
        raise ValueError('KNOWLEDGE_TOKENIZER_INVALID')
    return tiktoken.Encoding(name='cl100k_base', pat_str=_PATTERN, mergeable_ranks=ranks,
        special_tokens={'<|endoftext|>': 100257, '<|fim_prefix|>': 100258,
            '<|fim_middle|>': 100259, '<|fim_suffix|>': 100260, '<|endofprompt|>': 100276})
