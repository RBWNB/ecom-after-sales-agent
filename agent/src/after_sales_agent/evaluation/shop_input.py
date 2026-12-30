"""北京同步文本验收的输入上界。模型容量约束成功请求，用量估计不能缩小预留。"""
from dataclasses import dataclass
from hashlib import sha256
import time

import httpx

from .knowledge_live import EMBEDDING_URL, QWEN_URL
from .shop_budget import CAPS, CHAT, FLASH, VECTOR, INPUT_LIMIT, OUTPUT_LIMIT, RATES, check


# 2026-12-30 百炼 qwen4-max、qwen3.8-flash 非思考和 text-embedding-v4 单文本输入上限。
# 来源、计费假设及复核要求见 docs/SHOP_RAG_ACCEPTANCE_PLAN.md。
PROVIDER_MAX = {CHAT: 991_808, FLASH: 991_808, VECTOR: 8192}
BATCH_MAX = INPUT_LIMIT


@dataclass(frozen=True)
class ReviewedBound:
    """离线复核的供应商保证，必须覆盖服务端模板、历史和结构化输出开销。"""
    run_id: str
    phase: str
    request_digest: str
    tokens: int
    expires_at: int
    evidence_digest: str


# 只收录经独立核验的本批保证。不能从命令行、请求、历史用量或 Mock 自行登记。
REVIEWED: tuple[ReviewedBound, ...] = ()


def request_digest(phase, request: httpx.Request):
    """绑定规范化后的完整 HTTP 正文、接口和阶段，不存正文或鉴权头。"""
    check(phase in CAPS and request.method == "POST", "INVALID_SCOPE")
    endpoint = QWEN_URL if phase in ("plan", "answer") else EMBEDDING_URL
    check(str(request.url) == endpoint, "ENDPOINT")
    return sha256(phase.encode() + b"\0" + endpoint.encode() + b"\0" + request.content).hexdigest()


def valid(proof, run_id, phase):
    return (proof.run_id == run_id and proof.phase == phase and type(proof.tokens) is int
            and 0 < proof.tokens <= BATCH_MAX[CHAT] and type(proof.expires_at) is int
            and proof.expires_at > time.time() and all(len(s) == 64 and set(s) <= set("0123456789abcdef")
                                                       for s in (proof.request_digest, proof.evidence_digest)))


def preflight(run_id):
    """没有覆盖规划和回答的可用证明时，在两店索引之前就停止整个真实批次。"""
    if PROVIDER_MAX[CHAT] > BATCH_MAX[CHAT]:
        for phase in ("plan", "answer"):
            check(any(valid(p, run_id, phase) for p in REVIEWED), "CHAT_BOUND_UNAVAILABLE")


def provider_bound(run_id, phase, digest, chat_model=CHAT):
    """仅用于已通过请求白名单的单条向量或非思考 Qwen 请求。"""
    check(phase in CAPS, "INVALID_SCOPE")
    check(chat_model in (CHAT, FLASH), "INVALID_PROFILE")
    model = chat_model if phase in ("plan", "answer") else VECTOR
    maximum = PROVIDER_MAX[model]
    if maximum <= BATCH_MAX[model]:
        return maximum, "provider_max"
    matches = [p for p in REVIEWED if valid(p, run_id, phase) and p.request_digest == digest]
    check(len(matches) == 1, "UNPROVEN_INPUT")
    return matches[0].tokens, matches[0].evidence_digest


def capacity_report():
    """离线显示采用公开容量时的保守预留。金额按北京同步原价计算。"""
    from decimal import Decimal
    from .shop_budget import LIMIT

    for model in (CHAT, FLASH, VECTOR):
        inputs = PROVIDER_MAX[model]
        units = RATES[model][0] * inputs + RATES[model][1] * OUTPUT_LIMIT
        print(model, "公开输入上限", inputs, "本批限额", BATCH_MAX[model],
              "按公开上限预留 ¥", Decimal(units) / 10_000_000,
              "需更紧证明" if inputs > BATCH_MAX[model] or units > LIMIT else "容量覆盖")
    print("仅核算上限，未加载凭据或派发请求。")


if __name__ == "__main__":
    capacity_report()
