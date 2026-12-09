from __future__ import annotations

import uuid
from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import (
    ensure_utc,
    generate_opaque_token,
    hash_password,
    hash_token,
    needs_password_rehash,
    utc_now,
    validate_password_policy,
    verify_password,
)
from app.infrastructure.db.models.auth import OwnerAccount, WebSession


def get_primary_owner(db: Session) -> OwnerAccount | None:
    return db.scalar(select(OwnerAccount).order_by(OwnerAccount.created_at.asc()).limit(1))


def create_owner_account(
    db: Session,
    *,
    username: str,
    display_name: str,
    password: str,
    financial_timezone: str = "America/Sao_Paulo",
) -> OwnerAccount:
    clean_user = username.strip().lower()
    clean_display = display_name.strip()
    if len(clean_user) < 2 or len(clean_user) > 64:
        raise ValueError("Nome de usuário deve ter entre 2 e 64 caracteres.")
    if not clean_display or len(clean_display) > 100:
        raise ValueError("Nome de exibição inválido.")
    try:
        ZoneInfo(financial_timezone)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Fuso horário inválido: {financial_timezone}") from exc

    existing = get_primary_owner(db)
    if existing is not None:
        raise ValueError(f"Já existe um proprietário configurado ('{existing.username}').")

    now = utc_now()
    owner = OwnerAccount(
        id=str(uuid.uuid4()),
        username=clean_user,
        display_name=clean_display,
        password_hash=hash_password(password),
        financial_timezone=financial_timezone,
        created_at=now,
        updated_at=now,
    )
    db.add(owner)
    db.commit()
    db.refresh(owner)
    return owner


def reset_owner_password_cli(db: Session, *, username: str, new_password: str) -> OwnerAccount:
    owner = db.scalar(select(OwnerAccount).where(OwnerAccount.username == username.strip().lower()))
    if owner is None:
        raise ValueError("Proprietário não encontrado.")
    now = utc_now()
    owner.password_hash = hash_password(new_password)
    owner.updated_at = now
    db.execute(
        update(WebSession)
        .where(WebSession.owner_id == owner.id, WebSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.commit()
    db.refresh(owner)
    return owner


def authenticate_owner_and_create_session(
    db: Session,
    settings: Settings,
    *,
    username: str,
    password: str,
    user_agent: str | None,
    ip_address: str | None,
) -> tuple[OwnerAccount, WebSession, str]:
    clean_user = username.strip().lower()
    owner = db.scalar(select(OwnerAccount).where(OwnerAccount.username == clean_user))
    if owner is None or not verify_password(owner.password_hash, password):
        raise AppError(
            status_code=401,
            code="INVALID_CREDENTIALS",
            message="Usuário ou senha inválidos.",
        )

    now = utc_now()
    if needs_password_rehash(owner.password_hash):
        owner.password_hash = hash_password(password)
        owner.updated_at = now

    raw_session_token = generate_opaque_token()
    csrf_token = generate_opaque_token()
    session = WebSession(
        id=str(uuid.uuid4()),
        owner_id=owner.id,
        token_hash=hash_token(raw_session_token),
        csrf_token=csrf_token,
        user_agent=(user_agent or "")[:255] or None,
        ip_address=(ip_address or "")[:64] or None,
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(hours=settings.session_ttl_hours),
        revoked_at=None,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return owner, session, raw_session_token


def resolve_active_web_session(db: Session, raw_token: str | None) -> tuple[OwnerAccount, WebSession] | None:
    if not raw_token:
        return None
    token_digest = hash_token(raw_token)
    session = db.scalar(select(WebSession).where(WebSession.token_hash == token_digest))
    if session is None or session.revoked_at is not None:
        return None
    now = utc_now()
    if ensure_utc(session.expires_at) <= now:
        return None
    owner = db.get(OwnerAccount, session.owner_id)
    if owner is None:
        return None
    session.last_seen_at = now
    db.commit()
    return owner, session


def revoke_session(db: Session, session: WebSession) -> None:
    session.revoked_at = utc_now()
    db.commit()


def revoke_all_sessions(db: Session, owner_id: str, *, except_session_id: str | None = None) -> int:
    now = utc_now()
    stmt = update(WebSession).where(WebSession.owner_id == owner_id, WebSession.revoked_at.is_(None))
    if except_session_id is not None:
        stmt = stmt.where(WebSession.id != except_session_id)
    result = db.execute(stmt.values(revoked_at=now))
    db.commit()
    return int(result.rowcount or 0)


def change_owner_password(
    db: Session,
    *,
    owner: OwnerAccount,
    current_session: WebSession,
    current_password: str,
    new_password: str,
) -> None:
    if not verify_password(owner.password_hash, current_password):
        raise AppError(
            status_code=401,
            code="INVALID_CURRENT_PASSWORD",
            message="A senha atual informada está incorreta.",
        )
    try:
        validate_password_policy(new_password)
    except ValueError as exc:
        raise AppError(
            status_code=422,
            code="WEAK_PASSWORD",
            message=str(exc),
        ) from exc

    now = utc_now()
    owner.password_hash = hash_password(new_password)
    owner.updated_at = now
    # Revoke all OTHER web sessions on password rotation
    db.execute(
        update(WebSession)
        .where(
            WebSession.owner_id == owner.id,
            WebSession.id != current_session.id,
            WebSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    db.commit()


def update_owner_profile(
    db: Session,
    *,
    owner: OwnerAccount,
    display_name: str | None,
    financial_timezone: str | None,
) -> OwnerAccount:
    if display_name is not None:
        clean = display_name.strip()
        if not clean or len(clean) > 100:
            raise AppError(
                status_code=422,
                code="INVALID_DISPLAY_NAME",
                message="Informe um nome de exibição entre 1 e 100 caracteres.",
            )
        owner.display_name = clean

    if financial_timezone is not None:
        tz = financial_timezone.strip()
        try:
            ZoneInfo(tz)
        except ZoneInfoNotFoundError as exc:
            raise AppError(
                status_code=422,
                code="INVALID_TIMEZONE",
                message=f"Fuso horário não reconhecido: {tz}.",
            ) from exc
        owner.financial_timezone = tz

    owner.updated_at = utc_now()
    db.commit()
    db.refresh(owner)
    return owner
