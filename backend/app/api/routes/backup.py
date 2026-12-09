from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_db, require_web_session_with_csrf
from app.application.backup_service import (
    export_portable_backup,
    preview_portable_backup,
    restore_portable_backup,
)
from app.core.config import Settings
from app.core.errors import AppError
from app.infrastructure.db.models.auth import OwnerAccount, WebSession

router = APIRouter(prefix="/backup", tags=["Backup"])


class BackupExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str | None = None
    allowUnencrypted: bool = False


class BackupPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    backupContentBase64: str
    password: str | None = None


class BackupRestoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    backupContentBase64: str
    password: str | None = None
    confirmReplace: bool = False
    revokeAllDevices: bool = False


def _decode_b64(raw_b64: str) -> bytes:
    try:
        return base64.b64decode(raw_b64, validate=True)
    except Exception as exc:
        raise AppError(
            status_code=422,
            code="INVALID_BASE64",
            message="Conteúdo de backup em base64 inválido.",
        ) from exc


@router.post("/export")
def post_backup_export(
    body: BackupExportRequest,
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
) -> Response:
    raw_bytes = export_portable_backup(
        db,
        password=body.password,
        allow_unencrypted=body.allowUnencrypted,
    )
    return Response(
        content=raw_bytes,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="financas-backup-v1.json"'},
    )


@router.post("/preview")
def post_backup_preview(
    body: BackupPreviewRequest,
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
) -> dict[str, Any]:
    owner, _session = auth
    return preview_portable_backup(
        _decode_b64(body.backupContentBase64),
        password=body.password,
        timezone_name=owner.financial_timezone,
    )


@router.post("/restore")
def post_backup_restore(
    body: BackupRestoreRequest,
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    return restore_portable_backup(
        db,
        settings,
        owner_id=owner.id,
        raw_bytes=_decode_b64(body.backupContentBase64),
        password=body.password,
        confirm_replace=body.confirmReplace,
        revoke_all_devices=body.revokeAllDevices,
        timezone_name=owner.financial_timezone,
    )
