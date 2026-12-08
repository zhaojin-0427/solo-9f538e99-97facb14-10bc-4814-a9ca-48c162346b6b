"""Pydantic 请求与响应模型。"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

# ---------- 投手 / 比赛 ----------


class PitcherCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    jersey_no: Optional[str] = Field(None, max_length=20)


class PitcherOut(BaseModel):
    id: int
    name: str
    jersey_no: Optional[str] = None

    model_config = {"from_attributes": True}


class GameCreate(BaseModel):
    game_no: str = Field(..., min_length=1, max_length=40, description="比赛号")
    game_date: date = Field(..., description="比赛日期 ISO 格式，如 2026-04-12")
    home_team: Optional[str] = None
    away_team: Optional[str] = None


class GameOut(BaseModel):
    id: int
    game_no: str
    game_date: date
    home_team: Optional[str] = None
    away_team: Optional[str] = None

    model_config = {"from_attributes": True}


# ---------- 联赛规则 ----------


class RestTierIn(BaseModel):
    min_pitches: int = Field(..., ge=0)
    max_pitches: Optional[int] = Field(None, ge=0, description="空表示开放上限")
    rest_days: int = Field(..., ge=0)


class RestTierOut(RestTierIn):
    id: int

    model_config = {"from_attributes": True}


class LeagueSettingsIn(BaseModel):
    daily_pitch_limit: int = Field(..., gt=0, description="单日总球数上限")
    rest_tiers: list[RestTierIn] = Field(..., min_length=1, description="球数分档休息规则")

    @field_validator("rest_tiers")
    @classmethod
    def _check_tiers(cls, tiers: list[RestTierIn]) -> list[RestTierIn]:
        ordered = sorted(tiers, key=lambda t: t.min_pitches)
        if ordered[0].min_pitches != 1:
            raise ValueError("分档必须从 1 球开始连续覆盖")
        prev_max = 1
        for t in ordered:
            if t.min_pitches != prev_max:
                raise ValueError("分档区间必须首尾相接、无重叠无缺口")
            if t.max_pitches is not None:
                if t.max_pitches <= t.min_pitches:
                    raise ValueError("max_pitches 必须大于 min_pitches")
                prev_max = t.max_pitches
            else:
                prev_max = None  # 开放上限必须是最后一档
                break
        if prev_max is not None:
            raise ValueError("最后一档必须用空 max_pitches 表示开放上限")
        return ordered


class LeagueSettingsOut(BaseModel):
    daily_pitch_limit: int
    rest_tiers: list[RestTierOut]


# ---------- 报数 ----------


class PitchReportIn(BaseModel):
    """记分员报完赛。

    - 球数核清：low=high=实际球数，verified=true
    - 只报整数上下限：low <= high，verified=false，之后可再调本接口更正
    """

    pitcher_id: int
    game_no: str = Field(..., description="按比赛号报数")
    pitch_count_low: int = Field(..., ge=0)
    pitch_count_high: int = Field(..., ge=0)
    verified: bool = False
    note: Optional[str] = None
    correction_reason: Optional[str] = Field(None, description="更正时填写原因，会留痕")

    @field_validator("pitch_count_high")
    @classmethod
    def _check_range(cls, v: int, info) -> int:
        low = info.data.get("pitch_count_low")
        if low is not None and v < low:
            raise ValueError("pitch_count_high 不能小于 pitch_count_low")
        return v


class CorrectionOut(BaseModel):
    id: int
    old_low: int
    old_high: int
    old_verified: bool
    new_low: int
    new_high: int
    new_verified: bool
    reason: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class PitchReportOut(BaseModel):
    id: int
    pitcher_id: int
    game_id: int
    pitch_count_low: int
    pitch_count_high: int
    verified: bool
    note: Optional[str] = None
    updated_at: datetime
    corrections: list[CorrectionOut] = []

    model_config = {"from_attributes": True}


# ---------- 许可 ----------

ApprovalMode = Literal["worst_case", "wait_clear"]


class ApprovalCreate(BaseModel):
    pitcher_id: int
    game_no: str
    mode: ApprovalMode = Field(
        "worst_case",
        description="worst_case=按最不利球数先给本场可投上限；wait_clear=有待核球数则拒发等核清",
    )


class RestCheckItem(BaseModel):
    game_id: int
    game_no: str
    game_date: date
    high_count: int
    required_rest_days: int
    elapsed_days: int
    rest_days_available: int = Field(..., description="从比赛日次日起算的完整休息日数")
    satisfied: bool


class PendingItem(BaseModel):
    game_id: int
    game_no: str
    game_date: date
    low: int
    high: int


class ApprovalOut(BaseModel):
    id: int
    approval_no: str
    pitcher_id: int
    game_id: int
    game_no: str
    game_date: date
    status: str
    granted_limit: int
    based_on_today_usage: int
    pending_margin: int
    worst_case: bool
    void_reason: Optional[str] = None
    created_at: datetime
    confirmed_at: Optional[datetime] = None
    voided_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class EvaluationOut(BaseModel):
    """发证/复核前的计算明细，供裁判在 /docs 里核对规则。"""

    pitcher_id: int
    game_id: int
    game_no: str
    game_date: date
    daily_pitch_limit: int
    today_usage_low: int
    today_usage_high: int
    pending_margin: int
    has_pending_relevant: bool
    rest_checks: list[RestCheckItem]
    rest_satisfied: bool
    capacity: int = Field(..., description="本场还可投球数（保守口径）")
    eligible: bool
    reasons: list[str]
    pending_items: list[PendingItem]


class ConfirmResult(BaseModel):
    approval: ApprovalOut
    already_confirmed: bool = Field(..., description="true=重复确认，沿用既有登板记录")
    appearance_id: Optional[int] = None
