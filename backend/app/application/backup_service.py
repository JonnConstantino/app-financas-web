from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from app.application.command_executor import lock_dataset_state
from app.application.snapshot_mapper import (
    fmt_utc,
    load_consistent_snapshot,
    replace_financial_tables_in_transaction,
)
from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import utc_now
from app.domain.finance.backup_codec import BackupCodec, BackupPreview
from app.infrastructure.db.models.auth import Device
from app.infrastructure.db.models.sync import (
    EntityRevision,
    ReportedConflict,
    SyncCommit,
    SyncCommitChange,
    SyncOperation,
)


def export_portable_backup(
    db: Session,
    *,
    password: str | None,
    allow_unencrypted: bool = False,
    app_version: str = "1.0.0-web",
) -> bytes:
    if not password and not allow_unencrypted:
        raise AppError(
            status_code=422,
            code="BACKUP_PASSWORD_REQUIRED",
            message="Informe uma senha (mín. 6 caracteres) ou confirme explicitamente exportação sem criptografia.",
        )
    snapshot = load_consistent_snapshot(db)
    try:
        return BackupCodec.encode(
            snapshot,
            password=password,
            app_version=app_version,
            exported_at=utc_now(),
        )
    except ValueError as exc:
        raise AppError(status_code=422, code="BACKUP_ENCODE_FAILED", message=str(exc)) from exc


def preview_portable_backup(
    raw_bytes: bytes,
    *,
    password: str | None,
    timezone_name: str,
) -> dict[str, Any]:
    try:
        preview: BackupPreview = BackupCodec.decode_and_validate(
            raw_bytes,
            password=password,
            timezone_name=timezone_name,
        )
    except ValueError as exc:
        raise AppError(status_code=422, code="INVALID_BACKUP", message=str(exc)) from exc
    return {
        "schemaVersion": preview.schema_version,
        "appVersion": preview.app_version,
        "exportedAt": fmt_utc(preview.exported_at),
        "encrypted": preview.encrypted,
        "totalSizeBytes": preview.total_size_bytes,
        "accountCount": preview.account_count,
        "categoryCount": preview.category_count,
        "transactionCount": preview.transaction_count,
        "creditCardCount": preview.credit_card_count,
        "creditPurchaseCount": preview.credit_purchase_count,
        "loanCount": preview.loan_count,
        "recurringRuleCount": preview.recurring_rule_count,
        "budgetCount": preview.budget_count,
        "goalCount": preview.goal_count,
        "consolidatedBalanceCents": str(preview.consolidated_balance_cents),
    }


def restore_portable_backup(
    db: Session,
    settings: Settings,
    *,
    owner_id: str,
    raw_bytes: bytes,
    password: str | None,
    confirm_replace: bool,
    revoke_all_devices: bool,
    timezone_name: str,
) -> dict[str, Any]:
    """
    Atomically validates and restores a portable backup:
      - Requires explicit confirm_replace=True
      - Replaces all 21 financial tables in DAG order within one transaction (full rollback on failure)
      - Clears old sync journal / operations / tombstones and rebuilds EntityRevisions at rev=1
      - Rotates dataset epoch (mandatory per CONTRATO_SYNC_V1.md to prevent silent deletion propagation)
      - Optionally revokes all active devices immediately
    """
    if not confirm_replace:
        raise AppError(
            status_code=422,
            code="RESTORE_CONFIRMATION_REQUIRED",
            message="Confirmação explícita (confirmReplace=true) é obrigatória para restauração integral.",
        )
    try:
        preview = BackupCodec.decode_and_validate(
            raw_bytes,
            password=password,
            timezone_name=timezone_name,
        )
    except ValueError as exc:
        raise AppError(status_code=422, code="INVALID_BACKUP", message=str(exc)) from exc

    state = lock_dataset_state(db, settings)
    previous_epoch = state.epoch
    now = utc_now()

    # Clear old sync journal & revisions before replacing financial tables
    db.execute(delete(SyncCommitChange))
    db.execute(delete(SyncCommit))
    db.execute(delete(SyncOperation))
    db.execute(delete(EntityRevision))
    db.execute(delete(ReportedConflict))
    db.flush()

    inserted = replace_financial_tables_in_transaction(db, preview.snapshot)

    for etype, eid, _data in inserted:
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

    new_epoch = str(uuid.uuid4())
    state.epoch = new_epoch
    state.initialized = True
    state.current_cursor = 0
    state.updated_at = now

    revoked_devices_count = 0
    if revoke_all_devices:
        res = db.execute(
            update(Device)
            .where(Device.owner_id == owner_id, Device.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        revoked_devices_count = int(res.rowcount or 0)

    db.commit()
    return {
        "restored": True,
        "datasetId": state.dataset_id,
        "previousEpoch": previous_epoch,
        "newEpoch": new_epoch,
        "currentCursor": "0",
        "revokedDevicesCount": revoked_devices_count,
        "restoredCounts": {
            "accounts": preview.account_count,
            "categories": preview.category_count,
            "transactions": preview.transaction_count,
            "creditCards": preview.credit_card_count,
            "creditPurchases": preview.credit_purchase_count,
            "loans": preview.loan_count,
            "recurringRules": preview.recurring_rule_count,
            "budgets": preview.budget_count,
            "goals": preview.goal_count,
        },
        "consolidatedBalanceCents": str(preview.consolidated_balance_cents),
    }
