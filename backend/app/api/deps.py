from __future__ import annotations

from collections.abc import Generator
from urllib.parse import urlparse

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.application.auth_service import resolve_active_web_session
from app.application.device_service import resolve_device_by_bearer
from app.core.config import Settings
from app.core.errors import AppError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import constant_time_equals
from app.infrastructure.db.models.auth import Device, OwnerAccount, WebSession


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_rate_limiter(request: Request) -> SlidingWindowRateLimiter:
    return request.app.state.rate_limiter


def get_db(request: Request) -> Generator[Session, None, None]:
    session_factory = request.app.state.session_factory
    db: Session = session_factory()
    try:
        yield db
    finally:
        db.close()


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        # Use rightmost non-empty hop appended by the trusted reverse proxy (Caddy),
        # preventing LAN clients from bypassing rate limits via spoofed leftmost X-Forwarded-For values.
        hops = [part.strip() for part in forwarded.split(",") if part.strip()]
        if hops:
            return hops[-1]
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def verify_trusted_origin(request: Request, settings: Settings = Depends(get_app_settings)) -> None:
    """Enforces same-origin protection for cookie-authenticated browser mutations."""
    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    trusted = settings.trusted_origins()

    if origin is not None:
        normalized = origin.strip().rstrip("/")
        if normalized not in trusted:
            raise AppError(
                status_code=403,
                code="UNTRUSTED_ORIGIN",
                message="Origem da requisição não autorizada.",
            )
        return

    if referer is not None:
        parsed = urlparse(referer)
        ref_origin = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
        if ref_origin not in trusted:
            raise AppError(
                status_code=403,
                code="UNTRUSTED_ORIGIN",
                message="Origem (Referer) não autorizada.",
            )
        return

    raise AppError(
        status_code=403,
        code="MISSING_ORIGIN",
        message="Cabeçalho Origin obrigatório para operações mutáveis da web.",
    )


def require_web_session(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> tuple[OwnerAccount, WebSession]:
    raw_token = request.cookies.get(settings.session_cookie_name)
    resolved = resolve_active_web_session(db, raw_token)
    if resolved is None:
        raise AppError(
            status_code=401,
            code="UNAUTHENTICATED",
            message="Sessão ausente ou expirada. Faça login novamente.",
        )
    return resolved


def require_web_session_with_csrf(
    request: Request,
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    settings: Settings = Depends(get_app_settings),
    _origin_ok: None = Depends(verify_trusted_origin),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
) -> tuple[OwnerAccount, WebSession]:
    _owner, session = auth
    csrf_cookie = request.cookies.get(settings.csrf_cookie_name)
    if (
        not x_csrf_token
        or not csrf_cookie
        or not constant_time_equals(x_csrf_token, session.csrf_token)
        or not constant_time_equals(csrf_cookie, session.csrf_token)
    ):
        raise AppError(
            status_code=403,
            code="CSRF_VALIDATION_FAILED",
            message="Falha na validação CSRF. Recarregue a página e tente novamente.",
        )
    return auth


def require_device_auth(
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: Session = Depends(get_db),
) -> Device:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError(
            status_code=401,
            code="MISSING_DEVICE_TOKEN",
            message="Cabeçalho Authorization Bearer obrigatório para sincronização.",
        )
    raw_token = authorization[7:].strip()
    return resolve_device_by_bearer(db, raw_token)
