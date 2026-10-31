#!/usr/bin/env python3
"""显式真实验收启动入口；默认只检查manifest，不加载密钥、不启动服务。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent" / "src"))
from after_sales_agent.live_launcher import main

if __name__ == "__main__":
    raise SystemExit(main())
