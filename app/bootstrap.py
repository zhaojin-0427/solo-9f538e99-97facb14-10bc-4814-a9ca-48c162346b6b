"""默认联赛规则与播种逻辑。

默认（少年联赛常见口径，可在 API 中整体替换）：
- 单日上限 85 球
- 1-35 球：休息 0 天
- 36-50 球：休息 1 天
- 51-65 球：休息 2 天
- 66-85 球：休息 3 天
- 86+ 球：休息 4 天
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import LeagueSettings, RestTier

DEFAULT_DAILY_LIMIT = 85
DEFAULT_TIERS = [
    (1, 36, 0),
    (36, 51, 1),
    (51, 66, 2),
    (66, 86, 3),
    (86, None, 4),
]


def seed_default_rules(db: Session) -> None:
    existing = db.scalar(select(LeagueSettings).limit(1))
    if existing is not None:
        return
    db.add(LeagueSettings(daily_pitch_limit=DEFAULT_DAILY_LIMIT))
    for min_p, max_p, days in DEFAULT_TIERS:
        db.add(RestTier(min_pitches=min_p, max_pitches=max_p, rest_days=days))
