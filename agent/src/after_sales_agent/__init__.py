"""电商售后智能体。HTTP 应用入口为 after_sales_agent.api:app。"""

from pathlib import Path

# 从包根统一定位仓库，避免业务模块深度变化导致索引或账本指向错误目录。
PROJECT_ROOT = Path(__file__).resolve().parents[3]
