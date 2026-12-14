"""八场小批的真实 Qwen 和查询向量接线。凭据只在带有效阶段许可的出站传输中加载。"""

from contextlib import closing
from pathlib import Path
import os
import sqlite3
from uuid import uuid4

import httpx

from after_sales_agent.telemetry.call_logging import call_context, get_call_context
from after_sales_agent.evaluation.live_config import EMBEDDING_URL
from after_sales_agent.evaluation.live_cost import (
    normalize_qwen_request,
    settlement,
    validate_supplier_request,
)
from after_sales_agent.live_launcher import _read_project_key
from after_sales_agent.evaluation.live_runtime import DenySyncTransport, GatedEmbedder, GatedModel
from after_sales_agent.models import QwenPlusAdapter
from after_sales_agent.rag import DashScopeQueryEmbedder
from after_sales_agent.evaluation.s6_smoke import (
    FLASH_COST_POLICY,
    FLASH_MODEL,
    validate_workspace_host,
)
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
CASES = ("C12", "C18", "C30", "C38", "C47", "C57", "S05", "COMBO")


def initialize(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        CREATE TABLE gate (stage TEXT, kind TEXT, halted TEXT);
        INSERT INTO gate VALUES (NULL, NULL, NULL);
        CREATE TABLE attempt (call_id TEXT PRIMARY KEY, stage TEXT NOT NULL, turn_id TEXT NOT NULL,
              node TEXT NOT NULL, kind TEXT NOT NULL, category TEXT NOT NULL, reserved INTEGER NOT NULL,
              cost INTEGER, input_tokens INTEGER, output_tokens INTEGER);
        """)


class PaidTransport(httpx.AsyncBaseTransport):
    """每个已关联的 HTTP 在 SQLite 提交次数和费用预留后才出站，失败保留预留。"""

    def __init__(self, path, url, embedding):
        self.path, self.url, self.embedding = path, url, embedding
        self.inner = httpx.AsyncHTTPTransport(retries=0, trust_env=False)

    def reserve(self):
        ctx = get_call_context()
        category = "query" if self.embedding else "qwen"
        reserve = 4096 if self.embedding else 1153895
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            stage, kind, stopped = db.execute("SELECT * FROM gate").fetchone()
            total, family, cost, pending, local = db.execute(
                """
                SELECT COUNT(*), COALESCE(SUM(category=?),0), COALESCE(SUM(COALESCE(cost,reserved)),0),
                    COUNT(*)-COUNT(cost), COALESCE(SUM(stage=? AND kind=? AND category=?),0) FROM attempt
                """,
                (category, stage, kind, category),
            ).fetchone()
            if (
                not ctx.call_id
                or not ctx.turn_id
                or not ctx.node_name
                or stopped
                or pending
                or stage not in CASES
                or kind not in ("chat", "resume")
                or total >= 44
                or family >= (8 if self.embedding else 36)
                or cost + reserve > 2000000
                or local >= (1 if self.embedding else 4 if kind == "chat" else 2)
                or (self.embedding and kind == "resume")
            ):
                raise RuntimeError("batch_dispatch_denied")
            db.execute(
                "INSERT INTO attempt VALUES(?,?,?,?,?,?,?,NULL,NULL,NULL)",
                (
                    ctx.call_id,
                    stage,
                    ctx.turn_id,
                    ctx.node_name,
                    kind,
                    category,
                    reserve,
                ),
            )
        return ctx.call_id

    async def handle_async_request(self, request):
        try:
            if request.method != "POST" or str(request.url) != self.url:
                raise ValueError("unexpected_endpoint")
            if not self.embedding:
                request = normalize_qwen_request(request)
            validate_supplier_request(
                request,
                embedding=self.embedding,
                qwen_model=FLASH_MODEL,
                text_type="query",
            )
            # 适配器只持有占位值，真实 Key 不进入业务进程的通用环境或 SDK 日志。
            key = _read_project_key(str(ROOT))
            call = self.reserve()
            request.headers["Authorization"] = "Bearer " + key
            try:
                response = await self.inner.handle_async_request(request)
            finally:
                request.headers.pop("Authorization", None)
            await response.aread()
            if not response.is_success:
                raise RuntimeError(f"supplier_http_{response.status_code}")
            cost, inputs, outputs = settlement(
                response.json(),
                embedding=self.embedding,
                qwen_response_model=FLASH_MODEL,
                qwen_policy=FLASH_COST_POLICY,
            )
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute(
                    "UPDATE attempt SET cost=?,input_tokens=?,output_tokens=? WHERE call_id=?",
                    (cost, inputs, outputs, call),
                )
            return response
        except BaseException as exc:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute(
                    "UPDATE gate SET halted=COALESCE(halted,?)", (type(exc).__name__,)
                )
            raise

    async def aclose(self):
        await self.inner.aclose()


class BoundCalls:
    """在应用真实调用日志和供应商 HTTP 预留之间传递同一个 call_id。"""

    def __init__(self, path):
        self.path = path

    async def invoke(self, kind, callback):
        call_id = str(uuid4())
        with closing(sqlite3.connect(self.path)) as db:
            if db.execute("SELECT halted FROM gate").fetchone()[0] is not None:
                raise RuntimeError("batch_stopped")

        def no_attempt():
            with closing(sqlite3.connect(self.path)) as db:
                return (
                    db.execute(
                        "SELECT 1 FROM attempt WHERE call_id=?", (call_id,)
                    ).fetchone()
                    is None
                )

        with call_context(call_id=call_id, skip_publish=no_attempt):
            return await callback()

    def accept_evidence(self, result, candidates):
        return result


def main():
    import uvicorn
    from after_sales_agent import api
    from after_sales_agent.rag import create_faq_retriever

    host = validate_workspace_host(os.environ["S6_WORKSPACE_HOST"])
    path = Path.cwd() / "small-budget.sqlite"
    if not path.is_file():
        raise RuntimeError("small_batch_ledger_missing")
    base = f"https://{host}/compatible-mode/v1"
    embed = f"https://{host}{urlsplit(EMBEDDING_URL).path}"
    os.environ.update(
        DASHSCOPE_BASE_URL=base,
        DASHSCOPE_EMBEDDING_URL=embed,
        QWEN_MODEL=FLASH_MODEL,
        DASHSCOPE_API_KEY="injected-only-at-guarded-transport",
    )
    binder = BoundCalls(path)

    def model():
        adapter = QwenPlusAdapter(
            max_retries=0,
            disable_thinking=True,
            max_output_tokens=1536,
            http_client=httpx.Client(transport=DenySyncTransport()),
            http_async_client=httpx.AsyncClient(
                trust_env=False,
                transport=PaidTransport(path, base + "/chat/completions", False),
            ),
        )
        return GatedModel(binder, adapter)

    def retriever():
        result = create_faq_retriever()
        result.embedder = GatedEmbedder(
            binder,
            DashScopeQueryEmbedder(
                client_factory=lambda **kw: httpx.AsyncClient(
                    **kw, trust_env=False, transport=PaidTransport(path, embed, True)
                )
            ),
        )
        return result

    api.create_model_adapter = model
    api.create_faq_retriever = retriever
    uvicorn.run(
        api.app,
        host="127.0.0.1",
        port=int(os.environ["S6_AGENT_PORT"]),
        access_log=False,
    )


if __name__ == "__main__":
    main()
