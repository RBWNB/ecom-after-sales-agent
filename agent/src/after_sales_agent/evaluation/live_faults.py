"""Acceptance-only logistics read failures, isolated from supplier and write paths."""
from __future__ import annotations

import httpx

from after_sales_agent.evaluation.live_budget import BudgetLedger


class LogisticsFaultTransport(httpx.AsyncBaseTransport):
    """仅在L7为精确Java物流只读POST注入两次本地503，其余请求完整委托。"""

    def __init__(self, ledger: BudgetLedger, segment: str, java_url: str,
                 inner: httpx.AsyncBaseTransport | None = None):
        base = httpx.URL(java_url)
        if (base.scheme not in ("http", "https") or not base.host
                or base.username or base.password or base.query or base.fragment):
            raise ValueError("invalid_acceptance_java_url")
        self._target = httpx.URL(str(base).rstrip("/") + "/internal/tools/logistics/query")
        self._ledger = ledger
        self._segment = segment
        self._inner = inner if inner is not None else httpx.AsyncHTTPTransport(trust_env=False)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if (request.method == "POST" and request.url == self._target
                and self._ledger.reserve_logistics_fault(self._segment)):
            return httpx.Response(503, request=request, json={
                "ok": False, "code": "LIVE_ACCEPTANCE_LOGISTICS_503",
                "message": "验收预设的物流只读暂时不可用",
            })
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()
