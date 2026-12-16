from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.command_executor import execute_operation, lock_dataset_state
from app.application.dataset_service import ensure_dataset_state
from app.application.snapshot_mapper import (
    fmt_utc,
    replace_financial_tables_in_transaction,
    serialize_db_snapshot_for_sync,
    sync_snapshot_dict_to_domain,
)
from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import utc_now
from app.domain.finance.backup_codec import validate_snapshot_integrity
from app.infrastructure.db.models.auth import Device
from app.infrastructure.db.models.finance import (
    CreditAdjustmentRecord,
    CreditInstallmentAnticipationRecord,
    LoanAdjustmentRecord,
    LoanInstallmentAnticipationRecord,
    LoanPaymentRecord,
)
from app.infrastructure.db.models.sync import (
    EntityRevision,
    ReportedConflict,
    SyncCommit,
    SyncCommitChange,
    SyncOperation,
)


CREDIT_ANTICIPATION_CAPABILITY = "credit_purchase.installment_anticipation.v1"
LOAN_ANTICIPATION_CAPABILITY = "loan.partial_anticipation.v1"

CREDIT_ANTICIPATION_ENTITY_TYPES = frozenset(
    {
        "credit_installment_anticipation",
        "credit_installment_anticipation_item",
    }
)
LOAN_ANTICIPATION_ENTITY_TYPES = frozenset(
    {
        "loan_installment_anticipation",
        "loan_installment_anticipation_item",
    }
)


def normalize_client_capabilities(capabilities: list[str] | None) -> list[str] | None:
    if capabilities is None:
        return None
    return sorted({c.strip() for c in capabilities if isinstance(c, str) and c.strip()})


def update_device_capabilities_if_provided(
    db: Session,
    device: Device,
    client_capabilities: list[str] | None,
) -> None:
    if client_capabilities is None:
        return
    normalized = normalize_client_capabilities(client_capabilities)
    if device.capabilities_json != normalized:
        device.capabilities_json = normalized
        db.flush()


def get_required_capabilities_for_dataset(db: Session) -> list[str]:
    required: list[str] = []
    has_credit_ant = (
        db.scalar(select(CreditInstallmentAnticipationRecord.id).limit(1)) is not None
        or db.scalar(
            select(CreditAdjustmentRecord.id)
            .where(CreditAdjustmentRecord.kind == "ANTICIPATION_DISCOUNT")
            .limit(1)
        )
        is not None
    )
    if has_credit_ant:
        required.append(CREDIT_ANTICIPATION_CAPABILITY)

    has_loan_ant = (
        db.scalar(select(LoanInstallmentAnticipationRecord.id).limit(1)) is not None
        or db.scalar(
            select(LoanPaymentRecord.id)
            .where(LoanPaymentRecord.settlement_group_id.is_not(None))
            .limit(1)
        )
        is not None
        or db.scalar(
            select(LoanAdjustmentRecord.id)
            .where(LoanAdjustmentRecord.settlement_group_id.is_not(None))
            .limit(1)
        )
        is not None
    )
    if has_loan_ant:
        required.append(LOAN_ANTICIPATION_CAPABILITY)
    return sorted(required)


def _required_capabilities_for_sync_snapshot(snapshot: dict[str, Any]) -> list[str]:
    required: set[str] = set()
    if (
        snapshot.get("creditInstallmentAnticipations")
        or snapshot.get("creditInstallmentAnticipationItems")
        or any(
            isinstance(adj, dict) and adj.get("kind") == "ANTICIPATION_DISCOUNT"
            for adj in (snapshot.get("creditAdjustments") or [])
        )
    ):
        required.add(CREDIT_ANTICIPATION_CAPABILITY)

    if (
        snapshot.get("loanInstallmentAnticipations")
        or snapshot.get("loanInstallmentAnticipationItems")
        or any(
            isinstance(item, dict) and item.get("settlementGroupId")
            for item in (snapshot.get("loanPayments") or [])
        )
        or any(
            isinstance(item, dict) and item.get("settlementGroupId")
            for item in (snapshot.get("loanAdjustments") or [])
        )
    ):
        required.add(LOAN_ANTICIPATION_CAPABILITY)
    return sorted(required)


def _required_capabilities_for_changes(changes_rows: list[SyncCommitChange]) -> list[str]:
    required: set[str] = set()
    for ch in changes_rows:
        data = ch.data_json if isinstance(ch.data_json, dict) else {}
        if ch.entity_type in CREDIT_ANTICIPATION_ENTITY_TYPES or (
            ch.entity_type == "credit_adjustment" and data.get("kind") == "ANTICIPATION_DISCOUNT"
        ):
            required.add(CREDIT_ANTICIPATION_CAPABILITY)
        if ch.entity_type in LOAN_ANTICIPATION_ENTITY_TYPES or (
            ch.entity_type in ("loan_payment", "loan_adjustment") and bool(data.get("settlementGroupId"))
        ):
            required.add(LOAN_ANTICIPATION_CAPABILITY)
    return sorted(required)


def _require_device_capabilities(device: Device, required_caps: list[str], *, context: str) -> None:
    if not required_caps:
        return
    device_caps = set(device.capabilities_json) if isinstance(device.capabilities_json, list) else set()
    missing = [cap for cap in required_caps if cap not in device_caps]
    if missing:
        raise AppError(
            status_code=409,
            code="CLIENT_UPGRADE_REQUIRED",
            message=(
                "Versão do aplicativo incompatível com antecipação de parcelas existente ou enviada. "
                "Atualize o aplicativo Android para continuar sincronizando com segurança."
            ),
            details={
                "context": context,
                "requiredCapabilities": required_caps,
                "missingCapabilities": missing,
                "deviceCapabilities": sorted(device_caps),
            },
        )


def _hash_bootstrap_payload(mode: str, snapshot: dict[str, Any] | None) -> str:
    raw = json.dumps({"mode": mode, "snapshot": snapshot}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def bootstrap_dataset(
    db: Session,
    settings: Settings,
    *,
    device: Device,
    protocol_version: int,
    mode: str,
    dataset_id: str,
    epoch: str,
    operation_id: str,
    snapshot: dict[str, Any] | None,
    client_capabilities: list[str] | None = None,
) -> dict[str, Any]:
    update_device_capabilities_if_provided(db, device, client_capabilities)
    if protocol_version != settings.protocol_version:
        raise AppError(
            status_code=422,
            code="UNSUPPORTED_PROTOCOL_VERSION",
            message=f"Versão de protocolo incompatível. Esperado: {settings.protocol_version}.",
        )
    if mode not in ("seed", "join"):
        raise AppError(status_code=422, code="INVALID_BOOTSTRAP_MODE", message="mode deve ser 'seed' ou 'join'.")
    try:
        op_uuid = str(uuid.UUID(operation_id))
    except ValueError as exc:
        raise AppError(status_code=422, code="INVALID_OPERATION_ID", message="operationId deve ser UUID válido.") from exc

    state = lock_dataset_state(db, settings)
    if dataset_id != state.dataset_id:
        raise AppError(
            status_code=409,
            code="DATASET_MISMATCH",
            message="datasetId divergente do servidor.",
            details={"serverDatasetId": state.dataset_id},
        )
    if epoch != state.epoch:
        raise AppError(
            status_code=409,
            code="EPOCH_MISMATCH",
            message="epoch divergente do servidor.",
            details={"serverEpoch": state.epoch},
        )

    payload_hash = _hash_bootstrap_payload(mode, snapshot)
    existing_op = db.get(SyncOperation, op_uuid)
    if existing_op is not None:
        if existing_op.payload_hash != payload_hash:
            raise AppError(
                status_code=409,
                code="OPERATION_ID_PAYLOAD_MISMATCH",
                message="operationId de bootstrap já foi usado com payload diferente.",
            )
        return dict(existing_op.response_json)

    now = utc_now()

    if mode == "seed":
        if state.initialized:
            raise AppError(
                status_code=409,
                code="DATASET_ALREADY_INITIALIZED",
                message="Servidor já inicializado. Seed não pode sobrescrever dados existentes.",
                details={"currentCursor": str(state.current_cursor)},
            )
        if snapshot is None:
            raise AppError(
                status_code=422,
                code="SNAPSHOT_REQUIRED",
                message="Snapshot obrigatório no modo seed.",
            )
        _require_device_capabilities(
            device,
            _required_capabilities_for_sync_snapshot(snapshot),
            context="bootstrap_seed",
        )
        try:
            domain_snapshot = sync_snapshot_dict_to_domain(snapshot)
            validate_snapshot_integrity(domain_snapshot)
        except (ValueError, KeyError, TypeError) as exc:
            raise AppError(
                status_code=422,
                code="INVALID_SNAPSHOT",
                message=f"Snapshot inválido: {exc}",
            ) from exc

        inserted = replace_financial_tables_in_transaction(db, domain_snapshot)

        state.initialized = True
        state.current_cursor += 1
        state.updated_at = now
        seed_cursor = state.current_cursor

        revisions_out: list[dict[str, str]] = []
        change_rows: list[SyncCommitChange] = []
        for seq_idx, (etype, eid, data_dict) in enumerate(inserted, start=1):
            db.add(
                EntityRevision(
                    dataset_id=state.dataset_id,
                    entity_type=etype,
                    entity_id=eid,
                    revision=1,
                    deleted=False,
                    updated_at=now,
                )
            )
            revisions_out.append({"type": etype, "id": eid, "revision": "1"})
            change_rows.append(
                SyncCommitChange(
                    commit_id=0,
                    seq=seq_idx,
                    entity_type=etype,
                    entity_id=eid,
                    revision=1,
                    deleted=False,
                    data_json=data_dict,
                )
            )

        response_body: dict[str, Any] = {
            "protocolVersion": state.protocol_version,
            "schemaVersion": state.schema_version,
            "mode": "seed",
            "datasetId": state.dataset_id,
            "epoch": state.epoch,
            "initialized": True,
            "cursor": str(seed_cursor),
            "snapshot": None,
            "revisions": revisions_out,
        }

        db.add(
            SyncOperation(
                operation_id=op_uuid,
                dataset_id=state.dataset_id,
                epoch=state.epoch,
                device_id=device.id,
                command="sync.bootstrap.seed",
                command_version=1,
                payload_hash=payload_hash,
                status="applied",
                commit_cursor=seed_cursor,
                response_json=response_body,
                created_at=now,
            )
        )
        db.flush()

        commit_rec = SyncCommit(
            dataset_id=state.dataset_id,
            epoch=state.epoch,
            cursor=seed_cursor,
            operation_id=op_uuid,
            device_id=device.id,
            committed_at=now,
        )
        db.add(commit_rec)
        db.flush()
        for cr in change_rows:
            cr.commit_id = commit_rec.id
        if change_rows:
            db.add_all(change_rows)

        device.last_sync_at = now
        device.last_cursor = seed_cursor
        db.commit()
        return response_body

    # mode == "join"
    if not state.initialized:
        raise AppError(
            status_code=409,
            code="DATASET_NOT_INITIALIZED",
            message="Servidor ainda não foi inicializado. Execute seed ou crie dados iniciais antes de join.",
        )

    _require_device_capabilities(
        device,
        get_required_capabilities_for_dataset(db),
        context="bootstrap_join",
    )

    snap_dict = serialize_db_snapshot_for_sync(db)
    revs = db.scalars(
        select(EntityRevision)
        .where(EntityRevision.dataset_id == state.dataset_id, EntityRevision.deleted.is_(False))
        .order_by(EntityRevision.entity_type, EntityRevision.entity_id)
    ).all()
    revisions_out = [{"type": r.entity_type, "id": r.entity_id, "revision": str(r.revision)} for r in revs]

    response_body = {
        "protocolVersion": state.protocol_version,
        "schemaVersion": state.schema_version,
        "mode": "join",
        "datasetId": state.dataset_id,
        "epoch": state.epoch,
        "initialized": True,
        "cursor": str(state.current_cursor),
        "snapshot": snap_dict,
        "revisions": revisions_out,
    }
    device.last_sync_at = now
    device.last_cursor = state.current_cursor
    db.commit()
    return response_body


def push_operations(
    db: Session,
    settings: Settings,
    *,
    device: Device,
    protocol_version: int,
    dataset_id: str,
    epoch: str,
    device_id: str,
    operations: list[dict[str, Any]],
    request_id: str,
    client_capabilities: list[str] | None = None,
) -> dict[str, Any]:
    update_device_capabilities_if_provided(db, device, client_capabilities)
    if protocol_version != settings.protocol_version:
        raise AppError(
            status_code=422,
            code="UNSUPPORTED_PROTOCOL_VERSION",
            message=f"Versão de protocolo incompatível. Esperado: {settings.protocol_version}.",
        )
    if device_id != device.id:
        raise AppError(
            status_code=403,
            code="DEVICE_ID_MISMATCH",
            message="deviceId do envelope não corresponde ao token autenticado.",
        )
    if not operations or len(operations) > 100:
        raise AppError(
            status_code=422,
            code="INVALID_BATCH_SIZE",
            message="O lote deve conter entre 1 e 100 operações.",
        )

    state = ensure_dataset_state(db, settings)
    if dataset_id != state.dataset_id:
        raise AppError(
            status_code=409,
            code="DATASET_MISMATCH",
            message="datasetId divergente do servidor.",
            details={"serverDatasetId": state.dataset_id},
        )
    if epoch != state.epoch:
        raise AppError(
            status_code=409,
            code="EPOCH_MISMATCH",
            message="epoch divergente. Rejoin explícito necessário.",
            details={"serverEpoch": state.epoch},
        )

    results: list[dict[str, Any]] = []
    for op in operations:
        cmd_name = op["command"]
        if cmd_name in ("creditPurchase.anticipateInstallments", "creditPurchase.reverseAnticipation"):
            _require_device_capabilities(device, [CREDIT_ANTICIPATION_CAPABILITY], context="push_operations")
        elif cmd_name in ("loan.anticipateInstallments", "loan.reverseAnticipation"):
            _require_device_capabilities(device, [LOAN_ANTICIPATION_CAPABILITY], context="push_operations")
        res = execute_operation(
            db,
            settings,
            operation_id=op["operationId"],
            command=op["command"],
            command_version=op["commandVersion"],
            depends_on=op.get("dependsOn", []),
            expected_revisions=op.get("expectedRevisions", []),
            payload=op.get("payload", {}),
            device_id=device.id,
            dataset_id=dataset_id,
            epoch=epoch,
            request_id=request_id,
        )
        results.append(res)

    refreshed = ensure_dataset_state(db, settings)
    device.last_sync_at = utc_now()
    device.last_cursor = refreshed.current_cursor
    db.commit()

    return {
        "protocolVersion": refreshed.protocol_version,
        "datasetId": refreshed.dataset_id,
        "epoch": refreshed.epoch,
        "currentCursor": str(refreshed.current_cursor),
        "results": results,
    }


def pull_commits(
    db: Session,
    settings: Settings,
    *,
    device: Device,
    cursor_str: str,
    limit: int,
    dataset_id: str,
    epoch: str,
    client_capabilities: list[str] | None = None,
) -> dict[str, Any]:
    update_device_capabilities_if_provided(db, device, client_capabilities)
    state = ensure_dataset_state(db, settings)
    if dataset_id != state.dataset_id:
        raise AppError(
            status_code=409,
            code="DATASET_MISMATCH",
            message="datasetId divergente do servidor.",
            details={"serverDatasetId": state.dataset_id},
        )
    if epoch != state.epoch:
        raise AppError(
            status_code=409,
            code="EPOCH_MISMATCH",
            message="epoch divergente. Rejoin explícito necessário.",
            details={"serverEpoch": state.epoch},
        )
    try:
        cursor = int(cursor_str)
    except ValueError as exc:
        raise AppError(status_code=409, code="INVALID_CURSOR", message="Cursor inválido.") from exc
    if cursor < 0 or cursor > state.current_cursor:
        raise AppError(
            status_code=409,
            code="INVALID_CURSOR",
            message="Cursor fora do intervalo válido do servidor. Reconciliação obrigatória.",
            details={"serverCurrentCursor": str(state.current_cursor)},
        )

    safe_limit = max(1, min(limit, 200))
    rows = db.scalars(
        select(SyncCommit)
        .where(
            SyncCommit.dataset_id == state.dataset_id,
            SyncCommit.epoch == state.epoch,
            SyncCommit.cursor > cursor,
        )
        .order_by(SyncCommit.cursor.asc())
        .limit(safe_limit + 1)
    ).all()

    has_more = len(rows) > safe_limit
    page_commits = rows[:safe_limit]

    commits_out: list[dict[str, Any]] = []
    if page_commits:
        commit_ids = [c.id for c in page_commits]
        changes_rows = db.scalars(
            select(SyncCommitChange)
            .where(SyncCommitChange.commit_id.in_(commit_ids))
            .order_by(SyncCommitChange.commit_id.asc(), SyncCommitChange.seq.asc())
        ).all()
        _require_device_capabilities(
            device,
            _required_capabilities_for_changes(list(changes_rows)),
            context="pull_commits",
        )
        changes_by_commit: dict[int, list[dict[str, Any]]] = {}
        for ch in changes_rows:
            changes_by_commit.setdefault(ch.commit_id, []).append(
                {
                    "type": ch.entity_type,
                    "id": ch.entity_id,
                    "revision": str(ch.revision),
                    "deleted": ch.deleted,
                    "data": ch.data_json,
                }
            )
        for c in page_commits:
            commits_out.append(
                {
                    "cursor": str(c.cursor),
                    "operationId": c.operation_id,
                    "deviceId": c.device_id,
                    "committedAt": fmt_utc(c.committed_at),
                    "changes": changes_by_commit.get(c.id, []),
                }
            )

    next_cursor = str(page_commits[-1].cursor) if page_commits else str(cursor)
    device.last_sync_at = utc_now()
    device.last_cursor = int(next_cursor)
    db.commit()

    return {
        "protocolVersion": state.protocol_version,
        "datasetId": state.dataset_id,
        "epoch": state.epoch,
        "nextCursor": next_cursor,
        "hasMore": has_more,
        "commits": commits_out,
    }


def get_persisted_operation(db: Session, settings: Settings, operation_id: str) -> dict[str, Any]:
    state = ensure_dataset_state(db, settings)
    op = db.get(SyncOperation, operation_id)
    if op is None or op.dataset_id != state.dataset_id:
        raise AppError(
            status_code=404,
            code="OPERATION_NOT_FOUND",
            message="Operação não encontrada no servidor.",
        )
    res = dict(op.response_json)
    # Bootstrap seed persists SyncBootstrapResponse in response_json for idempotent replay of /sync/bootstrap;
    # normalize GET /sync/operations/{operationId} to strictly match OpenAPI v1 SyncOperationResult schema.
    if "operationId" not in res or "status" not in res:
        return {
            "operationId": op.operation_id,
            "status": op.status,
            "duplicate": False,
            "commitCursor": str(op.commit_cursor) if op.commit_cursor is not None else None,
            "changes": [],
            "error": None,
            "currentStates": [],
        }
    return res


def report_conflict(
    db: Session,
    *,
    device: Device,
    operation_id: str,
    entity_type: str,
    entity_id: str,
    command: str,
    expected_revision: str | None,
    server_revision: str | None,
    summary: str,
    resolved: bool,
) -> dict[str, Any]:
    now = utc_now()
    existing = db.scalar(
        select(ReportedConflict).where(
            ReportedConflict.device_id == device.id,
            ReportedConflict.operation_id == operation_id,
        )
    )
    exp_int = int(expected_revision) if expected_revision is not None else None
    srv_int = int(server_revision) if server_revision is not None else None
    if existing is not None:
        existing.entity_type = entity_type
        existing.entity_id = entity_id
        existing.command = command
        existing.expected_revision = exp_int
        existing.server_revision = srv_int
        existing.summary = summary[:300]
        existing.resolved = resolved
        existing.updated_at = now
        rec = existing
    else:
        rec = ReportedConflict(
            id=str(uuid.uuid4()),
            device_id=device.id,
            operation_id=operation_id,
            entity_type=entity_type,
            entity_id=entity_id,
            command=command,
            expected_revision=exp_int,
            server_revision=srv_int,
            summary=summary[:300],
            resolved=resolved,
            reported_at=now,
            updated_at=now,
        )
        db.add(rec)
    db.commit()
    db.refresh(rec)
    return {
        "id": rec.id,
        "deviceId": rec.device_id,
        "operationId": rec.operation_id,
        "entityType": rec.entity_type,
        "entityId": rec.entity_id,
        "command": rec.command,
        "expectedRevision": str(rec.expected_revision) if rec.expected_revision is not None else None,
        "serverRevision": str(rec.server_revision) if rec.server_revision is not None else None,
        "summary": rec.summary,
        "resolved": rec.resolved,
        "reportedAt": fmt_utc(rec.reported_at),
        "updatedAt": fmt_utc(rec.updated_at),
    }


def list_reported_conflicts(db: Session, *, include_resolved: bool = False) -> list[dict[str, Any]]:
    stmt = select(ReportedConflict).order_by(ReportedConflict.updated_at.desc())
    if not include_resolved:
        stmt = stmt.where(ReportedConflict.resolved.is_(False))
    rows = db.scalars(stmt).all()
    return [
        {
            "id": r.id,
            "deviceId": r.device_id,
            "operationId": r.operation_id,
            "entityType": r.entity_type,
            "entityId": r.entity_id,
            "command": r.command,
            "expectedRevision": str(r.expected_revision) if r.expected_revision is not None else None,
            "serverRevision": str(r.server_revision) if r.server_revision is not None else None,
            "summary": r.summary,
            "resolved": r.resolved,
            "reportedAt": fmt_utc(r.reported_at),
            "updatedAt": fmt_utc(r.updated_at),
        }
        for r in rows
    ]
