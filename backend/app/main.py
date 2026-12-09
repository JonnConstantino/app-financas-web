from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes import auth, backup, devices, exports, finance, health, sync
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.infrastructure.db.session import build_engine, build_session_factory

logger = logging.getLogger("financas.api")


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    details: dict[str, Any] | list[Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "message": message,
            "details": details,
            "requestId": request_id,
        },
        headers=headers,
    )


def create_app(
    settings: Settings | None = None,
    engine: Engine | None = None,
) -> FastAPI:
    effective_settings = settings or get_settings()
    db_engine = engine or build_engine(effective_settings.database_url)

    app = FastAPI(
        title="Meu App de Finanças — API Local",
        version="1.0.0",
        docs_url="/api/v1/docs" if effective_settings.app_env == "development" else None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json" if effective_settings.app_env == "development" else None,
    )

    app.state.settings = effective_settings
    app.state.engine = db_engine
    app.state.session_factory = build_session_factory(db_engine)
    app.state.rate_limiter = SlidingWindowRateLimiter()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(effective_settings.trusted_origins()),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token", "Authorization", "Idempotency-Key"],
    )

    @app.middleware("http")
    async def request_context_and_security_headers(request: Request, call_next: Any) -> Any:
        request_id = f"req_{uuid.uuid4().hex[:12]}"
        request.state.request_id = request_id

        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > effective_settings.max_request_body_bytes:
                    return _error_response(
                        status_code=413,
                        code="PAYLOAD_TOO_LARGE",
                        message="Tamanho do payload excede o limite máximo permitido.",
                        details={"maxBytes": effective_settings.max_request_body_bytes},
                        request_id=request_id,
                    )
            except ValueError:
                return _error_response(
                    status_code=400,
                    code="INVALID_CONTENT_LENGTH",
                    message="Cabeçalho Content-Length inválido.",
                    request_id=request_id,
                )

        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", f"req_{uuid.uuid4().hex[:12]}")
        headers: dict[str, str] | None = None
        if exc.status_code == 429 and isinstance(exc.details, dict) and "retryAfterSeconds" in exc.details:
            headers = {"Retry-After": str(exc.details["retryAfterSeconds"])}
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
            request_id=request_id,
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", f"req_{uuid.uuid4().hex[:12]}")
        safe_errors = [
            {"loc": list(err.get("loc", [])), "msg": err.get("msg", "Inválido"), "type": err.get("type", "")}
            for err in exc.errors()
        ]
        return _error_response(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Os dados enviados são inválidos.",
            details=safe_errors,
            request_id=request_id,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        request_id = getattr(request.state, "request_id", f"req_{uuid.uuid4().hex[:12]}")
        return _error_response(
            status_code=exc.status_code,
            code=f"HTTP_{exc.status_code}",
            message=str(exc.detail) if exc.detail else "Erro na requisição.",
            request_id=request_id,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", f"req_{uuid.uuid4().hex[:12]}")
        # Never log payloads, tokens or secrets; log only exception type and requestId
        logger.error("Unhandled server error requestId=%s type=%s", request_id, type(exc).__name__)
        return _error_response(
            status_code=500,
            code="INTERNAL_SERVER_ERROR",
            message="Ocorreu um erro interno inesperado no servidor.",
            request_id=request_id,
        )

    api_prefix = "/api/v1"
    app.include_router(health.router, prefix=api_prefix)
    app.include_router(auth.router, prefix=api_prefix)
    app.include_router(devices.router, prefix=api_prefix)
    app.include_router(sync.router, prefix=api_prefix)
    app.include_router(finance.router, prefix=api_prefix)
    app.include_router(backup.router, prefix=api_prefix)
    app.include_router(exports.router, prefix=api_prefix)

    return app


app = create_app()
