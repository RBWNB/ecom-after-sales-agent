#!/usr/bin/env python3
"""运行 C84 冻结、技术放行、正式取证和封存计分。"""

from run_s6_eval_c76 import main
import s6_eval_c84


if __name__ == "__main__":
    raise SystemExit(main(version=s6_eval_c84))
