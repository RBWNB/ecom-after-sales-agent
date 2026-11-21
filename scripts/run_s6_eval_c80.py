#!/usr/bin/env python3
"""用独立授权从 C06 接续正式 S6，保留 C79 封存记录。"""

from run_s6_eval_c76 import main
import s6_eval_c80


if __name__ == "__main__":
    raise SystemExit(main(version=s6_eval_c80))
