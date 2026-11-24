#!/usr/bin/env python3
"""处理 C82 技术放行、独立授予、两段采集与封存复核。"""

from run_s6_eval_c76 import main
import s6_eval_c82


if __name__ == "__main__":
    raise SystemExit(main(version=s6_eval_c82))
