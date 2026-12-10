from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import (
    get_app_settings,
    get_client_ip,
    get_db,
    get_rate_limiter,
    require_web_session_with_csrf,
    verify_trusted_origin,
)
from app.api.schemas import (
    DatasetSummaryResponse,
    LoginRequest,
    OwnerProfileResponse,
    PasswordChangeRequest,
    ProfileUpdateRequest,
    SessionStatusResponse,
)
from app.application.auth_service import (
    authenticate_owner_and_create_session,
    change_owner_password,
    get_primary_owner,
    resolve_active_web_session,
    revoke_all_sessions,
    revoke_session,
    update_owner_profile,
)
from app.application.dataset_service import ensure_dataset_state
from app.core.config import SERVER_CAPABILITIES, Settings
from app.core.errors import AppError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import ensure_utc
from app.infrastructure.db.models.auth import OwnerAccount, WebSession

router = APIRouter(prefix="/auth", tags=["Auth"])


def _to_owner_profile(owner: OwnerAccount) -> OwnerProfileResponse:
    return OwnerProfileResponse(
        id=owner.id,
        username=owner.username,
        displayName=owner.display_name,
        financialTimezone=owner.financial_timezone,
        createdAt=ensure_utc(owner.created_at),
        updatedAt=ensure_utc(owner.updated_at),
    )


def _set_auth_cookies(response: Response, settings: Settings, session_token: str, csrf_token: str) -> None:
    max_age = settings.session_ttl_hours * 3600
    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    response.delete_cookie(key=settings.csrf_cookie_name, path="/")


@router.get("/session", response_model=SessionStatusResponse)
def get_session_status(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> SessionStatusResponse:
    owner_exists = get_primary_owner(db) is not None
    raw_token = request.cookies.get(settings.session_cookie_name)
    resolved = resolve_active_web_session(db, raw_token)
    if resolved is None:
        return SessionStatusResponse(
            authenticated=False,
            ownerInitialized=owner_exists,
            csrfToken=None,
            owner=None,
            dataset=None,
        )

    owner, session = resolved
    dataset = ensure_dataset_state(db, settings)
    return SessionStatusResponse(
        authenticated=True,
        ownerInitialized=True,
        csrfToken=session.csrf_token,
        owner=_to_owner_profile(owner),
        dataset=DatasetSummaryResponse(
            datasetId=dataset.dataset_id,
            epoch=dataset.epoch,
            protocolVersion=dataset.protocol_version,
            schemaVersion=dataset.schema_version,
            initialized=dataset.initialized,
            currentCursor=str(dataset.current_cursor),
            capabilities=list(SERVER_CAPABILITIES),
        ),
    )


@router.post("/login", response_model=SessionStatusResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    _origin_ok: None = Depends(verify_trusted_origin),
) -> SessionStatusResponse:
    client_ip = get_client_ip(request)
    allowed, retry_after = limiter.check_and_record(
        f"login:{client_ip}",
        settings.login_rate_limit_max,
        settings.login_rate_limit_window_seconds,
    )
    if not allowed:
        raise AppError(
            status_code=429,
            code="RATE_LIMIT_EXCEEDED",
            message="Muitas tentativas de login. Aguarde antes de tentar novamente.",
            details={"retryAfterSeconds": retry_after},
        )

    owner, session, raw_session_token = authenticate_owner_and_create_session(
        db,
        settings,
        username=payload.username,
        password=payload.password,
        user_agent=request.headers.get("user-agent"),
        ip_address=client_ip,
    )
    dataset = ensure_dataset_state(db, settings)
    _set_auth_cookies(response, settings, raw_session_token, session.csrf_token)

    return SessionStatusResponse(
        authenticated=True,
        ownerInitialized=True,
        csrfToken=session.csrf_token,
        owner=_to_owner_profile(owner),
        dataset=DatasetSummaryResponse(
            datasetId=dataset.dataset_id,
            epoch=dataset.epoch,
            protocolVersion=dataset.protocol_version,
            schemaVersion=dataset.schema_version,
            initialized=dataset.initialized,
            currentCursor=str(dataset.current_cursor),
            capabilities=list(SERVER_CAPABILITIES),
        ),
    )


@router.post("/logout")
def logout(
    response: Response,
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, bool]:
    _owner, session = auth
    revoke_session(db, session)
    _clear_auth_cookies(response, settings)
    return {"ok": True}


@router.post("/logout-all")
def logout_all(
    response: Response,
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, int | bool]:
    owner, _session = auth
    revoked = revoke_all_sessions(db, owner.id)
    _clear_auth_cookies(response, settings)
    return {"ok": True, "revokedSessions": revoked}


@router.post("/password")
def change_password(
    payload: PasswordChangeRequest,
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    owner, session = auth
    change_owner_password(
        db,
        owner=owner,
        current_session=session,
        current_password=payload.currentPassword,
        new_password=payload.newPassword,
    )
    return {"ok": True}


@router.patch("/profile", response_model=OwnerProfileResponse)
def patch_profile(
    payload: ProfileUpdateRequest,
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
) -> OwnerProfileResponse:
    owner, _session = auth
    updated = update_owner_profile(
        db,
        owner=owner,
        display_name=payload.displayName,
        financial_timezone=payload.financialTimezone,
    )
    return _to_owner_profile(updated)
