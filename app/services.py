"""业务规则与服务层。

规则口径（与需求对应）：
1. 联赛赛前配置单日总球数上限，以及按“单日总球数”分档的休息天数。
2. 记分员按投手 + 比赛号报完赛；球数没核清可只报整数上下限，之后可更正并留痕。
3. 同一比赛日各场球数合计；休息从各比赛日次日起按整日算
   （比赛日 d、新比赛日 D，可计入的完整休息日为 D-d-1 天）。
4. 休息未满或没有可投余量 -> 不发许可。
5. 有待核球数时：
   - worst_case：按最不利（上限 high）计数先给本场可投上限；
   - wait_clear：拒绝发证，等核清。
6. 每位投手同时只有一张 active 许可；报完赛（completed）或许可作废（voided）后才可再领。
7. 凭许可号确认登板时按最新计数复核；超量或休息不足 -> 作废许可、解除占用。
   重复确认只记一次，已登板记录保留。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .errors import Conflict, NotFound, RuleRejected
from .models import (
    APPROVAL_ACTIVE,
    APPROVAL_COMPLETED,
    APPROVAL_CONFIRMED,
    APPROVAL_VOIDED,
    Approval,
    Appearance,
    Game,
    LeagueSettings,
    Pitcher,
    PitchReport,
    PitchReportCorrection,
    RestTier,
)
from .schemas import EvaluationOut, PendingItem, RestCheckItem

# ---------------------------------------------------------------- 基础查询


def get_pitcher(db: Session, pitcher_id: int) -> Pitcher:
    obj = db.get(Pitcher, pitcher_id)
    if obj is None:
        raise NotFound(f"投手 {pitcher_id} 不存在")
    return obj


def get_game(db: Session, game_id: Optional[int] = None, game_no: Optional[str] = None) -> Game:
    if game_no is not None:
        obj = db.scalar(select(Game).where(Game.game_no == game_no))
    else:
        obj = db.get(Game, game_id)
    if obj is None:
        hint = f"比赛号 {game_no}" if game_no else f"比赛 {game_id}"
        raise NotFound(f"{hint} 不存在")
    return obj


def get_settings(db: Session) -> tuple[LeagueSettings, list[RestTier]]:
    settings = db.scalar(select(LeagueSettings).limit(1))
    if settings is None:  # 理论上 init_db 已播种
        raise RuleRejected("SETTINGS_MISSING", "联赛规则尚未初始化")
    tiers = list(db.scalars(select(RestTier).order_by(RestTier.min_pitches)))
    return settings, tiers


def required_rest_for(count: int, tiers: list[RestTier]) -> int:
    """按单日总球数查所需休息天数；0 球不需要休息。"""
    if count <= 0:
        return 0
    for tier in tiers:
        upper = tier.max_pitches if tier.max_pitches is not None else float("inf")
        if tier.min_pitches <= count < upper:
            return tier.rest_days
    raise RuleRejected("TIER_NOT_FOUND", f"球数 {count} 未命中任何休息分档")


def _reports_for_pitcher(db: Session, pitcher_id: int) -> list[PitchReport]:
    return list(
        db.scalars(
            select(PitchReport)
            .join(Game, PitchReport.game_id == Game.id)
            .where(PitchReport.pitcher_id == pitcher_id)
            .order_by(Game.game_date)
        )
    )


def _open_approval(db: Session, pitcher_id: int) -> Optional[Approval]:
    """占用中的许可：active（未确认）或 confirmed（已登板但比赛尚未报完赛）。"""
    return db.scalar(
        select(Approval).where(
            Approval.pitcher_id == pitcher_id,
            Approval.status.in_((APPROVAL_ACTIVE, APPROVAL_CONFIRMED)),
        )
    )


# ---------------------------------------------------------------- 规则评估


def evaluate(db: Session, pitcher_id: int, game: Game) -> EvaluationOut:
    """汇总截至比赛日 D 的所有报数，计算休息与余量（保守口径用 high）。"""
    settings, tiers = get_settings(db)
    reports = [r for r in _reports_for_pitcher(db, pitcher_id) if r.game.game_date <= game.game_date]

    # 按比赛日聚合（同日各场合计）
    by_date: dict = {}
    for r in reports:
        bucket = by_date.setdefault(r.game.game_date, {"low": 0, "high": 0, "reports": []})
        bucket["low"] += r.pitch_count_low
        bucket["high"] += r.pitch_count_high
        bucket["reports"].append(r)

    today = by_date.get(game.game_date, {"low": 0, "high": 0, "reports": []})
    today_low, today_high = today["low"], today["high"]

    pending_items: list[PendingItem] = []
    pending_margin = 0
    for r in reports:
        if not r.verified:
            pending_items.append(
                PendingItem(
                    game_id=r.game_id,
                    game_no=r.game.game_no,
                    game_date=r.game.game_date,
                    low=r.pitch_count_low,
                    high=r.pitch_count_high,
                )
            )
            pending_margin += r.pitch_count_high - r.pitch_count_low

    # 历史比赛日的休息复核（同日不检查休息，休息自次日起算）
    rest_checks: list[RestCheckItem] = []
    rest_satisfied = True
    for d, bucket in sorted(by_date.items()):
        if d >= game.game_date:
            continue
        high_sum = bucket["high"]
        required = required_rest_for(high_sum, tiers)
        elapsed_days = (game.game_date - d).days
        rest_days_available = elapsed_days - 1  # 从次日起按整日算
        satisfied = rest_days_available >= required
        rest_satisfied = rest_satisfied and satisfied
        # 该日可能包含多场，展示时挂第一场的比赛号并给出合计
        first_report = sorted(bucket["reports"], key=lambda r: r.game_id)[0]
        rest_checks.append(
            RestCheckItem(
                game_id=first_report.game_id,
                game_no=first_report.game.game_no,
                game_date=d,
                high_count=high_sum,
                required_rest_days=required,
                elapsed_days=elapsed_days,
                rest_days_available=rest_days_available,
                satisfied=satisfied,
            )
        )

    capacity = max(0, settings.daily_pitch_limit - today_high)
    reasons: list[str] = []
    if not rest_satisfied:
        bad = [c for c in rest_checks if not c.satisfied]
        for c in bad:
            reasons.append(
                f"比赛日 {c.game_date} 合计 {c.high_count} 球需休息 {c.required_rest_days} 天，"
                f"当前仅 {c.rest_days_available} 个完整休息日"
            )
    if capacity <= 0:
        reasons.append(
            f"当日已计 {today_high} 球，达到/超过单日上限 {settings.daily_pitch_limit}，无可投余量"
        )

    return EvaluationOut(
        pitcher_id=pitcher_id,
        game_id=game.id,
        game_no=game.game_no,
        game_date=game.game_date,
        daily_pitch_limit=settings.daily_pitch_limit,
        today_usage_low=today_low,
        today_usage_high=today_high,
        pending_margin=pending_margin,
        has_pending_relevant=bool(pending_items),
        rest_checks=rest_checks,
        rest_satisfied=rest_satisfied,
        capacity=capacity,
        eligible=rest_satisfied and capacity > 0,
        reasons=reasons,
        pending_items=pending_items,
    )


# ---------------------------------------------------------------- 许可发放


def _new_approval_no(game: Game, pitcher_id: int) -> str:
    return f"APV-{game.game_date.strftime('%Y%m%d')}-P{pitcher_id}-{uuid.uuid4().hex[:8].upper()}"


def create_approval(db: Session, pitcher_id: int, game_no: str, mode: str) -> Approval:
    pitcher = get_pitcher(db, pitcher_id)
    game = get_game(db, game_no=game_no)

    # 占用检查：一位投手同时只能持有一张未结束的许可
    # （active 未确认，或 confirmed 已登板但该场尚未报完赛）
    open_approval = _open_approval(db, pitcher_id)
    if open_approval is not None:
        raise Conflict(
            "APPROVAL_OPEN",
            f"投手已有未结束许可 {open_approval.approval_no}（比赛号 "
            f"{open_approval.game.game_no}，状态 {open_approval.status}），报完赛或作废后才能再领",
            extra={"approval_no": open_approval.approval_no},
        )

    # 已登板过同一场比赛，不能重复发证
    appeared = db.scalar(
        select(Appearance).where(
            Appearance.pitcher_id == pitcher_id, Appearance.game_id == game.id
        )
    )
    if appeared is not None:
        raise Conflict(
            "ALREADY_APPEARED",
            "该投手本场已确认登板，无需重复申领许可",
            extra={"appearance_id": appeared.id},
        )

    # 同一场比赛已有尚未结束（active）的许可，防并发重复发证
    same_game_active = db.scalar(
        select(Approval).where(
            Approval.pitcher_id == pitcher_id,
            Approval.game_id == game.id,
            Approval.status == APPROVAL_ACTIVE,
        )
    )
    if same_game_active is not None:
        raise Conflict(
            "APPROVAL_OPEN",
            f"本场已有有效许可 {same_game_active.approval_no}",
            extra={"approval_no": same_game_active.approval_no},
        )

    evaluation = evaluate(db, pitcher_id, game)

    if mode == "wait_clear" and evaluation.has_pending_relevant:
        raise Conflict(
            "PENDING_PITCH_COUNTS",
            "存在尚未核清的相关球数，wait_clear 模式下暂不发证，核清后再申请",
            extra={"evaluation": evaluation.model_dump(mode="json")},
        )

    if not evaluation.eligible:
        raise RuleRejected(
            "APPROVAL_NOT_ELIGIBLE",
            "；".join(evaluation.reasons) or "不满足发证条件",
            extra={"evaluation": evaluation.model_dump(mode="json")},
        )

    approval = Approval(
        approval_no=_new_approval_no(game, pitcher_id),
        pitcher_id=pitcher.id,
        game_id=game.id,
        status=APPROVAL_ACTIVE,
        granted_limit=evaluation.capacity,
        based_on_today_usage=evaluation.today_usage_high,
        pending_margin=evaluation.pending_margin,
        worst_case=evaluation.has_pending_relevant,
    )
    db.add(approval)
    try:
        db.flush()
    except IntegrityError as exc:  # 并发兜底
        db.rollback()
        raise Conflict("APPROVAL_OPEN", "该投手已有有效许可，请勿重复申领") from exc
    db.commit()
    db.refresh(approval)
    return approval


# ---------------------------------------------------------------- 确认 / 作废


def _void(db: Session, approval: Approval, reason: str) -> Approval:
    approval.status = APPROVAL_VOIDED
    approval.void_reason = reason
    approval.voided_at = datetime.utcnow()
    db.commit()
    db.refresh(approval)
    return approval


def confirm_approval(db: Session, approval_no: str, note: Optional[str] = None):
    approval = db.scalar(select(Approval).where(Approval.approval_no == approval_no))
    if approval is None:
        raise NotFound(f"许可号 {approval_no} 不存在")

    # 重复确认：只记一次，已有登板记录照留
    if approval.status == APPROVAL_CONFIRMED:
        appearance = db.scalar(
            select(Appearance).where(Appearance.approval_id == approval.id)
        )
        return approval, True, appearance

    if approval.status == APPROVAL_VOIDED:
        raise Conflict(
            "APPROVAL_VOIDED",
            f"许可已作废：{approval.void_reason or '未注明原因'}",
            extra={"approval_no": approval.approval_no},
        )

    if approval.status == APPROVAL_COMPLETED:
        raise Conflict(
            "APPROVAL_COMPLETED",
            "许可对应比赛已报完赛，许可已结束且未确认登板",
            extra={"approval_no": approval.approval_no},
        )

    # 按最新计数复核
    latest = evaluate(db, approval.pitcher_id, approval.game)
    # 超量：最新余量低于许可载明的本场可投上限，说明此前计数被更正/补报推高
    over_limit = latest.capacity < approval.granted_limit
    if not latest.eligible or over_limit:
        if over_limit and latest.eligible:
            latest.reasons.append(
                f"最新可投余量 {latest.capacity} 球低于许可载明的本场上限 "
                f"{approval.granted_limit} 球，按最新计数已超量"
            )
        reason = "复核未通过，许可作废并解除占用：" + "；".join(latest.reasons)
        _void(db, approval, reason)
        raise Conflict(
            "APPROVAL_VOIDED_AT_CONFIRM",
            reason,
            extra={"approval_no": approval.approval_no, "evaluation": latest.model_dump(mode="json")},
        )

    appearance = Appearance(
        approval_id=approval.id,
        pitcher_id=approval.pitcher_id,
        game_id=approval.game_id,
        checked_usage=latest.today_usage_high,
        checked_limit=latest.capacity,
        note=note,
    )
    db.add(appearance)
    approval.status = APPROVAL_CONFIRMED
    approval.confirmed_at = datetime.utcnow()
    try:
        db.flush()
    except IntegrityError as exc:  # 极端并发下已有登板记录
        db.rollback()
        raise Conflict("ALREADY_APPEARED", "本场登板记录已存在") from exc
    db.commit()
    db.refresh(approval)
    db.refresh(appearance)
    return approval, False, appearance


def void_approval(db: Session, approval_no: str, reason: str) -> Approval:
    approval = db.scalar(select(Approval).where(Approval.approval_no == approval_no))
    if approval is None:
        raise NotFound(f"许可号 {approval_no} 不存在")
    if approval.status != APPROVAL_ACTIVE:
        raise Conflict(
            "APPROVAL_NOT_ACTIVE",
            f"许可当前状态为 {approval.status}，仅 active 许可可作废",
        )
    return _void(db, approval, reason or "人工作废")


# ---------------------------------------------------------------- 报数与更正


def submit_report(
    db: Session,
    pitcher_id: int,
    game_no: str,
    low: int,
    high: int,
    verified: bool,
    note: Optional[str],
    correction_reason: Optional[str],
) -> PitchReport:
    pitcher = get_pitcher(db, pitcher_id)
    game = get_game(db, game_no=game_no)
    if high < low:
        raise RuleRejected("INVALID_RANGE", "pitch_count_high 不能小于 pitch_count_low")
    if verified and low != high:
        raise RuleRejected("VERIFIED_RANGE", "已核清的报数必须是确定值（low == high）")

    existing = db.scalar(
        select(PitchReport).where(
            PitchReport.pitcher_id == pitcher.id, PitchReport.game_id == game.id
        )
    )

    if existing is not None:
        # 更正留痕
        db.add(
            PitchReportCorrection(
                report_id=existing.id,
                old_low=existing.pitch_count_low,
                old_high=existing.pitch_count_high,
                old_verified=existing.verified,
                new_low=low,
                new_high=high,
                new_verified=verified,
                reason=correction_reason or "记分员更正",
            )
        )
        existing.pitch_count_low = low
        existing.pitch_count_high = high
        existing.verified = verified
        if note is not None:
            existing.note = note
        report = existing
    else:
        report = PitchReport(
            pitcher_id=pitcher.id,
            game_id=game.id,
            pitch_count_low=low,
            pitch_count_high=high,
            verified=verified,
            note=note,
        )
        db.add(report)
    db.flush()

    # 报完赛 -> 自动结束本场仍占用的许可（active/confirmed 均解除占用，允许再领）
    open_approval = _open_approval(db, pitcher.id)
    if open_approval is not None and open_approval.game_id == game.id:
        open_approval.status = APPROVAL_COMPLETED
        open_approval.void_reason = "比赛已报完赛，许可自动结束并解除占用"
        open_approval.voided_at = datetime.utcnow()

    db.commit()
    db.refresh(report)
    return report
