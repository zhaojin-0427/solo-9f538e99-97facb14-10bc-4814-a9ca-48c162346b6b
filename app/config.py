"""应用配置。

数据库文件默认放在项目根目录 data/league.db，可用环境变量
LEAGUE_DATABASE_URL 覆盖（测试时会指向内存或临时文件）。
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "league.db"


def _default_database_url() -> str:
    env = os.getenv("LEAGUE_DATABASE_URL")
    if env:
        return env
    DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{DEFAULT_DB_PATH}"


DATABASE_URL = _default_database_url()

# 许可号前缀
APPROVAL_NO_PREFIX = "APV"
