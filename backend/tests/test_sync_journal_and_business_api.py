from __future__ import annotations

import base64
import concurrent.futures
import os
import uuid
from datetime import date

import pytest
from alembic import command
from fastapi.testclient import TestClient

from app.application.auth_service import create_owner_account
from app.application.command_executor import execute_operation
from app.core.config import Settings
from app.infrastructure.db.session import build_engine, build_session_factory
from app.main import create_app
from tests.conftest import TEST_ORIGIN, build_alembic_config, login_and_get_csrf


def _pair_device(client: TestClient, csrf: str, name: str = "Moto G84 5G") -> dict[str, str]:
    c_resp = client.post(
        "/api/v1/devices/pairing-codes",
        json={"label": name, "ttlSeconds": 300},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert c_resp.status_code == 201
    dev_id = str(uuid.uuid4())
    p_resp = client.post(
        "/api/v1/devices/pair",
        json={
            "pairingCode": c_resp.json()["code"],
            "deviceId": dev_id,
            "name": name,
            "platform": "android",
            "protocolVersion": 1,
        },
    )
    assert p_resp.status_code == 200
    return p_resp.json()


def test_web_mutations_emit_journal_commits_and_sync_pull_pagination(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    paired = _pair_device(client, csrf)
    bearer = {"Authorization": f"Bearer {paired['token']}"}

    # 1. Create 2 accounts and 1 expense category via web endpoints
    acc1_id = str(uuid.uuid4())
    acc2_id = str(uuid.uuid4())
    cat_id = str(uuid.uuid4())

    r1 = client.post(
        "/api/v1/accounts",
        json={
            "payload": {
                "id": acc1_id,
                "name": "Nubank",
                "type": "BANK",
                "openingBalanceCents": "100000",
                "openingDate": "2026-01-01",
                "colorHex": 0xFF7C3AED,
                "iconName": "account_balance",
            }
        },
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["commitCursor"] == "1"

    r2 = client.post(
        "/api/v1/accounts",
        json={
            "payload": {
                "id": acc2_id,
                "name": "Carteira",
                "type": "CASH",
                "openingBalanceCents": "0",
                "openingDate": "2026-01-01",
                "colorHex": 0xFF0D6E5B,
                "iconName": "wallet",
            }
        },
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert r2.status_code == 200
    assert r2.json()["commitCursor"] == "2"

    r3 = client.post(
        "/api/v1/categories",
        json={
            "payload": {
                "id": cat_id,
                "type": "EXPENSE",
                "name": "Mercado",
                "colorHex": 0xFF16A34A,
                "iconName": "shopping_cart",
            }
        },
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert r3.status_code == 200
    assert r3.json()["commitCursor"] == "3"

    # 2. Atomic transfer from acc1 -> acc2 (produces 3 changes in 1 commit: outTx, inTx, transfer)
    tr_id = str(uuid.uuid4())
    tr_out_id = str(uuid.uuid4())
    tr_in_id = str(uuid.uuid4())
    r4 = client.post(
        "/api/v1/transfers",
        json={
            "expectedRevisions": [
                {"type": "account", "id": acc1_id, "revision": "1"},
                {"type": "account", "id": acc2_id, "revision": "1"},
            ],
            "payload": {
                "id": tr_id,
                "outTransactionId": tr_out_id,
                "inTransactionId": tr_in_id,
                "fromAccountId": acc1_id,
                "toAccountId": acc2_id,
                "amountCents": "20000",
                "date": "2026-12-08",
                "reallocateReservationsIfNeeded": False,
            },
        },
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert r4.status_code == 200, r4.text
    assert r4.json()["commitCursor"] == "4"
    assert len(r4.json()["changes"]) == 3

    # 3. Verify invariant: deleting transfer's managed cash transaction via directTransaction.delete is forbidden!
    bad_del = client.delete(
        f"/api/v1/transactions/{tr_out_id}?expectedRevision=1",
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert bad_del.status_code == 422
    assert bad_del.json()["code"] == "MANAGED_BY_SOURCE"

    # 4. Verify dashboard totals reflect exact transfer neutrality
    dash = client.get("/api/v1/dashboard?asOfDate=2026-12-08")
    assert dash.status_code == 200
    assert dash.json()["balances"]["totalBalanceCents"] == "100000"
    assert dash.json()["report"]["incomeCents"] == "0"
    assert dash.json()["report"]["expenseCents"] == "0"

    # 5. Paginated sync pull (limit=2) never splits commit #4 (transfer with 3 changes)
    p1 = client.get(
        f"/api/v1/sync/pull?cursor=0&limit=2&datasetId={paired['datasetId']}&epoch={paired['epoch']}",
        headers=bearer,
    )
    assert p1.status_code == 200
    b1 = p1.json()
    assert b1["hasMore"] is True
    assert b1["nextCursor"] == "2"
    assert [c["cursor"] for c in b1["commits"]] == ["1", "2"]

    p2 = client.get(
        f"/api/v1/sync/pull?cursor=2&limit=2&datasetId={paired['datasetId']}&epoch={paired['epoch']}",
        headers=bearer,
    )
    assert p2.status_code == 200
    b2 = p2.json()
    assert b2["hasMore"] is False
    assert b2["nextCursor"] == "4"
    assert len(b2["commits"][1]["changes"]) == 3  # atomic transfer commit intact

    # Invalid future cursor rejected with 409
    bad_cur = client.get(
        f"/api/v1/sync/pull?cursor=999&limit=10&datasetId={paired['datasetId']}&epoch={paired['epoch']}",
        headers=bearer,
    )
    assert bad_cur.status_code == 409
    assert bad_cur.json()["code"] == "INVALID_CURSOR"


def test_sync_bootstrap_seed_reseed_join_causal_refs_conflicts_idempotency_and_tombstones(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    dev1 = _pair_device(client, csrf, "Device 1")
    dev2 = _pair_device(client, csrf, "Device 2")
    h1 = {"Authorization": f"Bearer {dev1['token']}"}
    h2 = {"Authorization": f"Bearer {dev2['token']}"}

    # Join before initialization fails with 409
    pre_join = client.post(
        "/api/v1/sync/bootstrap",
        json={
            "protocolVersion": 1,
            "mode": "join",
            "datasetId": dev1["datasetId"],
            "epoch": dev1["epoch"],
            "operationId": str(uuid.uuid4()),
            "snapshot": None,
        },
        headers=h1,
    )
    assert pre_join.status_code == 409
    assert pre_join.json()["code"] == "DATASET_NOT_INITIALIZED"

    # Seed from Device 1
    cat_id = str(uuid.uuid4())
    seed_op_id = str(uuid.uuid4())
    seed_snapshot = {
        "accounts": [],
        "creditCards": [],
        "categories": [
            {
                "id": cat_id,
                "type": "EXPENSE",
                "name": "Mercado",
                "colorHex": 0xFF16A34A,
                "iconName": "shopping_cart",
                "archived": False,
                "createdAt": "2026-12-08T12:00:00Z",
                "updatedAt": "2026-12-08T12:00:00Z",
            }
        ],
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
    seed_resp = client.post(
        "/api/v1/sync/bootstrap",
        json={
            "protocolVersion": 1,
            "mode": "seed",
            "datasetId": dev1["datasetId"],
            "epoch": dev1["epoch"],
            "operationId": seed_op_id,
            "snapshot": seed_snapshot,
        },
        headers=h1,
    )
    assert seed_resp.status_code == 200, seed_resp.text
    assert seed_resp.json()["cursor"] == "1"

    # Idempotent retry of same seed operationId returns same result
    seed_retry = client.post(
        "/api/v1/sync/bootstrap",
        json={
            "protocolVersion": 1,
            "mode": "seed",
            "datasetId": dev1["datasetId"],
            "epoch": dev1["epoch"],
            "operationId": seed_op_id,
            "snapshot": seed_snapshot,
        },
        headers=h1,
    )
    assert seed_retry.status_code == 200
    assert seed_retry.json()["cursor"] == "1"

    # Reseed with new operationId MUST fail with 409
    reseed = client.post(
        "/api/v1/sync/bootstrap",
        json={
            "protocolVersion": 1,
            "mode": "seed",
            "datasetId": dev1["datasetId"],
            "epoch": dev1["epoch"],
            "operationId": str(uuid.uuid4()),
            "snapshot": seed_snapshot,
        },
        headers=h1,
    )
    assert reseed.status_code == 409
    assert reseed.json()["code"] == "DATASET_ALREADY_INITIALIZED"

    # Device 2 joins and receives exact seeded snapshot + cursor + revisions
    join_resp = client.post(
        "/api/v1/sync/bootstrap",
        json={
            "protocolVersion": 1,
            "mode": "join",
            "datasetId": dev2["datasetId"],
            "epoch": dev2["epoch"],
            "operationId": str(uuid.uuid4()),
            "snapshot": None,
        },
        headers=h2,
    )
    assert join_resp.status_code == 200
    assert join_resp.json()["cursor"] == "1"
    assert len(join_resp.json()["snapshot"]["categories"]) == 1

    # Causal chain push: op1 creates account, op2 creates transaction referencing $ref of op1
    op1_id = str(uuid.uuid4())
    op2_id = str(uuid.uuid4())
    acc_id = str(uuid.uuid4())
    tx_id = str(uuid.uuid4())

    push_body = {
        "protocolVersion": 1,
        "datasetId": dev1["datasetId"],
        "epoch": dev1["epoch"],
        "deviceId": dev1["deviceId"],
        "operations": [
            {
                "operationId": op1_id,
                "commandVersion": 1,
                "command": "account.create",
                "dependsOn": [],
                "expectedRevisions": [],
                "payload": {
                    "id": acc_id,
                    "name": "Nubank",
                    "type": "BANK",
                    "openingBalanceCents": "50000",
                    "openingDate": "2026-01-01",
                    "colorHex": 0xFF7C3AED,
                    "iconName": "account_balance",
                },
            },
            {
                "operationId": op2_id,
                "commandVersion": 1,
                "command": "directTransaction.create",
                "dependsOn": [op1_id],
                "expectedRevisions": [
                    {"type": "account", "id": acc_id, "revision": f"$ref:{op1_id}:account:{acc_id}"},
                    {"type": "category", "id": cat_id, "revision": "1"},
                ],
                "payload": {
                    "id": tx_id,
                    "type": "DIRECT_EXPENSE",
                    "description": "Padaria",
                    "amountCents": "1500",
                    "categoryId": cat_id,
                    "detail": None,
                    "promoteDetailToCategory": False,
                    "date": "2026-12-08",
                    "time": "08:30",
                    "accountId": acc_id,
                    "note": None,
                },
            },
        ],
    }
    push_resp = client.post("/api/v1/sync/push", json=push_body, headers=h1)
    assert push_resp.status_code == 200, push_resp.text
    res_list = push_resp.json()["results"]
    assert res_list[0]["status"] == "applied"
    assert res_list[1]["status"] == "applied"

    # Simulate timeout after commit: query GET /sync/operations/{op2_id} AND replay exact push
    op_check = client.get(f"/api/v1/sync/operations/{op2_id}", headers=h1)
    assert op_check.status_code == 200
    assert op_check.json()["status"] == "applied"
    assert op_check.json()["commitCursor"] == res_list[1]["commitCursor"]

    replay_resp = client.post("/api/v1/sync/push", json=push_body, headers=h1)
    assert replay_resp.status_code == 200
    assert all(r["duplicate"] is True for r in replay_resp.json()["results"])

    # Reuse op2_id with different payload MUST be rejected
    tampered_push = {
        "protocolVersion": 1,
        "datasetId": dev1["datasetId"],
        "epoch": dev1["epoch"],
        "deviceId": dev1["deviceId"],
        "operations": [
            {
                **push_body["operations"][1],
                "payload": {**push_body["operations"][1]["payload"], "amountCents": "9999"},
            }
        ],
    }
    mismatch_resp = client.post("/api/v1/sync/push", json=tampered_push, headers=h1)
    assert mismatch_resp.status_code == 200
    assert mismatch_resp.json()["results"][0]["status"] == "rejected"
    assert mismatch_resp.json()["results"][0]["error"]["code"] == "OPERATION_ID_PAYLOAD_MISMATCH"

    # Delete transaction (creates tombstone), then stale edit from Device 2 MUST conflict with deleted=True + dependency_failed on child
    del_op = str(uuid.uuid4())
    del_resp = client.post(
        "/api/v1/sync/push",
        json={
            "protocolVersion": 1,
            "datasetId": dev1["datasetId"],
            "epoch": dev1["epoch"],
            "deviceId": dev1["deviceId"],
            "operations": [
                {
                    "operationId": del_op,
                    "commandVersion": 1,
                    "command": "directTransaction.delete",
                    "dependsOn": [],
                    "expectedRevisions": [{"type": "transaction", "id": tx_id, "revision": "1"}],
                    "payload": {"id": tx_id},
                }
            ],
        },
        headers=h1,
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["results"][0]["status"] == "applied"
    assert del_resp.json()["results"][0]["changes"][0]["deleted"] is True
    assert del_resp.json()["results"][0]["changes"][0]["data"] is None

    stale_edit_op = str(uuid.uuid4())
    dependent_op = str(uuid.uuid4())
    unrelated_op = str(uuid.uuid4())
    conflict_batch = client.post(
        "/api/v1/sync/push",
        json={
            "protocolVersion": 1,
            "datasetId": dev2["datasetId"],
            "epoch": dev2["epoch"],
            "deviceId": dev2["deviceId"],
            "operations": [
                {
                    "operationId": stale_edit_op,
                    "commandVersion": 1,
                    "command": "directTransaction.update",
                    "dependsOn": [],
                    "expectedRevisions": [
                        {"type": "transaction", "id": tx_id, "revision": "1"},
                        {"type": "account", "id": acc_id, "revision": "1"},
                        {"type": "category", "id": cat_id, "revision": "1"},
                    ],
                    "payload": {
                        "id": tx_id,
                        "type": "DIRECT_EXPENSE",
                        "description": "Edit concorrente",
                        "amountCents": "2000",
                        "categoryId": cat_id,
                        "promoteDetailToCategory": False,
                        "date": "2026-12-08",
                        "accountId": acc_id,
                    },
                },
                {
                    "operationId": dependent_op,
                    "commandVersion": 1,
                    "command": "account.update",
                    "dependsOn": [stale_edit_op],
                    "expectedRevisions": [{"type": "account", "id": acc_id, "revision": "1"}],
                    "payload": {
                        "id": acc_id,
                        "name": "Should Not Apply",
                        "type": "BANK",
                        "openingBalanceCents": "50000",
                        "openingDate": "2026-01-01",
                        "colorHex": 0xFF7C3AED,
                        "iconName": "account_balance",
                    },
                },
                {
                    "operationId": unrelated_op,
                    "commandVersion": 1,
                    "command": "goal.create",
                    "dependsOn": [],
                    "expectedRevisions": [],
                    "payload": {
                        "id": str(uuid.uuid4()),
                        "name": "Reserva",
                        "targetCents": "100000",
                        "colorHex": 0xFF0891B2,
                        "iconName": "savings",
                        "state": "ACTIVE",
                    },
                },
            ],
        },
        headers=h2,
    )
    assert conflict_batch.status_code == 200
    c_res = conflict_batch.json()["results"]
    assert c_res[0]["status"] == "conflict"
    assert c_res[0]["currentStates"][0]["deleted"] is True
    assert c_res[1]["status"] == "dependency_failed"
    assert c_res[2]["status"] == "applied"  # unrelated operation succeeds!

    # Device 2 reports minimal conflict metadata -> visible on web GET /api/v1/conflicts
    rep_conf = client.post(
        "/api/v1/sync/conflicts",
        json={
            "operationId": stale_edit_op,
            "entityType": "transaction",
            "entityId": tx_id,
            "command": "directTransaction.update",
            "expectedRevision": "1",
            "serverRevision": "2",
            "summary": "Lançamento foi excluído em outro dispositivo.",
            "resolved": False,
        },
        headers=h2,
    )
    assert rep_conf.status_code == 200
    web_confs = client.get("/api/v1/conflicts")
    assert web_confs.status_code == 200
    assert len(web_confs.json()["items"]) == 1


def test_backup_export_preview_restore_rotates_epoch_and_blocks_old_devices(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    paired = _pair_device(client, csrf, "Moto Restore Test")
    bearer = {"Authorization": f"Bearer {paired['token']}"}

    # Create an account
    acc_id = str(uuid.uuid4())
    r = client.post(
        "/api/v1/accounts",
        json={
            "payload": {
                "id": acc_id,
                "name": "Conta Backup",
                "type": "BANK",
                "openingBalanceCents": "75000",
                "openingDate": "2026-01-01",
                "colorHex": 0xFF0D6E5B,
                "iconName": "account_balance",
            }
        },
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert r.status_code == 200

    # Export encrypted backup
    exp_resp = client.post(
        "/api/v1/backup/export",
        json={"password": "BackupPassword123!"},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert exp_resp.status_code == 200
    backup_b64 = base64.b64encode(exp_resp.content).decode("ascii")

    # Preview validates counts and balance
    prev_resp = client.post(
        "/api/v1/backup/preview",
        json={"backupContentBase64": backup_b64, "password": "BackupPassword123!"},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert prev_resp.status_code == 200
    assert prev_resp.json()["accountCount"] == 1
    assert prev_resp.json()["consolidatedBalanceCents"] == "75000"

    # Restore without confirmReplace rejected
    no_conf = client.post(
        "/api/v1/backup/restore",
        json={"backupContentBase64": backup_b64, "password": "BackupPassword123!", "confirmReplace": False},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert no_conf.status_code == 422

    # Restore with confirmReplace=True rotates epoch
    rest_resp = client.post(
        "/api/v1/backup/restore",
        json={
            "backupContentBase64": backup_b64,
            "password": "BackupPassword123!",
            "confirmReplace": True,
            "revokeAllDevices": False,
        },
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert rest_resp.status_code == 200
    rest_body = rest_resp.json()
    assert rest_body["newEpoch"] != rest_body["previousEpoch"]

    # Device pulling with old epoch receives 409 EPOCH_MISMATCH
    stale_pull = client.get(
        f"/api/v1/sync/pull?cursor=0&limit=10&datasetId={paired['datasetId']}&epoch={paired['epoch']}",
        headers=bearer,
    )
    assert stale_pull.status_code == 409
    assert stale_pull.json()["code"] == "EPOCH_MISMATCH"

    # Restore with revokeAllDevices=True immediately revokes paired device
    rest_revoke = client.post(
        "/api/v1/backup/restore",
        json={
            "backupContentBase64": backup_b64,
            "password": "BackupPassword123!",
            "confirmReplace": True,
            "revokeAllDevices": True,
        },
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert rest_revoke.status_code == 200
    assert rest_revoke.json()["revokedDevicesCount"] == 1

    revoked_status = client.get("/api/v1/sync/status", headers=bearer)
    assert revoked_status.status_code == 401
    assert revoked_status.json()["code"] == "DEVICE_TOKEN_REVOKED"


def test_business_e2e_credit_cards_refunds_loans_and_queries(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])
    headers = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}

    acc_id = str(uuid.uuid4())
    cat_id = str(uuid.uuid4())
    card_id = str(uuid.uuid4())
    purchase_id = str(uuid.uuid4())
    inv1_id = str(uuid.uuid4())
    inv2_id = str(uuid.uuid4())
    inst1_id = str(uuid.uuid4())
    inst2_id = str(uuid.uuid4())
    loan_id = str(uuid.uuid4())
    li1_id = str(uuid.uuid4())
    li2_id = str(uuid.uuid4())

    # 1. Create account, category, credit card, 2x credit purchase
    assert client.post(
        "/api/v1/commands",
        json={
            "command": "account.create",
            "payload": {
                "id": acc_id, "name": "Banco Principal", "type": "BANK",
                "openingBalanceCents": "200000", "openingDate": "2026-01-01",
                "colorHex": 0xFF0D6E5B, "iconName": "account_balance",
            },
        },
        headers=headers(),
    ).status_code == 200

    assert client.post(
        "/api/v1/commands",
        json={
            "command": "category.create",
            "payload": {"id": cat_id, "type": "EXPENSE", "name": "Eletrônicos", "colorHex": 0xFF2563EB, "iconName": "devices"},
        },
        headers=headers(),
    ).status_code == 200

    assert client.post(
        "/api/v1/commands",
        json={
            "command": "creditCard.create",
            "expectedRevisions": [{"type": "account", "id": acc_id, "revision": "1"}],
            "payload": {"id": card_id, "accountId": acc_id, "name": "Platinum", "limitCents": "500000", "closingDay": 5, "dueDay": 15, "colorHex": 0xFF7C3AED},
        },
        headers=headers(),
    ).status_code == 200

    cp_resp = client.post(
        "/api/v1/commands",
        json={
            "command": "creditPurchase.create",
            "expectedRevisions": [
                {"type": "credit_card", "id": card_id, "revision": "1"},
                {"type": "category", "id": cat_id, "revision": "1"},
            ],
            "payload": {
                "id": purchase_id, "cardId": card_id, "categoryId": cat_id, "description": "Monitor",
                "totalCents": "20001", "date": "2026-12-02", "installmentCount": 2,
                "firstCycle": "2026-12", "historicalPaidCount": 0, "promoteDetailToCategory": False,
                "installmentIds": [inst1_id, inst2_id],
                "invoiceCandidates": [{"cycle": "2026-12", "id": inv1_id}, {"cycle": "2027-01", "id": inv2_id}],
            },
        },
        headers=headers(),
    )
    assert cp_resp.status_code == 200, cp_resp.text

    # 2. Pay partial R$ 60,00 on 1st invoice (R$ 100,01) and apply R$ 30,00 refund; refund exceeding open balance R$ 10,01 must conflict
    pay_resp = client.post(
        f"/api/v1/invoices/{inv1_id}/payments",
        json={
            "expectedRevisions": [
                {"type": "invoice", "id": inv1_id, "revision": "1"},
                {"type": "account", "id": acc_id, "revision": "1"},
            ],
            "payload": {"accountId": acc_id, "amountCents": "6000", "date": "2026-12-08"},
        },
        headers=headers(),
    )
    assert pay_resp.status_code == 200, pay_resp.text

    ref_ok = client.post(
        "/api/v1/credit-adjustments",
        json={
            "expectedRevisions": [
                {"type": "credit_purchase", "id": purchase_id, "revision": "1"},
                {"type": "invoice", "id": inv1_id, "revision": "1"},
            ],
            "payload": {"purchaseId": purchase_id, "invoiceId": inv1_id, "amountCents": "3000", "date": "2026-12-08", "reason": "Estorno parcial"},
        },
        headers=headers(),
    )
    assert ref_ok.status_code == 200, ref_ok.text

    ref_over = client.post(
        "/api/v1/credit-adjustments",
        json={
            "expectedRevisions": [
                {"type": "credit_purchase", "id": purchase_id, "revision": "1"},
                {"type": "invoice", "id": inv1_id, "revision": "1"},
            ],
            "payload": {"purchaseId": purchase_id, "invoiceId": inv1_id, "amountCents": "2000", "date": "2026-12-08", "reason": "Excedente"},
        },
        headers=headers(),
    )
    assert ref_over.status_code == 409
    assert ref_over.json()["code"] == "REFUND_EXCEEDS_OPEN_BALANCE"

    # 3. Create new loan (R$ 100k principal -> +100k cash, 0 income) & settle early with discount
    loan_resp = client.post(
        "/api/v1/commands",
        json={
            "command": "loan.create",
            "payload": {
                "id": loan_id, "lender": "Banco Y", "name": "Empréstimo", "principalCents": "100000",
                "totalContractedCents": "120000", "interestAndFeesCents": "20000", "date": "2026-12-02",
                "receivedAccountId": acc_id, "defaultPayerAccountId": acc_id, "isPreexisting": False,
                "installments": [
                    {"id": li1_id, "sequence": 1, "dueDate": "2027-01-10", "amountCents": "60000", "isHistoricalPaid": False},
                    {"id": li2_id, "sequence": 2, "dueDate": "2027-02-10", "amountCents": "60000", "isHistoricalPaid": False},
                ],
            },
        },
        headers=headers(),
    )
    assert loan_resp.status_code == 200, loan_resp.text

    settle_resp = client.post(
        f"/api/v1/loans/{loan_id}/settle-early",
        json={
            "expectedRevisions": [{"type": "loan", "id": loan_id, "revision": "1"}],
            "payload": {"accountId": acc_id, "actualPayCents": "105000", "date": "2026-12-08", "reason": "Desconto quitação"},
        },
        headers=headers(),
    )
    assert settle_resp.status_code == 200, settle_resp.text

    # 4. Query endpoints consistency check:
    # Balance = 200_000 - 6_000 (inv pay) + 100_000 (loan in) - 105_000 (settle out) = 189_000
    # Income = 0 (loan disbursement and discount NEVER count as income!)
    rep = client.get("/api/v1/reports/period?startDate=2026-12-01&endDate=2026-12-31&mode=BUDGET&asOfDate=2026-12-08")
    assert rep.status_code == 200
    assert rep.json()["incomeCents"] == "0"
    assert rep.json()["grossExpenseCents"] == "10001"
    assert rep.json()["refundsCents"] == "3000"
    assert rep.json()["expenseCents"] == "7001"
    assert rep.json()["totalLoanDebtCents"] == "0"

    accs = client.get("/api/v1/accounts?asOfDate=2026-12-08")
    assert accs.json()["totalBalanceCents"] == "189000"

    cal = client.get("/api/v1/calendar?yearMonth=2026-12&mode=PURCHASES&asOfDate=2026-12-08")
    assert cal.status_code == 200
    assert cal.json()["totalRealizedExpenseCents"] == "17001"  # 20_001 purchase - 3_000 refund

    proj = client.get("/api/v1/planning/projection?horizonMonths=2&asOfDate=2026-12-08")
    assert proj.status_code == 200
    assert proj.json()["startingRealBalanceCents"] == "189000"


@pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES_URL"),
    reason="TEST_POSTGRES_URL não definida; executar contra PostgreSQL 16 real.",
)
def test_real_postgresql_migrations_concurrency_single_confirm_and_restore() -> None:
    pg_url = os.environ["TEST_POSTGRES_URL"]
    cfg = build_alembic_config(pg_url)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    pg_settings = Settings(
        APP_ENV="test",
        DATABASE_URL=pg_url,
        APP_ORIGIN=TEST_ORIGIN,
        FINANCIAL_TIMEZONE="America/Sao_Paulo",
        COOKIE_SECURE=False,
        LOGIN_RATE_LIMIT_MAX=100,
        PAIR_RATE_LIMIT_MAX=100,
    )
    engine = build_engine(pg_url)
    session_factory = build_session_factory(engine)

    with session_factory() as db:
        create_owner_account(
            db,
            username="pg_owner",
            display_name="PG Owner",
            password="PostgresPassword2026!",
            financial_timezone="America/Sao_Paulo",
        )

    app = create_app(settings=pg_settings, engine=engine)
    with TestClient(app, base_url=TEST_ORIGIN) as pg_client:
        csrf = login_and_get_csrf(pg_client, "pg_owner", "PostgresPassword2026!")
        paired = _pair_device(pg_client, csrf, "PG Android Device")
        bearer = {"Authorization": f"Bearer {paired['token']}"}

        # Setup base account, category, recurring rule, and 1 planned occurrence
        acc_id = str(uuid.uuid4())
        cat_id = str(uuid.uuid4())
        rule_id = str(uuid.uuid4())
        occ_id = str(uuid.uuid4())
        for cmd, payload, revs in [
            (
                "account.create",
                {"id": acc_id, "name": "PG Bank", "type": "BANK", "openingBalanceCents": "500000", "openingDate": "2026-01-01", "colorHex": 0xFF0D6E5B, "iconName": "account_balance"},
                [],
            ),
            (
                "category.create",
                {"id": cat_id, "type": "EXPENSE", "name": "Internet", "colorHex": 0xFF7C3AED, "iconName": "wifi"},
                [],
            ),
            (
                "recurringRule.create",
                {"id": rule_id, "type": "EXPENSE", "paymentMethod": "ACCOUNT", "description": "Fibra", "expectedAmountCents": "10000", "categoryId": cat_id, "accountId": acc_id, "frequency": "MONTHLY", "intervalValue": 1, "startDate": "2026-12-01", "active": True},
                [{"type": "category", "id": cat_id, "revision": "1"}],
            ),
            (
                "recurringOccurrence.generate",
                {"ruleId": rule_id, "occurrences": [{"id": occ_id, "plannedDate": "2026-12-05", "effectiveDate": "2026-12-05", "plannedAmountCents": "10000"}]},
                [{"type": "recurring_rule", "id": rule_id, "revision": "1"}],
            ),
        ]:
            resp = pg_client.post(
                "/api/v1/commands",
                json={"command": cmd, "expectedRevisions": revs, "payload": payload},
                headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
            )
            assert resp.status_code == 200, resp.text

        # 1. Concurrency test A: 8 threads simultaneously racing to confirm the SAME recurring occurrence -> EXACTLY 1 applied!
        def race_confirm(idx: int) -> dict:
            with session_factory() as tdb:
                return execute_operation(
                    tdb,
                    pg_settings,
                    operation_id=str(uuid.uuid4()),
                    command="recurringOccurrence.confirm",
                    command_version=1,
                    depends_on=[],
                    expected_revisions=[
                        {"type": "recurring_occurrence", "id": occ_id, "revision": "1"},
                        {"type": "recurring_rule", "id": rule_id, "revision": "1"},
                    ],
                    payload={
                        "occurrenceId": occ_id,
                        "ruleId": rule_id,
                        "actualAmountCents": "10000",
                        "actualDate": "2026-12-05",
                        "createdTransactionId": str(uuid.uuid4()),
                    },
                    device_id=None,
                    dataset_id=None,
                    epoch=None,
                    request_id=f"req_race_{idx}",
                    today_override=date(2026, 12, 8),
                )

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            race_results = list(pool.map(race_confirm, range(8)))

        applied_races = [r for r in race_results if r["status"] == "applied"]
        conflict_races = [r for r in race_results if r["status"] == "conflict"]
        assert len(applied_races) == 1
        assert len(conflict_races) == 7

        # 2. Concurrency test B: 10 threads simultaneously creating independent transactions -> strictly gapless cursors!
        def parallel_tx(idx: int) -> dict:
            with session_factory() as tdb:
                return execute_operation(
                    tdb,
                    pg_settings,
                    operation_id=str(uuid.uuid4()),
                    command="directTransaction.create",
                    command_version=1,
                    depends_on=[],
                    expected_revisions=[],
                    payload={
                        "id": str(uuid.uuid4()),
                        "type": "DIRECT_EXPENSE",
                        "description": f"Concurrent TX {idx}",
                        "amountCents": "1000",
                        "categoryId": cat_id,
                        "promoteDetailToCategory": False,
                        "date": "2026-12-06",
                        "accountId": acc_id,
                    },
                    device_id=None,
                    dataset_id=None,
                    epoch=None,
                    request_id=f"req_par_{idx}",
                    today_override=date(2026, 12, 8),
                )

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            par_results = list(pool.map(parallel_tx, range(10)))

        assert all(r["status"] == "applied" for r in par_results)
        cursors = sorted(int(r["commitCursor"]) for r in par_results)
        # Setup had 4 commits + 1 race confirm = 5 -> next 10 must be strictly 6..15 with ZERO gaps!
        assert cursors == list(range(6, 16))

        # 3. Verify pull pagination over all 15 commits on real PostgreSQL
        pulled_cursors: list[int] = []
        cursor = "0"
        while True:
            pr = pg_client.get(
                f"/api/v1/sync/pull?cursor={cursor}&limit=4&datasetId={paired['datasetId']}&epoch={paired['epoch']}",
                headers=bearer,
            )
            assert pr.status_code == 200
            pb = pr.json()
            pulled_cursors.extend(int(c["cursor"]) for c in pb["commits"])
            cursor = pb["nextCursor"]
            if not pb["hasMore"]:
                break
        assert pulled_cursors == list(range(1, 16))

        # 4. Verify balance on PostgreSQL: 500_000 - 10_000 (1 confirm) - 10*1_000 = 480_000
        dash = pg_client.get("/api/v1/dashboard?asOfDate=2026-12-08")
        assert dash.status_code == 200
        assert dash.json()["balances"]["totalBalanceCents"] == "480000"

        # 5. Export + Restore with new epoch & device revocation on real PostgreSQL
        exp = pg_client.post(
            "/api/v1/backup/export",
            json={"password": "PgBackupPassword123!"},
            headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
        )
        assert exp.status_code == 200
        b64 = base64.b64encode(exp.content).decode("ascii")
        rest = pg_client.post(
            "/api/v1/backup/restore",
            json={"backupContentBase64": b64, "password": "PgBackupPassword123!", "confirmReplace": True, "revokeAllDevices": True},
            headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
        )
        assert rest.status_code == 200
        assert rest.json()["newEpoch"] != paired["epoch"]
        assert rest.json()["revokedDevicesCount"] == 1
        assert rest.json()["consolidatedBalanceCents"] == "480000"

        # Old token rejected with 401 DEVICE_TOKEN_REVOKED
        st = pg_client.get("/api/v1/sync/status", headers=bearer)
        assert st.status_code == 401
        assert st.json()["code"] == "DEVICE_TOKEN_REVOKED"

    engine.dispose()


@pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES_URL"),
    reason="TEST_POSTGRES_URL não definida; executar contra PostgreSQL 16 real.",
)
def test_real_postgresql_bootstrap_timeout_replay_conflicts_and_fks() -> None:
    pg_url = os.environ["TEST_POSTGRES_URL"]
    cfg = build_alembic_config(pg_url)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    pg_settings = Settings(
        APP_ENV="test",
        DATABASE_URL=pg_url,
        APP_ORIGIN=TEST_ORIGIN,
        FINANCIAL_TIMEZONE="America/Sao_Paulo",
        COOKIE_SECURE=False,
        LOGIN_RATE_LIMIT_MAX=100,
        PAIR_RATE_LIMIT_MAX=100,
    )
    engine = build_engine(pg_url)
    session_factory = build_session_factory(engine)

    with session_factory() as db:
        create_owner_account(
            db,
            username="pg_owner2",
            display_name="PG Owner 2",
            password="PostgresPassword2026!",
            financial_timezone="America/Sao_Paulo",
        )

    app = create_app(settings=pg_settings, engine=engine)
    with TestClient(app, base_url=TEST_ORIGIN) as pg_client:
        csrf = login_and_get_csrf(pg_client, "pg_owner2", "PostgresPassword2026!")
        dev1 = _pair_device(pg_client, csrf, "PG Android 1")
        dev2 = _pair_device(pg_client, csrf, "PG Android 2")
        h1 = {"Authorization": f"Bearer {dev1['token']}"}
        h2 = {"Authorization": f"Bearer {dev2['token']}"}

        # 1. Bootstrap seed + join + reseed conflict on PostgreSQL 16
        cat_id = str(uuid.uuid4())
        seed_op = str(uuid.uuid4())
        empty_snap = {
            "accounts": [],
            "creditCards": [],
            "categories": [
                {
                    "id": cat_id,
                    "type": "EXPENSE",
                    "name": "Mercado PG",
                    "colorHex": 0xFF16A34A,
                    "iconName": "shopping_cart",
                    "archived": False,
                    "createdAt": "2026-12-08T12:00:00Z",
                    "updatedAt": "2026-12-08T12:00:00Z",
                }
            ],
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
        s_resp = pg_client.post(
            "/api/v1/sync/bootstrap",
            json={
                "protocolVersion": 1,
                "mode": "seed",
                "datasetId": dev1["datasetId"],
                "epoch": dev1["epoch"],
                "operationId": seed_op,
                "snapshot": empty_snap,
            },
            headers=h1,
        )
        assert s_resp.status_code == 200, s_resp.text
        assert s_resp.json()["cursor"] == "1"

        j_resp = pg_client.post(
            "/api/v1/sync/bootstrap",
            json={
                "protocolVersion": 1,
                "mode": "join",
                "datasetId": dev2["datasetId"],
                "epoch": dev2["epoch"],
                "operationId": str(uuid.uuid4()),
                "snapshot": None,
            },
            headers=h2,
        )
        assert j_resp.status_code == 200
        assert len(j_resp.json()["snapshot"]["categories"]) == 1

        # 2. Causal $ref push + timeout-after-commit query + exact replay + payload mismatch on PostgreSQL 16
        op1 = str(uuid.uuid4())
        op2 = str(uuid.uuid4())
        acc_id = str(uuid.uuid4())
        tx_id = str(uuid.uuid4())
        push_payload = {
            "protocolVersion": 1,
            "datasetId": dev1["datasetId"],
            "epoch": dev1["epoch"],
            "deviceId": dev1["deviceId"],
            "operations": [
                {
                    "operationId": op1,
                    "commandVersion": 1,
                    "command": "account.create",
                    "dependsOn": [],
                    "expectedRevisions": [],
                    "payload": {
                        "id": acc_id,
                        "name": "Nubank PG",
                        "type": "BANK",
                        "openingBalanceCents": "200000",
                        "openingDate": "2026-01-01",
                        "colorHex": 0xFF7C3AED,
                        "iconName": "account_balance",
                    },
                },
                {
                    "operationId": op2,
                    "commandVersion": 1,
                    "command": "directTransaction.create",
                    "dependsOn": [op1],
                    "expectedRevisions": [
                        {"type": "account", "id": acc_id, "revision": f"$ref:{op1}:account:{acc_id}"},
                        {"type": "category", "id": cat_id, "revision": "1"},
                    ],
                    "payload": {
                        "id": tx_id,
                        "type": "DIRECT_EXPENSE",
                        "description": "Compra PG",
                        "amountCents": "5000",
                        "categoryId": cat_id,
                        "promoteDetailToCategory": False,
                        "date": "2026-12-08",
                        "accountId": acc_id,
                    },
                },
            ],
        }
        p_resp = pg_client.post("/api/v1/sync/push", json=push_payload, headers=h1)
        assert p_resp.status_code == 200, p_resp.text
        assert [r["status"] for r in p_resp.json()["results"]] == ["applied", "applied"]

        # Timeout-after-commit lookup for both push op and seed bootstrap op (must match SyncOperationResult schema)
        seed_lookup = pg_client.get(f"/api/v1/sync/operations/{seed_op}", headers=h1)
        assert seed_lookup.status_code == 200
        assert seed_lookup.json()["operationId"] == seed_op
        assert seed_lookup.json()["status"] == "applied"
        assert seed_lookup.json()["commitCursor"] == "1"

        op_lookup = pg_client.get(f"/api/v1/sync/operations/{op2}", headers=h1)
        assert op_lookup.status_code == 200
        assert op_lookup.json()["status"] == "applied"
        assert op_lookup.json()["commitCursor"] == "3"

        # Exact replay -> duplicate=True, cursor unchanged
        replay = pg_client.post("/api/v1/sync/push", json=push_payload, headers=h1)
        assert replay.status_code == 200
        assert all(r["duplicate"] is True for r in replay.json()["results"])
        assert replay.json()["currentCursor"] == "3"

        # Payload mismatch with same operationId -> rejected
        bad_replay = pg_client.post(
            "/api/v1/sync/push",
            json={
                **push_payload,
                "operations": [
                    {
                        **push_payload["operations"][1],
                        "payload": {**push_payload["operations"][1]["payload"], "amountCents": "9999"},
                    }
                ],
            },
            headers=h1,
        )
        assert bad_replay.status_code == 200
        assert bad_replay.json()["results"][0]["status"] == "rejected"
        assert bad_replay.json()["results"][0]["error"]["code"] == "OPERATION_ID_PAYLOAD_MISMATCH"

        # 3. Delete tombstone + stale edit conflict + dependency_failed on PostgreSQL 16
        del_r = pg_client.post(
            "/api/v1/sync/push",
            json={
                "protocolVersion": 1,
                "datasetId": dev1["datasetId"],
                "epoch": dev1["epoch"],
                "deviceId": dev1["deviceId"],
                "operations": [
                    {
                        "operationId": str(uuid.uuid4()),
                        "commandVersion": 1,
                        "command": "directTransaction.delete",
                        "dependsOn": [],
                        "expectedRevisions": [{"type": "transaction", "id": tx_id, "revision": "1"}],
                        "payload": {"id": tx_id},
                    }
                ],
            },
            headers=h1,
        )
        assert del_r.status_code == 200
        assert del_r.json()["results"][0]["status"] == "applied"

        stale_op = str(uuid.uuid4())
        dep_op = str(uuid.uuid4())
        conf_r = pg_client.post(
            "/api/v1/sync/push",
            json={
                "protocolVersion": 1,
                "datasetId": dev2["datasetId"],
                "epoch": dev2["epoch"],
                "deviceId": dev2["deviceId"],
                "operations": [
                    {
                        "operationId": stale_op,
                        "commandVersion": 1,
                        "command": "directTransaction.update",
                        "dependsOn": [],
                        "expectedRevisions": [{"type": "transaction", "id": tx_id, "revision": "1"}],
                        "payload": {
                            "id": tx_id,
                            "type": "DIRECT_EXPENSE",
                            "description": "Conflito PG",
                            "amountCents": "7000",
                            "categoryId": cat_id,
                            "promoteDetailToCategory": False,
                            "date": "2026-12-08",
                            "accountId": acc_id,
                        },
                    },
                    {
                        "operationId": dep_op,
                        "commandVersion": 1,
                        "command": "account.update",
                        "dependsOn": [stale_op],
                        "expectedRevisions": [{"type": "account", "id": acc_id, "revision": "1"}],
                        "payload": {
                            "id": acc_id,
                            "name": "Bloqueado",
                            "type": "BANK",
                            "openingBalanceCents": "200000",
                            "openingDate": "2026-01-01",
                            "colorHex": 0xFF7C3AED,
                            "iconName": "account_balance",
                        },
                    },
                ],
            },
            headers=h2,
        )
        assert conf_r.status_code == 200
        assert conf_r.json()["results"][0]["status"] == "conflict"
        assert conf_r.json()["results"][0]["currentStates"][0]["deleted"] is True
        assert conf_r.json()["results"][1]["status"] == "dependency_failed"

        # 4. Strict FK test on PostgreSQL 16: credit card purchase + invoice payment + refund + loan early settle
        wh = lambda: {"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())}
        card_id = str(uuid.uuid4())
        purchase_id = str(uuid.uuid4())
        inv_id = str(uuid.uuid4())
        inst_id = str(uuid.uuid4())
        loan_id = str(uuid.uuid4())
        li_id = str(uuid.uuid4())

        assert pg_client.post(
            "/api/v1/commands",
            json={
                "command": "creditCard.create",
                "payload": {"id": card_id, "accountId": acc_id, "name": "PG Card", "limitCents": "300000", "closingDay": 5, "dueDay": 15, "colorHex": 0xFF2563EB},
            },
            headers=wh(),
        ).status_code == 200
        assert pg_client.post(
            "/api/v1/commands",
            json={
                "command": "creditPurchase.create",
                "payload": {
                    "id": purchase_id, "cardId": card_id, "categoryId": cat_id, "description": "Teclado PG",
                    "totalCents": "10000", "date": "2026-12-02", "installmentCount": 1, "firstCycle": "2026-12",
                    "historicalPaidCount": 0, "promoteDetailToCategory": False,
                    "installmentIds": [inst_id], "invoiceCandidates": [{"cycle": "2026-12", "id": inv_id}],
                },
            },
            headers=wh(),
        ).status_code == 200
        pay_r = pg_client.post(
            f"/api/v1/invoices/{inv_id}/payments",
            json={"payload": {"accountId": acc_id, "amountCents": "4000", "date": "2026-12-08"}},
            headers=wh(),
        )
        assert pay_r.status_code == 200, pay_r.text
        adj_r = pg_client.post(
            "/api/v1/credit-adjustments",
            json={"payload": {"purchaseId": purchase_id, "invoiceId": inv_id, "amountCents": "2000", "date": "2026-12-08", "reason": "Estorno PG"}},
            headers=wh(),
        )
        assert adj_r.status_code == 200, adj_r.text
        assert pg_client.post(
            "/api/v1/commands",
            json={
                "command": "loan.create",
                "payload": {
                    "id": loan_id, "lender": "Banco PG", "name": "Empréstimo PG", "principalCents": "50000",
                    "totalContractedCents": "60000", "interestAndFeesCents": "10000", "date": "2026-12-02",
                    "receivedAccountId": acc_id, "defaultPayerAccountId": acc_id, "isPreexisting": False,
                    "installments": [{"id": li_id, "sequence": 1, "dueDate": "2027-01-10", "amountCents": "60000", "isHistoricalPaid": False}],
                },
            },
            headers=wh(),
        ).status_code == 200
        settle_r = pg_client.post(
            f"/api/v1/loans/{loan_id}/settle-early",
            json={"payload": {"accountId": acc_id, "actualPayCents": "52000", "date": "2026-12-08", "reason": "Quitação PG"}},
            headers=wh(),
        )
        assert settle_r.status_code == 200, settle_r.text

        # Balance = 200_000 (opening) - 4_000 (invoice pay) + 50_000 (loan) - 52_000 (settle) = 194_000
        accs = pg_client.get("/api/v1/accounts?asOfDate=2026-12-08")
        assert accs.status_code == 200
        assert accs.json()["totalBalanceCents"] == "194000"

    engine.dispose()
