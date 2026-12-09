from __future__ import annotations

import io
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from app.domain.enums import AccountType, CashFlowDirection, CategoryType, FinancialMode, TransactionType
from app.domain.finance.models import Account, Category, FinanceSnapshot, Transaction
from app.domain.finance.report_exporter import (
    ExportScope,
    ReportExportOptions,
    export_csv_bytes,
    export_xlsx_bytes,
)
from tests.conftest import TEST_ORIGIN, login_and_get_csrf

EXPECTED_20_SHEETS = [
    "Resumo",
    "Contas",
    "Categorias",
    "Movimentações",
    "Transferências",
    "Cartões",
    "Compras",
    "Parcelas cartão",
    "Faturas",
    "Pagamentos fatura",
    "Empréstimos",
    "Parcelas empréstimo",
    "Pagamentos empréstimo",
    "Recorrências",
    "Ocorrências",
    "Orçamentos",
    "Metas",
    "Reservas",
    "Ajustes",
    "Metadados",
]


def test_xlsx_export_20_sheets_valid_xml_and_no_formula_injection() -> None:
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    today = date(2026, 12, 8)
    snap = FinanceSnapshot(
        accounts=[
            Account("acc1", "Nubank", AccountType.BANK, 100_000, date(2026, 1, 1), 0xFF7C3AED, "account_balance", False, now, now)
        ],
        categories=[
            Category("cat1", CategoryType.EXPENSE, "Mercado", 0xFF16A34A, "shopping_cart", False, now, now)
        ],
        transactions=[
            Transaction(
                "tx1",
                TransactionType.DIRECT_EXPENSE,
                CashFlowDirection.OUT,
                "=SUM(A1:A5) Ataque",
                12_345,
                "cat1",
                "Detalhe",
                today,
                None,
                "+formula",
                "acc1",
                None,
                None,
                now,
                now,
            )
        ],
    )

    raw_xlsx = export_xlsx_bytes(snap, ReportExportOptions(scope=ExportScope.COMPLETE, mode=FinancialMode.BUDGET, as_of_date=today))
    assert len(raw_xlsx) > 1000

    with zipfile.ZipFile(io.BytesIO(raw_xlsx), "r") as zf:
        names = set(zf.namelist())
        assert "[Content_Types].xml" in names
        assert "xl/workbook.xml" in names
        assert "xl/styles.xml" in names
        for i in range(1, 21):
            assert f"xl/worksheets/sheet{i}.xml" in names

        for name in names:
            if name.endswith(".xml") or name.endswith(".rels"):
                ET.fromstring(zf.read(name))

        wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
        for sheet_name in EXPECTED_20_SHEETS:
            assert f'name="{sheet_name}"' in wb_xml

        mov_xml = zf.read("xl/worksheets/sheet4.xml").decode("utf-8")
        assert 't="inlineStr"' in mov_xml
        assert "<f>" not in mov_xml
        assert 'state="frozen"' in mov_xml
        assert "<autoFilter" in mov_xml

    raw_csv = export_csv_bytes(snap, ReportExportOptions(scope=ExportScope.COMPLETE, as_of_date=today)).decode("utf-8")
    assert "'=SUM(A1:A5) Ataque" in raw_csv
    assert "'+formula" in raw_csv


def test_http_export_endpoints_require_auth_and_return_valid_downloads(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    assert client.get("/api/v1/exports/xlsx").status_code == 401
    assert client.get("/api/v1/exports/csv").status_code == 401

    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    acc_id = str(uuid.uuid4())
    cat_id = str(uuid.uuid4())
    assert client.post(
        "/api/v1/accounts",
        json={
            "payload": {
                "id": acc_id,
                "name": "Conta Export",
                "type": "BANK",
                "openingBalanceCents": "50000",
                "openingDate": "2026-01-01",
                "colorHex": 0xFF0D6E5B,
                "iconName": "account_balance",
            }
        },
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
    ).status_code == 200
    assert client.post(
        "/api/v1/categories",
        json={"payload": {"id": cat_id, "type": "EXPENSE", "name": "Mercado", "colorHex": 0xFF16A34A, "iconName": "shopping_cart"}},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
    ).status_code == 200

    xlsx_resp = client.get("/api/v1/exports/xlsx?scope=COMPLETE&mode=BUDGET&asOfDate=2026-12-08")
    assert xlsx_resp.status_code == 200
    assert "spreadsheetml" in xlsx_resp.headers["content-type"]
    with zipfile.ZipFile(io.BytesIO(xlsx_resp.content), "r") as zf:
        assert "xl/workbook.xml" in zf.namelist()

    csv_resp = client.get("/api/v1/exports/csv?scope=COMPLETE&asOfDate=2026-12-08")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert "ID;Data;Tipo" in csv_resp.content.decode("utf-8")
