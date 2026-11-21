#!/usr/bin/env python3
"""续测 C77 已批准而尚未派发的八条安全题。"""

from run_s6_eval_c76 import main
import s6_eval_c77_resume


if __name__ == "__main__":
    raise SystemExit(main(version=s6_eval_c77_resume))
