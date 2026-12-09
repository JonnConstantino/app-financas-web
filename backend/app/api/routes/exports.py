from __future__ import annotations

from datetime import date
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_web_session
from app.application.snapshot_mapper import load_consistent_snapshot
from app.core.errors import AppError
from app.core.security import utc_now
from app.domain.enums import FinancialMode
from app.domain.finance.report_exporter import (
    ExportScope,
    ReportExportOptions,
    export_csv_bytes,
    export_xlsx_bytes,
)
from app.infrastructure.db.models.auth import OwnerAccount, WebSession

router = APIRouter(prefix="/exports", tags=["Exports"])


def _resolve_options(
    owner: OwnerAccount,
    scope: ExportScope,
    mode: FinancialMode,
    start_date: date | None,
    end_date: date | None,
    as_of_date: date | None,
) -> ReportExportOptions:
    today = as_of_date or utc_now().astimezone(ZoneInfo(owner.financial_timezone)).date()
    if start_date and end_date and end_date < start_date:
        raise AppError(status_code=422, code="INVALID_DATE_RANGE", message="endDate não pode ser anterior a startDate.")
    return ReportExportOptions(
        scope=scope,
        mode=mode,
        as_of_date=today,
        start_date=start_date,
        end_date=end_date,
    )


@router.get("/xlsx")
def download_xlsx_export(
    scope: ExportScope = Query(default=ExportScope.COMPLETE),
    mode: FinancialMode = Query(default=FinancialMode.BUDGET),
    startDate: date | None = Query(default=None),
    endDate: date | None = Query(default=None),
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
) -> Response:
    owner, _session = auth
    opts = _resolve_options(owner, scope, mode, startDate, endDate, asOfDate)
    snap = load_consistent_snapshot(db)
    raw = export_xlsx_bytes(snap, opts)
    filename = f"financas-{opts.as_of_date.isoformat()}-{opts.scope.value.lower()}.xlsx"
    return Response(
        content=raw,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/csv")
def download_csv_export(
    scope: ExportScope = Query(default=ExportScope.COMPLETE),
    mode: FinancialMode = Query(default=FinancialMode.BUDGET),
    startDate: date | None = Query(default=None),
    endDate: date | None = Query(default=None),
    asOfDate: date | None = Query(default=None),
    auth: tuple[OwnerAccount, WebSession] = Depends(require_web_session),
    db: Session = Depends(get_db),
) -> Response:
    owner, _session = auth
    opts = _resolve_options(owner, scope, mode, startDate, endDate, asOfDate)
    snap = load_consistent_snapshot(db)
    raw = export_csv_bytes(snap, opts)
    filename = f"financas-movimentacoes-{opts.as_of_date.isoformat()}.csv"
    return Response(
        content=raw,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
