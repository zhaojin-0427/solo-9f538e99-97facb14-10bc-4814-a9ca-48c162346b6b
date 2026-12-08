"""报数与更正路由。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import NotFound
from ..models import Game, PitchReport
from ..schemas import PitchReportIn, PitchReportOut
from ..services import submit_report

router = APIRouter(prefix="/reports", tags=["报数与更正"])


@router.post("", response_model=PitchReportOut, status_code=201)
def create_or_correct_report(payload: PitchReportIn, db: Session = Depends(get_db)) -> PitchReport:
    """按投手 + 比赛号报完赛；重复提交即更正，自动留痕。"""
    return submit_report(
        db,
        pitcher_id=payload.pitcher_id,
        game_no=payload.game_no,
        low=payload.pitch_count_low,
        high=payload.pitch_count_high,
        verified=payload.verified,
        note=payload.note,
        correction_reason=payload.correction_reason,
    )


@router.get("", response_model=list[PitchReportOut])
def list_reports(
    pitcher_id: int | None = None,
    game_no: str | None = None,
    db: Session = Depends(get_db),
) -> list[PitchReport]:
    stmt = select(PitchReport).join(Game, PitchReport.game_id == Game.id)
    if pitcher_id is not None:
        stmt = stmt.where(PitchReport.pitcher_id == pitcher_id)
    if game_no is not None:
        stmt = stmt.where(Game.game_no == game_no)
    return list(db.scalars(stmt.order_by(PitchReport.id)))


@router.get("/{report_id}", response_model=PitchReportOut)
def read_report(report_id: int, db: Session = Depends(get_db)) -> PitchReport:
    obj = db.get(PitchReport, report_id)
    if obj is None:
        raise NotFound(f"报数记录 {report_id} 不存在")
    return obj
