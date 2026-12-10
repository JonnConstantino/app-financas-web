from __future__ import annotations

import base64
import io
import uuid
import zipfile
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.config import SERVER_CAPABILITIES, Settings
from app.domain.dates import YearMonth
from app.domain.finance.credit_card_engine import CreditCardEngine
from app.domain.money import (
    MAX_CENTS,
    is_custom_installment_distribution,
    redistribute_installments,
    split_installments,
    validate_installment_amounts,
)
from app.infrastructure.db.session import build_engine
from app.main import create_app
from tests.conftest import TEST_ORIGIN, login_and_get_csrf


def _setup_card_and_categories(client: TestClient, csrf: str) -> dict[str, str]:
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}
    acc_id = str(uuid.uuid4())
    cat_id = str(uuid.uuid4())
    cat2_id = str(uuid.uuid4())
    card_id = str(uuid.uuid4())

    assert (
        client.post(
            "/api/v1/accounts",
            json={
                "payload": {
                    "id": acc_id,
                    "name": "Conta Principal",
                    "type": "BANK",
                    "openingBalanceCents": "1000000",
                    "openingDate": "2026-01-01",
                    "colorHex": 0xFF0D6E5B,
                    "iconName": "account_balance",
                }
            },
            headers=headers(),
        ).status_code
        == 200
    )
    for cid, cname in [(cat_id, "Eletrônicos"), (cat2_id, "Casa")]:
        assert (
            client.post(
                "/api/v1/categories",
                json={
                    "payload": {
                        "id": cid,
                        "type": "EXPENSE",
                        "name": cname,
                        "colorHex": 0xFFEA580C,
                        "iconName": "shopping_bag",
                    }
                },
                headers=headers(),
            ).status_code
            == 200
        )
    assert (
        client.post(
            "/api/v1/credit-cards",
            json={},
        ).status_code
        == 405
    )  # sanity: cards created via /commands
    assert (
        client.post(
            "/api/v1/commands",
            json={
                "command": "creditCard.create",
                "expectedRevisions": [{"type": "account", "id": acc_id, "revision": "1"}],
                "payload": {
                    "id": card_id,
                    "accountId": acc_id,
                    "name": "Nubank Ultravioleta",
                    "limitCents": "1000000",
                    "closingDay": 5,
                    "dueDay": 15,
                    "colorHex": 0xFF7C3AED,
                },
            },
            headers=headers(),
        ).status_code
        == 200
    )
    return {"acc_id": acc_id, "cat_id": cat_id, "cat2_id": cat2_id, "card_id": card_id}


def _pair_device(client: TestClient, csrf: str, name: str = "Moto G84") -> dict[str, str]:
    c_resp = client.post(
        "/api/v1/devices/pairing-codes",
        json={"label": name, "ttlSeconds": 300},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert c_resp.status_code == 201
    p_resp = client.post(
        "/api/v1/devices/pair",
        json={
            "pairingCode": c_resp.json()["code"],
            "deviceId": str(uuid.uuid4()),
            "name": name,
            "platform": "android",
            "protocolVersion": 1,
        },
    )
    assert p_resp.status_code == 200
    return p_resp.json()


def test_domain_installment_validation_and_deterministic_redistribution() -> None:
    # 411890 in 21x bank rounding: 19630 + 20 * 19613 = 411890
    custom_21 = [19630] + [19613] * 20
    assert validate_installment_amounts(411890, 21, custom_21) == custom_21
    assert is_custom_installment_distribution(411890, custom_21) is True
    assert is_custom_installment_distribution(411890, split_installments(411890, 21)) is False

    preview = CreditCardEngine.preview_installments(
        total_cents=411890,
        installment_count=21,
        first_cycle=YearMonth(2027, 1),
        closing_day=5,
        due_day=15,
        historical_paid_count=2,
        installment_amounts_cents=custom_21,
    )
    assert len(preview) == 21
    assert preview[0].amount_cents == 19630
    assert preview[0].is_historical_paid is True
    assert preview[1].amount_cents == 19613
    assert preview[1].is_historical_paid is True
    assert preview[2].is_historical_paid is False
    assert str(preview[0].cycle) == "2027-01"
    assert str(preview[20].cycle) == "2028-09"

    # Deterministic redistribution of remaining balance across non-fixed installments (Req #12)
    redist_21 = redistribute_installments(411890, 21, {0: 19630})
    assert redist_21 == custom_21

    redist_5 = redistribute_installments(30002, 5, {0: 10000, 2: 5000})
    assert redist_5 == [10000, 5001, 5000, 5001, 5000]
    assert sum(redist_5) == 30002

    with pytest.raises(ValueError, match="excede|insuficiente"):
        redistribute_installments(100, 3, {0: 99})
    with pytest.raises(ValueError, match="soma"):
        validate_installment_amounts(411900, 21, custom_21)


def test_create_auto_and_custom_21x_4118_90_and_all_consumers(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    ids = _setup_card_and_categories(client, csrf)
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    # Check capabilities in /auth/session, /devices/pair, and /sync/status without breaking /health
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json() == {"service": "financas", "protocolVersion": 1}

    sess = client.get("/api/v1/auth/session")
    assert sess.status_code == 200
    assert set(SERVER_CAPABILITIES).issubset(set(sess.json()["dataset"]["capabilities"]))

    paired = _pair_device(client, csrf)
    assert set(SERVER_CAPABILITIES).issubset(set(paired["capabilities"]))
    sync_status = client.get("/api/v1/sync/status", headers={"Authorization": f"Bearer {paired['token']}"})
    assert sync_status.status_code == 200
    assert set(SERVER_CAPABILITIES).issubset(set(sync_status.json()["capabilities"]))

    # 1. Creation WITHOUT installmentAmountsCents preserves automatic split (Req #1)
    auto_id = str(uuid.uuid4())
    resp_auto = client.post(
        "/api/v1/credit-purchases",
        json={
            "expectedRevisions": [
                {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                {"type": "category", "id": ids["cat_id"], "revision": "1"},
            ],
            "payload": {
                "id": auto_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Compra Automática",
                "totalCents": "10000",
                "date": "2026-12-02",
                "installmentCount": 3,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
            },
        },
        headers=headers(),
    )
    assert resp_auto.status_code == 200, resp_auto.text
    auto_detail = client.get(f"/api/v1/credit-purchases/{auto_id}").json()
    assert auto_detail["hasCustomInstallments"] is False
    assert [i["amountCents"] for i in auto_detail["installments"]] == ["3334", "3333", "3333"]

    # 2 & 3. Creation with R$ 4.118,90 in 21x: first R$ 196,30 and 20x R$ 196,13 (Req #2, #3)
    custom_21_strs = ["19630"] + ["19613"] * 20
    # 4. Reject same list with totalCents = 411900 (Req #4)
    bad_id = str(uuid.uuid4())
    resp_bad = client.post(
        "/api/v1/credit-purchases",
        json={
            "expectedRevisions": [
                {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                {"type": "category", "id": ids["cat_id"], "revision": "1"},
            ],
            "payload": {
                "id": bad_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Divergente",
                "totalCents": "411900",
                "date": "2026-12-08",
                "installmentCount": 21,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
                "installmentAmountsCents": custom_21_strs,
            },
        },
        headers=headers(),
    )
    assert resp_bad.status_code == 422
    assert resp_bad.json()["code"] == "INSTALLMENT_SUM_MISMATCH"
    assert client.get(f"/api/v1/credit-purchases/{bad_id}").status_code == 404

    # 5. Explicit correction of total to 411890 succeeds (Req #5)
    custom_id = str(uuid.uuid4())
    inst_ids = [str(uuid.uuid4()) for _ in range(21)]
    inv_cands = [{"cycle": str(YearMonth(2027, 1).plus_months(i)), "id": str(uuid.uuid4())} for i in range(21)]
    resp_ok = client.post(
        "/api/v1/credit-purchases",
        json={
            "expectedRevisions": [
                {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                {"type": "category", "id": ids["cat_id"], "revision": "1"},
            ],
            "payload": {
                "id": custom_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Notebook Banco",
                "totalCents": "411890",
                "date": "2026-12-08",
                "installmentCount": 21,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
                "installmentIds": inst_ids,
                "invoiceCandidates": inv_cands,
                "installmentAmountsCents": custom_21_strs,
            },
        },
        headers=headers(),
    )
    assert resp_ok.status_code == 200, resp_ok.text
    detail = client.get(f"/api/v1/credit-purchases/{custom_id}").json()
    assert detail["hasCustomInstallments"] is True
    assert [i["amountCents"] for i in detail["installments"]] == custom_21_strs
    assert [i["id"] for i in detail["installments"]] == inst_ids

    # Verify all consumers reflect exact custom installment values (19630 in 2027-01, 19613 in 2027-02):
    # Create budget for cat_id so budget consumer is checked too
    assert (
        client.post(
            "/api/v1/commands",
            json={
                "command": "budget.upsert",
                "expectedRevisions": [{"type": "category", "id": ids["cat_id"], "revision": "1"}],
                "payload": {
                    "id": str(uuid.uuid4()),
                    "categoryId": ids["cat_id"],
                    "yearMonth": "2027-01",
                    "limitCents": "100000",
                    "warningThresholdPercent": 80,
                    "exceededThresholdPercent": 100,
                    "repeatFollowingMonths": True,
                },
            },
            headers=headers(),
        ).status_code
        == 200
    )

    invs = client.get(f"/api/v1/invoices?cardId={ids['card_id']}&asOfDate=2026-12-09").json()["items"]
    inv_jan = next(i for i in invs if i["cycle"] == "2027-01")
    inv_feb = next(i for i in invs if i["cycle"] == "2027-02")
    # 2027-01 has auto(3334) + custom(19630) = 22964
    assert inv_jan["grossCents"] == "22964"
    # 2027-02 has auto(3333) + custom(19613) = 22946
    assert inv_feb["grossCents"] == "22946"

    cards_list = client.get("/api/v1/credit-cards?asOfDate=2026-12-09").json()["items"]
    card_item = next(c for c in cards_list if c["id"] == ids["card_id"])
    assert card_item["openDebtCents"] == str(10000 + 411890)
    assert card_item["estimatedAvailableLimitCents"] == str(1000000 - (10000 + 411890))

    rep = client.get("/api/v1/reports/period?startDate=2027-01-01&endDate=2027-01-31&mode=BUDGET&asOfDate=2026-12-09").json()
    assert rep["expenseCents"] == "22964"

    proj = client.get("/api/v1/planning/projection?horizonMonths=3&asOfDate=2026-12-09").json()
    proj_jan = next(m for m in proj["months"] if m["yearMonth"] == "2027-01")
    assert proj_jan["expectedOutflowsCents"] == "22964"

    cal = client.get("/api/v1/calendar?yearMonth=2027-01&mode=BUDGET&asOfDate=2026-12-09").json()
    assert cal["totalPendingExpenseCents"] == "22964"

    budgets = client.get("/api/v1/planning/budgets?yearMonth=2027-01&asOfDate=2026-12-09").json()["items"]
    assert budgets[0]["committedPendingCents"] == "22964"

    dash = client.get("/api/v1/dashboard?preset=THIS_MONTH&mode=PURCHASES&asOfDate=2026-12-09").json()
    assert dash["report"]["expenseCents"] == "421890"
    assert dash["report"]["totalCreditCardDebtCents"] == "421890"

    xlsx = client.get("/api/v1/exports/xlsx?scope=COMPLETE")
    assert xlsx.status_code == 200
    with zipfile.ZipFile(io.BytesIO(xlsx.content), "r") as zf:
        assert "xl/worksheets/sheet8.xml" in zf.namelist()
        sheet8 = zf.read("xl/worksheets/sheet8.xml").decode("utf-8")
        assert "196.30" in sheet8
        assert "196.13" in sheet8


def test_inplace_edit_metadata_preservation_conflict_and_idempotency(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    ids = _setup_card_and_categories(client, csrf)
    paired = _pair_device(client, csrf)
    bearer = {"Authorization": f"Bearer {paired['token']}"}
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    purchase_id = str(uuid.uuid4())
    inst_ids = [str(uuid.uuid4()) for _ in range(3)]
    inv_ids = [str(uuid.uuid4()) for _ in range(3)]

    create_res = client.post(
        "/api/v1/credit-purchases",
        json={
            "expectedRevisions": [
                {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                {"type": "category", "id": ids["cat_id"], "revision": "1"},
            ],
            "payload": {
                "id": purchase_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Geladeira",
                "totalCents": "30000",
                "date": "2026-12-01",
                "installmentCount": 3,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
                "installmentIds": inst_ids,
                "invoiceCandidates": [
                    {"cycle": "2027-01", "id": inv_ids[0]},
                    {"cycle": "2027-02", "id": inv_ids[1]},
                    {"cycle": "2027-03", "id": inv_ids[2]},
                ],
                "installmentAmountsCents": ["12000", "9000", "9000"],
            },
        },
        headers=headers(),
    ).json()
    create_cursor = create_res["commitCursor"]

    before = client.get(f"/api/v1/credit-purchases/{purchase_id}").json()
    before_inst_created = {i["id"]: i["invoiceId"] for i in before["installments"]}

    # 6. Edit values in-place preserving IDs, sequence, invoiceId, createdAt, zero tombstones (Req #6)
    edit_op_id = str(uuid.uuid4())
    edit_payload = {
        "id": purchase_id,
        "cardId": ids["card_id"],
        "categoryId": ids["cat_id"],
        "description": "Geladeira",
        "totalCents": "31000",
        "date": "2026-12-01",
        "installmentCount": 3,
        "firstCycle": "2027-01",
        "historicalPaidCount": 0,
        "installmentAmountsCents": ["13000", "9000", "9000"],
    }
    edit_resp = client.put(
        f"/api/v1/credit-purchases/{purchase_id}",
        json={
            "operationId": edit_op_id,
            "expectedRevisions": [
                {"type": "credit_purchase", "id": purchase_id, "revision": before["revision"]},
                {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                {"type": "category", "id": ids["cat_id"], "revision": "1"},
                {"type": "credit_installment", "id": inst_ids[0], "revision": "1"},
            ],
            "payload": edit_payload,
        },
        headers=headers(),
    )
    assert edit_resp.status_code == 200, edit_resp.text
    edit_body = edit_resp.json()
    assert all(ch["deleted"] is False for ch in edit_body["changes"])
    changed_types = [ch["type"] for ch in edit_body["changes"]]
    assert changed_types == ["credit_purchase", "credit_installment"]
    assert edit_body["changes"][1]["id"] == inst_ids[0]
    assert edit_body["changes"][1]["revision"] == "2"

    after = client.get(f"/api/v1/credit-purchases/{purchase_id}").json()
    assert [i["id"] for i in after["installments"]] == inst_ids
    assert {i["id"]: i["invoiceId"] for i in after["installments"]} == before_inst_created
    assert [i["amountCents"] for i in after["installments"]] == ["13000", "9000", "9000"]

    # 15. Idempotent replay & payload mismatch (Req #15)
    replay = client.put(
        f"/api/v1/credit-purchases/{purchase_id}",
        json={
            "operationId": edit_op_id,
            "expectedRevisions": [
                {"type": "credit_purchase", "id": purchase_id, "revision": before["revision"]},
                {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                {"type": "category", "id": ids["cat_id"], "revision": "1"},
                {"type": "credit_installment", "id": inst_ids[0], "revision": "1"},
            ],
            "payload": edit_payload,
        },
        headers=headers(),
    )
    assert replay.status_code == 200
    assert replay.json()["duplicate"] is True

    mismatch = client.put(
        f"/api/v1/credit-purchases/{purchase_id}",
        json={
            "operationId": edit_op_id,
            "expectedRevisions": [],
            "payload": {**edit_payload, "installmentAmountsCents": ["14000", "8500", "8500"]},
        },
        headers=headers(),
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["code"] == "OPERATION_ID_PAYLOAD_MISMATCH"

    # 7. Edit metadata (description, category, note) WITHOUT installmentAmountsCents preserves custom values (Req #7)
    meta_resp = client.put(
        f"/api/v1/credit-purchases/{purchase_id}",
        json={
            "expectedRevisions": [
                {"type": "credit_purchase", "id": purchase_id, "revision": after["revision"]},
                {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                {"type": "category", "id": ids["cat2_id"], "revision": "1"},
            ],
            "payload": {
                "id": purchase_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat2_id"],
                "description": "Geladeira Frost Free",
                "totalCents": "31000",
                "date": "2026-12-01",
                "installmentCount": 3,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
                "note": "Atualizada",
            },
        },
        headers=headers(),
    )
    assert meta_resp.status_code == 200, meta_resp.text
    assert [ch["type"] for ch in meta_resp.json()["changes"]] == ["credit_purchase"]
    after_meta = client.get(f"/api/v1/credit-purchases/{purchase_id}").json()
    assert after_meta["description"] == "Geladeira Frost Free"
    assert [i["amountCents"] for i in after_meta["installments"]] == ["13000", "9000", "9000"]

    # 14a. Legacy client attempting to change totalCents without installmentAmountsCents gets 409 CUSTOM_INSTALLMENTS_REQUIRED
    legacy_resp = client.post(
        "/api/v1/sync/push",
        json={
            "protocolVersion": 1,
            "datasetId": paired["datasetId"],
            "epoch": paired["epoch"],
            "deviceId": paired["deviceId"],
            "operations": [
                {
                    "operationId": str(uuid.uuid4()),
                    "commandVersion": 1,
                    "command": "creditPurchase.update",
                    "dependsOn": [],
                    "expectedRevisions": [
                        {"type": "credit_purchase", "id": purchase_id, "revision": after_meta["revision"]},
                        {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                        {"type": "category", "id": ids["cat2_id"], "revision": "1"},
                    ],
                    "payload": {
                        "id": purchase_id,
                        "cardId": ids["card_id"],
                        "categoryId": ids["cat2_id"],
                        "description": "Geladeira Frost Free",
                        "totalCents": "33000",
                        "date": "2026-12-01",
                        "installmentCount": 3,
                        "firstCycle": "2027-01",
                        "historicalPaidCount": 0,
                    },
                }
            ],
        },
        headers=bearer,
    )
    assert legacy_resp.status_code == 200
    res0 = legacy_resp.json()["results"][0]
    assert res0["status"] == "conflict"
    assert res0["error"]["code"] == "CUSTOM_INSTALLMENTS_REQUIRED"
    returned_types = {cs["type"] for cs in res0["currentStates"]}
    assert returned_types == {"credit_purchase", "credit_installment"}

    # 14b. Concurrent revision conflict on stale revision (Req #14)
    stale_resp = client.put(
        f"/api/v1/credit-purchases/{purchase_id}",
        json={
            "expectedRevisions": [
                {"type": "credit_purchase", "id": purchase_id, "revision": "1"},
                {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                {"type": "category", "id": ids["cat2_id"], "revision": "1"},
            ],
            "payload": {
                "id": purchase_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat2_id"],
                "description": "Concorrente",
                "totalCents": "31000",
                "date": "2026-12-01",
                "installmentCount": 3,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
            },
        },
        headers=headers(),
    )
    assert stale_resp.status_code == 409
    assert stale_resp.json()["code"] == "REVISION_CONFLICT"

    # Verify sync pull sees all commits cleanly
    pull = client.get(
        f"/api/v1/sync/pull?cursor={create_cursor}&limit=50&datasetId={paired['datasetId']}&epoch={paired['epoch']}",
        headers=bearer,
    ).json()
    assert len(pull["commits"]) >= 2


def test_historical_paid_cash_payments_partial_settlement_and_closed_invoice_protection(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    ids = _setup_card_and_categories(client, csrf)
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    # 8. Purchase with 1st installment historically paid & 2nd open, plus invoice 2026-12 already closed (closing_day=5 vs today>=2026-12-09)
    p_id = str(uuid.uuid4())
    i1_id = str(uuid.uuid4())
    i2_id = str(uuid.uuid4())
    i3_id = str(uuid.uuid4())
    inv1_id = str(uuid.uuid4())
    inv2_id = str(uuid.uuid4())
    inv3_id = str(uuid.uuid4())

    assert (
        client.post(
            "/api/v1/credit-purchases",
            json={
                "expectedRevisions": [
                    {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                    {"type": "category", "id": ids["cat_id"], "revision": "1"},
                ],
                "payload": {
                    "id": p_id,
                    "cardId": ids["card_id"],
                    "categoryId": ids["cat_id"],
                    "description": "Curso Anual",
                    "totalCents": "30000",
                    "date": "2026-11-10",
                    "installmentCount": 3,
                    "firstCycle": "2026-11",
                    "historicalPaidCount": 1,
                    "installmentIds": [i1_id, i2_id, i3_id],
                    "invoiceCandidates": [
                        {"cycle": "2026-11", "id": inv1_id},
                        {"cycle": "2026-12", "id": inv2_id},
                        {"cycle": "2027-01", "id": inv3_id},
                    ],
                    "installmentAmountsCents": ["10500", "9750", "9750"],
                },
            },
            headers=headers(),
        ).status_code
        == 200
    )

    detail = client.get(f"/api/v1/credit-purchases/{p_id}?asOfDate=2026-12-09").json()
    assert detail["installments"][0]["historicalPaidCents"] == "10500"
    assert detail["installments"][1]["isInvoiceClosed"] is True
    assert detail["installments"][2]["isInvoiceClosed"] is False

    # Try altering historical paid installment WITHOUT confirmation -> rejected + atomic (Req #8, #13)
    no_hist_conf = client.put(
        f"/api/v1/credit-purchases/{p_id}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": p_id, "revision": detail["revision"]}],
            "payload": {
                "id": p_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Não deve persistir",
                "totalCents": "30500",
                "date": "2026-11-10",
                "installmentCount": 3,
                "firstCycle": "2026-11",
                "historicalPaidCount": 1,
                "installmentAmountsCents": ["11000", "9750", "9750"],
            },
        },
        headers=headers(),
    )
    assert no_hist_conf.status_code == 422
    assert no_hist_conf.json()["code"] == "CONFIRMATION_REQUIRED_HISTORICAL_PAID"
    # Atomic check: description and amounts remained untouched
    still = client.get(f"/api/v1/credit-purchases/{p_id}").json()
    assert still["description"] == "Curso Anual"
    assert still["totalCents"] == "30000"

    # With confirmHistoricalPaidAdjustment=true -> succeeds, historical_paid_cents updated to 11000, zero cash tx created
    tx_count_before = client.get("/api/v1/transactions").json()["totalCount"]
    with_hist_conf = client.put(
        f"/api/v1/credit-purchases/{p_id}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": p_id, "revision": detail["revision"]}],
            "payload": {
                "id": p_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Curso Anual",
                "totalCents": "30500",
                "date": "2026-11-10",
                "installmentCount": 3,
                "firstCycle": "2026-11",
                "historicalPaidCount": 1,
                "installmentAmountsCents": ["11000", "9750", "9750"],
                "confirmHistoricalPaidAdjustment": True,
            },
        },
        headers=headers(),
    )
    assert with_hist_conf.status_code == 200, with_hist_conf.text
    after_hist = client.get(f"/api/v1/credit-purchases/{p_id}").json()
    assert after_hist["installments"][0]["amountCents"] == "11000"
    assert after_hist["installments"][0]["historicalPaidCents"] == "11000"
    assert client.get("/api/v1/transactions").json()["totalCount"] == tx_count_before

    # Closed unpaid invoice (2026-12) requires confirmClosedInvoiceAdjustment
    no_closed_conf = client.put(
        f"/api/v1/credit-purchases/{p_id}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": p_id, "revision": after_hist["revision"]}],
            "payload": {
                "id": p_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Curso Anual",
                "totalCents": "30700",
                "date": "2026-11-10",
                "installmentCount": 3,
                "firstCycle": "2026-11",
                "historicalPaidCount": 1,
                "installmentAmountsCents": ["11000", "9950", "9750"],
            },
        },
        headers=headers(),
    )
    assert no_closed_conf.status_code == 422
    assert no_closed_conf.json()["code"] == "CONFIRMATION_REQUIRED_CLOSED_INVOICE"

    # 9 & 10. Pay 2026-12 invoice (real cash payment -> partial purchase settlement)
    invs = client.get(f"/api/v1/invoices?cardId={ids['card_id']}").json()["items"]
    inv_dec = next(i for i in invs if i["cycle"] == "2026-12")
    pay_resp = client.post(
        f"/api/v1/invoices/{inv_dec['id']}/payments",
        json={
            "expectedRevisions": [
                {"type": "invoice", "id": inv_dec["id"], "revision": inv_dec["revision"]},
                {"type": "account", "id": ids["acc_id"], "revision": "1"},
            ],
            "payload": {"accountId": ids["acc_id"], "amountCents": "9750", "date": "2026-12-09"},
        },
        headers=headers(),
    )
    assert pay_resp.status_code == 200, pay_resp.text

    # Trying to alter paid installment 2 must fail with PURCHASE_HAS_PAYMENTS (Req #9)
    paid_block = client.put(
        f"/api/v1/credit-purchases/{p_id}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": p_id, "revision": after_hist["revision"]}],
            "payload": {
                "id": p_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Curso Anual",
                "totalCents": "31000",
                "date": "2026-11-10",
                "installmentCount": 3,
                "firstCycle": "2026-11",
                "historicalPaidCount": 1,
                "installmentAmountsCents": ["11000", "10250", "9750"],
                "confirmClosedInvoiceAdjustment": True,
            },
        },
        headers=headers(),
    )
    assert paid_block.status_code == 422
    assert paid_block.json()["code"] == "PURCHASE_HAS_PAYMENTS"

    # Structural change on partially paid purchase must also remain blocked with PURCHASE_HAS_PAYMENTS
    struct_block = client.put(
        f"/api/v1/credit-purchases/{p_id}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": p_id, "revision": after_hist["revision"]}],
            "payload": {
                "id": p_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Curso Anual",
                "totalCents": "30500",
                "date": "2026-11-10",
                "installmentCount": 4,
                "firstCycle": "2026-11",
                "historicalPaidCount": 1,
                "installmentAmountsCents": ["11000", "9750", "4875", "4875"],
            },
        },
        headers=headers(),
    )
    assert struct_block.status_code == 422
    assert struct_block.json()["code"] == "PURCHASE_HAS_PAYMENTS"

    # Adjusting UNPAID installment 3 in partially paid purchase succeeds while preserving allocation on installment 2 (Req #10)
    unpaid_ok = client.put(
        f"/api/v1/credit-purchases/{p_id}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": p_id, "revision": after_hist["revision"]}],
            "payload": {
                "id": p_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Curso Anual",
                "totalCents": "31250",
                "date": "2026-11-10",
                "installmentCount": 3,
                "firstCycle": "2026-11",
                "historicalPaidCount": 1,
                "installmentAmountsCents": ["11000", "9750", "10500"],
            },
        },
        headers=headers(),
    )
    assert unpaid_ok.status_code == 200, unpaid_ok.text
    after_partial = client.get(f"/api/v1/credit-purchases/{p_id}").json()
    assert after_partial["paidCents"] == "20750"  # 11000 historical + 9750 cash
    assert after_partial["remainingCents"] == "10500"
    assert after_partial["installments"][1]["allocatedPaidCents"] == "9750"

    # Credit adjustment on installment 3 -> cannot lower installment 3 below adjustment
    inv_jan = next(i for i in client.get(f"/api/v1/invoices?cardId={ids['card_id']}").json()["items"] if i["cycle"] == "2027-01")
    adj_resp = client.post(
        "/api/v1/credit-adjustments",
        json={
            "expectedRevisions": [
                {"type": "credit_purchase", "id": p_id, "revision": after_partial["revision"]},
                {"type": "invoice", "id": inv_jan["id"], "revision": inv_jan["revision"]},
            ],
            "payload": {
                "purchaseId": p_id,
                "invoiceId": inv_jan["id"],
                "amountCents": "4000",
                "date": "2026-12-09",
                "reason": "Desconto parcial",
            },
        },
        headers=headers(),
    )
    assert adj_resp.status_code == 200
    below_adj = client.put(
        f"/api/v1/credit-purchases/{p_id}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": p_id, "revision": after_partial["revision"]}],
            "payload": {
                "id": p_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Curso Anual",
                "totalCents": "23750",
                "date": "2026-11-10",
                "installmentCount": 3,
                "firstCycle": "2026-11",
                "historicalPaidCount": 1,
                "installmentAmountsCents": ["11000", "9750", "3000"],
            },
        },
        headers=headers(),
    )
    assert below_adj.status_code == 422
    assert below_adj.json()["code"] == "INSTALLMENT_BELOW_ADJUSTMENTS"


@pytest.mark.parametrize(
    ("bad_amounts", "expected_code"),
    [
        (["10000"], "INVALID_INSTALLMENT_AMOUNTS_COUNT"),
        (["0", "20000"], "INVALID_INSTALLMENT_AMOUNT"),
        (["-100", "20100"], "INVALID_INSTALLMENT_AMOUNT"),
        (["100.00", "10000"], "INVALID_INSTALLMENT_AMOUNT"),
        ([None, "20000"], "INVALID_INSTALLMENT_AMOUNT"),
        ([10000, 10000], "INVALID_INSTALLMENT_AMOUNT"),
        (["010000", "10000"], "INVALID_INSTALLMENT_AMOUNT"),
        ([str(MAX_CENTS + 1), "1"], "INVALID_INSTALLMENT_AMOUNT"),
        ("10000", "INVALID_INSTALLMENT_AMOUNTS"),
    ],
)
def test_validation_of_count_positive_format_and_bounds(
    client: TestClient,
    initialized_owner: dict[str, str],
    bad_amounts: object,
    expected_code: str,
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    ids = _setup_card_and_categories(client, csrf)
    resp = client.post(
        "/api/v1/credit-purchases",
        json={
            "expectedRevisions": [
                {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                {"type": "category", "id": ids["cat_id"], "revision": "1"},
            ],
            "payload": {
                "id": str(uuid.uuid4()),
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Teste Validação",
                "totalCents": "20000",
                "date": "2026-12-05",
                "installmentCount": 2,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
                "installmentAmountsCents": bad_amounts,
            },
        },
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == expected_code


def test_snapshot_sync_and_backup_restore_preserve_custom_installments(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    ids = _setup_card_and_categories(client, csrf)
    paired = _pair_device(client, csrf)
    bearer = {"Authorization": f"Bearer {paired['token']}"}
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    p_id = str(uuid.uuid4())
    custom_21 = ["19630"] + ["19613"] * 20
    assert (
        client.post(
            "/api/v1/credit-purchases",
            json={
                "expectedRevisions": [
                    {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                    {"type": "category", "id": ids["cat_id"], "revision": "1"},
                ],
                "payload": {
                    "id": p_id,
                    "cardId": ids["card_id"],
                    "categoryId": ids["cat_id"],
                    "description": "Compra Backup 21x",
                    "totalCents": "411890",
                    "date": "2026-12-08",
                    "installmentCount": 21,
                    "firstCycle": "2027-01",
                    "historicalPaidCount": 0,
                    "installmentAmountsCents": custom_21,
                },
            },
            headers=headers(),
        ).status_code
        == 200
    )

    # Sync join snapshot preserves exact custom installments
    paired2 = _pair_device(client, csrf, name="Second Android")
    join_resp = client.post(
        "/api/v1/sync/bootstrap",
        json={
            "protocolVersion": 1,
            "mode": "join",
            "datasetId": paired2["datasetId"],
            "epoch": paired2["epoch"],
            "operationId": str(uuid.uuid4()),
            "snapshot": None,
        },
        headers={"Authorization": f"Bearer {paired2['token']}"},
    )
    assert join_resp.status_code == 200
    join_insts = sorted(
        (i for i in join_resp.json()["snapshot"]["creditInstallments"] if i["purchaseId"] == p_id),
        key=lambda x: x["sequence"],
    )
    assert [i["amountCents"] for i in join_insts] == custom_21

    # Export backup, restore backup, verify custom installments survive identically (Req #16)
    exp = client.post(
        "/api/v1/backup/export",
        json={"allowUnencrypted": True},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert exp.status_code == 200
    b64 = base64.b64encode(exp.content).decode("ascii")

    prev = client.post(
        "/api/v1/backup/preview",
        json={"backupContentBase64": b64},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert prev.status_code == 200

    rest = client.post(
        "/api/v1/backup/restore",
        json={"backupContentBase64": b64, "confirmReplace": True, "revokeAllDevices": False},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert rest.status_code == 200

    after_restore = client.get(f"/api/v1/credit-purchases/{p_id}").json()
    assert after_restore["hasCustomInstallments"] is True
    assert [i["amountCents"] for i in after_restore["installments"]] == custom_21


def test_real_case_4118_90_21x_full_acceptance_and_restart_persistence(
    client: TestClient, initialized_owner: dict[str, str], test_settings: Settings
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    ids = _setup_card_and_categories(client, csrf)
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    custom_21 = ["19630"] + ["19613"] * 20

    # 1. Existing purchase created with automatic distribution for R$ 4.118,90 in 21x -> customize in-place
    auto_21_id = str(uuid.uuid4())
    assert (
        client.post(
            "/api/v1/credit-purchases",
            json={
                "expectedRevisions": [
                    {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                    {"type": "category", "id": ids["cat_id"], "revision": "1"},
                ],
                "payload": {
                    "id": auto_21_id,
                    "cardId": ids["card_id"],
                    "categoryId": ids["cat_id"],
                    "description": "Compra Auto 21x",
                    "totalCents": "411890",
                    "date": "2026-12-08",
                    "installmentCount": 21,
                    "firstCycle": "2027-01",
                    "historicalPaidCount": 0,
                },
            },
            headers=headers(),
        ).status_code
        == 200
    )
    auto_before = client.get(f"/api/v1/credit-purchases/{auto_21_id}").json()
    assert auto_before["hasCustomInstallments"] is False
    auto_inst_ids = [i["id"] for i in auto_before["installments"]]
    auto_inv_ids = [i["invoiceId"] for i in auto_before["installments"]]

    edit_auto_resp = client.put(
        f"/api/v1/credit-purchases/{auto_21_id}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": auto_21_id, "revision": auto_before["revision"]}],
            "payload": {
                "id": auto_21_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Compra Auto 21x",
                "totalCents": "411890",
                "date": "2026-12-08",
                "installmentCount": 21,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
                "installmentAmountsCents": custom_21,
            },
        },
        headers=headers(),
    )
    assert edit_auto_resp.status_code == 200, edit_auto_resp.text
    assert all(ch["deleted"] is False for ch in edit_auto_resp.json()["changes"])
    auto_after = client.get(f"/api/v1/credit-purchases/{auto_21_id}").json()
    assert auto_after["hasCustomInstallments"] is True
    assert [i["id"] for i in auto_after["installments"]] == auto_inst_ids
    assert [i["invoiceId"] for i in auto_after["installments"]] == auto_inv_ids
    assert [i["amountCents"] for i in auto_after["installments"]] == custom_21

    # 2. Existing purchase created with incorrect total R$ 4.119,00 (411900) in 21x:
    #    - reject saving custom_21 when total remains 411900
    #    - accept after explicit correction of total to 411890
    wrong_id = str(uuid.uuid4())
    assert (
        client.post(
            "/api/v1/credit-purchases",
            json={
                "expectedRevisions": [
                    {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                    {"type": "category", "id": ids["cat_id"], "revision": "1"},
                ],
                "payload": {
                    "id": wrong_id,
                    "cardId": ids["card_id"],
                    "categoryId": ids["cat_id"],
                    "description": "Compra 4119 Errada",
                    "totalCents": "411900",
                    "date": "2026-12-08",
                    "installmentCount": 21,
                    "firstCycle": "2027-01",
                    "historicalPaidCount": 0,
                },
            },
            headers=headers(),
        ).status_code
        == 200
    )
    wrong_before = client.get(f"/api/v1/credit-purchases/{wrong_id}").json()
    wrong_inst_ids = [i["id"] for i in wrong_before["installments"]]

    reject_wrong = client.put(
        f"/api/v1/credit-purchases/{wrong_id}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": wrong_id, "revision": wrong_before["revision"]}],
            "payload": {
                "id": wrong_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Compra 4119 Errada",
                "totalCents": "411900",
                "date": "2026-12-08",
                "installmentCount": 21,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
                "installmentAmountsCents": custom_21,
            },
        },
        headers=headers(),
    )
    assert reject_wrong.status_code == 422
    assert reject_wrong.json()["code"] == "INSTALLMENT_SUM_MISMATCH"

    fix_wrong = client.put(
        f"/api/v1/credit-purchases/{wrong_id}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": wrong_id, "revision": wrong_before["revision"]}],
            "payload": {
                "id": wrong_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Compra Corrigida 4118,90",
                "totalCents": "411890",
                "date": "2026-12-08",
                "installmentCount": 21,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
                "installmentAmountsCents": custom_21,
            },
        },
        headers=headers(),
    )
    assert fix_wrong.status_code == 200, fix_wrong.text
    fixed = client.get(f"/api/v1/credit-purchases/{wrong_id}").json()
    assert fixed["totalCents"] == "411890"
    assert [i["id"] for i in fixed["installments"]] == wrong_inst_ids
    assert [i["amountCents"] for i in fixed["installments"]] == custom_21

    # Metadata edit preserves custom 21x values
    meta_ok = client.put(
        f"/api/v1/credit-purchases/{wrong_id}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": wrong_id, "revision": fixed["revision"]}],
            "payload": {
                "id": wrong_id,
                "cardId": ids["card_id"],
                "categoryId": ids["cat2_id"],
                "description": "Compra Corrigida Metadados",
                "totalCents": "411890",
                "date": "2026-12-08",
                "installmentCount": 21,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
                "note": "Nota preservada",
            },
        },
        headers=headers(),
    )
    assert meta_ok.status_code == 200

    # 3. Verify persistence after full app/engine restart on same SQLite DB
    restarted_engine = build_engine(test_settings.database_url)
    restarted_app = create_app(settings=test_settings, engine=restarted_engine)
    try:
        with TestClient(restarted_app, base_url=TEST_ORIGIN) as restarted_client:
            login_and_get_csrf(restarted_client, initialized_owner["username"], initialized_owner["password"])
            persisted = restarted_client.get(f"/api/v1/credit-purchases/{wrong_id}").json()
            assert persisted["description"] == "Compra Corrigida Metadados"
            assert persisted["totalCents"] == "411890"
            assert persisted["hasCustomInstallments"] is True
            assert [i["amountCents"] for i in persisted["installments"]] == custom_21
            invs = restarted_client.get(f"/api/v1/invoices?cardId={ids['card_id']}").json()["items"]
            inv_map = {inv["cycle"]: inv for inv in invs}
            assert inv_map["2027-01"]["grossCents"] == str(19630 * 2)
            assert inv_map["2027-02"]["grossCents"] == str(19613 * 2)
    finally:
        restarted_engine.dispose()


def test_audit_structural_protections_and_strict_payload_types(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    ids = _setup_card_and_categories(client, csrf)
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    # AUD-001: Purchase A and Purchase B share invoice 2027-01; paying only Purchase A's amount
    # still marks invoice 2027-01 as having cash payments -> Purchase B cannot structurally delete/recreate
    # its installment on 2027-01 (nor alter it in-place)
    pur_a = str(uuid.uuid4())
    pur_b = str(uuid.uuid4())
    for pid, amt in [(pur_a, "10000"), (pur_b, "20000")]:
        assert (
            client.post(
                "/api/v1/credit-purchases",
                json={
                    "expectedRevisions": [
                        {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                        {"type": "category", "id": ids["cat_id"], "revision": "1"},
                    ],
                    "payload": {
                        "id": pid,
                        "cardId": ids["card_id"],
                        "categoryId": ids["cat_id"],
                        "description": f"Compra {pid[:4]}",
                        "totalCents": amt,
                        "date": "2026-12-08",
                        "installmentCount": 2,
                        "firstCycle": "2027-01",
                        "historicalPaidCount": 0,
                    },
                },
                headers=headers(),
            ).status_code
            == 200
        )

    inv_jan = next(i for i in client.get(f"/api/v1/invoices?cardId={ids['card_id']}").json()["items"] if i["cycle"] == "2027-01")
    # Pay only 5000 (allocated to earlier/smaller purchase A, leaving purchase B with 0 allocated)
    assert (
        client.post(
            f"/api/v1/invoices/{inv_jan['id']}/payments",
            json={
                "expectedRevisions": [
                    {"type": "invoice", "id": inv_jan["id"], "revision": inv_jan["revision"]},
                    {"type": "account", "id": ids["acc_id"], "revision": "1"},
                ],
                "payload": {"accountId": ids["acc_id"], "amountCents": "5000", "date": "2026-12-09"},
            },
            headers=headers(),
        ).status_code
        == 200
    )

    pur_b_detail = client.get(f"/api/v1/credit-purchases/{pur_b}").json()
    # Structural edit on Purchase B must be blocked with PURCHASE_HAS_PAYMENTS because 2027-01 has invoice payment
    struct_shared = client.put(
        f"/api/v1/credit-purchases/{pur_b}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": pur_b, "revision": pur_b_detail["revision"]}],
            "payload": {
                "id": pur_b,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Compra B",
                "totalCents": "20000",
                "date": "2026-12-08",
                "installmentCount": 3,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
            },
        },
        headers=headers(),
    )
    assert struct_shared.status_code == 422
    assert struct_shared.json()["code"] == "PURCHASE_HAS_PAYMENTS"

    # AUD-001b: Structural edit on purchase with historical paid or closed invoice requires explicit confirmation
    pur_h = str(uuid.uuid4())
    assert (
        client.post(
            "/api/v1/credit-purchases",
            json={
                "expectedRevisions": [
                    {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                    {"type": "category", "id": ids["cat_id"], "revision": "1"},
                ],
                "payload": {
                    "id": pur_h,
                    "cardId": ids["card_id"],
                    "categoryId": ids["cat_id"],
                    "description": "Histórica Estrutural",
                    "totalCents": "20000",
                    "date": "2026-11-10",
                    "installmentCount": 2,
                    "firstCycle": "2026-11",
                    "historicalPaidCount": 1,
                },
            },
            headers=headers(),
        ).status_code
        == 200
    )
    pur_h_detail = client.get(f"/api/v1/credit-purchases/{pur_h}").json()
    no_hist_struct = client.put(
        f"/api/v1/credit-purchases/{pur_h}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": pur_h, "revision": pur_h_detail["revision"]}],
            "payload": {
                "id": pur_h,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Histórica Estrutural",
                "totalCents": "30000",
                "date": "2026-11-10",
                "installmentCount": 3,
                "firstCycle": "2026-11",
                "historicalPaidCount": 1,
            },
        },
        headers=headers(),
    )
    assert no_hist_struct.status_code == 422
    assert no_hist_struct.json()["code"] == "CONFIRMATION_REQUIRED_HISTORICAL_PAID"

    # AUD-002: Strict boolean/integer/list validation (no "false" -> True bypass, no bool-as-int, no 500 on malformed list)
    bad_bool_resp = client.put(
        f"/api/v1/credit-purchases/{pur_h}",
        json={
            "expectedRevisions": [{"type": "credit_purchase", "id": pur_h, "revision": pur_h_detail["revision"]}],
            "payload": {
                "id": pur_h,
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Histórica Estrutural",
                "totalCents": "22000",
                "date": "2026-11-10",
                "installmentCount": 2,
                "firstCycle": "2026-11",
                "historicalPaidCount": 1,
                "installmentAmountsCents": ["12000", "10000"],
                "confirmHistoricalPaidAdjustment": "false",
            },
        },
        headers=headers(),
    )
    assert bad_bool_resp.status_code == 422
    assert bad_bool_resp.json()["code"] == "VALIDATION_ERROR"

    bad_count_bool = client.post(
        "/api/v1/credit-purchases",
        json={
            "expectedRevisions": [
                {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                {"type": "category", "id": ids["cat_id"], "revision": "1"},
            ],
            "payload": {
                "id": str(uuid.uuid4()),
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Bool Count",
                "totalCents": "10000",
                "date": "2026-12-08",
                "installmentCount": True,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
            },
        },
        headers=headers(),
    )
    assert bad_count_bool.status_code == 422
    assert bad_count_bool.json()["code"] == "VALIDATION_ERROR"

    bad_inst_ids = client.post(
        "/api/v1/credit-purchases",
        json={
            "expectedRevisions": [
                {"type": "credit_card", "id": ids["card_id"], "revision": "1"},
                {"type": "category", "id": ids["cat_id"], "revision": "1"},
            ],
            "payload": {
                "id": str(uuid.uuid4()),
                "cardId": ids["card_id"],
                "categoryId": ids["cat_id"],
                "description": "Bad List",
                "totalCents": "10000",
                "date": "2026-12-08",
                "installmentCount": 1,
                "firstCycle": "2027-01",
                "historicalPaidCount": 0,
                "installmentIds": "not-a-list",
            },
        },
        headers=headers(),
    )
    assert bad_inst_ids.status_code == 422
    assert bad_inst_ids.json()["code"] == "VALIDATION_ERROR"
