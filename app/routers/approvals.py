"""登板许可路由：试算、发证、确认、作废、查询。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import NotFound
from ..models import Approval, Game
from ..schemas import ApprovalCreate, ApprovalOut, ConfirmResult, EvaluationOut
from ..services import confirm_approval, create_approval, evaluate, get_game, get_pitcher, void_approval

router = APIRouter(prefix="/approvals", tags=["登板许可"])


class EvaluateIn(BaseModel):
    pitcher_id: int
    game_no: str


class ConfirmIn(BaseModel):
    approval_no: str
    note: str | None = None


class VoidIn(BaseModel):
    approval_no: str
    reason: str = "人工作废"


def _to_out(approval: Approval) -> ApprovalOut:
    return ApprovalOut(
        id=approval.id,
        approval_no=approval.approval_no,
        pitcher_id=approval.pitcher_id,
        game_id=approval.game_id,
        game_no=approval.game.game_no,
        game_date=approval.game.game_date,
        status=approval.status,
        granted_limit=approval.granted_limit,
        based_on_today_usage=approval.based_on_today_usage,
        pending_margin=approval.pending_margin,
        worst_case=approval.worst_case,
        void_reason=approval.void_reason,
        created_at=approval.created_at,
        confirmed_at=approval.confirmed_at,
        voided_at=approval.voided_at,
    )


@router.post("/evaluate", response_model=EvaluationOut)
def evaluate_only(payload: EvaluateIn, db: Session = Depends(get_db)) -> EvaluationOut:
    """发证前试算：展示同日合计、待核余量、休息复核与本场可投上限，不发证。"""
    get_pitcher(db, payload.pitcher_id)
    game = get_game(db, game_no=payload.game_no)
    return evaluate(db, payload.pitcher_id, game)


@router.post("", response_model=ApprovalOut, status_code=201)
def issue_approval(payload: ApprovalCreate, db: Session = Depends(get_db)) -> ApprovalOut:
    approval = create_approval(db, payload.pitcher_id, payload.game_no, payload.mode)
    return _to_out(approval)


@router.post("/confirm", response_model=ConfirmResult)
def confirm(payload: ConfirmIn, db: Session = Depends(get_db)) -> ConfirmResult:
    """凭许可号确认登板：按最新计数复核，超量/休息不足则作废并解除占用。"""
    approval, already, appearance = confirm_approval(db, payload.approval_no, payload.note)
    return ConfirmResult(
        approval=_to_out(approval),
        already_confirmed=already,
        appearance_id=appearance.id if appearance else None,
    )


@router.post("/void", response_model=ApprovalOut)
def void(payload: VoidIn, db: Session = Depends(get_db)) -> ApprovalOut:
    approval = void_approval(db, payload.approval_no, payload.reason)
    return _to_out(approval)


@router.get("", response_model=list[ApprovalOut])
def list_approvals(
    pitcher_id: int | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
) -> list[ApprovalOut]:
    stmt = select(Approval)
    if pitcher_id is not None:
        stmt = stmt.where(Approval.pitcher_id == pitcher_id)
    if status is not None:
        stmt = stmt.where(Approval.status == status)
    return [_to_out(a) for a in db.scalars(stmt.order_by(Approval.id))]


@router.get("/{approval_no}", response_model=ApprovalOut)
def read_approval(approval_no: str, db: Session = Depends(get_db)) -> ApprovalOut:
    approval = db.scalar(select(Approval).where(Approval.approval_no == approval_no))
    if approval is None:
        raise NotFound(f"许可号 {approval_no} 不存在")
    return _to_out(approval)
