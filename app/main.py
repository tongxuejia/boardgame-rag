"""FastAPI 应用入口。"""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.games import router as games_router
from app.api.query import router as query_router
from app.api.uploads import router as uploads_router
from app.config import Settings, get_settings
from app.errors import AppError
from app.logging_setup import configure_logging, request_id_ctx
from app.services import Services, build_services

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
logger = logging.getLogger("app.http")


def _route_template(request: Request) -> str:
    """记录路由模板而不是原始路径，避免确认令牌写入日志。"""
    route = request.scope.get("route")
    return getattr(route, "path", None) or request.url.path


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # 配置校验失败或依赖装配失败会在这里抛出，进程启动失败并输出明确错误。
        active_settings = settings or get_settings()
        configure_logging(active_settings.logs_dir)
        active_services = services or build_services(active_settings)
        app.state.settings = active_settings
        app.state.services = active_services
        try:
            yield
        finally:
            active_services.shutdown()

    app = FastAPI(title="桌游规则 RAG", version="0.1.0", lifespan=lifespan)
    app.include_router(uploads_router)
    app.include_router(games_router)
    app.include_router(query_router)

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        token = request_id_ctx.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "http_request_failed",
                extra={
                    "event": "http_request_failed",
                    "method": request.method,
                    "path": _route_template(request),
                    "duration_ms": int((time.perf_counter() - started) * 1000),
                },
            )
            request_id_ctx.reset(token)
            raise
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "http_request",
            extra={
                "event": "http_request",
                "method": request.method,
                "path": _route_template(request),
                "status_code": response.status_code,
                "duration_ms": int((time.perf_counter() - started) * 1000),
            },
        )
        request_id_ctx.reset(token)
        return response

    if WEB_DIR.exists():
        app.mount("/web", StaticFiles(directory=WEB_DIR), name="web")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(WEB_DIR / "index.html")

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        content = {"code": exc.code.value, "message": exc.message}
        content.update(exc.details)
        return JSONResponse(status_code=exc.status_code, content=content)

    @app.get("/health/live")
    def liveness() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    def readiness(request: Request) -> dict[str, object]:
        services = request.app.state.services
        return {
            "status": "ok",
            "checks": {
                "config": "ok",
                "games": len(services.games.list_games()),
                "vector_store": "ok",
                "embedding": "ok",
            },
        }

    return app


app = create_app()
