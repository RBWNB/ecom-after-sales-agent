"""Authenticate internal Java and Agent traffic when the Sa-Token portal is enabled."""
from __future__ import annotations

from hmac import compare_digest
import os
import re

from fastapi.responses import JSONResponse
import httpx
from starlette.datastructures import Headers

INTERNAL_HEADER = "X-After-Sales-Internal"


def internal_token() -> str | None:
    mode = os.getenv("AFTER_SALES_AUTH_MODE", "demo")
    if mode == "demo":
        return None
    token = os.getenv("AFTER_SALES_INTERNAL_TOKEN", "")
    if mode != "sa-token" or not re.fullmatch(r"[A-Za-z0-9._~-]{32,128}", token):
        raise RuntimeError("invalid_agent_service_authentication")
    return token


def java_client(**options):
    """Attach the shared secret only to a client dedicated to Java business calls."""
    token = internal_token()
    if token:
        options.update(headers={INTERNAL_HEADER: token}, trust_env=False)
    return httpx.AsyncClient(**options)


class ServiceAuthMiddleware:
    """Reject untrusted internal requests without buffering the authenticated SSE streams."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope["path"]
            root = path.split("/", 2)[1:2]
            if root in (["agent"], ["internal"]):
                token = internal_token()
                if token is None and path.startswith(("/internal/admin/", "/internal/storefront/")):
                    await JSONResponse({"detail": "Not Found"}, status_code=404)(scope, receive, send)
                    return
                if token is not None and not compare_digest(
                    token.encode("ascii"), Headers(scope=scope).get(INTERNAL_HEADER, "").encode("latin-1"),
                ):
                    await JSONResponse({"detail": "Forbidden"}, status_code=403)(scope, receive, send)
                    return
        await self.app(scope, receive, send)
