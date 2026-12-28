"""离线验证店铺启动环境与调用日志投递，不读取本机凭据。"""
import json
import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from after_sales_agent.telemetry.call_logging import CallTimer, active_call_logging_from_env, call_context


class StorefrontLoggingTests(unittest.IsolatedAsyncioTestCase):
    """模拟进程切换和 Java 接收端，检查真实队列的批次和轮次关联。"""

    def launch(self, provider, **options):
        run_agent = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/storefront_dev.py"))["run_agent"]
        with patch.dict(os.environ, {"AGENT_MODEL_PROVIDER": provider, "AI_CALL_LOG_ENABLED": "false",
                                     **options}, clear=True), patch.dict(run_agent.__globals__, {
                "CONFIG": Path(self.enterContext(tempfile.TemporaryDirectory())),
                "settings": lambda: {"internal_token": "x" * 32}
        }), patch("os.chdir"), patch("os.execve") as execute:
            run_agent()
            return execute.call_args.args[2]

    def test_unified_default_and_explicit_fallback(self):
        self.assertEqual(self.launch("mock")["SEMANTIC_AUTHORIZATION_ENABLED"], "false")
        self.assertEqual(self.launch("mock", SEMANTIC_AUTHORIZATION_ENABLED="true")["SEMANTIC_AUTHORIZATION_ENABLED"], "true")
        self.assertEqual(self.launch("mock")["SERVICE_CHAT_ENABLED"], "true")
        self.assertEqual(self.launch("mock", SERVICE_CHAT_ENABLED="false")["SERVICE_CHAT_ENABLED"], "false")
        self.assertEqual(self.launch("mock")["RECEPTION_INTENT_ENABLED"], "true")
        self.assertEqual(self.launch("mock", RECEPTION_INTENT_ENABLED="false")["RECEPTION_INTENT_ENABLED"], "false")
        self.assertEqual(self.launch("mock")["UNIFIED_INTENT_ENABLED"], "true")
        self.assertEqual(self.launch("mock", UNIFIED_INTENT_ENABLED="false")["UNIFIED_INTENT_ENABLED"], "false")

    async def test_inherited_disable_does_not_drop_storefront_calls(self):
        batches = []

        def receive(request):
            batches.append((request.url.path, json.loads(request.content)["calls"]))
            return httpx.Response(200, json={"accepted": len(batches[-1][1]), "duplicates": 0})

        def client(**kwargs):
            return httpx.AsyncClient(transport=httpx.MockTransport(receive), **kwargs)

        with patch.dict(os.environ, self.launch("failover"), clear=True), patch(
                "after_sales_agent.telemetry.call_logging.java_client", client):
            async with active_call_logging_from_env() as sink:
                with call_context(agent_thread_id="test-thread", turn_id="01234567-1234-1234-1234-123456789abc"):
                    for node in ("store_chat", "agent"):
                        with call_context(node_name=node):
                            CallTimer(provider="test", model_name="offline", call_type="AGENT_CHAT").finish()
                self.assertEqual((await sink.flush())["delivered"], 2)
        self.assertTrue(all(path == "/internal/telemetry/llm-calls/batch" for path, _ in batches))
        calls = [row for _, rows in batches for row in rows]
        self.assertEqual([row["node_name"] for row in calls], ["store_chat", "agent"])
        self.assertEqual({row["agent_thread_id"] for row in calls}, {"test-thread"})
        self.assertEqual(len({row["call_id"] for row in calls}), 2)
        self.assertTrue(all(row["input_tokens"] is None for row in calls))

    def test_development_documents_use_the_same_offline_index_for_all_chat_providers(self):
        for provider in ("mock", "failover", "qwen"):
            env = self.launch(provider, KNOWLEDGE_LIVE_ENABLED="true", KNOWLEDGE_INDEX_MODE="store-live")
            self.assertNotIn("KNOWLEDGE_LIVE_ENABLED", env)
            for flag in ("AFTER_SALES_CUSTOMER_ORDERS_ENABLED", "KNOWLEDGE_ENABLED", "KNOWLEDGE_SEARCH_ENABLED"):
                self.assertEqual(env[flag], "true")
            self.assertEqual(env["KNOWLEDGE_INDEX_MODE"], "fake")
            self.assertEqual(env["KNOWLEDGE_QUERY_MODE"], "fake")
            self.assertEqual(env["KNOWLEDGE_INDEX_COLLECTION"], "knowledge_k2_verify_storefront_dev")
            self.assertTrue(env["KNOWLEDGE_INDEX_PATH"].endswith("/agent/runtime/dev/knowledge-index"))

    def test_local_opt_in_forwards_only_model_settings(self):
        script = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/storefront_dev.py"))
        launch = script["run_agent"]
        config = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (config / "knowledge.properties").write_text(script["LIVE_PROPERTIES"])
        from after_sales_agent.evaluation.knowledge_live import EMBEDDING_URL
        values = dict(AGENT_MODEL_PROVIDER="failover", DASHSCOPE_API_KEY="test", QWEN_MODEL="test-primary",
                      DEEPSEEK_API_KEY="test-secondary", DEEPSEEK_MODEL="test-backup", OSS_ACCESS_KEY_SECRET="unused",
                      DASHSCOPE_BASE_URL="https://example.invalid", DASHSCOPE_EMBEDDING_URL=EMBEDDING_URL,
                      FAQ_EMBEDDING_MODEL="text-embedding-v4", FAQ_EMBEDDING_DIMENSION="1024")
        with patch.dict(launch.__globals__, {"CONFIG": config, "settings": lambda: {"internal_token": "x"*32}}), \
                patch("dotenv.dotenv_values", return_value=values), patch("os.chdir"), patch("os.execve") as execute:
            launch()
            env = execute.call_args.args[2]
            self.assertEqual(env["KNOWLEDGE_QUERY_MODE"], "store-live")
            self.assertEqual(env["KNOWLEDGE_INDEX_COLLECTION"], "shop_rag_live_v1")
            self.assertEqual(env["AGENT_MODEL_PROVIDER"], "failover")
            self.assertEqual(env["QWEN_MODEL"], "test-primary")
            self.assertNotIn("OSS_ACCESS_KEY_SECRET", env)
            self.assertEqual(env["REVIEW_ASSIST_ALLOW_REAL"], "false")
            for value, expected in (("true", "true"), ("false", "false"), ("typo", "false")):
                values["REVIEW_ASSIST_ALLOW_REAL"] = value
                launch()
                self.assertEqual(execute.call_args.args[2]["REVIEW_ASSIST_ALLOW_REAL"], expected)
            values["FAQ_EMBEDDING_DIMENSION"] = "768"
            with self.assertRaises(SystemExit):
                launch()

    def test_mock_and_explicit_opt_out(self):
        self.assertNotIn("REVIEW_ASSIST_ALLOW_REAL", self.launch("mock", REVIEW_ASSIST_ALLOW_REAL="true"))
        self.assertEqual(self.launch("qwen")["AI_CALL_LOG_ENABLED"], "true")
        self.assertEqual(self.launch("mock").get("AI_CALL_LOG_ENABLED", "false"), "false")
        self.assertEqual(self.launch("failover", STOREFRONT_AI_CALL_LOG_ENABLED="false")["AI_CALL_LOG_ENABLED"], "false")
        with self.assertRaises(SystemExit):
            self.launch("qwen", STOREFRONT_AI_CALL_LOG_ENABLED="typo")
