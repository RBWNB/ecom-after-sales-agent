#!/usr/bin/env python3
"""生成或检查无付费联调准备草案；不启动服务、迁移数据库或载入密钥。"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent" / "src"))

from after_sales_agent.evaluation.live_config import LiveConfigError, create_preparation, load_manifest


def main(argv: list[str] | None = None) -> int:
    """仅准备配置；真实执行须使用经过审批及门禁验证的其他入口。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", help="Canonical UUID; omitted to allocate a new preparation ID")
    parser.add_argument("--output", type=Path, help="Exact experiments/work/live-preparation/<RUN_ID> output directory")
    parser.add_argument("--check", type=Path, metavar="MANIFEST", help="Read-only structural validation")
    args = parser.parse_args(argv)
    if args.check and (args.run_id or args.output):
        parser.error("--check cannot be combined with generation arguments")
    try:
        if args.check:
            manifest = load_manifest(args.check)
            print("Preparation manifest valid; paid execution approval is not inferred.")
            print("run_id: " + manifest["run_id"])
        else:
            path = create_preparation(ROOT, run_id=args.run_id, output=args.output)
            print("Offline preparation created: " + str(path))
            print("No database, index, services, credentials or paid requests were created/loaded.")
        return 0
    except LiveConfigError as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
