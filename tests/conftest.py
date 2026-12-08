"""pytest 夹具：每个用例使用独立的临时 SQLite 文件并播种默认规则。"""
from __future__ import annotations

import os
import tempfile

import pytest

# 必须在导入应用前设置数据库路径
_tmpdir = tempfile.mkdtemp(prefix="league-test-")
os.environ["LEAGUE_DATABASE_URL"] = f"sqlite:///{_tmpdir}/test.db"

from fastapi.testclient import TestClient  # noqa: E402

from app.database import engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402


@pytest.fixture()
def client() -> TestClient:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    init_db(seed=True)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def setup_data(client: TestClient):
    """创建一名投手与两天的两场比赛。"""
    p = client.post("/pitchers", json={"name": "小王", "jersey_no": "17"}).json()
    g1 = client.post(
        "/games",
        json={"game_no": "G-0412-1", "game_date": "2026-04-12", "home_team": "红队", "away_team": "蓝队"},
    ).json()
    g2 = client.post(
        "/games",
        json={"game_no": "G-0412-2", "game_date": "2026-04-12", "home_team": "红队", "away_team": "白队"},
    ).json()
    g3 = client.post(
        "/games",
        json={"game_no": "G-0413-1", "game_date": "2026-04-13", "home_team": "红队", "away_team": "黑队"},
    ).json()
    return {"pitcher": p, "g1": g1, "g2": g2, "g3": g3}
