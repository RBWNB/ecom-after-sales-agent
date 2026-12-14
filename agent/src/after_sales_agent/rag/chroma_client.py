"""Open the configured embedded index or its independently hosted Chroma server."""

from functools import cache
from urllib.parse import urlsplit


def open_chroma(path: str, url: str | None = None):
    if url:
        return http_chroma(url)
    import chromadb
    from chromadb.config import Settings

    return chromadb.PersistentClient(path=path, settings=Settings(anonymized_telemetry=False))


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
