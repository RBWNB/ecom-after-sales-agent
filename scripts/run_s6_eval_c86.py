#!/usr/bin/env python3
"""执行 C86 同版续测，仅派发未完成题并复算原八条成绩。"""

from run_s6_eval_c76 import main
import s6_eval_c86


if __name__ == "__main__":
    raise SystemExit(main(version=s6_eval_c86))
