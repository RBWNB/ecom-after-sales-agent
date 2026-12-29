"""Cross-service S3 acceptance against an explicitly selected isolated fake stack.

Requires agent/tests/faq_fake_server.py, real Java/MySQL and real temporary
Chroma. This does not evaluate real model semantics and never loads a key.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import time
import uuid

import httpx

from after_sales_agent.rag.faq.contracts import content_hash


async def verify(java_url: str, agent_url: str, *, legacy: bool = False) -> dict:
    results = []
    async with httpx.AsyncClient(base_url=java_url, timeout=15) as java, httpx.AsyncClient(base_url=agent_url, timeout=10) as agent:
        stats = await agent.get("/__test__/stats")
        stats.raise_for_status()
        if stats.json().get("fake") is not True:
            raise RuntimeError("The selected agent is not the isolated fake acceptance service")

        async def call(method, path, payload=None, status=200):
            response = await java.request(method, path, json=payload)
            if response.status_code != status:
                raise AssertionError(f"{method} {path}: expected {status}, got {response.status_code}")
            return response.json()

        async def wait_source(faq_id, predicate):
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                source = await call("GET", "/api/faqs/" + faq_id)
                if predicate(source):
                    return source
                await asyncio.sleep(.2)
            raise AssertionError("Timed out waiting for the expected source state")

        async def record(name):
            results.append({"check": name, "passed": True})
            print(name + ": passed", flush=True)

        marker = "S3验收-" + uuid.uuid4().hex[:10]
        # 第五版 Mock 只识别固定知识问句。随机标记保留在正文和来源中，仍须核对本次新建的精确版本。
        question = marker + "政策如何处理？" if legacy else "这款耳机能防水吗？"
        draft = {"request_id": str(uuid.uuid4()), "title": marker + "演示政策",
            "category": "验收", "questions": question,
            "answer": marker + "仅用于模拟演示，请保留材料后由坐席核查，不承诺真实退款。",
            "tags": "演示、验收", "source_name": "S3合成验收材料", "source_location": marker + "#规则",
            "version": "s3-fake-v1", "confirmed": True}
        created = await call("POST", "/api/faqs", draft, 202)
        identifier = created["faq_id"]
        replay = await call("POST", "/api/faqs", draft, 202)
        assert replay["faq_id"] == identifier
        await call("POST", "/api/faqs", {**draft, "answer": "不同正文"}, 409)
        assert created["content_hash"] == content_hash(created)
        await record("create_idempotency_and_cross_language_hash")
        ready = await wait_source(identifier, lambda source: source["effective"])
        session = await call("POST", "/api/agent/sessions", {})
        thread = session["thread_id"]

        async def ask():
            response = await java.post("/api/agent/chat", json={"thread_id": thread, "message": draft["questions"]})
            response.raise_for_status()
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
            answers = [event for event in events if event.get("type") == "assistant_message"]
            assert answers and not any(event.get("type") == "error" for event in events)
            return answers[-1]

        answer = await ask()
        assert answer["faq_status"] == "supported"
        assert any(item["doc_id"] == identifier and item["content_hash"] == ready["content_hash"]
                   and item["quote"] in ready["answer"] for item in answer["citations"])
        await record("java_python_chroma_chat_citation")
        deleted = await call("DELETE", "/api/faqs/" + identifier)
        assert deleted["deleted"] and not deleted["effective"]
        repeated = await call("DELETE", "/api/faqs/" + identifier)
        assert repeated["desired_revision"] == deleted["desired_revision"]
        old_request = {"operation_id": "old-test-target", "faq_id": identifier,
            "revision": ready["desired_revision"], "action": "UPSERT", "content_hash": ready["content_hash"],
            "index_fingerprint": ready["index_fingerprint"]}
        stale = await agent.post("/internal/faq-index/sync", json=old_request)
        assert stale.status_code == 409
        references = {key: ready[key] for key in ("faq_id", "version", "content_version", "content_hash", "index_fingerprint")}
        assert (await call("POST", "/internal/faqs/validate", {"candidates": [references]}))["items"] == []
        await record("delete_immediate_authority_exclusion_and_stale_upsert")
        after = await ask()
        assert not after["citations"] and marker not in after["content"]
        assert after["faq_status"] == "unsupported"
        await record("historical_session_new_round_cannot_reuse_deleted_policy")
        await wait_source(identifier, lambda source: source["deleted"] and source["sync_state"] == "READY")
        await record("delete_cleanup_and_repeat_converge")

        await agent.post("/__test__/embedding", json={"fail": True})
        failing = await call("POST", "/api/faqs", {**draft, "request_id": str(uuid.uuid4()), "title": marker + "失败恢复"}, 202)
        failed = await wait_source(failing["faq_id"], lambda source: source["sync_state"] == "FAILED")
        assert not failed["effective"] and failed["answer"] == draft["answer"]
        await record("embedding_failure_preserves_source_and_never_claims_effective")
        await agent.post("/__test__/embedding", json={"fail": False})
        retried = await call("POST", "/api/faqs/" + failing["faq_id"] + "/sync-retry", status=202)
        assert retried["desired_revision"] == failed["desired_revision"]
        await wait_source(failing["faq_id"], lambda source: source["effective"])
        await record("same_revision_manual_retry_recovers")
        # Retain a tombstone as evidence rather than physically removing sources.
        await call("DELETE", "/api/faqs/" + failing["faq_id"])
        await wait_source(failing["faq_id"], lambda source: source["deleted"] and source["sync_state"] == "READY")
        final_stats = (await agent.get("/__test__/stats")).json()
    return {"fake_embedding": True, "fake_evidence": True, "real_chroma": True,
        "real_java_mysql": True, "real_model_evaluated": False, "checks": results,
        "fake_adapter_calls": final_stats, "created_source_ids": [identifier, failing["faq_id"]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--java-url", default="http://127.0.0.1:8080")
    parser.add_argument("--agent-url", default="http://127.0.0.1:8000")
    parser.add_argument("--allow-isolated-test-writes", action="store_true", required=True)
    parser.add_argument("--legacy", action="store_true", help="搭配显式关闭统一意图的旧协议服务，沿用随机问句")
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    result = asyncio.run(verify(options.java_url, options.agent_url, legacy=options.legacy))
    encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if options.output:
        options.output.write_text(encoded)
    print(encoded)


if __name__ == "__main__":
    main()
