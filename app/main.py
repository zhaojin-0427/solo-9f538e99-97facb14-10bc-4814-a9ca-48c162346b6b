"""FastAPI 入口。

启动后：
- Swagger 交互文档：/docs
- ReDoc：/redoc
- OpenAPI：/openapi.json
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from .database import init_db
from .errors import register_exception_handlers
from .routers import approvals, catalog, reports

DESCRIPTION = """
少年棒球联赛投手登板核准服务

## 业务流程
1. 赛前通过 `/settings` 配置单日总球数上限与按单日总球数分档的休息天数。
2. 维护投手与比赛（比赛号 + 比赛日期）。
3. 记分员按投手 + 比赛号在 `/reports` 报完赛；球数没核清可先报整数上下限，之后更正（自动留痕）。
4. 裁判在 `/approvals` 试算/发证：
   - `worst_case`：有待核球数时按最不利上限先给本场可投上限；
   - `wait_clear`：有待核球数则拒发，等核清。
5. 凭许可号 `/approvals/confirm` 确认登板，系统按最新计数复核；
   超量或休息不足则作废许可、解除占用；重复确认只记一次。
6. 报完赛或许可作废后，投手才能再领新许可。
"""


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        init_db(seed=True)
        yield

    app = FastAPI(
        title="少年棒球联赛投手登板核准",
        description=DESCRIPTION,
        version="1.0.0",
        lifespan=lifespan,
    )
    register_exception_handlers(app)
    app.include_router(catalog.router)
    app.include_router(reports.router)
    app.include_router(approvals.router)

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/docs")

    @app.get("/health", tags=["系统"])
    def health() -> dict:
        return {"status": "ok"}

    return app


app = create_app()
