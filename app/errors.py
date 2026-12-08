"""统一业务异常与处理器，返回结构化 JSON 错误。"""
from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse


class LeagueError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400, extra: dict | None = None):
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra or {}
        super().__init__(message)


class NotFound(LeagueError):
    def __init__(self, message: str):
        super().__init__("NOT_FOUND", message, 404)


class Conflict(LeagueError):
    def __init__(self, code: str, message: str, extra: dict | None = None):
        super().__init__(code, message, 409, extra)


class RuleRejected(LeagueError):
    def __init__(self, code: str, message: str, extra: dict | None = None):
        super().__init__(code, message, 422, extra)


def register_exception_handlers(app) -> None:  # noqa: ANN001
    @app.exception_handler(LeagueError)
    async def _handle(_req: Request, exc: LeagueError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message, **exc.extra}},
        )
