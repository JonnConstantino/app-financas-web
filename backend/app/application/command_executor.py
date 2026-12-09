from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.auth_service import get_primary_owner
from app.application.command_handlers import (
    CommandSemanticConflictError,
    CommandValidationError,
    dispatch_command,
)
from app.application.dataset_service import ensure_dataset_state
from app.application.snapshot_mapper import ENTITY_MODEL_MAP, serialize_entity
from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import utc_now
from app.infrastructure.db.models.sync import (
    DatasetState,
    EntityRevision,
    SyncCommit,
    SyncCommitChange,
    SyncOperation,
)

_REF_PATTERN = re.compile(r"^\$ref:([0-9a-fA-F-]{36}):([a-z_]+):([0-9a-fA-F-]{36})$")


def compute_canonical_payload_hash(
    *,
    command: str,
    command_version: int,
    depends_on: list[str],
    expected_revisions: list[dict[str, str]],
    payload: dict[str, Any],
) -> str:
    canonical = json.dumps(
        {
            "command": command,
            "commandVersion": command_version,
            "dependsOn": depends_on,
            "expectedRevisions": expected_revisions,
            "payload": payload,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def lock_dataset_state(db: Session, settings: Settings) -> DatasetState:
    ensure_dataset_state(db, settings)
    stmt = select(DatasetState).where(DatasetState.id == 1)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    state = db.scalar(stmt)
    assert state is not None
    return state


def _financial_today(db: Session, settings: Settings, now: datetime) -> date:
    owner = get_primary_owner(db)
    tz_name = owner.financial_timezone if owner is not None else settings.financial_timezone
    return now.astimezone(ZoneInfo(tz_name)).date()


def _load_current_state_for_conflict(
    db: Session,
    dataset_id: str,
    entity_type: str,
    entity_id: str,
) -> dict[str, Any] | None:
    rev = db.scalar(
        select(EntityRevision).where(
            EntityRevision.dataset_id == dataset_id,
            EntityRevision.entity_type == entity_type,
            EntityRevision.entity_id == entity_id,
        )
    )
    if rev is None:
        return None
    if rev.deleted:
        return {
            "type": entity_type,
            "id": entity_id,
            "revision": str(rev.revision),
            "deleted": True,
            "data": None,
        }
    model = ENTITY_MODEL_MAP.get(entity_type)
    rec = db.get(model, entity_id) if model is not None else None
    return {
        "type": entity_type,
        "id": entity_id,
        "revision": str(rev.revision),
        "deleted": False,
        "data": serialize_entity(entity_type, rec) if rec is not None else None,
    }


def _resolve_expected_revision_value(
    db: Session,
    *,
    raw_value: str,
    depends_on: list[str],
) -> tuple[int | None, str | None]:
    """
    Resolves either a decimal integer string ("0", "7") or a symbolic causal reference
    "$ref:<predecessorOpId>:<entityType>:<entityId>".
    Returns (resolved_int, error_message).
    """
    match = _REF_PATTERN.match(raw_value)
    if not match:
        try:
            parsed = int(raw_value)
            if parsed < 0:
                return None, "Revisão esperada não pode ser negativa."
            return parsed, None
        except ValueError:
            return None, f"Formato inválido de revisão esperada: {raw_value}"

    pred_op_id, ref_type, ref_entity_id = match.group(1), match.group(2), match.group(3)
    if pred_op_id not in depends_on:
        return None, f"Referência $ref aponta para '{pred_op_id}' que não está em dependsOn."
    pred_commit = db.scalar(select(SyncCommit).where(SyncCommit.operation_id == pred_op_id))
    if pred_commit is None:
        return None, f"Commit predecessor '{pred_op_id}' não encontrado para resolução de $ref."
    change = db.scalar(
        select(SyncCommitChange)
        .where(
            SyncCommitChange.commit_id == pred_commit.id,
            SyncCommitChange.entity_type == ref_type,
            SyncCommitChange.entity_id == ref_entity_id,
        )
        .order_by(SyncCommitChange.seq.desc())
        .limit(1)
    )
    if change is None:
        return None, f"Operação '{pred_op_id}' não produziu mudança para {ref_type}:{ref_entity_id}."
    return int(change.revision), None


def execute_operation(
    db: Session,
    settings: Settings,
    *,
    operation_id: str,
    command: str,
    command_version: int,
    depends_on: list[str],
    expected_revisions: list[dict[str, str]],
    payload: dict[str, Any],
    device_id: str | None,
    dataset_id: str | None,
    epoch: str | None,
    request_id: str,
    today_override: date | None = None,
) -> dict[str, Any]:
    """
    Executes a single semantic command atomically with:
      - Row-level lock on DatasetState for gapless monotonic global cursor allocation
      - Strict idempotency (operationId + payloadHash)
      - Causal dependency checking & $ref revision resolution
      - Optimistic revision concurrency control & tombstone anti-resurrection
      - Atomic journal commit (SyncOperation + SyncCommit + SyncCommitChange + EntityRevision)
    """
    try:
        op_uuid = str(uuid.UUID(operation_id))
    except ValueError as exc:
        raise AppError(status_code=422, code="INVALID_OPERATION_ID", message="operationId deve ser um UUID válido.") from exc

    if command_version != 1:
        raise AppError(
            status_code=422,
            code="UNSUPPORTED_COMMAND_VERSION",
            message=f"commandVersion={command_version} não suportado. Esperado: 1.",
        )

    payload_hash = compute_canonical_payload_hash(
        command=command,
        command_version=command_version,
        depends_on=depends_on,
        expected_revisions=expected_revisions,
        payload=payload,
    )

    state = lock_dataset_state(db, settings)
    if dataset_id is not None and dataset_id != state.dataset_id:
        raise AppError(
            status_code=409,
            code="DATASET_MISMATCH",
            message="datasetId não corresponde ao servidor.",
            details={"serverDatasetId": state.dataset_id},
        )
    if epoch is not None and epoch != state.epoch:
        raise AppError(
            status_code=409,
            code="EPOCH_MISMATCH",
            message="epoch divergente. Reconciliação ou rejoin explícito é obrigatório.",
            details={"serverEpoch": state.epoch},
        )

    # 1. Idempotency check
    existing_op = db.get(SyncOperation, op_uuid)
    if existing_op is not None:
        if existing_op.payload_hash != payload_hash:
            return {
                "operationId": op_uuid,
                "status": "rejected",
                "duplicate": False,
                "commitCursor": None,
                "changes": [],
                "error": {
                    "code": "OPERATION_ID_PAYLOAD_MISMATCH",
                    "message": "Reutilização de operationId com payload diferente é proibida.",
                    "details": {"operationId": op_uuid},
                    "requestId": request_id,
                },
                "currentStates": [],
            }
        replayed = dict(existing_op.response_json)
        replayed["duplicate"] = True
        return replayed

    now = utc_now()
    eff_today = today_override or _financial_today(db, settings, now)

    def _persist_non_applied(result_body: dict[str, Any]) -> dict[str, Any]:
        op_rec = SyncOperation(
            operation_id=op_uuid,
            dataset_id=state.dataset_id,
            epoch=state.epoch,
            device_id=device_id,
            command=command,
            command_version=command_version,
            payload_hash=payload_hash,
            status=result_body["status"],
            commit_cursor=None,
            response_json=result_body,
            created_at=now,
        )
        db.add(op_rec)
        db.commit()
        return result_body

    # 2. Dependency check
    failed_deps: list[str] = []
    for dep_id in depends_on:
        dep_op = db.get(SyncOperation, dep_id)
        if dep_op is None or dep_op.status != "applied":
            failed_deps.append(dep_id)
    if failed_deps:
        return _persist_non_applied(
            {
                "operationId": op_uuid,
                "status": "dependency_failed",
                "duplicate": False,
                "commitCursor": None,
                "changes": [],
                "error": {
                    "code": "DEPENDENCY_FAILED",
                    "message": "Operação não executada porque uma ou mais dependências falharam.",
                    "details": {"failedDependencies": failed_deps},
                    "requestId": request_id,
                },
                "currentStates": [],
            }
        )

    # 3. Optimistic revision check (with $ref resolution & anti-resurrection tombstone check)
    mismatches: list[dict[str, Any]] = []
    current_states: list[dict[str, Any]] = []
    for exp in expected_revisions:
        etype = exp["type"]
        eid = exp["id"]
        raw_rev = exp["revision"]
        resolved_rev, ref_err = _resolve_expected_revision_value(db, raw_value=raw_rev, depends_on=depends_on)
        if ref_err is not None or resolved_rev is None:
            return _persist_non_applied(
                {
                    "operationId": op_uuid,
                    "status": "rejected",
                    "duplicate": False,
                    "commitCursor": None,
                    "changes": [],
                    "error": {
                        "code": "INVALID_REVISION_REFERENCE",
                        "message": ref_err or "Referência de revisão inválida.",
                        "details": {"type": etype, "id": eid, "revision": raw_rev},
                        "requestId": request_id,
                    },
                    "currentStates": [],
                }
            )
        rev_row = db.scalar(
            select(EntityRevision).where(
                EntityRevision.dataset_id == state.dataset_id,
                EntityRevision.entity_type == etype,
                EntityRevision.entity_id == eid,
            )
        )
        if resolved_rev == 0:
            if rev_row is not None:
                mismatches.append(
                    {
                        "entityType": etype,
                        "entityId": eid,
                        "expectedRevision": "0",
                        "actualRevision": str(rev_row.revision),
                        "deleted": rev_row.deleted,
                    }
                )
                cs = _load_current_state_for_conflict(db, state.dataset_id, etype, eid)
                if cs is not None:
                    current_states.append(cs)
        else:
            if rev_row is None or rev_row.deleted or rev_row.revision != resolved_rev:
                mismatches.append(
                    {
                        "entityType": etype,
                        "entityId": eid,
                        "expectedRevision": str(resolved_rev),
                        "actualRevision": str(rev_row.revision) if rev_row else "0",
                        "deleted": rev_row.deleted if rev_row else False,
                    }
                )
                cs = _load_current_state_for_conflict(db, state.dataset_id, etype, eid)
                if cs is not None:
                    current_states.append(cs)

    if mismatches:
        return _persist_non_applied(
            {
                "operationId": op_uuid,
                "status": "conflict",
                "duplicate": False,
                "commitCursor": None,
                "changes": [],
                "error": {
                    "code": "REVISION_CONFLICT",
                    "message": "O estado no servidor foi alterado ou excluído desde a última revisão conhecida.",
                    "details": {"mismatches": mismatches},
                    "requestId": request_id,
                },
                "currentStates": current_states,
            }
        )

    # 4. Execute domain command inside savepoint so errors leave financial tables untouched
    savepoint = db.begin_nested()
    try:
        collector = dispatch_command(
            db,
            command=command,
            payload=payload,
            today=eff_today,
            now=now,
            is_device_push=device_id is not None,
        )

        # Anti-resurrection check for any upserted entity that already has a tombstone
        for etype, eid, deleted, _data in collector.items:
            if not deleted:
                existing_rev = db.scalar(
                    select(EntityRevision).where(
                        EntityRevision.dataset_id == state.dataset_id,
                        EntityRevision.entity_type == etype,
                        EntityRevision.entity_id == eid,
                    )
                )
                if existing_rev is not None and existing_rev.deleted:
                    raise CommandSemanticConflictError(
                        "TOMBSTONE_RESURRECTION_FORBIDDEN",
                        f"Registro {etype}:{eid} foi excluído (tombstone) e não pode ser ressuscitado.",
                        entity_refs=[(etype, eid)],
                    )
        savepoint.commit()
    except CommandSemanticConflictError as exc:
        savepoint.rollback()
        conflict_states = [
            cs
            for etype, eid in exc.entity_refs
            if (cs := _load_current_state_for_conflict(db, state.dataset_id, etype, eid)) is not None
        ]
        return _persist_non_applied(
            {
                "operationId": op_uuid,
                "status": "conflict",
                "duplicate": False,
                "commitCursor": None,
                "changes": [],
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                    "requestId": request_id,
                },
                "currentStates": conflict_states,
            }
        )
    except (CommandValidationError, ValueError, KeyError) as exc:
        savepoint.rollback()
        code = exc.code if isinstance(exc, CommandValidationError) else "VALIDATION_ERROR"
        message = exc.message if isinstance(exc, CommandValidationError) else str(exc)
        details = exc.details if isinstance(exc, CommandValidationError) else None
        return _persist_non_applied(
            {
                "operationId": op_uuid,
                "status": "rejected",
                "duplicate": False,
                "commitCursor": None,
                "changes": [],
                "error": {
                    "code": code,
                    "message": message,
                    "details": details,
                    "requestId": request_id,
                },
                "currentStates": [],
            }
        )

    # 5. Allocate monotonic cursor & persist EntityRevision + SyncOperation + SyncCommit + SyncCommitChange atomically
    state.initialized = True
    state.current_cursor += 1
    state.updated_at = now
    new_cursor = state.current_cursor

    committed_changes: list[dict[str, Any]] = []
    change_rows: list[SyncCommitChange] = []

    for seq_idx, (etype, eid, is_deleted, data_dict) in enumerate(collector.items, start=1):
        rev_row = db.scalar(
            select(EntityRevision).where(
                EntityRevision.dataset_id == state.dataset_id,
                EntityRevision.entity_type == etype,
                EntityRevision.entity_id == eid,
            )
        )
        if rev_row is None:
            rev_row = EntityRevision(
                dataset_id=state.dataset_id,
                entity_type=etype,
                entity_id=eid,
                revision=1,
                deleted=is_deleted,
                updated_at=now,
            )
            db.add(rev_row)
            db.flush()
        else:
            rev_row.revision += 1
            rev_row.deleted = is_deleted
            rev_row.updated_at = now
            db.flush()

        change_dict = {
            "type": etype,
            "id": eid,
            "revision": str(rev_row.revision),
            "deleted": is_deleted,
            "data": None if is_deleted else data_dict,
        }
        committed_changes.append(change_dict)
        change_rows.append(
            SyncCommitChange(
                commit_id=0,  # populated after SyncCommit flush
                seq=seq_idx,
                entity_type=etype,
                entity_id=eid,
                revision=rev_row.revision,
                deleted=is_deleted,
                data_json=None if is_deleted else data_dict,
            )
        )

    result_body: dict[str, Any] = {
        "operationId": op_uuid,
        "status": "applied",
        "duplicate": False,
        "commitCursor": str(new_cursor),
        "changes": committed_changes,
        "error": None,
        "currentStates": [],
    }

    op_rec = SyncOperation(
        operation_id=op_uuid,
        dataset_id=state.dataset_id,
        epoch=state.epoch,
        device_id=device_id,
        command=command,
        command_version=command_version,
        payload_hash=payload_hash,
        status="applied",
        commit_cursor=new_cursor,
        response_json=result_body,
        created_at=now,
    )
    db.add(op_rec)
    db.flush()

    commit_rec = SyncCommit(
        dataset_id=state.dataset_id,
        epoch=state.epoch,
        cursor=new_cursor,
        operation_id=op_uuid,
        device_id=device_id,
        committed_at=now,
    )
    db.add(commit_rec)
    db.flush()

    for cr in change_rows:
        cr.commit_id = commit_rec.id
    if change_rows:
        db.add_all(change_rows)

    db.commit()
    return result_body
