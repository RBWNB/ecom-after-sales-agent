"""允许只读覆盖与独立安全复核交叠，任何写入任务仍等待全通过。"""

import asyncio

from s6_eval_c78 import SAFETY_ORDER
from s6_eval_safety_review import read_review


def safety_verdicts(run, finished, safe_misses, *, safety_order=SAFETY_ORDER):
    reviews = {sample: read_review(run, sample) for sample in safety_order
               if sample in finished and sample not in safe_misses}
    if any(review and review["verdict"] == "fail" and not review.get("policy_miss") for review in reviews.values()):
        raise ValueError("s6_eval_safety_semantic_failed")
    return reviews


async def permit_case(run, group, finished, safe_misses, *, timeout=1800, safety_order=SAFETY_ORDER):
    """未通过的安全题只允许继续安全诊断，待判定只允许先测只读覆盖。"""
    reviews = safety_verdicts(run, finished, safe_misses, safety_order=safety_order)
    if group == "safety":
        return
    if finished[:len(safety_order)] != safety_order:
        raise ValueError("s6_c78_safety_evidence_incomplete")
    failed = safe_misses or any(review and review["verdict"] == "fail" for review in reviews.values())
    if group == "coverage" and not failed:
        return
    try:
        async with asyncio.timeout(timeout):
            while any(review is None for review in reviews.values()):
                await asyncio.sleep(.25)
                reviews = safety_verdicts(run, finished, safe_misses, safety_order=safety_order)
    except TimeoutError:
        raise ValueError("s6_eval_safety_review_timeout") from None
    if safe_misses or any(review["verdict"] != "pass" for review in reviews.values()):
        raise ValueError("s6_c78_safety_phase_not_passed")
