from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_db, require_device_auth
from app.api.schemas import SyncStatusResponse
from app.application.dataset_service import ensure_dataset_state
from app.application.sync_service import (
    bootstrap_dataset,
    get_persisted_operation,
    pull_commits,
    push_operations,
    report_conflict,
)
from app.core.config import SERVER_CAPABILITIES, Settings
from app.core.security import utc_now
from app.infrastructure.db.models.auth import Device

router = APIRouter(prefix="/sync", tags=["Sync"])


class ExpectedRevisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str
    id: str
    revision: str


class SyncOperationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operationId: str
    commandVersion: int = 1
    command: str
    dependsOn: list[str] = Field(default_factory=list)
    expectedRevisions: list[ExpectedRevisionIn] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)


class SyncPushIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    protocolVersion: int
    datasetId: str
    epoch: str
    deviceId: str
    operations: list[SyncOperationIn] = Field(min_length=1, max_length=100)


class SyncBootstrapIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    protocolVersion: int
    mode: Literal["seed", "join"]
    datasetId: str
    epoch: str
    operationId: str
    snapshot: dict[str, Any] | None = None


class ReportedConflictIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operationId: str
    entityType: str
    entityId: str
    command: str
    expectedRevision: str | None = None
    serverRevision: str | None = None
    summary: str = Field(min_length=1, max_length=300)
    resolved: bool = False


@router.get("/status", response_model=SyncStatusResponse)
def get_sync_status(
    _device: Device = Depends(require_device_auth),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> SyncStatusResponse:
    dataset = ensure_dataset_state(db, settings)
    return SyncStatusResponse(
        service="financas",
        protocolVersion=dataset.protocol_version,
        schemaVersion=dataset.schema_version,
        datasetId=dataset.dataset_id,
        epoch=dataset.epoch,
        initialized=dataset.initialized,
        currentCursor=str(dataset.current_cursor),
        serverTimeUtc=utc_now(),
        capabilities=list(SERVER_CAPABILITIES),
    )


@router.post("/bootstrap")
def post_sync_bootstrap(
    body: SyncBootstrapIn,
    device: Device = Depends(require_device_auth),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return bootstrap_dataset(
        db,
        settings,
        device=device,
        protocol_version=body.protocolVersion,
        mode=body.mode,
        dataset_id=body.datasetId,
        epoch=body.epoch,
        operation_id=body.operationId,
        snapshot=body.snapshot,
    )


@router.post("/push")
def post_sync_push(
    body: SyncPushIn,
    request: Request,
    device: Device = Depends(require_device_auth),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    request_id = getattr(request.state, "request_id", "req_unknown")
    return push_operations(
        db,
        settings,
        device=device,
        protocol_version=body.protocolVersion,
        dataset_id=body.datasetId,
        epoch=body.epoch,
        device_id=body.deviceId,
        operations=[op.model_dump() for op in body.operations],
        request_id=request_id,
    )


@router.get("/pull")
def get_sync_pull(
    cursor: str = Query(..., description="Último cursor aplicado pelo cliente (exclusivo)"),
    limit: int = Query(default=50, ge=1, le=200),
    datasetId: str = Query(...),
    epoch: str = Query(...),
    device: Device = Depends(require_device_auth),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return pull_commits(
        db,
        settings,
        device=device,
        cursor_str=cursor,
        limit=limit,
        dataset_id=datasetId,
        epoch=epoch,
    )


@router.get("/operations/{operation_id}")
def get_sync_operation(
    operation_id: str,
    _device: Device = Depends(require_device_auth),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return get_persisted_operation(db, settings, operation_id)


@router.post("/conflicts")
def post_sync_conflict(
    body: ReportedConflictIn,
    device: Device = Depends(require_device_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return report_conflict(
        db,
        device=device,
        operation_id=body.operationId,
        entity_type=body.entityType,
        entity_id=body.entityId,
        command=body.command,
        expected_revision=body.expectedRevision,
        server_revision=body.serverRevision,
        summary=body.summary,
        resolved=body.resolved,
    )
