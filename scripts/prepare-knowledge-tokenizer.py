"""Explicit C101 preparation only; runtime code never imports or executes this downloader."""
from pathlib import Path
import hashlib
import urllib.request

root = Path(__file__).resolve().parents[1]
target = root / 'agent/runtime/dev/tokenizers/cl100k_base.tiktoken'
expected = '223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7'
if target.exists():
    data = target.read_bytes()
else:
    with urllib.request.urlopen('https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken', timeout=30) as response:
        data = response.read(4 * 1024 * 1024 + 1)
if len(data) > 4 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != expected:
    raise SystemExit('Tokenizer asset rejected: size/hash mismatch')
target.parent.mkdir(parents=True, exist_ok=True)
target.write_bytes(data)
print('Verified local cl100k_base:', len(data), 'bytes, SHA256', expected)
