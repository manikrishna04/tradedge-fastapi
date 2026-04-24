from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.health import router as health_router
from app.api.routes.xflow import router as xflow_router
from app.core.config import get_settings
from app.services.xflow_client import XflowApiError


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(XflowApiError)
    async def handle_xflow_error(_: Request, exc: XflowApiError) -> JSONResponse:
        first_error = ((exc.details or {}).get("errors") or [{}])[0]
        code = first_error.get("code") if isinstance(first_error, dict) else None
        return JSONResponse(
            status_code=exc.status,
            content={
                "code": code,
                "message": exc.message,
                "status": exc.status,
                "details": exc.details,
            },
        )

    @app.exception_handler(ValueError)
    async def handle_value_error(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"message": str(exc)})

    @app.get("/")
    async def root() -> dict[str, str]:
        return {"service": settings.app_name, "status": "ok"}

    app.include_router(health_router)
    app.include_router(xflow_router, prefix=settings.api_prefix)
    return app


app = create_app()
