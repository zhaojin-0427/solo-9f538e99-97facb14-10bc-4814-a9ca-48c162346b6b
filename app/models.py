"""ORM 模型。

核心实体：
- Pitcher        投手
- Game           比赛（含比赛日期、比赛号）
- LeagueSettings 联赛参数（单日球数上限，单行）
- RestTier       按单日总球数分档的休息天数
- PitchReport    每场每投手的完赛球数报数（可只报整数上下限，之后更正）
- PitchReportCorrection  报数更正历史
- Approval       登板许可（许可号、占用、复核结果）
- Appearance     确认登板记录（确认只记一次）
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# 许可状态机：
# active    有效、占用投手领证资格
# confirmed 已凭许可号确认登板（保留记录）
# voided    复核失败/人工作废，解除占用
# completed 对应比赛已报完赛，许可自动结束、解除占用
APPROVAL_ACTIVE = "active"
APPROVAL_CONFIRMED = "confirmed"
APPROVAL_VOIDED = "voided"
APPROVAL_COMPLETED = "completed"


class Pitcher(Base):
    __tablename__ = "pitchers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    jersey_no: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[date] = mapped_column(DateTime, server_default=func.current_timestamp())

    reports: Mapped[list["PitchReport"]] = relationship(back_populates="pitcher")
    approvals: Mapped[list["Approval"]] = relationship(back_populates="pitcher")


class Game(Base):
    __tablename__ = "games"
    __table_args__ = (UniqueConstraint("game_no", name="uq_games_game_no"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    game_no: Mapped[str] = mapped_column(String(40), nullable=False)
    game_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    home_team: Mapped[str | None] = mapped_column(String(100), nullable=True)
    away_team: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[date] = mapped_column(DateTime, server_default=func.current_timestamp())


class LeagueSettings(Base):
    """单行配置：单日总球数上限。"""

    __tablename__ = "league_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    daily_pitch_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[date] = mapped_column(
        DateTime, server_default=func.current_timestamp(), onupdate=func.current_timestamp()
    )


class RestTier(Base):
    """单日总球数分档 -> 要求休息的整日数。

    区间为 [min_pitches, max_pitches)，max_pitches 为空表示开放上限。
    例：1-35 球休息 0 天，36-50 休息 1 天，51-65 休息 2 天，66+ 休息 3 天。
    """

    __tablename__ = "rest_tiers"

    id: Mapped[int] = mapped_column(primary_key=True)
    min_pitches: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    max_pitches: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rest_days: Mapped[int] = mapped_column(Integer, nullable=False)


class PitchReport(Base):
    __tablename__ = "pitch_reports"
    __table_args__ = (
        UniqueConstraint("pitcher_id", "game_id", name="uq_report_pitcher_game"),
        CheckConstraint("pitch_count_low >= 0", name="ck_report_low_nonneg"),
        CheckConstraint("pitch_count_high >= pitch_count_low", name="ck_report_high_ge_low"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    pitcher_id: Mapped[int] = mapped_column(
        ForeignKey("pitchers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    game_id: Mapped[int] = mapped_column(
        ForeignKey("games.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    pitch_count_low: Mapped[int] = mapped_column(Integer, nullable=False)
    pitch_count_high: Mapped[int] = mapped_column(Integer, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[date] = mapped_column(DateTime, server_default=func.current_timestamp())
    updated_at: Mapped[date] = mapped_column(
        DateTime, server_default=func.current_timestamp(), onupdate=func.current_timestamp()
    )

    pitcher: Mapped[Pitcher] = relationship(back_populates="reports")
    game: Mapped[Game] = relationship()
    corrections: Mapped[list["PitchReportCorrection"]] = relationship(
        back_populates="report", order_by="PitchReportCorrection.id"
    )


class PitchReportCorrection(Base):
    """更正留痕：每次覆盖报数前把旧值写一条历史。"""

    __tablename__ = "pitch_report_corrections"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("pitch_reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    old_low: Mapped[int] = mapped_column(Integer, nullable=False)
    old_high: Mapped[int] = mapped_column(Integer, nullable=False)
    old_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    new_low: Mapped[int] = mapped_column(Integer, nullable=False)
    new_high: Mapped[int] = mapped_column(Integer, nullable=False)
    new_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[date] = mapped_column(DateTime, server_default=func.current_timestamp())

    report: Mapped[PitchReport] = relationship(back_populates="corrections")


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        # 同一投手同时只允许一张 active 许可（部分唯一索引；confirmed/voided/completed 不占位）
        Index(
            "ix_approval_one_active_per_pitcher",
            "pitcher_id",
            unique=True,
            sqlite_where=text("status = 'active'"),
            postgresql_where=text("status = 'active'"),
        ),
        CheckConstraint(
            "status IN ('active', 'confirmed', 'voided', 'completed')",
            name="ck_approval_status",
        ),
        CheckConstraint("granted_limit >= 0", name="ck_approval_limit_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    approval_no: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)
    pitcher_id: Mapped[int] = mapped_column(
        ForeignKey("pitchers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    game_id: Mapped[int] = mapped_column(
        ForeignKey("games.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=APPROVAL_ACTIVE)
    # 发证时按最不利（或精确）计数算出的本场可投上限
    granted_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    # 发证依据快照
    based_on_today_usage: Mapped[int] = mapped_column(Integer, nullable=False)
    pending_margin: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, doc="待核球数占用的保守余量（high-low 合计）"
    )
    worst_case: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # 作废/复核原因
    void_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[date] = mapped_column(DateTime, server_default=func.current_timestamp())
    confirmed_at: Mapped[date | None] = mapped_column(DateTime, nullable=True)
    voided_at: Mapped[date | None] = mapped_column(DateTime, nullable=True)

    pitcher: Mapped[Pitcher] = relationship(back_populates="approvals")
    game: Mapped[Game] = relationship()
    appearance: Mapped["Appearance | None"] = relationship(back_populates="approval", uselist=False)


class Appearance(Base):
    """确认登板记录。(approval_id) 唯一 -> 重复确认只记一次。"""

    __tablename__ = "appearances"
    __table_args__ = (
        UniqueConstraint("approval_id", name="uq_appearance_approval"),
        UniqueConstraint("pitcher_id", "game_id", name="uq_appearance_pitcher_game"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    approval_id: Mapped[int] = mapped_column(
        ForeignKey("approvals.id", ondelete="RESTRICT"), nullable=False
    )
    pitcher_id: Mapped[int] = mapped_column(
        ForeignKey("pitchers.id", ondelete="RESTRICT"), nullable=False
    )
    game_id: Mapped[int] = mapped_column(
        ForeignKey("games.id", ondelete="RESTRICT"), nullable=False
    )
    checked_usage: Mapped[int] = mapped_column(Integer, nullable=False)
    checked_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[date] = mapped_column(DateTime, server_default=func.current_timestamp())

    approval: Mapped[Approval] = relationship(back_populates="appearance")
