"""Explicit test-only Mock/Fake server for an isolated S6 fault case."""

import os
from pathlib import Path

if (os.getenv("S6_EVAL_OFFLINE_FAULT") != "1" or os.getenv("S3_FAKE_ACCEPTANCE") != "1"
        or os.getenv("AGENT_MODEL_PROVIDER") != "mock" or os.getenv("DASHSCOPE_API_KEY")):
    raise RuntimeError("s6_fault_offline_environment_required")

from s6_eval_faults import FaultRecorder, _case_dir
from faq_fake_server import app, api

run = Path(os.environ["S6_EVAL_FAULT_RUN"])
sample = os.environ["S6_EVAL_FAULT_SAMPLE"]
folder = _case_dir(run, sample)
if (Path(os.environ["AGENT_CHECKPOINT_DB"]) != folder / "state.sqlite"
        or Path(os.environ["FAQ_CHROMA_PATH"]) != folder / "chroma"
        or any((folder / name).exists() or (folder / name).is_symlink() for name in ("state.sqlite", "chroma"))):
    raise RuntimeError("s6_fault_fresh_state_required")
recorder = FaultRecorder(run, sample, os.environ["JAVA_BUSINESS_API"])
build_graph = api.build_graph


def build_fault_graph(*args, **kwargs):
    """复用应用图，只替换独立故障场景的 Java 工具客户端。"""
    return build_graph(*args, **kwargs, business_client_factory=recorder.client)


api.build_graph = build_fault_graph
