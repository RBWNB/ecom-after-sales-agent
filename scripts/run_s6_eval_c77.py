#!/usr/bin/env python3
"""运行 C77 两阶段复评，使用独立题单、账本和授权。"""

from run_s6_eval_c76 import main
import s6_eval_c77


if __name__ == "__main__":
    raise SystemExit(main(version=s6_eval_c77))
