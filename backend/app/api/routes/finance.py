from __future__ import annotations

import uuid
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_app_settings,
    get_db,
    require_web_session,
    require_web_session_with_csrf,
)
from app.application.command_executor import execute_operation
from app.application.command_handlers import (
    _recurring_rule_record_to_domain,
    evaluate_credit_anticipation_reversal_block,
    evaluate_loan_anticipation_reversal_block,
)
from app.application.dataset_service import ensure_dataset_state
from app.application.sync_service import get_persisted_operation
from app.application.snapshot_mapper import (
    fmt_time,
    fmt_utc,
    load_consistent_snapshot,
    serialize_entity,
)
from app.application.sync_service import list_reported_conflicts
from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import utc_now
from app.domain.dates import (
    DateRange,
    YearMonth,
    format_date_br,
    previous_equivalent_range,
    resolve_period,
    rolling_horizon_end,
)
from app.domain.enums import AnticipationStatus, CreditAdjustmentKind, FinancialMode, PeriodPreset
from app.domain.finance.account_balance_engine import AccountBalanceEngine
from app.domain.finance.credit_card_engine import CreditCardEngine
from app.domain.finance.financial_report_engine import FinancialReportEngine, ReportFilter
from app.domain.finance.loan_engine import LoanEngine
from app.domain.finance.planning_engine import PlanningEngine
from app.domain.finance.reminder_evaluator import ReminderEvaluator
from app.domain.money import is_custom_installment_distribution
from app.infrastructure.db.models.auth import OwnerAccount, WebSession
from app.infrastructure.db.models.finance import (
    AccountRecord,
    CategoryRecord,
    CreditInstallmentAnticipationItemRecord,
    CreditInstallmentAnticipationRecord,
    CreditPurchaseRecord,
    LoanInstallmentAnticipationItemRecord,
    LoanInstallmentAnticipationRecord,
    RecurringOccurrenceRecord,
    RecurringRuleRecord,
    ReminderPreferenceRecord,
    TransferRecord,
)
from app.infrastructure.db.models.sync import EntityRevision

router = APIRouter(tags=["Finance"])


class ExpectedRevisionWeb(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str
    id: str
    revision: str


class WebCommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operationId: str | None = None
    commandVersion: int = 1
    command: str
    dependsOn: list[str] = Field(default_factory=list)
    expectedRevisions: list[ExpectedRevisionWeb] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)


class WebDomainMutationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operationId: str | None = None
    expectedRevisions: list[ExpectedRevisionWeb] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)


def _owner_today(owner: OwnerAccount, as_of_date: date | None) -> date:
    if as_of_date is not None:
        return as_of_date
    return utc_now().astimezone(ZoneInfo(owner.financial_timezone)).date()


def _revisions_map(db: Session, dataset_id: str) -> dict[tuple[str, str], str]:
    rows = db.scalars(
        select(EntityRevision).where(EntityRevision.dataset_id == dataset_id, EntityRevision.deleted.is_(False))
    ).all()
    return {(r.entity_type, r.entity_id): str(r.revision) for r in rows}


def _execute_web_command(
    db: Session,
    settings: Settings,
    request: Request,
    *,
    command: str,
    payload: dict[str, Any],
    expected_revisions: list[dict[str, str]],
    operation_id: str | None,
    idempotency_key: str | None,
    depends_on: list[str] | None = None,
    command_version: int = 1,
) -> dict[str, Any]:
    op_id = operation_id or idempotency_key
    if not op_id:
        raise AppError(
            status_code=422,
            code="IDEMPOTENCY_KEY_REQUIRED",
            message="Cabeçalho Idempotency-Key (UUID) ou operationId é obrigatório para mutações web.",
        )
    try:
        op_uuid = str(uuid.UUID(op_id))
    except ValueError as exc:
        raise AppError(
            status_code=422,
            code="INVALID_IDEMPOTENCY_KEY",
            message="Idempotency-Key / operationId deve ser um UUID válido.",
        ) from exc

    request_id = getattr(request.state, "request_id", "req_unknown")
    result = execute_operation(
        db,
        settings,
        operation_id=op_uuid,
        command=command,
        command_version=command_version,
        depends_on=depends_on or [],
        expected_revisions=expected_revisions,
        payload=payload,
        device_id=None,
        dataset_id=None,
        epoch=None,
        request_id=request_id,
    )
    if result["status"] == "conflict":
        err = result["error"] or {}
        raise AppError(
            status_code=409,
            code=err.get("code", "REVISION_CONFLICT"),
            message=err.get("message", "Conflito de revisão detectado."),
            details={
                "operationId": result["operationId"],
                "errorDetails": err.get("details"),
                "currentStates": result.get("currentStates", []),
            },
        )
    if result["status"] in ("rejected", "dependency_failed"):
        err = result["error"] or {}
        raise AppError(
            status_code=422,
            code=err.get("code", "COMMAND_REJECTED"),
            message=err.get("message", "Operação rejeitada."),
            details=err.get("details"),
        )
    return result


# ==================== UNIFIED WEB COMMAND ENDPOINT ====================


@router.post("/commands")
def post_web_command(
    body: WebCommandRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db,
        settings,
        request,
        command=body.command,
        payload=body.payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
        depends_on=body.dependsOn,
        command_version=body.commandVersion,
    )


# ==================== BUSINESS MUTATION ENDPOINTS (ALL ROUTED THROUGH COMMAND BUS + JOURNAL) ====================


@router.get("/commands/{operation_id}")
def get_web_command_operation(
    operation_id: str,
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    try:
        op_uuid = str(uuid.UUID(operation_id))
    except ValueError as exc:
        raise AppError(status_code=422, code="INVALID_OPERATION_ID", message="operationId deve ser UUID válido.") from exc
    return get_persisted_operation(db, settings, op_uuid)


@router.post("/accounts")
def create_account_web(
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = dict(body.payload)
    payload.setdefault("id", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="account.create",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.put("/accounts/{account_id}")
def update_account_web(
    account_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = {**body.payload, "id": account_id}
    return _execute_web_command(
        db, settings, request,
        command="account.update",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/accounts/{account_id}/archive")
def archive_account_web(
    account_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="account.archive",
        payload={"id": account_id},
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/accounts/{account_id}/unarchive")
def unarchive_account_web(
    account_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="account.unarchive",
        payload={"id": account_id},
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/accounts/{account_id}/reconcile")
def reconcile_account_web(
    account_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = {**body.payload, "accountId": account_id}
    payload.setdefault("adjustmentTransactionId", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="account.reconcile",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/categories")
def create_category_web(
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = dict(body.payload)
    payload.setdefault("id", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="category.create",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.put("/categories/{category_id}")
def update_category_web(
    category_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="category.update",
        payload={**body.payload, "id": category_id},
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/categories/{category_id}/archive")
def archive_category_web(
    category_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="category.archive",
        payload={"id": category_id},
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/categories/{category_id}/reassign-and-delete")
def reassign_and_delete_category_web(
    category_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="category.reassignAndDelete",
        payload={**body.payload, "id": category_id},
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/transactions")
def create_direct_transaction_web(
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = dict(body.payload)
    payload.setdefault("id", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="directTransaction.create",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.put("/transactions/{tx_id}")
def update_direct_transaction_web(
    tx_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="directTransaction.update",
        payload={**body.payload, "id": tx_id},
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.delete("/transactions/{tx_id}")
def delete_direct_transaction_web(
    tx_id: str,
    request: Request,
    expected_revision: str = Query(..., alias="expectedRevision"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="directTransaction.delete",
        payload={"id": tx_id},
        expected_revisions=[{"type": "transaction", "id": tx_id, "revision": expected_revision}],
        operation_id=None,
        idempotency_key=idempotency_key,
    )


@router.post("/transfers")
def create_transfer_web(
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = dict(body.payload)
    payload.setdefault("id", str(uuid.uuid4()))
    payload.setdefault("outTransactionId", str(uuid.uuid4()))
    payload.setdefault("inTransactionId", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="transfer.create",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/credit-purchases")
def create_credit_purchase_web(
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = dict(body.payload)
    payload.setdefault("id", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="creditPurchase.create",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.put("/credit-purchases/{purchase_id}")
def update_credit_purchase_web(
    purchase_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="creditPurchase.update",
        payload={**body.payload, "id": purchase_id},
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/credit-purchases/{purchase_id}/anticipations")
def anticipate_credit_purchase_web(
    purchase_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = {**body.payload, "purchaseId": purchase_id}
    payload.setdefault("id", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="creditPurchase.anticipateInstallments",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/credit-purchases/{purchase_id}/anticipations/{anticipation_id}/reverse")
def reverse_credit_purchase_anticipation_web(
    purchase_id: str,
    anticipation_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = {**body.payload, "purchaseId": purchase_id, "anticipationId": anticipation_id}
    return _execute_web_command(
        db, settings, request,
        command="creditPurchase.reverseAnticipation",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/invoices/{invoice_id}/payments")
def pay_invoice_web(
    invoice_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = {**body.payload, "invoiceId": invoice_id}
    payload.setdefault("paymentId", str(uuid.uuid4()))
    payload.setdefault("cashTransactionId", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="invoice.pay",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/credit-adjustments")
def create_credit_adjustment_web(
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = dict(body.payload)
    payload.setdefault("id", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="creditAdjustment.create",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/loans/{loan_id}/settle-early")
def settle_loan_early_web(
    loan_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="loan.settleEarly",
        payload={**body.payload, "loanId": loan_id},
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/loans/{loan_id}/anticipations")
def anticipate_loan_web(
    loan_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = {**body.payload, "loanId": loan_id}
    payload.setdefault("id", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="loan.anticipateInstallments",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/loans/{loan_id}/anticipations/{anticipation_id}/reverse")
def reverse_loan_anticipation_web(
    loan_id: str,
    anticipation_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = {**body.payload, "loanId": loan_id, "anticipationId": anticipation_id}
    return _execute_web_command(
        db, settings, request,
        command="loan.reverseAnticipation",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/recurring-rules")
def create_recurring_rule_web(
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = dict(body.payload)
    payload.setdefault("id", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="recurringRule.create",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.put("/recurring-rules/{rule_id}")
def update_recurring_rule_web(
    rule_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="recurringRule.update",
        payload={**body.payload, "id": rule_id},
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.delete("/recurring-rules/{rule_id}")
def delete_recurring_rule_web(
    rule_id: str,
    request: Request,
    expected_revision: str = Query(..., alias="expectedRevision"),
    mode: str = Query(default="KEEP_HISTORY"),
    confirm_delete_history: bool = Query(default=False, alias="confirmDeleteHistory"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="recurringRule.delete",
        payload={
            "id": rule_id,
            "mode": mode,
            "confirmDeleteHistory": confirm_delete_history,
        },
        expected_revisions=[{"type": "recurring_rule", "id": rule_id, "revision": expected_revision}],
        operation_id=None,
        idempotency_key=idempotency_key,
    )


@router.post("/recurring-rules/ensure-horizon")
def ensure_recurring_horizon_web(
    request: Request,
    horizonMonths: int = Query(default=PlanningEngine.DEFAULT_HORIZON_MONTHS, ge=1, le=36),
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    request_id = getattr(request.state, "request_id", "req_unknown")
    generated = _ensure_rolling_recurring_horizon(
        db, settings, today=today, request_id=request_id, horizon_months=horizonMonths
    )
    state = ensure_dataset_state(db, settings)
    return {
        "asOfDate": today.isoformat(),
        "horizonMonths": horizonMonths,
        "horizonEndDate": rolling_horizon_end(today, horizonMonths).isoformat(),
        "generatedCount": generated,
        "currentCursor": str(state.current_cursor),
    }


@router.post("/recurring-occurrences/{occurrence_id}/confirm")
def confirm_occurrence_web(
    occurrence_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="recurringOccurrence.confirm",
        payload={**body.payload, "occurrenceId": occurrence_id},
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/recurring-occurrences/{occurrence_id}/revert")
def revert_occurrence_web(
    occurrence_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    return _execute_web_command(
        db, settings, request,
        command="recurringOccurrence.revert",
        payload={**body.payload, "occurrenceId": occurrence_id},
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/goals/{goal_id}/reserve")
def reserve_goal_web(
    goal_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = {**body.payload, "goalId": goal_id}
    payload.setdefault("eventId", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="goal.reserve",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


@router.post("/goals/{goal_id}/release")
def release_goal_web(
    goal_id: str,
    body: WebDomainMutationBody,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session_with_csrf),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    payload = {**body.payload, "goalId": goal_id}
    payload.setdefault("eventId", str(uuid.uuid4()))
    return _execute_web_command(
        db, settings, request,
        command="goal.release",
        payload=payload,
        expected_revisions=[r.model_dump() for r in body.expectedRevisions],
        operation_id=body.operationId,
        idempotency_key=idempotency_key,
    )


# ==================== QUERY & ANALYTICS ENDPOINTS ====================


@router.get("/dashboard")
def get_dashboard(
    mode: FinancialMode = Query(default=FinancialMode.BUDGET),
    preset: PeriodPreset = Query(default=PeriodPreset.THIS_MONTH),
    lastNDays: int = Query(default=7, ge=1, le=3650),
    startDate: date | None = Query(default=None),
    endDate: date | None = Query(default=None),
    accountId: str | None = Query(default=None),
    cardId: str | None = Query(default=None),
    categoryId: str | None = Query(default=None),
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    state = ensure_dataset_state(db, settings)
    snap = load_consistent_snapshot(db)

    date_range = resolve_period(
        preset,
        today=today,
        last_n_days=lastNDays,
        custom_start=startDate,
        custom_end=endDate,
    )
    consolidated = AccountBalanceEngine.compute_consolidated(snap, today, include_archived=True)
    report = FinancialReportEngine.compute_period_report(
        snap,
        ReportFilter(date_range=date_range, mode=mode, account_id=accountId, card_id=cardId, category_id=categoryId),
        today,
    )
    prev_range = previous_equivalent_range(preset, date_range)
    prev_comparison = None
    if prev_range is not None:
        prev_report = FinancialReportEngine.compute_period_report(
            snap,
            ReportFilter(date_range=prev_range, mode=mode, account_id=accountId, card_id=cardId, category_id=categoryId),
            today,
        )
        inc_cmp = FinancialReportEngine.compare_values(report.income_cents, prev_report.income_cents)
        exp_cmp = FinancialReportEngine.compare_values(report.expense_cents, prev_report.expense_cents)
        prev_comparison = {
            "previousStartDate": prev_range.start.isoformat(),
            "previousEndDate": prev_range.end.isoformat(),
            "incomeDeltaCents": str(inc_cmp.delta_cents),
            "incomeDeltaPercent": inc_cmp.delta_percent,
            "incomeHasBaseline": inc_cmp.has_baseline,
            "expenseDeltaCents": str(exp_cmp.delta_cents),
            "expenseDeltaPercent": exp_cmp.delta_percent,
            "expenseHasBaseline": exp_cmp.has_baseline,
        }

    commitments = FinancialReportEngine.compute_upcoming_commitments(snap, today)
    budgets = PlanningEngine.compute_monthly_budgets(snap, YearMonth.from_date(today), today)
    goals = PlanningEngine.compute_goal_summaries(snap, today)

    return {
        "asOfDate": today.isoformat(),
        "currentCursor": str(state.current_cursor),
        "period": {
            "preset": preset.value,
            "mode": mode.value,
            "startDate": date_range.start.isoformat(),
            "endDate": date_range.end.isoformat(),
        },
        "balances": {
            "totalBalanceCents": str(consolidated.total_balance_cents),
            "totalReservedCents": str(consolidated.total_reserved_cents),
            "totalFreeBalanceCents": str(consolidated.total_free_balance_cents),
            "accounts": [
                {
                    "id": s.account.id,
                    "name": s.account.name,
                    "type": s.account.type.value,
                    "archived": s.account.archived,
                    "currentBalanceCents": str(s.current_balance_cents),
                    "reservedCents": str(s.reserved_cents),
                    "freeBalanceCents": str(s.free_balance_cents),
                    "hasNegativeFreeBalanceWarning": s.has_negative_free_balance_warning,
                }
                for s in consolidated.account_summaries
            ],
        },
        "report": _serialize_report(report),
        "comparison": prev_comparison,
        "upcomingCommitmentsCount": len(commitments),
        "upcomingCommitments": [
            {
                "id": c.id,
                "kind": c.kind.value,
                "title": c.title,
                "subtitle": c.subtitle,
                "dueDate": c.due_date.isoformat(),
                "amountCents": str(c.amount_cents),
                "isOverdue": c.is_overdue,
                "isIncome": c.is_income,
                "referenceId": c.reference_id,
            }
            for c in commitments[:10]
        ],
        "budgetsSummaryCount": len(budgets),
        "goalsTotalReservedCents": str(sum(g.total_reserved_cents for g in goals)),
    }


def _serialize_report(report: Any) -> dict[str, Any]:
    return {
        "mode": report.filter.mode.value,
        "startDate": report.filter.date_range.start.isoformat(),
        "endDate": report.filter.date_range.end.isoformat(),
        "incomeCents": str(report.income_cents),
        "grossExpenseCents": str(report.gross_expense_cents),
        "refundsCents": str(report.refunds_cents),
        "anticipationDiscountsCents": str(report.anticipation_discounts_cents),
        "otherDebtReductionsCents": str(report.other_debt_reductions_cents),
        "expenseCents": str(report.expense_cents),
        "realizedExpenseCents": str(report.realized_expense_cents),
        "pendingExpenseCents": str(report.pending_expense_cents),
        "loanDisbursementCents": str(report.loan_disbursement_cents),
        "resultCents": str(report.result_cents),
        "totalCreditCardDebtCents": str(report.total_credit_card_debt_cents),
        "totalLoanDebtCents": str(report.total_loan_debt_cents),
        "totalDebtRemainingCents": str(report.total_debt_remaining_cents),
        "expenseBreakdown": [
            {
                "categoryId": b.category_id,
                "categoryName": b.category_name,
                "colorHex": b.color_hex,
                "archived": b.archived,
                "grossCents": str(b.gross_cents),
                "refundCents": str(b.refund_cents),
                "anticipationDiscountCents": str(b.anticipation_discount_cents),
                "otherDebtReductionCents": str(b.other_debt_reduction_cents),
                "totalCents": str(b.total_cents),
                "percentage": b.percentage,
                "itemCount": b.item_count,
            }
            for b in report.expense_breakdown
        ],
        "incomeBreakdown": [
            {
                "categoryId": b.category_id,
                "categoryName": b.category_name,
                "colorHex": b.color_hex,
                "archived": b.archived,
                "grossCents": str(b.gross_cents),
                "refundCents": str(b.refund_cents),
                "anticipationDiscountCents": str(b.anticipation_discount_cents),
                "otherDebtReductionCents": str(b.other_debt_reduction_cents),
                "totalCents": str(b.total_cents),
                "percentage": b.percentage,
                "itemCount": b.item_count,
            }
            for b in report.income_breakdown
        ],
    }


@router.get("/reports/period")
def get_period_report(
    startDate: date = Query(...),
    endDate: date = Query(...),
    mode: FinancialMode = Query(default=FinancialMode.BUDGET),
    accountId: str | None = Query(default=None),
    cardId: str | None = Query(default=None),
    categoryId: str | None = Query(default=None),
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    if endDate < startDate:
        raise AppError(status_code=422, code="INVALID_DATE_RANGE", message="endDate não pode ser anterior a startDate.")
    snap = load_consistent_snapshot(db)
    report = FinancialReportEngine.compute_period_report(
        snap,
        ReportFilter(
            date_range=DateRange(startDate, endDate),
            mode=mode,
            account_id=accountId,
            card_id=cardId,
            category_id=categoryId,
        ),
        today,
    )
    return _serialize_report(report)


@router.get("/calendar")
def get_calendar_month(
    yearMonth: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    mode: FinancialMode = Query(default=FinancialMode.BUDGET),
    showIncomeHeatmap: bool = Query(default=False),
    accountId: str | None = Query(default=None),
    cardId: str | None = Query(default=None),
    categoryId: str | None = Query(default=None),
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    snap = load_consistent_snapshot(db)
    cal = FinancialReportEngine.build_calendar_month(
        snap,
        year_month=YearMonth.parse(yearMonth),
        as_of_date=today,
        mode=mode,
        show_income_heatmap=showIncomeHeatmap,
        account_id=accountId,
        card_id=cardId,
        category_id=categoryId,
    )
    return {
        "yearMonth": str(cal.year_month),
        "mode": cal.mode.value,
        "showIncomeHeatmap": cal.show_income_heatmap,
        "totalRealizedExpenseCents": str(cal.total_realized_expense_cents),
        "totalPendingExpenseCents": str(cal.total_pending_expense_cents),
        "totalRealizedIncomeCents": str(cal.total_realized_income_cents),
        "totalPendingIncomeCents": str(cal.total_pending_income_cents),
        "totalTransferCents": str(cal.total_transfer_cents),
        "days": [
            {
                "date": d.isoformat(),
                "realizedExpenseCents": str(info.realized_expense_cents),
                "pendingExpenseCents": str(info.pending_expense_cents),
                "realizedIncomeCents": str(info.realized_income_cents),
                "pendingIncomeCents": str(info.pending_income_cents),
                "transferCents": str(info.transfer_cents),
                "hasFutureCommitment": info.has_future_commitment,
                "hasOverdueCommitment": info.has_overdue_commitment,
                "intensityLevel": info.intensity_level,
                "itemCount": info.item_count,
                "events": _calendar_day_events(snap, d, today, mode, accountId, cardId, categoryId),
            }
            for d, info in sorted(cal.days.items())
        ],
    }


def _calendar_day_events(
    snap: Any,
    day: date,
    as_of_date: date,
    mode: FinancialMode,
    account_id: str | None,
    card_id: str | None,
    category_id: str | None,
) -> list[dict[str, Any]]:
    from app.domain.enums import CategoryType, OccurrenceStatus, TransactionType

    events: list[dict[str, Any]] = []
    if card_id is None:
        for tx in snap.transactions:
            if tx.date != day:
                continue
            if account_id is not None and tx.account_id != account_id:
                continue
            if tx.type == TransactionType.DIRECT_EXPENSE:
                if category_id is not None and tx.category_id != category_id:
                    continue
                events.append(
                    {
                        "id": tx.id,
                        "kind": "DIRECT_EXPENSE",
                        "title": tx.description,
                        "amountCents": str(tx.amount_cents),
                        "isIncome": False,
                        "isPending": tx.date > as_of_date,
                    }
                )
            elif tx.type == TransactionType.RECEIPT:
                if category_id is not None and tx.category_id != category_id:
                    continue
                events.append(
                    {
                        "id": tx.id,
                        "kind": "RECEIPT",
                        "title": tx.description,
                        "amountCents": str(tx.amount_cents),
                        "isIncome": True,
                        "isPending": tx.date > as_of_date,
                    }
                )
        if category_id is None:
            acc_map = {a.id: a.name for a in snap.accounts}
            for tr in snap.transfers:
                if tr.date != day:
                    continue
                if account_id is not None and tr.from_account_id != account_id and tr.to_account_id != account_id:
                    continue
                events.append(
                    {
                        "id": tr.id,
                        "kind": "TRANSFER",
                        "title": f"Transferência {acc_map.get(tr.from_account_id, '')} → {acc_map.get(tr.to_account_id, '')}",
                        "amountCents": str(tr.amount_cents),
                        "isIncome": False,
                        "isPending": False,
                    }
                )
    if mode == FinancialMode.PURCHASES:
        cards_by_id = {c.id: c for c in snap.credit_cards}
        purchases_by_id = {p.id: p for p in snap.credit_purchases}
        for p in snap.credit_purchases:
            if p.date != day:
                continue
            if card_id is not None and p.card_id != card_id:
                continue
            if account_id is not None and (p.card_id not in cards_by_id or cards_by_id[p.card_id].account_id != account_id):
                continue
            if category_id is not None and p.category_id != category_id:
                continue
            events.append(
                {
                    "id": p.id,
                    "kind": "CREDIT_PURCHASE",
                    "title": f"{p.description} ({p.installment_count}x)",
                    "amountCents": str(p.total_cents),
                    "isIncome": False,
                    "isPending": False,
                }
            )
        for adj in snap.credit_adjustments:
            p = purchases_by_id.get(adj.purchase_id)
            if p is None:
                continue
            if card_id is not None and p.card_id != card_id:
                continue
            if account_id is not None and (p.card_id not in cards_by_id or cards_by_id[p.card_id].account_id != account_id):
                continue
            if category_id is not None and p.category_id != category_id:
                continue
            is_discount = adj.kind == CreditAdjustmentKind.ANTICIPATION_DISCOUNT
            if is_discount:
                if adj.date > as_of_date or p.date != day:
                    continue
                events.append(
                    {
                        "id": adj.id,
                        "kind": "CREDIT_ANTICIPATION_DISCOUNT",
                        "title": f"Desconto antecipação ({format_date_br(adj.date)}): {p.description}",
                        "amountCents": str(-adj.amount_cents),
                        "isIncome": False,
                        "isPending": False,
                    }
                )
            else:
                if adj.date != day:
                    continue
                events.append(
                    {
                        "id": adj.id,
                        "kind": "CREDIT_REFUND",
                        "title": f"Estorno: {p.description}",
                        "amountCents": str(-adj.amount_cents),
                        "isIncome": False,
                        "isPending": False,
                    }
                )
    else:
        for inv in CreditCardEngine.build_invoice_summaries(snap, as_of_date):
            if inv.invoice.due_date != day:
                continue
            if card_id is not None and inv.card.id != card_id:
                continue
            if account_id is not None and inv.card.account_id != account_id:
                continue
            matching = [it for it in inv.items if category_id is None or it.purchase.category_id == category_id]
            if not matching:
                continue
            total = sum(it.net_amount_cents for it in matching)
            rem = sum(it.remaining_cents for it in matching)
            events.append(
                {
                    "id": inv.invoice.id,
                    "kind": "INVOICE",
                    "title": f"Fatura {inv.card.name} ({inv.invoice.cycle})",
                    "amountCents": str(total),
                    "isIncome": False,
                    "isPending": rem > 0,
                }
            )
    if mode != FinancialMode.PURCHASES and card_id is None:
        for loan in LoanEngine.build_loan_summaries(snap, as_of_date):
            payer_acc = loan.loan.default_payer_account_id or loan.loan.received_account_id
            if account_id is not None and payer_acc != account_id:
                continue
            for inst in loan.installments:
                if inst.installment.due_date != day:
                    continue
                events.append(
                    {
                        "id": inst.installment.id,
                        "kind": "LOAN_INSTALLMENT",
                        "title": f"{loan.loan.name} ({inst.installment.sequence}/{loan.total_installment_count})",
                        "amountCents": str(inst.net_amount_cents),
                        "isIncome": False,
                        "isPending": inst.remaining_cents > 0,
                    }
                )
    rules_by_id = {r.id: r for r in snap.recurring_rules}
    for occ in snap.recurring_occurrences:
        if occ.status != OccurrenceStatus.PLANNED or occ.effective_date != day:
            continue
        rule = rules_by_id.get(occ.rule_id)
        if rule is None or not rule.active:
            continue
        if category_id is not None and rule.category_id != category_id:
            continue
        if card_id is not None and rule.card_id != card_id:
            continue
        if account_id is not None and rule.account_id != account_id:
            continue
        events.append(
            {
                "id": occ.id,
                "kind": "RECURRING",
                "title": occ.override_description or rule.description,
                "amountCents": str(occ.planned_amount_cents),
                "isIncome": rule.type == CategoryType.INCOME,
                "isPending": True,
            }
        )
    return events


@router.get("/planning/budgets")
def get_planning_budgets(
    yearMonth: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    snap = load_consistent_snapshot(db)
    items = PlanningEngine.compute_monthly_budgets(snap, YearMonth.parse(yearMonth), today)
    return {
        "yearMonth": yearMonth,
        "items": [
            {
                "budgetId": b.budget.id,
                "revision": revs.get(("budget", b.budget.id), "1"),
                "isInheritedFromPreviousMonth": b.is_inherited_from_previous_month,
                "categoryId": b.category.id,
                "categoryName": b.category.name,
                "limitCents": str(b.limit_cents),
                "realizedCents": str(b.realized_cents),
                "committedPendingCents": str(b.committed_pending_cents),
                "recurringPlannedCents": str(b.recurring_planned_cents),
                "totalConsumedCents": str(b.total_consumed_cents),
                "remainingCents": str(b.remaining_cents),
                "exceededCents": str(b.exceeded_cents),
                "usagePercent": b.usage_percent,
                "alertLevel": b.alert_level.value,
            }
            for b in items
        ],
    }


@router.get("/planning/projection")
def get_planning_projection(
    horizonMonths: int = Query(default=3, ge=1, le=12),
    accountId: str | None = Query(default=None),
    includeBudgetScenario: bool = Query(default=False),
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    snap = load_consistent_snapshot(db)
    proj = PlanningEngine.compute_cashflow_projection(
        snap,
        as_of_date=today,
        horizon_months=horizonMonths,
        account_id=accountId,
        include_budget_scenario=includeBudgetScenario,
    )
    return {
        "asOfDate": today.isoformat(),
        "horizonMonths": proj.horizon_months,
        "accountId": proj.account_id,
        "includeBudgetScenario": proj.include_budget_scenario,
        "startingRealBalanceCents": str(proj.starting_real_balance_cents),
        "overdueIncludedCount": proj.overdue_included_count,
        "overdueNetCents": str(proj.overdue_net_cents),
        "hasAnyNegativeBalance": proj.has_any_negative_balance,
        "months": [
            {
                "yearMonth": str(m.year_month),
                "openingBalanceCents": str(m.opening_balance_cents),
                "expectedInflowsCents": str(m.expected_inflows_cents),
                "expectedOutflowsCents": str(m.expected_outflows_cents),
                "budgetScenarioExtraOutflowCents": str(m.budget_scenario_extra_outflow_cents),
                "netResultCents": str(m.net_result_cents),
                "closingBalanceCents": str(m.closing_balance_cents),
                "lowestProjectedBalanceCents": str(m.lowest_projected_balance_cents),
                "lowestBalanceDate": m.lowest_balance_date.isoformat() if m.lowest_balance_date else None,
                "hasIntraMonthNegativeBalance": m.has_intra_month_negative_balance,
                "hasNegativeBalanceRisk": m.has_negative_balance_risk,
                "items": [
                    {
                        "id": it.id,
                        "title": it.title,
                        "subtitle": it.subtitle,
                        "date": it.date.isoformat(),
                        "signedAmountCents": str(it.signed_amount_cents),
                        "isOverdueAssumedToday": it.is_overdue_assumed_today,
                        "isVirtualCardCycle": it.is_virtual_card_cycle,
                        "isBudgetScenarioItem": it.is_budget_scenario_item,
                        "isNonIncomeInflow": it.is_non_income_inflow,
                        "isTransferItem": it.is_transfer_item,
                        "accountId": it.account_id,
                    }
                    for it in m.items
                ],
            }
            for m in proj.months
        ],
    }


@router.get("/planning/goals")
def get_planning_goals(
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    snap = load_consistent_snapshot(db)
    goals = PlanningEngine.compute_goal_summaries(snap, today)
    return {
        "asOfDate": today.isoformat(),
        "items": [
            {
                "id": g.goal.id,
                "revision": revs.get(("goal", g.goal.id), "1"),
                "name": g.goal.name,
                "targetCents": str(g.goal.target_cents),
                "totalReservedCents": str(g.total_reserved_cents),
                "remainingToTargetCents": str(g.remaining_to_target_cents),
                "progressPercent": g.progress_percent,
                "state": g.goal.state.value,
                "deadline": g.goal.deadline.isoformat() if g.goal.deadline else None,
                "allocationsByAccount": [
                    {"accountId": a.account.id, "accountName": a.account.name, "reservedCents": str(a.reserved_cents)}
                    for a in g.allocations_by_account
                ],
            }
            for g in goals
        ],
    }


@router.get("/accounts")
def list_accounts_web(
    asOfDate: date | None = Query(default=None),
    includeArchived: bool = Query(default=True),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    snap = load_consistent_snapshot(db)
    cons = AccountBalanceEngine.compute_consolidated(snap, today, include_archived=includeArchived)
    recs_by_id = {r.id: r for r in db.scalars(select(AccountRecord)).all()}
    return {
        "asOfDate": today.isoformat(),
        "totalBalanceCents": str(cons.total_balance_cents),
        "totalReservedCents": str(cons.total_reserved_cents),
        "totalFreeBalanceCents": str(cons.total_free_balance_cents),
        "items": [
            {
                **serialize_entity("account", recs_by_id[s.account.id]),
                "revision": revs.get(("account", s.account.id), "1"),
                "currentBalanceCents": str(s.current_balance_cents),
                "reservedCents": str(s.reserved_cents),
                "freeBalanceCents": str(s.free_balance_cents),
                "hasNegativeFreeBalanceWarning": s.has_negative_free_balance_warning,
            }
            for s in cons.account_summaries
            if s.account.id in recs_by_id
        ],
    }


@router.get("/categories")
def list_categories_web(
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    rows = db.scalars(select(CategoryRecord).order_by(CategoryRecord.type, CategoryRecord.name)).all()
    return {
        "items": [
            {**serialize_entity("category", r), "revision": revs.get(("category", r.id), "1")}
            for r in rows
        ]
    }


@router.get("/transactions")
def list_transactions_web(
    startDate: date | None = Query(default=None),
    endDate: date | None = Query(default=None),
    accountId: str | None = Query(default=None),
    categoryId: str | None = Query(default=None),
    txType: str | None = Query(default=None, alias="type"),
    q: str | None = Query(default=None),
    sort: str = Query(default="DATE_DESC"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    snap = load_consistent_snapshot(db)
    needle = q.strip().lower() if q and q.strip() else None

    filtered = []
    for tx in snap.transactions:
        if startDate is not None and tx.date < startDate:
            continue
        if endDate is not None and tx.date > endDate:
            continue
        if accountId is not None and tx.account_id != accountId:
            continue
        if categoryId is not None and tx.category_id != categoryId:
            continue
        if txType is not None and tx.type.value != txType:
            continue
        if needle is not None:
            hay = " ".join(filter(None, [tx.description, tx.detail, tx.note])).lower()
            if needle not in hay:
                continue
        filtered.append(tx)

    if sort == "DATE_ASC":
        filtered.sort(key=lambda t: (t.date, t.time is None, t.time or date.min, t.created_at, t.id))
    elif sort == "AMOUNT_DESC":
        filtered.sort(key=lambda t: (-t.amount_cents, -t.date.toordinal(), t.id))
    elif sort == "AMOUNT_ASC":
        filtered.sort(key=lambda t: (t.amount_cents, -t.date.toordinal(), t.id))
    else:  # DATE_DESC
        filtered.sort(
            key=lambda t: (
                t.date,
                t.time is not None,
                t.time.isoformat() if t.time else "",
                t.created_at,
                t.id,
            ),
            reverse=True,
        )

    total_count = len(filtered)
    total_amount = sum(t.amount_cents for t in filtered)
    page = filtered[offset : offset + limit]

    return {
        "totalCount": total_count,
        "totalAmountCents": str(total_amount),
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": t.id,
                "revision": revs.get(("transaction", t.id), "1"),
                "type": t.type.value,
                "direction": t.direction.value,
                "description": t.description,
                "amountCents": str(t.amount_cents),
                "categoryId": t.category_id,
                "detail": t.detail,
                "date": t.date.isoformat(),
                "time": fmt_time(t.time),
                "note": t.note,
                "accountId": t.account_id,
                "sourceType": t.source_type,
                "sourceId": t.source_id,
                "createdAt": fmt_utc(t.created_at),
                "updatedAt": fmt_utc(t.updated_at),
            }
            for t in page
        ],
    }


@router.get("/transfers")
def list_transfers_web(
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    rows = db.scalars(select(TransferRecord).order_by(TransferRecord.date.desc(), TransferRecord.created_at.desc())).all()
    return {
        "items": [{**serialize_entity("transfer", r), "revision": revs.get(("transfer", r.id), "1")} for r in rows]
    }


@router.get("/credit-cards")
def list_credit_cards_web(
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    snap = load_consistent_snapshot(db)
    cards = CreditCardEngine.build_card_summaries(snap, today)
    return {
        "items": [
            {
                "id": cs.card.id,
                "revision": revs.get(("credit_card", cs.card.id), "1"),
                "accountId": cs.card.account_id,
                "name": cs.card.name,
                "limitCents": str(cs.card.limit_cents) if cs.card.limit_cents is not None else None,
                "closingDay": cs.card.closing_day,
                "dueDay": cs.card.due_day,
                "colorHex": cs.card.color_hex,
                "archived": cs.card.archived,
                "openDebtCents": str(cs.open_debt_cents),
                "estimatedAvailableLimitCents": (
                    str(cs.estimated_available_limit_cents) if cs.estimated_available_limit_cents is not None else None
                ),
            }
            for cs in cards
        ]
    }


@router.get("/invoices")
def list_invoices_web(
    cardId: str | None = Query(default=None),
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    snap = load_consistent_snapshot(db)
    invs = CreditCardEngine.build_invoice_summaries(snap, today)
    if cardId is not None:
        invs = [i for i in invs if i.card.id == cardId]
    active_cc_ant_ids = {
        a.id for a in snap.credit_installment_anticipations if a.status == AnticipationStatus.ACTIVE
    }
    active_ant_item_by_inst = {
        it.installment_id: it
        for it in snap.credit_installment_anticipation_items
        if it.anticipation_id in active_cc_ant_ids
    }
    return {
        "items": [
            {
                "id": inv.invoice.id,
                "revision": revs.get(("invoice", inv.invoice.id), "1"),
                "cardId": inv.card.id,
                "cardName": inv.card.name,
                "cycle": str(inv.invoice.cycle),
                "closingDate": inv.invoice.closing_date.isoformat(),
                "dueDate": inv.invoice.due_date.isoformat(),
                "grossCents": str(inv.gross_cents),
                "refundCents": str(inv.refund_cents),
                "anticipationDiscountCents": str(inv.anticipation_discount_cents),
                "adjustmentCents": str(inv.adjustment_cents),
                "netTotalCents": str(inv.net_total_cents),
                "historicalPaidCents": str(inv.historical_paid_cents),
                "cashPaidCents": str(inv.cash_paid_cents),
                "totalPaidCents": str(inv.total_paid_cents),
                "remainingCents": str(inv.remaining_cents),
                "status": inv.status.value,
                "hasPartialPayment": inv.has_partial_payment,
                "items": [
                    {
                        "installmentId": it.installment.id,
                        "purchaseId": it.purchase.id,
                        "purchaseRevision": revs.get(("credit_purchase", it.purchase.id), "1"),
                        "description": it.purchase.description,
                        "categoryId": it.purchase.category_id,
                        "purchaseDate": it.purchase.date.isoformat(),
                        "sequence": it.installment.sequence,
                        "installmentCount": it.purchase.installment_count,
                        "amountCents": str(it.installment.amount_cents),
                        "refundCents": str(it.refund_cents),
                        "anticipationDiscountCents": str(it.anticipation_discount_cents),
                        "adjustedCents": str(it.adjusted_cents),
                        "netAmountCents": str(it.net_amount_cents),
                        "totalPaidCents": str(it.total_paid_cents),
                        "remainingCents": str(it.remaining_cents),
                        "isAnticipated": it.installment.id in active_ant_item_by_inst,
                        "originalInvoiceCycle": (
                            str(active_ant_item_by_inst[it.installment.id].from_cycle)
                            if it.installment.id in active_ant_item_by_inst
                            else None
                        ),
                    }
                    for it in inv.items
                ],
                "payments": [
                    {
                        "id": p.id,
                        "revision": revs.get(("invoice_payment", p.id), "1"),
                        "accountId": p.account_id,
                        "amountCents": str(p.amount_cents),
                        "date": p.date.isoformat(),
                        "note": p.note,
                    }
                    for p in inv.payments
                ],
                "adjustments": [
                    {
                        "id": a.id,
                        "purchaseId": a.purchase_id,
                        "installmentId": a.installment_id,
                        "anticipationId": a.anticipation_id,
                        "kind": a.kind.value,
                        "amountCents": str(a.amount_cents),
                        "date": a.date.isoformat(),
                        "reason": a.reason,
                    }
                    for a in inv.adjustments
                ],
            }
            for inv in invs
        ]
    }


def _serialize_credit_purchase_summary(
    ps: Any,
    *,
    db: Session,
    revs: dict[tuple[str, str], str],
    inv_summaries_by_id: dict[str, Any],
    as_of_date: date,
) -> dict[str, Any]:
    p = ps.purchase
    amounts = [it.installment.amount_cents for it in ps.installments]

    ant_rows = db.scalars(
        select(CreditInstallmentAnticipationRecord)
        .where(CreditInstallmentAnticipationRecord.purchase_id == p.id)
        .order_by(CreditInstallmentAnticipationRecord.created_at.desc())
    ).all()
    ant_ids = [a.id for a in ant_rows]
    ant_items_by_ant: dict[str, list[CreditInstallmentAnticipationItemRecord]] = {}
    if ant_ids:
        for ait in db.scalars(
            select(CreditInstallmentAnticipationItemRecord)
            .where(CreditInstallmentAnticipationItemRecord.anticipation_id.in_(ant_ids))
            .order_by(CreditInstallmentAnticipationItemRecord.sequence.asc())
        ).all():
            ant_items_by_ant.setdefault(ait.anticipation_id, []).append(ait)

    active_ant_item_by_inst: dict[str, CreditInstallmentAnticipationItemRecord] = {}
    serialized_ants: list[dict[str, Any]] = []
    for a in ant_rows:
        aitems = ant_items_by_ant.get(a.id, [])
        if a.status == AnticipationStatus.ACTIVE.value:
            for ait in aitems:
                active_ant_item_by_inst[ait.installment_id] = ait
        block = evaluate_credit_anticipation_reversal_block(db, a, as_of_date) if a.status == AnticipationStatus.ACTIVE.value else ("ANTICIPATION_ALREADY_REVERSED", "Antecipação já revertida.")
        serialized_ants.append(
            {
                "id": a.id,
                "revision": revs.get(("credit_installment_anticipation", a.id), "1"),
                "purchaseId": a.purchase_id,
                "cardId": a.card_id,
                "targetInvoiceId": a.target_invoice_id,
                "targetCycle": a.target_cycle,
                "date": a.date.isoformat(),
                "nominalTotalCents": str(a.nominal_total_cents),
                "discountCents": str(a.discount_cents),
                "netTotalCents": str(a.net_total_cents),
                "note": a.note,
                "status": a.status,
                "reversedAt": fmt_utc(a.reversed_at) if a.reversed_at else None,
                "reversalReason": a.reversal_reason,
                "createdAt": fmt_utc(a.created_at),
                "canReverse": block is None,
                "reverseBlockedReason": block[1] if block is not None else None,
                "items": [
                    {
                        "id": ait.id,
                        "installmentId": ait.installment_id,
                        "sequence": ait.sequence,
                        "fromInvoiceId": ait.from_invoice_id,
                        "fromCycle": ait.from_cycle,
                        "toInvoiceId": ait.to_invoice_id,
                        "toCycle": ait.to_cycle,
                        "nominalAmountCents": str(ait.nominal_amount_cents),
                        "discountAllocatedCents": str(ait.discount_allocated_cents),
                        "netAmountCents": str(ait.net_amount_cents),
                    }
                    for ait in aitems
                ],
            }
        )

    def _inst_anticipation_eligibility(it: Any) -> tuple[bool, str | None]:
        if ps.card.archived:
            return (False, "Cartão arquivado.")
        if it.installment.id in active_ant_item_by_inst:
            return (False, "Parcela já antecipada.")
        if it.is_paid:
            return (False, "Parcela já quitada.")
        if it.historical_paid_cents > 0 or it.allocated_paid_cents > 0:
            return (False, "Parcela parcialmente paga.")
        if it.adjusted_cents > 0:
            return (False, "Parcela possui estorno/ajuste registrado.")
        inv_s = inv_summaries_by_id.get(it.invoice.id)
        if inv_s is not None and inv_s.cash_paid_cents > 0:
            return (False, "Fatura de origem já possui pagamento registrado.")
        return (True, None)

    return {
        "id": p.id,
        "revision": revs.get(("credit_purchase", p.id), "1"),
        "cardId": p.card_id,
        "categoryId": p.category_id,
        "description": p.description,
        "detail": p.detail,
        "totalCents": str(p.total_cents),
        "date": p.date.isoformat(),
        "time": fmt_time(p.time),
        "installmentCount": p.installment_count,
        "firstCycle": str(p.first_cycle),
        "historicalPaidCount": p.historical_paid_count,
        "note": p.note,
        "createdAt": fmt_utc(p.created_at),
        "updatedAt": fmt_utc(p.updated_at),
        "refundCents": str(ps.refund_cents),
        "anticipationDiscountCents": str(ps.anticipation_discount_cents),
        "adjustmentCents": str(ps.adjustment_cents),
        "netTotalCents": str(ps.net_total_cents),
        "paidCents": str(ps.paid_cents),
        "remainingCents": str(ps.remaining_cents),
        "paidInstallmentCount": ps.paid_installment_count,
        "hasCashPayments": ps.has_cash_payments,
        "hasCustomInstallments": is_custom_installment_distribution(p.total_cents, amounts),
        "hasActiveAnticipations": any(a.status == AnticipationStatus.ACTIVE.value for a in ant_rows),
        "anticipations": serialized_ants,
        "installments": [
            {
                "id": it.installment.id,
                "revision": revs.get(("credit_installment", it.installment.id), "1"),
                "sequence": it.installment.sequence,
                "invoiceId": it.invoice.id,
                "invoiceCycle": str(it.invoice.cycle),
                "closingDate": it.invoice.closing_date.isoformat(),
                "dueDate": it.invoice.due_date.isoformat(),
                "invoiceStatus": (
                    inv_summaries_by_id[it.invoice.id].status.value
                    if it.invoice.id in inv_summaries_by_id
                    else "OPEN"
                ),
                "isInvoiceClosed": it.invoice.closing_date <= as_of_date,
                "amountCents": str(it.installment.amount_cents),
                "historicalPaidCents": str(it.installment.historical_paid_cents),
                "isHistoricalPaid": it.installment.historical_paid_cents > 0,
                "refundCents": str(it.refund_cents),
                "anticipationDiscountCents": str(it.anticipation_discount_cents),
                "adjustedCents": str(it.adjusted_cents),
                "netAmountCents": str(it.net_amount_cents),
                "allocatedPaidCents": str(it.allocated_paid_cents),
                "totalPaidCents": str(it.total_paid_cents),
                "remainingCents": str(it.remaining_cents),
                "hasCashPayments": it.allocated_paid_cents > 0,
                "hasAdjustments": it.adjusted_cents > 0,
                "invoiceHasCashPayments": (
                    inv_summaries_by_id[it.invoice.id].cash_paid_cents > 0
                    if it.invoice.id in inv_summaries_by_id
                    else False
                ),
                "isAnticipated": it.installment.id in active_ant_item_by_inst,
                "activeAnticipationId": (
                    active_ant_item_by_inst[it.installment.id].anticipation_id
                    if it.installment.id in active_ant_item_by_inst
                    else None
                ),
                "originalInvoiceCycle": (
                    active_ant_item_by_inst[it.installment.id].from_cycle
                    if it.installment.id in active_ant_item_by_inst
                    else None
                ),
                "anticipatedToCycle": (
                    active_ant_item_by_inst[it.installment.id].to_cycle
                    if it.installment.id in active_ant_item_by_inst
                    else None
                ),
                "canAnticipate": _inst_anticipation_eligibility(it)[0],
                "anticipationIneligibleReason": _inst_anticipation_eligibility(it)[1],
            }
            for it in ps.installments
        ],
    }


@router.get("/credit-purchases")
def list_credit_purchases_web(
    cardId: str | None = Query(default=None),
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    snap = load_consistent_snapshot(db)
    inv_summaries_by_id = {
        inv.invoice.id: inv for inv in CreditCardEngine.build_invoice_summaries(snap, today)
    }
    purchases = CreditCardEngine.build_purchase_summaries(snap, today)
    if cardId is not None:
        purchases = [ps for ps in purchases if ps.purchase.card_id == cardId]
    return {
        "items": [
            _serialize_credit_purchase_summary(
                ps,
                db=db,
                revs=revs,
                inv_summaries_by_id=inv_summaries_by_id,
                as_of_date=today,
            )
            for ps in purchases
        ]
    }


@router.get("/credit-purchases/{purchase_id}")
def get_credit_purchase_web(
    purchase_id: str,
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    snap = load_consistent_snapshot(db)
    inv_summaries_by_id = {
        inv.invoice.id: inv for inv in CreditCardEngine.build_invoice_summaries(snap, today)
    }
    ps = next(
        (item for item in CreditCardEngine.build_purchase_summaries(snap, today) if item.purchase.id == purchase_id),
        None,
    )
    if ps is None:
        raise AppError(status_code=404, code="PURCHASE_NOT_FOUND", message="Compra no cartão não encontrada.")
    return _serialize_credit_purchase_summary(
        ps,
        db=db,
        revs=revs,
        inv_summaries_by_id=inv_summaries_by_id,
        as_of_date=today,
    )


@router.get("/loans")
def list_loans_web(
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    snap = load_consistent_snapshot(db)
    loans = LoanEngine.build_loan_summaries(snap, today)

    all_loan_ants = db.scalars(
        select(LoanInstallmentAnticipationRecord).order_by(LoanInstallmentAnticipationRecord.created_at.desc())
    ).all()
    ants_by_loan: dict[str, list[LoanInstallmentAnticipationRecord]] = {}
    for la in all_loan_ants:
        ants_by_loan.setdefault(la.loan_id, []).append(la)
    all_loan_ant_items = db.scalars(
        select(LoanInstallmentAnticipationItemRecord).order_by(LoanInstallmentAnticipationItemRecord.sequence.asc())
    ).all()
    ant_items_by_ant: dict[str, list[LoanInstallmentAnticipationItemRecord]] = {}
    for lait in all_loan_ant_items:
        ant_items_by_ant.setdefault(lait.anticipation_id, []).append(lait)

    result_items: list[dict[str, Any]] = []
    for ls in loans:
        loan_ants = ants_by_loan.get(ls.loan.id, [])
        active_ant_by_inst: dict[str, str] = {}
        serialized_ants: list[dict[str, Any]] = []
        for a in loan_ants:
            aitems = ant_items_by_ant.get(a.id, [])
            if a.status == AnticipationStatus.ACTIVE.value:
                for ait in aitems:
                    active_ant_by_inst[ait.installment_id] = a.id
            block = (
                evaluate_loan_anticipation_reversal_block(db, a)
                if a.status == AnticipationStatus.ACTIVE.value
                else ("ANTICIPATION_ALREADY_REVERSED", "Antecipação já revertida.")
            )
            serialized_ants.append(
                {
                    "id": a.id,
                    "revision": revs.get(("loan_installment_anticipation", a.id), "1"),
                    "loanId": a.loan_id,
                    "accountId": a.account_id,
                    "date": a.date.isoformat(),
                    "time": fmt_time(a.time),
                    "nominalTotalCents": str(a.nominal_total_cents),
                    "actualPayCents": str(a.actual_pay_cents),
                    "discountCents": str(a.discount_cents),
                    "note": a.note,
                    "status": a.status,
                    "reversedAt": fmt_utc(a.reversed_at) if a.reversed_at else None,
                    "reversalReason": a.reversal_reason,
                    "createdAt": fmt_utc(a.created_at),
                    "canReverse": block is None,
                    "reverseBlockedReason": block[1] if block is not None else None,
                    "items": [
                        {
                            "id": ait.id,
                            "installmentId": ait.installment_id,
                            "sequence": ait.sequence,
                            "dueDate": ait.due_date.isoformat(),
                            "nominalRemainingCents": str(ait.nominal_remaining_cents),
                            "paidCents": str(ait.paid_cents),
                            "discountCents": str(ait.discount_cents),
                            "paymentId": ait.payment_id,
                            "cashTransactionId": ait.cash_transaction_id,
                            "adjustmentId": ait.adjustment_id,
                        }
                        for ait in aitems
                    ],
                }
            )
        result_items.append(
            {
                "id": ls.loan.id,
                "revision": revs.get(("loan", ls.loan.id), "1"),
                "lender": ls.loan.lender,
                "name": ls.loan.name,
                "principalCents": str(ls.loan.principal_cents) if ls.loan.principal_cents is not None else None,
                "interestAndFeesCents": (
                    str(ls.loan.interest_and_fees_cents) if ls.loan.interest_and_fees_cents is not None else None
                ),
                "date": ls.loan.date.isoformat(),
                "receivedAccountId": ls.loan.received_account_id,
                "defaultPayerAccountId": ls.loan.default_payer_account_id,
                "isPreexisting": ls.loan.is_preexisting,
                "note": ls.loan.note,
                "totalContractedCents": str(ls.total_contracted_cents),
                "totalDiscountedCents": str(ls.total_discounted_cents),
                "netObligationCents": str(ls.net_obligation_cents),
                "totalPaidCents": str(ls.total_paid_cents),
                "remainingCents": str(ls.remaining_cents),
                "paidInstallmentCount": ls.paid_installment_count,
                "totalInstallmentCount": ls.total_installment_count,
                "monetaryProgressPercent": ls.monetary_progress_percent,
                "isPaidOff": ls.is_paid_off,
                "hasOverdue": ls.has_overdue,
                "hasActiveAnticipations": any(a.status == AnticipationStatus.ACTIVE.value for a in loan_ants),
                "anticipations": serialized_ants,
                "installments": [
                    {
                        "id": inst.installment.id,
                        "revision": revs.get(("loan_installment", inst.installment.id), "1"),
                        "sequence": inst.installment.sequence,
                        "dueDate": inst.installment.due_date.isoformat(),
                        "amountCents": str(inst.installment.amount_cents),
                        "adjustedReductionCents": str(inst.adjusted_reduction_cents),
                        "netAmountCents": str(inst.net_amount_cents),
                        "totalPaidCents": str(inst.total_paid_cents),
                        "remainingCents": str(inst.remaining_cents),
                        "state": inst.state.value,
                        "isAnticipated": inst.installment.id in active_ant_by_inst,
                        "activeAnticipationId": active_ant_by_inst.get(inst.installment.id),
                        "payments": [
                            {
                                "id": p.id,
                                "revision": revs.get(("loan_payment", p.id), "1"),
                                "accountId": p.account_id,
                                "amountCents": str(p.amount_cents),
                                "date": p.date.isoformat(),
                                "note": p.note,
                                "anticipationId": p.anticipation_id,
                            }
                            for p in inst.payments
                        ],
                    }
                    for inst in ls.installments
                ],
            }
        )
    return {"items": result_items}


def _ensure_rolling_recurring_horizon(
    db: Session,
    settings: Settings,
    *,
    today: date,
    request_id: str,
    horizon_months: int = PlanningEngine.DEFAULT_HORIZON_MONTHS,
) -> int:
    active_rules = db.scalars(
        select(RecurringRuleRecord).where(RecurringRuleRecord.active.is_(True))
    ).all()
    if not active_rules:
        return 0

    existing_by_rule: dict[str, set[date]] = {}
    for row in db.execute(
        select(RecurringOccurrenceRecord.rule_id, RecurringOccurrenceRecord.planned_date)
    ).all():
        existing_by_rule.setdefault(row[0], set()).add(row[1])

    total_created = 0
    for rule in active_rules:
        dom_rule = _recurring_rule_record_to_domain(rule)
        horizon_end = PlanningEngine.compute_generation_horizon_end(dom_rule, today, horizon_months)
        pairs = PlanningEngine.generate_planned_occurrences_in_range(
            dom_rule,
            dom_rule.start_date,
            horizon_end,
            max_occurrences=PlanningEngine.MAX_MATERIALIZED_OCCURRENCES,
        )
        existing_dates = existing_by_rule.get(rule.id, set())
        if any(planned_dt not in existing_dates for planned_dt, _eff in pairs):
            res = execute_operation(
                db,
                settings,
                operation_id=str(uuid.uuid4()),
                command="recurringOccurrence.generate",
                command_version=1,
                depends_on=[],
                expected_revisions=[],
                payload={"ruleId": rule.id, "horizonMonths": horizon_months},
                device_id=None,
                dataset_id=None,
                epoch=None,
                request_id=request_id,
                today_override=today,
            )
            if res.get("status") == "applied":
                total_created += len(res.get("changes", []))
    return total_created


@router.get("/recurring-rules")
def list_recurring_rules_web(
    request: Request,
    ensureHorizon: bool = Query(default=True),
    horizonMonths: int = Query(default=PlanningEngine.DEFAULT_HORIZON_MONTHS, ge=1, le=36),
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    generated_count = 0
    if ensureHorizon:
        request_id = getattr(request.state, "request_id", "req_unknown")
        generated_count = _ensure_rolling_recurring_horizon(
            db, settings, today=today, request_id=request_id, horizon_months=horizonMonths
        )
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    rules = db.scalars(select(RecurringRuleRecord).order_by(RecurringRuleRecord.created_at.desc())).all()
    occs = db.scalars(
        select(RecurringOccurrenceRecord).order_by(
            RecurringOccurrenceRecord.effective_date.asc(),
            RecurringOccurrenceRecord.planned_date.asc(),
        )
    ).all()
    return {
        "asOfDate": today.isoformat(),
        "horizonMonths": horizonMonths,
        "horizonEndDate": rolling_horizon_end(today, horizonMonths).isoformat(),
        "generatedCount": generated_count,
        "rules": [
            {**serialize_entity("recurring_rule", r), "revision": revs.get(("recurring_rule", r.id), "1")}
            for r in rules
        ],
        "occurrences": [
            {**serialize_entity("recurring_occurrence", o), "revision": revs.get(("recurring_occurrence", o.id), "1")}
            for o in occs
        ],
    }


@router.get("/reminders/evaluate")
def evaluate_reminders_web(
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    owner, _session = auth
    today = _owner_today(owner, asOfDate)
    snap = load_consistent_snapshot(db)
    alerts = ReminderEvaluator.evaluate(snap, today, timezone_name=owner.financial_timezone)
    return {
        "asOfDate": today.isoformat(),
        "items": [
            {
                "dedupKey": a.dedup_key,
                "type": a.type.value,
                "referenceId": a.reference_id,
                "targetDate": a.target_date.isoformat(),
                "title": a.title,
                "publicBody": a.public_body,
                "sensitiveBody": a.sensitive_body,
            }
            for a in alerts
        ],
    }


@router.get("/reminder-preferences")
def list_reminder_preferences_web(
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    state = ensure_dataset_state(db, settings)
    revs = _revisions_map(db, state.dataset_id)
    rows = db.scalars(select(ReminderPreferenceRecord).order_by(ReminderPreferenceRecord.type)).all()
    return {
        "items": [
            {**serialize_entity("reminder_preference", r), "revision": revs.get(("reminder_preference", r.id), "1")}
            for r in rows
        ]
    }


@router.get("/conflicts")
def list_conflicts_web(
    includeResolved: bool = Query(default=False),
    _auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {"items": list_reported_conflicts(db, include_resolved=includeResolved)}
