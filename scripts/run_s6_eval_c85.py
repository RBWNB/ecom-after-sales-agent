#!/usr/bin/env python3
"""运行 C85 同版重测、技术放行与封存计分。"""

from run_s6_eval_c76 import main
import s6_eval_c85


if __name__ == "__main__":
    raise SystemExit(main(version=s6_eval_c85))
