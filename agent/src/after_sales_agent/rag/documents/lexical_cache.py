"""按店铺和发布版本复用已校验的 BM25 统计，不缓存目录、原文或授权。"""
from collections import OrderedDict
import json
from pathlib import Path
import stat
from threading import Lock

from .lexical import canonical_hash


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class LexicalCache:
    """每个检索器各自持有有界 LRU，工作线程只读已发布的统计对象。"""

    def __init__(self, max_entries=64, max_bytes=8 * 1024 * 1024):
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self._entries = OrderedDict()
        self._bytes = 0
        self._lock = Lock()

    def load(self, path: Path, scope, source, fingerprint):
        # 每轮检查文件身份。索引构建通过原子替换发布，普通原地写入也使时间戳失效。
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 16 * 1024 * 1024:
            raise ValueError("KNOWLEDGE_LEXICAL_INVALID")
        key = (scope, source["document_id"], source["version_id"], fingerprint, source["manifest_hash"],
               _identity(info))
        cacheable = bool(scope) and info.st_size <= self.max_bytes
        if cacheable:
            with self._lock:
                if key in self._entries:
                    self._entries.move_to_end(key)
                    return self._entries[key][1]
        # 读取和校验均在锁外，失败时不向旧版本回退。
        value = json.loads(path.read_text(encoding="utf-8"))
        if _identity(path.lstat()) != _identity(info):
            raise ValueError("KNOWLEDGE_LEXICAL_INVALID")
        index = value["index"]
        if (value["fingerprint"] != fingerprint or value["source_manifest"] != source["manifest_hash"]
                or index["manifest_hash"] != canonical_hash(index["sources"])):
            raise ValueError("KNOWLEDGE_LEXICAL_INVALID")
        hashes = {r["chunk_id"]: r["text_hash"] for r in index["sources"]}
        lengths = index["lengths"]
        if (set(hashes) != set(lengths) or len(hashes) != len(index["sources"])
                or any(type(size) is not int or size < 0 for size in lengths.values())):
            raise ValueError("KNOWLEDGE_LEXICAL_INVALID")
        for values in index["postings"].values():
            if any(i not in hashes or type(freq) is not int or freq < 1 for i, freq in values.items()):
                raise ValueError("KNOWLEDGE_LEXICAL_INVALID")
        entry = (lengths, index["postings"], hashes)
        if cacheable:
            with self._lock:
                if key not in self._entries:
                    self._entries[key] = (info.st_size, entry)
                    self._bytes += info.st_size
                    while len(self._entries) > self.max_entries or self._bytes > self.max_bytes:
                        _, (size, _) = self._entries.popitem(last=False)
                        self._bytes -= size
        return entry
