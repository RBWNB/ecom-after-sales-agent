"""Open the configured embedded index or its independently hosted Chroma server."""

from functools import cache
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit
from weakref import WeakValueDictionary


_registry_lock = Lock()
_directory_locks = WeakValueDictionary()


def _directory_lock(directory: str):
    """同一进程内按索引目录协调构造，等待者和持有者离开后释放锁条目。"""
    with _registry_lock:
        lock = _directory_locks.get(directory)
        if lock is None:
            lock = Lock()
            _directory_locks[directory] = lock
        return lock


def open_chroma(path: str, url: str | None = None):
    if url:
        return http_chroma(url)
    import chromadb
    from chromadb.config import Settings

    # Chroma 会在 Rust 后端就绪前登记共享系统。锁只覆盖构造，不覆盖查询、写入和向量调用。
    directory = str(Path(path).resolve())
    with _directory_lock(directory):
        return chromadb.PersistentClient(path=directory, settings=Settings(anonymized_telemetry=False))


@cache
def http_chroma(url: str):
    import chromadb
    from chromadb.config import Settings

    target = urlsplit(url)
    if (target.scheme not in ("http", "https") or not target.hostname or target.username is not None
            or target.path not in ("", "/") or target.query or target.fragment):
        raise ValueError("FAQ_CHROMA_URL 必须是 HTTP(S) 服务地址，且不含认证信息或路径")
    secure = target.scheme == "https"
    return chromadb.HttpClient(host=target.hostname, port=target.port or (443 if secure else 80),
                             ssl=secure, settings=Settings(anonymized_telemetry=False))
