"""投手、比赛、联赛规则路由。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..errors import Conflict, NotFound
from ..models import Game, Pitcher, RestTier
from ..schemas import (
    GameCreate,
    GameOut,
    LeagueSettingsIn,
    LeagueSettingsOut,
    PitcherCreate,
    PitcherOut,
    RestTierOut,
)
from ..services import get_settings

router = APIRouter()


# ---------------- 投手 ----------------


@router.post("/pitchers", response_model=PitcherOut, status_code=201, tags=["投手"])
def create_pitcher(payload: PitcherCreate, db: Session = Depends(get_db)) -> Pitcher:
    pitcher = Pitcher(**payload.model_dump())
    db.add(pitcher)
    db.commit()
    db.refresh(pitcher)
    return pitcher


@router.get("/pitchers", response_model=list[PitcherOut], tags=["投手"])
def list_pitchers(db: Session = Depends(get_db)) -> list[Pitcher]:
    return list(db.scalars(select(Pitcher).order_by(Pitcher.id)))


@router.get("/pitchers/{pitcher_id}", response_model=PitcherOut, tags=["投手"])
def read_pitcher(pitcher_id: int, db: Session = Depends(get_db)) -> Pitcher:
    obj = db.get(Pitcher, pitcher_id)
    if obj is None:
        raise NotFound(f"投手 {pitcher_id} 不存在")
    return obj


# ---------------- 比赛 ----------------


@router.post("/games", response_model=GameOut, status_code=201, tags=["比赛"])
def create_game(payload: GameCreate, db: Session = Depends(get_db)) -> Game:
    existing = db.scalar(select(Game).where(Game.game_no == payload.game_no))
    if existing is not None:
        raise Conflict("GAME_NO_EXISTS", f"比赛号 {payload.game_no} 已存在")
    game = Game(**payload.model_dump())
    db.add(game)
    db.commit()
    db.refresh(game)
    return game


@router.get("/games", response_model=list[GameOut], tags=["比赛"])
def list_games(db: Session = Depends(get_db)) -> list[Game]:
    return list(db.scalars(select(Game).order_by(Game.game_date, Game.id)))


@router.get("/games/{game_id}", response_model=GameOut, tags=["比赛"])
def read_game(game_id: int, db: Session = Depends(get_db)) -> Game:
    obj = db.get(Game, game_id)
    if obj is None:
        raise NotFound(f"比赛 {game_id} 不存在")
    return obj


# ---------------- 联赛规则 ----------------


@router.get("/settings", response_model=LeagueSettingsOut, tags=["联赛规则"])
def read_settings(db: Session = Depends(get_db)) -> LeagueSettingsOut:
    settings, tiers = get_settings(db)
    return LeagueSettingsOut(
        daily_pitch_limit=settings.daily_pitch_limit,
        rest_tiers=[RestTierOut.model_validate(t) for t in tiers],
    )


@router.put("/settings", response_model=LeagueSettingsOut, tags=["联赛规则"])
def update_settings(payload: LeagueSettingsIn, db: Session = Depends(get_db)) -> LeagueSettingsOut:
    """赛前整体替换单日上限与休息分档（Pydantic 已校验分档连续覆盖）。"""
    settings, _ = get_settings(db)
    settings.daily_pitch_limit = payload.daily_pitch_limit
    db.query(RestTier).delete()
    db.flush()
    for tier_in in payload.rest_tiers:
        db.add(RestTier(**tier_in.model_dump()))
    db.commit()
    return read_settings(db)
