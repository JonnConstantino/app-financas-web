from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.dataset_service import ensure_dataset_state
from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import (
    ensure_utc,
    generate_opaque_token,
    generate_pairing_code,
    hash_token,
    normalize_pairing_code,
    utc_now,
)
from app.infrastructure.db.models.auth import Device, OwnerAccount, PairingCode
from app.infrastructure.db.models.sync import DatasetState


def create_pairing_code(
    db: Session,
    settings: Settings,
    *,
    owner: OwnerAccount,
    label: str | None,
    ttl_seconds: int | None,
) -> tuple[PairingCode, str]:
    effective_ttl = ttl_seconds if ttl_seconds is not None else settings.pairing_default_ttl_seconds
    if effective_ttl < 60 or effective_ttl > 900:
        raise AppError(
            status_code=422,
            code="INVALID_TTL",
            message="O tempo de validade do código deve estar entre 60 e 900 segundos.",
        )
    raw_code = generate_pairing_code()
    now = utc_now()
    record = PairingCode(
        id=str(uuid.uuid4()),
        owner_id=owner.id,
        code_hash=hash_token(raw_code),
        label=(label.strip()[:80] if label and label.strip() else None),
        created_at=now,
        expires_at=now + timedelta(seconds=effective_ttl),
        consumed_at=None,
        consumed_device_id=None,
        revoked=False,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record, raw_code


def list_pairing_codes(db: Session, owner_id: str) -> list[PairingCode]:
    return list(
        db.scalars(
            select(PairingCode)
            .where(PairingCode.owner_id == owner_id)
            .order_by(PairingCode.created_at.desc())
            .limit(20)
        )
    )


def revoke_pairing_code(db: Session, owner_id: str, code_id: str) -> PairingCode:
    record = db.scalar(
        select(PairingCode).where(PairingCode.id == code_id, PairingCode.owner_id == owner_id)
    )
    if record is None:
        raise AppError(
            status_code=404,
            code="PAIRING_CODE_NOT_FOUND",
            message="Código de pareamento não encontrado.",
        )
    if record.consumed_at is not None:
        raise AppError(
            status_code=409,
            code="PAIRING_CODE_ALREADY_USED",
            message="Este código de pareamento já foi utilizado.",
        )
    record.revoked = True
    db.commit()
    db.refresh(record)
    return record


def pair_device(
    db: Session,
    settings: Settings,
    *,
    pairing_code: str,
    device_id: str,
    name: str,
    platform: str,
    protocol_version: int,
    client_capabilities: list[str] | None = None,
) -> tuple[Device, str, DatasetState]:
    if protocol_version != settings.protocol_version:
        raise AppError(
            status_code=422,
            code="UNSUPPORTED_PROTOCOL_VERSION",
            message=f"Versão de protocolo não suportada. Esperado: {settings.protocol_version}.",
            details={"expectedProtocolVersion": settings.protocol_version},
        )
    try:
        parsed_uuid = str(uuid.UUID(device_id))
    except ValueError as exc:
        raise AppError(
            status_code=422,
            code="INVALID_DEVICE_ID",
            message="deviceId deve ser um UUID válido.",
        ) from exc

    clean_name = name.strip()
    if not clean_name or len(clean_name) > 100:
        raise AppError(
            status_code=422,
            code="INVALID_DEVICE_NAME",
            message="Informe um nome de dispositivo válido (1 a 100 caracteres).",
        )

    normalized_code = normalize_pairing_code(pairing_code)
    code_digest = hash_token(normalized_code)
    now = utc_now()

    code_record = db.scalar(select(PairingCode).where(PairingCode.code_hash == code_digest))
    if (
        code_record is None
        or code_record.revoked
        or code_record.consumed_at is not None
        or ensure_utc(code_record.expires_at) <= now
    ):
        raise AppError(
            status_code=401,
            code="INVALID_OR_EXPIRED_PAIRING_CODE",
            message="Código de pareamento inválido, expirado ou já utilizado.",
        )

    dataset = ensure_dataset_state(db, settings)
    raw_device_token = generate_opaque_token()
    token_digest = hash_token(raw_device_token)
    clean_platform = (platform.strip().lower() or "android")[:32]

    existing_device = db.get(Device, parsed_uuid)
    if existing_device is not None:
        if existing_device.owner_id != code_record.owner_id:
            raise AppError(
                status_code=403,
                code="DEVICE_OWNER_MISMATCH",
                message="Dispositivo não pertence ao proprietário atual.",
            )
        # Re-pairing an existing deviceId rotates its token cleanly
        normalized_caps = (
            sorted({c.strip() for c in client_capabilities if isinstance(c, str) and c.strip()})
            if client_capabilities is not None
            else None
        )
        existing_device.name = clean_name
        existing_device.platform = clean_platform
        existing_device.protocol_version = protocol_version
        existing_device.capabilities_json = normalized_caps
        existing_device.token_hash = token_digest
        existing_device.paired_at = now
        existing_device.last_seen_at = now
        existing_device.revoked_at = None
        device = existing_device
    else:
        normalized_caps = (
            sorted({c.strip() for c in client_capabilities if isinstance(c, str) and c.strip()})
            if client_capabilities is not None
            else None
        )
        device = Device(
            id=parsed_uuid,
            owner_id=code_record.owner_id,
            name=clean_name,
            platform=clean_platform,
            protocol_version=protocol_version,
            capabilities_json=normalized_caps,
            token_hash=token_digest,
            paired_at=now,
            last_seen_at=now,
            last_sync_at=None,
            last_cursor=None,
            revoked_at=None,
        )
        db.add(device)
        db.flush()

    code_record.consumed_at = now
    code_record.consumed_device_id = device.id
    db.commit()
    db.refresh(device)
    return device, raw_device_token, dataset


def resolve_device_by_bearer(db: Session, raw_token: str | None) -> Device:
    if not raw_token:
        raise AppError(
            status_code=401,
            code="MISSING_DEVICE_TOKEN",
            message="Credencial de dispositivo ausente.",
        )
    token_digest = hash_token(raw_token)
    device = db.scalar(select(Device).where(Device.token_hash == token_digest))
    if device is None:
        raise AppError(
            status_code=401,
            code="INVALID_DEVICE_TOKEN",
            message="Credencial de dispositivo inválida.",
        )
    if device.revoked_at is not None:
        raise AppError(
            status_code=401,
            code="DEVICE_TOKEN_REVOKED",
            message="Este dispositivo foi revogado. Pareie novamente para voltar a sincronizar.",
        )
    device.last_seen_at = utc_now()
    db.commit()
    return device


def list_devices(db: Session, owner_id: str) -> list[Device]:
    return list(
        db.scalars(
            select(Device)
            .where(Device.owner_id == owner_id)
            .order_by(Device.paired_at.desc())
        )
    )


def revoke_device(db: Session, owner_id: str, device_id: str) -> Device:
    device = db.scalar(select(Device).where(Device.id == device_id, Device.owner_id == owner_id))
    if device is None:
        raise AppError(
            status_code=404,
            code="DEVICE_NOT_FOUND",
            message="Dispositivo não encontrado.",
        )
    if device.revoked_at is None:
        device.revoked_at = utc_now()
        db.commit()
        db.refresh(device)
    return device
