from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from tests.conftest import TEST_ORIGIN, login_and_get_csrf


def _cmd_headers(csrf: str) -> dict[str, str]:
    return {
        "Origin": TEST_ORIGIN,
        "X-CSRF-Token": csrf,
        "Idempotency-Key": str(uuid.uuid4()),
    }


def _create_direct_tx(
    client: TestClient,
    csrf: str,
    *,
    tx_type: str,
    description: str,
    amount_cents: str,
    category_id: str,
    account_id: str,
    tx_date: str,
) -> None:
    resp = client.post(
        "/api/v1/commands",
        json={
            "command": "directTransaction.create",
            "payload": {
                "id": str(uuid.uuid4()),
                "type": tx_type,
                "description": description,
                "amountCents": amount_cents,
                "categoryId": category_id,
                "promoteDetailToCategory": False,
                "date": tx_date,
                "accountId": account_id,
            },
        },
        headers=_cmd_headers(csrf),
    )
    assert resp.status_code == 200, resp.text


def test_dashboard_previous_month_all_modes_and_comparison_december_2026(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])

    acc_id = str(uuid.uuid4())
    inc_cat_id = str(uuid.uuid4())
    exp_cat_id = str(uuid.uuid4())
    card_id = str(uuid.uuid4())
    purchase_id = str(uuid.uuid4())
    inst_id = str(uuid.uuid4())
    inv_id = str(uuid.uuid4())

    assert (
        client.post(
            "/api/v1/commands",
            json={
                "command": "account.create",
                "payload": {
                    "id": acc_id,
                    "name": "Nubank",
                    "type": "BANK",
                    "openingBalanceCents": "500000",
                    "openingDate": "2026-01-01",
                    "colorHex": 0xFF0D6E5B,
                    "iconName": "account_balance",
                },
            },
            headers=_cmd_headers(csrf),
        ).status_code
        == 200
    )

    assert (
        client.post(
            "/api/v1/commands",
            json={
                "command": "category.create",
                "payload": {
                    "id": inc_cat_id,
                    "type": "INCOME",
                    "name": "Salário",
                    "colorHex": 0xFF16A34A,
                    "iconName": "payments",
                },
            },
            headers=_cmd_headers(csrf),
        ).status_code
        == 200
    )

    assert (
        client.post(
            "/api/v1/commands",
            json={
                "command": "category.create",
                "payload": {
                    "id": exp_cat_id,
                    "type": "EXPENSE",
                    "name": "Mercado",
                    "colorHex": 0xFFDC2626,
                    "iconName": "shopping_cart",
                },
            },
            headers=_cmd_headers(csrf),
        ).status_code
        == 200
    )

    assert (
        client.post(
            "/api/v1/commands",
            json={
                "command": "creditCard.create",
                "expectedRevisions": [{"type": "account", "id": acc_id, "revision": "1"}],
                "payload": {
                    "id": card_id,
                    "accountId": acc_id,
                    "name": "Platinum",
                    "limitCents": "500000",
                    "closingDay": 10,
                    "dueDay": 20,
                    "colorHex": 0xFF7C3AED,
                },
            },
            headers=_cmd_headers(csrf),
        ).status_code
        == 200
    )

    # Outubro/2026 (período precedente usado no comparativo de Novembro/2026)
    _create_direct_tx(
        client,
        csrf,
        tx_type="RECEIPT",
        description="Salário Outubro",
        amount_cents="400000",
        category_id=inc_cat_id,
        account_id=acc_id,
        tx_date="2026-10-05",
    )
    _create_direct_tx(
        client,
        csrf,
        tx_type="DIRECT_EXPENSE",
        description="Mercado Outubro",
        amount_cents="100000",
        category_id=exp_cat_id,
        account_id=acc_id,
        tx_date="2026-10-12",
    )

    # Novembro/2026 (PREVIOUS_MONTH quando asOfDate = 2026-12-10)
    _create_direct_tx(
        client,
        csrf,
        tx_type="RECEIPT",
        description="Salário Novembro",
        amount_cents="500000",
        category_id=inc_cat_id,
        account_id=acc_id,
        tx_date="2026-11-05",
    )
    _create_direct_tx(
        client,
        csrf,
        tx_type="DIRECT_EXPENSE",
        description="Mercado Novembro",
        amount_cents="120000",
        category_id=exp_cat_id,
        account_id=acc_id,
        tx_date="2026-11-15",
    )

    # Compra no cartão em 2026-11-04 (ciclo 2026-11, vencimento 2026-11-20) e pagamento parcial em 2026-11-20
    cp_resp = client.post(
        "/api/v1/commands",
        json={
            "command": "creditPurchase.create",
            "expectedRevisions": [
                {"type": "credit_card", "id": card_id, "revision": "1"},
                {"type": "category", "id": exp_cat_id, "revision": "1"},
            ],
            "payload": {
                "id": purchase_id,
                "cardId": card_id,
                "categoryId": exp_cat_id,
                "description": "Compra Cartão Novembro",
                "totalCents": "60000",
                "date": "2026-11-04",
                "installmentCount": 1,
                "firstCycle": "2026-11",
                "historicalPaidCount": 0,
                "promoteDetailToCategory": False,
                "installmentIds": [inst_id],
                "invoiceCandidates": [{"cycle": "2026-11", "id": inv_id}],
            },
        },
        headers=_cmd_headers(csrf),
    )
    assert cp_resp.status_code == 200, cp_resp.text

    pay_resp = client.post(
        f"/api/v1/invoices/{inv_id}/payments",
        json={
            "expectedRevisions": [
                {"type": "invoice", "id": inv_id, "revision": "1"},
                {"type": "account", "id": acc_id, "revision": "1"},
            ],
            "payload": {"accountId": acc_id, "amountCents": "30000", "date": "2026-11-20"},
        },
        headers=_cmd_headers(csrf),
    )
    assert pay_resp.status_code == 200, pay_resp.text

    # Dezembro/2026 (mês atual, não deve vazar para PREVIOUS_MONTH)
    _create_direct_tx(
        client,
        csrf,
        tx_type="RECEIPT",
        description="Salário Dezembro",
        amount_cents="999999",
        category_id=inc_cat_id,
        account_id=acc_id,
        tx_date="2026-12-02",
    )
    _create_direct_tx(
        client,
        csrf,
        tx_type="DIRECT_EXPENSE",
        description="Mercado Dezembro",
        amount_cents="77777",
        category_id=exp_cat_id,
        account_id=acc_id,
        tx_date="2026-12-03",
    )

    expected_by_mode = {
        "BUDGET": ("180000", "80000", 80.0),
        "CASH": ("150000", "50000", 50.0),
        "PURCHASES": ("180000", "80000", 80.0),
    }

    for mode, (expected_exp, expected_exp_delta, expected_exp_pct) in expected_by_mode.items():
        resp = client.get(f"/api/v1/dashboard?preset=PREVIOUS_MONTH&mode={mode}&asOfDate=2026-12-10")
        assert resp.status_code == 200, resp.text
        body = resp.json()

        assert body["period"] == {
            "preset": "PREVIOUS_MONTH",
            "mode": mode,
            "startDate": "2026-11-01",
            "endDate": "2026-11-30",
        }
        assert body["report"]["incomeCents"] == "500000"
        assert body["report"]["expenseCents"] == expected_exp
        assert body["comparison"] is not None
        assert body["comparison"]["previousStartDate"] == "2026-10-01"
        assert body["comparison"]["previousEndDate"] == "2026-10-31"
        assert body["comparison"]["incomeHasBaseline"] is True
        assert body["comparison"]["incomeDeltaCents"] == "100000"
        assert body["comparison"]["incomeDeltaPercent"] == pytest.approx(25.0)
        assert body["comparison"]["expenseHasBaseline"] is True
        assert body["comparison"]["expenseDeltaCents"] == expected_exp_delta
        assert body["comparison"]["expenseDeltaPercent"] == pytest.approx(expected_exp_pct)

    # Contrato canônico preservado: sem alias no backend
    invalid = client.get("/api/v1/dashboard?preset=LAST_MONTH&mode=BUDGET&asOfDate=2026-12-10")
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("mode", ["BUDGET", "CASH", "PURCHASES"])
def test_dashboard_previous_month_empty_period_all_modes(
    client: TestClient, initialized_owner: dict[str, str], mode: str
) -> None:
    login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])

    resp = client.get(f"/api/v1/dashboard?preset=PREVIOUS_MONTH&mode={mode}&asOfDate=2026-12-10")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["period"] == {
        "preset": "PREVIOUS_MONTH",
        "mode": mode,
        "startDate": "2026-11-01",
        "endDate": "2026-11-30",
    }
    assert body["report"]["incomeCents"] == "0"
    assert body["report"]["expenseCents"] == "0"
    assert body["report"]["resultCents"] == "0"
    assert body["report"]["expenseBreakdown"] == []
    assert body["report"]["incomeBreakdown"] == []
    assert body["comparison"]["previousStartDate"] == "2026-10-01"
    assert body["comparison"]["previousEndDate"] == "2026-10-31"
    assert body["comparison"]["incomeHasBaseline"] is False
    assert body["comparison"]["incomeDeltaPercent"] is None
    assert body["comparison"]["expenseHasBaseline"] is False
    assert body["comparison"]["expenseDeltaPercent"] is None


@pytest.mark.parametrize(
    ("as_of_date", "expected_start", "expected_end", "expected_prev_start", "expected_prev_end"),
    [
        ("2026-12-10", "2026-11-01", "2026-11-30", "2026-10-01", "2026-10-31"),
        ("2026-01-15", "2025-12-01", "2025-12-31", "2025-11-01", "2025-11-30"),
        ("2026-02-10", "2026-01-01", "2026-01-31", "2025-12-01", "2025-12-31"),
        ("2026-03-31", "2026-02-01", "2026-02-28", "2026-01-01", "2026-01-31"),
        ("2024-03-31", "2024-02-01", "2024-02-29", "2024-01-01", "2024-01-31"),
        ("2028-03-01", "2028-02-01", "2028-02-29", "2028-01-01", "2028-01-31"),
        ("2024-04-10", "2024-03-01", "2024-03-31", "2024-02-01", "2024-02-29"),
        ("2026-04-10", "2026-03-01", "2026-03-31", "2026-02-01", "2026-02-28"),
    ],
)
def test_dashboard_previous_month_year_boundary_and_february_leap_non_leap(
    client: TestClient,
    initialized_owner: dict[str, str],
    as_of_date: str,
    expected_start: str,
    expected_end: str,
    expected_prev_start: str,
    expected_prev_end: str,
) -> None:
    login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])

    resp = client.get(f"/api/v1/dashboard?preset=PREVIOUS_MONTH&mode=BUDGET&asOfDate={as_of_date}")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["period"]["startDate"] == expected_start
    assert body["period"]["endDate"] == expected_end
    assert body["comparison"]["previousStartDate"] == expected_prev_start
    assert body["comparison"]["previousEndDate"] == expected_prev_end


def test_dashboard_all_other_period_presets(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])

    cases = [
        ("TODAY", "", "2026-12-10", "2026-12-10", True),
        ("YESTERDAY", "", "2026-12-09", "2026-12-09", True),
        ("THIS_WEEK", "", "2026-12-07", "2026-12-13", True),
        ("LAST_7_DAYS", "", "2026-12-04", "2026-12-10", True),
        ("THIS_MONTH", "", "2026-12-01", "2026-12-31", True),
        ("PREVIOUS_MONTH", "", "2026-11-01", "2026-11-30", True),
        ("LAST_30_DAYS", "", "2026-11-11", "2026-12-10", True),
        ("LAST_N_DAYS", "&lastNDays=30", "2026-11-11", "2026-12-10", True),
        ("THIS_SEMESTER", "", "2026-07-01", "2026-12-31", True),
        ("THIS_YEAR", "", "2026-01-01", "2026-12-31", True),
        ("ALL_TIME", "", "2000-01-01", "2036-12-10", False),
        ("CUSTOM", "&startDate=2026-11-05&endDate=2026-11-20", "2026-11-05", "2026-11-20", True),
    ]

    for preset, extra_qs, exp_start, exp_end, has_comparison in cases:
        resp = client.get(f"/api/v1/dashboard?preset={preset}&mode=BUDGET&asOfDate=2026-12-10{extra_qs}")
        assert resp.status_code == 200, f"{preset}: {resp.text}"
        body = resp.json()
        assert body["period"]["preset"] == preset
        assert body["period"]["startDate"] == exp_start
        assert body["period"]["endDate"] == exp_end
        assert (body["comparison"] is not None) is has_comparison


@pytest.mark.parametrize(
    ("utc_now_dt", "expected_as_of", "expected_start", "expected_end"),
    [
        # 22:30 BRT em 30/11/2026 -> ainda novembro no fuso America/Sao_Paulo -> Mês passado = Outubro/2026
        (datetime(2026, 12, 1, 1, 30, 0, tzinfo=timezone.utc), "2026-11-30", "2026-10-01", "2026-10-31"),
        # 00:00 BRT em 01/12/2026 -> já dezembro no fuso America/Sao_Paulo -> Mês passado = Novembro/2026
        (datetime(2026, 12, 1, 3, 0, 0, tzinfo=timezone.utc), "2026-12-01", "2026-11-01", "2026-11-30"),
        # 23:59 BRT em 31/12/2025 -> ainda dezembro/2025 -> Mês passado = Novembro/2025
        (datetime(2026, 1, 1, 2, 59, 0, tzinfo=timezone.utc), "2025-12-31", "2025-11-01", "2025-11-30"),
        # 00:00 BRT em 01/01/2026 -> já janeiro/2026 -> Mês passado = Dezembro/2025
        (datetime(2026, 1, 1, 3, 0, 0, tzinfo=timezone.utc), "2026-01-01", "2025-12-01", "2025-12-31"),
    ],
)
def test_dashboard_previous_month_respects_financial_timezone(
    client: TestClient,
    initialized_owner: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    utc_now_dt: datetime,
    expected_as_of: str,
    expected_start: str,
    expected_end: str,
) -> None:
    login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    monkeypatch.setattr("app.api.routes.finance.utc_now", lambda: utc_now_dt)

    resp = client.get("/api/v1/dashboard?preset=PREVIOUS_MONTH&mode=BUDGET")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["asOfDate"] == expected_as_of
    assert body["period"]["startDate"] == expected_start
    assert body["period"]["endDate"] == expected_end
