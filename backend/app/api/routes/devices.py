from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_app_settings,
    get_client_ip,
    get_db,
    get_rate_limiter,
    require_web_session,
    require_web_session_with_csrf,
)
from app.api.schemas import (
    CreatePairingCodeRequest,
    DeviceListResponse,
    DeviceSummaryResponse,
    PairDeviceRequest,
    PairDeviceResponse,
    PairingCodeCreatedResponse,
    PairingCodeListResponse,
    PairingCodeSummaryResponse,
)
from app.application.device_service import (
    create_pairing_code,
    list_devices,
    list_pairing_codes,
    pair_device,
    revoke_device,
    revoke_pairing_code,
)
from app.core.config import SERVER_CAPABILITIES, Settings
from app.core.errors import AppError
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import ensure_utc, utc_now
from app.infrastructure.db.models.auth import Device, OwnerAccount, PairingCode, WebSession

router = APIRouter(prefix="/devices", tags=["Devices"])


def _pairing_status(record: PairingCode) -> str:
    if record.consumed_at is not None:
        return "consumed"
    if record.revoked:
        return "revoked"
    if ensure_utc(record.expires_at) <= utc_now():
        return "expired"
    return "active"


def _to_pairing_summary(record: PairingCode) -> PairingCodeSummaryResponse:
    return PairingCodeSummaryResponse(
        id=record.id,
        label=record.label,
        status=_pairing_status(record),  # type: ignore[arg-type]
        expiresAt=ensure_utc(record.expires_at),
        createdAt=ensure_utc(record.created_at),
        consumedAt=ensure_utc(record.consumed_at) if record.consumed_at else None,
    )


def _to_device_summary(device: Device) -> DeviceSummaryResponse:
    return DeviceSummaryResponse(
        id=device.id,
        name=device.name,
        platform=device.platform,
        protocolVersion=device.protocol_version,
        status="revoked" if device.revoked_at is not None else "active",
        pairedAt=ensure_utc(device.paired_at),
        lastSeenAt=ensure_utc(device.last_seen_at) if device.last_seen_at else None,
        lastSyncAt=ensure_utc(device.last_sync_at) if device.last_sync_at else None,
        lastCursor=str(device.last_cursor) if device.last_cursor is not None else None,
        revokedAt=ensure_utc(device.revoked_at) if device.revoked_at else None,
    )


@router.get("/pairing-codes", response_model=PairingCodeListResponse)
def get_pairing_codes(
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
) -> PairingCodeListResponse:
    owner, _session = auth
    items = [_to_pairing_summary(item) for item in list_pairing_codes(db, owner.id)]
    return PairingCodeListResponse(items=items)


@router.post(
    "/pairing-codes",
    response_model=PairingCodeCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
def post_pairing_code(
    payload: CreatePairingCodeRequest | None = None,
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> PairingCodeCreatedResponse:
    owner, _session = auth
    req = payload or CreatePairingCodeRequest()
    record, raw_code = create_pairing_code(
        db,
        settings,
        owner=owner,
        label=req.label,
        ttl_seconds=req.ttlSeconds,
    )
    return PairingCodeCreatedResponse(
        id=record.id,
        code=raw_code,
        label=record.label,
        expiresAt=ensure_utc(record.expires_at),
        createdAt=ensure_utc(record.created_at),
    )


@router.delete("/pairing-codes/{code_id}", response_model=PairingCodeSummaryResponse)
def delete_pairing_code(
    code_id: str,
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
) -> PairingCodeSummaryResponse:
    owner, _session = auth
    record = revoke_pairing_code(db, owner.id, code_id)
    return _to_pairing_summary(record)


@router.post("/pair", response_model=PairDeviceResponse)
def post_pair_device(
    payload: PairDeviceRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
) -> PairDeviceResponse:
    client_ip = get_client_ip(request)
    allowed, retry_after = limiter.check_and_record(
        f"pair:{client_ip}",
        settings.pair_rate_limit_max,
        settings.pair_rate_limit_window_seconds,
    )
    if not allowed:
        raise AppError(
            status_code=429,
            code="RATE_LIMIT_EXCEEDED",
            message="Muitas tentativas de pareamento. Aguarde antes de tentar novamente.",
            details={"retryAfterSeconds": retry_after},
        )

    device, raw_token, dataset = pair_device(
        db,
        settings,
        pairing_code=payload.pairingCode,
        device_id=payload.deviceId,
        name=payload.name,
        platform=payload.platform,
        protocol_version=payload.protocolVersion,
        client_capabilities=payload.clientCapabilities,
    )
    return PairDeviceResponse(
        deviceId=device.id,
        token=raw_token,
        datasetId=dataset.dataset_id,
        epoch=dataset.epoch,
        protocolVersion=dataset.protocol_version,
        schemaVersion=dataset.schema_version,
        capabilities=list(SERVER_CAPABILITIES),
    )


@router.get("", response_model=DeviceListResponse)
def get_devices(
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
) -> DeviceListResponse:
    owner, _session = auth
    items = [_to_device_summary(device) for device in list_devices(db, owner.id)]
    return DeviceListResponse(items=items)


@router.post("/{device_id}/revoke", response_model=DeviceSummaryResponse)
def post_revoke_device(
    device_id: str,
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
) -> DeviceSummaryResponse:
    owner, _session = auth
    device = revoke_device(db, owner.id, device_id)
    return _to_device_summary(device)
