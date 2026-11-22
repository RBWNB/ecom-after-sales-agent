#!/usr/bin/env python3
"""用 C81 授权执行独立题单，首段独立判定后才派发余题。"""

from run_s6_eval_c76 import main
import s6_eval_c81


if __name__ == "__main__":
    raise SystemExit(main(version=s6_eval_c81))
