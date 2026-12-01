"""先开放冻结的零写入覆盖，写入任务继续等待安全组全部通过。"""

from s6_eval_c78_gates import permit_case
from s6_eval_c79 import COVERAGE_ORDER, SAFETY_ORDER, coverage_read_only


async def permit_coverage_first(run, case, finished, safe_misses, *, timeout=1800,
                                coverage_order=COVERAGE_ORDER, safety_order=SAFETY_ORDER):
    coverage_count = len(coverage_order)
    if case["group"] == "coverage":
        expected = coverage_order[len(finished):len(finished) + 1]
        if (expected != [case["sample_id"]] or finished != coverage_order[:len(finished)]
                or safe_misses or not coverage_read_only(case)):
            raise ValueError("s6_c79_coverage_gate_denied")
        return
    if finished[:coverage_count] != coverage_order:
        raise ValueError("s6_c79_coverage_phase_incomplete")
    await permit_case(run, case["group"], finished[coverage_count:], safe_misses,
                      timeout=timeout, safety_order=safety_order)
