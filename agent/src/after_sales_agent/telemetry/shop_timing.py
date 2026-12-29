"""仅收集本次店铺检索的数字指标。并行分支共享本轮字典，分别计时。"""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic_ns

current_metrics = ContextVar("shop_metrics", default=None)


@contextmanager
def measure(stage):
    metrics = current_metrics.get()
    start = monotonic_ns()
    try:
        yield
    finally:
        if metrics is not None:
            metrics[stage + "_ms"] = (monotonic_ns() - start) // 1_000_000


def counts(**values):
    metrics = current_metrics.get()
    if metrics is not None:
        metrics.update(values)


def observe_adapter(call_type, inputs, outputs):
    """按适配器调用计数。不可观测的 SDK 内部重试不计，未知用量不能按零累加。"""
    metrics = current_metrics.get()
    if metrics is None:
        return
    stage = "embedding" if call_type.endswith("EMBEDDING") else "planning" if "planning_ms" in metrics else "generation"
    calls = stage + "_calls"
    metrics[calls] = metrics.get(calls, 0) + 1
    metrics[stage + "_retries"] = metrics[calls] - 1
    for name, value in (("input_tokens", inputs), ("output_tokens", outputs)):
        key = stage + "_" + name
        previous = metrics.get(key, 0)
        metrics[key] = None if previous is None or value is None else previous + value
