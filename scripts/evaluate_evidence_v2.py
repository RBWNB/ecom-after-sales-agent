from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

import certifi
import chromadb
import httpx
from chromadb.config import Settings


ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "outputs" / "模拟电商售后政策语料-草案.md"
CALIBRATION_DATASET = ROOT / "outputs" / "FAQ-RAG证据门控评测集-v2.md"
HOLDOUT_DATASET = ROOT / "outputs" / "FAQ-RAG证据核验保留集-v1.md"
RETRIEVAL_RESULTS = ROOT / "outputs" / "FAQ-RAG检索基线-v1.json"
DB_PATH = ROOT / "work" / "rag-eval" / "chroma"
ENV_FILE = Path(os.getenv("DASHSCOPE_ENV_FILE", str(ROOT / "agent" / ".env"))).expanduser()
LEGACY_ENV_FILE = Path.home() / "projects" / "python" / "trip-planner-agent" / ".env"
EMBEDDING_URL = "https://dashscope.aliyuncs.com/api/v1/services/embeddings/text-embedding/text-embedding"
EMBEDDING_MODEL = "text-embedding-v4"
DIMENSION = 1024


def load_api_key() -> str:
    value = os.environ.get("DASHSCOPE_API_KEY")
    if value:
        return value
    for env_file in dict.fromkeys((ENV_FILE, LEGACY_ENV_FILE)):
        if not env_file.is_file():
            continue
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, separator, raw_value = line.partition("=")
            if separator and key.strip() == "DASHSCOPE_API_KEY":
                raw_value = raw_value.strip()
                if len(raw_value) >= 2 and raw_value[0] == raw_value[-1] and raw_value[0] in "\"'":
                    raw_value = raw_value[1:-1]
                if raw_value:
                    return raw_value
    raise RuntimeError("DASHSCOPE_API_KEY is unavailable; set it in the environment or agent/.env")


def read_faqs() -> dict[str, dict[str, str]]:
    text = CORPUS.read_text(encoding="utf-8")
    sections = re.split(r"(?=^## FAQ-DEMO-\d+[：:])", text, flags=re.MULTILINE)
    faqs: dict[str, dict[str, str]] = {}
    for section in sections:
        heading = re.match(r"^## (FAQ-DEMO-\d+)[：:][ \t]*(.+)$", section, flags=re.MULTILINE)
        if not heading:
            continue
        doc_id, title = heading.groups()

        def field(label: str) -> str:
            match = re.search(rf"^\*\*{label}：\*\*\s*(.+)$", section, flags=re.MULTILINE)
            if not match:
                raise RuntimeError(f"Missing {label} in {doc_id}")
            return match.group(1).strip()

        category = field("分类")
        questions = field("检索问题")
        answer = field("演示答复")
        tags = field("标签")
        faqs[doc_id] = {
            "title": title,
            "text": f"标题：{title}\n分类：{category}\n常见问法：{questions}\n答复：{answer}\n标签：{tags}",
            "version": "demo-policy-v0.1",
            "source": f"{CORPUS.name}#{doc_id}",
        }
    return faqs


def markdown_rows(path: Path, id_pattern: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if re.match(rf"^\| {id_pattern} \|", line):
            rows.append([part.strip() for part in line.strip().strip("|").split("|")])
    return rows


def parse_calibration_cases(faqs: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    prior_retrieval = json.loads(RETRIEVAL_RESULTS.read_text(encoding="utf-8"))
    retrieval_by_id = {row["id"]: row for row in prior_retrieval["rows"]}
    cases: list[dict[str, Any]] = []
    for columns in markdown_rows(CALIBRATION_DATASET, r"[PN]\d{3}"):
        case_id, _retrieval_class, _relevant, expected_faq, expected_status, _java_check, query, *_ = columns
        retrieval = retrieval_by_id[case_id]
        candidates = []
        for item in retrieval["top3"]:
            faq = faqs[item["faq_id"]]
            candidates.append(
                {
                    "doc_id": item["faq_id"],
                    "title": faq["title"],
                    "version": faq["version"],
                    "source": faq["source"],
                    "text": faq["text"],
                    "distance": float(item["distance"]),
                }
            )
        cases.append(
            {
                "id": case_id,
                "query": query,
                "expected_status": expected_status.strip("`") ,
                "expected_faqs": [] if expected_faq == "—" else [expected_faq],
                "candidates": candidates,
            }
        )
    if len(cases) != 50:
        raise RuntimeError(f"Expected 50 v2 calibration rows, found {len(cases)}")
    return cases


def parse_holdout_cases() -> list[dict[str, Any]]:
    cases = []
    for columns in markdown_rows(HOLDOUT_DATASET, r"H\d{3}"):
        case_id, expected_status, expected_faqs, query, _rationale = columns
        cases.append(
            {
                "id": case_id,
                "query": query,
                "expected_status": expected_status.strip("`") ,
                "expected_faqs": [] if expected_faqs == "—" else [item.strip() for item in re.split(r"[,、]", expected_faqs)],
            }
        )
    if len(cases) != 20:
        raise RuntimeError(f"Expected 20 frozen holdout rows, found {len(cases)}")
    return cases


async def embed(texts: list[str], api_key: str) -> list[list[float]]:
    from after_sales_agent.telemetry.call_logging import CallTimer

    vectors: list[list[float]] = []
    async with httpx.AsyncClient(timeout=60, verify=certifi.where()) as client:
        for start in range(0, len(texts), 10):
            batch = texts[start : start + 10]
            payload = {
                "model": EMBEDDING_MODEL,
                "input": {"texts": batch},
                "parameters": {"text_type": "query", "dimension": DIMENSION},
            }
            timer = CallTimer(
                provider="alibaba_model_studio",
                model_name=EMBEDDING_MODEL,
                call_type="QUERY_EMBEDDING",
            )
            usage: dict[str, Any] = {}
            try:
                response = await client.post(
                    EMBEDDING_URL,
                    json=payload,
                    headers={"Authorization": f"Bearer {api_key}"},
                )
                response.raise_for_status()
                result = response.json()
                usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
                items = result.get("output", {}).get("embeddings", [])
                if len(items) != len(batch):
                    raise RuntimeError(f"Expected {len(batch)} embeddings, received {len(items)}")
                batch_vectors = [item["embedding"] for item in sorted(items, key=lambda item: item["text_index"])]
                if any(len(vector) != DIMENSION for vector in batch_vectors):
                    raise RuntimeError("Embedding API returned an unexpected vector dimension")
            except asyncio.CancelledError as exc:
                timer.finish(usage=usage, error=exc)
                raise
            except Exception as exc:
                timer.finish(usage=usage, error=exc)
                raise
            timer.finish(usage=usage)
            vectors.extend(batch_vectors)
    return vectors


async def retrieve_holdout(cases: list[dict[str, Any]], api_key: str) -> None:
    vectors = await embed([case["query"] for case in cases], api_key)

    def query_chroma() -> dict[str, Any]:
        client = chromadb.PersistentClient(
            path=str(DB_PATH), settings=Settings(anonymized_telemetry=False)
        )
        collection = client.get_collection("after_sales_faq_demo_v01")
        where = {"$and": [{"review_status": {"$eq": "approved"}}, {"active": {"$eq": True}}]}
        return collection.query(
            query_embeddings=vectors,
            n_results=3,
            where=where,
            include=["documents", "metadatas", "distances"],
        )

    results = await asyncio.to_thread(query_chroma)
    for index, case in enumerate(cases):
        candidates = []
        for doc, metadata, distance in zip(
            results["documents"][index], results["metadatas"][index], results["distances"][index]
        ):
            candidates.append(
                {
                    "doc_id": metadata["doc_id"],
                    "title": metadata["title"],
                    "version": metadata["version"],
                    "source": f"{metadata['source_name']}#{metadata['doc_id']}",
                    "text": doc,
                    "distance": float(distance),
                }
            )
        case["candidates"] = candidates


def classification_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    labels = ("supported", "partial", "unsupported")
    predicted_labels = (*labels, "verification_error")
    matrix = {expected: {actual: 0 for actual in predicted_labels} for expected in labels}
    for row in rows:
        matrix[row["expected_status"]][row["actual_status"]] += 1
    per_class: dict[str, dict[str, float | int]] = {}
    f1_values: list[float] = []
    for label in labels:
        tp = matrix[label][label]
        fp = sum(matrix[other][label] for other in labels if other != label)
        fn = sum(matrix[label][other] for other in predicted_labels if other != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": sum(matrix[label].values()),
        }
        f1_values.append(f1)
    negative = [row for row in rows if row["expected_status"] != "supported"]
    actually_supported = [row for row in rows if row["actual_status"] == "supported"]
    return {
        "confusion_matrix": matrix,
        "accuracy": round(sum(matrix[label][label] for label in labels) / len(rows), 4),
        "macro_f1": round(sum(f1_values) / len(f1_values), 4),
        "per_class": per_class,
        "negative_false_supported_rate": round(
            sum(row["actual_status"] == "supported" for row in negative) / len(negative), 4
        ),
        "supported_precision": round(
            sum(row["expected_status"] == "supported" for row in actually_supported) / len(actually_supported), 4
        ) if actually_supported else 0.0,
        "citation_validation_pass_rate": round(
            sum(row["citation_validation_passed"] for row in rows) / len(rows), 4
        ),
    }


async def run_cases(
    cases: list[dict[str, Any]], adapter: Any, mode: str, evaluation_thread_id: str
) -> tuple[dict[str, Any], dict[str, str]]:
    from after_sales_agent.telemetry.call_logging import call_context
    from after_sales_agent.rag.evidence import EvidenceCandidate, EvidenceDecision, validate_evidence_decision
    from after_sales_agent.rag.evidence_graph import build_evidence_check_graph

    graph = build_evidence_check_graph(adapter)
    semaphore = asyncio.Semaphore(3)
    turn_ids = {case["id"]: str(uuid.uuid4()) for case in cases}

    async def evaluate(case: dict[str, Any]) -> dict[str, Any]:
        async with semaphore:
            with call_context(
                agent_thread_id=evaluation_thread_id, turn_id=turn_ids[case["id"]]
            ):
                state = await graph.ainvoke({"query": case["query"], "candidates": case["candidates"]})
        candidate_models = [EvidenceCandidate.model_validate(item) for item in case["candidates"]]
        decision_payload = state.get("decision")
        decision = EvidenceDecision.model_validate(decision_payload) if decision_payload else None
        citation_validation_passed = bool(
            decision and not validate_evidence_decision(decision, candidate_models)
        )
        retrieved_ids = [item["doc_id"] for item in case["candidates"]]
        return {
            "id": case["id"],
            "query": case["query"],
            "expected_status": case["expected_status"],
            "actual_status": state.get("status", "verification_error"),
            "expected_faqs": case["expected_faqs"],
            "retrieved_ids": retrieved_ids,
            "retrieval_hit_at_3": bool(set(case["expected_faqs"]) & set(retrieved_ids)) if case["expected_faqs"] else None,
            "decision": decision.model_dump(mode="json") if decision else None,
            "citation_validation_passed": citation_validation_passed,
            "validation_errors": state.get("validation_errors", []),
            "usage": state.get("usage", {}),
        }

    rows = await asyncio.gather(*(evaluate(case) for case in cases))
    usage = {
        key: sum(int(row["usage"].get(key, 0)) for row in rows)
        for key in ("input_tokens", "output_tokens", "total_tokens")
    }
    retrieval_rows = [row for row in rows if row["retrieval_hit_at_3"] is not None]
    result = {
        "run_type": mode,
        "provider": adapter.provider,
        "model": adapter.model,
        "cases": len(rows),
        "prompt_sha256": hashlib.sha256(
            __import__("after_sales_agent.rag.evidence", fromlist=["EVIDENCE_SYSTEM_PROMPT"]).EVIDENCE_SYSTEM_PROMPT.encode("utf-8")
        ).hexdigest(),
        "embedding_model": EMBEDDING_MODEL if mode == "holdout" else None,
        "embedding_dimension": DIMENSION if mode == "holdout" else None,
        "retrieval_hit_at_3": round(sum(row["retrieval_hit_at_3"] for row in retrieval_rows) / len(retrieval_rows), 4) if retrieval_rows else None,
        "metrics": classification_metrics(rows),
        "usage": usage,
        "rows": rows,
    }
    return result, turn_ids


async def reconcile_call_logs(
    sink: Any, case_turn_ids: dict[str, str], embedding_turn_id: str | None
) -> dict[str, Any]:
    from after_sales_agent.telemetry.call_logging import reconcile_turn_logs

    snapshot = await sink.flush(timeout_seconds=30.0)
    semaphore = asyncio.Semaphore(10)

    async def check_case(case_id: str, turn_id: str) -> dict[str, Any]:
        async with semaphore:
            return {"case_id": case_id, **await reconcile_turn_logs(turn_id, timeout_seconds=0.01)}

    cases = await asyncio.gather(
        *(check_case(case_id, turn_id) for case_id, turn_id in case_turn_ids.items())
    )
    embedding = (
        await reconcile_turn_logs(embedding_turn_id, timeout_seconds=0.01)
        if embedding_turn_id is not None else None
    )
    return {
        **snapshot,
        "reconciled": bool(
            sink.enabled and snapshot["reconciled"]
            and all(item["reconciled"] for item in cases)
            and (embedding is None or embedding["reconciled"])
        ),
        "embedding": embedding,
        "cases": cases,
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("calibration", "holdout"), required=True)
    parser.add_argument(
        "--allow-unlogged",
        action="store_true",
        help="仅供探索性试运行：允许关闭 AI 调用日志；结果不作为正式评测对账证据",
    )
    args = parser.parse_args()
    if not args.allow_unlogged and os.getenv("AI_CALL_LOG_ENABLED", "false").strip().lower() != "true":
        parser.error("正式评测须设置 AI_CALL_LOG_ENABLED=true；探索性试运行可显式传入 --allow-unlogged")
    api_key = load_api_key()
    os.environ["DASHSCOPE_API_KEY"] = api_key
    from after_sales_agent.telemetry.call_logging import active_call_logging_from_env, call_context, reconcile_turn_logs
    from after_sales_agent.models import QwenPlusAdapter

    async with active_call_logging_from_env() as sink:
        if sink.enabled:
            probe = await reconcile_turn_logs(str(uuid.uuid4()), timeout_seconds=0.1)
            if not probe["reconciled"]:
                raise SystemExit("AI 调用日志对账接口不可用；请先启动 business-mysql 模式的 Java 服务")
        adapter = QwenPlusAdapter()
        faqs = read_faqs()
        evaluation_thread_id = f"rag-eval:{uuid.uuid4()}"
        embedding_turn_id: str | None = None
        if args.mode == "calibration":
            cases = parse_calibration_cases(faqs)
            output_path = ROOT / "work" / "rag-eval" / "results_evidence_qwen_v2_calibration.json"
        else:
            cases = parse_holdout_cases()
            embedding_turn_id = str(uuid.uuid4())
            with call_context(
                agent_thread_id=evaluation_thread_id,
                turn_id=embedding_turn_id,
                node_name="holdout_retrieval",
            ):
                await retrieve_holdout(cases, api_key)
            output_path = ROOT / "work" / "rag-eval" / "results_evidence_qwen_holdout_v1.json"
        result, case_turn_ids = await run_cases(cases, adapter, args.mode, evaluation_thread_id)
        result["call_log_reconciliation"] = {
            "agent_thread_id": evaluation_thread_id,
            "unlogged_preview": not sink.enabled,
            **await reconcile_call_logs(sink, case_turn_ids, embedding_turn_id),
        }
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        printed = {key: value for key, value in result.items() if key not in ("rows", "call_log_reconciliation")}
        printed["call_log_reconciliation"] = {
            key: value for key, value in result["call_log_reconciliation"].items() if key != "cases"
        }
        print(json.dumps(printed, ensure_ascii=False, indent=2))
        if sink.enabled and not result["call_log_reconciliation"]["reconciled"]:
            raise SystemExit("评测分类结果已保存，但 AI 调用日志未完成对账")


if __name__ == "__main__":
    asyncio.run(main())
