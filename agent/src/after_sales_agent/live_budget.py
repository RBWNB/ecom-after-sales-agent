"""Durable, pre-dispatch call quotas for an explicitly selected acceptance run.

The optional money policy reserves an externally verified worst-case cost for
every HTTP attempt. This ledger does not establish token bounds or supplier
prices itself and never contains prompts, credentials or business payloads.
Opening another connection or process segment never resets an existing run.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
import stat
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Iterator, Mapping
import uuid


_SCENES = tuple(f"L{number}" for number in range(1, 8))
S6_SMOKE_PROFILE = "s6-smoke"
S6_SMOKE_SCENE = "S6_SMOKE"
S6_SMOKE_LIMIT_MICROS = 7_000_000
S6_EVAL_PROFILE = "s6-eval"
S6_EVAL_FOLLOWUP_OFFLINE_PROFILE = "s6-eval-followup-offline"
S6_EVAL_FOLLOWUP_LIVE_PROFILE = "s6-eval-followup-live"
S6_EVAL_FOLLOWUP_RESUME_PROFILE = "s6-eval-followup-resume"
S6_EVAL_C52_PROFILE = "s6-eval-c52"
S6_EVAL_LATENCY_PROFILE = "s6-eval-latency"
S6_EVAL_V4_PROFILE = "s6-eval-v4"
S6_EVAL_C73_PROFILE = "s6-eval-c73"
S6_EVAL_S06B_PROFILE = "s6-eval-s06b"
S6_EVAL_C77_PROFILE = "s6-eval-c77"
S6_EVAL_C77_RESUME_PROFILE = "s6-eval-c77-resume"
S6_EVAL_C78_PROFILE = "s6-eval-c78"
S6_EVAL_C79_PROFILE = "s6-eval-c79"
S6_EVAL_C80_PROFILE = "s6-eval-c80"
S6_EVAL_C81_PROFILE = "s6-eval-c81"
S6_EVAL_C82_PROFILE = "s6-eval-c82"
S6_EVAL_C83_PROFILE = "s6-eval-c83"
S6_EVAL_C84_PROFILE = "s6-eval-c84"
S6_EVAL_C85_PROFILE = "s6-eval-c85"
S6_EVAL_C86_PROFILE = "s6-eval-c86"
S6_EVAL_V4_RESUME_PROFILE = "s6-eval-v4-resume"
S6_EVAL_CONTINUATION_PROFILE = "s6-eval-continuation"
S6_FAQ_LIVE_PROFILE = "s6-faq-live"
S6_EVAL_V2_PROFILE = "s6-eval-v2"
S6_EVAL_RESUME_PROFILE = "s6-eval-resume"
S6_EVAL_V3_RESUME_PROFILE = "s6-eval-v3-resume"
S6_FAQ_CORRECTIVE_PROFILE = "s6-faq-corrective"
S6_T24_LIVE_PROFILE = "s6-t24-live"
S6_T24_CORRECTIVE_PROFILE = "s6-t24-corrective"
S6_EVAL_SCENE = "S6_EVAL"
S6_EVAL_LIMIT_MICROS = 7_000_000
S6_EVAL_FOLLOWUP_LIVE_LIMIT_MICROS = 5_000_000
S6_EVAL_FOLLOWUP_RESUME_LIMIT_MICROS = S6_EVAL_FOLLOWUP_LIVE_LIMIT_MICROS - 3_524
S6_EVAL_C52_LIMIT_MICROS = 2_311_886
S6_EVAL_LATENCY_LIMIT_MICROS = 2_000_000
S6_EVAL_V4_LIMIT_MICROS = 5_000_000
S6_EVAL_C73_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - 11_371
S6_EVAL_S06B_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - 23_671
S6_EVAL_C77_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - 30_860
S6_EVAL_C77_RESUME_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - 39_761
S6_EVAL_C78_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - 46_519
S6_EVAL_C79_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - 60_670
S6_EVAL_C80_SETTLED_MICROS = 70_989
S6_EVAL_C80_UNSETTLED_MICROS = 1_153_895
S6_EVAL_C80_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - S6_EVAL_C80_SETTLED_MICROS - S6_EVAL_C80_UNSETTLED_MICROS
S6_EVAL_C81_SETTLED_MICROS = S6_EVAL_C80_SETTLED_MICROS + 67_869
S6_EVAL_C81_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - S6_EVAL_C81_SETTLED_MICROS - S6_EVAL_C80_UNSETTLED_MICROS
S6_EVAL_C82_SETTLED_MICROS = S6_EVAL_C81_SETTLED_MICROS + 19_332
S6_EVAL_C82_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - S6_EVAL_C82_SETTLED_MICROS - S6_EVAL_C80_UNSETTLED_MICROS
S6_EVAL_C83_SETTLED_MICROS = S6_EVAL_C82_SETTLED_MICROS
S6_EVAL_C83_UNSETTLED_MICROS = S6_EVAL_C80_UNSETTLED_MICROS + 1_153_895
S6_EVAL_C83_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - S6_EVAL_C83_SETTLED_MICROS - S6_EVAL_C83_UNSETTLED_MICROS
S6_EVAL_C84_SETTLED_MICROS = S6_EVAL_C83_SETTLED_MICROS + 21_125
S6_EVAL_C84_UNSETTLED_MICROS = S6_EVAL_C83_UNSETTLED_MICROS
S6_EVAL_C84_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - S6_EVAL_C84_SETTLED_MICROS - S6_EVAL_C84_UNSETTLED_MICROS
S6_EVAL_C85_SETTLED_MICROS = S6_EVAL_C84_SETTLED_MICROS
S6_EVAL_C85_UNSETTLED_MICROS = S6_EVAL_C84_UNSETTLED_MICROS + 1_153_895
S6_EVAL_C85_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - S6_EVAL_C85_SETTLED_MICROS - S6_EVAL_C85_UNSETTLED_MICROS
S6_EVAL_C86_SETTLED_MICROS = S6_EVAL_C85_SETTLED_MICROS + 27_818
S6_EVAL_C86_UNSETTLED_MICROS = S6_EVAL_C85_UNSETTLED_MICROS
S6_EVAL_C86_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - S6_EVAL_C86_SETTLED_MICROS - S6_EVAL_C86_UNSETTLED_MICROS
S6_EVAL_V4_RESUME_LIMIT_MICROS = S6_EVAL_V4_LIMIT_MICROS - 7_242
S6_FAQ_LIVE_LIMIT_MICROS = 3_000_000
S6_EVAL_V2_LIMIT_MICROS = 5_000_000
S6_EVAL_RESUME_LIMIT_MICROS = S6_EVAL_V2_LIMIT_MICROS - 29_236
S6_EVAL_V3_RESUME_LIMIT_MICROS = S6_EVAL_V2_LIMIT_MICROS - 50_404
S6_FAQ_CORRECTIVE_LIMIT_MICROS = 2_990_000
S6_T24_LIVE_LIMIT_MICROS = 2_000_000
S6_T24_CORRECTIVE_LIMIT_MICROS = S6_T24_LIVE_LIMIT_MICROS - 1_113
S6_EVAL_PARENT_ID = "45ff0a6f-0668-4a8c-8ef3-16fe4cc5784b"
S6_EVAL_PARENT_SHA = "79ab439307c8e18caeb33f0217819c15b3c5e49cb21ee95fc384a595fb759cef"
_LEGACY_PROFILE = "s2-s3"
_QWEN = frozenset({"AGENT_CHAT", "EVIDENCE_CHECK"})
_KINDS = (*sorted(_QWEN), "INDEX_EMBEDDING", "QUERY_EMBEDDING")
# C37 permits only the proven L1-L6 prefix. L7 must execute again even when
# a predecessor marked its logging checkpoint complete before answer review.
_INHERITABLE_SCENE_TYPES = {
    "L1": ("AGENT_CHAT",),
    "L2": ("AGENT_CHAT", "EVIDENCE_CHECK", "INDEX_EMBEDDING", "QUERY_EMBEDDING"),
    "L3": ("AGENT_CHAT",),
    "L4": ("AGENT_CHAT", "QUERY_EMBEDDING"),
    "L5": ("AGENT_CHAT", "EVIDENCE_CHECK", "INDEX_EMBEDDING", "QUERY_EMBEDDING"),
    "L6": ("AGENT_CHAT", "EVIDENCE_CHECK", "QUERY_EMBEDDING"),
}
_CODE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_FAQ_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")
_SQLITE_INT_MAX = (1 << 63) - 1


class BudgetError(RuntimeError):
    """仅暴露稳定原因码的预算拒绝，不携带请求或底层数据库错误文本。"""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


MONEY_BUDGET_EXHAUSTED = "money_budget_exhausted"


@dataclass(frozen=True)
class BudgetLimits:
    """验收批次的固定调用配额；属于工程限制，不表示金额硬封顶。"""

    qwen_calls: int = 34
    index_calls: int = 4
    query_calls: int = 7
    qwen_http_attempts: int = 64
    total_http_attempts: int = 75
    scene_qwen: tuple[int, ...] = (3, 4, 5, 7, 4, 4, 5)
    qwen_attempts_per_call: int = 2
    embedding_attempts_per_call: int = 1

    def __post_init__(self):
        scalar_names = set(asdict(self)) - {"scene_qwen"}
        for name in scalar_names:
            value = getattr(self, name)
            minimum = 0 if name == "index_calls" else 1
            if type(value) is not int or value < minimum:
                raise BudgetError("invalid_budget_limits")
        if (not isinstance(self.scene_qwen, (tuple, list)) or len(self.scene_qwen) != 7
                or any(type(value) is not int or value <= 0 for value in self.scene_qwen)):
            raise BudgetError("invalid_budget_limits")
        if self.qwen_attempts_per_call > 2 or self.embedding_attempts_per_call != 1:
            raise BudgetError("invalid_budget_limits")
        object.__setattr__(self, "scene_qwen", tuple(self.scene_qwen))


def _limits(value: BudgetLimits | Mapping[str, Any] | None) -> BudgetLimits:
    if value is None:
        return BudgetLimits()
    if isinstance(value, BudgetLimits):
        return value
    if not isinstance(value, Mapping):
        raise BudgetError("invalid_budget_limits")
    try:
        return BudgetLimits(**value)
    except (TypeError, ValueError):
        raise BudgetError("invalid_budget_limits") from None


# Retain the existing serialized limits shape. Each S6 profile only uses the
# first slot and cannot open legacy scenes.
S6_SMOKE_LIMITS = BudgetLimits(qwen_calls=4, index_calls=2, query_calls=1,
    qwen_http_attempts=4, total_http_attempts=7, scene_qwen=(4,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_LIMITS = BudgetLimits(qwen_calls=640, index_calls=6, query_calls=148,
    qwen_http_attempts=640, total_http_attempts=794, scene_qwen=(640,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_FOLLOWUP_OFFLINE_LIMITS = BudgetLimits(qwen_calls=640, index_calls=7, query_calls=148,
    qwen_http_attempts=640, total_http_attempts=795, scene_qwen=(640,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_FOLLOWUP_LIVE_LIMITS = BudgetLimits(qwen_calls=36, index_calls=7, query_calls=8,
    qwen_http_attempts=36, total_http_attempts=51, scene_qwen=(36,) * len(_SCENES),
    qwen_attempts_per_call=1)
# C67 uses the C66 remainder after two Qwen, seven document and one query attempt.
S6_EVAL_FOLLOWUP_RESUME_LIMITS = BudgetLimits(qwen_calls=34, index_calls=0, query_calls=7,
    qwen_http_attempts=34, total_http_attempts=41, scene_qwen=(34,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C52_LIMITS = BudgetLimits(qwen_calls=2, index_calls=0, query_calls=1,
    qwen_http_attempts=2, total_http_attempts=3, scene_qwen=(2,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_LATENCY_LIMITS = BudgetLimits(qwen_calls=36, index_calls=0, query_calls=8,
    qwen_http_attempts=36, total_http_attempts=44, scene_qwen=(36,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_V4_LIMITS = BudgetLimits(qwen_calls=758, index_calls=0, query_calls=177,
    qwen_http_attempts=758, total_http_attempts=935, scene_qwen=(758,) * len(_SCENES),
    qwen_attempts_per_call=1)
# C73 gives its physically separate ledger only the residual after C71 and C72.
S6_EVAL_C73_LIMITS = BudgetLimits(qwen_calls=749, index_calls=0, query_calls=175,
    qwen_http_attempts=749, total_http_attempts=924, scene_qwen=(749,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_S06B_LIMITS = BudgetLimits(qwen_calls=740, index_calls=0, query_calls=173,
    qwen_http_attempts=740, total_http_attempts=913, scene_qwen=(740,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C77_LIMITS = BudgetLimits(qwen_calls=735, index_calls=0, query_calls=172,
    qwen_http_attempts=735, total_http_attempts=907, scene_qwen=(735,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C77_RESUME_LIMITS = BudgetLimits(qwen_calls=730, index_calls=0, query_calls=170,
    qwen_http_attempts=730, total_http_attempts=900, scene_qwen=(730,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C78_LIMITS = BudgetLimits(qwen_calls=726, index_calls=0, query_calls=168,
    qwen_http_attempts=726, total_http_attempts=894, scene_qwen=(726,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C79_LIMITS = BudgetLimits(qwen_calls=716, index_calls=0, query_calls=166,
    qwen_http_attempts=716, total_http_attempts=882, scene_qwen=(716,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C80_LIMITS = BudgetLimits(qwen_calls=705, index_calls=0, query_calls=166,
    qwen_http_attempts=705, total_http_attempts=871, scene_qwen=(705,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C81_LIMITS = BudgetLimits(qwen_calls=655, index_calls=0, query_calls=150,
    qwen_http_attempts=655, total_http_attempts=805, scene_qwen=(655,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C82_LIMITS = BudgetLimits(qwen_calls=640, index_calls=0, query_calls=145,
    qwen_http_attempts=640, total_http_attempts=785, scene_qwen=(640,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C83_LIMITS = BudgetLimits(qwen_calls=639, index_calls=0, query_calls=145,
    qwen_http_attempts=639, total_http_attempts=784, scene_qwen=(639,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C84_LIMITS = BudgetLimits(qwen_calls=623, index_calls=0, query_calls=140,
    qwen_http_attempts=623, total_http_attempts=763, scene_qwen=(623,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C85_LIMITS = BudgetLimits(qwen_calls=622, index_calls=0, query_calls=140,
    qwen_http_attempts=622, total_http_attempts=762, scene_qwen=(622,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_C86_LIMITS = BudgetLimits(qwen_calls=603, index_calls=0, query_calls=133,
    qwen_http_attempts=603, total_http_attempts=736, scene_qwen=(603,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_V4_RESUME_LIMITS = BudgetLimits(qwen_calls=753, index_calls=0, query_calls=175,
    qwen_http_attempts=753, total_http_attempts=928, scene_qwen=(753,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_FAQ_LIVE_LIMITS = BudgetLimits(qwen_calls=12, index_calls=0, query_calls=4,
    qwen_http_attempts=12, total_http_attempts=16, scene_qwen=(12,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_V2_LIMITS = BudgetLimits(qwen_calls=640, index_calls=0, query_calls=148,
    qwen_http_attempts=640, total_http_attempts=788, scene_qwen=(640,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_EVAL_RESUME_LIMITS = BudgetLimits(qwen_calls=611, index_calls=0, query_calls=145,
    qwen_http_attempts=611, total_http_attempts=756, scene_qwen=(611,) * len(_SCENES),
    qwen_attempts_per_call=1)
# C64 uses the residual C62 allowance after 47 Qwen and 8 query attempts.
S6_EVAL_V3_RESUME_LIMITS = BudgetLimits(qwen_calls=593, index_calls=0, query_calls=140,
    qwen_http_attempts=593, total_http_attempts=733, scene_qwen=(593,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_FAQ_CORRECTIVE_LIMITS = BudgetLimits(qwen_calls=6, index_calls=0, query_calls=3,
    qwen_http_attempts=6, total_http_attempts=9, scene_qwen=(6,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_T24_LIVE_LIMITS = BudgetLimits(qwen_calls=6, index_calls=0, query_calls=1,
    qwen_http_attempts=6, total_http_attempts=7, scene_qwen=(6,) * len(_SCENES),
    qwen_attempts_per_call=1)
S6_T24_CORRECTIVE_LIMITS = BudgetLimits(qwen_calls=5, index_calls=0, query_calls=1,
    qwen_http_attempts=5, total_http_attempts=6, scene_qwen=(5,) * len(_SCENES),
    qwen_attempts_per_call=1)


@dataclass(frozen=True)
class _IsolatedProfile:
    """固定 S6 独立账本的版本、场景、额度和错误码边界。"""

    schema_version: int
    scene: str
    limits: BudgetLimits
    money_limit_micros: int
    error_prefix: str


_ISOLATED_PROFILES = {
    S6_SMOKE_PROFILE: _IsolatedProfile(2, S6_SMOKE_SCENE, S6_SMOKE_LIMITS, S6_SMOKE_LIMIT_MICROS, "smoke"),
    S6_EVAL_PROFILE: _IsolatedProfile(3, S6_EVAL_SCENE, S6_EVAL_LIMITS, S6_EVAL_LIMIT_MICROS, "eval"),
    S6_EVAL_FOLLOWUP_OFFLINE_PROFILE: _IsolatedProfile(12, S6_EVAL_SCENE, S6_EVAL_FOLLOWUP_OFFLINE_LIMITS,
                                                      S6_EVAL_LIMIT_MICROS, "eval_followup_offline"),
    S6_EVAL_FOLLOWUP_LIVE_PROFILE: _IsolatedProfile(13, S6_EVAL_SCENE, S6_EVAL_FOLLOWUP_LIVE_LIMITS,
                                                  S6_EVAL_FOLLOWUP_LIVE_LIMIT_MICROS, "eval_followup_live"),
    S6_EVAL_FOLLOWUP_RESUME_PROFILE: _IsolatedProfile(14, S6_EVAL_SCENE, S6_EVAL_FOLLOWUP_RESUME_LIMITS,
                                                    S6_EVAL_FOLLOWUP_RESUME_LIMIT_MICROS, "eval_followup_resume"),
    S6_EVAL_C52_PROFILE: _IsolatedProfile(15, S6_EVAL_SCENE, S6_EVAL_C52_LIMITS, S6_EVAL_C52_LIMIT_MICROS, "eval_c52"),
    S6_EVAL_LATENCY_PROFILE: _IsolatedProfile(16, S6_EVAL_SCENE, S6_EVAL_LATENCY_LIMITS,
                                            S6_EVAL_LATENCY_LIMIT_MICROS, "eval_latency"),
    S6_EVAL_V4_PROFILE: _IsolatedProfile(17, S6_EVAL_SCENE, S6_EVAL_V4_LIMITS, S6_EVAL_V4_LIMIT_MICROS, "eval_v4"),
    S6_EVAL_C73_PROFILE: _IsolatedProfile(19, S6_EVAL_SCENE, S6_EVAL_C73_LIMITS,
                                         S6_EVAL_C73_LIMIT_MICROS, "eval_c73"),
    S6_EVAL_S06B_PROFILE: _IsolatedProfile(20, S6_EVAL_SCENE, S6_EVAL_S06B_LIMITS,
                                          S6_EVAL_S06B_LIMIT_MICROS, "eval_s06b"),
    S6_EVAL_C77_PROFILE: _IsolatedProfile(21, S6_EVAL_SCENE, S6_EVAL_C77_LIMITS,
                                         S6_EVAL_C77_LIMIT_MICROS, "eval_c77"),
    S6_EVAL_C77_RESUME_PROFILE: _IsolatedProfile(22, S6_EVAL_SCENE, S6_EVAL_C77_RESUME_LIMITS,
        S6_EVAL_C77_RESUME_LIMIT_MICROS, "eval_c77_resume"),
    S6_EVAL_C78_PROFILE: _IsolatedProfile(23, S6_EVAL_SCENE, S6_EVAL_C78_LIMITS,
        S6_EVAL_C78_LIMIT_MICROS, "eval_c78"),
    S6_EVAL_C79_PROFILE: _IsolatedProfile(24, S6_EVAL_SCENE, S6_EVAL_C79_LIMITS,
        S6_EVAL_C79_LIMIT_MICROS, "eval_c79"),
    S6_EVAL_C80_PROFILE: _IsolatedProfile(25, S6_EVAL_SCENE, S6_EVAL_C80_LIMITS,
        S6_EVAL_C80_LIMIT_MICROS, "eval_c80"),
    S6_EVAL_C81_PROFILE: _IsolatedProfile(26, S6_EVAL_SCENE, S6_EVAL_C81_LIMITS,
        S6_EVAL_C81_LIMIT_MICROS, "eval_c81"),
    S6_EVAL_C82_PROFILE: _IsolatedProfile(27, S6_EVAL_SCENE, S6_EVAL_C82_LIMITS,
        S6_EVAL_C82_LIMIT_MICROS, "eval_c82"),
    S6_EVAL_C83_PROFILE: _IsolatedProfile(28, S6_EVAL_SCENE, S6_EVAL_C83_LIMITS,
        S6_EVAL_C83_LIMIT_MICROS, "eval_c83"),
    S6_EVAL_C84_PROFILE: _IsolatedProfile(29, S6_EVAL_SCENE, S6_EVAL_C84_LIMITS,
        S6_EVAL_C84_LIMIT_MICROS, "eval_c84"),
    S6_EVAL_C85_PROFILE: _IsolatedProfile(30, S6_EVAL_SCENE, S6_EVAL_C85_LIMITS,
        S6_EVAL_C85_LIMIT_MICROS, "eval_c85"),
    S6_EVAL_C86_PROFILE: _IsolatedProfile(31, S6_EVAL_SCENE, S6_EVAL_C86_LIMITS,
        S6_EVAL_C86_LIMIT_MICROS, "eval_c86"),
    S6_EVAL_V4_RESUME_PROFILE: _IsolatedProfile(18, S6_EVAL_SCENE, S6_EVAL_V4_RESUME_LIMITS,
                                                S6_EVAL_V4_RESUME_LIMIT_MICROS, "eval_v4_resume"),
    S6_EVAL_CONTINUATION_PROFILE: _IsolatedProfile(4, S6_EVAL_SCENE, S6_EVAL_LIMITS, S6_EVAL_LIMIT_MICROS, "eval_continuation"),
    S6_FAQ_LIVE_PROFILE: _IsolatedProfile(5, S6_EVAL_SCENE, S6_FAQ_LIVE_LIMITS, S6_FAQ_LIVE_LIMIT_MICROS, "faq_live"),
    S6_EVAL_V2_PROFILE: _IsolatedProfile(6, S6_EVAL_SCENE, S6_EVAL_V2_LIMITS, S6_EVAL_V2_LIMIT_MICROS, "eval_v2"),
    S6_FAQ_CORRECTIVE_PROFILE: _IsolatedProfile(7, S6_EVAL_SCENE, S6_FAQ_CORRECTIVE_LIMITS,
                                               S6_FAQ_CORRECTIVE_LIMIT_MICROS, "faq_corrective"),
    S6_EVAL_RESUME_PROFILE: _IsolatedProfile(8, S6_EVAL_SCENE, S6_EVAL_RESUME_LIMITS,
                                             S6_EVAL_RESUME_LIMIT_MICROS, "eval_resume"),
    S6_T24_LIVE_PROFILE: _IsolatedProfile(9, S6_EVAL_SCENE, S6_T24_LIVE_LIMITS,
                                         S6_T24_LIVE_LIMIT_MICROS, "t24_live"),
    S6_T24_CORRECTIVE_PROFILE: _IsolatedProfile(10, S6_EVAL_SCENE, S6_T24_CORRECTIVE_LIMITS,
                                               S6_T24_CORRECTIVE_LIMIT_MICROS, "t24_corrective"),
    S6_EVAL_V3_RESUME_PROFILE: _IsolatedProfile(11, S6_EVAL_SCENE, S6_EVAL_V3_RESUME_LIMITS,
                                                S6_EVAL_V3_RESUME_LIMIT_MICROS, "eval_v3_resume"),
}
_BUDGET_SCHEMA_VERSIONS = {1, *(profile.schema_version for profile in _ISOLATED_PROFILES.values())}
_EVAL_INHERITANCE = {
    S6_EVAL_C73_PROFILE: ("live_budget_c73_inheritance", 9, 2, 11_371),
    S6_EVAL_S06B_PROFILE: ("live_budget_s06b_inheritance", 18, 4, 23_671),
    S6_EVAL_C77_PROFILE: ("live_budget_c77_inheritance", 23, 5, 30_860),
    S6_EVAL_C77_RESUME_PROFILE: ("live_budget_c77_resume_inheritance", 28, 7, 39_761),
    S6_EVAL_C78_PROFILE: ("live_budget_c78_inheritance", 32, 9, 46_519),
    S6_EVAL_C79_PROFILE: ("live_budget_c79_inheritance", 42, 11, 60_670),
    S6_EVAL_C80_PROFILE: ("live_budget_c80_inheritance", 53, 11, S6_EVAL_C80_SETTLED_MICROS,
                         S6_EVAL_C80_UNSETTLED_MICROS),
    S6_EVAL_C81_PROFILE: ("live_budget_c81_inheritance", 103, 27, S6_EVAL_C81_SETTLED_MICROS,
                         S6_EVAL_C80_UNSETTLED_MICROS),
    S6_EVAL_C82_PROFILE: ("live_budget_c82_inheritance", 118, 32, S6_EVAL_C82_SETTLED_MICROS,
                         S6_EVAL_C80_UNSETTLED_MICROS),
    S6_EVAL_C83_PROFILE: ("live_budget_c83_inheritance", 119, 32, S6_EVAL_C83_SETTLED_MICROS,
                         S6_EVAL_C83_UNSETTLED_MICROS),
    S6_EVAL_C84_PROFILE: ("live_budget_c84_inheritance", 135, 37, S6_EVAL_C84_SETTLED_MICROS,
                         S6_EVAL_C84_UNSETTLED_MICROS),
    S6_EVAL_C85_PROFILE: ("live_budget_c85_inheritance", 136, 37, S6_EVAL_C85_SETTLED_MICROS,
                         S6_EVAL_C85_UNSETTLED_MICROS),
    S6_EVAL_C86_PROFILE: ("live_budget_c86_inheritance", 155, 44, S6_EVAL_C86_SETTLED_MICROS,
                         S6_EVAL_C86_UNSETTLED_MICROS),
}
_EVAL_INHERITANCE_COLUMNS = ("qwen_http", "query_http", "settled_micros", "unsettled_reserved_micros")


def _encoded_limits(value: BudgetLimits) -> str:
    return json.dumps(asdict(value), sort_keys=True, separators=(",", ":"))


def _compatible_previous_limits(encoded: str, current: BudgetLimits) -> bool:
    """C37 permits only 32→34 Qwen calls; all other persisted limits stay exact."""
    if encoded == _encoded_limits(current):
        return True
    previous = _limits(json.loads(encoded))
    return (previous.qwen_calls == 32 and current.qwen_calls == 34
            and {**asdict(previous), "qwen_calls": 34} == asdict(current))


def _uuid(value: Any) -> str:
    if not isinstance(value, str):
        raise BudgetError("invalid_budget_identifier")
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise BudgetError("invalid_budget_identifier") from None


def _code(value: Any) -> str:
    if not isinstance(value, str) or not _CODE.fullmatch(value):
        raise BudgetError("invalid_budget_metadata")
    return value


def _unsafe_budget_artifact(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def read_completed_faq_budget(path: Path, run_id: str, policy_sha256: str, *, profile: str = S6_FAQ_LIVE_PROFILE) -> dict[str, Any]:
    """Bind a FAQ smoke result to a sealed, settled, read-only ledger."""
    if profile not in (S6_FAQ_LIVE_PROFILE, S6_FAQ_CORRECTIVE_PROFILE):
        raise BudgetError("faq_live_budget_profile_invalid")
    budget = _ISOLATED_PROFILES[profile]
    try:
        if (run_id != _uuid(run_id) or path.parent.name != run_id or path.name != "budget.sqlite"
                or path.resolve() != path or _unsafe_budget_artifact(path) or not path.is_file()
                or any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal"))):
            raise BudgetError("faq_live_budget_not_closed")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            run = db.execute("SELECT run_id,schema_version,limits_json,halt_code FROM live_budget_run").fetchone()
            scene = db.execute("SELECT scene,state FROM live_budget_scenes").fetchall()
            money = db.execute("SELECT limit_micros,policy_sha256 FROM live_budget_money").fetchone()
            if (run != (run_id, budget.schema_version, _encoded_limits(budget.limits), None)
                    or scene != [(S6_EVAL_SCENE, "COMPLETE")]
                    or money != (budget.money_limit_micros, policy_sha256)
                    or db.execute("SELECT 1 FROM live_budget_carry").fetchone()
                    or db.execute("SELECT 1 FROM live_budget_segments WHERE sealed=0").fetchone()
                    or db.execute("SELECT 1 FROM live_budget_invocations WHERE state!='FINISHED' OR error_code IS NOT NULL").fetchone()):
                raise BudgetError("faq_live_budget_not_completed")
            rows = db.execute("SELECT i.segment,i.kind,i.node,COUNT(a.attempt_id),COUNT(c.cost_micros),SUM(c.cost_micros) "
                              "FROM live_budget_invocations i LEFT JOIN live_budget_attempts a USING(invocation_id) "
                              "LEFT JOIN live_budget_attempt_costs c USING(attempt_id) GROUP BY i.invocation_id").fetchall()
            segments = [row[0] for row in db.execute("SELECT segment FROM live_budget_segments")]
            expected_calls = {("AGENT_CHAT", "route_plan"), ("EVIDENCE_CHECK", "evidence_check"),
                              ("QUERY_EMBEDDING", "search_faq")}
            expected = {(segment, kind, node) for segment in segments for kind, node in expected_calls}
            if (len(segments) != budget.limits.query_calls or len(rows) != len(expected)
                    or {(segment, kind, node) for segment, kind, node, *_ in rows} != expected
                    or any(count != 1 or settled != 1 for _, _, _, count, settled, _ in rows)):
                raise BudgetError("faq_live_budget_attempts_invalid")
            cost = sum(row[-1] for row in rows)
            if not 0 <= cost <= budget.money_limit_micros:
                raise BudgetError("faq_live_budget_cost_invalid")
        return {"http_attempts": len(rows), "settled_upper_micros": cost,
                "ledger_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    except (OSError, sqlite3.Error, ValueError):
        raise BudgetError("faq_live_budget_invalid") from None


def read_completed_t24_budget(path: Path, run_id: str, policy_sha256: str, *,
                              profile_name: str = S6_T24_LIVE_PROFILE) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """只读校验已完成的 T24 单段账本，返回摘要与供对账的出站凭据。"""
    if profile_name not in (S6_T24_LIVE_PROFILE, S6_T24_CORRECTIVE_PROFILE):
        raise BudgetError("t24_live_budget_profile_invalid")
    profile = _ISOLATED_PROFILES[profile_name]
    try:
        if (run_id != _uuid(run_id) or path.parts[-4:] != ("work", S6_EVAL_PROFILE, run_id, "budget.sqlite")
                or path.resolve() != path or _unsafe_budget_artifact(path) or not path.is_file()
                or any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal"))):
            raise BudgetError("t24_live_budget_not_closed")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            run = db.execute("SELECT run_id,schema_version,limits_json,halt_code FROM live_budget_run").fetchone()
            scene = db.execute("SELECT scene,state FROM live_budget_scenes").fetchall()
            money = db.execute("SELECT limit_micros,policy_sha256 FROM live_budget_money").fetchone()
            segments = db.execute("SELECT segment,sealed FROM live_budget_segments").fetchall()
            if (run != (run_id, profile.schema_version, _encoded_limits(profile.limits), None)
                    or scene != [(S6_EVAL_SCENE, "COMPLETE")]
                    or money != (profile.money_limit_micros, policy_sha256)
                    or len(segments) != 1 or segments[0][1] != 1
                    or db.execute("SELECT 1 FROM live_budget_carry").fetchone()
                    or db.execute("SELECT 1 FROM live_budget_invocations WHERE state!='FINISHED' OR error_code IS NOT NULL").fetchone()):
                raise BudgetError("t24_live_budget_not_completed")
            invocation_count = db.execute("SELECT COUNT(*) FROM live_budget_invocations").fetchone()[0]
            db.row_factory = sqlite3.Row
            rows = [BudgetLedger._http_receipt(db, row[0]) for row in db.execute(
                "SELECT attempt_id FROM live_budget_attempts ORDER BY created_at,attempt_id")]
        if (not 1 <= len(rows) == invocation_count <= profile.limits.total_http_attempts
                or len({row["invocation_id"] for row in rows}) != len(rows)
                or any(row["attempt"] != 1 or row["segment"] != segments[0][0] or row["scene"] != S6_EVAL_SCENE
                       or row["kind"] not in _QWEN | {"QUERY_EMBEDDING"} or not row["settled_at"]
                       or type(row["cost_micros"]) is not int or not 0 <= row["cost_micros"] <= row["reserved_micros"]
                       for row in rows)
                or sum(row["kind"] in _QWEN for row in rows) > profile.limits.qwen_http_attempts
                or sum(row["kind"] == "QUERY_EMBEDDING" for row in rows) > profile.limits.query_calls
                or not any(row["kind"] == "AGENT_CHAT" and row["node"] == "route_plan" for row in rows)):
            raise BudgetError("t24_live_budget_attempts_invalid")
        cost = sum(row["cost_micros"] for row in rows)
        if not 0 <= cost <= profile.money_limit_micros:
            raise BudgetError("t24_live_budget_cost_invalid")
        return {"http_attempts": len(rows), "settled_upper_micros": cost,
                "ledger_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}, rows
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise BudgetError("t24_live_budget_invalid") from None


def _valid_inherited_scene_evidence(scene: str, evidence: Any, ancestry: list[dict[str, Any]]) -> bool:
    """Validate carried proof without manufacturing new invocations or logs."""
    if not isinstance(evidence, dict):
        return False
    entered, attempts = evidence.get("entered"), evidence.get("http_attempts")
    if (type(entered) is not int or entered < 2 or type(attempts) is not int or attempts < entered
            or not any(evidence.get("run_id") == item["run_id"] and evidence.get("sha256") == item["sha256"]
                       for item in ancestry)):
        return False
    if scene == "L1":
        # Original frozen L1 summaries contain only these aggregate counters.
        return True
    kinds, nodes = evidence.get("call_types"), evidence.get("agent_chat_nodes")
    if (not isinstance(kinds, dict) or not set(_INHERITABLE_SCENE_TYPES[scene]).issubset(kinds)
            or not set(kinds).issubset(_KINDS) or not isinstance(nodes, dict)
            or not {"route_plan", "agent"}.issubset(nodes)):
        return False
    if any(not isinstance(item, dict) or type(item.get("entered")) is not int or item["entered"] <= 0
           or type(item.get("http_attempts")) is not int or item["http_attempts"] < item["entered"]
           for item in kinds.values()):
        return False
    return (sum(item["entered"] for item in kinds.values()) == entered
            and sum(item["http_attempts"] for item in kinds.values()) == attempts
            and all(type(count) is int and count > 0 for count in nodes.values())
            and sum(nodes.values()) == kinds["AGENT_CHAT"]["entered"])


def read_previous_budget(path: str | Path, sha256: str, *, _c54: bool = False) -> dict[str, Any]:
    """Read a frozen predecessor from an in-memory copy; never reopen it writable.

    Closed WAL state, sealed segments and settled costs are required. Ancestor
    totals are carried once, without creating synthetic invocation/log records.
    """
    path = Path(path)
    if not isinstance(sha256, str) or not _SHA256.fullmatch(sha256):
        raise BudgetError("previous_budget_digest_invalid")
    try:
        if path.is_symlink() or any(Path(str(path) + suffix).exists() and Path(str(path) + suffix).stat().st_size
                                    for suffix in ("-wal", "-journal")):
            raise BudgetError("previous_budget_not_closed")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha256:
            raise BudgetError("previous_budget_digest_mismatch")
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            # A closed WAL database retains WAL format markers in its main
            # header. No WAL/journal data remains (checked above); normalize
            # only this private in-memory copy so SQLite does not seek a WAL.
            memory_data = data[:18] + b"\x01\x01" + data[20:] if data[:16] == b"SQLite format 3\x00" else data
            db.deserialize(memory_data)
            db.execute("PRAGMA query_only=ON")
            run = db.execute("SELECT * FROM live_budget_run WHERE singleton=1").fetchone()
            if run is None or run["schema_version"] != (3 if _c54 else 1) or not run["halt_code"]:
                raise BudgetError("previous_budget_not_stopped")
            if (db.execute("SELECT 1 FROM live_budget_segments WHERE sealed=0").fetchone()
                    or db.execute("SELECT 1 FROM live_budget_invocations WHERE state!='FINISHED'").fetchone()):
                raise BudgetError("previous_budget_unsealed")
            money = db.execute("SELECT * FROM live_budget_money WHERE singleton=1").fetchone()
            if money is None or db.execute("SELECT 1 FROM live_budget_attempts a LEFT JOIN live_budget_attempt_costs c ON a.attempt_id=c.attempt_id WHERE c.cost_micros IS NULL").fetchone():
                raise BudgetError("previous_budget_unsettled")
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            inherited = db.execute("SELECT summary_json FROM live_budget_carry WHERE singleton=1").fetchone() if "live_budget_carry" in tables else None
            previous = json.loads(inherited[0]) if inherited else None
            reserved = {kind: db.execute("SELECT COUNT(*) FROM live_budget_invocations WHERE kind=?", (kind,)).fetchone()[0]
                        + (previous["adapter_reserved"][kind] if previous else 0) for kind in _KINDS}
            http = {kind: db.execute("SELECT COUNT(*) FROM live_budget_attempts a JOIN live_budget_invocations i ON a.invocation_id=i.invocation_id WHERE i.kind=?", (kind,)).fetchone()[0]
                    + (previous["http_attempts"][kind] if previous else 0) for kind in _KINDS}
            cost = db.execute("SELECT COALESCE(SUM(cost_micros),0) FROM live_budget_attempt_costs").fetchone()[0]
            cost += previous["committed_upper_micros"] if previous else 0
            ancestry = previous["ancestry"] if previous else []
            run_id = _uuid(run["run_id"])
            if _c54 and (previous is not None or run_id != S6_EVAL_PARENT_ID
                    or run["halt_code"] != "s6_eval_execution_stopped" or cost != 400
                    or reserved != http or http["INDEX_EMBEDDING"] != 6 or sum(http.values()) != 6
                    or run["limits_json"] != _encoded_limits(S6_EVAL_LIMITS)):
                raise BudgetError("eval_continuation_parent_totals_invalid")
            if run_id in {item["run_id"] for item in ancestry}:
                raise BudgetError("previous_budget_cycle")
            completed_scenes = []
            scene_evidence = {}
            for scene, required_types in _INHERITABLE_SCENE_TYPES.items():
                completed = db.execute("SELECT state FROM live_budget_scenes WHERE scene=?", (scene,)).fetchone()
                if completed is None or completed["state"] != "COMPLETE":
                    break
                calls = [dict(row) for row in db.execute(
                    "SELECT i.kind,i.node,i.entered_at,COUNT(a.attempt_id) AS http FROM live_budget_invocations i "
                    "JOIN live_budget_segments s ON s.segment=i.segment "
                    "LEFT JOIN live_budget_attempts a ON a.invocation_id=i.invocation_id "
                    "WHERE i.scene=? AND i.state='FINISHED' AND s.sealed=1 GROUP BY i.invocation_id", (scene,))]
                nodes = {item["node"] for item in calls if item["kind"] == "AGENT_CHAT"}
                if (calls and all(item["entered_at"] is not None and item["http"] > 0 for item in calls)
                        and set(required_types).issubset({item["kind"] for item in calls})
                        and {"route_plan", "agent"}.issubset(nodes)):
                    evidence = {"run_id": run_id, "sha256": sha256,
                        "entered": len(calls), "http_attempts": sum(item["http"] for item in calls)}
                    # Preserve the original L1 evidence shape so frozen carry
                    # summaries remain byte-for-byte comparable on restart.
                    if scene != "L1":
                        evidence["call_types"] = {kind: {
                            "entered": sum(item["kind"] == kind for item in calls),
                            "http_attempts": sum(item["http"] for item in calls if item["kind"] == kind)}
                            for kind in sorted({item["kind"] for item in calls})}
                        evidence["agent_chat_nodes"] = {node: sum(
                            item["kind"] == "AGENT_CHAT" and item["node"] == node for item in calls)
                            for node in sorted(nodes)}
                    scene_evidence[scene] = evidence
                else:
                    inherited_scene = (db.execute("SELECT * FROM live_budget_inherited_scenes WHERE scene=?", (scene,)).fetchone()
                        if "live_budget_inherited_scenes" in tables else None)
                    previous_evidence = (previous or {}).get("completed_scene_evidence", {}).get(scene)
                    if inherited_scene is None and scene != "L1":
                        # A COMPLETE logging marker alone cannot establish a
                        # pass; later scenes must not jump across this gap.
                        break
                    if (calls or inherited_scene is None or not previous_evidence
                            or scene not in (previous or {}).get("completed_scenes", [])
                            or inherited_scene["source_run_id"] != previous["run_id"]
                            or inherited_scene["source_sha256"] != previous["sha256"]
                            or json.loads(inherited_scene["evidence_json"]) != previous_evidence
                            or not _valid_inherited_scene_evidence(scene, previous_evidence, ancestry)):
                        raise BudgetError("inherited_scene_evidence_missing")
                    scene_evidence[scene] = previous_evidence
                completed_scenes.append(scene)
            return {"run_id": run_id, "sha256": sha256,
                "limits_json": run["limits_json"], "adapter_reserved": reserved, "http_attempts": http,
                "committed_upper_micros": cost,
                "completed_scenes": completed_scenes, "completed_scene_evidence": scene_evidence,
                "money_policy": {key: money[key] for key in ("limit_micros", "qwen_attempt_micros", "embedding_attempt_micros", "policy_sha256")},
                "ancestry": [*ancestry, {"run_id": run_id, "sha256": sha256}]}
    except BudgetError:
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        raise BudgetError("previous_budget_invalid") from None


def _claim_successor(path: Path, summary: dict[str, Any], child_run_id: str) -> None:
    """Atomically claim one child outside the immutable predecessor database.

    A crash may leave a failed-closed claim; it never permits another branch.
    Same-child restarts are idempotent, while different children are refused.
    """
    directory_fd = sidecar_fd = file_fd = None
    claim = {"parent_run_id": summary["run_id"], "parent_sha256": summary["sha256"],
             "child_run_id": child_run_id}
    encoded = json.dumps(claim, sort_keys=True, separators=(",", ":")).encode()
    try:
        directory_fd = os.open(path.parent.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.mkdir(".budget-successors", 0o700, dir_fd=directory_fd)
        except FileExistsError:
            pass
        sidecar_fd = os.open(".budget-successors", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                             dir_fd=directory_fd)
        metadata = os.fstat(sidecar_fd)
        if metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o700:
            raise BudgetError("successor_registry_invalid")
        name = summary["run_id"] + ".json"
        try:
            file_fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                              0o600, dir_fd=sidecar_fd)
        except FileExistsError:
            file_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=sidecar_fd)
            metadata = os.fstat(file_fd)
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
                    or stat.S_IMODE(metadata.st_mode) != 0o600):
                raise BudgetError("successor_claim_invalid")
            data = os.read(file_fd, 1024)
            if json.loads(data) != claim:
                raise BudgetError("successor_already_claimed")
        else:
            with os.fdopen(file_fd, "wb", closefd=False) as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(file_fd)
            os.fsync(sidecar_fd)
    except BudgetError:
        raise
    except (OSError, ValueError, TypeError):
        raise BudgetError("successor_claim_invalid") from None
    finally:
        for descriptor in (file_fd, sidecar_fd, directory_fd):
            if descriptor is not None:
                os.close(descriptor)


def read_s6_eval_parent(path: Path, sha256: str) -> dict[str, Any]:
    """核对固定 C54 账本，保持原 SQLite 只读及原 halt。"""
    if (sha256 != S6_EVAL_PARENT_SHA or path != path.resolve()
            or path.parts[-4:] != ("work", S6_EVAL_PROFILE, S6_EVAL_PARENT_ID, "budget.sqlite")
            or _unsafe_budget_artifact(path)
            or any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal"))):
        raise BudgetError("eval_continuation_parent_path_invalid")
    return read_previous_budget(path, sha256, _c54=True)


class BudgetLedger:
    """短事务原子领取次数和可选最坏费用，跨重启累计；定价及token上界由入口核实。"""

    def __init__(self, path: str | Path, run_id: str,
                 limits: BudgetLimits | Mapping[str, Any] | None = None, *, profile: str = _LEGACY_PROFILE):
        self.path = Path(path)
        self.run_id = _uuid(run_id)
        if not isinstance(profile, str) or (profile != _LEGACY_PROFILE and profile not in _ISOLATED_PROFILES):
            raise BudgetError("invalid_budget_profile")
        self._profile = profile
        isolated = self._isolated = _ISOLATED_PROFILES.get(profile)
        self._scenes = (isolated.scene,) if isolated else _SCENES
        self._schema_version = isolated.schema_version if isolated else 1
        resolved = self.path.resolve()
        if isolated:
            folder = S6_EVAL_PROFILE if isolated.scene == S6_EVAL_SCENE else profile
            expected_suffix = ("work", folder, self.run_id, "budget.sqlite")
            artifacts = (self.path.with_name(self.path.name + suffix) for suffix in ("", "-wal", "-shm", "-journal"))
            if (self.path != resolved or self.path.parts[-4:] != expected_suffix
                    or any(_unsafe_budget_artifact(path) for path in artifacts)):
                raise BudgetError(f"{isolated.error_prefix}_budget_path_invalid")
            if limits is not None and _limits(limits) != isolated.limits:
                raise BudgetError(f"{isolated.error_prefix}_budget_limits_invalid")
            limits = isolated.limits
        elif resolved.parts[-4:-3] == ("work",) and resolved.parts[-3] in _ISOLATED_PROFILES:
            raise BudgetError("budget_profile_mismatch")
        elif limits is not None and _limits(limits).index_calls == 0:
            raise BudgetError("invalid_budget_limits")
        self._lock = threading.RLock()
        self._closed = False
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700 if isolated else 0o777)
        connection = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False, timeout=5)
        connection.row_factory = sqlite3.Row
        self._db = connection
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            # Never add acceptance tables to a workflow, Chroma or business file.
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables and "live_budget_run" not in tables:
                raise BudgetError("budget_file_not_ledger")
            # Reject copied or moved ledgers from the other profile before
            # a writable pragma or schema migration can touch them.
            if "live_budget_run" in tables:
                existing = connection.execute("SELECT schema_version FROM live_budget_run WHERE singleton=1").fetchone()
                if existing and existing["schema_version"] != self._schema_version:
                    code = ("budget_profile_mismatch" if existing["schema_version"] in _BUDGET_SCHEMA_VERSIONS
                            else "budget_schema_unsupported")
                    raise BudgetError(code)
                if existing is None and isolated:
                    raise BudgetError("budget_profile_mismatch")
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=FULL")
            with self._transaction() as db:
                for statement in _SCHEMA:
                    db.execute(statement)
                if self.profile in _EVAL_INHERITANCE:
                    table, *usage = _EVAL_INHERITANCE[self.profile]
                    columns = ", ".join(f"{name} INTEGER NOT NULL CHECK({name}={value})"
                                        for name, value in zip(_EVAL_INHERITANCE_COLUMNS, usage))
                    db.execute(f"CREATE TABLE IF NOT EXISTS {table}("
                               "singleton INTEGER PRIMARY KEY CHECK(singleton=1),"
                               f"lineage_sha256 TEXT NOT NULL, {columns})")
                existing = db.execute("SELECT * FROM live_budget_run WHERE singleton=1").fetchone()
                if existing:
                    if existing["schema_version"] != self._schema_version:
                        raise BudgetError("budget_profile_mismatch")
                    if existing["run_id"] != self.run_id:
                        raise BudgetError("budget_run_mismatch")
                    stored = _limits(json.loads(existing["limits_json"]))
                    if limits is not None and _encoded_limits(_limits(limits)) != existing["limits_json"]:
                        raise BudgetError("budget_configuration_changed")
                    self.limits = stored
                else:
                    self.limits = _limits(limits)
                    db.execute("INSERT INTO live_budget_run VALUES(1,?,?,?,NULL,NULL,?)",
                               (self._schema_version, self.run_id, _encoded_limits(self.limits), _now()))
            self.path.chmod(0o600)
        except BaseException:
            connection.close()
            self._closed = True
            raise

    @property
    def profile(self) -> str:
        return self._profile

    @contextmanager
    def _transaction(self, *, write: bool = True) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if self._closed:
                raise BudgetError("budget_ledger_closed")
            self._db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield self._db
            except BaseException:
                if self._db.in_transaction:
                    self._db.rollback()
                raise
            else:
                if self._db.in_transaction:
                    self._db.commit()

    @staticmethod
    def _count(db, query: str, parameters=()) -> int:
        return int(db.execute(query, parameters).fetchone()[0])

    def _run(self, db):
        return db.execute("SELECT * FROM live_budget_run WHERE singleton=1").fetchone()

    def _deny(self, db, code: str, *, halt: bool = False, scene=None, segment=None, kind=None):
        db.execute("INSERT INTO live_budget_denials(code,scene,segment,kind,created_at) VALUES(?,?,?,?,?)",
                   (code, scene, segment, kind, _now()))
        if halt:
            db.execute("UPDATE live_budget_run SET halt_code=COALESCE(halt_code,?) WHERE singleton=1", (code,))
        # Refusal evidence and a stop flag must survive the exception. No network
        # operation is inside this transaction; callers may dispatch only later.
        db.commit()
        raise BudgetError(code)

    def _running(self, db):
        row = self._run(db)
        if row["halt_code"]:
            self._deny(db, "run_halted")
        return row

    def _segment(self, db, segment: str):
        row = db.execute("SELECT sealed FROM live_budget_segments WHERE segment=?", (segment,)).fetchone()
        if row is None:
            self._deny(db, "unknown_process_segment", segment=segment)
        if row["sealed"]:
            self._deny(db, "process_segment_sealed", segment=segment)

    def _open_scene(self, db):
        run = self._running(db)
        self._require_eval_inheritance(db)
        scene = run["current_scene"]
        if scene not in self._scenes or not db.execute(
                "SELECT 1 FROM live_budget_scenes WHERE scene=? AND state='OPEN'", (scene,)).fetchone():
            self._deny(db, "scene_not_open", scene=scene)
        return scene

    def configure_money(self, *, limit_micros: int, qwen_attempt_micros: int,
                        embedding_attempt_micros: int, policy_sha256: str) -> None:
        """首次出站前冻结整数微元策略；旧的未定价HTTP不能追补为零成本。"""
        amounts = (limit_micros, qwen_attempt_micros, embedding_attempt_micros)
        if (any(type(value) is not int or not 0 < value <= _SQLITE_INT_MAX for value in amounts)
                or not isinstance(policy_sha256, str) or not _SHA256.fullmatch(policy_sha256)):
            raise BudgetError("invalid_money_configuration")
        if self._isolated and limit_micros != self._isolated.money_limit_micros:
            raise BudgetError(f"{self._isolated.error_prefix}_money_limit_invalid")
        with self._transaction() as db:
            existing = db.execute("SELECT * FROM live_budget_money WHERE singleton=1").fetchone()
            if existing:
                if tuple(existing[key] for key in ("limit_micros", "qwen_attempt_micros",
                        "embedding_attempt_micros", "policy_sha256")) != (*amounts, policy_sha256):
                    self._deny(db, "money_configuration_changed", halt=True)
                return
            if self._count(db, "SELECT COUNT(*) FROM live_budget_attempts"):
                self._deny(db, "money_configuration_after_dispatch", halt=True)
            db.execute("INSERT INTO live_budget_money VALUES(1,?,?,?,?,?)",
                       (*amounts, policy_sha256, _now()))

    def bind_c73_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int) -> None:
        """保持原 C73 账本与继承接口。"""
        self._bind_eval_inheritance(S6_EVAL_C73_PROFILE, digest, (qwen_http, query_http, settled_micros))

    def bind_s06b_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int) -> None:
        """只接受复算后的三个旧批累计用量，不把旧调用写进新账本。"""
        self._bind_eval_inheritance(S6_EVAL_S06B_PROFILE, digest, (qwen_http, query_http, settled_micros))

    def bind_c77_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int) -> None:
        """绑定四批已结算用量，在 C77 独立账本内执行剩余额度。"""
        self._bind_eval_inheritance(S6_EVAL_C77_PROFILE, digest, (qwen_http, query_http, settled_micros))

    def bind_c77_resume_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int) -> None:
        """绑定已停止的 C77 首段以及此前四批的累计用量。"""
        self._bind_eval_inheritance(S6_EVAL_C77_RESUME_PROFILE, digest, (qwen_http, query_http, settled_micros))

    def bind_c78_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int) -> None:
        """绑定封存 C77 两段及更早的已结清评测用量。"""
        self._bind_eval_inheritance(S6_EVAL_C78_PROFILE, digest, (qwen_http, query_http, settled_micros))

    def bind_c79_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int) -> None:
        """扣除 C78 停测前已结清的用量，旧账本保持只读。"""
        self._bind_eval_inheritance(S6_EVAL_C79_PROFILE, digest, (qwen_http, query_http, settled_micros))

    def bind_c80_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int,
                             unsettled_reserved_micros: int) -> None:
        """绑定历史次数和两类费用，新额度全额扣除未知请求的预留。"""
        self._bind_eval_inheritance(S6_EVAL_C80_PROFILE, digest,
                                    (qwen_http, query_http, settled_micros, unsettled_reserved_micros))

    def bind_c81_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int,
                             unsettled_reserved_micros: int) -> None:
        """扣除 C80 已结清的费用和更早的未知请求预留。"""
        self._bind_eval_inheritance(S6_EVAL_C81_PROFILE, digest,
                                    (qwen_http, query_http, settled_micros, unsettled_reserved_micros))

    def bind_c82_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int,
                             unsettled_reserved_micros: int) -> None:
        """在独立账本中绑定累计已结清费用和历史未知请求预留。"""
        self._bind_eval_inheritance(S6_EVAL_C82_PROFILE, digest,
                                    (qwen_http, query_http, settled_micros, unsettled_reserved_micros))

    def bind_c83_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int,
                             unsettled_reserved_micros: int) -> None:
        """在新账本中同时扣除 C79 和 C82 未知用量预留。"""
        self._bind_eval_inheritance(S6_EVAL_C83_PROFILE, digest,
                                    (qwen_http, query_http, settled_micros, unsettled_reserved_micros))

    def bind_c84_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int,
                             unsettled_reserved_micros: int) -> None:
        """扣除 C83 全部已结清用量并保留既有未知用量预留。"""
        self._bind_eval_inheritance(S6_EVAL_C84_PROFILE, digest,
                                    (qwen_http, query_http, settled_micros, unsettled_reserved_micros))

    def bind_c85_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int,
                             unsettled_reserved_micros: int) -> None:
        """扣除 C84 的未知请求预留及此前全部已用额度。"""
        self._bind_eval_inheritance(S6_EVAL_C85_PROFILE, digest,
                                    (qwen_http, query_http, settled_micros, unsettled_reserved_micros))

    def bind_c86_inheritance(self, digest: str, *, qwen_http: int, query_http: int, settled_micros: int,
                             unsettled_reserved_micros: int) -> None:
        """保留 C85 八条已结算请求及此前所有未知用量预留。"""
        self._bind_eval_inheritance(S6_EVAL_C86_PROFILE, digest,
                                    (qwen_http, query_http, settled_micros, unsettled_reserved_micros))

    def _bind_eval_inheritance(self, profile, digest, usage):
        table, *expected = _EVAL_INHERITANCE[profile]
        prefix = _ISOLATED_PROFILES[profile].error_prefix
        if (self.profile != profile or not isinstance(digest, str) or not _SHA256.fullmatch(digest)
                or usage != tuple(expected)):
            raise BudgetError(f"{prefix}_inheritance_invalid")
        values = (digest, *usage)
        with self._transaction() as db:
            self._running(db)
            saved = self._eval_inheritance(db)
            if saved:
                if tuple(saved) != values:
                    self._deny(db, f"{prefix}_inheritance_changed", halt=True)
                return
            if db.execute("SELECT 1 FROM live_budget_scenes").fetchone():
                self._deny(db, f"{prefix}_inheritance_late", halt=True)
            placeholders = ",".join("?" for _ in values)
            db.execute(f"INSERT INTO {table} VALUES(1,{placeholders})", values)

    def _eval_inheritance(self, db):
        table, *usage = _EVAL_INHERITANCE[self.profile]
        columns = ",".join(_EVAL_INHERITANCE_COLUMNS[:len(usage)])
        return db.execute(f"SELECT lineage_sha256,{columns} "
                          f"FROM {table} WHERE singleton=1").fetchone()

    def _require_eval_inheritance(self, db):
        if self.profile in _EVAL_INHERITANCE and not self._eval_inheritance(db):
            self._deny(db, f"{self._isolated.error_prefix}_inheritance_required", halt=True)

    def c73_inheritance_digest(self) -> str | None:
        return self.eval_inheritance_digest(S6_EVAL_C73_PROFILE)

    def eval_inheritance_digest(self, profile: str) -> str | None:
        """返回指定评测版本的持久继承摘要，不读取其它版本的表。"""
        if self.profile != profile or profile not in _EVAL_INHERITANCE:
            return None
        with self._transaction(write=False) as db:
            row = self._eval_inheritance(db)
            return row["lineage_sha256"] if row else None

    def _carry(self, db) -> dict[str, Any] | None:
        row = db.execute("SELECT summary_json FROM live_budget_carry WHERE singleton=1").fetchone()
        return json.loads(row[0]) if row else None

    def carry_forward(self, path: str | Path, sha256: str) -> None:
        """Freeze predecessor totals before this run dispatches; never clears its halt."""
        continuation = self.profile == S6_EVAL_CONTINUATION_PROFILE
        if self._isolated and not continuation:
            raise BudgetError(f"{self._isolated.error_prefix}_budget_carry_forbidden")
        if Path(path).resolve() == self.path.resolve():
            raise BudgetError("previous_budget_is_current")
        if continuation and Path(path).parent.parent != self.path.parent.parent:
            raise BudgetError("eval_continuation_parent_path_invalid")
        summary = read_s6_eval_parent(Path(path), sha256) if continuation else read_previous_budget(path, sha256)
        encoded = json.dumps(summary, sort_keys=True, separators=(",", ":"))
        with self._transaction() as db:
            existing = self._carry(db)
            if existing is not None:
                comparable = dict(summary)
                for field in ("completed_scenes", "completed_scene_evidence"):
                    if field not in existing:
                        comparable.pop(field, None)
                if existing != comparable:
                    self._deny(db, "previous_budget_changed", halt=True)
                try:
                    _claim_successor(Path(path), summary, self.run_id)
                except BudgetError as error:
                    self._deny(db, error.code, halt=True)
                return
            if self._count(db, "SELECT COUNT(*) FROM live_budget_invocations"):
                self._deny(db, "carry_after_dispatch", halt=True)
            policy = self._money_snapshot(db)
            if (not _compatible_previous_limits(summary["limits_json"], self.limits) or policy is None
                    or any(summary["money_policy"][key] != policy[key] for key in summary["money_policy"])):
                self._deny(db, "previous_budget_policy_mismatch", halt=True)
            if self.run_id in {item["run_id"] for item in summary["ancestry"]}:
                self._deny(db, "previous_budget_cycle", halt=True)
            try:
                _claim_successor(Path(path), summary, self.run_id)
            except BudgetError as error:
                self._deny(db, error.code, halt=True)
            db.execute("INSERT INTO live_budget_carry VALUES(1,?,?)", (encoded, _now()))
            if summary.get("completed_scenes"):
                if self._count(db, "SELECT COUNT(*) FROM live_budget_scenes"):
                    self._deny(db, "inherited_scene_after_start", halt=True)
                for scene in summary["completed_scenes"]:
                    db.execute("INSERT INTO live_budget_scenes VALUES(?,'COMPLETE',?,?)", (scene, _now(), _now()))
                    db.execute("INSERT INTO live_budget_inherited_scenes VALUES(?,?,?,?,?)",
                        (scene, summary["run_id"], summary["sha256"],
                         json.dumps(summary["completed_scene_evidence"][scene], sort_keys=True, separators=(",", ":")), _now()))

    def _money_snapshot(self, db) -> dict[str, Any] | None:
        policy = db.execute("SELECT * FROM live_budget_money WHERE singleton=1").fetchone()
        if policy is None:
            return None
        totals = db.execute("SELECT COALESCE(SUM(cost_micros),0) AS settled,"
            "COALESCE(SUM(CASE WHEN cost_micros IS NULL THEN reserved_micros ELSE 0 END),0) AS unsettled "
            "FROM live_budget_attempt_costs").fetchone()
        carry = self._carry(db)
        carried_cost = carry["committed_upper_micros"] if carry else 0
        committed = carried_cost + totals["settled"] + totals["unsettled"]
        return {"limit_micros": policy["limit_micros"],
                "qwen_attempt_micros": policy["qwen_attempt_micros"],
                "embedding_attempt_micros": policy["embedding_attempt_micros"],
                "policy_sha256": policy["policy_sha256"],
                "committed_upper_micros": committed, "settled_micros": carried_cost + totals["settled"],
                "local_settled_micros": totals["settled"], "carried_micros": carried_cost,
                "unsettled_reserved_micros": totals["unsettled"],
                "remaining_micros": policy["limit_micros"] - committed}

    @staticmethod
    def _http_receipt(db, attempt_id: str) -> dict[str, Any] | None:
        row = db.execute("SELECT a.attempt_id,a.invocation_id,i.call_id,i.kind,i.scene,i.segment,i.turn_id,"
            "i.node,a.number AS attempt,a.created_at,c.reserved_micros,c.cost_micros,c.input_tokens,"
            "c.output_tokens,c.settled_at FROM live_budget_attempts a "
            "JOIN live_budget_invocations i ON i.invocation_id=a.invocation_id "
            "LEFT JOIN live_budget_attempt_costs c ON c.attempt_id=a.attempt_id WHERE a.attempt_id=?",
            (attempt_id,)).fetchone()
        return dict(row) if row is not None else None

    def new_segment(self) -> str:
        """登记新进程段；旧段额度及未完成派发记录原样保留。"""
        segment = str(uuid.uuid4())
        with self._transaction() as db:
            self._running(db)
            if db.execute("SELECT 1 FROM live_budget_segments s WHERE s.sealed=0 AND EXISTS(SELECT 1 FROM live_budget_invocations i WHERE i.segment=s.segment AND i.entered_at IS NOT NULL)").fetchone():
                self._deny(db, "previous_segment_unsealed")
            db.execute("INSERT INTO live_budget_segments VALUES(?,?,0,NULL)", (segment, _now()))
        return segment

    def seal_segment(self, segment: str) -> None:
        """外部日志证据已保存后封存本地段；该标记本身不证明数据库已对账。"""
        segment = _uuid(segment)
        with self._transaction() as db:
            row = db.execute("SELECT sealed FROM live_budget_segments WHERE segment=?", (segment,)).fetchone()
            if row is None:
                self._deny(db, "unknown_process_segment", segment=segment)
            if row["sealed"]:
                return
            if db.execute("SELECT 1 FROM live_budget_invocations WHERE segment=? AND state='ENTERED'", (segment,)).fetchone():
                self._deny(db, "process_segment_has_active_calls", segment=segment)
            db.execute("UPDATE live_budget_segments SET sealed=1,sealed_at=? WHERE segment=?", (_now(), segment))

    def begin_scene(self, scene: str, segment: str) -> None:
        if scene not in self._scenes:
            raise BudgetError("invalid_budget_scene")
        segment = _uuid(segment)
        with self._transaction() as db:
            self._running(db)
            self._require_eval_inheritance(db)
            self._segment(db, segment)
            existing = db.execute("SELECT state FROM live_budget_scenes WHERE scene=?", (scene,)).fetchone()
            if existing:
                if existing["state"] == "COMPLETE":
                    self._deny(db, "scene_already_complete", scene=scene, segment=segment)
                # A restart continues the same open scene, never a new allowance.
                return
            ordinal = self._scenes.index(scene)
            completed = self._count(db, "SELECT COUNT(*) FROM live_budget_scenes WHERE state='COMPLETE'")
            if completed != ordinal or db.execute("SELECT 1 FROM live_budget_scenes WHERE state='OPEN'").fetchone():
                self._deny(db, "scene_order_conflict", scene=scene, segment=segment)
            db.execute("INSERT INTO live_budget_scenes VALUES(?,'OPEN',?,NULL)", (scene, _now()))
            db.execute("UPDATE live_budget_run SET current_scene=? WHERE singleton=1", (scene,))

    def reserve_adapter(self, kind: str, *, segment: str, turn_id: str, node: str | None = None) -> dict[str, Any]:
        """适配器进入前提交预约；预约未使用也不退额，且不伪造调用日志。"""
        if kind not in _KINDS:
            raise BudgetError("invalid_adapter_kind")
        segment, turn_id = _uuid(segment), _uuid(turn_id)
        if node is not None:
            node = _code(node)
        with self._transaction() as db:
            scene = self._open_scene(db)
            self._segment(db, segment)
            if not self._isolated and (
                    (kind == "INDEX_EMBEDDING" and scene not in ("L2", "L5"))
                    or (kind == "QUERY_EMBEDDING" and scene not in ("L2", "L4", "L5", "L6"))):
                self._deny(db, "unexpected_scene_call", halt=True, scene=scene, segment=segment, kind=kind)
            carry = self._carry(db)
            if self._isolated and self._isolated.scene == S6_EVAL_SCENE:
                money_limit = db.execute("SELECT limit_micros FROM live_budget_money WHERE singleton=1").fetchone()
                if (money_limit is None or money_limit[0] != self._isolated.money_limit_micros
                        or (carry is not None) != (self.profile == S6_EVAL_CONTINUATION_PROFILE)):
                    self._deny(db, "eval_money_policy_required", halt=True, scene=scene, segment=segment, kind=kind)
            if kind in _QWEN:
                reserved = self._count(db, "SELECT COUNT(*) FROM live_budget_invocations WHERE kind IN ('AGENT_CHAT','EVIDENCE_CHECK')")
                reserved += sum(carry["adapter_reserved"][k] for k in _QWEN) if carry else 0
                if reserved >= self.limits.qwen_calls:
                    self._deny(db, "adapter_budget_exhausted", halt=True, scene=scene, segment=segment, kind=kind)
                used = self._count(db, "SELECT COUNT(*) FROM live_budget_invocations WHERE scene=? AND kind IN ('AGENT_CHAT','EVIDENCE_CHECK')", (scene,))
                if used >= self.limits.scene_qwen[self._scenes.index(scene)]:
                    self._deny(db, "scene_budget_exhausted", halt=True, scene=scene, segment=segment, kind=kind)
            else:
                cap = self.limits.index_calls if kind == "INDEX_EMBEDDING" else self.limits.query_calls
                if self._count(db, "SELECT COUNT(*) FROM live_budget_invocations WHERE kind=?", (kind,)) + (carry["adapter_reserved"][kind] if carry else 0) >= cap:
                    self._deny(db, "adapter_budget_exhausted", halt=True, scene=scene, segment=segment, kind=kind)
            invocation_id, call_id = str(uuid.uuid4()), str(uuid.uuid4())
            db.execute("INSERT INTO live_budget_invocations VALUES(?,?,?,?,?,?,?,'RESERVED',?,NULL,NULL,NULL)",
                       (invocation_id, call_id, kind, scene, segment, turn_id, node, _now()))
            return self._receipt(db, invocation_id)

    def _receipt(self, db, invocation_id: str) -> dict[str, Any]:
        row = db.execute("SELECT i.*,COUNT(a.attempt_id) AS http_attempts FROM live_budget_invocations i LEFT JOIN live_budget_attempts a ON i.invocation_id=a.invocation_id WHERE i.invocation_id=? GROUP BY i.invocation_id", (invocation_id,)).fetchone()
        if row is None:
            raise BudgetError("unknown_budget_invocation")
        return {**dict(row), "entered": row["entered_at"] is not None,
                "finished": row["finished_at"] is not None}

    def enter_adapter(self, invocation_id: str) -> dict[str, Any]:
        """单次标记真实适配器即将进入，仍不代表已有供应商HTTP请求。"""
        invocation_id = _uuid(invocation_id)
        with self._transaction() as db:
            scene = self._open_scene(db)
            receipt = self._receipt(db, invocation_id)
            self._segment(db, receipt["segment"])
            if receipt["scene"] != scene or receipt["state"] != "RESERVED":
                self._deny(db, "adapter_entry_conflict", scene=scene, segment=receipt["segment"], kind=receipt["kind"])
            db.execute("UPDATE live_budget_invocations SET state='ENTERED',entered_at=? WHERE invocation_id=?", (_now(), invocation_id))
            return self._receipt(db, invocation_id)

    def reserve_http(self, invocation_id: str) -> dict[str, Any]:
        """同一事务领取次数及可选最坏费用；SDK重试也必须独立预留后才出站。"""
        invocation_id = _uuid(invocation_id)
        with self._transaction() as db:
            scene = self._open_scene(db)
            receipt = self._receipt(db, invocation_id)
            self._segment(db, receipt["segment"])
            kind = receipt["kind"]
            if receipt["scene"] != scene or receipt["state"] != "ENTERED":
                self._deny(db, "http_without_active_adapter", scene=scene, segment=receipt["segment"], kind=kind)
            cap = self.limits.qwen_attempts_per_call if kind in _QWEN else self.limits.embedding_attempts_per_call
            if receipt["http_attempts"] >= cap:
                self._deny(db, "invocation_http_exhausted", halt=True, scene=scene, segment=receipt["segment"], kind=kind)
            carry = self._carry(db)
            total = self._count(db, "SELECT COUNT(*) FROM live_budget_attempts")
            total += sum(carry["http_attempts"].values()) if carry else 0
            if total >= self.limits.total_http_attempts:
                self._deny(db, "http_budget_exhausted", halt=True, scene=scene, segment=receipt["segment"], kind=kind)
            if kind in _QWEN:
                qwen_total = self._count(db, "SELECT COUNT(*) FROM live_budget_attempts a JOIN live_budget_invocations i ON a.invocation_id=i.invocation_id WHERE i.kind IN ('AGENT_CHAT','EVIDENCE_CHECK')")
                qwen_total += sum(carry["http_attempts"][k] for k in _QWEN) if carry else 0
                if qwen_total >= self.limits.qwen_http_attempts:
                    self._deny(db, "qwen_http_budget_exhausted", halt=True, scene=scene, segment=receipt["segment"], kind=kind)
            money = self._money_snapshot(db)
            if self._isolated and (
                    money is None or money["limit_micros"] != self._isolated.money_limit_micros
                    or (carry is not None) != (self.profile == S6_EVAL_CONTINUATION_PROFILE)):
                self._deny(db, f"{self._isolated.error_prefix}_money_policy_required", halt=True, scene=scene,
                           segment=receipt["segment"], kind=kind)
            reserved_micros = None
            if money is not None:
                reserved_micros = money["qwen_attempt_micros" if kind in _QWEN else "embedding_attempt_micros"]
                if reserved_micros > money["remaining_micros"]:
                    self._deny(db, MONEY_BUDGET_EXHAUSTED, halt=True, scene=scene, segment=receipt["segment"], kind=kind)
            attempt_id = str(uuid.uuid4())
            number = receipt["http_attempts"] + 1
            db.execute("INSERT INTO live_budget_attempts VALUES(?,?,?,?)", (attempt_id, invocation_id, number, _now()))
            if reserved_micros is not None:
                db.execute("INSERT INTO live_budget_attempt_costs VALUES(?,?,NULL,NULL,NULL,NULL)",
                           (attempt_id, reserved_micros))
            return self._http_receipt(db, attempt_id)

    def settle_http(self, attempt_id: str, cost_micros: int, *, input_tokens: int,
                    output_tokens: int) -> dict[str, Any]:
        """仅用核验后的计量替换该尝试的预留；未知结果不调用，冲突保留原值并停派发。"""
        attempt_id = _uuid(attempt_id)
        with self._transaction() as db:
            receipt = self._http_receipt(db, attempt_id)
            if receipt is None:
                self._deny(db, "unknown_http_attempt", halt=True)
            if receipt["reserved_micros"] is None:
                self._deny(db, "money_settlement_without_reservation", halt=True)
            amounts = (cost_micros, input_tokens, output_tokens)
            if (any(type(value) is not int or not 0 <= value <= _SQLITE_INT_MAX for value in amounts)
                    or cost_micros > receipt["reserved_micros"]):
                self._deny(db, "invalid_money_settlement", halt=True)
            if receipt["settled_at"] is not None:
                if tuple(receipt[key] for key in ("cost_micros", "input_tokens", "output_tokens")) != amounts:
                    self._deny(db, "money_settlement_conflict", halt=True)
                return receipt
            # Completion/cleanup must remain possible after a durable stop; no
            # new request is dispatched from this method or its transaction.
            db.execute("UPDATE live_budget_attempt_costs SET cost_micros=?,input_tokens=?,output_tokens=?,"
                       "settled_at=? WHERE attempt_id=?", (*amounts, _now(), attempt_id))
            return self._http_receipt(db, attempt_id)

    def finish_adapter(self, invocation_id: str, error_code: str | None = None) -> dict[str, Any]:
        """终结本地适配器片段，包括失败/未派发；保留已领额度及entered事实。"""
        invocation_id = _uuid(invocation_id)
        if error_code is not None:
            error_code = _code(error_code)
        with self._transaction() as db:
            receipt = self._receipt(db, invocation_id)
            if receipt["finished"]:
                if receipt["error_code"] != error_code:
                    raise BudgetError("adapter_completion_conflict")
                return receipt
            self._segment(db, receipt["segment"])
            db.execute("UPDATE live_budget_invocations SET state='FINISHED',finished_at=?,error_code=? WHERE invocation_id=?", (_now(), error_code, invocation_id))
            return self._receipt(db, invocation_id)

    def complete_scene(self, scene: str) -> None:
        """仅供外部证据对账通过后调用；在途适配器存在时禁止切换。"""
        if scene not in self._scenes:
            raise BudgetError("invalid_budget_scene")
        with self._transaction() as db:
            if self._open_scene(db) != scene:
                self._deny(db, "scene_order_conflict", scene=scene)
            if db.execute("SELECT 1 FROM live_budget_invocations WHERE scene=? AND state='ENTERED'", (scene,)).fetchone():
                self._deny(db, "scene_has_active_calls", scene=scene)
            db.execute("UPDATE live_budget_scenes SET state='COMPLETE',completed_at=? WHERE scene=?", (_now(), scene))

    def phase_turn(self, operation_id: str, *, segment: str, faq_id: str, revision: int,
                   content_hash: str) -> str:
        """同进程段、同索引目标重试复用UUID，新进程段追加独立日志关联。"""
        if (not isinstance(operation_id, str) or not _SHA256.fullmatch(operation_id)
                or not isinstance(content_hash, str) or not _SHA256.fullmatch(content_hash)
                or not isinstance(faq_id, str) or not _FAQ_ID.fullmatch(faq_id)
                or type(revision) is not int or revision <= 0):
            raise BudgetError("invalid_phase_metadata")
        segment = _uuid(segment)
        with self._transaction() as db:
            scene = self._open_scene(db)
            self._segment(db, segment)
            existing = db.execute("SELECT * FROM live_budget_phases WHERE segment=? AND operation_id=?", (segment, operation_id)).fetchone()
            if existing:
                if any(existing[key] != value for key, value in (("faq_id", faq_id), ("revision", revision), ("content_hash", content_hash), ("scene", scene))):
                    self._deny(db, "phase_identity_conflict", halt=True, scene=scene, segment=segment)
                return existing["turn_id"]
            if db.execute("SELECT 1 FROM live_budget_phases WHERE (content_hash=? AND faq_id!=?) OR (faq_id=? AND content_hash!=?)",
                          (content_hash, faq_id, faq_id, content_hash)).fetchone():
                self._deny(db, "phase_source_binding_conflict", halt=True, scene=scene, segment=segment)
            turn = str(uuid.uuid4())
            db.execute("INSERT INTO live_budget_phases VALUES(?,?,?,?,?,?,?,?)", (segment, operation_id, faq_id, revision, content_hash, turn, scene, _now()))
            return turn

    def phase_records(self, segment: str | None = None) -> list[dict[str, Any]]:
        if segment is not None:
            segment = _uuid(segment)
        with self._transaction(write=False) as db:
            where, args = (" WHERE segment=?", (segment,)) if segment else ("", ())
            return [dict(row) for row in db.execute("SELECT * FROM live_budget_phases" + where + " ORDER BY created_at,turn_id", args)]

    def halt(self, code: str) -> None:
        """持久阻止新派发，原先在途调用仍可完成及导出证据。"""
        code = _code(code)
        with self._transaction() as db:
            db.execute("UPDATE live_budget_run SET halt_code=COALESCE(halt_code,?) WHERE singleton=1", (code,))

    def records(self, segment: str | None = None) -> list[dict[str, Any]]:
        if segment is not None:
            segment = _uuid(segment)
        with self._transaction(write=False) as db:
            where, args = (" WHERE segment=?", (segment,)) if segment else ("", ())
            ids = [row[0] for row in db.execute("SELECT invocation_id FROM live_budget_invocations" + where + " ORDER BY reserved_at,invocation_id", args)]
            return [self._receipt(db, item) for item in ids]

    def http_records(self, segment: str | None = None) -> list[dict[str, Any]]:
        """导出安全尝试标识及可选金额/计量；未知费用为NULL，不含正文或凭据。"""
        if segment is not None:
            segment = _uuid(segment)
        with self._transaction(write=False) as db:
            where, args = (" WHERE i.segment=?", (segment,)) if segment else ("", ())
            return [dict(row) for row in db.execute(
                "SELECT a.attempt_id,a.invocation_id,i.call_id,i.kind,i.scene,i.segment,i.turn_id,"
                "i.node,a.number AS attempt,a.created_at,c.reserved_micros,c.cost_micros,c.input_tokens,"
                "c.output_tokens,c.settled_at FROM live_budget_attempts a "
                "JOIN live_budget_invocations i ON i.invocation_id=a.invocation_id "
                "LEFT JOIN live_budget_attempt_costs c ON c.attempt_id=a.attempt_id" + where
                + " ORDER BY a.created_at,a.attempt_id", args)]

    def reserve_logistics_fault(self, segment: str) -> bool:
        """L7精确物流读请求的本地503最多注入两次，跨重启累计且不占供应商预算。"""
        if self._isolated:
            return False
        segment = _uuid(segment)
        with self._transaction() as db:
            run = self._run(db)
            if run["halt_code"] or run["current_scene"] != "L7":
                return False
            if not db.execute("SELECT 1 FROM live_budget_scenes WHERE scene='L7' AND state='OPEN'").fetchone():
                return False
            self._segment(db, segment)
            if self._count(db, "SELECT COUNT(*) FROM live_budget_faults") >= 2:
                return False
            db.execute("INSERT INTO live_budget_faults(segment,scene,code,created_at) VALUES(?,'L7','LOGISTICS_LOCAL_503',?)",
                       (segment, _now()))
            return True

    def fault_records(self, segment: str | None = None) -> list[dict[str, Any]]:
        """导出本地预设故障的安全计数依据，不保存物流请求正文或URL。"""
        if segment is not None:
            segment = _uuid(segment)
        with self._transaction(write=False) as db:
            where, args = (" WHERE segment=?", (segment,)) if segment else ("", ())
            return [dict(row) for row in db.execute("SELECT * FROM live_budget_faults" + where + " ORDER BY id", args)]

    def snapshot(self) -> dict[str, Any]:
        with self._transaction(write=False) as db:
            run = self._run(db)
            records = [self._receipt(db, row[0]) for row in db.execute("SELECT invocation_id FROM live_budget_invocations ORDER BY reserved_at,invocation_id")]
            reserved = {kind: sum(item["kind"] == kind for item in records) for kind in _KINDS}
            entered = {kind: sum(item["kind"] == kind and item["entered"] for item in records) for kind in _KINDS}
            http = {kind: sum(item["http_attempts"] for item in records if item["kind"] == kind) for kind in _KINDS}
            carry = self._carry(db)
            cumulative_reserved = {k: reserved[k] + (carry["adapter_reserved"][k] if carry else 0) for k in _KINDS}
            cumulative_http = {k: http[k] + (carry["http_attempts"][k] if carry else 0) for k in _KINDS}
            qwen_reserved = sum(cumulative_reserved[kind] for kind in _QWEN)
            total_http, qwen_http = sum(cumulative_http.values()), sum(cumulative_http[kind] for kind in _QWEN)
            return {"run_id": self.run_id, "schema_version": run["schema_version"], "limits": asdict(self.limits),
                    "money": self._money_snapshot(db), "carry_in": carry,
                    "inherited_scenes": [{"scene": row["scene"], "source_run_id": row["source_run_id"],
                        "source_sha256": row["source_sha256"], "evidence": json.loads(row["evidence_json"]),
                        "inherited": True} for row in db.execute("SELECT * FROM live_budget_inherited_scenes ORDER BY scene")],
                    "cumulative_adapter_reserved": cumulative_reserved, "cumulative_http_attempts": cumulative_http,
                    "cumulative_total_http_attempts": total_http,
                    "halted": run["halt_code"] is not None, "halt_code": run["halt_code"],
                    "current_scene": run["current_scene"],
                    "adapter_reserved": reserved, "adapter_entered": entered,
                    "reservation_only": {kind: reserved[kind] - entered[kind] for kind in _KINDS},
                    "http_attempts": http, "total_http_attempts": sum(http.values()),
                    "local_faults": [dict(row) for row in db.execute("SELECT * FROM live_budget_faults ORDER BY id")],
                    "remaining": {"qwen_calls": self.limits.qwen_calls - qwen_reserved,
                                  "index_calls": self.limits.index_calls - cumulative_reserved["INDEX_EMBEDDING"],
                                  "query_calls": self.limits.query_calls - cumulative_reserved["QUERY_EMBEDDING"],
                                  "qwen_http_attempts": self.limits.qwen_http_attempts - qwen_http,
                                  "total_http_attempts": self.limits.total_http_attempts - total_http},
                    "scenes": [dict(row) for row in db.execute("SELECT * FROM live_budget_scenes ORDER BY scene")],
                    "segments": [{**dict(row), "sealed": bool(row["sealed"])} for row in db.execute("SELECT * FROM live_budget_segments ORDER BY created_at")],
                    "denials": [dict(row) for row in db.execute("SELECT * FROM live_budget_denials ORDER BY id")]}

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._db.close()
                self._closed = True


_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS live_budget_inherited_scenes(scene TEXT PRIMARY KEY REFERENCES live_budget_scenes(scene),source_run_id TEXT NOT NULL,source_sha256 TEXT NOT NULL,evidence_json TEXT NOT NULL,created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS live_budget_carry(singleton INTEGER PRIMARY KEY CHECK(singleton=1),summary_json TEXT NOT NULL,created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS live_budget_run(singleton INTEGER PRIMARY KEY CHECK(singleton=1),schema_version INTEGER NOT NULL,run_id TEXT NOT NULL,limits_json TEXT NOT NULL,halt_code TEXT,current_scene TEXT,created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS live_budget_segments(segment TEXT PRIMARY KEY,created_at TEXT NOT NULL,sealed INTEGER NOT NULL CHECK(sealed IN (0,1)),sealed_at TEXT)",
    "CREATE TABLE IF NOT EXISTS live_budget_scenes(scene TEXT PRIMARY KEY,state TEXT NOT NULL CHECK(state IN ('OPEN','COMPLETE')),opened_at TEXT NOT NULL,completed_at TEXT)",
    "CREATE TABLE IF NOT EXISTS live_budget_invocations(invocation_id TEXT PRIMARY KEY,call_id TEXT UNIQUE NOT NULL,kind TEXT NOT NULL,scene TEXT NOT NULL REFERENCES live_budget_scenes(scene),segment TEXT NOT NULL REFERENCES live_budget_segments(segment),turn_id TEXT NOT NULL,node TEXT,state TEXT NOT NULL CHECK(state IN ('RESERVED','ENTERED','FINISHED')),reserved_at TEXT NOT NULL,entered_at TEXT,finished_at TEXT,error_code TEXT)",
    "CREATE TABLE IF NOT EXISTS live_budget_attempts(attempt_id TEXT PRIMARY KEY,invocation_id TEXT NOT NULL REFERENCES live_budget_invocations(invocation_id),number INTEGER NOT NULL,created_at TEXT NOT NULL,UNIQUE(invocation_id,number))",
    "CREATE TABLE IF NOT EXISTS live_budget_denials(id INTEGER PRIMARY KEY AUTOINCREMENT,code TEXT NOT NULL,scene TEXT,segment TEXT,kind TEXT,created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS live_budget_phases(segment TEXT NOT NULL REFERENCES live_budget_segments(segment),operation_id TEXT NOT NULL,faq_id TEXT NOT NULL,revision INTEGER NOT NULL,content_hash TEXT NOT NULL,turn_id TEXT NOT NULL UNIQUE,scene TEXT NOT NULL REFERENCES live_budget_scenes(scene),created_at TEXT NOT NULL,PRIMARY KEY(segment,operation_id))",
    "CREATE TABLE IF NOT EXISTS live_budget_faults(id INTEGER PRIMARY KEY AUTOINCREMENT,segment TEXT NOT NULL REFERENCES live_budget_segments(segment),scene TEXT NOT NULL CHECK(scene='L7'),code TEXT NOT NULL CHECK(code='LOGISTICS_LOCAL_503'),created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS live_budget_money(singleton INTEGER PRIMARY KEY CHECK(singleton=1) REFERENCES live_budget_run(singleton),limit_micros INTEGER NOT NULL CHECK(limit_micros>0),qwen_attempt_micros INTEGER NOT NULL CHECK(qwen_attempt_micros>0),embedding_attempt_micros INTEGER NOT NULL CHECK(embedding_attempt_micros>0),policy_sha256 TEXT NOT NULL,created_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS live_budget_attempt_costs(attempt_id TEXT PRIMARY KEY REFERENCES live_budget_attempts(attempt_id),reserved_micros INTEGER NOT NULL CHECK(reserved_micros>0),cost_micros INTEGER CHECK(cost_micros>=0 AND cost_micros<=reserved_micros),input_tokens INTEGER CHECK(input_tokens>=0),output_tokens INTEGER CHECK(output_tokens>=0),settled_at TEXT,CHECK((cost_micros IS NULL AND input_tokens IS NULL AND output_tokens IS NULL AND settled_at IS NULL) OR (cost_micros IS NOT NULL AND input_tokens IS NOT NULL AND output_tokens IS NOT NULL AND settled_at IS NOT NULL)))",
)
