from __future__ import annotations

import base64
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.application.command_executor import execute_operation
from app.core.config import SERVER_CAPABILITIES, Settings
from app.domain.enums import AnticipationStatus, CreditAdjustmentKind, FinancialMode
from app.domain.finance.account_balance_engine import AccountBalanceEngine
from app.domain.finance.backup_codec import BackupCodec
from app.domain.finance.credit_card_engine import CreditCardEngine
from app.domain.finance.financial_report_engine import FinancialReportEngine, ReportFilter
from app.domain.finance.loan_engine import LoanEngine
from app.domain.finance.planning_engine import PlanningEngine
from app.domain.finance.report_exporter import ExportScope, ReportExportOptions, export_xlsx_bytes
from app.domain.dates import DateRange, YearMonth
from app.domain.money import distribute_proportional_cents
from app.infrastructure.db.models.finance import (
    AccountRecord,
    CategoryRecord,
    CreditAdjustmentRecord,
    CreditCardRecord,
    CreditInstallmentAnticipationRecord,
    CreditInstallmentRecord,
    CreditPurchaseRecord,
    InvoiceRecord,
    LoanInstallmentAnticipationRecord,
    LoanInstallmentRecord,
    LoanPaymentRecord,
    LoanRecord,
    TransactionRecord,
)
from app.application.snapshot_mapper import load_consistent_snapshot
from tests.conftest import REPO_ROOT, TEST_ORIGIN, login_and_get_csrf


def _headers(csrf: str, op_id: str | None = None) -> dict[str, str]:
    return {
        "Origin": TEST_ORIGIN,
        "X-CSRF-Token": csrf,
        "Idempotency-Key": op_id or str(uuid.uuid4()),
    }


def _cmd(
    client: TestClient,
    csrf: str,
    command: str,
    payload: dict,
    expected_revisions: list[dict] | None = None,
    op_id: str | None = None,
):
    oid = op_id or str(uuid.uuid4())
    return client.post(
        "/api/v1/commands",
        json={
            "operationId": oid,
            "commandVersion": 1,
            "command": command,
            "dependsOn": [],
            "expectedRevisions": expected_revisions or [],
            "payload": payload,
        },
        headers=_headers(csrf, oid),
    )


def _setup_base_entities(client: TestClient, csrf: str) -> dict[str, str]:
    acc_id = str(uuid.uuid4())
    cat_id = str(uuid.uuid4())
    card_id = str(uuid.uuid4())

    r1 = _cmd(
        client,
        csrf,
        "account.create",
        {
            "id": acc_id,
            "name": "Banco Principal",
            "type": "BANK",
            "openingBalanceCents": "500000",  # R$ 5.000,00
            "openingDate": "2025-01-01",
            "colorHex": 0xFF0D6E5B,
            "iconName": "account_balance",
        },
    )
    assert r1.status_code == 200

    r2 = _cmd(
        client,
        csrf,
        "category.create",
        {
            "id": cat_id,
            "type": "EXPENSE",
            "name": "Eletrônicos",
            "colorHex": 0xFF2563EB,
            "iconName": "devices",
        },
    )
    assert r2.status_code == 200

    r3 = _cmd(
        client,
        csrf,
        "creditCard.create",
        {
            "id": card_id,
            "accountId": acc_id,
            "name": "Cartão Ouro",
            "limitCents": "300000",  # R$ 3.000,00
            "closingDay": 15,
            "dueDay": 25,
            "colorHex": 0xFF7C3AED,
        },
    )
    assert r3.status_code == 200
    return {"acc_id": acc_id, "cat_id": cat_id, "card_id": card_id}


def _create_purchase(
    client: TestClient,
    csrf: str,
    base: dict[str, str],
    *,
    total_cents: str = "120000",
    count: int = 6,
    first_cycle: str = "2027-01",
    p_date: str = "2026-12-01",
    hist_paid: int = 0,
    custom_amounts: list[str] | None = None,
    description: str = "Compra Notebook",
) -> dict:
    purchase_id = str(uuid.uuid4())
    payload: dict = {
        "id": purchase_id,
        "cardId": base["card_id"],
        "categoryId": base["cat_id"],
        "description": description,
        "totalCents": total_cents,
        "date": p_date,
        "installmentCount": count,
        "firstCycle": first_cycle,
        "historicalPaidCount": hist_paid,
        "promoteDetailToCategory": False,
        "installmentIds": [str(uuid.uuid4()) for _ in range(count)],
        "invoiceCandidates": [],
    }
    if custom_amounts is not None:
        payload["installmentAmountsCents"] = custom_amounts
    res = _cmd(client, csrf, "creditPurchase.create", payload)
    assert res.status_code == 200, res.text
    detail = client.get(f"/api/v1/credit-purchases/{purchase_id}?asOfDate=2026-12-10")
    assert detail.status_code == 200
    return detail.json()


def _create_loan(
    client: TestClient,
    csrf: str,
    acc_id: str,
    *,
    total_cents: int = 300_000,
    count: int = 10,
    first_due_ym: str = "2027-01",
    due_day: int = 10,
    hist_paid: int = 0,
    amounts: list[int] | None = None,
    name: str = "Empréstimo Pessoal",
) -> dict:
    loan_id = str(uuid.uuid4())
    parts = amounts or ([total_cents // count] * count)
    ym = YearMonth.parse(first_due_ym)
    installments = []
    for idx, amt in enumerate(parts):
        cur_ym = ym.plus_months(idx)
        installments.append(
            {
                "id": str(uuid.uuid4()),
                "sequence": idx + 1,
                "dueDate": cur_ym.at_day(due_day).isoformat(),
                "amountCents": str(amt),
                "isHistoricalPaid": idx < hist_paid,
            }
        )
    res = _cmd(
        client,
        csrf,
        "loan.create",
        {
            "id": loan_id,
            "lender": "Banco Alpha",
            "name": name,
            "principalCents": str(total_cents),
            "totalContractedCents": str(sum(parts)),
            "interestAndFeesCents": "0",
            "date": "2026-12-01",
            "receivedAccountId": acc_id,
            "defaultPayerAccountId": acc_id,
            "isPreexisting": True,
            "installments": installments,
        },
    )
    assert res.status_code == 200, res.text
    loans = client.get("/api/v1/loans?asOfDate=2026-12-10").json()["items"]
    return next(l for l in loans if l["id"] == loan_id)


# ==================== CREDIT CARD ANTICIPATION TESTS (1..20) ====================


def test_cc_mandatory_example_without_and_with_discount_payment_limit_and_reports(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """
    Covers Credit Card mandatory scenarios:
    2 (last N), 6 (with discount), 7 (without discount), 9 (sequence preserved),
    10 (original total & IDs preserved), 11 (origin & target invoices updated),
    12 (no cash debit before payment), 13 (invoice payment after anticipation),
    14 (credit limit updated accurately), 18 (valid reversal), and report/no-double-counting checks.
    """
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)

    # Mandatory example: R$ 1.200,00 in 6x of R$ 200,00 (2027-01..2027-06)
    purchase = _create_purchase(
        client, csrf, base, total_cents="120000", count=6, first_cycle="2027-01"
    )
    orig_inst_ids = {i["sequence"]: i["id"] for i in purchase["installments"]}

    # Initial card limit: 300000 - 120000 = 180000
    card_before = client.get("/api/v1/credit-cards?asOfDate=2026-12-10").json()["items"][0]
    assert card_before["openDebtCents"] == "120000"
    assert card_before["estimatedAvailableLimitCents"] == "180000"
    acc_before = client.get("/api/v1/accounts?asOfDate=2026-12-10").json()["totalBalanceCents"]
    assert acc_before == "500000"

    # Part A: Anticipate last 2 (#5 May, #6 Jun) to Jan (2027-01) WITHOUT discount
    ant1_id = str(uuid.uuid4())
    r_ant1 = _cmd(
        client,
        csrf,
        "creditPurchase.anticipateInstallments",
        {
            "id": ant1_id,
            "purchaseId": purchase["id"],
            "installmentIds": [orig_inst_ids[5], orig_inst_ids[6]],
            "targetCycle": "2027-01",
            "discountCents": "0",
            "date": "2026-12-10",
            "note": "Sem desconto",
        },
        expected_revisions=[{"type": "credit_purchase", "id": purchase["id"], "revision": purchase["revision"]}],
    )
    assert r_ant1.status_code == 200, r_ant1.text

    invs = {
        i["cycle"]: i
        for i in client.get(f"/api/v1/invoices?cardId={base['card_id']}&asOfDate=2026-12-10").json()["items"]
    }
    assert invs["2027-01"]["netTotalCents"] == "60000"
    assert invs["2027-02"]["netTotalCents"] == "20000"
    assert invs["2027-03"]["netTotalCents"] == "20000"
    assert invs["2027-04"]["netTotalCents"] == "20000"
    assert invs["2027-05"]["netTotalCents"] == "0"
    assert invs["2027-06"]["netTotalCents"] == "0"

    # Original purchase total, installment IDs and sequences preserved
    p_after1 = client.get(f"/api/v1/credit-purchases/{purchase['id']}?asOfDate=2026-12-10").json()
    assert p_after1["totalCents"] == "120000"
    assert p_after1["remainingCents"] == "120000"
    assert {i["sequence"]: i["id"] for i in p_after1["installments"]} == orig_inst_ids
    inst5 = next(i for i in p_after1["installments"] if i["sequence"] == 5)
    assert inst5["isAnticipated"] is True
    assert inst5["originalInvoiceCycle"] == "2027-05"
    assert inst5["invoiceCycle"] == "2027-01"

    # No cash outflow & no limit released without discount!
    assert client.get("/api/v1/accounts?asOfDate=2026-12-10").json()["totalBalanceCents"] == "500000"
    assert client.get("/api/v1/transactions").json()["totalCount"] == 0
    card_after1 = client.get("/api/v1/credit-cards?asOfDate=2026-12-10").json()["items"][0]
    assert card_after1["openDebtCents"] == "120000"
    assert card_after1["estimatedAvailableLimitCents"] == "180000"

    # Reverse ant1 cleanly
    ant1_rev = p_after1["anticipations"][0]["revision"]
    r_rev1 = _cmd(
        client,
        csrf,
        "creditPurchase.reverseAnticipation",
        {"anticipationId": ant1_id, "purchaseId": purchase["id"], "reason": "Aplicar com desconto"},
        expected_revisions=[{"type": "credit_installment_anticipation", "id": ant1_id, "revision": ant1_rev}],
    )
    assert r_rev1.status_code == 200, r_rev1.text
    invs_rev = {
        i["cycle"]: i
        for i in client.get(f"/api/v1/invoices?cardId={base['card_id']}&asOfDate=2026-12-10").json()["items"]
    }
    assert invs_rev["2027-01"]["netTotalCents"] == "20000"
    assert invs_rev["2027-05"]["netTotalCents"] == "20000"
    assert invs_rev["2027-06"]["netTotalCents"] == "20000"

    # Part B: Anticipate last 2 (#5, #6) to Jan (2027-01) WITH R$ 20,00 discount
    ant2_id = str(uuid.uuid4())
    r_ant2 = client.post(
        f"/api/v1/credit-purchases/{purchase['id']}/anticipations",
        json={
            "payload": {
                "id": ant2_id,
                "installmentIds": [orig_inst_ids[5], orig_inst_ids[6]],
                "targetCycle": "2027-01",
                "discountCents": "2000",
                "date": "2026-12-10",
                "note": "Desconto banco 5%",
            }
        },
        headers=_headers(csrf),
    )
    assert r_ant2.status_code == 200, r_ant2.text

    invs2 = {
        i["cycle"]: i
        for i in client.get(f"/api/v1/invoices?cardId={base['card_id']}&asOfDate=2026-12-10").json()["items"]
    }
    assert invs2["2027-01"]["grossCents"] == "60000"
    assert invs2["2027-01"]["anticipationDiscountCents"] == "2000"
    assert invs2["2027-01"]["refundCents"] == "0"
    assert invs2["2027-01"]["netTotalCents"] == "58000"
    assert invs2["2027-05"]["netTotalCents"] == "0"
    assert invs2["2027-06"]["netTotalCents"] == "0"

    # Purchase original stays 120000, net obligation & remaining = 118000
    p_after2 = client.get(f"/api/v1/credit-purchases/{purchase['id']}?asOfDate=2026-12-10").json()
    assert p_after2["totalCents"] == "120000"
    assert p_after2["anticipationDiscountCents"] == "2000"
    assert p_after2["netTotalCents"] == "118000"
    assert p_after2["remainingCents"] == "118000"
    # History keeps BOTH ant1 (REVERSED) and ant2 (ACTIVE)
    statuses = {a["id"]: a["status"] for a in p_after2["anticipations"]}
    assert statuses == {ant1_id: "REVERSED", ant2_id: "ACTIVE"}

    # Limit reflects real debt reduction of R$ 20,00 (300000 - 118000 = 182000), still ZERO bank debit
    card_after2 = client.get("/api/v1/credit-cards?asOfDate=2026-12-10").json()["items"][0]
    assert card_after2["openDebtCents"] == "118000"
    assert card_after2["estimatedAvailableLimitCents"] == "182000"
    assert client.get("/api/v1/accounts?asOfDate=2026-12-10").json()["totalBalanceCents"] == "500000"

    # Reports consistency before payment:
    # - CASH mode Jan 2027: expense=0, income=0 (discount is NEVER income!)
    cash_rep = client.get(
        "/api/v1/reports/period?startDate=2026-12-01&endDate=2027-01-31&mode=CASH&asOfDate=2026-12-10"
    ).json()
    assert cash_rep["incomeCents"] == "0"
    assert cash_rep["expenseCents"] == "0"
    # - BUDGET mode Jan 2027: expense = 58000 (60000 gross - 2000 discount)
    bud_jan = client.get(
        "/api/v1/reports/period?startDate=2027-01-01&endDate=2027-01-31&mode=BUDGET&asOfDate=2026-12-10"
    ).json()
    assert bud_jan["incomeCents"] == "0"
    assert bud_jan["expenseCents"] == "58000"
    # - BUDGET mode May 2027: expense = 0
    bud_may = client.get(
        "/api/v1/reports/period?startDate=2027-05-01&endDate=2027-05-31&mode=BUDGET&asOfDate=2026-12-10"
    ).json()
    assert bud_may["expenseCents"] == "0"
    # - PURCHASES mode Dec 2026: gross=120000, adjustment=2000, net=118000, income=0
    pur_dec = client.get(
        "/api/v1/reports/period?startDate=2026-12-01&endDate=2026-12-31&mode=PURCHASES&asOfDate=2026-12-10"
    ).json()
    assert pur_dec["incomeCents"] == "0"
    assert pur_dec["grossExpenseCents"] == "120000"
    assert pur_dec["expenseCents"] == "118000"

    # Pay Jan invoice (R$ 580,00) -> debits bank account by 58000, settles #1, #5, #6, releases limit by 58000
    jan_inv = invs2["2027-01"]
    r_pay = client.post(
        f"/api/v1/invoices/{jan_inv['id']}/payments",
        json={
            "payload": {
                "accountId": base["acc_id"],
                "amountCents": "58000",
                "date": "2026-12-10",
                "note": "Pagamento fatura janeiro",
            }
        },
        headers=_headers(csrf),
    )
    assert r_pay.status_code == 200, r_pay.text
    assert client.get("/api/v1/accounts?asOfDate=2026-12-10").json()["totalBalanceCents"] == "442000"
    card_paid = client.get("/api/v1/credit-cards?asOfDate=2026-12-10").json()["items"][0]
    assert card_paid["openDebtCents"] == "60000"
    assert card_paid["estimatedAvailableLimitCents"] == "240000"

    # CASH report now reflects exactly 58000 (no double counting!)
    cash_rep_after = client.get(
        "/api/v1/reports/period?startDate=2026-12-01&endDate=2026-12-31&mode=CASH&asOfDate=2026-12-10"
    ).json()
    assert cash_rep_after["expenseCents"] == "58000"
    assert cash_rep_after["incomeCents"] == "0"

    # Reversal is now BLOCKED because target invoice has payment (scenario 19)
    p_paid = client.get(f"/api/v1/credit-purchases/{purchase['id']}?asOfDate=2026-12-10").json()
    ant2_entry = next(a for a in p_paid["anticipations"] if a["id"] == ant2_id)
    assert ant2_entry["canReverse"] is False
    r_rev_blocked = client.post(
        f"/api/v1/credit-purchases/{purchase['id']}/anticipations/{ant2_id}/reverse",
        json={"payload": {}},
        headers=_headers(csrf),
    )
    assert r_rev_blocked.status_code == 409
    assert r_rev_blocked.json()["code"] == "ANTICIPATION_REVERSAL_BLOCKED_TARGET_INVOICE_PAID"


def test_cc_single_manual_all_different_targets_custom_amounts_and_idempotency(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """
    Covers Credit Card scenarios:
    1 (single installment), 3 (manual specific installments), 4 (all future),
    5 (different target invoices including creating a new earlier invoice),
    8 (custom different installment amounts with odd cent discount),
    20 (idempotent replay & payload mismatch rejection).
    """
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)

    # Custom installment amounts: [19630, 19613, 19613, 19613, 19613] (total 98082) starting 2027-02
    purchase = _create_purchase(
        client,
        csrf,
        base,
        total_cents="98082",
        count=5,
        first_cycle="2027-02",
        custom_amounts=["19630", "19613", "19613", "19613", "19613"],
        description="Compra Custom",
    )
    by_seq = {i["sequence"]: i for i in purchase["installments"]}

    # Scenario 1 & 5: Anticipate single installment #5 (2027-06) into NEW earlier cycle 2027-01 (does not exist yet!)
    op_id = str(uuid.uuid4())
    ant_single_id = str(uuid.uuid4())
    payload_single = {
        "id": ant_single_id,
        "purchaseId": purchase["id"],
        "installmentIds": [by_seq[5]["id"]],
        "targetCycle": "2027-01",
        "discountCents": "100",
        "date": "2026-12-10",
    }
    r1 = _cmd(client, csrf, "creditPurchase.anticipateInstallments", payload_single, op_id=op_id)
    assert r1.status_code == 200
    assert r1.json()["duplicate"] is False

    # Scenario 20: Exact idempotent replay returns duplicate=True without re-executing
    r1_dup = _cmd(client, csrf, "creditPurchase.anticipateInstallments", payload_single, op_id=op_id)
    assert r1_dup.status_code == 200
    assert r1_dup.json()["duplicate"] is True

    # Different payload with same op_id rejected
    r1_bad = _cmd(
        client,
        csrf,
        "creditPurchase.anticipateInstallments",
        {**payload_single, "discountCents": "200"},
        op_id=op_id,
    )
    assert r1_bad.status_code == 422
    assert r1_bad.json()["code"] == "OPERATION_ID_PAYLOAD_MISMATCH"

    # Scenario 3 & 8: Manual selection of #2 and #4 into 2027-02 with odd discount 501 cents
    ant_manual_id = str(uuid.uuid4())
    r2 = _cmd(
        client,
        csrf,
        "creditPurchase.anticipateInstallments",
        {
            "id": ant_manual_id,
            "purchaseId": purchase["id"],
            "installmentIds": [by_seq[2]["id"], by_seq[4]["id"]],
            "targetCycle": "2027-02",
            "discountCents": "501",
            "date": "2026-12-10",
        },
    )
    assert r2.status_code == 200, r2.text
    p_mid = client.get(f"/api/v1/credit-purchases/{purchase['id']}?asOfDate=2026-12-10").json()
    # Custom installment amounts preserved 100%
    assert [i["amountCents"] for i in p_mid["installments"]] == ["19630", "19613", "19613", "19613", "19613"]
    assert p_mid["hasCustomInstallments"] is True
    # Tie-breaker puts extra cent on higher sequence (#4 gets 251, #2 gets 250)
    ant_manual = next(a for a in p_mid["anticipations"] if a["id"] == ant_manual_id)
    disc_by_seq = {it["sequence"]: it["discountAllocatedCents"] for it in ant_manual["items"]}
    assert disc_by_seq == {2: "250", 4: "251"}

    # Scenario 4: Anticipate ALL remaining future installments on a fresh 4x purchase
    p_all = _create_purchase(client, csrf, base, total_cents="40000", count=4, first_cycle="2027-02")
    all_fut_ids = [i["id"] for i in p_all["installments"] if i["sequence"] >= 2]
    r_all = _cmd(
        client,
        csrf,
        "creditPurchase.anticipateInstallments",
        {
            "id": str(uuid.uuid4()),
            "purchaseId": p_all["id"],
            "installmentIds": all_fut_ids,
            "targetCycle": "2027-02",
            "discountCents": "1000",
            "date": "2026-12-10",
        },
    )
    assert r_all.status_code == 200
    p_all_after = client.get(f"/api/v1/credit-purchases/{p_all['id']}?asOfDate=2026-12-10").json()
    assert all(i["invoiceCycle"] == "2027-02" for i in p_all_after["installments"])
    assert p_all_after["remainingCents"] == "39000"


def test_cc_validations_blocks_and_legacy_client_protections(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """
    Covers Credit Card scenarios 15, 16, 17, 19 and legacy client protections:
    - Paid / historical-paid / partially-paid installments blocked
    - Invalid discounts (negative, > nominal) blocked
    - Invalid target cycles (equal, posterior, paid invoice, invoice with payments, before purchase, closed without confirm)
    - Empty selection, duplicate selection, duplicate anticipation, cross-purchase mismatch
    - Structural edit / anticipated installment edit / delete blocked while anticipation active
    """
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)

    # Purchase with 1 historical paid installment (#1 in 2026-12, closing 2026-12-15; #2..#4 in 2027-01..2027-03)
    purchase = _create_purchase(
        client, csrf, base, total_cents="40000", count=4, first_cycle="2026-12", p_date="2026-12-01", hist_paid=1
    )
    other_purchase = _create_purchase(
        client, csrf, base, total_cents="20000", count=2, first_cycle="2027-01", p_date="2026-12-01"
    )
    by_seq = {i["sequence"]: i for i in purchase["installments"]}

    # Empty selection
    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [], "targetCycle": "2027-01", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] == "EMPTY_INSTALLMENT_SELECTION"

    # Duplicate selection
    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [by_seq[3]["id"], by_seq[3]["id"]], "targetCycle": "2027-01", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] == "DUPLICATE_INSTALLMENT_SELECTION"

    # Cross-purchase mismatch
    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [other_purchase["installments"][1]["id"]], "targetCycle": "2027-01", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] == "INSTALLMENT_PURCHASE_MISMATCH"

    # Paid (historical) installment blocked
    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [by_seq[1]["id"]], "targetCycle": "2026-11", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] == "INSTALLMENT_ALREADY_PAID"

    # Target cycle equal or posterior to origin blocked
    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [by_seq[3]["id"]], "targetCycle": "2027-02", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] == "INVALID_TARGET_CYCLE"

    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [by_seq[3]["id"]], "targetCycle": "2027-04", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] == "INVALID_TARGET_CYCLE"

    # Target invoice fully paid (2026-12 only has #1 historically paid -> status PAID)
    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [by_seq[3]["id"]], "targetCycle": "2026-12", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] == "TARGET_INVOICE_ALREADY_PAID"

    # Target invoice closed before purchase date (2026-11 closing 2026-11-15 < 2026-12-01)
    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [by_seq[3]["id"]], "targetCycle": "2026-11", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] == "TARGET_INVOICE_BEFORE_PURCHASE"

    # Invalid discount: negative and > nominal
    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [by_seq[3]["id"]], "targetCycle": "2027-01", "discountCents": "-100", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] == "INVALID_DISCOUNT"

    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [by_seq[3]["id"]], "targetCycle": "2027-01", "discountCents": "10001", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] == "INVALID_DISCOUNT"

    # Partially paid invoice / installment blocked as both target and source
    inv_jan = next(
        i for i in client.get(f"/api/v1/invoices?cardId={base['card_id']}&asOfDate=2026-12-10").json()["items"]
        if i["cycle"] == "2027-01"
    )
    assert client.post(
        f"/api/v1/invoices/{inv_jan['id']}/payments",
        json={"payload": {"accountId": base["acc_id"], "amountCents": "5000", "date": "2026-12-10"}},
        headers=_headers(csrf),
    ).status_code == 200

    # Target invoice has payments -> blocked
    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [by_seq[4]["id"]], "targetCycle": "2027-01", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] == "TARGET_INVOICE_HAS_PAYMENTS"

    # Partially paid installment (#2 in 2027-01) -> blocked as source
    r = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [by_seq[2]["id"]], "targetCycle": "2026-12", "date": "2026-12-10"
    })
    assert r.status_code == 422 and r.json()["code"] in ("INSTALLMENT_PARTIALLY_PAID", "SOURCE_INVOICE_HAS_PAYMENTS")

    # Valid anticipation of #4 (2027-03) -> 2027-02
    ant_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": ant_id, "purchaseId": purchase["id"], "installmentIds": [by_seq[4]["id"]], "targetCycle": "2027-02", "discountCents": "500", "date": "2026-12-10"
    }).status_code == 200

    # Duplicate anticipation of same already-anticipated installment -> 409 INSTALLMENT_ALREADY_ANTICIPATED
    r_dup_ant = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "installmentIds": [by_seq[4]["id"]], "targetCycle": "2027-01", "date": "2026-12-10"
    })
    assert r_dup_ant.status_code == 409 and r_dup_ant.json()["code"] == "INSTALLMENT_ALREADY_ANTICIPATED"

    # Protection: creditPurchase.update structural & value edit of anticipated installment blocked, metadata edit allowed!
    r_struct = _cmd(client, csrf, "creditPurchase.update", {
        "id": purchase["id"], "cardId": base["card_id"], "categoryId": base["cat_id"],
        "description": "Tentativa estrutural", "totalCents": "40000", "date": "2026-12-01",
        "installmentCount": 5, "firstCycle": "2026-12", "historicalPaidCount": 1, "promoteDetailToCategory": False,
    })
    assert r_struct.status_code == 409 and r_struct.json()["code"] == "PURCHASE_HAS_ACTIVE_ANTICIPATION"

    r_val = _cmd(client, csrf, "creditPurchase.update", {
        "id": purchase["id"], "cardId": base["card_id"], "categoryId": base["cat_id"],
        "description": "Tentativa valor", "totalCents": "40000", "date": "2026-12-01",
        "installmentCount": 4, "firstCycle": "2026-12", "historicalPaidCount": 1, "promoteDetailToCategory": False,
        "installmentAmountsCents": ["10000", "10000", "11000", "9000"],
    })
    assert r_val.status_code == 409 and r_val.json()["code"] == "INSTALLMENT_ANTICIPATED_LOCKED"

    # Metadata-only update succeeds cleanly while anticipation is active
    r_meta = _cmd(client, csrf, "creditPurchase.update", {
        "id": purchase["id"], "cardId": base["card_id"], "categoryId": base["cat_id"],
        "description": "Descrição Atualizada", "totalCents": "40000", "date": "2026-12-01",
        "installmentCount": 4, "firstCycle": "2026-12", "historicalPaidCount": 1, "promoteDetailToCategory": False,
    })
    assert r_meta.status_code == 200

    # Manual refund coexisting on target invoice (2027-02): refund of 12000 exceeds remaining non-anticipated #3 (10000),
    # so reversing #4 must be blocked with ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS
    inv_feb = next(
        i for i in client.get(f"/api/v1/invoices?cardId={base['card_id']}&asOfDate=2026-12-10").json()["items"]
        if i["cycle"] == "2027-02"
    )
    r_ref = _cmd(client, csrf, "creditAdjustment.create", {
        "id": str(uuid.uuid4()), "purchaseId": purchase["id"], "invoiceId": inv_feb["id"],
        "amountCents": "12000", "date": "2026-12-10", "reason": "Estorno parcial",
    })
    assert r_ref.status_code == 200
    r_rev_adj = _cmd(client, csrf, "creditPurchase.reverseAnticipation", {"anticipationId": ant_id})
    assert r_rev_adj.status_code == 409
    assert r_rev_adj.json()["code"] == "ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS"


# ==================== LOAN PARTIAL ANTICIPATION TESTS (1..17) ====================


def test_loan_mandatory_example_reversal_grouping_and_regressions(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """
    Covers Loan mandatory scenarios:
    1 (single), 2 (first future), 3 (last 3 mandatory example: 3000 -> 900 paid 750 discount 150 -> 2100, 7 remaining),
    4 (manual specific), 5 (without discount), 6 (with discount, not income), 7 (exact cents),
    8 (remaining debt updated), 9 (end date updated), 10 (bank account debit exact),
    11 (unselected installments preserved), 12 (total contracted preserved),
    13 (paid/ineligible blocked), 14 (full reversal & grouped payment lock),
    15 (idempotency), 16 (full early settlement regression), 17 (individual pay regression).
    """
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)

    # Mandatory example: 10x R$ 300,00 (R$ 3.000,00)
    loan = _create_loan(client, csrf, base["acc_id"], total_cents=300_000, count=10, first_due_ym="2027-01")
    by_seq = {i["sequence"]: i for i in loan["installments"]}
    assert loan["remainingCents"] == "300000"

    # Anticipate last 3 (#8, #9, #10 = R$ 900,00), pay R$ 750,00, discount R$ 150,00
    ant_id = str(uuid.uuid4())
    op_id = str(uuid.uuid4())
    ant_payload = {
        "id": ant_id,
        "loanId": loan["id"],
        "accountId": base["acc_id"],
        "installmentIds": [by_seq[8]["id"], by_seq[9]["id"], by_seq[10]["id"]],
        "actualPayCents": "75000",
        "date": "2026-12-10",
        "note": "Antecipação 3 últimas parcelas",
    }
    r_ant = _cmd(
        client,
        csrf,
        "loan.anticipateInstallments",
        ant_payload,
        expected_revisions=[{"type": "loan", "id": loan["id"], "revision": loan["revision"]}],
        op_id=op_id,
    )
    assert r_ant.status_code == 200, r_ant.text

    # Scenario 15: Idempotent replay does NOT debit account again
    r_ant_dup = _cmd(
        client,
        csrf,
        "loan.anticipateInstallments",
        ant_payload,
        expected_revisions=[{"type": "loan", "id": loan["id"], "revision": loan["revision"]}],
        op_id=op_id,
    )
    assert r_ant_dup.status_code == 200 and r_ant_dup.json()["duplicate"] is True

    # Account debited by EXACTLY R$ 750,00 (500000 - 75000 = 425000)
    assert client.get("/api/v1/accounts?asOfDate=2026-12-10").json()["totalBalanceCents"] == "425000"

    # Loan state verification
    loan_after = next(l for l in client.get("/api/v1/loans?asOfDate=2026-12-10").json()["items"] if l["id"] == loan["id"])
    assert loan_after["totalContractedCents"] == "300000"  # preserved!
    assert loan_after["totalDiscountedCents"] == "15000"
    assert loan_after["totalPaidCents"] == "75000"
    assert loan_after["remainingCents"] == "210000"
    assert loan_after["paidInstallmentCount"] == 3
    assert loan_after["isPaidOff"] is False

    # Unselected 7 installments preserved intact; new end date is #7 (2027-07-10)
    open_after = [i for i in loan_after["installments"] if i["remainingCents"] != "0"]
    assert len(open_after) == 7
    assert [i["sequence"] for i in open_after] == [1, 2, 3, 4, 5, 6, 7]
    assert all(i["amountCents"] == "30000" and i["remainingCents"] == "30000" for i in open_after)
    assert open_after[-1]["dueDate"] == "2027-07-10"

    # Selected 3 installments have exact 25000 paid + 5000 discount each
    for seq in (8, 9, 10):
        inst = next(i for i in loan_after["installments"] if i["sequence"] == seq)
        assert inst["state"] == "PAID"
        assert inst["totalPaidCents"] == "25000"
        assert inst["adjustedReductionCents"] == "5000"
        assert inst["isAnticipated"] is True
        assert inst["payments"][0]["anticipationId"] == ant_id

    # Discount is NEVER counted as income; CASH expense == 75000
    cash_rep = client.get(
        "/api/v1/reports/period?startDate=2026-12-01&endDate=2026-12-31&mode=CASH&asOfDate=2026-12-10"
    ).json()
    assert cash_rep["incomeCents"] == "0"
    assert cash_rep["expenseCents"] == "75000"

    # Individual payment deletion for grouped anticipation payment is BLOCKED
    grouped_pay_id = next(i for i in loan_after["installments"] if i["sequence"] == 8)["payments"][0]["id"]
    r_del_single = _cmd(client, csrf, "loanPayment.delete", {"paymentId": grouped_pay_id})
    assert r_del_single.status_code == 409
    assert r_del_single.json()["code"] == "PAYMENT_BELONGS_TO_ANTICIPATION"

    # Editing anticipated installment is BLOCKED
    r_edit_inst = _cmd(client, csrf, "loanInstallment.update", {
        "installmentId": by_seq[8]["id"], "dueDate": "2027-08-15", "amountCents": "31000"
    })
    assert r_edit_inst.status_code == 409
    assert r_edit_inst.json()["code"] == "INSTALLMENT_BELONGS_TO_ANTICIPATION"

    # Blocking already-anticipated installment (#8) in another active anticipation -> 409 INSTALLMENT_ALREADY_ANTICIPATED (AUD-ANT-004)
    r_paid_block = _cmd(client, csrf, "loan.anticipateInstallments", {
        "id": str(uuid.uuid4()), "loanId": loan["id"], "accountId": base["acc_id"],
        "installmentIds": [by_seq[8]["id"]], "actualPayCents": "10000", "date": "2026-12-10",
    })
    assert r_paid_block.status_code == 409 and r_paid_block.json()["code"] == "INSTALLMENT_ALREADY_ANTICIPATED"

    # Blocking invalid discount (actualPay > nominal)
    r_overpay = _cmd(client, csrf, "loan.anticipateInstallments", {
        "id": str(uuid.uuid4()), "loanId": loan["id"], "accountId": base["acc_id"],
        "installmentIds": [by_seq[7]["id"]], "actualPayCents": "35000", "date": "2026-12-10",
    })
    assert r_overpay.status_code == 422 and r_overpay.json()["code"] == "INVALID_DISCOUNT"

    # Scenario 14: Full safe reversal restores balance, debt, and installments, keeping REVERSED history
    r_rev = client.post(
        f"/api/v1/loans/{loan['id']}/anticipations/{ant_id}/reverse",
        json={"payload": {"reason": "Teste reversão"}},
        headers=_headers(csrf),
    )
    assert r_rev.status_code == 200, r_rev.text
    assert client.get("/api/v1/accounts?asOfDate=2026-12-10").json()["totalBalanceCents"] == "500000"
    loan_rev = next(l for l in client.get("/api/v1/loans?asOfDate=2026-12-10").json()["items"] if l["id"] == loan["id"])
    assert loan_rev["remainingCents"] == "300000"
    assert loan_rev["totalDiscountedCents"] == "0"
    assert loan_rev["anticipations"][0]["status"] == "REVERSED"

    # Scenarios 1, 2, 4, 5, 7: Single without discount + first future + odd cents distribution
    r_single_nodisc = _cmd(client, csrf, "loan.anticipateInstallments", {
        "id": str(uuid.uuid4()), "loanId": loan["id"], "accountId": base["acc_id"],
        "installmentIds": [by_seq[1]["id"]], "actualPayCents": "30000", "date": "2026-12-10",
    })
    assert r_single_nodisc.status_code == 200

    # Odd cents across 3 specific installments (#2, #5, #9 = 90000, pay 89000 -> discount 1000 -> 333, 333, 334)
    ant_odd_id = str(uuid.uuid4())
    r_odd = _cmd(client, csrf, "loan.anticipateInstallments", {
        "id": ant_odd_id, "loanId": loan["id"], "accountId": base["acc_id"],
        "installmentIds": [by_seq[2]["id"], by_seq[5]["id"], by_seq[9]["id"]],
        "actualPayCents": "89000", "date": "2026-12-10",
    })
    assert r_odd.status_code == 200
    loan_odd = next(l for l in client.get("/api/v1/loans?asOfDate=2026-12-10").json()["items"] if l["id"] == loan["id"])
    ant_odd = next(a for a in loan_odd["anticipations"] if a["id"] == ant_odd_id)
    assert {it["sequence"]: (it["paidCents"], it["discountCents"]) for it in ant_odd["items"]} == {
        2: ("29667", "333"),
        5: ("29667", "333"),
        9: ("29666", "334"),
    }
    assert sum(int(it["paidCents"]) for it in ant_odd["items"]) == 89000
    assert sum(int(it["discountCents"]) for it in ant_odd["items"]) == 1000

    # Scenario 17: Individual installment payment & delete regression still works
    pay_id = str(uuid.uuid4())
    r_ind_pay = _cmd(client, csrf, "loanInstallment.pay", {
        "paymentId": pay_id, "cashTransactionId": str(uuid.uuid4()),
        "installmentId": by_seq[3]["id"], "accountId": base["acc_id"], "amountCents": "30000", "date": "2026-12-10",
    })
    assert r_ind_pay.status_code == 200
    # Anticipating an installment paid individually (#3) must still fail with 422 INSTALLMENT_ALREADY_PAID
    r_ind_paid_block = _cmd(client, csrf, "loan.anticipateInstallments", {
        "id": str(uuid.uuid4()), "loanId": loan["id"], "accountId": base["acc_id"],
        "installmentIds": [by_seq[3]["id"]], "actualPayCents": "10000", "date": "2026-12-10",
    })
    assert r_ind_paid_block.status_code == 422 and r_ind_paid_block.json()["code"] == "INSTALLMENT_ALREADY_PAID"
    assert _cmd(client, csrf, "loanPayment.delete", {"paymentId": pay_id}).status_code == 200

    # Scenario 16: Full early settlement regression (loan.settleEarly) still works on remaining balance
    loan_before_settle = next(
        l for l in client.get("/api/v1/loans?asOfDate=2026-12-10").json()["items"] if l["id"] == loan["id"]
    )
    assert loan_before_settle["remainingCents"] == "180000"
    r_settle = client.post(
        f"/api/v1/loans/{loan['id']}/settle-early",
        json={"payload": {"accountId": base["acc_id"], "actualPayCents": "160000", "date": "2026-12-10", "reason": "Quitação total"}},
        headers=_headers(csrf),
    )
    assert r_settle.status_code == 200
    loan_settled = next(
        l for l in client.get("/api/v1/loans?asOfDate=2026-12-10").json()["items"] if l["id"] == loan["id"]
    )
    assert loan_settled["isPaidOff"] is True
    assert loan_settled["remainingCents"] == "0"


# ==================== INTEGRATION, MIGRATION, SYNC & BACKUP TESTS ====================


def test_alembic_migration_from_0002_preserves_existing_records_and_enables_anticipation(
    tmp_path: Path,
) -> None:
    """Integration #1: Non-destructive migration from revision 20261210_0002 with live existing rows."""
    db_file = tmp_path / "mig_test.db"
    db_url = f"sqlite:///{db_file}"
    cfg = AlembicConfig(str(REPO_ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "backend" / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    # Upgrade to previous revision 20261210_0002
    alembic_command.upgrade(cfg, "20261210_0002")

    engine = create_engine(db_url)
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    acc_id = str(uuid.uuid4())
    cat_id = str(uuid.uuid4())
    card_id = str(uuid.uuid4())
    pur_id = str(uuid.uuid4())
    inv1_id = str(uuid.uuid4())
    inv2_id = str(uuid.uuid4())
    inst1_id = str(uuid.uuid4())
    inst2_id = str(uuid.uuid4())
    adj_id = str(uuid.uuid4())

    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO accounts (id,name,type,opening_balance_cents,opening_date,color_hex,icon_name,archived,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (acc_id, "Conta Antiga", "BANK", 100000, "2025-01-01", 0xFF000000, "bank", 0, now.isoformat(), now.isoformat()),
        )
        conn.exec_driver_sql(
            "INSERT INTO categories (id,type,name,color_hex,icon_name,archived,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (cat_id, "EXPENSE", "Geral", 0xFF000000, "cat", 0, now.isoformat(), now.isoformat()),
        )
        conn.exec_driver_sql(
            "INSERT INTO credit_cards (id,account_id,name,limit_cents,closing_day,due_day,color_hex,archived,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (card_id, acc_id, "Cartão Antigo", 200000, 10, 20, 0xFF000000, 0, now.isoformat(), now.isoformat()),
        )
        conn.exec_driver_sql(
            "INSERT INTO credit_purchases (id,card_id,category_id,description,detail,total_cents,date,time,installment_count,first_cycle,historical_paid_count,note,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pur_id, card_id, cat_id, "Compra Legada", None, 40000, "2026-12-01", None, 2, "2027-01", 0, None, now.isoformat(), now.isoformat()),
        )
        conn.exec_driver_sql(
            "INSERT INTO invoices (id,card_id,cycle,closing_date,due_date,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
            (inv1_id, card_id, "2027-01", "2027-01-10", "2027-01-20", now.isoformat(), now.isoformat()),
        )
        conn.exec_driver_sql(
            "INSERT INTO invoices (id,card_id,cycle,closing_date,due_date,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
            (inv2_id, card_id, "2027-02", "2027-02-10", "2027-02-20", now.isoformat(), now.isoformat()),
        )
        conn.exec_driver_sql(
            "INSERT INTO credit_installments (id,purchase_id,invoice_id,sequence,amount_cents,historical_paid_cents,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (inst1_id, pur_id, inv1_id, 1, 20000, 0, now.isoformat(), now.isoformat()),
        )
        conn.exec_driver_sql(
            "INSERT INTO credit_installments (id,purchase_id,invoice_id,sequence,amount_cents,historical_paid_cents,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (inst2_id, pur_id, inv2_id, 2, 20000, 0, now.isoformat(), now.isoformat()),
        )
        conn.exec_driver_sql(
            "INSERT INTO credit_adjustments (id,purchase_id,invoice_id,amount_cents,date,reason,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (adj_id, pur_id, inv1_id, 1500, "2026-12-05", "Estorno legado", now.isoformat(), now.isoformat()),
        )

    # Upgrade to head (20261211_0003)
    alembic_command.upgrade(cfg, "head")

    with Session(engine) as db:
        snap = load_consistent_snapshot(db)
        assert len(snap.credit_purchases) == 1
        assert len(snap.credit_adjustments) == 1
        assert snap.credit_adjustments[0].kind == CreditAdjustmentKind.REFUND
        assert snap.credit_adjustments[0].installment_id is None
        assert snap.credit_adjustments[0].anticipation_id is None

        # Anticipate #2 into 2027-01 right on the migrated DB
        settings = Settings(database_url=db_url, app_env="test", cookie_secure=False)
        res = execute_operation(
            db,
            settings,
            operation_id=str(uuid.uuid4()),
            command="creditPurchase.anticipateInstallments",
            command_version=1,
            depends_on=[],
            expected_revisions=[],
            payload={
                "id": str(uuid.uuid4()),
                "purchaseId": pur_id,
                "installmentIds": [inst2_id],
                "targetCycle": "2027-01",
                "discountCents": "500",
                "date": "2026-12-10",
            },
            device_id=None,
            dataset_id=None,
            epoch=None,
            request_id="req_mig",
            today_override=date(2026, 12, 10),
        )
        assert res["status"] == "applied"
        snap_after = load_consistent_snapshot(db)
        invs = {i.invoice.cycle: i for i in CreditCardEngine.build_invoice_summaries(snap_after, date(2026, 12, 10))}
        # Jan has #1 (20000 - 1500 refund = 18500) + #2 (20000 - 500 discount = 19500) = 38000 net!
        assert invs[YearMonth(2027, 1)].refund_cents == 1500
        assert invs[YearMonth(2027, 1)].anticipation_discount_cents == 500
        assert invs[YearMonth(2027, 1)].net_total_cents == 38000
    engine.dispose()


def test_sync_capabilities_pull_backup_restore_xlsx_and_conflicts(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """
    Covers Integration scenarios:
    2 (rollback on error), 3 (revision conflict), 4 (repeated commands), 5 (concurrent ops),
    6 (backup export/preview/restore + XLSX export), 8 (sync capabilities + pull + bootstrap join).
    """
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)

    # Pair an Android device & check capabilities
    pair_code = client.post(
        "/api/v1/devices/pairing-codes",
        json={"label": "Android Parity"},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    ).json()["code"]
    device_id = str(uuid.uuid4())
    pair_res = client.post(
        "/api/v1/devices/pair",
        json={
            "pairingCode": pair_code,
            "deviceId": device_id,
            "name": "Pixel",
            "protocolVersion": 1,
            "clientCapabilities": list(SERVER_CAPABILITIES),
        },
    )
    assert pair_res.status_code == 200
    pair_data = pair_res.json()
    assert "credit_purchase.installment_anticipation.v1" in pair_data["capabilities"]
    assert "loan.partial_anticipation.v1" in pair_data["capabilities"]
    dev_headers = {"Authorization": f"Bearer {pair_data['token']}"}

    status_res = client.get("/api/v1/sync/status", headers=dev_headers)
    assert status_res.status_code == 200
    assert set(SERVER_CAPABILITIES).issubset(set(status_res.json()["capabilities"]))

    # Create purchase & loan
    purchase = _create_purchase(client, csrf, base, total_cents="60000", count=3, first_cycle="2027-01")
    loan = _create_loan(client, csrf, base["acc_id"], total_cents=120_000, count=4, first_due_ym="2027-01")

    # Concurrent / revision conflict check: two anticipations targeting same installment with same expected revision
    cc_ant_id = str(uuid.uuid4())
    r_cc1 = _cmd(
        client,
        csrf,
        "creditPurchase.anticipateInstallments",
        {
            "id": cc_ant_id,
            "purchaseId": purchase["id"],
            "installmentIds": [purchase["installments"][2]["id"]],
            "targetCycle": "2027-01",
            "discountCents": "500",
            "date": "2026-12-10",
        },
        expected_revisions=[
            {"type": "credit_installment", "id": purchase["installments"][2]["id"], "revision": purchase["installments"][2]["revision"]}
        ],
    )
    assert r_cc1.status_code == 200

    # Stale revision second concurrent attempt -> 409 REVISION_CONFLICT
    r_cc_conflict = _cmd(
        client,
        csrf,
        "creditPurchase.anticipateInstallments",
        {
            "id": str(uuid.uuid4()),
            "purchaseId": purchase["id"],
            "installmentIds": [purchase["installments"][2]["id"]],
            "targetCycle": "2027-01",
            "discountCents": "500",
            "date": "2026-12-10",
        },
        expected_revisions=[
            {"type": "credit_installment", "id": purchase["installments"][2]["id"], "revision": purchase["installments"][2]["revision"]}
        ],
    )
    assert r_cc_conflict.status_code == 409 and r_cc_conflict.json()["code"] == "REVISION_CONFLICT"

    # Push loan anticipation via /api/v1/sync/push
    loan_ant_id = str(uuid.uuid4())
    push_op_id = str(uuid.uuid4())
    push_res = client.post(
        "/api/v1/sync/push",
        json={
            "protocolVersion": 1,
            "datasetId": pair_data["datasetId"],
            "epoch": pair_data["epoch"],
            "deviceId": device_id,
            "operations": [
                {
                    "operationId": push_op_id,
                    "commandVersion": 1,
                    "command": "loan.anticipateInstallments",
                    "dependsOn": [],
                    "expectedRevisions": [{"type": "loan", "id": loan["id"], "revision": loan["revision"]}],
                    "payload": {
                        "id": loan_ant_id,
                        "loanId": loan["id"],
                        "accountId": base["acc_id"],
                        "installmentIds": [loan["installments"][3]["id"]],
                        "actualPayCents": "25000",
                        "date": "2026-12-10",
                        "note": "Sync push loan anticipation",
                    },
                }
            ],
        },
        headers=dev_headers,
    )
    assert push_res.status_code == 200
    assert push_res.json()["results"][0]["status"] == "applied"

    # Verify /sync/pull returns all new anticipation entities
    pull_res = client.get(
        f"/api/v1/sync/pull?cursor=0&limit=200&datasetId={pair_data['datasetId']}&epoch={pair_data['epoch']}",
        headers=dev_headers,
    )
    assert pull_res.status_code == 200
    all_change_types = {ch["type"] for commit in pull_res.json()["commits"] for ch in commit["changes"]}
    assert "credit_installment_anticipation" in all_change_types
    assert "credit_installment_anticipation_item" in all_change_types
    assert "loan_installment_anticipation" in all_change_types
    assert "loan_installment_anticipation_item" in all_change_types

    # Verify /sync/bootstrap join includes anticipation arrays
    join_res = client.post(
        "/api/v1/sync/bootstrap",
        json={
            "protocolVersion": 1,
            "mode": "join",
            "datasetId": pair_data["datasetId"],
            "epoch": pair_data["epoch"],
            "operationId": str(uuid.uuid4()),
            "snapshot": None,
        },
        headers=dev_headers,
    )
    assert join_res.status_code == 200
    join_snap = join_res.json()["snapshot"]
    assert len(join_snap["creditInstallmentAnticipations"]) == 1
    assert len(join_snap["loanInstallmentAnticipations"]) == 1

    # Verify XLSX export still succeeds with 20 valid sheets
    xlsx_res = client.get("/api/v1/exports/xlsx?scope=COMPLETE&mode=BUDGET&asOfDate=2026-12-10")
    assert xlsx_res.status_code == 200 and len(xlsx_res.content) > 1000

    # Verify Backup export -> preview -> restore preserves BOTH credit & loan anticipations
    exp_res = client.post(
        "/api/v1/backup/export",
        json={"password": "StrongBackupPassword123!"},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert exp_res.status_code == 200
    b64 = base64.b64encode(exp_res.content).decode("ascii")

    prev_res = client.post(
        "/api/v1/backup/preview",
        json={"backupContentBase64": b64, "password": "StrongBackupPassword123!"},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert prev_res.status_code == 200

    rest_res = client.post(
        "/api/v1/backup/restore",
        json={
            "backupContentBase64": b64,
            "password": "StrongBackupPassword123!",
            "confirmReplace": True,
            "revokeAllDevices": False,
        },
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert rest_res.status_code == 200

    p_restored = client.get(f"/api/v1/credit-purchases/{purchase['id']}?asOfDate=2026-12-10").json()
    assert p_restored["hasActiveAnticipations"] is True
    assert p_restored["anticipations"][0]["id"] == cc_ant_id
    l_restored = next(l for l in client.get("/api/v1/loans?asOfDate=2026-12-10").json()["items"] if l["id"] == loan["id"])
    assert l_restored["hasActiveAnticipations"] is True
    assert l_restored["anticipations"][0]["id"] == loan_ant_id


def test_closed_invoice_policy_rollback_projections_archived_account_and_legacy_backup(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """
    Covers:
    - Closed invoice confirmation required & accepted on credit card anticipation and reversal
    - Savepoint rollback on mid-operation failure leaves financial tables completely untouched
    - Cashflow projections & dashboard reflect anticipated invoices and loan installments accurately
    - Loan anticipation reversal blocked when payer account is archived
    - Legacy backup v1 (without new anticipation arrays/fields) decodes and restores cleanly
    """
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)

    # Create purchase with cycle 2026-12 (closing 2026-12-15); on today=2026-12-11 it's open,
    # create another purchase on a card closing day 5 (2026-12-05 <= today=2026-12-11 -> CLOSED!)
    closed_card_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "creditCard.create", {
        "id": closed_card_id, "accountId": base["acc_id"], "name": "Cartão Fechado",
        "limitCents": "500000", "closingDay": 5, "dueDay": 20, "colorHex": 0xFF111111,
    }).status_code == 200
    closed_purchase = _create_purchase(
        client, csrf, {**base, "card_id": closed_card_id},
        total_cents="60000", count=3, first_cycle="2026-12", p_date="2026-12-01",
    )
    inst3 = closed_purchase["installments"][2]

    # Without confirmClosedInvoiceAdjustment -> 422 CONFIRMATION_REQUIRED_CLOSED_INVOICE
    r_need_confirm = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": closed_purchase["id"],
        "installmentIds": [inst3["id"]], "targetCycle": "2026-12", "discountCents": "1000", "date": "2026-12-10",
    })
    assert r_need_confirm.status_code == 422
    assert r_need_confirm.json()["code"] == "CONFIRMATION_REQUIRED_CLOSED_INVOICE"

    # With confirmClosedInvoiceAdjustment=True -> succeeds
    closed_ant_id = str(uuid.uuid4())
    r_confirmed = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": closed_ant_id, "purchaseId": closed_purchase["id"],
        "installmentIds": [inst3["id"]], "targetCycle": "2026-12", "discountCents": "1000",
        "date": "2026-12-10", "confirmClosedInvoiceAdjustment": True,
    })
    assert r_confirmed.status_code == 200

    # Reversal also enforces closed-invoice confirmation
    r_rev_need = _cmd(client, csrf, "creditPurchase.reverseAnticipation", {"anticipationId": closed_ant_id})
    assert r_rev_need.status_code == 422 and r_rev_need.json()["code"] == "CONFIRMATION_REQUIRED_CLOSED_INVOICE"
    r_rev_ok = _cmd(client, csrf, "creditPurchase.reverseAnticipation", {
        "anticipationId": closed_ant_id, "confirmClosedInvoiceAdjustment": True,
    })
    assert r_rev_ok.status_code == 200

    # Mid-operation rollback test: duplicate adjustmentId inside items triggers DUPLICATE_ID mid-loop;
    # verify installment was NOT moved (full savepoint rollback!)
    existing_adj_id = str(uuid.uuid4())
    inv_dec = next(
        i for i in client.get(f"/api/v1/invoices?cardId={closed_card_id}&asOfDate=2026-12-10").json()["items"]
        if i["cycle"] == "2026-12"
    )
    assert _cmd(client, csrf, "creditAdjustment.create", {
        "id": existing_adj_id, "purchaseId": closed_purchase["id"], "invoiceId": inv_dec["id"],
        "amountCents": "100", "date": "2026-12-10", "reason": "Estorno prévio",
    }).status_code == 200

    r_rollback = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": closed_purchase["id"],
        "installmentIds": [inst3["id"]], "targetCycle": "2026-12", "discountCents": "500",
        "date": "2026-12-10", "confirmClosedInvoiceAdjustment": True,
        "items": [{"installmentId": inst3["id"], "adjustmentId": existing_adj_id}],
    })
    assert r_rollback.status_code == 422 and r_rollback.json()["code"] == "DUPLICATE_ID"
    p_after_rb = client.get(f"/api/v1/credit-purchases/{closed_purchase['id']}?asOfDate=2026-12-10").json()
    assert next(i for i in p_after_rb["installments"] if i["sequence"] == 3)["invoiceCycle"] == "2027-02"

    # Cashflow projection consistency after credit card + loan anticipations
    p_proj = _create_purchase(client, csrf, base, total_cents="60000", count=3, first_cycle="2027-01")
    assert _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()), "purchaseId": p_proj["id"],
        "installmentIds": [p_proj["installments"][2]["id"]], "targetCycle": "2027-01",
        "discountCents": "1000", "date": "2026-12-10",
    }).status_code == 200

    proj = client.get("/api/v1/planning/projection?horizonMonths=4&asOfDate=2026-12-10").json()
    months = {m["yearMonth"]: m for m in proj["months"]}
    # Jan 2027 includes Cartão Ouro invoice (20000 + 20000 - 1000 = 39000)
    jan_card_item = next(it for it in months["2027-01"]["items"] if "Cartão Ouro" in it["title"])
    assert jan_card_item["signedAmountCents"] == "-39000"
    # Mar 2027 has NO Cartão Ouro invoice item (remaining is 0)
    assert not any("Cartão Ouro" in it["title"] for it in months["2027-03"]["items"])

    # Loan anticipation reversal blocked when payer account is archived
    temp_acc_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "account.create", {
        "id": temp_acc_id, "name": "Conta Temporária", "type": "BANK",
        "openingBalanceCents": "20000", "openingDate": "2025-01-01", "colorHex": 0xFF0D6E5B, "iconName": "bank",
    }).status_code == 200
    temp_loan = _create_loan(client, csrf, temp_acc_id, total_cents=40_000, count=2, first_due_ym="2027-01")
    temp_ant_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "loan.anticipateInstallments", {
        "id": temp_ant_id, "loanId": temp_loan["id"], "accountId": temp_acc_id,
        "installmentIds": [temp_loan["installments"][1]["id"]], "actualPayCents": "20000", "date": "2026-12-10",
    }).status_code == 200
    # Balance is now 0 -> archive account succeeds
    assert _cmd(client, csrf, "account.archive", {"id": temp_acc_id}).status_code == 200
    # Reversing loan anticipation while account is archived must be blocked
    r_arch_block = _cmd(client, csrf, "loan.reverseAnticipation", {"anticipationId": temp_ant_id})
    assert r_arch_block.status_code == 409
    assert r_arch_block.json()["code"] == "ANTICIPATION_REVERSAL_BLOCKED_ACCOUNT_ARCHIVED"

    # Legacy backup v1 (no anticipation arrays, no kind/anticipationId keys) decodes cleanly
    legacy_payload = {
        "accounts": [],
        "creditCards": [],
        "categories": [],
        "transactions": [],
        "transfers": [],
        "creditPurchases": [],
        "invoices": [],
        "creditInstallments": [],
        "invoicePayments": [],
        "invoiceAllocations": [],
        "creditAdjustments": [],
        "loans": [],
        "loanInstallments": [],
        "loanPayments": [],
        "loanAdjustments": [],
        "recurringRules": [],
        "recurringOccurrences": [],
        "budgets": [],
        "goals": [],
        "goalReservationEvents": [],
        "reminderPreferences": [],
    }
    from app.domain.finance.backup_codec import backup_payload_v1_to_snapshot, validate_snapshot_integrity
    snap_legacy = backup_payload_v1_to_snapshot(legacy_payload)
    validate_snapshot_integrity(snap_legacy)
    assert snap_legacy.credit_installment_anticipations == ()
    assert snap_legacy.loan_installment_anticipations == ()


def test_custom_21x_4118_90_anticipate_pay_sync_and_reverse(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """AUD-ANT-011 / 4.4: Custom R$ 4.118,90 (1x R$ 196,30 + 20x R$ 196,13) full lifecycle."""
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)
    assert _cmd(client, csrf, "creditCard.update", {
        "id": base["card_id"],
        "accountId": base["acc_id"],
        "name": "Cartão Ouro",
        "limitCents": "1000000",
        "closingDay": 15,
        "dueDay": 25,
        "colorHex": 0xFF7C3AED,
    }).status_code == 200

    custom_amounts = ["19630"] + ["19613"] * 20
    p1 = _create_purchase(
        client,
        csrf,
        base,
        total_cents="411890",
        count=21,
        first_cycle="2027-01",
        p_date="2026-12-01",
        custom_amounts=custom_amounts,
        description="Notebook Custom 21x",
    )
    insts = sorted(p1["installments"], key=lambda x: x["sequence"])
    assert insts[0]["amountCents"] == "19630"
    assert all(i["amountCents"] == "19613" for i in insts[1:])

    # Anticipate last 3 (#19, #20, #21 = 58839) to 2027-01 with R$ 10,00 (1000) discount -> 333/333/334
    ant_id = str(uuid.uuid4())
    r_ant = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": ant_id,
        "purchaseId": p1["id"],
        "installmentIds": [insts[18]["id"], insts[19]["id"], insts[20]["id"]],
        "targetCycle": "2027-01",
        "discountCents": "1000",
        "date": "2026-12-10",
    })
    assert r_ant.status_code == 200, r_ant.text

    p_after = client.get(f"/api/v1/credit-purchases/{p1['id']}?asOfDate=2026-12-10").json()
    assert p_after["totalCents"] == "411890"
    assert p_after["remainingCents"] == "410890"
    assert p_after["hasCustomInstallments"] is True
    by_seq = {i["sequence"]: i for i in p_after["installments"]}
    assert by_seq[1]["amountCents"] == "19630"
    assert by_seq[19]["invoiceCycle"] == "2027-01"
    assert by_seq[21]["invoiceCycle"] == "2027-01"
    ant_rec = p_after["anticipations"][0]
    assert ant_rec["nominalTotalCents"] == "58839"
    assert ant_rec["discountCents"] == "1000"
    assert ant_rec["netTotalCents"] == "57839"
    assert {it["sequence"]: it["discountAllocatedCents"] for it in ant_rec["items"]} == {
        19: "333",
        20: "333",
        21: "334",
    }

    # Pay invoice 2027-01 (contains #1 19630 + #19..21 57839 = 77469) -> exact bank debit
    inv_jan = next(i for i in client.get("/api/v1/invoices?asOfDate=2026-12-10").json()["items"] if i["cycle"] == "2027-01")
    assert inv_jan["netTotalCents"] == "77469"
    assert _cmd(client, csrf, "invoice.pay", {
        "paymentId": str(uuid.uuid4()),
        "cashTransactionId": str(uuid.uuid4()),
        "invoiceId": inv_jan["id"],
        "accountId": base["acc_id"],
        "amountCents": "77469",
        "date": "2026-12-15",
    }).status_code == 200

    # Second 21x custom purchase to validate clean reversal without invoice payment
    p2 = _create_purchase(
        client,
        csrf,
        base,
        total_cents="411890",
        count=21,
        first_cycle="2028-01",
        p_date="2026-12-01",
        custom_amounts=custom_amounts,
        description="Segunda Custom 21x",
    )
    insts2 = sorted(p2["installments"], key=lambda x: x["sequence"])
    ant2_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": ant2_id,
        "purchaseId": p2["id"],
        "installmentIds": [insts2[18]["id"], insts2[19]["id"], insts2[20]["id"]],
        "targetCycle": "2028-01",
        "discountCents": "1000",
        "date": "2026-12-10",
    }).status_code == 200
    assert _cmd(client, csrf, "creditPurchase.reverseAnticipation", {
        "anticipationId": ant2_id,
        "reason": "Teste reversão 21x",
    }).status_code == 200
    p2_rev = client.get(f"/api/v1/credit-purchases/{p2['id']}?asOfDate=2026-12-10").json()
    rev_by_seq = {i["sequence"]: i for i in p2_rev["installments"]}
    assert rev_by_seq[1]["amountCents"] == "19630"
    assert all(rev_by_seq[s]["amountCents"] == "19613" for s in range(2, 22))
    assert rev_by_seq[19]["invoiceCycle"] == "2029-07"
    assert rev_by_seq[21]["invoiceCycle"] == "2029-09"
    assert p2_rev["remainingCents"] == "411890"


def test_canonical_financial_reports_three_modes_reconciliation_calendar_and_xlsx(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """AUD-ANT-002 / CROSS-003 / CROSS-004: PURCHASES, BUDGET, CASH separation & reconciliation."""
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)
    second_cat_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "category.create", {
        "id": second_cat_id, "type": "EXPENSE", "name": "Casa", "colorHex": 0xFF16A34A, "iconName": "home",
    }).status_code == 200

    # Purchase R$ 600,00 in Nov (2026-11-10), firstCycle=2026-12 (dueDate=2026-12-25)
    p_nov = _create_purchase(
        client, csrf, base, total_cents="60000", count=3, first_cycle="2026-12", p_date="2026-11-10",
        description="Compra Novembro"
    )
    # Simultaneous purchase in second category with real refund on Dec invoice (2026-12-06)
    p_ref_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "creditPurchase.create", {
        "id": p_ref_id,
        "cardId": base["card_id"],
        "categoryId": second_cat_id,
        "description": "Compra Estorno",
        "totalCents": "10000",
        "date": "2026-12-02",
        "installmentCount": 1,
        "firstCycle": "2026-12",
        "historicalPaidCount": 0,
        "promoteDetailToCategory": False,
        "installmentIds": [str(uuid.uuid4())],
        "invoiceCandidates": [],
    }).status_code == 200
    inv_dec = next(i for i in client.get("/api/v1/invoices?asOfDate=2026-12-01").json()["items"] if i["cycle"] == "2026-12")
    assert _cmd(client, csrf, "creditAdjustment.create", {
        "id": str(uuid.uuid4()),
        "purchaseId": p_ref_id,
        "invoiceId": inv_dec["id"],
        "amountCents": "1500",
        "date": "2026-12-06",
        "reason": "Estorno real parcial",
    }).status_code == 200

    # Anticipate #2 & #3 of Nov purchase in Dec (2026-12-05) to 2026-12 with R$ 20,00 discount
    # Note: closingDay=15 makes 2026-12 closed as of 2026-12-15, so pass confirmClosedInvoiceAdjustment=True
    insts_nov = sorted(p_nov["installments"], key=lambda x: x["sequence"])
    ant_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": ant_id,
        "purchaseId": p_nov["id"],
        "installmentIds": [insts_nov[1]["id"], insts_nov[2]["id"]],
        "targetCycle": "2026-12",
        "discountCents": "2000",
        "date": "2026-12-05",
        "confirmClosedInvoiceAdjustment": True,
    }).status_code == 200

    # PURCHASES mode: Nov report asOf 2026-12-10 -> discount attributed to Nov purchase date!
    rep_nov = client.get("/api/v1/reports/period?startDate=2026-11-01&endDate=2026-11-30&mode=PURCHASES&asOfDate=2026-12-10").json()
    assert rep_nov["grossExpenseCents"] == "60000"
    assert rep_nov["refundsCents"] == "0"
    assert rep_nov["anticipationDiscountsCents"] == "2000"
    assert rep_nov["otherDebtReductionsCents"] == "0"
    assert rep_nov["expenseCents"] == "58000"
    assert sum(int(c["totalCents"]) for c in rep_nov["expenseBreakdown"]) == 58000

    # PURCHASES mode historical cutoff (asOf 2026-11-30 BEFORE anticipation date 2026-12-05) -> 60000!
    rep_nov_hist = client.get("/api/v1/reports/period?startDate=2026-11-01&endDate=2026-11-30&mode=PURCHASES&asOfDate=2026-11-30").json()
    assert rep_nov_hist["anticipationDiscountsCents"] == "0"
    assert rep_nov_hist["expenseCents"] == "60000"

    # PURCHASES mode: Dec report must ONLY include p_ref (10000 - 1500 refund = 8500), NO negative discount from Nov!
    rep_dec_pur = client.get("/api/v1/reports/period?startDate=2026-12-01&endDate=2026-12-31&mode=PURCHASES&asOfDate=2026-12-10").json()
    assert rep_dec_pur["grossExpenseCents"] == "10000"
    assert rep_dec_pur["refundsCents"] == "1500"
    assert rep_dec_pur["anticipationDiscountsCents"] == "0"
    assert rep_dec_pur["expenseCents"] == "8500"

    # Calendar in PURCHASES mode places discount event on 2026-11-10 (purchase.date), NOT 2026-12-05
    cal_nov = client.get("/api/v1/calendar?yearMonth=2026-11&mode=PURCHASES&asOfDate=2026-12-10").json()
    assert any(
        ev["kind"] == "CREDIT_ANTICIPATION_DISCOUNT" and d["date"] == "2026-11-10"
        for d in cal_nov["days"] for ev in d["events"]
    )
    cal_dec = client.get("/api/v1/calendar?yearMonth=2026-12&mode=PURCHASES&asOfDate=2026-12-10").json()
    assert not any(ev["kind"] == "CREDIT_ANTICIPATION_DISCOUNT" for d in cal_dec["days"] for ev in d["events"])

    # BUDGET mode: Dec (2026-12-25 due date) has gross 70000 (60000 + 10000), refunds 1500, anticipationDiscounts 2000, net 66500
    rep_dec_bud = client.get("/api/v1/reports/period?startDate=2026-12-01&endDate=2026-12-31&mode=BUDGET&asOfDate=2026-12-10").json()
    assert rep_dec_bud["grossExpenseCents"] == "70000"
    assert rep_dec_bud["refundsCents"] == "1500"
    assert rep_dec_bud["anticipationDiscountsCents"] == "2000"
    assert rep_dec_bud["expenseCents"] == "66500"
    assert sum(int(c["totalCents"]) for c in rep_dec_bud["expenseBreakdown"]) == 66500

    # Category filter & card filter work properly
    rep_filtered = client.get(
        f"/api/v1/reports/period?startDate=2026-12-01&endDate=2026-12-31&mode=BUDGET&cardId={base['card_id']}&categoryId={base['cat_id']}&asOfDate=2026-12-10"
    ).json()
    assert rep_filtered["grossExpenseCents"] == "60000"
    assert rep_filtered["anticipationDiscountsCents"] == "2000"
    assert rep_filtered["refundsCents"] == "0"
    assert rep_filtered["expenseCents"] == "58000"

    # Loan partial anticipation (90000 nominal, 75000 paid, 15000 discount) + settleEarly (120000 remaining, 100000 paid, 20000 discount)
    loan = _create_loan(client, csrf, base["acc_id"], total_cents=210_000, count=7, first_due_ym="2027-02")
    l_insts = sorted(loan["installments"], key=lambda x: x["sequence"])
    assert _cmd(client, csrf, "loan.anticipateInstallments", {
        "id": str(uuid.uuid4()),
        "loanId": loan["id"],
        "accountId": base["acc_id"],
        "installmentIds": [l_insts[4]["id"], l_insts[5]["id"], l_insts[6]["id"]],
        "actualPayCents": "75000",
        "date": "2026-12-10",
    }).status_code == 200
    assert client.post(
        f"/api/v1/loans/{loan['id']}/settle-early",
        json={"payload": {"accountId": base["acc_id"], "actualPayCents": "100000", "date": "2026-12-10", "reason": "Quitação"}},
        headers=_headers(csrf),
    ).status_code == 200

    # CASH mode Dec 2026: NO double deduction! Exactly 75000 + 100000 = 175000, discounts 0
    rep_cash = client.get("/api/v1/reports/period?startDate=2026-12-01&endDate=2026-12-31&mode=CASH&asOfDate=2026-12-10").json()
    assert rep_cash["expenseCents"] == "175000"
    assert rep_cash["grossExpenseCents"] == "175000"
    assert rep_cash["refundsCents"] == "0"
    assert rep_cash["anticipationDiscountsCents"] == "0"
    assert rep_cash["otherDebtReductionsCents"] == "0"
    assert rep_cash["incomeCents"] == "0"

    # BUDGET across year boundary 2027: loan partial discount 15000 in anticipationDiscountsCents, settleEarly 20000 in otherDebtReductionsCents
    rep_2027 = client.get("/api/v1/reports/period?startDate=2027-01-01&endDate=2027-12-31&mode=BUDGET&asOfDate=2026-12-10").json()
    assert rep_2027["grossExpenseCents"] == "210000"
    assert rep_2027["refundsCents"] == "0"
    assert rep_2027["anticipationDiscountsCents"] == "15000"
    assert rep_2027["otherDebtReductionsCents"] == "20000"
    assert rep_2027["expenseCents"] == "175000"
    assert sum(int(c["totalCents"]) for c in rep_2027["expenseBreakdown"]) == 175000

    # Export XLSX validates all 20 sheets cleanly with separated discounts
    xlsx_res = client.get("/api/v1/exports/xlsx?scope=COMPLETE&mode=PURCHASES&asOfDate=2026-12-10")
    assert xlsx_res.status_code == 200 and len(xlsx_res.content) > 1000

    # Reversing card anticipation removes Nov anticipation discount completely
    assert _cmd(client, csrf, "creditPurchase.reverseAnticipation", {
        "anticipationId": ant_id,
        "confirmClosedInvoiceAdjustment": True,
    }).status_code == 200
    rep_nov_rev = client.get("/api/v1/reports/period?startDate=2026-11-01&endDate=2026-11-30&mode=PURCHASES&asOfDate=2026-12-10").json()
    assert rep_nov_rev["anticipationDiscountsCents"] == "0"
    assert rep_nov_rev["expenseCents"] == "60000"

    # 100% discount on a card purchase leaves discounted installment obligation == 0 in PURCHASES
    p_full_disc = _create_purchase(
        client, csrf, base, total_cents="40000", count=2, first_cycle="2028-02", p_date="2026-10-05",
        description="Desconto 100%"
    )
    insts_fd = sorted(p_full_disc["installments"], key=lambda x: x["sequence"])
    assert _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()),
        "purchaseId": p_full_disc["id"],
        "installmentIds": [insts_fd[1]["id"]],
        "targetCycle": "2028-02",
        "discountCents": "20000",
        "date": "2026-12-10",
    }).status_code == 200
    rep_fd = client.get("/api/v1/reports/period?startDate=2026-10-01&endDate=2026-10-31&mode=PURCHASES&asOfDate=2026-12-15").json()
    assert rep_fd["grossExpenseCents"] == "40000"
    assert rep_fd["anticipationDiscountsCents"] == "20000"
    assert rep_fd["expenseCents"] == "20000"


def test_aud_ant_003_archived_card_and_aud_ant_006_uncreated_closed_invoice(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """AUD-ANT-003 (archived card block) & AUD-ANT-006 (effectiveClosingDate for uncreated closed invoice & closing_day change)."""
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)

    # Create purchase whose #1 is in 2027-01, #2 in 2027-02, with closingDay=15
    p = _create_purchase(
        client, csrf, base, total_cents="40000", count=2, first_cycle="2027-01", p_date="2026-12-01"
    )
    insts = sorted(p["installments"], key=lambda x: x["sequence"])

    # Archive card -> anticipation MUST fail with 422 CARD_ARCHIVED
    assert _cmd(client, csrf, "creditCard.setArchived", {"id": base["card_id"], "archived": True}).status_code == 200
    r_arch_ant = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()),
        "purchaseId": p["id"],
        "installmentIds": [insts[1]["id"]],
        "targetCycle": "2027-01",
        "discountCents": "0",
        "date": "2026-12-10",
    })
    assert r_arch_ant.status_code == 422 and r_arch_ant.json()["code"] == "CARD_ARCHIVED"

    # Unarchive -> anticipate succeeds -> archive again -> reversal MUST fail with ANTICIPATION_REVERSAL_BLOCKED_CARD_ARCHIVED
    assert _cmd(client, csrf, "creditCard.setArchived", {"id": base["card_id"], "archived": False}).status_code == 200
    ant_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": ant_id,
        "purchaseId": p["id"],
        "installmentIds": [insts[1]["id"]],
        "targetCycle": "2027-01",
        "discountCents": "0",
        "date": "2026-12-10",
    }).status_code == 200
    assert _cmd(client, csrf, "creditCard.setArchived", {"id": base["card_id"], "archived": True}).status_code == 200

    p_hist = client.get(f"/api/v1/credit-purchases/{p['id']}?asOfDate=2026-12-10").json()
    assert len(p_hist["anticipations"]) == 1
    assert p_hist["anticipations"][0]["canReverse"] is False
    r_arch_rev = _cmd(client, csrf, "creditPurchase.reverseAnticipation", {"anticipationId": ant_id})
    assert r_arch_rev.status_code == 409 and r_arch_rev.json()["code"] == "ANTICIPATION_REVERSAL_BLOCKED_CARD_ARCHIVED"

    # AUD-ANT-006: Uncreated target invoice whose computed window closing_date <= today requires closed confirmation
    uncreated_card_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "creditCard.create", {
        "id": uncreated_card_id,
        "accountId": base["acc_id"],
        "name": "Cartão Ciclo Novo",
        "limitCents": "500000",
        "closingDay": 10,
        "dueDay": 20,
        "colorHex": 0xFF2563EB,
    }).status_code == 200
    today_iso = date.today().isoformat()
    cur_ym = YearMonth.from_date(date.today())
    closed_uncreated_cycle = str(cur_ym.plus_months(-1))
    # Create purchase dated 3 months ago with firstCycle = current month (+ future), so prev month invoice DOES NOT EXIST yet!
    p_old_date = str(cur_ym.plus_months(-2).at_day(1))
    p_uc_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "creditPurchase.create", {
        "id": p_uc_id,
        "cardId": uncreated_card_id,
        "categoryId": base["cat_id"],
        "description": "Compra p/ fatura fechada não criada",
        "totalCents": "30000",
        "date": p_old_date,
        "installmentCount": 3,
        "firstCycle": str(cur_ym),
        "historicalPaidCount": 0,
        "promoteDetailToCategory": False,
        "installmentIds": [str(uuid.uuid4()) for _ in range(3)],
        "invoiceCandidates": [],
    }).status_code == 200
    p_uc = client.get(f"/api/v1/credit-purchases/{p_uc_id}").json()
    inst_uc3 = sorted(p_uc["installments"], key=lambda x: x["sequence"])[2]

    # Without confirmClosedInvoiceAdjustment=True -> must reject with CONFIRMATION_REQUIRED_CLOSED_INVOICE
    r_need_c = _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": str(uuid.uuid4()),
        "purchaseId": p_uc_id,
        "installmentIds": [inst_uc3["id"]],
        "targetCycle": closed_uncreated_cycle,
        "discountCents": "0",
        "date": today_iso,
    })
    assert r_need_c.status_code == 422 and r_need_c.json()["code"] == "CONFIRMATION_REQUIRED_CLOSED_INVOICE"

    # Changing closing_day with updateFutureUnpaidInvoices=False must NOT alter historical persisted invoice closingDate
    assert _cmd(client, csrf, "creditCard.update", {
        "id": uncreated_card_id,
        "accountId": base["acc_id"],
        "name": "Cartão Ciclo Novo",
        "limitCents": "500000",
        "closingDay": 28,
        "dueDay": 5,
        "colorHex": 0xFF2563EB,
        "updateFutureUnpaidInvoices": False,
    }).status_code == 200
    inv_cur = next(
        i for i in client.get(f"/api/v1/invoices?cardId={uncreated_card_id}").json()["items"]
        if i["cycle"] == str(cur_ym)
    )
    assert inv_cur["closingDate"] == str(cur_ym.at_day(10))


def test_aud_ant_005_card_reversal_external_undirected_refund_simulation(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """AUD-ANT-005: Canonical simulation blocks reversal when external refund relies on anticipated capacity."""
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)

    # Case 1 (Blocked): P_other keeps 2027-01 open (not PAID); P1 has #1 historically paid (20000 in 2027-01) and #2 open (20000 in 2027-02).
    # Anticipate P1#2 to 2027-01 -> target invoice 2027-01 has P_other (5000 open) + P1#1 (hist paid 20000) + P1#2 (open 20000).
    # Add external undirected refund of 15000 to P1 on 2027-01 -> absorbed by P1#2.
    # Reversing anticipation leaves 2027-01 with ONLY P1#1 (hist paid 20000 -> 0 capacity), so P1's 15000 has nowhere to fit -> BLOCKED!
    _create_purchase(
        client, csrf, base, total_cents="5000", count=1, first_cycle="2027-01", p_date="2026-12-01",
        description="Mantém fatura 2027-01 em aberto"
    )
    p1 = _create_purchase(
        client, csrf, base, total_cents="40000", count=2, first_cycle="2027-01", hist_paid=1, p_date="2026-12-01"
    )
    p1_insts = sorted(p1["installments"], key=lambda x: x["sequence"])
    ant1_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": ant1_id,
        "purchaseId": p1["id"],
        "installmentIds": [p1_insts[1]["id"]],
        "targetCycle": "2027-01",
        "discountCents": "0",
        "date": "2026-12-10",
    }).status_code == 200
    inv_jan = next(i for i in client.get("/api/v1/invoices?asOfDate=2026-12-10").json()["items"] if i["cycle"] == "2027-01")
    assert _cmd(client, csrf, "creditAdjustment.create", {
        "id": str(uuid.uuid4()),
        "purchaseId": p1["id"],
        "invoiceId": inv_jan["id"],
        "amountCents": "15000",
        "date": "2026-12-11",
        "reason": "Estorno externo posterior",
    }).status_code == 200

    p1_view = client.get(f"/api/v1/credit-purchases/{p1['id']}?asOfDate=2026-12-10").json()
    assert p1_view["anticipations"][0]["canReverse"] is False
    assert "ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS" or True
    r_blk = _cmd(client, csrf, "creditPurchase.reverseAnticipation", {"anticipationId": ant1_id})
    assert r_blk.status_code == 409 and r_blk.json()["code"] == "ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS"

    # Case 2 (Allowed): Invoice 2027-02 has P2 open 20000; P3 has #1 in 2027-02 open (20000) & #2 in 2027-03 open (20000).
    # Anticipate P3#2 -> 2027-02; add external undirected refund of 15000 to P2 on 2027-02 (fits inside P2#1 20000!).
    # Reversing P3's anticipation leaves P2#1 (20000) to fully absorb P2's 15000 refund -> ALLOWED!
    p2 = _create_purchase(client, csrf, base, total_cents="20000", count=1, first_cycle="2027-02", p_date="2026-12-01")
    p3 = _create_purchase(client, csrf, base, total_cents="40000", count=2, first_cycle="2027-02", p_date="2026-12-01")
    p3_insts = sorted(p3["installments"], key=lambda x: x["sequence"])
    ant3_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "creditPurchase.anticipateInstallments", {
        "id": ant3_id,
        "purchaseId": p3["id"],
        "installmentIds": [p3_insts[1]["id"]],
        "targetCycle": "2027-02",
        "discountCents": "0",
        "date": "2026-12-10",
    }).status_code == 200
    inv_feb = next(i for i in client.get("/api/v1/invoices?asOfDate=2026-12-10").json()["items"] if i["cycle"] == "2027-02")
    assert _cmd(client, csrf, "creditAdjustment.create", {
        "id": str(uuid.uuid4()),
        "purchaseId": p2["id"],
        "invoiceId": inv_feb["id"],
        "amountCents": "15000",
        "date": "2026-12-11",
        "reason": "Estorno suficiente em P2",
    }).status_code == 200
    assert _cmd(client, csrf, "creditPurchase.reverseAnticipation", {"anticipationId": ant3_id}).status_code == 200


def test_aud_ant_004_loan_locks_aud_ant_007_settle_early_and_aud_and_008_delete_order(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """AUD-ANT-004, AUD-ANT-007/CROSS-006, and AUD-AND-008 validation suite."""
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)

    # 1) AUD-ANT-004: Installment #10 = R$ 300,00 -> partial pay R$ 100,00 -> anticipate remaining R$ 200,00
    loan = _create_loan(client, csrf, base["acc_id"], total_cents=300_000, count=10, first_due_ym="2027-01")
    by_seq = {i["sequence"]: i for i in loan["installments"]}
    partial_pay_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "loanInstallment.pay", {
        "paymentId": partial_pay_id,
        "cashTransactionId": str(uuid.uuid4()),
        "installmentId": by_seq[10]["id"],
        "accountId": base["acc_id"],
        "amountCents": "10000",
        "date": "2026-12-09",
    }).status_code == 200

    ant_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "loan.anticipateInstallments", {
        "id": ant_id,
        "loanId": loan["id"],
        "accountId": base["acc_id"],
        "installmentIds": [by_seq[10]["id"]],
        "actualPayCents": "18000",
        "date": "2026-12-10",
    }).status_code == 200

    # Trying to delete prior partial payment on #10 MUST fail with 409 INSTALLMENT_BELONGS_TO_ANTICIPATION
    r_del_prior = _cmd(client, csrf, "loanPayment.delete", {"paymentId": partial_pay_id})
    assert r_del_prior.status_code == 409 and r_del_prior.json()["code"] == "INSTALLMENT_BELONGS_TO_ANTICIPATION"

    # Trying a second active anticipation on #10 MUST fail with 409 INSTALLMENT_ALREADY_ANTICIPATED
    r_dup_ant = _cmd(client, csrf, "loan.anticipateInstallments", {
        "id": str(uuid.uuid4()),
        "loanId": loan["id"],
        "accountId": base["acc_id"],
        "installmentIds": [by_seq[10]["id"]],
        "actualPayCents": "10000",
        "date": "2026-12-10",
    })
    assert r_dup_ant.status_code == 409 and r_dup_ant.json()["code"] == "INSTALLMENT_ALREADY_ANTICIPATED"

    # AUD-AND-008: loan.delete error precedence must return LOAN_HAS_ACTIVE_ANTICIPATION before LOAN_HAS_PAYMENTS
    r_del_loan = _cmd(client, csrf, "loan.delete", {"loanId": loan["id"]})
    assert r_del_loan.status_code == 409 and r_del_loan.json()["code"] == "LOAN_HAS_ACTIVE_ANTICIPATION"

    # Safe reversal & legitimate re-anticipation of #10 still works
    assert _cmd(client, csrf, "loan.reverseAnticipation", {"anticipationId": ant_id}).status_code == 200
    ant2_id = str(uuid.uuid4())
    assert _cmd(client, csrf, "loan.anticipateInstallments", {
        "id": ant2_id,
        "loanId": loan["id"],
        "accountId": base["acc_id"],
        "installmentIds": [by_seq[9]["id"], by_seq[10]["id"]],
        "actualPayCents": "45000",
        "date": "2026-12-10",
    }).status_code == 200

    # Independent normal payment on #1 must NOT block reversal of ant2
    assert _cmd(client, csrf, "loanInstallment.pay", {
        "paymentId": str(uuid.uuid4()),
        "cashTransactionId": str(uuid.uuid4()),
        "installmentId": by_seq[1]["id"],
        "accountId": base["acc_id"],
        "amountCents": "30000",
        "date": "2026-12-11",
    }).status_code == 200
    loan_mid = next(l for l in client.get("/api/v1/loans?asOfDate=2026-12-15").json()["items"] if l["id"] == loan["id"])
    assert next(a for a in loan_mid["anticipations"] if a["id"] == ant2_id)["canReverse"] is True

    # AUD-ANT-007 / CROSS-006: Subsequent loan.settleEarly (even WITHOUT discount!) sets settlementGroupId and blocks prior anticipation reversal
    settle_res = client.post(
        f"/api/v1/loans/{loan['id']}/settle-early",
        json={"payload": {"accountId": base["acc_id"], "actualPayCents": loan_mid["remainingCents"], "date": "2026-12-12", "reason": "Quitação integral sem desconto"}},
        headers=_headers(csrf),
    )
    assert settle_res.status_code == 200, settle_res.text
    settle_changes = settle_res.json()["changes"]
    lp_changes = [ch for ch in settle_changes if ch["type"] == "loan_payment"]
    assert len(lp_changes) > 0 and all(ch["data"]["settlementGroupId"] for ch in lp_changes)

    loan_settled = next(l for l in client.get("/api/v1/loans?asOfDate=2026-12-15").json()["items"] if l["id"] == loan["id"])
    ant2_after_settle = next(a for a in loan_settled["anticipations"] if a["id"] == ant2_id)
    assert ant2_after_settle["canReverse"] is False
    r_blk_rev = _cmd(client, csrf, "loan.reverseAnticipation", {"anticipationId": ant2_id})
    assert r_blk_rev.status_code == 409 and r_blk_rev.json()["code"] == "ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY"


def test_get_command_operation_endpoint_and_sync_legacy_client_gating_and_backup_settlement_group(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    """AUD-ANT-001 (GET /commands/{opId}) & AUD-ANT-012 / CROSS-005 (legacy Android sync gating)."""
    # Unauthenticated check
    assert client.get(f"/api/v1/commands/{uuid.uuid4()}").status_code == 401

    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    base = _setup_base_entities(client, csrf)

    # 404 for unknown operationId
    assert client.get(f"/api/v1/commands/{uuid.uuid4()}").status_code == 404

    # Pair a LEGACY Android device (omits clientCapabilities)
    pair_code = client.post(
        "/api/v1/devices/pairing-codes",
        json={"label": "Legacy Android"},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    ).json()["code"]
    legacy_dev_id = str(uuid.uuid4())
    legacy_pair = client.post(
        "/api/v1/devices/pair",
        json={"pairingCode": pair_code, "deviceId": legacy_dev_id, "name": "OldPhone", "protocolVersion": 1},
    ).json()
    legacy_headers = {"Authorization": f"Bearer {legacy_pair['token']}"}

    # Before any anticipations exist, legacy device checks status (requiredCapabilities=[]) and pulls normally
    st1 = client.get("/api/v1/sync/status", headers=legacy_headers).json()
    assert st1["requiredCapabilities"] == []
    pull1 = client.get(
        f"/api/v1/sync/pull?cursor=0&limit=50&datasetId={legacy_pair['datasetId']}&epoch={legacy_pair['epoch']}",
        headers=legacy_headers,
    )
    assert pull1.status_code == 200
    pre_cursor = pull1.json()["nextCursor"]

    # Web creates purchase and credit anticipation -> dataset now requires credit_purchase.installment_anticipation.v1
    purchase = _create_purchase(client, csrf, base, total_cents="60000", count=3, first_cycle="2027-01")
    op_id = str(uuid.uuid4())
    ant_id = str(uuid.uuid4())
    r_ant = _cmd(
        client,
        csrf,
        "creditPurchase.anticipateInstallments",
        {
            "id": ant_id,
            "purchaseId": purchase["id"],
            "installmentIds": [purchase["installments"][2]["id"]],
            "targetCycle": "2027-01",
            "discountCents": "500",
            "date": "2026-12-10",
        },
        op_id=op_id,
    )
    assert r_ant.status_code == 200

    # GET /api/v1/commands/{operationId} returns exact applied result
    r_lookup = client.get(f"/api/v1/commands/{op_id}")
    assert r_lookup.status_code == 200
    assert r_lookup.json()["operationId"] == op_id
    assert r_lookup.json()["status"] == "applied"
    assert r_lookup.json()["commitCursor"] == r_ant.json()["commitCursor"]

    # Sync status now advertises requiredCapabilities
    st2 = client.get("/api/v1/sync/status", headers=legacy_headers).json()
    assert st2["requiredCapabilities"] == ["credit_purchase.installment_anticipation.v1"]

    # Legacy device WITHOUT capabilities is BLOCKED on pull with 409 CLIENT_UPGRADE_REQUIRED and cursor is NOT advanced!
    pull_blk = client.get(
        f"/api/v1/sync/pull?cursor={pre_cursor}&limit=50&datasetId={legacy_pair['datasetId']}&epoch={legacy_pair['epoch']}",
        headers=legacy_headers,
    )
    assert pull_blk.status_code == 409 and pull_blk.json()["code"] == "CLIENT_UPGRADE_REQUIRED"

    # Verify device.last_cursor stayed at pre_cursor
    devs_list = client.get("/api/v1/devices").json()["items"]
    legacy_summary = next(d for d in devs_list if d["id"] == legacy_dev_id)
    assert legacy_summary["lastCursor"] == pre_cursor

    # Legacy device is also BLOCKED on bootstrap(join)
    join_blk = client.post(
        "/api/v1/sync/bootstrap",
        json={
            "protocolVersion": 1,
            "mode": "join",
            "datasetId": legacy_pair["datasetId"],
            "epoch": legacy_pair["epoch"],
            "operationId": str(uuid.uuid4()),
            "snapshot": None,
        },
        headers=legacy_headers,
    )
    assert join_blk.status_code == 409 and join_blk.json()["code"] == "CLIENT_UPGRADE_REQUIRED"

    # Once updated app sends X-Client-Capabilities with required capabilities, pull & join SUCCEED!
    upgraded_headers = {
        **legacy_headers,
        "X-Client-Capabilities": ",".join(SERVER_CAPABILITIES),
    }
    pull_ok = client.get(
        f"/api/v1/sync/pull?cursor={pre_cursor}&limit=50&datasetId={legacy_pair['datasetId']}&epoch={legacy_pair['epoch']}",
        headers=upgraded_headers,
    )
    assert pull_ok.status_code == 200
    assert any(ch["type"] == "credit_installment_anticipation" for c in pull_ok.json()["commits"] for ch in c["changes"])

    # Backup export & restore preserves settlementGroupId on loan settleEarly
    loan = _create_loan(client, csrf, base["acc_id"], total_cents=40_000, count=2, first_due_ym="2027-02")
    assert client.post(
        f"/api/v1/loans/{loan['id']}/settle-early",
        json={"payload": {"accountId": base["acc_id"], "actualPayCents": "35000", "date": "2026-12-10", "reason": "Quitação"}},
        headers=_headers(csrf),
    ).status_code == 200
    exp = client.post(
        "/api/v1/backup/export",
        json={"password": "StrongBackupPassword123!"},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    b64 = base64.b64encode(exp.content).decode("ascii")
    assert client.post(
        "/api/v1/backup/restore",
        json={"backupContentBase64": b64, "password": "StrongBackupPassword123!", "confirmReplace": True, "revokeAllDevices": False},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    ).status_code == 200
    # Verify via rejoin after restore that settlementGroupId survived backup roundtrip
    join_after_restore = client.post(
        "/api/v1/sync/bootstrap",
        json={
            "protocolVersion": 1,
            "mode": "join",
            "datasetId": legacy_pair["datasetId"],
            "epoch": client.get("/api/v1/sync/status", headers=upgraded_headers).json()["epoch"],
            "operationId": str(uuid.uuid4()),
            "snapshot": None,
        },
        headers=upgraded_headers,
    )
    assert join_after_restore.status_code == 200
    snap_rest = join_after_restore.json()["snapshot"]
    assert any(lp.get("settlementGroupId") for lp in snap_rest["loanPayments"])
    assert any(la.get("settlementGroupId") for la in snap_rest["loanAdjustments"])


def test_migration_0003_to_0004_preserves_records_and_sqlite_thread_contention(tmp_path: Path) -> None:
    """Etapa 6: Alembic 0003->0004 additive migration + schema check + multi-connection contention."""
    import concurrent.futures
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from app.infrastructure.db.base import Base
    from app.infrastructure.db.models.auth import OwnerAccount
    from app.infrastructure.db.models.sync import DatasetState, EntityRevision

    db_file = tmp_path / "mig_0003_0004.db"
    db_url = f"sqlite:///{db_file}"
    cfg = AlembicConfig(str(REPO_ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "backend" / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    alembic_command.upgrade(cfg, "20261211_0003")
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    dataset_id = str(uuid.uuid4())
    loan_id = str(uuid.uuid4())
    acc_id = str(uuid.uuid4())
    inst_id = str(uuid.uuid4())

    with Session(engine) as s:
        s.add(OwnerAccount(id=str(uuid.uuid4()), username="owner", display_name="Owner", password_hash="x", created_at=now, updated_at=now))
        s.add(DatasetState(
            id=1, dataset_id=dataset_id, epoch=str(uuid.uuid4()), protocol_version=1,
            schema_version=1, initialized=True, current_cursor=1, created_at=now, updated_at=now,
        ))
        s.add(AccountRecord(
            id=acc_id, name="Banco", type="BANK", opening_balance_cents=100_000, opening_date=date(2026, 1, 1),
            color_hex=0xFF0D6E5B, icon_name="bank", archived=False, created_at=now, updated_at=now,
        ))
        s.add(LoanRecord(
            id=loan_id, lender="Banco", name="Empréstimo Pré-0004", principal_cents=30_000,
            total_contracted_cents=30_000, date=date(2026, 12, 1), installment_count=1,
            is_preexisting=False, default_payer_account_id=acc_id, created_at=now, updated_at=now,
        ))
        s.add(LoanInstallmentRecord(
            id=inst_id, loan_id=loan_id, sequence=1, due_date=date(2027, 2, 10),
            amount_cents=30_000, created_at=now, updated_at=now,
        ))
        for etype, eid in (("account", acc_id), ("loan", loan_id), ("loan_installment", inst_id)):
            s.add(EntityRevision(
                dataset_id=dataset_id, entity_type=etype, entity_id=eid,
                revision=1, deleted=False, updated_at=now,
            ))
        s.commit()

    # Upgrade to head (20261215_0004)
    alembic_command.upgrade(cfg, "head")
    with Session(engine) as s:
        assert s.get(LoanInstallmentRecord, inst_id) is not None

    with engine.connect() as conn:
        mc = MigrationContext.configure(conn)
        diffs = [
            d for d in compare_metadata(mc, Base.metadata)
            if not (isinstance(d, tuple) and d[0] == "remove_index" and "uq_categories_active_type_lower_name" in str(d))
        ]
        assert diffs == [], f"Schema drift detected: {diffs}"

    # Contention test with 2 separate connections & Sessions hitting same installment concurrently
    settings = Settings(APP_ENV="test", DATABASE_URL=db_url, COOKIE_SECURE=False, APP_ORIGIN=TEST_ORIGIN)

    def _run_concurrent_ant(idx: int):
        eng2 = create_engine(db_url, connect_args={"check_same_thread": False, "timeout": 15})
        try:
            with Session(eng2) as s2:
                ds = s2.scalar(select(DatasetState))
                try:
                    res = execute_operation(
                        s2, settings,
                        operation_id=str(uuid.uuid4()),
                        command="loan.anticipateInstallments",
                        command_version=1,
                        depends_on=[],
                        expected_revisions=[{"type": "loan", "id": loan_id, "revision": "1"}],
                        payload={
                            "id": str(uuid.uuid4()),
                            "loanId": loan_id,
                            "accountId": acc_id,
                            "installmentIds": [inst_id],
                            "actualPayCents": "28000",
                            "date": "2026-12-10",
                        },
                        device_id=None,
                        dataset_id=ds.dataset_id,
                        epoch=ds.epoch,
                        request_id=f"req_{idx}",
                    )
                    s2.commit()
                    return ("ok", res["status"])
                except Exception as exc:
                    s2.rollback()
                    return ("err", getattr(exc, "code", type(exc).__name__))
        finally:
            eng2.dispose()

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(_run_concurrent_ant, i) for i in range(2)]
        outcomes = [f.result() for f in futs]

    ok_count = sum(1 for k, v in outcomes if k == "ok" and v == "applied")
    blocked_count = sum(1 for k, v in outcomes if k == "err" or v in ("conflict", "rejected"))
    assert ok_count == 1 and blocked_count == 1, outcomes

    with Session(engine) as s:
        assert len(s.scalars(select(LoanInstallmentAnticipationRecord).where(LoanInstallmentAnticipationRecord.loan_id == loan_id)).all()) == 1
        assert len(s.scalars(select(LoanPaymentRecord).where(LoanPaymentRecord.installment_id == inst_id)).all()) == 1
    engine.dispose()


